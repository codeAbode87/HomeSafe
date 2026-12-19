"""Which device tests a pull request runs, from axiom's selection (apksim-device-tests.py --selected)."""
import contextlib, importlib.util, io, json, os, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("apksim_device_tests", f"{HERE}/apksim-device-tests.py")
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)

JOURNEY = script.JOURNEYS + ".ClipJourneyTest"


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

    def test_nothing_selected_starts_no_suite(self):
        self.assertEqual(({}, 6), self.select())

    def test_a_test_runs_in_the_suite_that_holds_it(self):
        chosen, skipped = self.select("a.SharedTest#one", f"{JOURNEY}#plays", "a.EndToEndTest#signsIn")
        self.assertEqual({"shared": ["-e", "class", "a.SharedTest#one"], "journeys": ["-e", "class", JOURNEY],
                          "e2e": ["-e", "class", "a.EndToEndTest"]}, chosen)
        self.assertEqual(3, skipped)

    def test_a_test_without_a_witness_always_runs(self):
        self.always = {"a.HomeTest#opens"}
        self.assertEqual({"home"}, set(self.select()[0]))

    def test_a_new_test_runs(self):
        self.compile("app/build/classes/kotlin/android/deviceTest", "a.NewTest", "works")
        self.assertEqual({"app": ["-e", "class", "a.NewTest"]}, self.select("a.NewTest#works")[0])

    def test_a_host_only_or_deleted_class_is_dropped(self):
        self.assertEqual({}, self.select("a.HostOnlyTest#runs")[0])

    def test_a_renamed_test_runs_its_class(self):
        self.recorded["a.SharedTest#old"] = "shared"
        self.assertEqual({"shared": ["-e", "class", "a.SharedTest"]}, self.select("a.SharedTest#old")[0])

    def test_a_class_that_lost_its_last_test_runs_its_suite(self):
        self.compile("shared/build/classes/kotlin/android/deviceTest", "a.Helper")
        self.recorded["a.Helper#gone"] = "shared"
        self.assertEqual({"shared": []}, self.select("a.Helper#gone")[0])

    def test_a_class_that_moved_runs_where_it_is_now(self):
        self.recorded["a.HomeTest#opens"] = "shared"
        self.assertEqual({"home": ["-e", "class", "a.HomeTest"]}, self.select("a.HomeTest#opens")[0])

    def test_missing_compiled_classes_are_an_error(self):
        os.rename("features/home/build", "features/home/moved")
        with self.assertRaises(SystemExit):
            self.select("a.HomeTest#opens")

    def test_an_empty_record_is_an_error(self):
        self.recorded = {}
        with self.assertRaises(SystemExit):
            self.select("a.HomeTest#opens")


class CheckTest(unittest.TestCase):
    def check(self, results, selected):
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            with open(f"{folder}/results.json", "w") as f:
                json.dump(results, f)
            with open(f"{folder}/selected.txt", "w") as f:
                f.writelines(f"{t}\n" for t in selected)
            with open(f"{folder}/suites.tsv", "w") as f:
                f.write("a.T#one\tshared\twitness\na.T#two\tshared\talways\n")
            return script.check_selection(folder, f"{folder}/selected.txt", f"{folder}/suites.tsv")

    def test_a_failure_that_would_have_been_skipped_fails(self):
        self.assertEqual(1, self.check({"a.T#one": "failed"}, []))

    def test_a_failure_that_would_have_run_passes(self):
        results = {"a.T#one": "failed", "a.T#two": "failed", "a.T#new": "failed"}
        self.assertEqual(0, self.check(results, ["a.T#one"]))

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
