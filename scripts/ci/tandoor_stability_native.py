"""Generate Android stability reports in an isolated copy of a pinned HomeSafe commit."""
import argparse
from collections import namedtuple
from contextlib import contextmanager, redirect_stderr, redirect_stdout
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import urlopen
from zipfile import ZipFile

from scripts.ci import tandoor_outputs as outputs
from scripts.ci import tandoor_stability as gate
from scripts.ci.tandoor_preview import FORBIDDEN_CHECKOUT_ENTRIES
from scripts.ci.tandoor_services_mode import classify, stage
from scripts.ci import tandoor_stability_artifacts as artifacts
from scripts.ci import tandoor_stability_classes as classes

PLUGIN = "com.skydoves.compose.stability.compiler"
# Tandoor gives the plugin a folder of its own for this option, empties it before each compilation, and keeps what it
# holds with the module's classes in the action cache. The plugin writes nothing else: docs/tandoor-stability.md.
FOLDER = f"plugins/{PLUGIN}/stabilityOutputDir"
REPORT = "stability-info.json"
RESTORED = "restored from the action cache"
# Analyze @Composable function types before Compose rewrites them to regular
# function types. Otherwise Skydoves can infer STABLE for an UNKNOWN wrapper.
ORDER = f"-Xcompiler-plugin-order={PLUGIN}>androidx.compose.compiler.plugins.kotlin"
COMPILER = "c522f110bb8e9d87a19cfa38a4acc7a3920f40bfad6158abf20ee46f9f7aa460"
# Next to the exported APK: what ci-green compares with a build without the analyzer.
CLASSES = "classes.sha256"
ARTIFACTS = {
    "compose-stability-compiler": ("com/github/skydoves", "0.15.0", COMPILER),
    "compose-stability-gradle": ("com/github/skydoves", "0.15.0", gate.COMPARATOR),
    "kotlin-stdlib": ("org/jetbrains/kotlin", "2.5.0", gate.STDLIB),
}


def download(url, attempts=5):
    # Jobs that start together share addresses with other runners, and Maven Central then answers 429.
    for attempt in range(1, attempts + 1):
        try:
            with urlopen(url, timeout=60) as response:
                return response.read()
        except (URLError, TimeoutError, ConnectionError) as error:
            if attempt == attempts or (isinstance(error, HTTPError) and error.code != 429 and error.code < 500):
                raise
            asked = error.headers.get("Retry-After", "") if isinstance(error, HTTPError) else ""
            time.sleep(min(int(asked), 60) if asked.isdigit() else 5 * 2 ** (attempt - 1))


def artifact(directory, name):
    group, version, digest = ARTIFACTS[name]
    path = directory / f"{name}-{version}.jar"
    if not path.exists():
        url = f"https://repo.maven.apache.org/maven2/{group}/{name}/{version}/{path.name}"
        data = download(url)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"unexpected download checksum for {name}")
        with path.open("xb") as jar:
            jar.write(data)
    if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError(f"unexpected checksum for {path}")
    return path


def overlay(root, compiler):
    if root.resolve() == gate.ROOT:
        raise ValueError("expected a disposable checkout")
    anchor = '  compose { stabilityFiles ["compose_stability_config.conf"] }'
    kotlin = '  kotlin { compilerArguments ["-Xexpect-actual-classes"] }'
    ordered = f'  kotlin {{ compilerArguments ["-Xexpect-actual-classes", "{ORDER}"] }}'
    options = ["enabled=true", "traceAll=false", "traceAllThreshold=2", "strongSkipping=true"]
    for module in gate.MODULES:
        model = root / module / "tandoor.xdl"
        if model.resolve() != root.resolve() / module / model.name:
            raise ValueError(f"redirected model {model}")
        text = model.read_text()
        if (not text.startswith("kmpLibrary {\n") or text.splitlines().count(anchor) != 1
                or text.splitlines().count(kotlin) != 1 or text.count("compilerArguments") != 1
                or "-Xcompiler-plugin-order" in text or "compilerPlugins" in text):
            raise ValueError(f"unexpected KMP configuration for {module}")
        target = model.parent / compiler.name
        with target.open("xb") as jar:
            jar.write(compiler.read_bytes())
        plugin = (f'  compilerPlugins [{{ id "{PLUGIN}", jar "{target.name}", options {json.dumps(options)}, '
                  f'outputs ["{FOLDER.rsplit("/", 1)[1]}"] }}]')
        model.write_text(text.replace(kotlin, ordered).replace(anchor, anchor + "\n" + plugin))


def verify_lock(original, updated):
    modules = {":" + Path(module).name for module in gate.MODULES}
    for name in modules:
        pin = f"\n[plugin {name} {PLUGIN}]\n{COMPILER}\n"
        if updated.count(pin) != 1:
            raise ValueError(f"missing or duplicate compiler pin for {name}")
        updated = updated.replace(pin, "")
    start = "\n[made for]\n"
    if original.count(start) != 1 or updated.count(start) != 1:
        raise ValueError("expected one declaration section")
    before, rest = original.split(start)
    old, after = rest.split("\n\n", 1)
    new = updated.split(start)[1].split("\n\n", 1)[0]
    expected = modules | {name + "@test" for name in modules if f"\n{name}@test " in old}
    changed = set()
    for prior, current in zip(old.splitlines(), new.splitlines(), strict=True):
        if prior == current:
            continue
        name = prior.split(" ")[0]
        if (name.removesuffix("@test") not in modules or name in changed
                or not re.fullmatch(re.escape(name) + r" [0-9a-f]{16}", current)):
            raise ValueError("unexpected module declaration change")
        changed.add(name)
    if changed != expected or updated != before + start + new + "\n\n" + after:
        raise ValueError("unexpected lock change outside the stability overlay")


def clone(root, scratch, sha):
    if not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError("expected a full commit SHA")
    subprocess.run(["git", "clone", "--no-local", "--no-tags", "--depth=1", str(root), str(scratch)],
                   check=True)
    for path in (root, scratch):
        if subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=path, text=True).strip() != sha:
            raise ValueError("unexpected HomeSafe revision")


def payload(apk):
    # Exclude signature records, ZIP timestamps and compression. Keep all other META-INF files.
    entries = {}
    with ZipFile(apk) as archive:
        for info in archive.infolist():
            name = info.filename
            if info.is_dir() or re.fullmatch(r"META-INF/(MANIFEST\.MF|[^/]+\.(SF|RSA|DSA|EC))", name, re.I):
                continue
            if name in entries or (name in ("classes.dex", "AndroidManifest.xml") and not info.file_size):
                raise ValueError("invalid debug APK")
            with archive.open(info) as stream:
                entries[name] = hashlib.file_digest(stream, "sha256").digest()
    if not {"classes.dex", "AndroidManifest.xml"}.issubset(entries):
        raise ValueError("missing required APK entries")
    return entries


def tandoor(checkout, env, expected_lock):
    """Build the locked debug app and return its APK and Tandoor's own report."""
    apk = checkout / artifacts.APK
    if os.path.lexists(apk):
        raise ValueError("pre-existing debug APK")
    result = subprocess.run(
        ["tandoor", "build", ":androidApp", "--variant", "debug", "--locked", "--once", "--json"],
        cwd=checkout, env=env, stdout=subprocess.PIPE, check=True,
    )
    lock = checkout / "tandoor.lock"
    if lock.is_symlink() or lock.read_bytes() != expected_lock:
        raise ValueError("lock changed during build")
    report = json.loads(result.stdout)
    if report["ok"] is not True or report.get("signed") is not True:
        raise ValueError("debug build failed")
    if (checkout / report["apk"] != apk or apk.resolve(strict=True) != apk
            or not apk.is_file() or apk.stat().st_nlink != 1):
        raise ValueError("unexpected debug APK path")
    return apk, report


def build(checkout, env, expected_lock, *, instrumented, output=None):
    if not instrumented:
        env = dict(env, TANDOOR_STRICT_IMPORT="1")
    apk, report = tandoor(checkout, env, expected_lock)
    if instrumented:
        print("Check-only overlay changed compiler inputs. Its APK has no Gradle parity claim.")
    entries = payload(apk)
    if output is not None and not instrumented:
        artifacts.export_apk(checkout, apk, output, env)
    return entries, report["steps"]


def prepare_output(path):
    if not path.is_absolute():
        raise ValueError("expected an absolute output path")
    output = path.parent.resolve(strict=True) / path.name
    if output.is_relative_to(gate.ROOT) or os.path.lexists(output):
        raise ValueError("expected a new output directory outside the checkout")
    output.mkdir(mode=0o700)
    return output


def checked_clone(checkout, sha, root=None):
    root = root or gate.ROOT
    clone(root, checkout, sha)
    if (any(os.path.lexists(checkout / name) for name in FORBIDDEN_CHECKOUT_ENTRIES)
            or any(checkout.rglob("google-services.json"))):
        raise ValueError("unexpected tracked credentials or local configuration")
    lock = checkout / "tandoor.lock"
    if lock.is_symlink() or lock.read_bytes() != (root / "tandoor.lock").read_bytes():
        raise ValueError("unexpected original lock")
    return lock


def tracked_lock(lock):
    data = lock.read_bytes()
    if any(section in data for section in (b"[import]", b"[gaps]", b"[jvmApplication ")):
        raise ValueError("expected the tracked model without import records")
    return data


# Exit codes of --check-identity: what the APK holds differs, or only how it is packed.
PAYLOAD_CHANGED, BYTES_CHANGED = 3, 4


class Times:
    """Seconds of each phase, for the log. Holds fixed words, numbers and step names of builds without services."""
    def __init__(self):
        self.lines = []

    @contextmanager
    def phase(self, name):
        started = time.monotonic()
        try:
            yield
        finally:
            self.lines.append(f"{name}: {time.monotonic() - started:.1f} s")

    def build(self, report):
        steps, used = report["steps"], report.get("settings", {})
        restored = sum(step["why"] == RESTORED for step in steps)
        slowest = sorted((step for step in steps if step["why"] != RESTORED), key=lambda step: -step["seconds"])[:12]
        if used:
            self.lines.append(f"  {int(used['threads'])} threads, {re.sub(r'[^0-9a-z]', '?', str(used['heap']))[:8]} heap")
        self.lines += [f"  {restored} of {len(steps)} steps restored. Slowest of the others:",
                       *(f"  {step['seconds']:6.1f} s from {step['start']:6.1f} s  {re.sub(r'[^ -~]', '?', step['step'])[:100]}"
                         for step in slowest)]


def instrument(checkout, lock, original, env, folder, compiler):
    """Add the analyzer to its modules in a clean checkout. Return the new lock and a marker older than every report."""
    overlay(checkout, compiler)
    subprocess.run(["tandoor", "lock", ":androidApp", "--variant", "debug"], check=True, cwd=checkout, env=env)
    locked = lock.read_bytes()
    verify_lock(original.decode(), locked.decode())
    if written(checkout):
        raise ValueError("reports from before the build")
    marker = folder / "started"
    marker.touch(exist_ok=False)
    return locked, marker


def written(checkout):
    """Every file that a compiler plugin left in Tandoor's output, for any module, by path from the checkout."""
    found = {}
    output = checkout / ".tandoor"
    if not os.path.lexists(output):
        return found
    if output.resolve(strict=True) != output:
        raise ValueError("redirected output")
    # Also what kapt's stubs and tests would have, so that nothing the analyzer writes goes unnoticed.
    for folder in sorted((*output.glob("*/*/plugins"), *output.glob("*/*/plugins-kapt"))):
        if folder.resolve(strict=True) != folder or not folder.is_dir():
            raise ValueError("redirected plugin output")
        for directory, dirs, files in os.walk(folder, onerror=gate._raise):
            for path in (Path(directory) / name for name in dirs + files):
                if path.is_symlink() or not (path.is_dir() or path.is_file()):
                    raise ValueError("redirected plugin output")
            found.update({path.relative_to(checkout).as_posix(): path.stat() for path in (Path(directory) / name for name in files)})
    return found


def collect(checkout, steps, marker, reports):
    """Copy the 11 reports of this build to `reports`. Return the modules it analyzed. The others were restored.

    A report counts only if this build compiled its module or restored it from the action cache, whose key covers all the
    analyzer reads (docs/tandoor-stability.md), and if it was written during this build. There must be no other file.
    """
    names = {f".tandoor/debug/{Path(module).name}/{FOLDER}/{REPORT}": module for module in gate.MODULES}
    files = written(checkout)
    gate._exact("report", files.keys(), names.keys())
    started, analyzed = marker.stat().st_mtime_ns, []
    for name, module in names.items():
        why = [step["why"] for step in steps if step["step"] == f":{Path(module).name} kotlin"]
        if len(why) != 1:
            raise ValueError(f"no single compilation of {module}")
        if files[name].st_nlink != 1 or files[name].st_mtime_ns <= started:
            raise ValueError(f"the report of {module} is linked or stale")
        if why != [RESTORED]:
            analyzed.append(module)
        target = reports / module / REPORT
        target.parent.mkdir(parents=True)
        with target.open("xb") as file:
            file.write((checkout / name).read_bytes())
    return tuple(analyzed)


Analysis = namedtuple("Analysis", "checkout lock reports rows analyzed")


def analyze(folder, sha, env, compiler, *, root=None, times=None):
    """Compile the whole debug app without services, with the analyzer in its 11 modules.

    It builds the app and not just its libraries, so that external libraries become dex while Kotlin compiles. That APK
    is deleted. With main's outputs in the store, Tandoor compiles and analyzes only the modules that need it.
    """
    root, times = root or gate.ROOT, times or Times()
    checkout, reports = folder / "app", folder / "reports"
    with times.phase("clone"):
        lock = checked_clone(checkout, sha, root)
        original = tracked_lock(lock)
        if classify(checkout) != "absent":
            raise ValueError("unexpected analysis inputs")
    with times.phase("add the analyzer"):
        locked, marker = instrument(checkout, lock, original, env, folder, compiler)
    with times.phase("build the app without services"):
        apk, report = tandoor(checkout, env, locked)
    times.build(report)
    apk.unlink()
    with times.phase("check the reports"):
        analyzed = collect(checkout, report["steps"], marker, reports)
        rows = list(gate.inputs(root, reports, marker))
    times.lines.append(f"analyzed {len(analyzed)} of {len(gate.MODULES)} modules: {' '.join(analyzed) or 'none'}")
    return Analysis(checkout, locked, reports, rows, analyzed)


def deliver(args, scratch, env, output, compiler, times):
    """Compile once for both the reports and the debug APK, without showing the analyzer the services.

    The first build runs the analyzer. The services arrive after it, and the second build then reuses all modules but
    :androidApp, so no third-party plugin runs next to them. It has no cache: nothing made from the services is kept.
    """
    first = env
    if args.outputs is not None:
        with times.phase("take main's outputs"):
            outputs.transfer(args.outputs, scratch / "store/actions", move=True)
        first = dict(env, TANDOOR_CACHE="on")
    with tempfile.TemporaryDirectory(dir=scratch) as name:
        analysis = analyze(Path(name), args.sha, first, compiler, times=times)
        if args.outputs is None and analysis.analyzed != gate.MODULES:
            raise ValueError("a module was restored without outputs to restore from")
        # Published before the APK and the comparison, so a failure of either leaves them to review.
        artifacts.export_reports(analysis.reports, output)
        before = witness(analysis.checkout)
        stage(args.services_root, analysis.checkout)
        with times.phase("build the app with services"):
            build(analysis.checkout, env, analysis.lock, instrumented=False, output=output)
        if witness(analysis.checkout) != before:
            raise ValueError("the analyzer ran again beside the services")
        fingerprint = classes.digest(analysis.checkout)
        with (output / CLASSES).open("x") as file:
            file.write(fingerprint + "\n")
        return analysis.rows


def witness(checkout):
    # Tandoor empties a module's folder before the analyzer runs, so even the same contents would be another file.
    return {name: (info.st_ino, info.st_mtime_ns, info.st_size) for name, info in written(checkout).items()}


def identity(args, scratch, env, output):
    """Compare the delivered APK with one from the tracked model, which has no analyzer."""
    with tempfile.TemporaryDirectory(dir=scratch) as folder:
        checkout = Path(folder) / "app"
        lock = checked_clone(checkout, args.sha)
        original = tracked_lock(lock)
        stage(args.services_root, checkout)
        plain, _ = build(checkout, env, original, instrumented=False)
        delivered = output / artifacts.APK.name
        if payload(delivered) != plain or classes.digest(checkout) != (output / CLASSES).read_text().strip():
            return PAYLOAD_CHANGED
        return 0 if delivered.read_bytes() == (checkout / artifacts.APK).read_bytes() else BYTES_CHANGED


def run(args, times=None):
    times = times or Times()
    if args.dump_dir is not None:
        from scripts.ci import tandoor_stability_export as dumps
        dumps.destination(args.dump_dir)
        if args.output is not None and args.output.resolve() == args.dump_dir:
            raise ValueError("expected separate artifact and dump directories")
    output = prepare_output(args.output) if args.output is not None else None
    compiler, comparator, stdlib = (artifact(args.jars, name) for name in ARTIFACTS)
    with tempfile.TemporaryDirectory() as temp:
        scratch = Path(temp).resolve(strict=True)
        env = dict(os.environ, TANDOOR_STORE=str(scratch / "store"))
        if args.services_root is not None:
            rows = deliver(args, scratch, env, output, compiler, times)
            with times.phase("compare with the baselines"):
                different = gate.compare(rows, comparator, stdlib)
            if different:
                return 1
            return identity(args, scratch, env, output) if args.check_identity else 0
        checkout = scratch / "app"
        lock = checked_clone(checkout, args.sha)
        original = tracked_lock(lock)
        before, _ = build(checkout, env, original, instrumented=False, output=output)
        # Strict import is forced only on the original. The check-only overlay
        # retains any stricter policy explicitly supplied by the caller.
        (checkout / artifacts.APK).unlink(missing_ok=True)
        locked, marker = instrument(checkout, lock, original, env, scratch, compiler)
        after, steps = build(checkout, env, locked, instrumented=True)
        changed = sum(before.get(k) != after.get(k) for k in before.keys() | after.keys())
        print(f"Normalized debug APK payload changed in {changed} entries "
              f"({len(before)} original, {len(after)} with analysis)", flush=True)
        reports = scratch / "reports"
        collect(checkout, steps, marker, reports)
        rows = list(gate.inputs(gate.ROOT, reports, marker))
        if output is not None:
            artifacts.export_reports(reports, output)
        if args.dump_dir is not None:
            # A baseline difference still fails the check. Keep the proposed
            # replacements available for explicit review in that case.
            dumps.export(reports, marker, rows, args.dump_dir)
        return gate.compare(rows, comparator, stdlib)


@contextmanager
def private_process():
    # The CLI owns the process. Git and the Java comparator inherit both the
    # environment and OS file descriptors, independent of Python stream redirects.
    allowed = ("PATH", "JAVA_HOME", "ANDROID_HOME", "ANDROID_SDK_ROOT", "LANG",
               "TANDOOR_CMDLINE_TOOLS", "TANDOOR_THREADS", "TANDOOR_HEAP", "TANDOOR_STRICT_IMPORT")
    with tempfile.TemporaryDirectory() as directory, open(os.devnull, "w") as sink:
        home = Path(directory).resolve()
        tmp = home / "tmp"
        tmp.mkdir()
        env = {k: os.environ[k] for k in allowed if k in os.environ}
        env.update(HOME=str(home), TMPDIR=str(tmp), TANDOOR_CACHE="off",
                   JAVA_TOOL_OPTIONS=f'"-Duser.home={home}" "-Djava.io.tmpdir={tmp}"')
        saved = os.environ.copy()
        stdout, stderr = os.dup(1), os.dup(2)
        try:
            os.environ.clear()
            os.environ.update(env)
            os.dup2(sink.fileno(), 1)
            os.dup2(sink.fileno(), 2)
            with redirect_stdout(sink), redirect_stderr(sink):
                yield
        finally:
            os.dup2(stdout, 1)
            os.dup2(stderr, 2)
            os.close(stdout)
            os.close(stderr)
            os.environ.clear()
            os.environ.update(saved)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--jars", required=True, type=Path)
    parser.add_argument("--output", type=Path, help="new directory for the original APK and verified reports")
    local = parser.add_mutually_exclusive_group()
    local.add_argument("--dump-dir", type=Path, help="new absolute directory outside the checkout for baseline review")
    local.add_argument("--services-root", type=Path, help="isolated input directory containing androidApp/")
    parser.add_argument("--check-identity", action="store_true",
                        help="with --services-root, also require the APK a build without the analyzer makes")
    parser.add_argument("--outputs", type=Path, help="with --services-root, compiled outputs of main to start from")
    parser.add_argument("--times", type=Path, help="with --services-root, a new file for the seconds of each phase")
    args = parser.parse_args(argv)
    if args.services_root is None:
        for name in ("check_identity", "outputs", "times"):
            if getattr(args, name):
                parser.error(f"--{name.replace('_', '-')} needs --services-root")
        return run(args)
    times = Times()
    try:
        with private_process():
            source = args.services_root
            if args.output is None or not source.is_absolute() or source.is_symlink():
                raise ValueError("expected separate input and output paths")
            args.services_root = source.resolve(strict=True)
            if (args.services_root.is_relative_to(gate.ROOT) or gate.ROOT.is_relative_to(args.services_root)
                    or args.output.resolve().is_relative_to(args.services_root)):
                raise ValueError("overlapping input directories")
            if args.outputs is not None:
                if args.outputs.resolve(strict=True) != args.outputs or not args.outputs.is_dir():
                    raise ValueError("expected a folder of outputs")
            result = run(args, times)
    except Exception:
        result = 1
    if args.times is not None:
        with args.times.open("x") as file:
            file.write("\n".join(times.lines) + "\n")
    if result:
        print("Private debug build or stability check failed", file=sys.stderr)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
