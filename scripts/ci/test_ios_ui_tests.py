"""What scripts/ci/ios_ui_tests.py decides: which simulator to make, what a run's results mean, and what it cleans up."""
from pathlib import Path
import importlib.util
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest

spec = importlib.util.spec_from_file_location("ios_ui_tests", Path(__file__).with_name("ios_ui_tests.py"))
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)


def runtime(version, phones=("iPhone 16", "iPhone 17", "iPhone 17 Pro", "iPhone Air", "iPad mini"), available=True, platform="iOS"):
    return {"identifier": f"{platform}-{version}", "version": version, "isAvailable": available, "platform": platform,
            "supportedDeviceTypes": [{"name": name, "identifier": name.replace(" ", "-")} for name in phones]}


class SimulatorTest(unittest.TestCase):
    def test_the_newest_ios_and_its_newest_plain_iphone(self):
        self.assertEqual(script.choose([runtime("26.1"), runtime("26.10"), runtime("26.2")]), ("iOS-26.10", "iPhone-17"))

    def test_one_that_cannot_run_the_tests_is_passed_over(self):
        others = [runtime("27.0", available=False), runtime("26.4", platform="tvOS"), runtime("18.6")]
        self.assertEqual(script.choose([*others, runtime("26.0")])[0], "iOS-26.0")
        with self.assertRaisesRegex(RuntimeError, "downloadPlatform"):  # no native tab bar before iOS 26
            script.choose(others)

    def test_only_a_killed_runs_simulator_is_abandoned(self):
        devices = {"iOS-26-1": [{"udid": "dead", "name": "HomeSafe UI tests 11"}, {"udid": "running", "name": "HomeSafe UI tests 12"},
                                {"udid": "somebody's", "name": "iPhone 17"}, {"udid": "named alike", "name": "HomeSafe UI tests mine"}]}
        self.assertEqual(script.abandoned(devices, lambda pid: pid == 12), ["dead"])

    def test_a_process_is_running_until_it_is_not(self):
        self.assertTrue(script.is_running(os.getpid()))
        gone = subprocess.Popen(["true"])
        gone.wait()
        self.assertFalse(script.is_running(gone.pid))

    def test_the_app_is_where_xcode_says(self):
        settings = [{"target": name, "buildSettings": {"TARGET_BUILD_DIR": "/built", "FULL_PRODUCT_NAME": product}}
                    for name, product in (("WorkoutWidget", "WorkoutWidget.appex"), ("iosApp", "HomeSafe.app"))]
        self.assertEqual(script.product(settings, "iosApp"), Path("/built/HomeSafe.app"))


class ResultTest(unittest.TestCase):
    TESTS = {"testNodes": [{"nodeType": "Test Plan", "name": "iosApp", "children": [{"nodeType": "Test Suite", "name": "AppUITests", "children": [
        {"nodeType": "Test Case", "name": "testOne()", "result": "Passed", "durationInSeconds": 9.6},
        {"nodeType": "Test Case", "name": "testTwo()", "result": "Failed", "durationInSeconds": 40, "children": [
            {"nodeType": "Failure Message", "name": "Waited 30 seconds for the Home page. On screen:\n…"}]}]}]}]}

    def test_each_test_has_its_result_and_why(self):
        self.assertEqual(script.outcomes(self.TESTS), [
            ("testOne()", "Passed", 9.6, ""),
            ("testTwo()", "Failed", 40, "Waited 30 seconds for the Home page. On screen:\n…")])

    def test_a_run_passes_only_when_every_test_ran_and_passed(self):
        passed, failed, skipped = (("a", result, 1, "") for result in ("Passed", "Failed", "Skipped"))
        self.assertIsNone(script.verdict(0, [passed]))
        self.assertEqual(script.verdict(65, [passed, failed]), "a failed")
        self.assertEqual(script.verdict(0, [passed, skipped]), "a skipped")
        self.assertEqual(script.verdict(0, []), "no test ran")
        self.assertEqual(script.verdict(65, [passed]), "xcodebuild ended with 65")

    def test_the_summary_names_the_failure_in_a_line(self):
        text = script.summary(script.outcomes(self.TESTS), "testTwo() failed", 61.4)
        self.assertIn("failed, testTwo() failed (61 s", text)
        self.assertIn("- testTwo(): failed, 40 s: Waited 30 seconds for the Home page. On screen:\n", text)
        self.assertNotIn("…", text)

    def test_pictures_are_named_after_their_test_in_order_and_the_rest_dropped(self):
        def shown(file, name, at):
            return {"exportedFileName": file, "suggestedHumanReadableName": name, "timestamp": at}
        uuid = "E6A5BF88-2970-4A88-A8AB-E7EBD4005016"
        self.assertEqual(script.names([{"testIdentifier": "AppUITests/testOne()", "attachments": [
            shown("b.png", f"Home, Back Yard_0_{uuid}.png", 2.0), shown("a.png", f"Filled in_0_{uuid}.png", 1.0),
            shown("c", "UI Snapshot", 0.5)]}]), {"a.png": "testOne-01-Filled in.png", "b.png": "testOne-02-Home, Back Yard.png"})


class ServerTest(unittest.TestCase):
    def fake(self, body):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        command = Path(folder.name) / "fake"
        command.write_text(f"#!/bin/sh\n{body}\n")
        command.chmod(0o755)
        return command, Path(folder.name) / "log"

    def test_it_is_where_it_says_and_stops_with_what_it_started(self):
        server, address = script.start_server(*self.fake(
            "sleep 60 & echo child $!\necho 'Fake Frigate listening on 127.0.0.1:4 — sign in at http://localhost:4 as admin / x'\nwait"))
        self.assertEqual(address, "http://localhost:4")
        child = int((Path(server.args[0]).parent / "log").read_text().split()[1])
        script.stop(server)
        for _ in range(50):
            if not script.is_running(child):
                break
            time.sleep(0.1)
        self.assertFalse(script.is_running(child))
        script.stop(server)  # and once more does no harm

    def test_one_that_ends_at_once_fails_with_what_it_said(self):
        with self.assertRaisesRegex(RuntimeError, "no Java here"):
            script.start_server(*self.fake("echo no Java here; exit 1"))

    def test_a_cancelled_run_still_cleans_up_even_when_told_twice(self):
        code = ("import importlib.util, signal, sys, time\n"
                f"spec = importlib.util.spec_from_file_location('s', {script.__file__!r}); s = importlib.util.module_from_spec(spec)\n"
                "spec.loader.exec_module(s)\n"
                "for number in s.STOPS: signal.signal(number, s.end)\n"
                "try:\n    print('ready', flush=True); time.sleep(30)\n"
                "finally:\n    print('cleaning', flush=True); time.sleep(0.5); print('cleaned', flush=True)\n")
        run = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
        self.assertEqual(run.stdout.readline(), "ready\n")
        run.send_signal(signal.SIGINT)
        self.assertEqual(run.stdout.readline(), "cleaning\n")
        run.send_signal(signal.SIGTERM)
        self.assertEqual(run.communicate(timeout=10)[0], "cleaned\n")
        self.assertEqual(run.returncode, 128 + signal.SIGINT)


if __name__ == "__main__":
    unittest.main()
