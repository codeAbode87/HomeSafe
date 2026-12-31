#!/usr/bin/env python3
"""Runs every module's device tests, and the end-to-end tests, on apksim
(https://github.com/aglose/apksim) instead of an emulator: Android's framework on the JVM, in
apksim's Linux image. The same APKs an emulator would install, built beforehand with

    scripts/ci/tandoor_device_apks.py

Usage: scripts/ci/apksim-device-tests.py IMAGE OUT [[--isolate-e2e] [--part PART] [--record DIR --axiom-home HOME] | --one-process | [--isolate-e2e] [--selected FILE --suites FILE]]
       scripts/ci/apksim-device-tests.py --check OUT --selected FILE --suites FILE

IMAGE is apksim's published image (ghcr.io/aglose/apksim:VERSION). Each suite runs in one container
of it, with the image's own instrument.py; OUT is a folder in the repository, which the container
sees at /work. APKSIM_INSTRUMENT runs another instrument.py instead, such as an apksim installed on
the Mac (`APKSIM_INSTRUMENT="python3 $APKSIM_SCRIPTS/instrument.py"`, IMAGE unused).

Each module's test APK instruments itself, so it is passed as both APKs. Three suites run at once
(SUITES_AT_ONCE, a container each), longest first: on a 4-CPU runner one test process keeps one to
one and a half cores busy, so three fill it, and a fourth only slows the others. The whole-app
journeys, the longest suite, are split over two processes (instrument.py --shards 2, AndroidJUnitRunner's
numShards/shardIndex), and the end-to-end tests run in one process: apksim gives every test a fresh
Application and data folder already, and one process per test cost a JVM start each (~560
CPU-seconds of the ~1,300 the whole set took). One journey waits for the feed's real 30-second
poll, which bounds the journeys however they are split.

--part app|other runs one of the two parts CI gives a runner each: `app` is :app's UI tests and the journeys, which
share one APK, and `other` is every other suite, so a new one always lands in a part. With a runner almost to
themselves the journeys take four processes. The end-to-end tests, the longest of the others, start first.
A sharded suite fails unless every shard reported tests and the report holds them all.

A test that fails is run once more in a process of its own. If it passes then, it counts as
flaky: the run still passes, and the job summary and a warning name it, so it is seen and fixed
rather than retried forever. (Long single-process journey runs time out now and then on apksim,
which is why.) A test that fails twice, or a suite that crashes, fails the run.

--one-process (the nightly run) splits nothing: each APK's tests all run in one process, in order, as
Android's own runner runs them, so :app's UI tests and journeys follow each other too. What a test
leaves behind (a scope never cancelled, a callback never unregistered, a value in a static) then meets
every test after it, where a shard or a selection hides it. So here a test that fails and then passes
in a process of its own has found such a leak, and fails the run like any other.

Test selection (docs/testing.md, "Which device tests run"):

--record DIR runs every test with axiom's agent (https://github.com/aglose/axiom, its jars copied from
HOME) in each apksim process, which writes down the code and resources every test used: one witness file
per process in DIR/witness for `axiom snapshot`, and DIR/suites.tsv, the suite each test ran in and whether
it left a witness. It costs a few percent of the run.

--selected FILE runs all installed-app E2Es plus the tests `axiom select` listed in FILE (one Class#method a line), with the
suites.tsv of the recording they were selected against. A test with no witness always runs. What each suite
holds now is read from its compiled test classes: a selected class in none of them was deleted or is a
host-only test, and is dropped; where a class no longer has the selected method (renamed or deleted), the
whole class runs, or the whole suite if the class declares no test any more. Any other suite with nothing selected isn't started.

--isolate-e2e runs every installed-app test in a fresh JVM. With --selected and --suites,
use only the Tandoor compiler outputs from the same clean locked assembly as the staged APKs.
Invalid compiler roots block selection. An unresolved test ID runs every suite, including
all isolated E2Es. With --record, validate all packages in each staged native runtime,
record the self-instrumenting APKs and mark every E2E as always run. Use results and
recording under the same fresh, private directory directly under the repository
(e.g. SCRATCH=$(mktemp -d .snapshot.XXXXXX), OUT=$SCRATCH/results and
--record "$SCRATCH/recording"). No Gradle classes are consulted.

--check OUT runs nothing: it reads the results of a run of every test and fails if a test failed that the
selection would have left out.

Writes to OUT a JUnit XML and a log per suite (and per rerun), results.json (every test's outcome, for
--check), and summary.md, which also goes to the job summary.
"""
import argparse, concurrent.futures, contextlib, glob, json, os, re, shlex, shutil, subprocess, sys, tempfile, time
import xml.etree.ElementTree as ET
from pathlib import Path

JOURNEYS = "com.meticulouscreations.homesafe.integration"
# More failures than this in one suite is not a flake: don't spend minutes rerunning them.
MAX_RERUNS = 10
# Suites running at the same time; see the module doc.
SUITES_AT_ONCE = int(os.environ.get("APKSIM_SUITES_AT_ONCE", "3"))
# Started first, in this order (the longest); the rest follow in the order they are listed.
LONGEST = ["journeys", "home", "core-data", "shared", "app", "e2e"]
# The suites of --part app; --part other is all the rest.
APP_PART = ("app", "journeys")
PARTS = ("app", "other")
# The packages whose code a recording follows: the app's, the Compose resources' accessors and :icons.
RECORDED_PACKAGES = "com/meticulouscreations;homesafe;androidx/compose/material/icons"
# Compiled here without code of its own to follow: Metro's markers for its graphs.
UNRECORDED_PACKAGES = "metro/hints"
# One -e class argument: Linux refuses one of 128 KiB, so a longer list runs the whole suite.
MAX_CLASS_ARG = 100_000
# Said of a test that failed only after the ones before it (--one-process).
LEAKED = "passes in a process of its own, so look for what an earlier test left behind"
# Among a suite's selected tests: run all of it.
WHOLE_SUITE = "*"
# Below this many selected journeys a second process costs more than it saves.
MIN_TESTS_TO_SHARD = 12


def has_device_tests(feature):
    """Whether a feature module builds a device test APK; its Tandoor file says so."""
    with contextlib.suppress(FileNotFoundError), open(f"features/{feature}/tandoor.xdl") as build:
        return re.search(r"\bdeviceTest true\b", build.read()) is not None
    return False


def in_part(suite, part):
    """Whether a suite runs in a part. Each is in exactly one, and without a part everything runs."""
    if part is None:
        return True
    if part not in PARTS:
        raise ValueError("Unknown part of the device suites")
    return (suite in APP_PART) == (part == "app")


def lost_shards(log, shards, cases):
    """Whether the log lacks a shard's report, a shard ran no test, or the XML's number of cases isn't their sum."""
    # Not by line: shards that end together can print into each other's lines.
    found = re.findall(r"  shard (\d+) of (\d+): (\d+) tests in ", log)
    return (sorted((int(i), int(n)) for i, n, _ in found) != [(i + 1, shards) for i in range(shards)]
            or any(int(tests) == 0 for *_, tests in found) or sum(int(tests) for *_, tests in found) != cases)


def isolation_args(orchestrated):
    # Match the Android Test Orchestrator comparison: fresh JVM per test,
    # no standby pool and no silent loss of classes that fail initialization.
    if orchestrated:
        return ["--isolate", "-j", "1", "--prewarm", "off", "--keep-class-errors"]
    return ["--isolate", "-j", "4"]


def main():
    parser = argparse.ArgumentParser(description="Device tests on apksim; see the module doc.")
    if sys.argv[1:2] == ["--check"]:
        parser.add_argument("--check", metavar="OUT")
        parser.add_argument("--selected", required=True)
        parser.add_argument("--suites", required=True)
        options = parser.parse_args()
        sys.exit(check_selection(options.check, options.selected, options.suites))
    parser.add_argument("image")
    parser.add_argument("out")
    parser.add_argument("--record", metavar="DIR")
    parser.add_argument("--axiom-home", metavar="HOME")
    parser.add_argument("--selected", metavar="FILE")
    parser.add_argument("--suites", metavar="FILE")
    parser.add_argument("--one-process", action="store_true")
    parser.add_argument("--isolate-e2e", action="store_true", help="Run the app suite in fresh JVMs for Tandoor")
    parser.add_argument("--part", choices=PARTS, help="Run only this part of the suites; see the module doc")
    options = parser.parse_args()
    if options.part and (options.one_process or options.selected or options.suites):
        parser.error("--part runs every test of its suites, as the full run does")
    if options.isolate_e2e and options.one_process:
        parser.error("--isolate-e2e cannot be combined with --one-process")
    if options.isolate_e2e and options.record is not None and (
            not options.record or options.selected is not None or options.suites is not None):
        parser.error("native recording requires a fresh directory and runs every test")
    if options.record and (options.selected or not options.axiom_home):
        parser.error("--record runs every test and needs --axiom-home")
    if bool(options.selected) != bool(options.suites):
        parser.error("--selected and --suites go together")
    if options.one_process and (options.record or options.selected):
        parser.error("--one-process runs every test, unrecorded")
    with contextlib.ExitStack() as stack:
        run(options, stack)


def run(options, stack):
    native_record = options.isolate_e2e and options.record is not None
    image, out = options.image, options.out
    for name in ("record", "axiom_home", "selected", "suites"):  # given from the caller's folder
        if getattr(options, name):
            setattr(options, name, os.path.abspath(getattr(options, name)))
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    # Paths are relative to the repository, which is /work in the container.
    out = os.path.relpath(os.path.abspath(out), root)
    if out.startswith(".."):
        sys.exit(f"OUT must be inside the repository ({root})")
    os.chdir(root)
    if native_record:
        validate_scratch(Path(options.record), Path(root) / out)
    else:
        os.makedirs(out, exist_ok=True)
    runner = shlex.split(os.environ.get("APKSIM_INSTRUMENT") or
                         f"docker run --rm -v {shlex.quote(root)}:/work --entrypoint instrument.py {shlex.quote(image)}")
    # Where the processes that run the tests see the repository.
    seen_root = root if os.environ.get("APKSIM_INSTRUMENT") else "/work"

    suites = []  # (name, app, test, instrument.py arguments)
    for name in ("core-model", "core-data", "shared"):
        apk = f"{name}/build/outputs/apk/androidTest/{name}-androidTest.apk"
        suites.append((name, apk, apk, []))
    for module in sorted(glob.glob("features/*/")):
        name = os.path.basename(module.rstrip("/"))
        apk = f"features/{name}/build/outputs/apk/androidTest/{name}-androidTest.apk"
        # One that has device tests and no APK is kept, and fails below for having no results.
        if os.path.exists(apk) or has_device_tests(name):
            suites.append((name, apk, apk, []))
    apk = "app/build/outputs/apk/androidTest/app-androidTest.apk"
    if options.one_process:
        suites.append(("app", apk, apk, []))
    else:
        suites.append(("app", apk, apk, ["-e", "notPackage", JOURNEYS]))
        suites.append(("journeys", apk, apk, ["-e", "package", JOURNEYS, "--shards", "4" if options.part else "2"]))
    suites.append(("e2e", "androidApp/build/outputs/apk/debug/androidApp-debug.apk",
                   "androidApp/build/outputs/apk/androidTest/debug/androidApp-debug-androidTest.apk", []))

    recording = None
    if options.record:
        recording = os.path.relpath(options.record, root)
        if recording.startswith(".."):
            sys.exit(f"--record DIR must be inside the repository ({root})")
        if native_record:
            validate_native_packages([name for name, *_ in suites])
            os.mkdir(out)
            os.mkdir(recording)
        else:
            if missed := unrecorded_packages():
                sys.exit(f"add these packages to RECORDED_PACKAGES: {', '.join(sorted(missed))}")
            shutil.rmtree(recording, ignore_errors=True)
        os.makedirs(f"{recording}/witness")
        for jar in ("axiom-agent-all.jar", "axiom-boot.jar"):  # the containers see only the repository
            if native_record:
                source = Path(options.axiom_home) / "libexec" / jar
                if not source.is_file() or source.is_symlink():
                    sys.exit("Missing native Axiom jar")
            else:
                source = find_jar(options.axiom_home, jar)
            shutil.copy(source, f"{recording}/{jar}")
        # On a Mac apksim's sandbox lets a test process write to the temporary folder, not here.
        local = os.environ.get("APKSIM_INSTRUMENT")
        witness = f"{seen_root}/{recording}/witness"
        if local:
            witness = os.path.realpath(stack.enter_context(tempfile.TemporaryDirectory(prefix="witness-")))
        if native_record and not all(re.fullmatch(r"[a-zA-Z0-9_./-]+", path)
                                     for path in (seen_root, witness)):
            sys.exit("Unsafe native Axiom agent path")

    # Only now, so that a recording checks the packages of every suite in each part.
    suites = [suite for suite in suites if in_part(suite[0], options.part)]
    skipped_tests = 0
    if options.selected:
        if options.isolate_e2e:
            from tandoor_device_apks import suites as locked_modules
            try:
                modules = locked_modules(Path(root).resolve(), Path("tandoor.lock").read_text())
                expected = (set(modules) - {"androidApp"}) | {"e2e", "journeys"}
                if {name for name, *_ in suites} != expected:
                    raise ValueError
                suites, skipped_tests = only_selected(suites, options.selected, options.suites, native=True)
            except (OSError, ValueError):
                sys.exit("Invalid or incomplete Tandoor device selection inputs")
        else:
            suites, skipped_tests = only_selected(suites, options.selected, options.suites)

    def instrument(name, app, test, args):
        start = time.time()
        # An earlier run's report in a reused OUT must not stand in for one this run never wrote.
        if os.path.exists(f"{out}/{name}.xml"):
            os.remove(f"{out}/{name}.xml")
        # The installed app connects to the local fake server at sign-in.
        # Match adb install -g on first runs and retries. Self-instrumenting
        # library tests keep their own permission defaults.
        if app != test:
            args = [*args, "--grant-permissions"]
        if recording and not (native_record and app != test):
            args = [*args, "--", "--jvm", agent(f"{seen_root}/{recording}", witness, name)]
        with open(f"{out}/{name}.log", "w") as log:
            subprocess.run([*runner, app, test, "--xml", f"{out}/{name}.xml", *args],
                           stdout=log, stderr=subprocess.STDOUT)
        return read_xml(f"{out}/{name}.xml"), time.time() - start

    outcomes = {}  # "class#method" -> passed | failed | flaky | skipped
    recorded = []  # (test, suite), when recording
    rows, failures, flaky = [], [], []
    total = time.time()

    def run_suite(suite):
        """A suite and the rerun of its failures: (results, rerun, seconds). Runs beside other suites."""
        name, app, test, args = suite
        orchestrated = options.isolate_e2e and name == "e2e"
        if orchestrated:
            args = [*args, *isolation_args(True)]
        results, seconds = instrument(name, app, test, args)
        if not results:
            results = {("(run)", name): ("failed", "no results: see " + name + ".log")}
        elif "--shards" in args and not options.selected:  # a selection may leave a shard without tests
            with open(f"{out}/{name}.log", encoding="utf-8", errors="replace") as log:
                lost = lost_shards(log.read(), int(args[args.index("--shards") + 1]),
                                   sum(1 for _ in ET.parse(f"{out}/{name}.xml").iter("testcase")))
            if lost:
                results[("(shards)", name)] = ("failed", f"not every shard reported its tests: see {name}.log")
        failed = [k for k, (s, _) in results.items() if s == "failed"]
        rerun = {}
        crashed = any(c.startswith("(") for c, _ in failed)
        if failed and not crashed and len(failed) <= MAX_RERUNS:
            # By name, so the suite's package filter and isolation give way to these alone.
            only = ",".join(f"{c}#{m}" for c, m in failed)
            rerun, more = instrument(f"{name}-rerun", app, test, [*isolation_args(orchestrated), "-e", "class", only])
            seconds += more
            # A rerun that crashed (instrument.py's "(listing)"/"(run)" entries, or no results at all)
            # proves nothing: keep its crash as a failure of its own and count no test as flaky.
            broken = {k: v for k, v in rerun.items() if k[0].startswith("(")}
            if broken or not rerun:
                results.update({(f"(rerun) {c}", m): v for (c, m), v in broken.items()}
                               or {("(rerun)", name): ("failed", f"the rerun gave no results: see {name}-rerun.log")})
                rerun = {}
        print(f"{name}: done [{seconds:.0f} s]", flush=True)
        return results, rerun, seconds

    longest = ["e2e", *LONGEST] if options.part else LONGEST
    order = sorted(suites, key=lambda s: longest.index(s[0]) if s[0] in longest else len(longest))
    with concurrent.futures.ThreadPoolExecutor(SUITES_AT_ONCE) as pool:
        done = dict(zip([s[0] for s in order], pool.map(run_suite, order)))
    for name, app, test, args in suites:  # reported in the usual order, whatever order they finished in
        results, rerun, seconds = done[name]
        counts = {"passed": 0, "failed": 0, "flaky": 0, "skipped": 0}
        for (c, m), (status, message) in results.items():
            alone = status == "failed" and rerun.get((c, m), ("failed",))[0] == "passed"
            if alone and options.one_process:
                failures.append((name, c, m, f"{LEAKED}: {message}"))
            elif alone:
                status = "flaky"
                flaky.append((name, c, m, message))
            elif status == "failed":
                failures.append((name, c, m, rerun.get((c, m), (None, message))[1] or message))
            counts[status] += 1
            outcomes[f"{c}#{m}"] = status
            recorded.append((f"{c}#{m}", name))
        rows.append((name, len(results), counts, seconds))
        print(f"{name}: {len(results)} tests, {counts['passed']} passed, {counts['failed']} failed, "
              f"{counts['flaky']} flaky, {counts['skipped']} skipped [{seconds:.0f} s]", flush=True)
    total = time.time() - total

    lines = [f"### Device tests on apksim{', each suite in one process' if options.one_process else ''}", "",
             "| Suite | Tests | Passed | Failed | Flaky (passed on a rerun) | Skipped | Wall time |",
             "|---|---|---|---|---|---|---|"]
    for name, n, c, s in rows:
        lines.append(f"| {name} | {n} | {c['passed']} | {c['failed']} | {c['flaky']} | {c['skipped']} | {s:.0f} s |")
    lines.append(f"| **all** | {sum(r[1] for r in rows)} | | {len(failures)} | {len(flaky)} | | {total:.0f} s |")
    if options.selected:
        lines += ["", f"axiom selected these from {sum(r[1] for r in rows) + skipped_tests} tests: the code and "
                  f"resources the other {skipped_tests} used when main recorded them haven't changed."]
    for title, items in (("Failed", failures), ("Flaky: failed, then passed in a process of its own", flaky)):
        if items:
            lines += ["", f"**{title}**", ""]
            lines += [f"- `{c.rsplit('.', 1)[-1]}#{m}` ({suite}): {first_line(msg)}" for suite, c, m, msg in items]
    summary = "\n".join(lines) + "\n"
    open(f"{out}/summary.md", "w").write(summary)
    json.dump(outcomes, open(f"{out}/results.json", "w"), indent=0, sort_keys=True)
    if not native_record and os.environ.get("GITHUB_STEP_SUMMARY"):
        open(os.environ["GITHUB_STEP_SUMMARY"], "a").write(summary)
    print(f"all suites: {total:.0f} s")
    if recording:
        folder = Path(recording) / "witness"
        witnessed = validate_witnesses(Path(witness) if local else folder, recorded) if native_record else None
        if local:
            shutil.copytree(witness, folder, dirs_exist_ok=True)
        write_suites(recording, recorded, witnessed)

    for suite, c, m, msg in flaky:
        print(f"::warning title=Flaky on apksim::{c}#{m} failed, then passed when run again on its own: {first_line(msg)}")
    # Each failure, with its message and stack, in the log.
    for suite, c, m, msg in failures:
        print(f"\nFAILED {c}#{m} ({suite})\n{msg[:4000]}")
    sys.exit(1 if failures else 0)


def validate_scratch(recording, results):
    """Never recursively remove a caller's native record, or reuse any prior results."""
    scratch = recording.parent
    if (scratch.parent != Path.cwd() or scratch.resolve(strict=True) != scratch
            or not scratch.is_dir() or scratch.stat().st_mode & 0o777 != 0o700
            or not re.fullmatch(r"[A-Za-z0-9_.-]+", scratch.name)
            or recording.name != "recording" or results != scratch / "results" or any(scratch.iterdir())):
        sys.exit("Native recording needs an empty private scratch directory with results and recording paths")


def validate_native_packages(names):
    # Also support direct invocation of this script from outside the repository.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from scripts.ci.tandoor_device_stage import inventory, stage

    if (sorted(names) != inventory() or any(not re.fullmatch(r"[A-Za-z0-9_-]+", name)
                                          or name.endswith("-rerun") for name in names)):
        sys.exit("Invalid native suite inventory")
    followed = tuple(p + "/" for p in [*RECORDED_PACKAGES.split(";"), UNRECORDED_PACKAGES])
    for suite in names:
        if suite == "journeys":  # staged with app
            continue
        with stage(suite) as repo:
            folder = repo / "build/classes"
            for path in folder.rglob("*.class"):
                if not path.relative_to(folder).as_posix().startswith(followed):
                    sys.exit("Native runtime package missing from RECORDED_PACKAGES")


def validate_witnesses(folder, recorded):
    """Bind each witness to its suite before copying or using it for suites.tsv."""
    known = dict(recorded)
    witnessed = set()
    suites = set(known.values()) - {'e2e'}
    if len(known) != len(recorded) or folder.is_symlink() or folder.resolve(strict=True) != folder.absolute():
        sys.exit("Invalid native recording")
    for path in folder.iterdir():
        match = re.fullmatch(r"(.+?)(?:-rerun)?-[0-9]+\.jsonl", path.name)
        if (not match or match[1] not in suites or path.is_symlink() or not path.is_file()
                or path.stat().st_nlink != 1):
            sys.exit("Invalid native witness file")
        with path.open(encoding="utf-8") as lines:
            for line in lines:
                test = json.loads(line)["test"]
                if known.get(test) != match[1]:
                    sys.exit("Unexpected native witness ID")
                witnessed.add(test)
    return witnessed


def agent(jars, witness, suite):
    """The JVM option that records a suite's tests; {pid} keeps its processes' files apart."""
    return (f"-javaagent:{jars}/axiom-agent-all.jar=boot={jars}/axiom-boot.jar,"
            f"out={witness}/{suite}-{{pid}}.jsonl,packages={RECORDED_PACKAGES},isolation=jvm,env=android")


def find_jar(home, name):
    found = sorted(glob.glob(f"{glob.escape(home)}/**/{name}", recursive=True))
    if not found:
        sys.exit(f"no {name} under {home}")
    return found[0]


def unrecorded_packages():
    """Packages compiled from this repository into the app that a recording doesn't follow. A change there
    would select nothing, so recording fails until RECORDED_PACKAGES has them."""
    followed = tuple(f"{p}/" for p in [*RECORDED_PACKAGES.split(";"), UNRECORDED_PACKAGES])
    packages = set()
    for folder in (glob.glob("*/build/classes/*/android/*") + glob.glob("features/*/build/classes/*/android/*")
                   + glob.glob("androidApp/build/intermediates/*/debug*/*/classes")):
        for path, _, files in os.walk(folder):
            package = os.path.relpath(path, folder)
            if any(f.endswith(".class") for f in files) and not f"{package}/".startswith(followed):
                packages.add(package)
    return packages


def write_suites(recording, recorded, witnessed=None):
    """suites.tsv: every test's suite, and whether `axiom select` can speak for it. One that left no
    witness (its process died) can't be skipped, so it runs every time until a recording has it."""
    if witnessed is None:
        witnessed = set()
        for path in glob.glob(f"{recording}/witness/*.jsonl"):
            with open(path, encoding="utf-8") as lines:
                for line in lines:
                    # The id is the first field; parsing the whole line (up to 1 MB) isn't needed.
                    witnessed.add(json.JSONDecoder().raw_decode(line, line.index('"', line.index(":")))[0])
    missing = [t for t, _ in recorded if t not in witnessed]
    with open(f"{recording}/suites.tsv", "w", encoding="utf-8") as f:
        for test, suite in sorted(recorded):
            f.write(f"{test}\t{suite}\t{'witness' if test in witnessed else 'always'}\n")
    print(f"recorded {len(recorded) - len(missing)} of {len(recorded)} tests")
    if missing:
        print(f"::warning title=Tests without a witness::{len(missing)} tests will run on every pull request: "
              + ", ".join(missing[:10]))


def check_selection(out, selected_file, suites_file):
    """1 if a test failed in OUT's results that the selection would have left out, else 0."""
    with open(f"{out}/results.json", encoding="utf-8") as f:
        failed = {test for test, status in json.load(f).items() if status == "failed"}
    with open(selected_file, encoding="utf-8") as f:
        selected = {line.rstrip("\n") for line in f}
    with open(suites_file, encoding="utf-8") as f:  # only a recorded test can be left out
        skippable = {line.split("\t")[0] for line in f if line.endswith("\twitness\n") and not line.endswith("\te2e\twitness\n")}
    missed = sorted(failed & skippable - selected)
    for test in missed:
        print(f"::error title=Test selection missed a failure::{test} fails here, and a pull request with this "
              "change would not have run it.")
    print(f"{len(failed)} failed, {len(missed)} of them left out by the selection")
    return 1 if missed else 0


def only_selected(suites, selected_file, suites_file, *, native=False):
    """The suites narrowed to the selected tests, and how many tests that leaves out."""
    names = [suite[0] for suite in suites]
    if native:
        for path in (Path(selected_file), Path(suites_file)):
            if not path.is_file() or path.is_symlink():
                raise ValueError("Missing or redirected native selection inputs")
    with open(selected_file, encoding="utf-8") as f:
        selected = {line.rstrip("\n") for line in f if line.strip()}
    known = {}  # test -> suite
    always = set()
    with open(suites_file, encoding="utf-8") as f:
        for line in f:
            test, suite, kind = line.rstrip("\n").split("\t")
            if native and (test in known or suite not in names or kind not in ("witness", "always")):
                raise ValueError("Ambiguous device test record")
            known[test] = suite
            if kind == "always":
                always.add(test)
    if not known and not native:
        sys.exit(f"{suites_file} lists no tests")
    if native:
        inventory = strict_compiled_classes(names, native=True)
        compiled = {}
        # A missing class might be a deletion or partial compiler output.
        # Never quietly drop a selected, new or previously recorded test.
        if "e2e" not in names or set(known.values()) != set(names):
            raise ValueError("Incomplete device suite record")
        unresolved = False
        for test in selected | known.keys():
            cls, _, method = test.partition("#")
            if not cls.strip() or not method.split("[")[0].strip() or "\t" in test:
                raise ValueError("Malformed device test ID")
            owners = inventory.get(cls)
            if not owners:
                unresolved = True
            elif len(owners) != 1:
                raise ValueError("Ambiguous device test class")
            elif test in known and known[test] not in owners:
                unresolved = True
            else:
                compiled[cls], = owners.items()
        if unresolved:  # Includes host-only Axiom IDs and deleted or moved classes.
            print("Unresolved device test ID, running every suite", flush=True)
            return suites, 0
    else:
        compiled = compiled_classes(names)
        # Native inventory already checked every suite before resolving test IDs.
        if lost := sorted((set(known.values()) - {suite for suite, _ in compiled.values()}) & set(names)):
            sys.exit(f"no compiled device tests found for {', '.join(lost)}")
    wanted = {}  # suite -> the tests, or whole classes, to run there
    for test in sorted(selected | always):
        cls, _, method = test.partition("#")
        if cls in compiled:
            suite, file = compiled[cls]
            with open(file, "rb") as f:
                code = f.read()
            if method.split("[")[0].encode() in code:
                wanted.setdefault(suite, set()).add(test)
            elif b"Lorg/junit/Test;" in code:
                wanted.setdefault(suite, set()).add(cls)
            else:  # its last test is gone, or it inherits them: asking for the class could be an error
                wanted.setdefault(suite, set()).add(WHOLE_SUITE)

    sizes = {}
    for suite in known.values():
        sizes[suite] = sizes.get(suite, 0) + 1
    out, kept = [], 0
    for name, app, test_apk, args in suites:
        # Always run the installed-app smoke tests, including newly added methods.
        if name == "e2e":
            out.append((name, app, test_apk, args))
            kept += sizes.get(name, 0)
            continue
        tests = wanted.get(name)
        if not tests:
            continue
        known_here = [t for t, s in known.items() if s == name]
        chosen = class_argument(sorted(tests), known_here)
        # About how many: a whole class counts as the tests it had when recorded.
        count = len({t for t in tests if "#" in t} | {t for t in known_here if t.split("#", 1)[0] in tests})
        if WHOLE_SUITE in tests or len(chosen) > MAX_CLASS_ARG:
            count = sizes.get(name, 0)
        else:
            # By name, so the suite's package filter gives way to these alone.
            args = ["-e", "class", chosen]
            if name == "journeys" and count >= MIN_TESTS_TO_SHARD:
                args += ["--shards", "2"]
        kept += count
        out.append((name, app, test_apk, args))
        print(f"{name}: {count} of {sizes.get(name, 0)} tests selected", flush=True)
    return out, max(0, len(known) - kept)


def class_argument(tests, suite_tests):
    """The -e class value: a class's name where all of its tests are wanted, else Class#method."""
    wanted = set(tests)
    partial = {t.split("#", 1)[0] for t in suite_tests if t not in wanted} - wanted
    parts = {}
    for test in tests:
        cls = test.split("#", 1)[0]
        part = test.replace("\\", "\\\\").replace(",", "\\,") if cls in partial else cls
        parts[part] = None
    return ",".join(parts)


def strict_compiled_classes(names, native):
    """Return each class's compiler output by suite, including unselected suites."""
    def require(condition):
        if not condition:
            raise ValueError("Invalid or incomplete device class inventory")

    require(len(names) == len(set(names)))
    # Separate test APKs can define the same helper. Keep every owner and
    # reject duplicate outputs within an APK before resolving any test IDs.
    root = Path.cwd().resolve()
    classes = {}

    def failed(error):
        raise error

    for name in names:
        if name == "journeys":
            continue
        module = "androidApp" if name == "e2e" else name
        if native:
            base = root / ".tandoor/debug" / (module + "@androidTest")
            folders = [base / part for part in ("kotlin", "javac")]
        elif name == "e2e":
            folders = (root / module).glob("build/intermediates/*/debugAndroidTest/*/classes")
        else:
            base = root / module if (root / module / "build").is_dir() else root / "features" / module
            folders = base.glob("build/classes/*/android/deviceTest")
        for folder in folders:
            require(not folder.is_symlink())
            if native and not folder.exists():
                continue  # A Kotlin-only module may have no javac output.
            require(folder.resolve(strict=True) == folder and folder.is_dir())
            for directory, children, files in os.walk(folder, onerror=failed):
                require(not any((Path(directory) / child).is_symlink() for child in children))
                for file in files:
                    if not file.endswith(".class"):
                        continue
                    path = Path(directory) / file
                    require(not path.is_symlink() and path.is_file() and path.stat().st_size)
                    if native:
                        with path.open("rb") as bytecode:
                            require(bytecode.read(4) == b"\xca\xfe\xba\xbe")
                    cls = ".".join(path.relative_to(folder).with_suffix("").parts)
                    journey = name == "app" and cls.startswith(JOURNEYS + ".")
                    suite = "journeys" if journey else name
                    owners = classes.setdefault(cls, {})
                    require(suite not in owners)
                    owners[suite] = path
    require({suite for owners in classes.values() for suite in owners} == set(names))
    if not native:
        compiled = compiled_classes(names)
        require(compiled.keys() == classes.keys())
        require(all(classes[cls].get(suite) == root / file for cls, (suite, file) in compiled.items()))
    return classes


def compiled_classes(suites):
    """{class: (suite, its .class file)} of every device-test class in this build."""
    classes = {}
    for suite in suites:
        if suite == "journeys":  # with :app's
            continue
        if suite == "e2e":
            folders = glob.glob("androidApp/build/intermediates/*/debugAndroidTest/*/classes")
        else:
            module = suite if os.path.isdir(f"{suite}/build") else f"features/{suite}"
            folders = glob.glob(f"{module}/build/classes/*/android/deviceTest")
        for folder in folders:
            for path, _, files in os.walk(folder):
                for file in files:
                    if file.endswith(".class"):
                        cls = os.path.relpath(f"{path}/{file}", folder)[:-len(".class")].replace(os.sep, ".")
                        journey = suite == "app" and cls.startswith(JOURNEYS + ".")
                        classes[cls] = ("journeys" if journey else suite, f"{path}/{file}")
    return classes


def read_xml(path):
    """{(class, method): (status, message)} from instrument.py's JUnit XML; empty if it wrote none."""
    try:
        tree = ET.parse(path)
    except (OSError, ET.ParseError):
        return {}
    results = {}
    for case in tree.iter("testcase"):
        failure = case.find("failure")
        if failure is not None:
            results[(case.get("classname"), case.get("name"))] = ("failed", failure.text or failure.get("message") or "")
        elif case.find("skipped") is not None:
            results[(case.get("classname"), case.get("name"))] = ("skipped", "")
        else:
            results[(case.get("classname"), case.get("name"))] = ("passed", "")
    return results


def first_line(text):
    line = next((l for l in (text or "").splitlines() if l.strip()), "")
    return line.replace("|", "\\|")[:200]


if __name__ == "__main__":
    main()
