"""What scripts/ci/ios_on_linux.py makes of the test executable's and the runner's answers."""
from pathlib import Path
import importlib.util
import plistlib
import tempfile
import unittest
from unittest import mock

spec = importlib.util.spec_from_file_location("ios_on_linux", Path(__file__).with_name("ios_on_linux.py"))
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)

LIST = """[apksim] data slot /root/data pid 1
a.FirstTest.
  one
  two
a.uitest.ScreenTest.
  draws
a.EmptyTest.
[apksim] exit 0: the app's main returned
"""


def lines(*events):
    return "".join(f"##teamcity[{event}]\n" for event in events)


class ListTest(unittest.TestCase):
    def test_the_classes_and_their_tests_are_read(self):
        self.assertEqual(script.listed(LIST), {"a.FirstTest": ["one", "two"], "a.uitest.ScreenTest": ["draws"]})

    def test_every_class_is_in_exactly_one_part(self):
        classes = {f"a.C{i}Test": ["x"] * (i % 7 + 1) for i in range(40)} | {f"a.uitest.S{i}Test": ["x"] for i in range(6)}
        parts = script.split(classes, 4)
        self.assertEqual(len(parts), 4)
        self.assertEqual(sorted(name for part in parts for name in part), sorted(classes))
        self.assertLessEqual(max(sum(".uitest." in name for name in part) for part in parts), 2)

    def test_no_part_is_empty(self):  # an empty filter would run everything
        self.assertEqual(script.split({"a.OneTest": ["x"]}, 4), [["a.OneTest"]])


class OutcomeTest(unittest.TestCase):
    def test_each_test_has_its_outcome(self):
        found = script.outcomes(lines(
            "testSuiteStarted name='a.FirstTest' locationHint='ktest:suite://a.FirstTest'",
            "testStarted name='passes' locationHint='x'", "testFinished name='passes' duration='1'",
            "testStarted name='fails' locationHint='x'",
            "testFailed name='fails' message='Expected <|[1|]>, it|'s <2>' details='at a|nat b'", "testFinished name='fails' duration='1'",
            "testIgnored name='skipped'",
            "testSuiteFinished name='a.FirstTest'",
            "testSuiteStarted name='a.LastTest'", "testStarted name='crashes'"))
        self.assertEqual(found, {
            "a.FirstTest.passes": "passed",
            "a.FirstTest.fails": "Expected <[1]>, it's <2>\nat a\nat b",
            "a.FirstTest.skipped": "ignored",
            "a.LastTest.crashes": "the run ended during this test"})


class RunTest(unittest.TestCase):
    def run_with(self, part, listing=LIST, status=0):
        with tempfile.TemporaryDirectory() as out, \
                mock.patch.object(script.subprocess, "run", return_value=mock.Mock(stdout=listing, returncode=status)), \
                mock.patch.object(script, "run_part", side_effect=part):
            return script.run_tests("image", Path("Tests.app"), Path(out), 1, 1)

    def test_a_test_that_never_ran_is_not_a_pass(self):
        results, problems = self.run_with(lambda *_: ({"a.FirstTest.one": "passed"}, 0))
        self.assertEqual(results, {"a.FirstTest.one": "passed", "a.FirstTest.two": "never ran", "a.uitest.ScreenTest.draws": "never ran"})
        self.assertEqual(problems, [])

    def test_a_crash_after_the_last_test_counts(self):
        _, problems = self.run_with(lambda *_: ({"a.FirstTest.one": "passed"}, 134))
        self.assertIn("exit 134", problems[0])

    def test_a_failed_test_explains_the_exit_status_itself(self):
        self.assertEqual(self.run_with(lambda *_: ({"a.FirstTest.one": "wrong"}, 1))[1], [])

    def test_an_executable_that_does_not_start_is_a_problem(self):
        self.assertEqual(len(self.run_with(None, listing="[apksim] exit 2", status=2)[1]), 1)
        self.assertEqual(len(self.run_with(None, listing="")[1]), 1)


class AppTest(unittest.TestCase):
    SIGN_IN = " ".join(map(script.string, ("connection_connect", "connection_all_apps", "weather_drawer_title")))

    def drive(self, sign_in=SIGN_IN, drawer=script.string(script.ONLY_IN_DRAWER), **answers):
        screens = [sign_in, drawer]
        given = {"tap-text": "tapped 1,2", "settle": "settled", "shot": "ok", "gaps": "none", **answers}

        def control(command):
            verb = command.split()[0]
            if verb == "tap-text" and given[verb].startswith("tapped"):
                screens.pop(0)
            return screens[0] if verb == "nodes" else given[verb]
        return script.drive(control, "/out/app.png")

    def test_the_drawer_opens(self):
        self.assertEqual(self.drive(), [])

    def test_a_tap_that_opens_nothing_fails(self):
        with mock.patch.object(script.time, "monotonic", side_effect=range(0, 10000, 15)), mock.patch.object(script.time, "sleep"):
            self.assertIn("never came", self.drive(drawer=self.SIGN_IN)[0])

    def test_a_sign_in_screen_with_the_drawers_words_fails(self):
        self.assertIn("on the sign-in screen too", self.drive(sign_in=f"{self.SIGN_IN} {script.string(script.ONLY_IN_DRAWER)}")[0])

    def test_a_gap_fails(self):
        self.assertIn("setAutomationElements", self.drive(gaps="setAutomationElements:")[0])

    def test_a_button_that_cannot_be_tapped_fails(self):
        self.assertIn("not found", self.drive(**{"tap-text": "not found: x"})[0])

    def test_a_missing_picture_fails(self):
        self.assertIn("No screenshot", self.drive(shot="error: no")[0])


class PackageTest(unittest.TestCase):
    def test_the_executable_becomes_an_app_with_its_resources(self):
        with tempfile.TemporaryDirectory() as folder:
            tests = Path(folder) / "allDebugTest"
            (tests / "compose-resources").mkdir(parents=True)
            (tests / "all.kexe.dSYM").mkdir()
            (tests / "all.kexe").write_bytes(b"")
            app = script.package(tests, Path(folder))
            self.assertEqual(sorted(p.name for p in app.iterdir()), ["Info.plist", "all.kexe", "compose-resources"])
            self.assertEqual(plistlib.loads((app / "Info.plist").read_bytes())["CFBundleExecutable"], "all.kexe")
            self.assertTrue((app / "all.kexe").stat().st_mode & 0o100)


class SummaryTest(unittest.TestCase):
    def test_it_names_what_failed(self):
        text = script.summary({"a.T.x": "passed", "a.T.y": "wrong\nat z", "a.T.z": "ignored"}, ["Part 1 ended"], [])
        self.assertIn("1 passed, 1 failed, 1 ignored", text)
        self.assertIn("- `a.T.y`: wrong\n", text)
        self.assertIn("- Part 1 ended", text)


if __name__ == "__main__":
    unittest.main()
