"""Compare debug APKs when Google Services only defines a release client."""
import argparse
from contextlib import redirect_stderr, redirect_stdout
import importlib
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

from scripts.ci import tandoor_debug_services as services
from scripts.ci import tandoor_preview as preview
from scripts.ci.tandoor_services_locked import stage_locked
from scripts.ci.tandoor_services_overlay import _model


CONFIG = Path("androidApp/google-services.json")
APK = Path(".tandoor/debug/androidApp/androidApp-debug.apk")
KEYS = (
    b"google_app_id", b"google_api_key", b"google_crash_reporting_api_key", b"gcm_defaultSenderId",
    b"project_id", b"google_storage_bucket", b"firebase_database_url", b"default_web_client_id",
    b"google_maps_key", b"ga_trackingId",
)


def _inspect(driver, env, path, digest):
    if not path.is_file() or path.resolve(strict=True) != path:
        raise ValueError
    tools = Path(env["ANDROID_HOME"]) / "build-tools/36.0.0"
    certs = driver.run(path.parent, env, [tools / "apksigner", "verify", "--verbose", "--print-certs", path], "signer")
    if preview.parse_signer(certs, "debug") != digest:
        raise ValueError
    table = driver.run(path.parent, env, [tools / "aapt2", "dump", "resources", path], "resources")
    if not re.search(rb"(?m)^\s*resource 0x[0-9a-fA-F]+\s+(?:[\w.]+:)?string/", table):
        raise ValueError
    if any(re.search(rb"\bstring/" + key + rb"\b", table) for key in KEYS):
        raise ValueError


def _compare(driver, source, sha, work):
    env = services.locked_environment(driver, work)
    config = services.synthetic_config()
    config["client"] = [c for c in config["client"]
                        if c["client_info"]["android_client_info"]["package_name"] == services.PACKAGE]
    if len(config["client"]) != 1:
        raise ValueError
    fixture = work / "release-only.json"
    fixture.write_text(json.dumps(config))
    reference, project = work / "reference", work / "project"
    # checkout removes the model for the Gradle reference. Keep the committed
    # model in a separate clone for the native build, without importing again.
    driver.checkout(source, reference, env, fixture)
    driver.run(source, env, ["git", "clone", "--quiet", "--local", "--shared", "--", str(source), str(project)],
               "clone locked model")
    for root in (reference, project):
        services.revision(root, sha)
    before = _model(project)
    if stage_locked(reference, project) != "unmatched" or os.path.lexists(project / CONFIG):
        raise ValueError
    digest = preview.export_debug_keystore_sha256(project / preview.DEBUG_KEYSTORE_REL, env)
    log = driver.run(reference, env, ["./gradlew", "--no-daemon", "--no-scan", "--no-build-cache",
                                      "--console=plain", ":androidApp:processDebugGoogleServices",
                                      ":androidApp:assembleDebug"], "Gradle assembly")
    task = b"> Task :androidApp:processDebugGoogleServices"
    if [line.strip() for line in log.splitlines() if line.strip().startswith(task)] != [task + b" SKIPPED"]:
        raise ValueError
    if (reference / CONFIG).read_bytes() != fixture.read_bytes():
        raise ValueError
    gradle_apk, = (reference / "androidApp/build/outputs/apk/debug").glob("*.apk")
    report = driver.tandoor(project, env, "build", "debug", ":androidApp", "--once", "--locked")
    if report["signed"] is not True or (project / report["apk"]).resolve(strict=True) != project / APK:
        raise ValueError
    if os.path.lexists(project / CONFIG) or any(
            (project / name).is_symlink() or (project / name).read_bytes() != data for name, data in before.items()):
        raise ValueError
    for folder in (work / services.GRADLE.parents[1], work / services.NATIVE.parents[1]):
        if folder.is_symlink() or (folder.exists() and any(folder.rglob("*.xml"))):
            raise ValueError
    for apk in (gradle_apk, project / APK):
        _inspect(driver, env, apk, digest)
    driver.compare(gradle_apk, project / APK, env)


def qualify(source, engine, sha):
    services.revision(source, sha)
    if not engine.is_absolute():
        raise ValueError
    services.revision(engine, services.ENGINE_SHA)
    sys.path.insert(0, str(engine / "tests"))
    try:
        driver = importlib.import_module("homesafe")
        if Path(driver.__file__).resolve(strict=True) != engine / "tests/homesafe.py":
            raise ValueError
        with TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            if work.is_relative_to(source):
                raise ValueError
            _compare(driver, source, sha, work)
            services.revision(source, sha)
    finally:
        sys.path.pop(0)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--sha", required=True)
    args = parser.parse_args(argv)
    try:
        with open(os.devnull, "w") as sink, redirect_stderr(sink), redirect_stdout(sink):
            qualify(Path.cwd(), args.engine, args.sha)
    except Exception:
        print("Unmatched Google Services comparison failed", file=sys.stderr)
        return 1
    print("Verified the Gradle skip and matching signed debug APKs without Google Services resources")
    return 0


if __name__ == "__main__":
    sys.exit(main())
