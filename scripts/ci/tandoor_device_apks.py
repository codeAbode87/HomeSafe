"""Stage locked debug APKs for apksim in a fresh HomeSafe checkout.

Run apksim-device-tests.py --isolate-e2e after assembly for the full native
suite. Adding --selected and --suites consumes a precomputed Axiom selection
using Tandoor's compiled classes. Generating that selection with axiom select
still requires separate staging because it looks under build/ and cannot see
.tandoor/debug directly. Never invoke Gradle here.
"""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from zipfile import BadZipFile, ZipFile


def suites(root, lock):
    # Mirror apksim-device-tests.py's fixed suites and feature discovery.
    modules = {name: root / name for name in ("core-model", "core-data", "shared", "app", "androidApp")}
    for build in sorted(root.glob("features/*/tandoor.xdl")):
        if re.search(r"\bdeviceTest true\b", build.read_text()):
            feature = build.parent
            if feature.name in modules:
                raise ValueError(f"duplicate device module {feature.name}")
            modules[feature.name] = feature

    locked = set(re.findall(r"^\[compile :([^ ]+)@androidTest (?:\w+ )*debug(?: \w+)*\]$", lock, re.MULTILINE))
    if "[import scope]\nandroid\n" not in lock or locked != set(modules):
        raise ValueError("Android device suites differ from tandoor.lock. Refresh the debug model.")
    for name, module in modules.items():
        if not (module / "tandoor.xdl").is_file() or module.resolve() != module:
            raise ValueError(f"missing or redirected Tandoor module {name}")
    return modules


def apk(root, report, key, module):
    path = report.get(key)
    if not isinstance(path, str) or not path:
        raise ValueError(f"missing {key} for {module}")
    source = (root / path).resolve(strict=True)
    expected = root / ".tandoor" / "debug" / module
    if source.parent != expected or source.suffix != ".apk" or not source.is_file():
        raise ValueError(f"unexpected {key} path for {module}")
    with ZipFile(source) as archive:
        for entry in ("AndroidManifest.xml", "classes.dex"):
            if entry not in archive.namelist() or not archive.getinfo(entry).file_size:
                raise ValueError(f"incomplete {key} for {module}")
    return source


# Only this AndroidX pair can be replaced by apksim's --isolate-e2e mode.
# Other helper APKs may provide runtime functionality that apksim cannot emulate.
ORCHESTRATOR_PAIR = {
    "orchestrator-1.6.1.apk": "0a8aa1f18da0613d863be7be26e2a5c8de2f6892660b86577848a122ff7df6c5",
    "test-services-1.6.0.apk": "3369693a0d79965888e674f0d05a3474d647ff46c4a62a5c8ea410a0126a20bf",
}


def check_instrumentation(root, name, report):
    helpers = report.get("helperApks", [])
    if name != "androidApp":
        if helpers or report.get("orchestrator"):
            raise ValueError(f"unsupported instrumentation for {name}")
        return
    if report.get("orchestrator") is not True or not isinstance(helpers, list) or len(helpers) != 2:
        raise ValueError("expected the Android Test Orchestrator pair for androidApp")
    expected = ORCHESTRATOR_PAIR.copy()
    for path in helpers:
        if not isinstance(path, str):
            raise ValueError("invalid helper path")
        file = root / path
        digest = expected.pop(file.name, None)
        if not digest or not file.is_file() or hashlib.sha256(file.read_bytes()).hexdigest() != digest:
            raise ValueError("unexpected Android Test Orchestrator helper")


def assemble(root):
    root = root.resolve()
    lock = root / "tandoor.lock"
    original = lock.read_bytes()
    modules = suites(root, original.decode())
    # The existing runner also discovers old APKs from removed feature suites.
    if any(root.glob("features/*/build/outputs/apk/androidTest/*.apk")):
        raise ValueError("use a clean checkout without feature test APKs")
    # One locked invocation keeps the compiler warm across device modules.
    print(f"Assembling {len(modules)} device modules", flush=True)
    result = subprocess.run(
        ["tandoor", "device-test", *(":" + name for name in modules), "--variant", "debug",
         "--assemble-only", "--locked", "--once", "--json"],
        cwd=root, stdout=subprocess.PIPE, check=True,
    )
    if lock.read_bytes() != original:
        raise ValueError("tandoor.lock changed assembling device APKs")
    reports = json.loads(result.stdout)
    if not isinstance(reports, list) or len(reports) != len(modules):
        raise ValueError("expected one assembly report per device module")
    outputs = []
    for (name, module), report in zip(modules.items(), reports, strict=True):
        if not isinstance(report, dict) or report.get("ok") is not True:
            raise ValueError(f"assembly failed for {name}")
        check_instrumentation(root, name, report)
        test = apk(root, report, "testApk", name + "@androidTest")
        out = module / "build/outputs/apk"
        if name == "androidApp":
            app = apk(root, report, "apk", name)
            if app.samefile(test):
                raise ValueError("app and instrumentation APK are identical files")
            outputs.append((app, out / "debug/androidApp-debug.apk"))
            outputs.append((test, out / "androidTest/debug/androidApp-debug-androidTest.apk"))
        else:
            outputs.append((test, out / f"androidTest/{name}-androidTest.apk"))

    # Validate all outputs before exposing any of them to the test runner.
    for _, dest in outputs:
        if dest.resolve() != dest or dest.exists():
            raise ValueError(f"expected a clean, unredirected destination for {dest.name}")
    for source, dest in outputs:
        dest.parent.mkdir(parents=True, exist_ok=True)
        with source.open("rb") as src, dest.open("xb") as dst:
            shutil.copyfileobj(src, dst)
    print(f"Staged {len(outputs)} APKs for {len(modules)} device modules")


if __name__ == "__main__":
    try:
        assemble(Path(__file__).resolve().parents[2])
    except (ValueError, OSError, BadZipFile, subprocess.CalledProcessError) as exc:
        sys.exit(f"Tandoor device assembly failed: {exc}")
