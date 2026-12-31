#!/usr/bin/env python3
"""Runs the iOS app's UI tests (iosApp/iosAppUITests) on a simulator of their own, against the fake Frigate.

  ./gradlew :fake-frigate:installDist
  xcodebuild build-for-testing -project iosApp/iosApp.xcodeproj -scheme iosApp -destination 'generic/platform=iOS Simulator' …
  scripts/ci/ios_ui_tests.py --out build/ios-ui-tests [--only testName] [--repeat 5]

The iOS job does the same after it has built the app (.github/actions/ios-tests-and-build). This makes a simulator, starts
the server on a free port and runs what was built, without a window; whatever happens, it then stops the server and deletes
the simulator. A test starts from a newly installed app: it asks for one over HTTP, as only the Mac can install.

In --out: summary.md, xcodebuild.log, fake-frigate.log, tests.xcresult and screenshots/. Needs Xcode with an iOS 26
simulator (the app has its native tab bar from there on) and a Java runtime.
"""
from __future__ import annotations  # the Mac's own Python is 3.9

import argparse
import http.server
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
PROJECT = ROOT / "iosApp/iosApp.xcodeproj"
APP = "com.meticulouscreations.homesafe.HomeSafe"
SIMULATOR = "HomeSafe UI tests"
OLDEST = (26, 0)  # iOS with the native tab bar
RUN_LIMIT_S = 1800  # 443 s on the Mac with three other builds beside it, 2 to 4 minutes on a quiet one
STOPS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)


def simctl(*arguments: str, check=True, timeout=180) -> str:
    done = subprocess.run(["xcrun", "simctl", *arguments], capture_output=True, text=True, timeout=timeout)
    if check and done.returncode:
        raise RuntimeError(f"simctl {arguments[0]}: {done.stderr.strip()}")
    return done.stdout


def version(runtime: dict) -> tuple[int, ...]:
    return tuple(int(part) for part in runtime["version"].split("."))


def choose(runtimes: list[dict]) -> tuple[str, str]:
    """The newest iOS that can run the tests, and the plainest iPhone of the newest generation it has."""
    usable = [r for r in runtimes if r.get("isAvailable") and r.get("platform", "iOS") == "iOS" and version(r) >= OLDEST]
    if not usable:
        raise RuntimeError(f"no simulator with iOS {OLDEST[0]} or later; install one with: xcodebuild -downloadPlatform iOS")
    runtime = max(usable, key=version)
    phones = [(int(m[1]), d["identifier"]) for d in runtime["supportedDeviceTypes"]
              if (m := re.fullmatch(r"iPhone (\d+)", d["name"]))]
    if not phones:
        raise RuntimeError(f"iOS {runtime['version']} has no numbered iPhone")
    return runtime["identifier"], max(phones)[1]


def abandoned(devices: dict[str, list[dict]], running) -> list[str]:
    """Simulators that a killed run left behind: named after a process that `running` says is gone."""
    return [d["udid"] for group in devices.values() for d in group
            if (m := re.fullmatch(re.escape(SIMULATOR) + r" (\d+)", d["name"])) and not running(int(m[1]))]


def is_running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def outcomes(tests: dict) -> list[tuple[str, str, float, str]]:
    """Each test's name, result, seconds and failure, from `xcresulttool get test-results tests`."""
    found = []

    def failures(node):
        here = [node["name"]] if node.get("nodeType") == "Failure Message" else []
        return here + [text for child in node.get("children", []) for text in failures(child)]

    def walk(node):
        if node.get("nodeType") == "Test Case":
            found.append((node["name"], node.get("result", "unknown"), node.get("durationInSeconds", 0.0), "\n".join(failures(node))))
        else:
            for child in node.get("children", []):
                walk(child)

    for node in tests.get("testNodes", []):
        walk(node)
    return found


def verdict(status: int, results: list[tuple[str, str, float, str]]) -> str | None:
    """Why the run failed, or None. xcodebuild also succeeds when it ran nothing, or skipped what it was to run."""
    wrong = [f"{name} {result.lower()}" for name, result, _, _ in results if result != "Passed"]
    if wrong:
        return ", ".join(wrong)
    if not results:
        return "no test ran"
    return f"xcodebuild ended with {status}" if status else None


def summary(results: list[tuple[str, str, float, str]], failed: str | None, seconds: float) -> str:
    lines = [f"iOS app UI tests: {'failed, ' + failed if failed else f'{len(results)} passed'} ({seconds:.0f} s with the simulator)", ""]
    for name, result, took, why in results:
        lines.append(f"- {name}: {result.lower()}, {took:.0f} s" + (f": {why.splitlines()[0]}" if why else ""))
    return "\n".join(lines) + "\n"


class Reinstaller(http.server.ThreadingHTTPServer):
    """Answers POST / by installing the app anew."""
    daemon_threads = True

    def __init__(self, device: str, app: Path):
        super().__init__(("127.0.0.1", 0), ReinstallRequest)
        self.device, self.app, self.lock = device, app, threading.Lock()
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def reinstall(self) -> None:
        with self.lock:
            simctl("terminate", self.device, APP, check=False)  # fails when it isn't running
            simctl("uninstall", self.device, APP)  # no error when it isn't there
            simctl("install", self.device, str(self.app))


class ReinstallRequest(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        try:
            self.server.reinstall()
            status, body = 200, b"installed"
        except Exception as error:
            status, body = 500, str(error).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


def start_server(command: Path, log: Path) -> tuple[subprocess.Popen, str]:
    """The fake Frigate on a port it picks itself, and the address that it says to sign in at."""
    with log.open("w") as out:
        server = subprocess.Popen([command, "--port", "0", "--host", "127.0.0.1", "--advertise", "localhost"],
                                  stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
    end = time.monotonic() + 60
    while time.monotonic() < end:
        if found := re.search(r"sign in at (http://\S+)", log.read_text()):
            return server, found[1]
        if server.poll() is not None:
            break
        time.sleep(0.1)
    stop(server)
    raise RuntimeError(f"the fake Frigate didn't start:\n{log.read_text()}")


def stop(process: subprocess.Popen) -> None:
    """Ends the process and whatever it started."""
    for sign in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(process.pid, sign)
            process.wait(10)
            return
        except (ProcessLookupError, PermissionError):  # already ended (macOS refuses a signal to a group of the dead)
            process.wait(10)
            return
        except subprocess.TimeoutExpired:
            continue


def built_app() -> Path:
    """Where `xcodebuild build-for-testing` put the app."""
    asked = subprocess.run(["xcodebuild", "-project", str(PROJECT), "-scheme", "iosApp", "-sdk", "iphonesimulator",
                            "-showBuildSettings", "-json"], capture_output=True, text=True)
    return product(json.loads(asked.stdout), "iosApp") if asked.returncode == 0 else sys.exit(asked.stderr)


def product(settings: list[dict], target: str) -> Path:
    found = next(s["buildSettings"] for s in settings if s["target"] == target)
    return Path(found["TARGET_BUILD_DIR"]) / found["FULL_PRODUCT_NAME"]


def run_tests(device: str, server: str, reset: str, out: Path, only: str | None) -> int:
    bundle = out / "tests.xcresult"
    command = ["xcodebuild", "test-without-building", "-project", str(PROJECT), "-scheme", "iosApp",
               "-destination", f"id={device}", "-parallel-testing-enabled", "NO", "-resultBundlePath", str(bundle),
               "-collect-test-diagnostics", "never",  # a minute of the simulator's own logs for each failure
               "-test-timeouts-enabled", "YES", "-maximum-test-execution-time-allowance", "360",
               f"-only-testing:iosAppUITests{f'/AppUITests/{only}' if only else ''}"]
    environment = os.environ | {"TEST_RUNNER_FAKE_FRIGATE_URL": server, "TEST_RUNNER_RESET_URL": reset}
    with (out / "xcodebuild.log").open("w") as log:
        tests = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env=environment, start_new_session=True)
        try:
            return tests.wait(RUN_LIMIT_S)
        except subprocess.TimeoutExpired:
            print(f"The tests took over {RUN_LIMIT_S} s and were stopped.")
            return 1
        finally:
            stop(tests)


def names(manifest: list[dict]) -> dict[str, str]:
    """What to call each exported picture and recording: its test, its place in it, and the name it was given there."""
    found = {}
    for test in manifest:
        shown = [a for a in test["attachments"] if a["exportedFileName"].endswith((".png", ".mp4"))]
        for place, a in enumerate(sorted(shown, key=lambda a: a["timestamp"]), 1):
            title = re.sub(r"_\d+_[0-9A-F-]{36}(?=\.\w+$)", "", a["suggestedHumanReadableName"])
            found[a["exportedFileName"]] = f"{test['testIdentifier'].split('/')[-1].removesuffix('()')}-{place:02}-{title}"
    return found


def export_screenshots(bundle: Path, to: Path) -> None:
    exported = subprocess.run(["xcrun", "xcresulttool", "export", "attachments", "--path", str(bundle), "--output-path", str(to)],
                              capture_output=True, text=True)
    if exported.returncode:
        return print(f"No screenshots: {exported.stderr.strip()}")
    keep = names(json.loads((to / "manifest.json").read_text()))
    for file in to.iterdir():
        if file.name in keep:
            file.rename(to / keep[file.name].replace("/", "-"))
        elif file.is_dir():
            shutil.rmtree(file)
        else:
            file.unlink()


def read_results(out: Path) -> list[tuple[str, str, float, str]]:
    bundle = out / "tests.xcresult"
    export_screenshots(bundle, out / "screenshots")
    tests = subprocess.run(["xcrun", "xcresulttool", "get", "test-results", "tests", "--path", str(bundle)], capture_output=True, text=True)
    return outcomes(json.loads(tests.stdout)) if tests.returncode == 0 else []


def one_run(device: str, app: Path, fake: Path, out: Path, only: str | None) -> bool:
    out.mkdir(parents=True)
    began = time.monotonic()
    server, address = start_server(fake, out / "fake-frigate.log")
    try:
        with Reinstaller(device, app) as reinstaller:
            try:
                status = run_tests(device, address, f"http://localhost:{reinstaller.server_port}/", out, only)
            finally:
                reinstaller.shutdown()
    finally:
        stop(server)
    results = read_results(out)
    failed = verdict(status, results)
    text = summary(results, failed, time.monotonic() - began)
    (out / "summary.md").write_text(text)
    print(text, flush=True)
    if failed:
        print("\n".join(why for *_, why in results if why) or (out / "xcodebuild.log").read_text()[-5000:], flush=True)
    return not failed


def end(number: int, _) -> None:
    """A cancelled job, too, cleans up. GitHub sends a second signal soon after the first; that one mustn't cut it short."""
    for other in STOPS:
        signal.signal(other, signal.SIG_IGN)
    sys.exit(128 + number)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, required=True, help="a directory for the results, emptied first")
    parser.add_argument("--fake", type=Path, default=ROOT / "fake-frigate/build/install/fake-frigate/bin/fake-frigate")
    parser.add_argument("--only", help="one test's name")
    parser.add_argument("--repeat", type=int, default=1, help="runs in a row, all on the one simulator")
    parser.add_argument("--device", help="the id of a simulator to use and leave on, instead of a new one; HomeSafe on it is removed")
    arguments = parser.parse_args()
    for number in STOPS:
        signal.signal(number, end)
    shutil.rmtree(arguments.out, ignore_errors=True)

    for left in abandoned(json.loads(simctl("list", "devices", "-j"))["devices"], is_running):
        simctl("delete", left, check=False)
    app = built_app()
    if not app.is_dir():
        sys.exit(f"{app} isn't there; build it first (see --help)")
    began = time.monotonic()
    device = arguments.device
    if not device:
        runtime, phone = choose(json.loads(simctl("list", "runtimes", "-j"))["runtimes"])
        print(f"{phone.rsplit('.', 1)[1]} on {runtime.rsplit('.', 1)[1]}", flush=True)
        device = simctl("create", f"{SIMULATOR} {os.getpid()}", phone, runtime).strip()
    try:
        simctl("boot", device, check=not arguments.device)  # an error when it is on already
        simctl("bootstatus", device, timeout=900)  # 221 s on a Mac of GitHub's, a minute on ours
        # A new device's first keyboard is a page about typing by sliding, over the whole of the keyboard.
        simctl("spawn", device, "defaults", "write", "com.apple.keyboard.preferences", "DidShowContinuousPathIntroduction", "-bool", "true")
        print(f"The simulator started in {time.monotonic() - began:.0f} s", flush=True)
        passed = [one_run(device, app, arguments.fake, arguments.out / (f"run-{n}" if arguments.repeat > 1 else "results"), arguments.only)
                  for n in range(1, arguments.repeat + 1)]
    finally:
        if not arguments.device:
            simctl("shutdown", device, check=False)
            simctl("delete", device, check=False)
    print(f"{sum(passed)} of {len(passed)} runs passed")
    return 0 if all(passed) else 1


if __name__ == "__main__":
    sys.exit(main())
