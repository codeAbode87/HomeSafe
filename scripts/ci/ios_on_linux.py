#!/usr/bin/env python3
"""Runs HomeSafe's simulator builds on apksim's Linux iOS runner (github.com/aglose/apksim-ios-lab): every iOS test, and
the app itself. ios-on-linux-nightly.yml does this with the lab as it is that day, so that a change there that breaks a
large Compose Multiplatform app shows up. Apple's simulator stays what a pull request is judged by.

  ios_on_linux.py IMAGE --tests app/build/bin/iosSimulatorArm64/allDebugTest --app HomeSafe.app --out build/ios-on-linux

IMAGE is the runner's Docker image. Needs Docker on arm64 and Python, and nothing of Apple's. In --out: summary.md,
results.json, a log of each part, and app.png, the app's drawer. No container has a network but the app's, whose control
port is published to this machine alone; the runner refuses the app itself the network.
"""
import argparse
import concurrent.futures
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ElementTree

STRINGS = Path(__file__).resolve().parents[2] / "resources/src/commonMain/composeResources/values"
SCREEN_TESTS = ".uitest."  # each draws a screen, and takes as long as some thirty of the others
ONLY_IN_DRAWER = "weather_drawer_subtitle"
UNESCAPED = {"n": "\n", "r": "\r", "'": "'", "|": "|", "[": "[", "]": "]"}


def package(tests: Path, to: Path) -> Path:
    """Kotlin/Native's test executable as the .app that the runner takes, with the resources that Compose looks for beside it."""
    app = to / "HomeSafeTests.app"
    shutil.copytree(tests, app, ignore=shutil.ignore_patterns("*.dSYM"))
    (app / "all.kexe").chmod(0o755)  # an artifact's download forgets it
    with (app / "Info.plist").open("wb") as f:
        plistlib.dump({"CFBundleExecutable": "all.kexe", "CFBundleIdentifier": "com.meticulouscreations.homesafe.tests",
                       "CFBundleName": "HomeSafeTests", "CFBundlePackageType": "APPL", "CFBundleVersion": "1",
                       "MinimumOSVersion": "15.0"}, f)
    return app


def container(image: str, app: Path, *options: str, arguments=(), docker=()) -> list[str]:
    return ["docker", "run", "--rm", "--init", "-v", f"{app.resolve()}:/apps/{app.name}:ro", *docker, image,
            "--headless", "--no-network", *options, f"/apps/{app.name}", *(["--", *arguments] if arguments else [])]


def listed(output: str) -> dict[str, list[str]]:
    """The tests of each class, as --ktest_list_tests prints them."""
    classes, tests = {}, None
    for line in output.splitlines():
        if re.fullmatch(r"[\w.$]+\.", line):
            tests = classes.setdefault(line[:-1], [])
        elif tests is not None and re.match(r"  \S", line):
            tests.append(line.strip())
    return {name: tests for name, tests in classes.items() if tests}


def split(classes: dict[str, list[str]], count: int) -> list[list[str]]:
    """The classes in parts that take about as long as each other."""
    parts = [[0, []] for _ in range(count)]
    weight = {name: len(tests) * (30 if SCREEN_TESTS in name else 1) for name, tests in classes.items()}
    for name in sorted(classes, key=lambda name: (-weight[name], name)):
        part = min(parts, key=lambda part: part[0])
        part[0] += weight[name]
        part[1].append(name)
    return [sorted(names) for _, names in parts if names]


def outcomes(output: str) -> dict[str, str]:
    """What became of each test, from the lines that --ktest_logger=TEAMCITY writes: passed, ignored, or why it failed."""
    found, suite = {}, ""
    for kind, rest in re.findall(r"^##teamcity\[(\w+) (.*)\]$", output, re.M):
        values = {key: re.sub(r"\|(.)", lambda m: UNESCAPED.get(m[1], m[0]), value)
                  for key, value in re.findall(r"(\w+)='((?:[^'|]|\|.)*)'", rest)}
        name = f"{suite}.{values.get('name')}"
        if kind == "testSuiteStarted":
            suite = values["name"]
        elif kind == "testStarted":
            found[name] = "the run ended during this test"
        elif kind == "testFailed":
            found[name] = "\n".join(filter(None, [values.get("message"), values.get("details")])) or "failed"
        elif kind == "testIgnored":
            found[name] = "ignored"
        elif kind == "testFinished" and found.get(name) == "the run ended during this test":
            found[name] = "passed"
    return found


def run_part(image: str, app: Path, names: list[str], log: Path, seconds: int) -> tuple[dict[str, str], int]:
    arguments = ["--ktest_logger=TEAMCITY", "--ktest_gradle_filter=" + ",".join(f"{name}.*" for name in names)]
    with log.open("wb") as f:
        status = subprocess.run(container(image, app, "--timeout", str(seconds), arguments=arguments, docker=["--network", "none"]),
                                stdout=f, stderr=subprocess.STDOUT).returncode
    return outcomes(log.read_text(errors="replace")), status


def run_tests(image: str, app: Path, out: Path, parts: int, seconds: int) -> tuple[dict[str, str], list[str]]:
    """Every test's outcome, and what else went wrong."""
    listing = subprocess.run(container(image, app, "--timeout", "120", arguments=["--ktest_list_tests"], docker=["--network", "none"]),
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    (out / "list.log").write_text(listing.stdout)
    classes = listed(listing.stdout)
    if listing.returncode or not classes:
        return {}, [f"The test executable did not list its tests (exit {listing.returncode}, list.log)."]
    shards = split(classes, parts)
    results, problems = {}, []
    with concurrent.futures.ThreadPoolExecutor(len(shards)) as pool:
        runs = [pool.submit(run_part, image, app, names, out / f"tests-{i}.log", seconds) for i, names in enumerate(shards)]
        for i, run in enumerate(runs):
            found, status = run.result()
            results.update(found)
            if status and set(found.values()) <= {"passed", "ignored"}:
                problems.append(f"Part {i} ended with exit {status} although no test of it failed (tests-{i}.log).")
    for name in (f"{owner}.{test}" for owner, tests in classes.items() for test in tests):
        results.setdefault(name, "never ran")
    return results, problems


def string(key: str) -> str:
    """The English words of a string resource, so that this doesn't break when a screen is reworded."""
    for path in sorted(STRINGS.glob("*.xml")):
        for entry in ElementTree.parse(path).getroot().iter("string"):
            if entry.get("name") == key:
                return entry.text
    raise KeyError(f"No string resource is called {key}")


class Control:
    """The runner's control channel: a line there, an answer back."""

    def __init__(self, port: int, seconds: float = 60):
        end = time.monotonic() + seconds
        while True:  # Docker takes connections before the runner does, and drops them
            try:
                self.socket = socket.create_connection(("127.0.0.1", port), timeout=60)
                self.file = self.socket.makefile("rw", encoding="utf-8")
                self("ping")
                return
            except OSError:
                if time.monotonic() > end:
                    raise
                time.sleep(0.25)

    def __call__(self, command: str) -> str:
        self.file.write(command + "\n")
        self.file.flush()
        answer = self.file.readline()
        if not answer:
            raise ConnectionError(f"The runner hung up at `{command}`")
        return answer.rstrip("\n")


def drive(control, screenshot: str) -> list[str]:
    """Opens the drawer from the sign-in screen, as somebody without a server would. Returns what went wrong."""
    problems = []

    def shows(key: str, seconds: float = 20) -> bool:
        words, end = string(key), time.monotonic() + seconds
        while words not in (nodes := control("nodes")):
            if time.monotonic() > end:
                problems.append(f"“{words}” never came on the screen, which had: {nodes[:600]}")
                return False
            time.sleep(0.25)
        return True

    if shows("connection_connect") and shows("connection_all_apps"):
        if string(ONLY_IN_DRAWER) in control("nodes"):
            problems.append(f"“{string(ONLY_IN_DRAWER)}” is on the sign-in screen too, so it can't tell that the drawer opened")
        elif not (tapped := control(f"tap-text {string('connection_all_apps')}")).startswith("tapped"):
            problems.append(f"The drawer's button could not be tapped: {tapped}")
        else:
            shows(ONLY_IN_DRAWER)
    control("settle 5000")
    if (answer := control(f"shot {screenshot}")) != "ok":
        problems.append(f"No screenshot: {answer}")
    if (gaps := control("gaps")) != "none":
        problems.append(f"The app used what the runner does not have: {gaps}")
    return problems


def run_app(image: str, app: Path, out: Path, port: int) -> list[str]:
    log = out / "app.log"
    name = f"ios-on-linux-{os.getpid()}"
    command = container(image, app, "--timeout", "180", "--control", "7600", "--control-bind", "0.0.0.0",
                        docker=["--name", name, "-p", f"127.0.0.1:{port}:7600", "-v", f"{out.resolve()}:/out"])
    with log.open("wb") as f:
        process = subprocess.Popen(command, stdout=f, stderr=subprocess.STDOUT)
        try:
            control = Control(port)
            problems = drive(control, "/out/app.png")
            control("quit")
            if status := process.wait(30):
                problems.append(f"The app ended with exit {status}.")
        except (OSError, subprocess.TimeoutExpired) as error:
            problems = [f"{type(error).__name__}: {error}"]
        finally:
            if process.poll() is None:
                subprocess.run(["docker", "kill", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                process.wait()
    return [f"{problem} (app.log)" for problem in problems]


def summary(results: dict[str, str], problems: list[str], app: list[str]) -> str:
    bad = {name: why for name, why in sorted(results.items()) if why not in ("passed", "ignored")}
    ignored = sum(why == "ignored" for why in results.values())
    lines = [f"**Tests:** {sum(why == 'passed' for why in results.values())} passed, {len(bad)} failed, {ignored} ignored", ""]
    lines += [f"- {problem}" for problem in problems]
    for name, why in list(bad.items())[:40]:
        lines.append(f"- `{name}`: {(why.strip() or 'failed').splitlines()[0][:300]}")
    if len(bad) > 40:
        lines.append(f"- and {len(bad) - 40} more, in results.json")
    lines += ["", f"**The app:** {'opened its drawer, with nothing missing' if not app else 'failed'}", ""]
    return "\n".join(lines + [f"- {problem}" for problem in app]) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("image")
    parser.add_argument("--tests", type=Path, required=True, help="the folder with all.kexe and compose-resources")
    parser.add_argument("--app", type=Path, required=True, help="the app that xcodebuild made for the simulator")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--parts", type=int, default=os.cpu_count() or 4, help="how many test processes at once")
    parser.add_argument("--timeout", type=int, default=2400, help="seconds that each may take")
    parser.add_argument("--port", type=int, default=7600)
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    app = run_app(args.image, args.app, args.out, args.port)  # first, while nothing else keeps the machine busy
    with tempfile.TemporaryDirectory(dir=args.out) as folder:
        results, problems = run_tests(args.image, package(args.tests, Path(folder)), args.out, args.parts, args.timeout)
    (args.out / "results.json").write_text(json.dumps(results, indent=1, sort_keys=True))
    report = summary(results, problems, app)
    (args.out / "summary.md").write_text(report)
    print(report)
    return int(bool(app or problems) or any(why not in ("passed", "ignored") for why in results.values()))


if __name__ == "__main__":
    sys.exit(main())
