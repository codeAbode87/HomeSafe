"""Stage locked debug APKs for a full apksim run in a fresh HomeSafe checkout.

Run before apksim-device-tests.py, without Axiom selection (which also
requires Gradle's compiled class directories). Never invoke Gradle here.
"""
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
    for build in sorted(root.glob("features/*/build.gradle.kts")):
        if "withDeviceTestBuilder" in build.read_text():
            feature = build.parent
            if feature.name in modules:
                raise ValueError(f"duplicate device module {feature.name}")
            modules[feature.name] = feature

    locked = set(re.findall(r"^\[compile :([^ ]+)@androidTest debug\]$", lock, re.MULTILINE))
    if "[import scope]\nandroid\n" not in lock or locked != set(modules):
        raise ValueError("Android device suites differ from kiln.lock. Refresh the debug model.")
    for name, module in modules.items():
        if not (module / "kiln.xdl").is_file() or module.resolve() != module:
            raise ValueError(f"missing or redirected Kiln module {name}")
    return modules


def apk(root, report, key, module):
    path = report.get(key)
    if not isinstance(path, str) or not path:
        raise ValueError(f"missing {key} for {module}")
    source = (root / path).resolve(strict=True)
    expected = root / ".kiln" / "debug" / module
    if source.parent != expected or source.suffix != ".apk" or not source.is_file():
        raise ValueError(f"unexpected {key} path for {module}")
    with ZipFile(source) as archive:
        for entry in ("AndroidManifest.xml", "classes.dex"):
            if entry not in archive.namelist() or not archive.getinfo(entry).file_size:
                raise ValueError(f"incomplete {key} for {module}")
    return source


def assemble(root):
    root = root.resolve()
    lock = root / "kiln.lock"
    original = lock.read_bytes()
    modules = suites(root, original.decode())
    # The existing runner also discovers old APKs from removed feature suites.
    if any(root.glob("features/*/build/outputs/apk/androidTest/*.apk")):
        raise ValueError("use a clean checkout without feature test APKs")
    outputs = []
    for name, module in modules.items():
        print(f"Assembling :{name} device APKs", flush=True)
        result = subprocess.run(
            ["kiln", "device-test", f":{name}", "--variant", "debug",
             "--assemble-only", "--locked", "--once", "--json"],
            cwd=root, stdout=subprocess.PIPE, check=True,
        )
        if lock.read_bytes() != original:
            raise ValueError(f"kiln.lock changed assembling {name}")
        report = json.loads(result.stdout)
        if not isinstance(report, dict) or report.get("ok") is not True:
            raise ValueError(f"assembly failed for {name}")
        if report.get("helperApks") or report.get("orchestrator"):
            raise ValueError(f"unsupported instrumentation for {name}")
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
        sys.exit(f"Kiln device assembly failed: {exc}")
