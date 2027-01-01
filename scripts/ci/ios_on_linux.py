#!/usr/bin/env python3
"""Runs HomeSafe's simulator builds on apksim's Linux iOS runner (github.com/aglose/apksim-ios-lab): the Kotlin/Native iOS tests and
journeys through the app itself. ios-on-linux-nightly.yml does this with the lab as it is that day, so that a change there that breaks a
large Compose Multiplatform app shows up. Apple's simulator stays what a pull request is judged by.

  ./gradlew :fake-frigate:installDist
  ios_on_linux.py IMAGE --tests app/build/bin/iosSimulatorArm64/allDebugTest --app HomeSafe.app --out build/ios-on-linux

Use --xcuitest iosAppUITests.xctest instead of --tests to run the five Swift UI tests separately, in a new --out directory.

IMAGE is the runner's Docker image. Needs Docker on arm64 and Python, and nothing of Apple's. In --out: summary.md,
results.json, a log of each part and of each journey, and a picture of each step.

Each journey launches the app anew. No container has a network. For the journeys that sign in, the fake Frigate runs in
a container of its own, and the app in that container's network, which is a loopback and nothing else: the fake is all
that the app can reach, whatever address it was built with.
"""
import argparse
import concurrent.futures
import contextlib
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ElementTree

ROOT = Path(__file__).resolve().parents[2]
STRINGS = ROOT / "resources/src/commonMain/composeResources/values"
SCREEN_TESTS = ".uitest."  # each draws a screen, and takes as long as some thirty of the others
NAME = f"hsj-{os.getpid()}"  # what the name of every container starts with, so that all of them can be removed
JAVA = "eclipse-temurin:21-jre@sha256:29a28010cbba870b62ada5c495c258393aef8476c9ba886059de4901024bbd6b"
IOS = "26.0"  # from which on the app has SwiftUI's tab bar, and not one that it draws itself (ContentView.swift)
SERVER = "http://localhost:8971"  # the fake Frigate, with its login and its cameras (FakeFrigateState)
USERNAME, PASSWORD = "admin", "correct-horse"
CAMERAS = ("Back Yard", "Driveway", "Front Door")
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


def container(name: str, image: str, app: Path, *options: str, arguments=(), docker=("--network", "none")) -> list[str]:
    return ["docker", "run", "--rm", "--init", "--name", f"{NAME}-{name}", "-v", f"{app.resolve()}:/apps/{app.name}:ro",
            *docker, image, "--headless", *options, f"/apps/{app.name}", *(["--", *arguments] if arguments else [])]


def remove_containers():
    names = subprocess.run(["docker", "ps", "-aq", "--filter", f"name=^/?{NAME}-"], stdout=subprocess.PIPE, text=True).stdout.split()
    if names:
        subprocess.run(["docker", "rm", "-f", *names], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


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
    # Docker forwards the two streams independently. A diagnostic mixed into stdout can split
    # a TeamCity event, losing either a failure or the notification that a test finished.
    with log.open("wb") as f, log.with_suffix(".stderr.log").open("wb") as diagnostics:
        status = subprocess.run(container(log.stem, image, app, "--no-network", "--timeout", str(seconds), arguments=arguments),
                                stdout=f, stderr=diagnostics).returncode
    return outcomes(log.read_text(errors="replace")), status


def run_tests(image: str, app: Path, out: Path, parts: int, seconds: int) -> tuple[dict[str, str], list[str]]:
    """Every test's outcome, and what else went wrong."""
    with (out / "list.stderr.log").open("wb") as diagnostics:
        listing = subprocess.run(container("list", image, app, "--no-network", "--timeout", "120", arguments=["--ktest_list_tests"]),
                                 stdout=subprocess.PIPE, stderr=diagnostics, text=True, errors="replace")
    (out / "list.log").write_text(listing.stdout)
    classes = listed(listing.stdout)
    if listing.returncode or not classes:
        return {}, [f"The test executable did not list its tests (exit {listing.returncode}, list.log and list.stderr.log)."]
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


def resource(kind: str, key: str) -> ElementTree.Element:
    for path in sorted(STRINGS.glob("*.xml")):
        for entry in ElementTree.parse(path).getroot().iter(kind):
            if entry.get("name") == key:
                return entry
    raise KeyError(f"No {kind} resource is called {key}")


def filled(words: str, arguments) -> str:
    return re.sub(r"%(\d+)\$[sd]", lambda m: str(arguments[int(m[1]) - 1]), words)


def string(key: str, *arguments) -> str:
    """The English words of a string resource, so that this doesn't break when a screen is reworded."""
    return filled(resource("string", key).text, arguments)


def plural(key: str, quantity: int, *arguments) -> str:
    items = {item.get("quantity"): item.text for item in resource("plurals", key)}
    return filled(items["one" if quantity == 1 else "other"], arguments)


class Failed(Exception):
    """What a journey found wrong."""


# Runs in the app's container, as nothing outside of it reaches its loopback: a line in, a line back. In bash, as the
# runner's image has little else. It ends with the app: whoever waits for an answer then hears that there is none.
RELAY = "exec 3<>/dev/tcp/127.0.0.1/7600 || exit; cat <&0 >&3 & cat <&3; kill $!"


class Control:
    """The runner's control channel: a line there, an answer back."""

    def __init__(self, name: str, app: subprocess.Popen, seconds: float = 60):
        end = time.monotonic() + seconds
        while True:  # the container starts before the runner listens
            self.relay = subprocess.Popen(["docker", "exec", "-i", name, "bash", "-c", RELAY], stdin=subprocess.PIPE,
                                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
            try:
                if (answer := self("ping")) == "pong":
                    return
                raise ConnectionError(f"Not the runner's answer: {answer}")  # Docker puts its own errors here, too
            except OSError:
                self.close()
                if app.poll() is not None or time.monotonic() > end:
                    raise
                time.sleep(0.25)

    def __call__(self, command: str) -> str:
        try:
            self.relay.stdin.write(command + "\n")
            self.relay.stdin.flush()
        except BrokenPipeError:
            pass
        answer = self.relay.stdout.readline()
        if not answer:
            raise ConnectionError(f"The app ended, or the runner no longer answered, at `{command}`")
        return answer.rstrip("\n")

    def close(self):
        self.relay.kill()
        self.relay.communicate()


@dataclass(frozen=True)
class Node:
    left: int
    top: int
    right: int
    bottom: int
    offscreen: bool
    values: dict

    def is_(self, what: str) -> bool:
        """`what` is an id after a #, or else all the words of the node, or what is typed in it."""
        if what.startswith("#"):
            return self.values.get("id") == what[1:]
        return what in (self.values.get("text"), self.values.get("desc"))


def nodes(answer: str) -> list[Node]:
    """What `nodes ids` answers: [left,top,right,bottom] flags name="value" ... ; for each."""
    found = []
    for *edges, flags, values in re.findall(r'\[(-?\d+),(-?\d+),(-?\d+),(-?\d+)\] ((?:[\w-]+ )*)((?:[\w-]+="(?:[^"\\]|\\.)*" )*); ?', answer):
        named = {name: re.sub(r"\\(.)", lambda m: UNESCAPED.get(m[1], m[1]) if m[1] in "nr" else m[1], value)
                 for name, value in re.findall(r'([\w-]+)="((?:[^"\\]|\\.)*)"', values)}
        found.append(Node(*map(int, edges), "offscreen" in flags.split(), named))
    return found


class Screen:
    """The app as somebody who looks at it and touches it has it. What doesn't happen raises Failed."""

    def __init__(self, control, pictures: str, seconds: float = 20):
        self.control, self.pictures, self.seconds = control, pictures, seconds
        self.gaps = set()

    def nodes(self) -> list[Node]:
        return [node for node in nodes(self.control("nodes ids") + " ") if not node.offscreen]

    def until_right(self, wrong):
        """Looks until `wrong` finds nothing wrong with the nodes any more."""
        end = time.monotonic() + self.seconds
        while problem := wrong(now := self.nodes()):
            if time.monotonic() > end:
                raise Failed(f"{problem}. The screen had: {words(now)}")
            time.sleep(0.2)

    def shows(self, *wanted: str, gone=()):
        self.until_right(lambda now: "; ".join([f"“{what}” never came" for what in wanted if not has(now, what)]
                                               + [f"“{what}” never went" for what in gone if has(now, what)]))

    def turns(self, action, to, away_from):
        """Does what should bring `to` on the screen and take `away_from` off it. Neither would tell anything about the
        action if it was so before, which fails as well."""
        now = self.nodes()
        if early := [what for what in to if has(now, what)]:
            raise Failed(f"{quoted(early)} was on the screen before, and can't tell that anything opened")
        if absent := [what for what in away_from if not has(now, what)]:
            raise Failed(f"{quoted(absent)} was not on the screen before, and can't tell that anything closed")
        action()
        self.shows(*to, gone=away_from)

    def tap(self, what: str):
        """Taps the middle of what is there, once it stands still. The whole screen may never do that: a camera that
        connects keeps moving."""
        before = None
        end = time.monotonic() + self.seconds
        while (node := next((node for node in self.nodes() if node.is_(what)), None)) is None or node != before:
            if time.monotonic() > end:
                raise Failed(f"“{what}” never came to a place to be tapped at. The screen had: {words(self.nodes())}")
            before = node
            time.sleep(0.15)
        if (answer := self.control(f"tap {(node.left + node.right) // 2} {(node.top + node.bottom) // 2}")) != "ok":
            raise Failed(f"“{what}” could not be tapped: {answer}")

    def tap_tab(self, title: str):
        """Taps a tab of the system's own tab bar: only that is made of UITabBarButtons, and the one that Compose draws below
        iOS 26 has the same words."""
        if not (button := re.search(rf'\bUITabBarButton @(\d+),(\d+) (\d+)x(\d+) [^;]*?a11y="{title}"', self.control("viewtree"))):
            raise Failed(f"The system's tab bar has no “{title}”. The screen had: {words(self.nodes())}")
        left, top, width, height = map(int, button.groups())
        if (answer := self.control(f"tap {left + width // 2} {top + height // 2}")) != "ok":
            raise Failed(f"The tab “{title}” could not be tapped: {answer}")

    def scroll_to(self, what: str):
        width, height = map(int, re.match(r"(\d+)x(\d+)", self.control("display")).groups())
        for _ in range(5):
            if has(self.nodes(), what):
                return
            self.control(f"swipe {width // 2} {height * 45 // 100} {width // 2} {height * 15 // 100} 300")
            self.control("settle 2000")
        self.shows(what)

    def next_field(self):
        """The keyboard's Next. It covers the fields below the one that it types in."""
        if (answer := self.control("key ENTER")) != "ok":
            raise Failed(f"The keyboard's Next: {answer}")
        self.control("settle 2000")

    def fill(self, field: str, text: str, reads: str = None):
        """Types in the field that has the focus, which has to be this one."""
        if (answer := self.control(f"type {text}")) != "ok":
            raise Failed(f"Nothing could be typed in “{field}”: {answer}")
        self.reads(field, reads or text)

    def reads(self, field: str, text: str):
        self.until_right(lambda now: "" if any(node.is_(field) and node.is_(text) for node in now) else f"“{field}” never had “{text}” in it")

    def picture(self, name: str):
        self.control("settle 3000")  # for an animation to end; a camera that connects never stops moving
        if (answer := self.control(f"shot {self.pictures}/{name}.png")) != "ok":
            raise Failed(f"No picture {name}.png: {answer}")

    def note_gaps(self):
        """A restart forgets them, so this comes before one too."""
        if (answer := self.control("gaps")) != "none":
            self.gaps.update(answer.split("; "))

    def restart(self):
        self.note_gaps()
        if (answer := self.control("restart")) != "ok":
            raise Failed(f"The app did not start again: {answer}")


def has(now: list[Node], what: str) -> bool:
    return any(node.is_(what) for node in now)


def quoted(what) -> str:
    return ", ".join(f"“{each}”" for each in what)


def words(now: list[Node]) -> str:
    said = dict.fromkeys(node.values.get("text") or node.values.get("desc") or "" for node in now)
    return " | ".join(filter(None, said))[:600] or "nothing"


FORM = ("#sign_in_server_url", "#sign_in_username", "#sign_in_password", "#sign_in_connect")
HOME = ("#home_feed", *CAMERAS)


def cold_launch(screen: Screen):
    """A cold launch shows the sign-in form"""
    screen.shows(*FORM, string("connection_server_url_placeholder"), string("connection_connect"))
    screen.picture("cold-launch")


def drawer(screen: Screen):
    """The drawer opens without a server"""
    screen.shows(*FORM)
    screen.turns(lambda: screen.tap("#sign_in_apps"), to=[string("weather_drawer_subtitle")], away_from=["#sign_in_connect"])
    screen.picture("drawer")


def sign_in(screen: Screen):
    """Signing in opens Home with the server's cameras"""
    screen.shows(*FORM, string("connection_server_url_placeholder"))  # which only an empty field has
    screen.tap("#sign_in_server_url")
    screen.fill("#sign_in_server_url", SERVER)
    screen.next_field()
    screen.fill("#sign_in_username", USERNAME)
    screen.next_field()
    screen.fill("#sign_in_password", PASSWORD, reads="•" * len(PASSWORD))
    screen.scroll_to(string("connection_connect"))  # its words are there only when the button is to be seen
    screen.picture("sign-in-filled")
    not_now = string("connection_biometric_not_now")  # to Face ID
    screen.turns(lambda: screen.tap("#sign_in_connect"), to=[not_now], away_from=["#sign_in_connect"])
    screen.turns(lambda: screen.tap(not_now), to=HOME, away_from=[not_now])
    screen.picture("home")


def tabs(screen: Screen):
    """Every tab of the native bar opens its page"""
    sign_in(screen)
    # Each with something that the server said, as a page that got nothing from it has its headings too.
    moments = [string("moments_filter_all_cameras"), string("moments_title_in_zone", string("moments_label_person"), "porch")]
    settings = [string("presence_title"), plural("settings_cameras_summary_all", len(CAMERAS), len(CAMERAS))]
    screen.turns(lambda: screen.tap_tab("Moments"), to=moments, away_from=["#home_feed"])
    screen.picture("tab-moments")
    screen.turns(lambda: screen.tap_tab("Settings"), to=settings, away_from=moments)
    screen.picture("tab-settings")
    screen.turns(lambda: screen.tap_tab("Home"), to=HOME, away_from=settings)
    screen.picture("tab-home")


def camera(screen: Screen):
    """A camera opens, and Back returns to the list"""
    sign_in(screen)
    opened, *others = CAMERAS
    # The last is there only when the server's recordings and detections are.
    page = [string("common_back"), string("camera_action_clip_description", opened), string("camera_previous_detection")]
    screen.turns(lambda: screen.tap(opened), to=page, away_from=["#home_feed", *others])
    screen.picture("camera")
    screen.turns(lambda: screen.tap(string("common_back")), to=["#home_feed", *others], away_from=page)
    screen.shows(*HOME)
    screen.picture("camera-back")


def restart(screen: Screen):
    """A restart offers the last server"""
    sign_in(screen)
    screen.turns(screen.restart, to=["#sign_in_connect"], away_from=["#home_feed"])
    screen.reads("#sign_in_server_url", SERVER)
    screen.shows(string("connection_username_placeholder"), string("connection_password_placeholder"))  # both empty
    screen.picture("restart")


OFFLINE = (cold_launch, drawer)
SIGNED_IN = (sign_in, tabs, camera, restart)  # all of which begin with the first


@contextlib.contextmanager
def running(name: str, command: list[str], log: Path):
    """A container's process, and no container afterwards."""
    with log.open("wb") as f:
        process = subprocess.Popen(command, stdout=f, stderr=subprocess.STDOUT)
        try:
            yield process
        finally:
            if process.poll() is None:
                subprocess.run(["docker", "rm", "-f", f"{NAME}-{name}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                process.wait()


@contextlib.contextmanager
def fake_server(install: Path, out: Path):
    """The fake Frigate, on a loopback of its own."""
    log = out / "fake-frigate.log"
    # `timeout`, for the case that this script is killed and removes nothing.
    command = ["docker", "run", "--rm", "--init", "--name", f"{NAME}-server", "--network", "none", "-v", f"{(install / 'lib').resolve()}:/fake:ro",
               "--entrypoint", "timeout", JAVA, "1800", "java", "-cp", "/fake/*", "com.meticulouscreations.homesafe.fakefrigate.MainKt",
               "--port", "8971", "--host", "127.0.0.1", "--advertise", "localhost"]
    with running("server", command, log) as process:
        end = time.monotonic() + 120  # the first time, Docker downloads Java
        while "listening on" not in log.read_text(errors="replace"):
            if process.poll() is not None or time.monotonic() > end:
                raise Failed(f"The fake server did not start (fake-frigate.log): {log.read_text(errors='replace')[-300:]}")
            time.sleep(0.2)
        yield


# One selection per process. A relaunch within a test needs the data from its first launch.
XCUI_TESTS = (
    "testAColdLaunchShowsTheSignInFormAndAsksNothingOfTheServer",
    "testSigningInOpensHomeWithTheServersCameras",
    "testEveryTabOpensFromTheNativeTabBar",
    "testBackFromACameraReturnsToTheCameraList",
    "testARelaunchOffersTheLastServerSignedInTo",
)


def check_xcuitest(report: Path, method: str, status: int):
    """One complete JUnit suite for exactly the method we asked for, and a clean exit."""
    if status:
        raise Failed(f"Runner exited with {status}. See runner.log and any results.xml.")
    try:
        suite = ElementTree.parse(report).getroot()
    except (OSError, ElementTree.ParseError, LookupError, ValueError) as error:
        raise Failed(f"No complete results.xml: {error}") from error
    counts = {"tests": "1", "failures": "0", "errors": "0", "skipped": "0"}
    if suite.tag != "testsuite" or any(suite.get(k) != v for k, v in counts.items()):
        raise Failed(f"Expected one pass, no failures, errors or skips. Got {suite.tag} {suite.attrib}.")
    if len(suite) != 1 or suite[0].tag != "testcase" or len(suite[0]):
        raise Failed("Expected a single passing testcase in results.xml.")
    owner, name = suite[0].get("classname"), suite[0].get("name")
    if owner not in ("AppUITests", "iosAppUITests.AppUITests") or name not in (method, method + "()"):
        raise Failed(f"Expected AppUITests/{method}, got {owner}/{name}.")


def run_xcuitests(image: str, app: Path, bundle: Path, server: Path, out: Path) -> int:
    """Each method has its own fake, Docker filesystem, app data and reports. A failure hides no later test."""
    results = {}
    for method in XCUI_TESTS:
        case = out / method
        case.mkdir()  # never read a previous run's report
        command = container("xcui", image, app, "--xcuitest", "/apps/iosAppUITests.xctest", "--only", f"AppUITests/{method}",
                            "--fresh", "--ios-version", IOS, "--timeout", "360",
                            "--junit", "/out/results.xml", "--attachments", "/out/attachments",
                            docker=["--network", f"container:{NAME}-server", "-e", f"FAKE_FRIGATE_URL={SERVER}",
                                    "-e", "HOMESAFE_XCUI_FRESH=1", "-v", f"{bundle.resolve()}:/apps/iosAppUITests.xctest:ro",
                                    "-v", f"{case.resolve()}:/out"])
        print(f"Starting AppUITests/{method}", flush=True)
        try:
            with fake_server(server, case), running("xcui", command, case / "runner.log") as process:
                status = process.wait(390)
            check_xcuitest(case / "results.xml", method, status)
        except (Failed, OSError, subprocess.TimeoutExpired) as error:
            results[method] = f"failed: {error}"
        else:
            results[method] = "passed"
    passed = sum(result == "passed" for result in results.values())
    lines = [f"**Linux XCUITest:** {passed} of 5 passed", ""]
    lines += [f"- `AppUITests/{method}`: {result}" for method, result in results.items()]
    report = "\n".join(lines) + "\n"
    (out / "results.json").write_text(json.dumps(results, indent=2))
    (out / "summary.md").write_text(report)
    print(report)
    return int(passed != 5 or len(results) != 5)


@dataclass
class Journey:
    title: str
    problems: list[str]
    gaps: list[str]
    seconds: float = 0


def run_journey(journey, image: str, app: Path, out: Path, online: bool) -> Journey:
    name, start = journey.__name__.replace("_", "-"), time.monotonic()
    network = ["--network", f"container:{NAME}-server"] if online else ["--network", "none"]
    command = container(name, image, app, *([] if online else ["--no-network"]), "--ios-version", IOS, "--timeout", "240", "--control", "7600",
                        docker=[*network, "-v", f"{out.resolve()}:/out"])
    problems, screen = [], None
    with running(name, command, out / f"journey-{name}.log") as process:
        try:
            control = Control(f"{NAME}-{name}", process)
            screen = Screen(control, "/out")
            try:
                journey(screen)
            except Failed as failure:
                problems.append(str(failure))
                control(f"shot /out/{name}-failed.png")
            screen.note_gaps()
            control("quit")
            if status := process.wait(30):
                problems.append(f"The app ended with exit {status}.")
        except (OSError, subprocess.TimeoutExpired) as error:
            problems.append(f"{error} (exit {process.poll()})")
    return Journey(journey.__doc__, [f"{problem} (journey-{name}.log)" for problem in problems],
                   sorted(screen.gaps) if screen else [], round(time.monotonic() - start, 1))


def run_app(image: str, app: Path, server: Path, out: Path, run=run_journey) -> list[Journey]:
    done = [run(journey, image, app, out, False) for journey in OFFLINE]
    waiting = list(SIGNED_IN)
    why = f"Did not run, as “{sign_in.__doc__}” failed."
    try:
        with fake_server(server, out):
            while waiting:
                done.append(run(waiting.pop(0), image, app, out, True))
                if done[-1].title == sign_in.__doc__ and done[-1].problems:
                    break
    except Failed as failure:
        why = str(failure)
    return done + [Journey(journey.__doc__, [why], []) for journey in waiting]


def summary(results: dict[str, str], problems: list[str], journeys: list[Journey]) -> str:
    bad = {name: why for name, why in sorted(results.items()) if why not in ("passed", "ignored")}
    ignored = sum(why == "ignored" for why in results.values())
    lines = [f"**Tests:** {sum(why == 'passed' for why in results.values())} passed, {len(bad)} failed, {ignored} ignored", ""]
    lines += [f"- {problem}" for problem in problems]
    for name, why in list(bad.items())[:40]:
        lines.append(f"- `{name}`: {(why.strip() or 'failed').splitlines()[0][:300]}")
    if len(bad) > 40:
        lines.append(f"- and {len(bad) - 40} more, in results.json")
    failed = sum(bool(journey.problems) for journey in journeys)
    lines += ["", f"**Journeys through the app:** {len(journeys) - failed} passed, {failed} failed", ""]
    for journey in journeys:
        lines.append(f"- {journey.title}: {'failed' if journey.problems else 'passed'} ({journey.seconds:.0f} s)")
        lines += [f"  - {problem}" for problem in journey.problems]
    gaps = sorted({gap for journey in journeys for gap in journey.gaps})
    lines += ["", f"**What the app used and the runner does not have:** {'; '.join(gaps) or 'nothing'}"]
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("image")
    tests = parser.add_mutually_exclusive_group(required=True)
    tests.add_argument("--xcuitest", type=Path, help="the simulator's iosAppUITests.xctest bundle")
    tests.add_argument("--tests", type=Path, help="the folder with all.kexe and compose-resources")
    parser.add_argument("--app", type=Path, required=True, help="the app that xcodebuild made for the simulator")
    parser.add_argument("--server", type=Path, default=ROOT / "fake-frigate/build/install/fake-frigate",
                        help="the fake Frigate, as :fake-frigate:installDist leaves it")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--parts", type=int, default=os.cpu_count() or 4, help="how many test processes at once")
    parser.add_argument("--timeout", type=int, default=2400, help="seconds that each Kotlin/Native part may take")
    args = parser.parse_args(argv)
    if not list(args.server.glob("lib/fake-frigate*.jar")):
        parser.error(f"There is no fake server in {args.server}. Build it with ./gradlew :fake-frigate:installDist")
    if args.xcuitest:
        for file in (args.xcuitest / "Info.plist", args.xcuitest / "iosAppUITests", args.app / "Info.plist"):
            if not file.is_file():
                parser.error(f"Missing simulator product: {file}")
        if args.out.exists():
            parser.error(f"XCUITest needs a new output directory: {args.out}")
    args.out.mkdir(parents=True, exist_ok=args.xcuitest is None)

    def stop(number, _):  # not by an exception, which would wait for the tests' threads
        remove_containers()
        os._exit(128 + number)
    for number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(number, stop)
    try:
        if args.xcuitest:
            return run_xcuitests(args.image, args.app, args.xcuitest, args.server, args.out)
        journeys = run_app(args.image, args.app, args.server, args.out)  # first, while nothing else keeps the machine busy
        with tempfile.TemporaryDirectory(dir=args.out) as folder:
            results, problems = run_tests(args.image, package(args.tests, Path(folder)), args.out, args.parts, args.timeout)
    finally:
        remove_containers()
    (args.out / "results.json").write_text(json.dumps({"journeys": [asdict(journey) for journey in journeys], "tests": results}, indent=1, sort_keys=True))
    report = summary(results, problems, journeys)
    (args.out / "summary.md").write_text(report)
    print(report)
    return int(bool(problems) or any(journey.problems or journey.gaps for journey in journeys)
               or any(why not in ("passed", "ignored") for why in results.values()))


if __name__ == "__main__":
    sys.exit(main())
