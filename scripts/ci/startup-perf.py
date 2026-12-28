#!/usr/bin/env python3
"""CI's cold-launch regression gate: launches the base branch's build and this branch's on apksim
(https://github.com/aglose/apksim), interleaved, and fails if this branch's is slower.

    scripts/ci/startup-perf.py IMAGE BASE.apk HEAD.apk [--runs 15] [--out build/startup-perf]

IMAGE is apksim's published image. Both APKs are benchmarkRelease builds with the fake Frigate's
test sign-in compiled in (scripts/ci/startup-build.sh), and lie inside the repository, which the
containers see at /work. The fake must already serve http://localhost:8971, and go2rtc the test
patterns on 1984 (scripts/ci/go2rtc-testsrc.sh). Needs adb.

apksim runs the app on HotSpot, not ART: nothing here measures ART compiling, dex2oat, Baseline
Profiles, a GPU or a phone. What carries over is the app's own work, compared between two builds
on one machine. docs/webrtc-live.md ("Cold-launch regression gate") has what was measured to set
this up and which regressions it catches.

Each run is a new process with no app data: it launches, signs in with the "Autofill test
credentials" button and waits for the first live video frame on Home. Four things are gated (GATED):

- launch, wall: apksim about to make the Application, to the app's first frame;
- launch, main thread CPU: what the main thread computed in that time. Steadier than the wall on a
  busy machine, and blind to a main thread that waits, which the wall sees;
- sign-in to first live pixel, wall: from the lines' own times in logcat. The app's milestones say
  "+N ms" by SystemClock, which apksim advances frame by frame and which stands still while the
  main thread is busy, so those are reported ("app clock") and not gated;
- classes: how many of the app's classes have been loaded by the first frame. It repeats to within
  two or three, so it needs no statistics.

Each build has a container of its own. apksim keeps what an app's last launch loaded and loads it
ahead the next time, and a build new to a cache borrows its sibling's list: in one container the
second APK loaded 850 classes more than the first, whichever came second.

Pixels aren't drawn after the first frame (lazyRaster): in the Linux image the app's shaders are
drawn on the CPU, which took two thirds of the time to the first live picture, slowed the app's
clock to a third, and made go2rtc drop the HLS session it took for abandoned.

A batch is --runs runs of each build in a shuffled order. A metric is over in a batch when the
head's median is worse than the base's by more than its limit and a one-sided Mann-Whitney test
says that isn't chance (p < 0.05). Being over once isn't enough: another batch is run, judged on
its own runs, and the metric has to be over again.
"""
import argparse
import contextlib
import importlib.util
import json
import math
import os
import random
import re
import statistics
import subprocess
import sys
import time
from datetime import datetime

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
spec = importlib.util.spec_from_file_location("bench", f"{ROOT}/scripts/bench-first-live-pixel.py")
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)

ALPHA = 0.05
ADB_PORT = 15137
# name -> (key, unit, allowed slowdown as a fraction of the base's median, and at least this much)
GATED = {
    "launch, wall": ("launch.wall", "ms", 0.10, 30),
    "launch, main thread CPU": ("launch.cpu", "ms", 0.10, 30),
    "sign-in → first live pixel": ("pixel", "ms", 0.10, 100),
}
# Classes in the APK, its libraries' included, loaded by the first frame: counted, not timed.
CLASSES = "app classes loaded by the first frame"
MAX_MORE_CLASSES = (0.05, 100)
REPORTED = {
    "whole process to the first frame": ("launch.total", "ms"),
    "sign-in → first live pixel, app clock": ("pixel.appClock", "ms"),
}

# [apksim]   native-lib-dir-done    259 ms  cpu    470 ms  [SDK 36 Main Thread cpu 105 blocked 0 waited 0]
MARK = re.compile(r"^\[apksim\] +(\S+) +(\d+) ms +cpu +\d+ ms +\[.* cpu (\d+) blocked")
# The last mark before apksim makes the app's Application and its ContentProviders.
APP_STARTS = "native-lib-dir-done"
FIRST_FRAME = "first-frame"
# App logging can split the JVM tag from the class and its APK source.
LOADED = re.compile(r"(?<!\S)(\S+) source: apksim:/app/")
# 12-19 16:44:08.339 I/HomeSafeTTFP( 6018): signin.submit +508ms
MILESTONE = re.compile(r"^(\d\d-\d\d \d\d:\d\d:\d\d\.\d+) I/HomeSafeTTFP\s*\(\s*\d+\):\s*(.+?) \+(\d+)ms")


class Broken(Exception):
    """A run that gave no numbers: the app never got as far as what was being timed."""


class NoPicture(Broken):
    """The app signed in and no camera drew: the worst time the picture can have, not a run to take again."""


def launch_marks(log):
    """{mark: (wall ms since the launcher, its thread's CPU ms)} from apksim's output with timing=verbose."""
    marks = {}
    for line in log.splitlines():
        if m := MARK.match(line):
            marks.setdefault(m[1], (int(m[2]), int(m[3])))
    return marks


def launch_metrics(marks):
    if APP_STARTS not in marks:
        raise Broken(f"apksim printed no '{APP_STARTS}' mark: has a release renamed it? (APP_STARTS in {__file__})")
    start, frame = marks[APP_STARTS], marks[FIRST_FRAME]
    return {"launch.wall": frame[0] - start[0], "launch.cpu": frame[1] - start[1], "launch.total": frame[0]}


def milestones(logcat):
    """{name: (real time in ms, the app's own ms)} from `logcat -v time`, the first of each name."""
    found = {}
    for line in logcat.splitlines():
        if m := MILESTONE.match(line):
            # Logcat gives no year, and without one strptime refuses a 29 February.
            at = datetime.strptime(f"2024-{m[1]}", "%Y-%m-%d %H:%M:%S.%f").timestamp() * 1000
            found.setdefault(m[2], (at, int(m[3])))
    return found


def pixel_metrics(found):
    submit, pixel = found["signin.submit"], found["pixel.first"]
    return {"pixel": round(pixel[0] - submit[0]), "pixel.appClock": pixel[1] - submit[1]}


def classes_loaded(log):
    """How many of the app's classes were loaded before the first frame, from -Xlog:class+load."""
    # The JVM and apksim share stderr. A class record can land between
    # any two fields of the frame mark, including its name and padding.
    # Anchor on the stage, excluding --exit-after-first-frame and requiring
    # timing output or an interrupted class record, never the exit message.
    frame = re.search(rf"(?<![\w-]){FIRST_FRAME}(?= +\d| *\[| *\S+ source: )", log)
    return len(set(LOADED.findall(log, 0, frame.start()))) if frame else 0


class Side:
    """One build in a container of its own."""

    def __init__(self, label, apk, options):
        self.label, self.apk, self.options = label, os.path.relpath(os.path.abspath(apk), ROOT), options
        self.container = f"startup-{label}"
        self.log = f"{options.out}/{label}.log"
        self.rows = []

    def start(self):
        subprocess.run(["docker", "rm", "-f", self.container], capture_output=True)
        subprocess.run(["docker", "run", "-d", "--init", "--name", self.container, "--network", self.options.network,
                        "-v", f"{ROOT}:/work", "--entrypoint", "sleep", self.options.image, "infinity"],
                       check=True, stdout=subprocess.DEVNULL)

    def stop(self):
        subprocess.run(["docker", "rm", "-f", self.container], capture_output=True)

    def launch(self, *args):
        with open(self.log, "w") as log:
            return subprocess.Popen(
                # Both builds need local network access to reach the fake camera.
                ["docker", "exec", self.container, "apksim", "--headless", "--fresh", "--permissions", "grant",
                 "--jvm", "-Dapksim.timing=verbose", *args, self.apk], stdout=log, stderr=subprocess.STDOUT)

    def output(self):
        with open(self.log, errors="replace") as log:
            return log.read()

    def classes(self):
        """The class count of one launch to its first frame. Slow to launch that way, so never timed."""
        # Decorations are separate writes and can split the stage name
        # from the apksim prefix. Only the class name and source matter.
        status = self.launch("--exit-after-first-frame", "--jvm", "-Xlog:class+load:stderr:none").wait(timeout=180)
        if status:
            raise Broken(f"class-count launch exited {status}\n{tail(self.output())}")
        count = classes_loaded(self.output())
        if not count:
            raise Broken(f"no class of the app was seen loading before a first frame\n{tail(self.output())}")
        return count

    def run(self):
        """One launch to the first live pixel: its metrics."""
        serial = self.options.adb
        app = self.launch("--adb", str(ADB_PORT), "--jvm", "-Dapksim.lazyRaster=true", "--max-fps", "30",
                          # A stall on a busy machine is a slow run, not an app that stopped responding (5 s).
                          "--anr-timeout", "30")
        try:
            deadline = time.monotonic() + 120
            while FIRST_FRAME not in (marks := launch_marks(self.output())):
                if app.poll() is not None or time.monotonic() > deadline:
                    raise Broken(f"no first frame\n{tail(self.output())}")
                time.sleep(0.1)
            while "connected" not in subprocess.run([bench.ADB, "connect", serial], capture_output=True, text=True).stdout:
                if time.monotonic() > deadline:
                    raise Broken("apksim's adb device never answered")
                time.sleep(0.2)
            try:
                for button in ("Autofill test credentials", "Connect"):
                    x, y = bench.find_bounds(serial, button, 30, scroll=True)
                    bench.adb(serial, "shell", "input", "tap", str(x), str(y))
            except (bench.NotOnScreen, subprocess.SubprocessError) as missing:
                raise Broken(f"{missing}\n{tail(self.output())}") from missing
            deadline = time.monotonic() + 60
            while "pixel.first" not in (found := milestones(bench.adb(serial, "logcat", "-d", "-v", "time", check=False))):
                if app.poll() is not None:
                    raise NoPicture(f"apksim stopped before a camera drew\n{tail(self.output())}")
                if time.monotonic() > deadline:
                    raise NoPicture(f"no camera drew within 60 s; the app got to: {', '.join(found) or 'nothing'}")
                time.sleep(0.25)
            return {**launch_metrics(marks), **pixel_metrics(found)}
        except Broken:
            self.diagnose(serial)
            raise
        finally:
            bench.adb(serial, "shell", "apksim", "quit", check=False)
            try:
                app.wait(timeout=20)
            except subprocess.TimeoutExpired:  # killing the client leaves the instance running
                subprocess.run(["docker", "restart", "-t", "1", self.container], capture_output=True)
                app.wait(timeout=20)
            subprocess.run([bench.ADB, "disconnect", serial], capture_output=True)

    def diagnose(self, serial):
        """What was on the screen of a run that failed, for the job's artifact."""
        for name, command in (("png", ["exec-out", "screencap", "-p"]), ("logcat.log", ["logcat", "-d", "-v", "time"])):
            with open(f"{self.options.out}/failure-{self.label}.{name}", "wb") as f:
                with contextlib.suppress(subprocess.TimeoutExpired):
                    subprocess.run([bench.ADB, "-s", serial, *command], stdout=f, stderr=subprocess.DEVNULL, timeout=60)


def tail(text, lines=30):
    return "\n".join(text.splitlines()[-lines:])


def p_slower(base, head):
    """One-sided Mann-Whitney: the chance of head this much above base if nothing had changed."""
    n = len(base) * len(head)
    wins = sum((h > b) + 0.5 * (h == b) for b in base for h in head)
    spread = math.sqrt(n * (len(base) + len(head) + 1) / 12)
    return 0.5 * math.erfc((wins - n / 2) / spread / math.sqrt(2)) if spread else 1.0


def judge(base, head, fraction, at_least):
    """(base's median, head's, how much slower is allowed, p, over it or not)"""
    b, h = statistics.median(base), statistics.median(head)
    limit, p = max(b * fraction, at_least), p_slower(base, head)
    return b, h, limit, p, h - b > limit and p < ALPHA


def values(rows, key):
    return [row[key] for row in rows]


def batch_table(base, head):
    """(markdown lines, the names of the metrics that are over) for one batch's rows."""
    lines = [f"| metric | base ({len(base)} runs) | head ({len(head)} runs) | change | limit | p |", "|---|---|---|---|---|---|"]
    over = []
    for name, (key, unit, fraction, at_least) in GATED.items():
        b, h, limit, p, bad = judge(values(base, key), values(head, key), fraction, at_least)
        if bad:
            over.append(name)
        lines.append(f"| {name} | {b:.0f} {unit} | {h:.0f} {unit} | {h - b:+.0f} {unit} ({h / b - 1:+.1%}) "
                     f"{'❌' if bad else '✅'} | +{limit:.0f} {unit} | {p:.3f} |")
    for name, (key, unit) in REPORTED.items():
        b, h = statistics.median(values(base, key)), statistics.median(values(head, key))
        lines.append(f"| {name} | {b:.0f} {unit} | {h:.0f} {unit} | {h - b:+.0f} {unit} ({h / b - 1:+.1%}) | not gated | |")
    return lines, over


def classes_line(base, head):
    """(a table line, over or not) for the class counts."""
    limit = max(base * MAX_MORE_CLASSES[0], MAX_MORE_CLASSES[1])
    bad = head - base > limit
    return (f"| {CLASSES} | {base} | {head} | {head - base:+d} ({head / base - 1:+.1%}) "
            f"{'❌' if bad else '✅'} | +{limit:.0f} | |"), bad


def measured(side, broke, warm_up=False, retries=1):
    """A run's metrics. One that broke before sign-in is tried again: it timed nothing. One that signed
    in and never drew a camera isn't, or a build that loses the picture now and then would pass. Each
    goes in [broke], for the summary. The warm-up may lose either: it isn't counted."""
    while True:
        try:
            return side.run()
        except Broken as broken:
            print(f"{side.label}: a run broke: {broken}", flush=True)
            broke.append(f"{side.label}: {str(broken).splitlines()[0]}")
            if not retries or (isinstance(broken, NoPicture) and not warm_up):
                raise
            retries -= 1


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("image")
    parser.add_argument("base")
    parser.add_argument("head")
    parser.add_argument("--runs", type=int, default=15, help="runs of each build in a batch")
    parser.add_argument("--out", default="build/startup-perf")
    parser.add_argument("--network", default="host", help="the containers' network; where they find the fake Frigate and go2rtc at localhost")
    parser.add_argument("--adb", default=f"localhost:{ADB_PORT}", help="where this machine reaches the containers' adb port")
    options = parser.parse_args()
    os.chdir(ROOT)
    os.makedirs(options.out, exist_ok=True)
    sides = [Side("base", options.base, options), Side("head", options.head, options)]
    base, head = sides
    report, failed, broke = [], [], []
    try:
        for side in sides:
            side.start()
        # The first launches translate the app's classes and write the caches: not timed. The second
        # count is the one kept, as the first also has the classes loaded while translating.
        counts = {}
        for side in sides:
            side.classes()
            counts[side.label] = side.classes()
            measured(side, broke, warm_up=True)
        line, too_many = classes_line(counts["base"], counts["head"])
        if too_many:
            failed.append(CLASSES)
        over = {}
        for batch in (1, 2):
            rows = {"base": [], "head": []}
            for i in range(options.runs):
                for side in random.sample(sides, 2):
                    row = measured(side, broke)
                    rows[side.label].append(row)
                    with open(f"{options.out}/runs.jsonl", "a") as f:
                        f.write(json.dumps({"build": side.label, "batch": batch, "run": i, **row}) + "\n")
                    print(f"batch {batch} run {i + 1}/{options.runs} {side.label}: "
                          + ", ".join(f"{k} {v}" for k, v in row.items()), flush=True)
            table, over[batch] = batch_table(rows["base"], rows["head"])
            report += ([f"Batch {batch}:", ""] if batch > 1 else []) + table + ([line] if batch == 1 else []) + [""]
            if not over[batch]:
                break
            if batch == 1:
                print(f"== over the limit: {', '.join(over[1])}; measuring another batch before deciding", flush=True)
        failed += [name for name in over[1] if name in over.get(2, [])]
        if over[1] and not failed:
            report.append(f"Over the limit in the first batch only, so not counted: {', '.join(over[1])}.")
    finally:
        for side in sides:
            side.stop()
        # Here, so that a run that ended the comparison is in the summary too.
        if broke:
            report += ["Runs that broke:", "", *(f"- {run}" for run in broke)]
        text = "\n".join(report)
        print(text)
        if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(summary, "a") as f:
                f.write(f"### Cold launch vs the base branch (on apksim)\n\n{text}\n\n"
                        "Medians of interleaved cold launches; docs/webrtc-live.md says what they can and can't show.\n")
    if CLASSES in failed:
        print("If the app is meant to load that many more classes by its first frame (a library that grew, say), "
              f"raise MAX_MORE_CLASSES in {os.path.relpath(__file__, ROOT)} in the same pull request.")
    if failed:
        sys.exit(f"::error::Slower than the base branch: {', '.join(failed)}")


if __name__ == "__main__":
    main()
