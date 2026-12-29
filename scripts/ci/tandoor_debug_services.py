"""Exercise the pinned HomeSafe comparison with two synthetic Google Services clients."""
import argparse
from contextlib import redirect_stderr, redirect_stdout
import importlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from scripts.ci.tandoor_services_mode import stage


ENGINE_SHA = (Path(__file__).resolve().parents[2] / "tandoor.version").read_text().strip()
PACKAGE = "com.meticulouscreations.homesafe"
PROJECT = {"project_number": "123456789", "project_id": "synthetic"}
GRADLE = Path("reference/androidApp/build/generated/res/processDebugGoogleServices/values/values.xml")
NATIVE = Path("project/.tandoor/debug/androidApp/generated-res/google-services/values/values.xml")


def synthetic_config():
    def client(package, variant):
        return {
            "client_info": {
                "android_client_info": {"package_name": package},
                "mobilesdk_app_id": f"1:123456789:android:{variant}",
            },
            "api_key": [{"current_key": f"synthetic-{variant}"}],
        }

    # Release first so selecting the first client cannot pass accidentally.
    return {"project_info": PROJECT, "client": [client(PACKAGE, "release"), client(PACKAGE + ".debug", "debug")]}


def verify_values(path):
    if not path.is_file() or path.resolve(strict=True) != path or path.stat().st_nlink != 1:
        raise ValueError
    resources = ET.parse(path).getroot()
    expected = {
        "gcm_defaultSenderId": PROJECT["project_number"],
        "project_id": PROJECT["project_id"],
        "google_app_id": "1:123456789:android:debug",
        "google_api_key": "synthetic-debug",
        "google_crash_reporting_api_key": "synthetic-debug",
    }
    if resources.tag != "resources" or resources.attrib or (resources.text or "").strip():
        raise ValueError
    for item in resources:
        if (item.tag != "string" or len(item) or (item.tail or "").strip() or item.get("translatable") != "false"
                or set(item.attrib) != {"name", "translatable"}
                or item.attrib["name"] not in expected or expected.pop(item.attrib["name"]) != item.text):
            raise ValueError
    if expected:
        raise ValueError


def revision(folder, sha):
    if not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=folder, stderr=subprocess.DEVNULL)
    if head.strip() != sha.encode():
        raise ValueError


def locked_environment(driver, work):
    # Match homesafe.gate's isolated homes and store. Never carry credentials
    # from the calling shell, or copy the imported project's build outputs.
    env = {key: os.environ[key] for key in ("PATH", "JAVA_HOME", "ANDROID_HOME", "ANDROID_SDK_ROOT",
                                           "LANG", "TMPDIR", "TANDOOR_CMDLINE_TOOLS", "RUNNER_OS") if key in os.environ}
    if "ANDROID_HOME" not in env and "ANDROID_SDK_ROOT" in env:
        env["ANDROID_HOME"] = env["ANDROID_SDK_ROOT"]
    if "JAVA_HOME" in env:
        java = str(Path(env["JAVA_HOME"]) / "bin")
        env["PATH"] = os.pathsep.join([java, *env.get("PATH", "").split(os.pathsep)])
    driver.isolate_build_home(env, work)
    (work / "android-home").mkdir(mode=0o700, exist_ok=True)
    env.update(TANDOOR_THREADS="2", TANDOOR_HEAP="3g",
               TANDOOR_STRICT_IMPORT="1", TANDOOR_STORE=str(work / "store"), TANDOOR_CACHE="off",
               ANDROID_USER_HOME=str(work / "android-home"), GRADLE_USER_HOME=str(work / "gradle-home"),
               GRADLE_OPTS="-Dorg.gradle.daemon=false")
    return env


def compare_locked(driver, source, sha, work):
    env = locked_environment(driver, work)
    # driver.checkout removes tracked models for reimport. Keep this clone intact.
    project = work / "locked"
    driver.run(source, env, ["git", "clone", "--quiet", "--local", "--shared", "--", str(source), str(project)],
               "clone locked model")
    revision(project, sha)
    imported = work / "project"
    if stage(imported, project) != "debug":
        raise ValueError
    if (project / "androidApp/google-services.json").read_bytes() != json.dumps(synthetic_config()).encode():
        raise ValueError
    lock = project / "tandoor.lock"
    before = lock.read_bytes()
    report = driver.tandoor(project, env, "build", "debug", ":androidApp", "--once", "--locked")
    if lock.is_symlink() or lock.read_bytes() != before or report.get("signed") is not True:
        raise ValueError
    verify_values(project / NATIVE.relative_to("project"))
    apk = project / ".tandoor/debug/androidApp/androidApp-debug.apk"
    if not apk.is_file() or (project / report["apk"]).resolve(strict=True) != apk:
        raise ValueError
    reference, = (work / "reference/androidApp/build/outputs/apk/debug").glob("*.apk")
    driver.compare(reference, apk, env)


def qualify(source, engine, sha):
    revision(source, sha)
    if not engine.is_absolute():
        raise ValueError
    revision(engine, ENGINE_SHA)
    # homesafe.py imports its sibling comparison drivers.
    sys.path.insert(0, str(engine / "tests"))
    try:
        driver = importlib.import_module("homesafe")
        if Path(driver.__file__).resolve(strict=True) != engine / "tests/homesafe.py":
            raise ValueError
        with TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            if work.is_relative_to(source):
                raise ValueError
            services = work / "synthetic.json"
            services.write_text(json.dumps(synthetic_config()))
            count = driver.gate(source, work, "debug", services, False)
            if type(count) is not int or count <= 0:
                raise ValueError
            for output in (GRADLE, NATIVE):
                verify_values(work / output)
            compare_locked(driver, source, sha, work)
            revision(source, sha)
            return count
    finally:
        sys.path.pop(0)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--sha", required=True)
    args = parser.parse_args(argv)
    try:
        # Do not forward private diagnostic paths, XML or exception text.
        with open(os.devnull, "w") as sink, redirect_stderr(sink), redirect_stdout(sink):
            count = qualify(Path.cwd(), args.engine, args.sha)
    except Exception:
        print("Synthetic Google Services debug comparison failed", file=sys.stderr)
        return 1
    print(f"Verified three debug resource sets, imported and locked APK comparisons and {count} matching host tests")
    return 0


if __name__ == "__main__":
    sys.exit(main())
