"""How the device tests run on apksim: which ones axiom's selection leaves in, what a failure counts as, and the
release every workflow pins."""
import contextlib, glob, importlib.util, io, json, os, re, shutil, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("apksim_device_tests", f"{HERE}/apksim-device-tests.py")
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)

JOURNEY = script.JOURNEYS + ".ClipJourneyTest"


class FeatureTest(unittest.TestCase):
    def test_only_a_module_that_builds_device_tests_must_have_an_apk(self):
        with contextlib.chdir(os.path.join(HERE, "..", "..")):
            self.assertTrue(script.has_device_tests("home"))
            self.assertFalse(script.has_device_tests("charging"))
            self.assertFalse(script.has_device_tests("nothing"))


class SelectionTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)
        self.suites = [(name, f"{name}.apk", f"{name}.apk", []) for name in ("shared", "home", "app", "journeys", "e2e")]
        self.compile("shared/build/classes/kotlin/android/deviceTest", "a.SharedTest", "one", "two")
        self.compile("features/home/build/classes/kotlin/android/deviceTest", "a.HomeTest", "opens")
        self.compile("app/build/classes/kotlin/android/deviceTest", "a.AppTest", "starts")
        self.compile("app/build/classes/kotlin/android/deviceTest", JOURNEY, "plays")
        self.compile("androidApp/build/intermediates/javac/debugAndroidTest/compile/classes", "a.EndToEndTest", "signsIn")
        self.recorded = {"a.SharedTest#one": "shared", "a.SharedTest#two": "shared", "a.HomeTest#opens": "home",
                         "a.AppTest#starts": "app", f"{JOURNEY}#plays": "journeys", "a.EndToEndTest#signsIn": "e2e"}
        self.always = set()

    def compile(self, folder, cls, *methods):
        path = f"{folder}/{cls.replace('.', '/')}.class"
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(b"\0".join(m.encode() for m in (*methods, *(["Lorg/junit/Test;"] if methods else []))))

    def select(self, *tests):
        with open("selected.txt", "w") as f:
            f.writelines(f"{t}\n" for t in tests)
        with open("suites.tsv", "w") as f:
            f.writelines(f"{t}\t{s}\t{'always' if t in self.always else 'witness'}\n" for t, s in self.recorded.items())
        with contextlib.redirect_stdout(io.StringIO()):
            suites, skipped = script.only_selected(self.suites, "selected.txt", "suites.tsv")
        return {name: args for name, _, _, args in suites}, skipped

    def test_nothing_selected_still_runs_the_entire_e2e_suite(self):
        self.assertEqual(({"e2e": []}, 5), self.select())

    def test_a_test_runs_in_the_suite_that_holds_it(self):
        chosen, skipped = self.select("a.SharedTest#one", f"{JOURNEY}#plays", "a.EndToEndTest#signsIn")
        self.assertEqual({"shared": ["-e", "class", "a.SharedTest#one"], "journeys": ["-e", "class", JOURNEY],
                          "e2e": []}, chosen)
        self.assertEqual(3, skipped)

    def test_a_test_without_a_witness_always_runs(self):
        self.always = {"a.HomeTest#opens"}
        self.assertEqual({"home", "e2e"}, set(self.select()[0]))

    def test_a_new_test_runs(self):
        self.compile("app/build/classes/kotlin/android/deviceTest", "a.NewTest", "works")
        self.assertEqual({"e2e": [], "app": ["-e", "class", "a.NewTest"]}, self.select("a.NewTest#works")[0])

    def test_a_host_only_or_deleted_class_is_dropped(self):
        self.assertEqual({"e2e": []}, self.select("a.HostOnlyTest#runs")[0])

    def test_a_renamed_test_runs_its_class(self):
        self.recorded["a.SharedTest#old"] = "shared"
        self.assertEqual({"e2e": [], "shared": ["-e", "class", "a.SharedTest"]}, self.select("a.SharedTest#old")[0])

    def test_a_class_that_lost_its_last_test_runs_its_suite(self):
        self.compile("shared/build/classes/kotlin/android/deviceTest", "a.Helper")
        self.recorded["a.Helper#gone"] = "shared"
        self.assertEqual({"e2e": [], "shared": []}, self.select("a.Helper#gone")[0])

    def test_a_class_that_moved_runs_where_it_is_now(self):
        self.recorded["a.HomeTest#opens"] = "shared"
        self.assertEqual({"e2e": [], "home": ["-e", "class", "a.HomeTest"]}, self.select("a.HomeTest#opens")[0])

    def test_missing_compiled_classes_are_an_error(self):
        os.rename("features/home/build", "features/home/moved")
        with self.assertRaises(SystemExit):
            self.select("a.HomeTest#opens")

    def test_an_empty_record_is_an_error(self):
        self.recorded = {}
        with self.assertRaises(SystemExit):
            self.select("a.HomeTest#opens")


FAKE_INSTRUMENT = """
import json, sys
args = sys.argv[1:]
with open("calls.jsonl", "a") as f:
    f.write(json.dumps(args) + "\\n")
fails = "FAILS_ALONE" in open("mode").read() or "--isolate" not in args
broken = ("androidApp" if "E2E_RETRY" in open("mode").read() else "core-data") in args[0] and fails
with open(args[args.index("--xml") + 1], "w") as f:
    f.write('<testsuite><testcase classname="a.T" name="one">'
            + ('<failure message="boom">boom</failure>' if broken else "") + "</testcase></testsuite>")
"""


class OneProcessTest(unittest.TestCase):
    """The whole script over a stand-in for instrument.py in which core-data's one test fails beside the others."""

    def run_script(self, *options, mode=""):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(f"{root}/scripts/ci")
            shutil.copy(f"{HERE}/apksim-device-tests.py", f"{root}/scripts/ci")
            for name, text in (("instrument.py", FAKE_INSTRUMENT), ("mode", mode)):
                with open(f"{root}/{name}", "w") as f:
                    f.write(text)
            env = {**os.environ, "APKSIM_INSTRUMENT": f"{sys.executable} {root}/instrument.py"}
            env.pop("GITHUB_STEP_SUMMARY", None)
            done = subprocess.run([sys.executable, f"{root}/scripts/ci/apksim-device-tests.py", "-", f"{root}/out", *options],
                                  env=env, capture_output=True, text=True)
            with open(f"{root}/calls.jsonl") as f:
                calls = [json.loads(line) for line in f]
            with open(f"{root}/out/results.json") as f:
                return done, calls, json.load(f)

    def test_tandoor_orchestration_isolates_app_tests_and_retries_only(self):
        done, calls, _ = self.run_script("--isolate-e2e", mode="E2E_RETRY FAILS_ALONE")
        self.assertNotEqual(0, done.returncode)
        self.assertEqual(2, sum(call[0] != call[1] for call in calls))
        for call in calls:
            if call[0] == call[1]:
                self.assertNotIn("--isolate", call)
                continue
            self.assertIn("--grant-permissions", call)
            self.assertIn("--isolate", call)
            self.assertIn("--keep-class-errors", call)
            self.assertEqual("1", call[call.index("-j") + 1])
            self.assertEqual("off", call[call.index("--prewarm") + 1])

    def test_only_installed_app_gets_permissions_including_retry(self):
        done, calls, _ = self.run_script(mode="E2E_RETRY")
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertEqual(2, sum(call[0] != call[1] for call in calls))
        for call in calls:
            self.assertEqual(int(call[0] != call[1]), call.count("--grant-permissions"))

    def test_a_test_that_passes_alone_is_flaky(self):
        done, calls, _ = self.run_script()
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("Flaky on apksim::a.T#one", done.stdout)
        self.assertTrue(any("--shards" in call for call in calls))

    def test_in_one_process_it_is_a_leak_and_fails(self):
        done, calls, _ = self.run_script("--one-process")
        self.assertEqual(1, done.returncode)
        self.assertIn(script.LEAKED, done.stdout)
        self.assertNotIn("Flaky on apksim::", done.stdout)
        # :app once, unfiltered, and nothing sharded.
        self.assertFalse(any({"--shards", "notPackage", "package"} & set(call) for call in calls))
        self.assertEqual(1, sum("app/build" in call[0] for call in calls))

    def test_a_test_that_fails_alone_too_is_no_leak(self):
        done, _, _ = self.run_script("--one-process", mode="FAILS_ALONE")
        self.assertEqual(1, done.returncode)
        self.assertNotIn(script.LEAKED, done.stdout)


class PinTest(unittest.TestCase):
    def test_every_workflow_pins_the_same_apksim(self):
        pins = {}
        for path in glob.glob(f"{HERE}/../../.github/workflows/*.yml"):
            with open(path) as f:
                for image in re.findall(r"ghcr\.io/aglose/apksim:[\w.-]+", f.read()):
                    pins.setdefault(image, set()).add(os.path.basename(path))
        self.assertEqual(1, len(pins), pins)
        self.assertLessEqual({"apksim.yml", "ci.yml", "android-cli-journeys.yml"}, next(iter(pins.values())))


class CheckTest(unittest.TestCase):
    def check(self, results, selected):
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            with open(f"{folder}/results.json", "w") as f:
                json.dump(results, f)
            with open(f"{folder}/selected.txt", "w") as f:
                f.writelines(f"{t}\n" for t in selected)
            with open(f"{folder}/suites.tsv", "w") as f:
                f.write("a.T#one\tshared\twitness\na.T#two\tshared\talways\na.E#launch\te2e\twitness\n")
            return script.check_selection(folder, f"{folder}/selected.txt", f"{folder}/suites.tsv")

    def test_a_failure_that_would_have_been_skipped_fails(self):
        self.assertEqual(1, self.check({"a.T#one": "failed"}, []))

    def test_a_failure_that_would_have_run_passes(self):
        results = {"a.T#one": "failed", "a.T#two": "failed", "a.T#new": "failed"}
        self.assertEqual(0, self.check(results, ["a.T#one"]))

    def test_e2e_is_never_skipped(self):
        self.assertEqual(0, self.check({"a.E#launch": "failed"}, []))

    def test_a_flaky_test_is_not_a_failure(self):
        self.assertEqual(0, self.check({"a.T#one": "flaky"}, []))


class RecordingTest(unittest.TestCase):
    def test_code_outside_the_recorded_packages_is_found(self):
        with tempfile.TemporaryDirectory() as folder:
            self.addCleanup(os.chdir, os.getcwd())
            os.chdir(folder)
            for package in ("com/meticulouscreations/homesafe", "metro/hints", "org/example/icons"):
                os.makedirs(f"icons/build/classes/kotlin/android/main/{package}")
                open(f"icons/build/classes/kotlin/android/main/{package}/A.class", "w").close()
            self.assertEqual({"org/example/icons"}, script.unrecorded_packages())

    def test_a_test_that_left_no_witness_is_marked_to_always_run(self):
        with tempfile.TemporaryDirectory() as folder:
            os.makedirs(f"{folder}/witness")
            with open(f"{folder}/witness/shared-1.jsonl", "w") as f:
                f.write(json.dumps({"testId": "a.T#one", "atoms": []}) + "\n")
            with contextlib.redirect_stdout(io.StringIO()):
                script.write_suites(folder, [("a.T#one", "shared"), ("a.T#two", "shared")])
            with open(f"{folder}/suites.tsv") as f:
                self.assertEqual("a.T#one\tshared\twitness\na.T#two\tshared\talways\n", f.read())


if __name__ == "__main__":
    unittest.main()
