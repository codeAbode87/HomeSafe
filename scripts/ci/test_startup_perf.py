"""Exercise the startup gate's build handoff and timing protocol without an emulator."""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import call, patch


CI = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("bench", CI.parent / "bench-first-live-pixel.py")
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


class StartupBuildTest(unittest.TestCase):
    def build(self, command):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wrapper = root / "gradlew"
            wrapper.write_text("#!/bin/bash\nset -eu\n" + command + "\n")
            wrapper.chmod(0o755)
            script = CI / "startup-build.sh"
            options = dict(cwd=root, env={**os.environ, "RUNNER_TEMP": tmp},
                           capture_output=True, text=True, timeout=15)
            subprocess.run([script, "start"], check=True, **options)
            finish = subprocess.run([script, "finish"], **options)
            apk = root / "build/startup-perf/head.apk"
            return finish, apk.read_text() if apk.exists() else None

    def test_waits_for_the_gradle_output(self):
        finish, apk = self.build("""
            output=androidApp/build/outputs/apk/benchmarkRelease
            grep -q '10.0.2.2:8971' local.credentials.properties
            mkdir -p "$output"
            sleep 0.2
            echo built > "$output/androidApp-benchmarkRelease.apk"
        """)
        self.assertEqual(0, finish.returncode, finish)
        self.assertEqual("built\n", apk)

    def test_propagates_gradle_errors_and_output(self):
        finish, apk = self.build("echo 'compile failed' >&2; exit 17")
        self.assertEqual(17, finish.returncode)
        self.assertIn("compile failed", finish.stdout)
        self.assertIsNone(apk)


class StartupTimingTest(unittest.TestCase):
    def test_zero_settle_waits_for_the_aggregate_pixel_line(self):
        camera = {"signin.submit": 2500, "pixel front_door": 3100}
        with patch.object(bench, "adb", return_value="TotalTime: 812"), \
             patch.object(bench, "find_bounds", return_value=(10, 20)), \
             patch.object(bench, "milestones", side_effect=[camera, {**camera, "pixel.first": 3102}]), \
             patch.object(bench.time, "sleep") as sleep:
            marks = bench.run_once("emulator", "app", 1, 30, 0, {})
        sleep.assert_called_once_with(0.25)
        self.assertEqual(812, marks["launch.totalTime"])
        self.assertEqual(602, bench.derived(marks)["submit->pixel.first"])

    def test_camera_line_without_pixel_first_cannot_pass(self):
        with patch.object(bench, "adb", return_value="TotalTime: 812"), \
             patch.object(bench, "find_bounds", return_value=(10, 20)), \
             patch.object(bench, "milestones", return_value={"pixel front_door": 3100}):
            with self.assertRaisesRegex(TimeoutError, "pixel.first missing"):
                bench.run_once("emulator", "app", 1, 0, 0, {})

    def test_server_wait_counts_towards_force_stop_pause(self):
        args = ["bench", "--serial", "emu", "--package", "app", "--go2rtc", "http://localhost",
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
        self.assertEqual([call("emu", "shell", "am", "force-stop", "app")] * 2, adb.call_args_list)
        self.assertEqual([call(1), call(0)], sleep.call_args_list)
