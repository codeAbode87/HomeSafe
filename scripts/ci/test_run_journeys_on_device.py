"""Check what counts as a pass, with a stand-in adb and no device."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import xml.etree.ElementTree as ET

SCRIPT = Path(__file__).with_name("run_journeys_on_device.py")
WORKFLOW = (SCRIPT.parents[2] / ".github/workflows/clip-tests.yml").read_text()
TESTS = ["com.example.ClipTest#saves", "com.example.ClipTest#downloads"]


def case(name, code, stack=None):
    cls, method = name.split("#")
    fields = f"INSTRUMENTATION_STATUS: class={cls}\nINSTRUMENTATION_STATUS: test={method}\n"
    end = f"INSTRUMENTATION_STATUS: stack={stack}\n" if stack else ""
    return f"{fields}INSTRUMENTATION_STATUS_CODE: 1\n{fields}{end}INSTRUMENTATION_STATUS_CODE: {code}\n"


DONE = "INSTRUMENTATION_RESULT: stream=\n\nOK\n\nINSTRUMENTATION_CODE: -1\n"


class DeviceJourneys(unittest.TestCase):
    def run_script(self, log, tests=TESTS, install="Success"):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "log").write_text(log)
            (root / "aapt2").write_text("#!/bin/sh\necho com.example.test\n")
            (root / "adb").write_text(f'#!/bin/sh\necho "$*" >> "{root}/calls"\n'
                                      f'case "$1" in install) echo "{install}" ;; shell) cat "{root}/log" ;; esac\n')
            for tool in ("aapt2", "adb"):
                (root / tool).chmod(0o700)
            result = subprocess.run(
                [sys.executable, "-I", "-B", str(SCRIPT), "app.apk", str(root / "out/results.xml"), "--aapt2", str(root / "aapt2"),
                 "--delay-ms", "8000", *tests], text=True, capture_output=True,
                env=dict(os.environ, PATH=temp + os.pathsep + os.environ["PATH"]))
            calls = (root / "calls").read_text().splitlines() if (root / "calls").exists() else []
            xml = root / "out/results.xml"
            return result, calls, ET.parse(xml).getroot() if xml.exists() else None

    def test_both_pass(self):
        result, calls, xml = self.run_script(case(TESTS[0], 0) + case(TESTS[1], 0) + DONE)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(calls, ["install -r -t app.apk",
                                 "shell am instrument -w -r -e delay_msec 8000 -e class " + ",".join(TESTS)
                                 + " com.example.test/androidx.test.runner.AndroidJUnitRunner"])
        self.assertEqual([c.get("name") for c in xml.iter("testcase")], ["saves", "downloads"])

    def test_anything_else_fails(self):
        good = case(TESTS[0], 0)
        for name, log in (("failed", good + case(TESTS[1], -2, "boom\n  at a.b(C.kt:1)") + DONE),
                          ("skipped", good + case(TESTS[1], -3) + DONE), ("assumption", good + case(TESTS[1], -4) + DONE),
                          ("missing", good + DONE), ("twice", good + good + case(TESTS[1], 0) + DONE),
                          ("other", good + case(TESTS[1], 0) + case("com.example.Other#test", 0) + DONE),
                          ("crashed", good + case(TESTS[1], 0) + "INSTRUMENTATION_RESULT: shortMsg=Process crashed.\nINSTRUMENTATION_CODE: 0\n"),
                          ("cut off", good + case(TESTS[1], 0)), ("empty", "")):
            with self.subTest(name=name):
                result, _, xml = self.run_script(log)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("::error::", result.stdout)
                if name == "failed":
                    self.assertEqual(xml.find("testcase/failure").text, "boom\n  at a.b(C.kt:1)")

    def test_nothing_runs_without_an_install_or_with_unsafe_names(self):
        result, calls, _ = self.run_script("", install="Failure [INSTALL_FAILED]")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(calls), 1)
        for tests in (["com.example.ClipTest"], ["a.B#c;reboot"], [TESTS[0], TESTS[0]]):
            result, calls, _ = self.run_script("", tests)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(calls, [])

    def test_the_workflow_builds_with_tandoor_before_the_emulator_starts(self):
        self.assertNotIn("gradle", WORKFLOW.lower())
        self.assertLess(WORKFLOW.index("tandoor device-test :app"), WORKFLOW.index("android-emulator-runner@"))
        for name in ("aClipCutInTheEditorIsSavedToDownloadsAsAVideoThatPlays", "aDetectionsClipDownloadsAsAVideoThatPlays"):
            self.assertEqual(WORKFLOW.count("ClipJourneyTest#" + name), 1)
        self.assertIn("--delay-ms 8000", WORKFLOW)


if __name__ == "__main__":
    unittest.main()
