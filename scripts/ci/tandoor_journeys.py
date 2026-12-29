"""Verify the locked Android CLI inputs before running any agent journeys.

`--local` is scripts/journeys.sh build: the same locked APK and fake Frigate for a developer's machine.
"""
import argparse
import io
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess

from scripts.ci import tandoor_benchmark_server as server
from scripts.ci import tandoor_device_apks as device
from scripts.ci import tandoor_preview as preview
from scripts.ci import tandoor_previews as previews
from scripts.ci import tandoor_startup_server as startup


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
    return cp


def model(head):
    root = Path.cwd()
    tmp = Path(os.environ["TMPDIR"])
    runtime = tmp / "runtime"
    launcher = root / startup.LAUNCHER
    if (not re.fullmatch(r"[a-f0-9]{40}", head)
            or tmp.resolve(strict=True) != tmp or not tmp.is_dir() or tmp.stat().st_mode & 0o077
            or not str(tmp).isprintable() or os.pathsep in str(tmp) or tmp.is_relative_to(root)
            or launcher.parent.resolve() != launcher.parent
            or any(os.path.lexists(path) for path in (root / ".tandoor", runtime, launcher))):
        raise ValueError("expected fresh model journey inputs")
    startup.check_revision(root, os.environ, head)
    entries = [Path(entry) for entry in prepare().split(os.pathsep)]
    startup.check_revision(root, os.environ, head)
    # Both Nines plans start their own server, with scene-specific arguments.
    # Install precisely the validated runtime, outside the uploaded reports.
    startup.install(entries, runtime, launcher)
    print("Verified model journey APK and installed locked fake Frigate")


def local():
    """Builds both and puts the fake Frigate where the journey models start it, replacing the last build's."""
    root = Path.cwd()
    os.environ.setdefault("TANDOOR_STORE", str(Path.home() / ".cache/tandoor"))
    os.environ.setdefault("GRADLE_USER_HOME", str(Path.home() / ".gradle"))
    app = verify_app(json.loads(build(":androidApp", "--variant", "debug")))
    entries = server.classpath(io.BytesIO(build(":fake-frigate", "--runtime-classpath"))).split(os.pathsep)
    launcher = root / startup.LAUNCHER
    jars = launcher.parents[1] / "tandoor"
    shutil.rmtree(jars, ignore_errors=True)
    jars.mkdir(parents=True)
    # Copies, so that a later build can't change a server that is running. Numbered: names may repeat.
    copies = [shutil.copyfile(entry, jars / f"{index:04}.jar") for index, entry in enumerate(entries)]
    launcher.parent.mkdir(exist_ok=True)
    staged = launcher.with_name("fake-frigate.new")
    java = Path(os.environ["JAVA_HOME"]) / "bin/java"
    staged.write_text(f"#!/bin/sh\nexec {shlex.quote(str(java))} -cp {shlex.quote(os.pathsep.join(map(str, copies)))} "
                      f'{startup.MAIN} "$@"\n')
    staged.chmod(0o755)
    staged.replace(launcher)
    print(f"{app}\n{launcher}")


def main(argv=None):
    parser = argparse.ArgumentParser(allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--model-head")
    mode.add_argument("--local", action="store_true")
    args = parser.parse_args(argv)
    if args.local:
        try:
            local()
        except subprocess.CalledProcessError as error:
            if error.cmd[0] != "tandoor" or not error.output:
                raise
            raise SystemExit("Tandoor's build failed:\n" + previews.problems(json.loads(error.output))) from None
        return
    if args.model_head is not None:
        try:
            model(args.model_head)
        except Exception:
            raise SystemExit("Model journey preparation failed") from None
        return
    cp = prepare()
    # Keep runner-local paths out of both CI logs and the uploaded results.
    with (Path(os.environ["TMPDIR"]) / "server.classpath").open("x") as output:
        output.write(cp)
    print("Verified signed debug APK, offline first frame and locked fake Frigate classpath")


if __name__ == "__main__":
    main()
