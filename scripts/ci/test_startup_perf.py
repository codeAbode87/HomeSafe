"""The cold-launch gate: its build step, what it reads from apksim, and when it fails a build."""

import contextlib
import importlib.util
import io
import json
import os
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import call, patch

CI = Path(__file__).resolve().parent


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gate = load("startup_perf", CI / "startup-perf.py")
bench = gate.bench

LOG = """\
[apksim] jvm-main                  24 ms  cpu     80 ms  [main cpu 25 blocked 0 waited 0]
[0.1s][info][class,load] android.app.Activity source: jar:file:/opt/apksim/work/runtime/android-all-flat.jar
[0.2s][info][class,load] a.b source: apksim:/app/
[apksim]   native-lib-dir-done    259 ms  cpu    470 ms  [SDK 36 Main Thread cpu 105 blocked 0 waited 0]
[0.3s][info][class,load] a.c$d source: apksim:/app/
[0.3s][info][class,load] a.b source: apksim:/app/
[apksim] loaded libsqliteJni.so    576 ms  cpu    800 ms  [DefaultDispatcher-worker-11 cpu 26 blocked 0 waited 0]
[apksim] first-frame              700 ms  cpu   1240 ms  [SDK 36 Main Thread cpu 520 blocked 3 waited 0]
[0.9s][info][class,load] a.e source: apksim:/app/
"""

LOGCAT = """\
12-19 16:44:08.339 I/HomeSafeTTFP( 6018): signin.submit +508ms
12-19 16:44:08.500 D/HomeSafeLive( 6018): front_door: webrtc join failed
12-19 16:44:09.839 I/HomeSafeTTFP( 6018): pixel front_door +1870ms
12-19 16:44:09.839 I/HomeSafeTTFP( 6018): pixel.first +1870ms
12-19 16:44:10.000 I/HomeSafeTTFP( 6018): pixel.first +1999ms
"""


class StartupBuildTest(unittest.TestCase):
    def build(self, command):
        with tempfile.TemporaryDirectory() as tmp:
            checkout = Path(tmp) / "base"
            checkout.mkdir()
            (checkout / "local.properties").write_text("sdk.dir=/sdk\nTEST_USERNAME=someone\n")
            tandoor = Path(tmp) / "tandoor"
            tandoor.write_text("#!/bin/bash\nset -eu\n" + command + "\n")
            tandoor.chmod(0o755)
            apk = Path(tmp) / "out/base.apk"
            done = subprocess.run([CI / "startup-build.sh", checkout, apk], capture_output=True, text=True, timeout=15,
                                  env=dict(os.environ, HOMESAFE_TANDOOR=str(tandoor)))
            return done, apk.read_text() if apk.exists() else None

    def test_builds_the_checkout_with_the_fakes_sign_in(self):
        done, apk = self.build("""
            output=.tandoor/benchmarkRelease/androidApp
            mkdir -p "$output"
            { echo "$@"; cat local.properties; } > "$output/androidApp-benchmarkRelease.apk"
        """)
        self.assertEqual(0, done.returncode, done)
        self.assertEqual("build :androidApp --variant benchmarkRelease --locked --once\nsdk.dir=/sdk\n"
                         "TEST_SERVER_URL=http://localhost:8971\nTEST_USERNAME=admin\nTEST_PASSWORD=correct-horse\n", apk)

    def test_a_failed_build_leaves_no_apk(self):
        done, apk = self.build("echo 'compile failed' >&2; exit 17")
        self.assertEqual(17, done.returncode)
        self.assertIn("compile failed", done.stderr)
        self.assertIsNone(apk)


class LaunchTest(unittest.TestCase):
    def test_both_builds_start_fresh_with_runtime_permissions(self):
        with tempfile.TemporaryDirectory() as out, patch.object(subprocess, "Popen") as launch:
            for label in ("base", "head"):
                gate.Side(label, label + ".apk", SimpleNamespace(out=out)).launch()
                command = launch.call_args.args[0]
                self.assertIn("--headless", command)
                self.assertIn("--fresh", command)
                self.assertEqual("grant", command[command.index("--permissions") + 1])


class ReadingTest(unittest.TestCase):
    def test_the_launch_is_timed_from_where_the_app_starts(self):
        self.assertEqual({"launch.wall": 441, "launch.cpu": 415, "launch.total": 700},
                         gate.launch_metrics(gate.launch_marks(LOG)))

    def test_a_renamed_mark_is_an_error_rather_than_a_number(self):
        with self.assertRaisesRegex(gate.Broken, "native-lib-dir-done"):
            gate.launch_metrics(gate.launch_marks(LOG.replace("native-lib-dir-done", "native-ready")))

    def test_the_pixel_is_timed_by_the_real_clock(self):
        self.assertEqual({"pixel": 1500, "pixel.appClock": 1362}, gate.pixel_metrics(gate.milestones(LOGCAT)))

    def test_counts_the_apps_own_classes_up_to_the_first_frame(self):
        self.assertEqual(2, gate.classes_loaded(LOG))
        self.assertEqual(0, gate.classes_loaded(LOG.replace("first-frame", "gone")))

    def test_app_logging_splits_the_class_tag_from_its_name(self):
        for interruption in ("unrelated log\nINFO: ready\n", "[apksim] ", " "):
            split = LOG.replace("[class,load] a.c$d", "[class,load] " + interruption + "a.c$d")
            self.assertEqual(2, gate.classes_loaded(split))

    def test_frame_interrupts_a_jvm_class_load(self):
        marker = "[apksim] first-frame   3091 ms  cpu   5990 ms  [SDK 37 Main Thread cpu 1794 blocked 0 waited 65]\n"
        load = "[3.077s][info][class,load] late.One source: apksim:/app/\n"
        before = LOG.split("[apksim] first-frame")[0]
        for prefix in ("[3.077s]", "[3.077s][info]", "[3.077s][info][class,load] "):
            with self.subTest(prefix=prefix):
                log = before + prefix + marker + load[len(prefix):]
                self.assertEqual(2, gate.classes_loaded(log))

    def test_frame_inside_jvm_decorations_and_class_payload(self):
        before = LOG.split("[apksim] first-frame")[0]
        for decorations in ("", "[1.220s]", "[1.220s][info]", "[1.220s][info][class,load]"):
            for space in ("", " "):
                with self.subTest(decorations=decorations, space=space):
                    log = (before + "[apksim] " + decorations + "first-frame" + space
                           + "mm2 source: apksim:/app/\n            1231 ms  cpu   2020 ms  [SDK 37 Main Thread]\n")
                    self.assertEqual(2, gate.classes_loaded(log))

    def test_jvm_output_interrupts_the_frame_timing(self):
        split = LOG.replace("first-frame              700 ms  cpu",
                            "first-frame   [2.411s][info][class,load] late.One source: apksim:/app/\n"
                            "2423[2.411s] ms[info][class,load] late.Two source: apksim:/app/\n  cpu")
        self.assertEqual(2, gate.classes_loaded(split))
        self.assertEqual(0, gate.classes_loaded("[0.1s][info][class,load] a.b source: apksim:/app/\n"
                                                "[apksim] exit 0: --exit-after-first-frame\n"))

    def test_nonzero_launch_is_rejected_even_with_a_frame(self):
        side = gate.Side("head", "head.apk", SimpleNamespace(out="."))
        with patch.object(side, "launch") as launch, patch.object(side, "output", return_value=LOG):
            launch.return_value.wait.return_value = 1
            with self.assertRaisesRegex(gate.Broken, "exited 1"):
                side.classes()
            launch.assert_called_once_with("--exit-after-first-frame", "--jvm", "-Xlog:class+load:stderr:none")

    def test_class_load_between_the_prefix_and_the_first_frame(self):
        split = LOG.replace("[apksim] first-frame",
                            "[apksim] [0.6s][info][class,load] a.d source: apksim:/app/\nfirst-frame")
        self.assertEqual(3, gate.classes_loaded(split))
        self.assertEqual(0, gate.classes_loaded(split.replace("first-frame", "first-frame missing")))


class JudgeTest(unittest.TestCase):
    """The decision, on runs spread as they were on a busy Mac (±8% around 370 ms)."""

    def rows(self, n=15, slower=0, pixel=0, seed=1):
        pick = random.Random(seed)
        return [{"launch.wall": pick.gauss(370, 30) + slower, "launch.cpu": pick.gauss(335, 25) + slower,
                 "launch.total": 650, "pixel": pick.gauss(1370, 40) + pixel, "pixel.appClock": 1330} for _ in range(n)]

    def over(self, **head):
        return gate.batch_table(self.rows(seed=2), self.rows(seed=3, **head))[1]

    def test_the_same_build_passes(self):
        self.assertEqual([], self.over())

    def test_a_slower_launch_and_a_later_picture_are_told_apart(self):
        self.assertEqual(["launch, wall", "launch, main thread CPU"], self.over(slower=100))
        self.assertEqual(["sign-in → first live pixel"], self.over(pixel=200))

    def test_a_large_difference_between_few_scattered_runs_is_not_significant(self):
        b, h, limit, p, bad = gate.judge([300, 320, 900], [310, 600, 950], 0.10, 30)
        self.assertGreater(h - b, limit)
        self.assertGreater(p, gate.ALPHA)
        self.assertFalse(bad)

    def test_a_significant_difference_under_the_floor_passes(self):
        self.assertFalse(gate.judge([100] * 10, [120] * 10, 0.10, 30)[4])

    def test_classes(self):
        self.assertFalse(gate.classes_line(2810, 2930)[1])
        self.assertTrue(gate.classes_line(2810, 3310)[1])


class DecisionTest(unittest.TestCase):
    def gate(self, head_batches, head_classes=2810):
        """Runs main() with the base at 370 ms and each batch of the head at the given time: (exit code, batches run)."""
        made = []

        class FakeSide:
            def __init__(self, label, apk, options):
                self.label, self.runs = label, 0
                made.append(self)

            def start(self): pass
            def stop(self): self.stopped = True
            def classes(self): return 2810 if self.label == "base" else head_classes

            def run(self):
                # The first run, before the batches, is a warm-up.
                at = 370 if self.label == "base" or not self.runs else head_batches[(self.runs - 1) // 5]
                self.runs += 1
                wall = at + self.runs % 5
                return {"launch.wall": wall, "launch.cpu": 335, "launch.total": 650, "pixel": 1370, "pixel.appClock": 1330}

        with tempfile.TemporaryDirectory() as tmp, patch.object(gate, "Side", FakeSide), \
             patch.object(gate.os, "chdir"), patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": f"{tmp}/summary"}), \
             patch.object(sys, "argv", ["startup-perf.py", "image", "b.apk", "h.apk", "--runs", "5", "--out", tmp]), \
             contextlib.redirect_stdout(io.StringIO()):
            try:
                gate.main()
                code = 0
            except SystemExit as exit:
                code = exit.code
            self.assertIn("| launch, wall |", Path(tmp, "summary").read_text())
        self.assertTrue(all(side.stopped for side in made))
        return code, (made[0].runs - 1) // 5

    def test_one_batch_is_enough_to_pass(self):
        self.assertEqual((0, 1), self.gate([370]))

    def test_over_twice_fails(self):
        code, batches = self.gate([470, 470])
        self.assertIn("launch, wall", code)
        self.assertEqual(2, batches)

    def test_over_once_is_cleared_by_the_next_batch(self):
        self.assertEqual((0, 2), self.gate([470, 372]))

    def test_more_classes_fail_without_a_second_batch(self):
        code, batches = self.gate([370], head_classes=3400)
        self.assertIn("app classes", code)
        self.assertEqual(1, batches)

    def test_a_broken_run_is_tried_once_more(self):
        class Flaky:
            label, left = "head", 1

            def run(self):
                if self.left:
                    self.left -= 1
                    raise gate.Broken("no first frame")
                return {"launch.wall": 1}
        with contextlib.redirect_stdout(io.StringIO()):
            broke = []
            self.assertEqual({"launch.wall": 1}, gate.measured(Flaky(), broke))
            self.assertEqual(["head: no first frame"], broke)
            broken = Flaky()
            broken.left = 2
            with self.assertRaises(gate.Broken):
                gate.measured(broken, [])

    def test_a_run_that_never_drew_a_camera_fails_and_is_in_the_summary(self):
        class Lost:
            label, runs = "head", 0

            def run(self):
                self.runs += 1
                if self.runs == 1:
                    raise gate.NoPicture("no camera drew within 60 s")
                return {"launch.wall": 1}
        with contextlib.redirect_stdout(io.StringIO()):
            lost, broke = Lost(), []
            with self.assertRaises(gate.NoPicture):
                gate.measured(lost, broke)
            self.assertEqual((1, ["head: no camera drew within 60 s"]), (lost.runs, broke))
            # The warm-up isn't counted, so it may be taken again.
            self.assertEqual({"launch.wall": 1}, gate.measured(Lost(), [], warm_up=True))


class BenchTimingTest(unittest.TestCase):
    """scripts/bench-first-live-pixel.py, which times a phone by hand and lends the gate its adb helpers."""

    def test_zero_settle_waits_for_the_aggregate_pixel_line(self):
        camera = {"signin.submit": 2500, "pixel front_door": 3100}
        with patch.object(bench, "adb", return_value="TotalTime: 812"), \
             patch.object(bench, "find_bounds", return_value=(10, 20)), \
             patch.object(bench, "milestones", side_effect=[camera, {**camera, "pixel.first": 3102}]), \
             patch.object(bench.time, "sleep") as sleep:
            marks = bench.run_once("phone", "app", 1, 30, 0, {})
        sleep.assert_called_once_with(0.25)
        self.assertEqual(812, marks["launch.totalTime"])
        self.assertEqual(602, bench.derived(marks)["submit->pixel.first"])

    def test_camera_line_without_pixel_first_cannot_pass(self):
        with patch.object(bench, "adb", return_value="TotalTime: 812"), \
             patch.object(bench, "find_bounds", return_value=(10, 20)), \
             patch.object(bench, "milestones", return_value={"pixel front_door": 3100}):
            with self.assertRaisesRegex(TimeoutError, "pixel.first missing"):
                bench.run_once("phone", "app", 1, 0, 0, {})

    def test_server_wait_counts_towards_force_stop_pause(self):
        args = ["bench", "--serial", "phone", "--package", "app", "--go2rtc", "http://localhost",
                "--idle-extra", "1", "--runs", "1", "--pause", "0"]
        with tempfile.TemporaryDirectory() as tmp, patch.object(bench, "OUT", str(Path(tmp) / "runs")), \
             patch.object(sys, "argv", args), patch.object(bench, "adb") as adb, \
             patch.object(bench, "wait_for_idle_go2rtc", return_value=0), \
             patch.object(bench.time, "monotonic", side_effect=[0, 1.3]), \
             patch.object(bench.time, "sleep") as sleep, patch("builtins.print"), \
             patch.object(bench, "run_once", return_value={"launch.totalTime": 812}):
            bench.main()
            self.assertEqual(812, json.loads(Path(bench.OUT).read_text())["marks"]["launch.totalTime"])
        # One stop before measurement and one at the end of the block.
        self.assertEqual([call("phone", "shell", "am", "force-stop", "app")] * 2, adb.call_args_list)
        self.assertEqual([call(1), call(0)], sleep.call_args_list)
