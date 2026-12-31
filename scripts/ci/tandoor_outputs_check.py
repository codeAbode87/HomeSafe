"""Compile one variant family from nothing, and check that starting from saved outputs gives the same files.

    python3 -B -m scripts.ci.tandoor_outputs_check --family debug --engine DIR --sha SHA --output DIR
        [--restored DIR]   entries main saved earlier: each one this build made too must be identical
        [--full]           also build again from the saved outputs, unchanged and with an edit, and compare the APKs
        [--apk FILE]       keep the clean benchmarkRelease APK, for main to save as the cold launch comparison's base

Run it from the checkout (.github/workflows/tandoor-outputs.yml). --output receives this build's own entries, for main to
save. For the debug family that includes the modules compiled with the stability analyzer, and its reports.
Every build has its own clone and an empty store, downloads included, as each CI job does. It holds no credentials, so a
failed build may show its errors.
"""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from scripts.ci import tandoor_device_apks as device
from scripts.ci import tandoor_outputs as outputs
from scripts.ci import tandoor_previews as previews
from scripts.ci import tandoor_stability_classes
from scripts.ci import tandoor_stability_native as stability
from scripts.ci import tandoor_startup as startup
from scripts.ci import tandoor_startup_build as benchmark
from scripts.ci.tandoor_startup_inputs import fingerprint

RESTORED = stability.RESTORED
# Every other module compiles against this one, so an edit in it is a demanding case.
EDITED = "shared/src/commonMain/kotlin"
ADDED = "private fun outputsCheckEdit(value: Int): Int = value * 31"
# For the stability analyzer there are two edits. One adds something it reports, in a module that only :app uses. The other
# changes a method body in :shared. Its report and all others that build on it must then be the same with and without reuse.
ANALYZED = "features/finance"
COMPOSABLE = """@androidx.compose.runtime.Composable
internal fun OutputsCheckEdit(values: MutableList<Int>): Int = values.size"""
FUNCTION = re.compile(r"(?m)^ *(?:(?:private|internal|public|override|suspend) )*fun [^=\n]*\{$")


# R8's log of why it kept each resource. When several references keep one, its threads decide which is named, so two
# clean builds differ. No step and no script reads it, and it isn't in an APK or a bundle. It must still be there.
VARIES = ("shrink", "r8/resources.txt")


class Mismatch(Exception):
    """Saved outputs are not what a clean build makes."""


def git(root, *args):
    return subprocess.run(["git", "-c", "user.name=ci", "-c", "user.email=ci@example.org", *args], cwd=root, check=True,
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True).stdout.strip()


def clone(source, sha, project):
    git(source, "clone", "--quiet", "--shared", "--no-checkout", "--", str(source), str(project))
    git(project, "checkout", "--quiet", "--detach", sha)
    return project


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class Built:
    def __init__(self, seconds, steps, apks, classes=None):
        self.seconds, self.steps, self.apks, self.classes = seconds, steps, apks, classes

    @property
    def restored(self):
        return sum(step["why"] == RESTORED for step in self.steps)


def tandoor(project, env, *args):
    result = subprocess.run(["tandoor", *args, "--variant", "debug", "--locked", "--once", "--json"], cwd=project, env=env,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True)
    report = json.loads(result.stdout) if result.stdout.strip() else {}
    if result.returncode or isinstance(report, dict) and report.get("ok") is False:
        raise ValueError(f"tandoor {args[0]} failed\n" + (previews.problems(report) if isinstance(report, dict) else ""))
    return report


def environment(work, store, engine):
    env = {key: os.environ[key] for key in ("PATH", "JAVA_HOME", "ANDROID_HOME", "RUNNER_OS") if key in os.environ}
    env["PATH"] = str(engine / "engine/target/release") + os.pathsep + env["PATH"]
    for name, key in (("home", "HOME"), ("tmp", "TMPDIR"), ("gradle", "GRADLE_USER_HOME")):
        (work / name).mkdir()
        env[key] = str(work / name)
    env.update(TANDOOR_STORE=str(store), TANDOOR_CACHE="on", TANDOOR_STRICT_IMPORT="1", TANDOOR_CMDLINE_TOOLS="24.0",
               JAVA_TOOL_OPTIONS=f'-Duser.home="{work / "home"}" -Djava.io.tmpdir="{work / "tmp"}"')
    return env


def build_debug(source, sha, work, store, engine, everything, whole):
    """The app alone, as the previews need it, or also what device and host tests compile."""
    project = clone(source, sha, work / "app")
    env = environment(work, store, engine)
    started = time.monotonic()
    report = tandoor(project, env, "build", ":androidApp")
    seconds = time.monotonic() - started
    apks = {"androidApp": sha256(device.apk(project, report, "apk", "androidApp"))}
    classes = tandoor_stability_classes.fingerprints(project)
    if everything:
        modules = device.suites(project, (project / "tandoor.lock").read_text())
        reports = tandoor(project, env, "device-test", *(":" + name for name in modules), "--assemble-only")
        for name, item in zip(modules, reports, strict=True):
            apks[name + "@androidTest"] = sha256(device.apk(project, item, "testApk", name + "@androidTest"))
        # Compiles every host test and runs none.
        tandoor(project, env, "prepare-axiom", "--output", str(work / "classpaths.tsv"))
    if git(project, "status", "--porcelain", "--", "tandoor.lock", "*.xdl"):
        raise ValueError("the build changed the locked model")
    return Built(seconds, report["steps"], apks, classes)


def build_benchmark(source, sha, work, store, engine, everything, whole):
    """As the cold-launch job builds one side, with its checks of the finished APK. `whole` keeps what it deletes first."""
    driver = benchmark.load_driver(engine)
    reports, run = [], driver.tandoor

    def recorded(*args):
        reports.append(run(*args))
        return reports[-1]

    env = benchmark.environment(driver, work, engine)
    if Path(env["TANDOOR_STORE"]) != store:
        raise ValueError("unexpected store")
    (work / "side").mkdir()
    driver.tandoor = recorded
    try:
        with startup.private_logs():
            benchmark.build_one(driver, source, sha, work / "side", env, work / "head.apk", "head", None,
                                fingerprint(source, sha) is not None and not whole)
    finally:
        driver.tandoor = run
    report, = reports
    return Built(report["seconds"], report["steps"], {"androidApp": sha256(work / "head.apk")})


BUILD = {"debug": build_debug, "benchmarkRelease": build_benchmark}


def edit(source, sha, project, folder=EDITED, added=ADDED, body=False):
    """A commit that adds one function to a file of this folder, and with `body` a line inside an existing one in :shared."""
    clone(source, sha, project)
    file = min((project / folder).rglob("*.kt"))
    with file.open("a") as out:
        out.write(f"\n{added}\n")
    if body:
        for file in sorted((project / EDITED).rglob("*.kt")):
            text = file.read_text()
            # Callers compile what an inline function holds, and a contract must come first.
            if (found := FUNCTION.search(text)) and not re.search(r"\binline\b|\bcontract\b", text):
                file.write_text(f'{text[:found.end()]}\n        println("outputs check"){text[found.end():]}')
                break
        else:
            raise ValueError("no function to edit in :shared")
    git(project, "commit", "--quiet", "--all", "--message", "edit")
    return git(project, "rev-parse", "HEAD")


def analyze(source, sha, engine, start, new=None):
    """Seconds, class files, reports and analyzed modules of a build with the stability analyzer that starts from `start`.

    `new` receives the entries it adds to those.
    """
    with TemporaryDirectory(prefix="outputs-") as scratch:
        work = Path(scratch).resolve()
        store = work / "store"
        outputs.transfer(start, store / "actions")
        env = environment(work, store, engine)
        # As the stability gate has it, which forces this only where it adds the services.
        del env["TANDOOR_STRICT_IMPORT"]
        compiler = stability.artifact(work, "compose-stability-compiler")
        started = time.monotonic()
        (work / "analysis").mkdir()
        made = stability.analyze(work / "analysis", sha, env, compiler, root=source)
        seconds = time.monotonic() - started
        reports = {module: (made.reports / module / stability.REPORT).read_bytes() for module in stability.gate.MODULES}
        if new is not None:
            outputs.transfer(store / "actions", new, without=start)
        return seconds, tandoor_stability_classes.fingerprints(made.checkout), reports, made.analyzed


def kept_reports(actions):
    """The SHA-256 of every stability report that a restored module would bring."""
    return sorted(file[2] for kind, _, files, _ in outputs.results(actions).values() if kind == "kotlin"
                  for file in files if file[0].endswith(f"{stability.FOLDER}/{stability.REPORT}"))


def add_analyzer(source, sha, engine, output, classes, full, say):
    """Compile the 11 modules once more with the stability analyzer, and add the results to this commit's outputs.

    The gate compares its classes with those of a build without the analyzer, so results that differ there aren't saved.
    """
    def row(name, seconds, analyzed):
        say(f"| {name} | {seconds:.0f} | {len(analyzed)} of {len(modules)} modules analyzed |")

    modules = stability.gate.MODULES
    with TemporaryDirectory(prefix="outputs-analyzer-") as scratch:
        new = Path(scratch).resolve() / "actions"
        seconds, compiled, reports, analyzed = analyze(source, sha, engine, output, new)
        row("With the stability analyzer, from the clean build's outputs", seconds, analyzed)
        if analyzed != modules:
            raise ValueError("the clean build's outputs already had analyzed modules")
        if compiled != classes:
            changed = ", ".join(sorted(name for name in classes.keys() | compiled.keys() if compiled.get(name) != classes.get(name)))
            print(f"::warning::The stability analyzer changed classes of {changed}, so its results aren't saved", flush=True)
            return "Nothing compiled with the stability analyzer is saved: it changed classes."
        if kept_reports(new) != sorted(hashlib.sha256(data).hexdigest() for data in reports.values()):
            raise ValueError("Tandoor didn't keep every module compiled with the stability analyzer")
        if full:
            tree = Path(scratch).resolve() / "app"
            commit = edit(source, sha, tree, ANALYZED + "/src/commonMain/kotlin", COMPOSABLE, body=True)
            name = f"A new composable in {ANALYZED} and another body in :shared, with the analyzer"
            seconds, whole, expected, analyzed = analyze(tree, commit, engine, output)
            row(name, seconds, analyzed)
            if analyzed != modules:
                raise ValueError("the comparison didn't analyze everything")
        outputs.merge(new, output, outputs.LIMIT)
        if full:
            seconds, part, found, analyzed = analyze(tree, commit, engine, output)
            row("The same edits, from those outputs", seconds, analyzed)
            if not {"app", "shared", ANALYZED} <= set(analyzed) or len(analyzed) == len(modules):
                raise ValueError("unexpected modules were analyzed: " + ", ".join(analyzed))
            if (whole, expected) != (part, found):
                raise Mismatch("restored stability reports or classes differ from those of a full analysis")
            if found[ANALYZED] == reports[ANALYZED] or part["shared"] == compiled["shared"]:
                raise ValueError("an edit doesn't show, so nothing was compared")
    return f"{len(reports)} modules were also compiled with the stability analyzer, to the same classes. Their reports are saved too."


def contents(actions, result):
    """The bytes of every file of a result: its blob holds them one after another."""
    blob, start, found = (actions / "cas" / result[1][:2] / result[1]).read_bytes(), 0, {}
    for path, size, _ in result[2]:
        found[path] = blob[start:start + size]
        start += size
    return found


def describe(mine, saved):
    """One line for each file that differs, so that the log says what to look at."""
    for path in sorted(mine.keys() | saved.keys()):
        if path not in mine or path not in saved:
            yield f"{path}: only in {'this build' if path in mine else 'the saved outputs'}"
        elif mine[path] != saved[path]:
            text = f"{path}: {len(mine[path])} bytes here, {len(saved[path])} saved"
            if b"\0" not in mine[path] + saved[path]:
                here, there = (Counter(files[path].splitlines()) for files in (mine, saved))
                if here == there:
                    text += ", the same lines in another order"
                else:
                    text += f", {(here - there).total()} lines only here and {(there - here).total()} only saved"
                    for side, lines in (("here", here - there), ("saved", there - here)):
                        text += "".join(f"\n    {side}: {line[:160].decode(errors='replace')}" for line in sorted(lines)[:3])
            yield text


def facts(result):
    """What must be the same: every file's path, size and SHA-256, which also cover the blob they are in."""
    kind, _, files, folders = result
    return kind, [[file[0]] if (kind, file[0]) == VARIES else file for file in files], folders


def compare(mine, saved):
    """Every key both builds have must stand for the same files. Returns how many those are, and how many this build has."""
    one, two = outputs.results(mine), outputs.results(saved)
    both = one.keys() & two.keys()
    wrong = [key for key in both if facts(one[key]) != facts(two[key])]
    if wrong:
        kinds = Counter(one[key][0] for key in wrong)
        lines = ["saved outputs differ from a clean build's: " + ", ".join(f"{n} {k}" for k, n in sorted(kinds.items()))]
        for key in sorted(wrong)[:5]:
            try:
                lines += [f"  {one[key][0]} {line}" for line in describe(contents(mine, one[key]), contents(saved, two[key]))]
            except OSError:
                lines.append(f"  {one[key][0]}: its files are missing")
        raise Mismatch("\n".join(lines))
    return len(both), len(one)


def packed(folder):
    """Its size as actions/cache stores it."""
    if not shutil.which("zstd"):
        return None
    tar = subprocess.Popen(["tar", "-cf", "-", "-C", str(folder), "."], stdout=subprocess.PIPE)
    zstd = subprocess.Popen(["zstd", "-T0", "-c"], stdin=tar.stdout, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    tar.stdout.close()
    size = sum(len(block) for block in iter(lambda: zstd.stdout.read(1 << 20), b""))
    if tar.wait() or zstd.wait():
        raise ValueError("cannot measure the outputs")
    return size


def check(family, source, engine, sha, output, restored=None, full=False, apk=None, say=print):
    build = BUILD[family]

    def run(name, tree, commit, start=None, keep=None, everything=False, whole=False, take=None):
        with TemporaryDirectory(prefix="outputs-") as scratch:
            work = Path(scratch).resolve()
            store = work / "store"
            if start is not None:
                outputs.transfer(start, store / "actions")
            built = build(tree, commit, work, store, engine, everything, whole)
            if take is not None:
                shutil.copyfile(work / "head.apk", take)
                if sha256(take) != built.apks["androidApp"]:
                    raise ValueError("the kept APK is not the one that was checked")
            if keep is not None:
                outputs.transfer(store / "actions", keep, limit=outputs.LIMIT)
        say(f"| {name} | {built.seconds:.0f} | {built.restored} of {len(built.steps)} |")
        return built

    def same(clean, reused, what):
        if clean.apks != reused.apks:
            raise Mismatch(f"{what}: the APK built from saved outputs differs from the clean one")
        if not reused.restored:
            raise ValueError(f"{what}: nothing was restored, so nothing was compared")

    say(f"### Tandoor outputs, {family}\n\n| Build of the app | Seconds | Steps restored |\n|---|---:|---:|")
    clean = run("Clean", source, sha, keep=output, everything=True, take=apk)
    if not any(outputs.entries(output)):
        raise ValueError("the clean build left no outputs")
    notes = [add_analyzer(source, sha, engine, output, clean.classes, full, say)] if family == "debug" else []
    count, size = len(list(outputs.entries(output))), sum((output / n).stat().st_size for n in outputs.entries(output))
    has_saved = restored is not None and any(outputs.entries(restored))
    if has_saved:
        both, mine = compare(output, restored)
        notes.append(f"{both} of {mine} results were already saved by an earlier build of main, with identical files.")
    if full:
        start = restored if has_saved else output
        # From the whole checkout: what the clean benchmark build deleted first must not matter to the APK.
        reused = run("From main's outputs" if has_saved else "From the clean build's outputs", source, sha, start=start, whole=True)
        slowest = sorted((s for s in reused.steps if s["why"] != RESTORED), key=lambda s: -s["seconds"])[:8]
        same_app = {"androidApp": clean.apks["androidApp"]}
        same(Built(0, [], same_app), reused, "same commit")
        notes.append("Slowest steps that still ran: " + ", ".join(f"{s['step']} {s['seconds']:.0f} s" for s in slowest) + ".")
        with TemporaryDirectory(prefix="outputs-edit-") as scratch:
            tree = Path(scratch).resolve() / "app"
            commit = edit(source, sha, tree)
            edited = run("One edit in :shared, clean", tree, commit)
            reused = run("The same edit, from those outputs", tree, commit, start=start)
        same(edited, reused, "edited commit")
        # The APKs name their commit, and R8 removes the unused function, so neither proves that the edit was compiled.
        if not any(step["step"] == ":shared kotlin" and step["why"] != RESTORED for step in reused.steps):
            raise ValueError("the edited module was not compiled, so nothing was compared")
        notes.append("Both APKs built from saved outputs are identical to the clean ones.")
    small = packed(output)
    notes.append(f"{count} files, {size / 1e6:.0f} MB" + (f", {small / 1e6:.0f} MB as a cache entry." if small else "."))
    say("\n" + "\n".join(notes) + "\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--family", choices=BUILD, required=True)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--restored", type=Path)
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--apk", type=Path)
    args = parser.parse_args(argv)
    if args.apk and args.family != "benchmarkRelease":
        parser.error("--apk needs the benchmarkRelease family")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")

    def say(text):
        print(text, flush=True)
        if summary:
            with open(summary, "a") as out:
                print(text, file=out)

    try:
        check(args.family, Path.cwd().resolve(), args.engine.resolve(strict=True), args.sha, args.output, args.restored,
              args.full, args.apk, say)
    except (Mismatch, ValueError, OSError, subprocess.CalledProcessError, benchmark.StageError) as error:
        print(f"::error::Tandoor outputs, {args.family}: {str(error).splitlines()[0]}", flush=True)
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
