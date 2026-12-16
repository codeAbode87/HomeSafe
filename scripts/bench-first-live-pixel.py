#!/usr/bin/env python3
"""Times cold start -> first live pixel on the Home grid, stage by stage.

Each iteration force-stops the app, launches it, signs in with the debug/benchmark "Autofill test
credentials" button, and waits for every Home camera to draw its first live video frame. The app
logs each LiveStartupMilestones name once per process under the HomeSafeTTFP tag, as ms since
process start, so the numbers need no clock shared with this machine.

  scripts/bench-first-live-pixel.py --serial emulator-5554 --runs 10 --label baseline

Build and install a variant that carries the test credentials first (debug, or benchmarkRelease
for release bytecode: `./gradlew :androidApp:installBenchmarkRelease`). --serial is required so a
run never drives a phone that happens to be plugged in. Results are appended as JSON lines to
build/bench/first-live-pixel.jsonl; --compare A B prints two labels side by side, --stages A B ...
the per-stage medians, and --gate BASE HEAD fails (exit 1) when HEAD regressed past
--max-regression — what CI's startup-perf job runs (scripts/ci/startup-perf.sh).
"""
import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET

ADB = os.path.join(os.environ.get("ANDROID_HOME", os.path.expanduser("~/Library/Android/sdk")), "platform-tools", "adb")
OUT = os.path.join(os.path.dirname(__file__), "..", "build", "bench", "first-live-pixel.jsonl")
LINE = re.compile(r"HomeSafeTTFP\s*:\s*(.+?) \+(\d+)ms")


def adb(serial, *args, check=True):
    return subprocess.run([ADB, "-s", serial, *args], capture_output=True, text=True, check=check).stdout


class NotOnScreen(TimeoutError):
    """The screen a run starts from never showed what it needs: nothing was timed yet."""


def screen(serial):
    """The nodes uiautomator sees, or None when it couldn't read the screen (it never went idle, or the device is busy)."""
    xml = adb(serial, "exec-out", "uiautomator", "dump", "/dev/tty", check=False)
    xml = xml[: xml.rfind(">") + 1]
    try:
        return list(ET.fromstring(xml).iter("node"))
    except ET.ParseError:
        return None


def centre(node):
    x1, y1, x2, y2 = map(int, re.findall(r"\d+", node.get("bounds")))
    return (x1 + x2) // 2, (y1 + y2) // 2


def focused_window(serial):
    focus = re.search(r"mCurrentFocus=(.*)", adb(serial, "shell", "dumpsys", "window", check=False))
    return focus.group(1).strip() if focus else "unknown"


def swipe_up(serial):
    """Scrolls the page under the finger up by about a third of the screen."""
    size = re.search(r"(\d+)x(\d+)", adb(serial, "shell", "wm", "size", check=False))
    w, h = (int(size.group(1)), int(size.group(2))) if size else (1080, 1920)
    adb(serial, "shell", "input", "swipe", str(w // 2), str(h * 3 // 4), str(w // 2), str(h * 2 // 5), "300", check=False)


def find_bounds(serial, text, timeout_s, scroll=False):
    """Centre of the first node whose text is [text], polling uiautomator until it appears.

    With [scroll], a screen that is up but doesn't show it is scrolled down every couple of
    seconds: the sign-in form's buttons sit under the app shortcuts, below the fold on a small
    emulator."""
    deadline = time.monotonic() + timeout_s
    seen = None
    swiped_at = time.monotonic()
    while time.monotonic() < deadline:
        nodes = screen(serial)
        if nodes is not None:
            for node in nodes:
                if node.get("text") == text:
                    return centre(node)
            seen = [n.get("text") for n in nodes if n.get("text")]
            if scroll and seen and time.monotonic() - swiped_at > 2:
                swipe_up(serial)
                swiped_at = time.monotonic()
        time.sleep(0.2)
    # What was there instead is the whole diagnosis: a system dialog, the launcher, a blank screen.
    if seen is None:
        instead = "the screen could not be read"
    else:
        instead = "on screen: " + (", ".join(repr(t) for t in seen[:12]) or "nothing with text")
    raise NotOnScreen(f"'{text}' not on screen after {timeout_s}s ({instead}; focus {focused_window(serial)})")


def clear_the_way(serial):
    """Before another try at a run whose first screen never appeared: wake the screen, and send away
    an "isn't responding" dialog, which an emulator fresh from boot on a busy runner puts over
    everything ("Wait" keeps the process it complains about)."""
    adb(serial, "shell", "input", "keyevent", "KEYCODE_WAKEUP", check=False)
    adb(serial, "shell", "wm", "dismiss-keyguard", check=False)
    for node in screen(serial) or []:
        if node.get("text") == "Wait":
            adb(serial, "shell", "input", "tap", *map(str, centre(node)), check=False)
            break


def wait_for_idle_go2rtc(go2rtc, ignore_agent=None, count_local=False, timeout_s=90):
    """Blocks until go2rtc has no consumers from off the server, so every run joins cold streams.

    A force-stopped app's WebRTC consumers linger on the server until their connections time
    out, keeping the camera's RTSP session (the producer) up; a run that starts then joins a warm
    stream, which is not what opening the app after a while looks like. Returns the seconds waited.

    [count_local] counts consumers on go2rtc's own machine too: an emulator's traffic to go2rtc on
    the host it runs on (CI, via 10.0.2.2) arrives from 127.0.0.1, where on the real server those
    are Frigate's own readers.
    """
    started = time.monotonic()
    while time.monotonic() - started < timeout_s:
        with urllib.request.urlopen(f"{go2rtc}/api/streams", timeout=5) as r:
            streams = json.load(r)
        # Consumers on the server itself are Frigate's own restream readers (recording, detection),
        # there for good; only the app's are in question.
        remote = [
            c for v in streams.values() for c in v.get("consumers") or []
            if (count_local or not c.get("remote_addr", "").startswith("127.0.0.1"))
            and not (ignore_agent and ignore_agent in c.get("user_agent", ""))
        ]
        if not remote:
            return time.monotonic() - started
        time.sleep(1)
    raise TimeoutError(f"go2rtc still has consumers after {timeout_s}s")


def milestones(serial):
    found = {}
    for line in adb(serial, "logcat", "-d", "-s", "HomeSafeTTFP:I").splitlines():
        m = LINE.search(line)
        if m:
            found.setdefault(m.group(1), int(m.group(2)))
    return found


def run_once(serial, package, cameras, timeout_s, settle_s, taps, launch_only=False):
    adb(serial, "logcat", "-c")
    launch = adb(serial, "shell", "am", "start", "-W", "-n", f"{package}/com.meticulouscreations.homesafe.MainActivity")
    total = re.search(r"TotalTime: (\d+)", launch)
    if launch_only:
        # A build from before the milestones existed: only the cold launch itself can be timed.
        find_bounds(serial, "Autofill test credentials", 15, scroll=True)
        return {"launch.totalTime": int(total.group(1)) if total else None}
    # Found afresh every run: where the page scrolled to put them on screen can differ by a few pixels.
    taps["autofill"] = find_bounds(serial, "Autofill test credentials", 15, scroll=True)
    adb(serial, "shell", "input", "tap", *map(str, taps["autofill"]))
    taps["connect"] = find_bounds(serial, "Connect", 15, scroll=True)
    adb(serial, "shell", "input", "tap", *map(str, taps["connect"]))
    deadline = time.monotonic() + timeout_s
    marks = {}
    while True:
        marks = milestones(serial)
        drawn = sorted(k.split(" ", 1)[1] for k in marks if re.fullmatch(r"pixel [^ ]+", k))
        # The per-camera line is logged just before pixel.first. CI stops collecting
        # immediately, so wait for both even if a logcat read lands between them.
        if len(drawn) >= cameras and (settle_s > 0 or "pixel.first" in marks):
            break
        if time.monotonic() >= deadline:
            if len(drawn) >= cameras:
                raise TimeoutError(f"camera frame logged but pixel.first missing after {timeout_s}s")
            # A run where a camera never drew is not a slow sample: recording it would drop that
            # camera's stages from the medians and bias them towards the runs that worked.
            raise TimeoutError(f"only {len(drawn)} of {cameras} cameras drew within {timeout_s}s ({', '.join(drawn) or 'none'})")
        time.sleep(0.25)
    # Later milestones (a WebRTC join finishing after HLS drew) are part of the story too.
    if settle_s:
        time.sleep(settle_s)
        marks = milestones(serial)
    marks["launch.totalTime"] = int(total.group(1)) if total else None
    return marks


def derived(marks):
    """Durations worth comparing across runs: everything from sign-in submit, where the user's part ends."""
    submit = marks.get("signin.submit")
    out = {}
    if submit is None:
        return out
    for name, at in marks.items():
        if name.startswith(("pixel", "rtc.", "hls.", "live.", "signin.")) and name != "signin.submit" and at is not None:
            out[f"submit->{name}"] = at - submit
    return out


def summarise(rows, label):
    keys = sorted({k for r in rows for k in r["derived"]})
    print(f"\n== {label}: {len(rows)} runs (ms after sign-in submit; median / min / max)")
    for k in keys:
        vals = [r["derived"][k] for r in rows if k in r["derived"]]
        print(f"  {k:48s} {statistics.median(vals):7.0f} {min(vals):7d} {max(vals):7d}   n={len(vals)}")


def load(label):
    with open(OUT) as f:
        return [r for r in map(json.loads, f) if r["label"] == label]


def compare(a, b):
    ra, rb = load(a), load(b)
    keys = sorted({k for r in ra + rb for k in r["derived"]})
    print(f"{'ms after sign-in submit (median)':48s} {a:>10s} {b:>10s} {'delta':>8s}")
    for k in keys:
        va = [r["derived"][k] for r in ra if k in r["derived"]]
        vb = [r["derived"][k] for r in rb if k in r["derived"]]
        if va and vb:
            ma, mb = statistics.median(va), statistics.median(vb)
            print(f"{k:48s} {ma:10.0f} {mb:10.0f} {mb - ma:+8.0f}")


# Consecutive stages of one camera's cold start. {c} is the camera (the player key), {s} its grid
# stream as the WebRTC join names it (the camera's name plus a suffix, or the name itself).
STAGES = [
    ("signin.submit", "signin.ok"),
    ("signin.ok", "live.start {c}"),
    ("live.start {c}", "rtc.offer {s}"),
    ("rtc.offer {s}", "rtc.answer {s}"),
    ("rtc.answer {s}", "rtc.ice {s}"),
    ("rtc.ice {s}", "rtc.frame {s}"),
    ("rtc.frame {s}", "pixel.rtc {c}"),
    ("signin.submit", "pixel {c}"),
]


def stage_gaps(rows):
    """Each stage's duration, per run and per camera — medians of differences, not differences of medians."""
    gaps = {}
    for r in rows:
        marks = r["marks"]
        cameras = [k.split(" ", 1)[1] for k in marks if k.startswith("pixel ")]
        for c in cameras:
            streams = [k.split(" ", 1)[1] for k in marks if k.startswith("rtc.start ")]
            s = next((x for x in streams if x == c or x.startswith(c + "_")), c)
            for a, b in STAGES:
                ka, kb = a.format(c=c, s=s), b.format(c=c, s=s)
                if ka in marks and kb in marks:
                    gaps.setdefault(f"{a.split()[0]} -> {b.split()[0]}", []).append(marks[kb] - marks[ka])
    return gaps


def stages(labels):
    per_label = {label: stage_gaps(load(label)) for label in labels}
    names = [f"{a.split()[0]} -> {b.split()[0]}" for a, b in STAGES]
    print(f"{'stage (median per camera-run, ms)':34s}" + "".join(f"{label:>16s}" for label in labels))
    for name in names:
        cells = []
        for label in labels:
            vals = per_label[label].get(name)
            cells.append(f"{statistics.median(vals):8.0f} n={len(vals):<4d}" if vals else f"{'-':>16s}")
        print(f"{name:34s}" + "".join(f"{c:>16s}" for c in cells))


# What the CI gate compares, and the smallest regression worth failing a build over for each: the
# emulator on a hosted runner is noisy enough that a few percent of a small number is nothing.
GATED = {
    # Cold launch to the first frame (am start -W TotalTime): process start, Application, first Activity frame.
    "cold launch (TTID)": ("launch.totalTime", 40),
    # Sign-in submitted to the first live video frame on Home: sign-in, Home, and the stream join.
    "sign-in → first live pixel": ("submit->pixel.first", 150),
}


def metric(row, key):
    return row["marks"].get(key) if key == "launch.totalTime" else row["derived"].get(key)


def gate(base_label, head_label, max_regression):
    """Fails (exit 1) when a gated median of [head_label] is worse than [base_label]'s by more than
    [max_regression] (a fraction) *and* by more than that metric's floor. Metrics the base build
    couldn't record (it predates the milestones) are reported but not gated."""
    base, head = load(base_label), load(head_label)
    lines = [f"| metric | base (n) | head (n) | change | limit |", "|---|---|---|---|---|"]
    failed = []
    for name, (key, floor_ms) in GATED.items():
        b = [v for v in (metric(r, key) for r in base) if v is not None]
        h = [v for v in (metric(r, key) for r in head) if v is not None]
        if not h:
            failed.append(f"{name}: the head build recorded nothing")
            lines.append(f"| {name} | – | – | – | – |")
            continue
        mh = statistics.median(h)
        if not b:
            lines.append(f"| {name} | not recorded | {mh:.0f} ms ({len(h)}) | – | not gated |")
            continue
        mb = statistics.median(b)
        delta = mh - mb
        limit = max(mb * max_regression, floor_ms)
        verdict = "❌" if delta > limit else "✅"
        lines.append(f"| {name} | {mb:.0f} ms ({len(b)}) | {mh:.0f} ms ({len(h)}) | {delta:+.0f} ms ({delta / mb:+.1%}) {verdict} | +{limit:.0f} ms |")
        if delta > limit:
            failed.append(f"{name}: {mb:.0f} → {mh:.0f} ms ({delta / mb:+.1%}; limit +{max_regression:.0%} or +{floor_ms} ms, whichever is larger)")
    table = "\n".join(lines)
    print(table)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as f:
            f.write(f"### Cold launch vs the base branch\n\n{table}\n\n")
            f.write("Medians of interleaved runs on one emulator; see docs/webrtc-live.md.\n")
    if failed:
        print("\nRegressed:\n  " + "\n  ".join(failed))
        sys.exit(1)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--serial", help="adb serial of the device to drive (required for a run)")
    p.add_argument("--package", default="com.meticulouscreations.homesafe", help="add .debug for a debug build")
    p.add_argument("--runs", type=int, default=10)
    p.add_argument("--cameras", type=int, default=3, help="Home cameras expected to draw a frame")
    p.add_argument("--timeout", type=float, default=20, help="seconds to wait for every camera's first pixel")
    p.add_argument("--settle", type=float, default=4, help="seconds to keep collecting milestones after every camera drew")
    p.add_argument("--pause", type=float, default=4, help="seconds between runs, for go2rtc to drop the last run's consumers")
    p.add_argument("--go2rtc", help="e.g. http://192.168.68.65:1984: before each run, wait until it has no consumers (cold streams)")
    p.add_argument("--go2rtc-count-local", action="store_true", help="for --go2rtc: consumers from 127.0.0.1 count too (go2rtc on the emulator's host, as in CI)")
    p.add_argument("--go2rtc-ignore-agent", help="consumers whose user agent contains this don't count (e.g. curl holding streams warm on purpose)")
    p.add_argument("--go2rtc-reset", metavar="COMMAND", help="for --go2rtc: a shell command that restarts that go2rtc, run before each run instead of waiting out the last run's consumers (a go2rtc this machine runs for the test, as in CI; never the real server)")
    p.add_argument("--idle-extra", type=float, default=3, help="seconds to wait after go2rtc went idle, for it to close the camera sessions")
    p.add_argument("--label", default="run")
    p.add_argument("--compare", nargs=2, metavar=("A", "B"))
    p.add_argument("--stages", nargs="+", metavar="LABEL", help="per-stage durations for these labels, side by side")
    p.add_argument("--launch-only", action="store_true", help="time only the cold launch (a build without the milestones)")
    p.add_argument("--retries", type=int, default=0, help="tries again at a run whose sign-in screen never appeared (nothing was timed); a camera that never drew is never retried")
    p.add_argument("--gate", nargs=2, metavar=("BASE", "HEAD"), help="fail if HEAD's medians regressed against BASE's")
    p.add_argument("--max-regression", type=float, default=0.15, help="for --gate: allowed slowdown as a fraction of the base median")
    args = p.parse_args()
    if args.gate:
        gate(*args.gate, args.max_regression)
        return
    if args.compare:
        compare(*args.compare)
        return
    if args.stages:
        stages(args.stages)
        return
    if not args.serial:
        sys.exit("--serial is required")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    rows, taps = [], {}
    for i in range(args.runs):
        failed = 0
        while True:
            # Stop once per attempt. The server reset and idle wait count toward the
            # one-second pause after force-stop, before the timed launch.
            adb(args.serial, "shell", "am", "force-stop", args.package)
            stopped = time.monotonic()
            if args.go2rtc:
                if args.go2rtc_reset:
                    # A new go2rtc has nobody joined and no producer running, which is what the
                    # wait below is for; after this it only confirms it. What the command prints
                    # is kept quiet while it works and shown when it doesn't: that is where it
                    # says why (and go2rtc-testsrc.sh puts go2rtc's log there). On stderr, since
                    # CI reads this script's stdout through a filter for the runs' own lines.
                    reset = subprocess.run(args.go2rtc_reset, shell=True, stdout=subprocess.PIPE, text=True)
                    if reset.returncode != 0:
                        sys.stderr.write(reset.stdout)
                        sys.exit(f"--go2rtc-reset failed (exit {reset.returncode}): {args.go2rtc_reset}")
                waited = wait_for_idle_go2rtc(args.go2rtc, args.go2rtc_ignore_agent, args.go2rtc_count_local)
                if waited > 0.5:
                    print(f"  (waited {waited:.0f}s for go2rtc to drop the last run's consumers)", flush=True)
                time.sleep(args.idle_extra)
            remaining = 1 - (time.monotonic() - stopped)
            if remaining > 0:
                time.sleep(remaining)
            try:
                marks = run_once(args.serial, args.package, args.cameras, args.timeout, args.settle, taps, args.launch_only)
                break
            except NotOnScreen as stuck:
                # The run never got as far as being timed, so trying again biases nothing; a build
                # that really can't show its sign-in screen fails every try and still fails here.
                failed += 1
                if failed > args.retries:
                    raise
                print(f"  (try {failed} of run {i + 1} never started: {stuck}; trying again)", flush=True)
                clear_the_way(args.serial)
        row = {"label": args.label, "run": i, "marks": marks, "derived": derived(marks)}
        rows.append(row)
        with open(OUT, "a") as f:
            f.write(json.dumps(row) + "\n")
        first = row["derived"].get("submit->pixel.first")
        print(f"run {i + 1}/{args.runs}: first live pixel {first} ms after submit", flush=True)
        time.sleep(args.pause)
    adb(args.serial, "shell", "am", "force-stop", args.package)
    summarise(rows, args.label)


if __name__ == "__main__":
    main()
