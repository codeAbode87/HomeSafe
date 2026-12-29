"""Verify the locked Android CLI inputs before running any agent journeys."""
import io
import json
import os
from pathlib import Path
import subprocess

from scripts.ci import tandoor_benchmark_server as server
from scripts.ci import tandoor_device_apks as device
from scripts.ci import tandoor_preview as preview


APK = Path(".tandoor/debug/androidApp/androidApp-debug.apk")
APP_ID = "com.meticulouscreations.homesafe.debug"


def verify_app(report):
    root = Path.cwd()
    if report["ok"] is not True or report["signed"] is not True:
        raise ValueError("expected signed debug build")
    path = device.apk(root, report, "apk", "androidApp")
    if path != root / APK or (root / APK).is_symlink():
        raise ValueError("unexpected debug APK")
    tools = Path(os.environ["ANDROID_HOME"]) / "build-tools/36.0.0"
    subprocess.run([tools / "apksigner", "verify", path], check=True, timeout=60)
    badging = subprocess.check_output([tools / "aapt2", "dump", "badging", path], timeout=60)
    if not badging.startswith(f"package: name='{APP_ID}' ".encode()):
        raise ValueError("unexpected journey application ID")
    return path


def build(module, *args):
    return subprocess.check_output(
        ["tandoor", "build", module, *args, "--locked", "--once", "--json"], timeout=1200
    )


def prepare():
    if os.environ["APKSIM_IMAGE"] != preview.APKSIM_IMAGE:
        raise ValueError("use the same apksim image for the smoke and the journeys")
    app = build(":androidApp", "--variant", "debug")
    helper = build(":fake-frigate", "--runtime-classpath")
    subprocess.run(["git", "diff", "--exit-code", "--quiet", "HEAD", "--",
                    "tandoor.lock", "tandoor.xdl", "**/tandoor.xdl"], check=True)
    cp = server.classpath(io.BytesIO(helper))
    verified = verify_app(json.loads(app))
    preview.check_container(verified, "journey", dict(os.environ), notifications=False)
    # Keep runner-local paths out of both CI logs and the uploaded results.
    with (Path(os.environ["TMPDIR"]) / "server.classpath").open("x") as output:
        output.write(cp)
    print("Verified signed debug APK, offline first frame and locked fake Frigate classpath")


if __name__ == "__main__":
    prepare()
