"""Generate Android stability reports in an isolated copy of a pinned HomeSafe commit."""
import argparse
from contextlib import contextmanager, redirect_stderr, redirect_stdout
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile

from scripts.ci import tandoor_stability as gate
from scripts.ci.tandoor_preview import FORBIDDEN_CHECKOUT_ENTRIES
from scripts.ci.tandoor_services_mode import classify, stage
from scripts.ci import tandoor_stability_artifacts as artifacts

PLUGIN = "com.skydoves.compose.stability.compiler"
# Analyze @Composable function types before Compose rewrites them to regular
# function types. Otherwise Skydoves can infer STABLE for an UNKNOWN wrapper.
ORDER = f"-Xcompiler-plugin-order={PLUGIN}>androidx.compose.compiler.plugins.kotlin"
COMPILER = "c522f110bb8e9d87a19cfa38a4acc7a3920f40bfad6158abf20ee46f9f7aa460"
ARTIFACTS = {
    "compose-stability-compiler": ("com/github/skydoves", "0.15.0", COMPILER),
    "compose-stability-gradle": ("com/github/skydoves", "0.15.0", gate.COMPARATOR),
    "kotlin-stdlib": ("org/jetbrains/kotlin", "2.5.0", gate.STDLIB),
}


def artifact(directory, name):
    group, version, digest = ARTIFACTS[name]
    path = directory / f"{name}-{version}.jar"
    if not path.exists():
        url = f"https://repo.maven.apache.org/maven2/{group}/{name}/{version}/{path.name}"
        with urlopen(url, timeout=60) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"unexpected download checksum for {name}")
        with path.open("xb") as jar:
            jar.write(data)
    if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError(f"unexpected checksum for {path}")
    return path


def overlay(root, reports, compiler):
    if root.resolve() == gate.ROOT or not reports.is_absolute():
        raise ValueError("expected a disposable checkout and absolute report path")
    anchor = '  compose { stabilityFiles ["compose_stability_config.conf"] }'
    kotlin = '  kotlin { compilerArguments ["-Xexpect-actual-classes"] }'
    ordered = f'  kotlin {{ compilerArguments ["-Xexpect-actual-classes", "{ORDER}"] }}'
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
        options = ["enabled=true", f"stabilityOutputDir={reports / module}",
                   "traceAll=false", "traceAllThreshold=2", "strongSkipping=true"]
        plugin = (f'  compilerPlugins [{{ id "{PLUGIN}", jar "{target.name}", '
                  f'options {json.dumps(options)} }}]')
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


def build(checkout, env, expected_lock, *, instrumented, output=None, reports_only=False):
    # :app depends on all eleven modules with baselines. CI exports the APK independently.
    if reports_only and (not instrumented or output is not None):
        raise ValueError("cannot deliver a reports-only build")
    module = ":app" if reports_only else ":androidApp"
    apk = checkout / artifacts.APK
    if not instrumented:
        if os.path.lexists(apk):
            raise ValueError("pre-existing debug APK")
        env = dict(env, TANDOOR_STRICT_IMPORT="1")
    result = subprocess.run(
        ["tandoor", "build", module, "--variant", "debug", "--locked", "--once", "--json"],
        cwd=checkout, env=env, stdout=subprocess.PIPE, check=True,
    )
    lock = checkout / "tandoor.lock"
    if lock.is_symlink() or lock.read_bytes() != expected_lock:
        raise ValueError("lock changed during build")
    report = json.loads(result.stdout)
    if report["ok"] is not True or (not instrumented and report.get("signed") is not True):
        raise ValueError("debug build failed")
    if reports_only:
        # gate.inputs checks the exact set of fresh reports before export.
        return None
    if instrumented:
        print("Check-only overlay changed compiler inputs. Its APK has no Gradle parity claim.")
    if (checkout / report["apk"] != apk or apk.resolve(strict=True) != apk
            or not apk.is_file() or apk.stat().st_nlink != 1):
        raise ValueError("unexpected debug APK path")
    entries = payload(apk)
    if output is not None and not instrumented:
        artifacts.export_apk(checkout, apk, output, env)
    return entries


def prepare_output(path):
    if not path.is_absolute():
        raise ValueError("expected an absolute output path")
    output = path.parent.resolve(strict=True) / path.name
    if output.is_relative_to(gate.ROOT) or os.path.lexists(output):
        raise ValueError("expected a new output directory outside the checkout")
    output.mkdir(mode=0o700)
    return output


def checked_clone(checkout, sha):
    clone(gate.ROOT, checkout, sha)
    if (any(os.path.lexists(checkout / name) for name in FORBIDDEN_CHECKOUT_ENTRIES)
            or any(checkout.rglob("google-services.json"))):
        raise ValueError("unexpected tracked credentials or local configuration")
    lock = checkout / "tandoor.lock"
    if lock.is_symlink() or lock.read_bytes() != (gate.ROOT / "tandoor.lock").read_bytes():
        raise ValueError("unexpected original lock")
    return lock


def tracked_lock(lock):
    data = lock.read_bytes()
    if any(section in data for section in (b"[import]", b"[gaps]", b"[jvmApplication ")):
        raise ValueError("expected the tracked model without import records")
    return data


def run(args):
    if args.dump_dir is not None:
        from scripts.ci import tandoor_stability_export as dumps
        dumps.destination(args.dump_dir)
        if args.output is not None and args.output.resolve() == args.dump_dir:
            raise ValueError("expected separate artifact and dump directories")
    output = prepare_output(args.output) if args.output is not None else None
    if args.phase != "delivery":
        compiler, comparator, stdlib = (artifact(args.jars, name) for name in ARTIFACTS)
    with tempfile.TemporaryDirectory() as temp:
        scratch = Path(temp).resolve(strict=True)
        env = dict(os.environ, TANDOOR_STORE=str(scratch / "store"))
        if args.services_root is not None:
            # The ordinary build may contain Firebase resources. Keep them out
            # of the check-only tree, including generated files and build state.
            with tempfile.TemporaryDirectory(dir=scratch) as delivery:
                project = Path(delivery) / "app"
                tracked = checked_clone(project, args.sha)
                original = tracked_lock(tracked)
                stage(args.services_root, project)
                build(project, env, tracked_lock(tracked), instrumented=False, output=output)
            if args.phase == "delivery":
                return 0
        reports_only = args.services_root is not None or args.phase == "analysis"
        if reports_only:
            checkout = scratch / "analysis"
            lock = checked_clone(checkout, args.sha)
            if args.phase == "analysis":
                original = tracked_lock(lock)
            if lock.read_bytes() != original or classify(checkout) != "absent":
                raise ValueError("unexpected analysis inputs")
        else:
            checkout = scratch / "app"
            lock = checked_clone(checkout, args.sha)
            original = tracked_lock(lock)
            before = build(checkout, env, original, instrumented=False, output=output)
        # Strict import is forced only on the original. The check-only overlay
        # retains any stricter policy explicitly supplied by the caller.
        reports = scratch / "reports"
        reports.mkdir()
        overlay(checkout, reports, compiler)
        subprocess.run(["tandoor", "lock", ":androidApp", "--variant", "debug"],
                       check=True, cwd=checkout, env=env)
        locked = lock.read_bytes()
        verify_lock(original.decode(), locked.decode())
        marker = reports / "started"
        marker.touch(exist_ok=False)
        if reports_only:
            build(checkout, env, locked, instrumented=True, reports_only=True)
        else:
            after = build(checkout, env, locked, instrumented=True)
            changed = sum(before.get(k) != after.get(k) for k in before.keys() | after.keys())
            print(f"Normalized debug APK payload changed in {changed} entries "
                  f"({len(before)} original, {len(after)} with analysis)", flush=True)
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
    parser.add_argument("--phase", choices=("delivery", "analysis"), help="run one isolated CI phase")
    parser.add_argument("--jars", type=Path)
    parser.add_argument("--output", type=Path, help="new directory for the original APK and verified reports")
    local = parser.add_mutually_exclusive_group()
    local.add_argument("--dump-dir", type=Path, help="new absolute directory outside the checkout for baseline review")
    local.add_argument("--services-root", type=Path, help="isolated input directory containing androidApp/")
    args = parser.parse_args(argv)
    if args.phase != "delivery" and args.jars is None:
        parser.error("--jars required for analysis")
    if args.phase and (args.output is None or args.dump_dir is not None
                       or (args.phase == "delivery") != (args.services_root is not None)):
        parser.error("CI phases require --output and only delivery requires --services-root")
    if args.phase is None and args.services_root is None:
        return run(args)
    try:
        with private_process():
            if args.phase == "analysis":
                return run(args)
            source = args.services_root
            if args.output is None or not source.is_absolute() or source.is_symlink():
                raise ValueError("expected separate input and output paths")
            args.services_root = source.resolve(strict=True)
            if (args.services_root.is_relative_to(gate.ROOT) or gate.ROOT.is_relative_to(args.services_root)
                    or args.output.resolve().is_relative_to(args.services_root)):
                raise ValueError("overlapping input directories")
            result = run(args)
    except Exception:
        result = 1
    if result:
        print("Private debug build or stability check failed", file=sys.stderr)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
