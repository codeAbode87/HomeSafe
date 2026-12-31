"""How the device tests run on apksim: which ones axiom's selection leaves in, what a failure counts as, and the
release every workflow pins."""
from pathlib import Path
import contextlib, glob, importlib.util, io, json, os, re, shutil, subprocess, sys, tempfile, unittest
from unittest.mock import patch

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

    def select(self, *tests, native=False):
        with open("selected.txt", "w") as f:
            f.writelines(f"{t}\n" for t in tests)
        with open("suites.tsv", "w") as f:
            f.writelines(f"{t}\t{s}\t{'always' if t in self.always else 'witness'}\n" for t, s in self.recorded.items())
        with contextlib.redirect_stdout(io.StringIO()):
            suites, skipped = script.only_selected(self.suites, "selected.txt", "suites.tsv", native=native)
        return {name: args for name, _, _, args in suites}, skipped

    def stage_native(self):
        for cls, (suite, path) in script.compiled_classes([s[0] for s in self.suites]).items():
            module = {"journeys": "app", "e2e": "androidApp"}.get(suite, suite)
            part = "javac" if suite == "home" else "kotlin"
            target = Path(".tandoor/debug", module + "@androidTest", part, cls.replace(".", "/") + ".class")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"\xca\xfe\xba\xbe" + Path(path).read_bytes())

    def test_native_and_gradle_filter_parity(self):
        self.stage_native()
        for tests in ((), ("a.SharedTest#one",), ("a.SharedTest#one", "a.SharedTest#two"),
                      ("a.HomeTest#opens", f"{JOURNEY}#plays", "a.EndToEndTest#signsIn"),
                      ("a.SharedTest#removed",)):
            with self.subTest(tests=tests):
                self.assertEqual(self.select(*tests), self.select(*tests, native=True))
        self.always.add("a.HomeTest#opens")
        expected = self.select("a.SharedTest#one")
        shutil.rmtree("shared/build")
        self.assertEqual(expected, self.select("a.SharedTest#one", native=True))

    def test_native_never_substitutes_gradle_or_drops_a_missing_class(self):
        with self.assertRaises(ValueError):
            self.select("a.SharedTest#one", native=True)
        self.stage_native()
        Path(".tandoor/debug/shared@androidTest/kotlin/a/Other.class").write_bytes(b"\xca\xfe\xba\xbeworks")
        Path(".tandoor/debug/shared@androidTest/kotlin/a/SharedTest.class").unlink()
        for tests in ((), ("a.SharedTest#one",)):
            self.assertEqual(({s[0]: [] for s in self.suites}, 0), self.select(*tests, native=True))

    def test_native_duplicate_helpers_are_allowed_only_outside_test_ids(self):
        self.stage_native()
        for module in ("app", "shared"):
            folder = Path(".tandoor/debug", module + "@androidTest", "kotlin/a")
            (folder / "Helper.class").write_bytes(b"\xca\xfe\xba\xbeone")
        self.assertEqual(self.select("a.SharedTest#one"), self.select("a.SharedTest#one", native=True))
        with self.assertRaises(ValueError):
            self.select("a.Helper#one", native=True)
        self.recorded["a.Helper#one"] = "shared"
        with self.assertRaises(ValueError):
            self.select(native=True)

    def test_native_moved_recorded_class_runs_every_suite(self):
        self.stage_native()
        self.recorded["a.SharedTest#one"] = "app"
        for tests in ((), ("a.SharedTest#one",)):
            self.assertEqual(({s[0]: [] for s in self.suites}, 0), self.select(*tests, native=True))

    def test_native_host_only_selection_runs_every_suite(self):
        self.stage_native()
        self.assertEqual(({s[0]: [] for s in self.suites}, 0), self.select("a.HostOnlyTest#runs", native=True))

    def test_native_rejects_corrupt_or_missing_compiler_output(self):
        self.stage_native()
        path = Path(".tandoor/debug/home@androidTest/javac/a/HomeTest.class")
        path.write_bytes(b"broken")
        with self.assertRaises(ValueError):
            self.select("a.SharedTest#one", native=True)
        path.unlink()
        with self.assertRaises(ValueError):
            self.select("a.SharedTest#one", native=True)

    def test_native_rejects_malformed_and_ambiguous_inputs(self):
        self.stage_native()
        for test in ("a.SharedTest", "a.SharedTest#"):
            with self.assertRaises(ValueError):
                self.select(test, native=True)
        self.select()
        with open("suites.tsv", "a") as record:
            record.write("a.SharedTest#one\tapp\twitness\n")
        with self.assertRaises(ValueError):
            script.only_selected(self.suites, "selected.txt", "suites.tsv", native=True)
        shutil.copy(".tandoor/debug/shared@androidTest/kotlin/a/SharedTest.class",
                    ".tandoor/debug/app@androidTest/kotlin/a")
        with self.assertRaises(ValueError):
            self.select("a.SharedTest#one", native=True)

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
from pathlib import Path
args = sys.argv[1:]
with open("calls.jsonl", "a") as f:
    f.write(json.dumps(args) + "\\n")
fails = "FAILS_ALONE" in open("mode").read() or "--isolate" not in args
broken = ("androidApp" if "E2E_RETRY" in open("mode").read() else "core-data") in args[0] and fails
xml = Path(args[args.index("--xml") + 1])
suite = xml.stem.removesuffix("-rerun")
cls = suite + ".T" if "RECORD" in open("mode").read() else "a.T"
if "--jvm" in args and suite != "shared":
    path = args[-1].split(",out=")[1].split(",")[0].replace("{pid}", "123")
    Path(path).write_text(json.dumps({"test": cls + "#one"}) + "\\n")
shards = int(args[args.index("--shards") + 1]) if "--shards" in args else 0
mode = open("mode").read()
for shard in range(1, shards + 1 - ("LOST_SHARD" in mode)):
    print(f"  shard {shard} of {shards}: {0 if 'EMPTY_SHARD' in mode and shard == 1 else 1} tests in 1.0 s", file=sys.stderr)
more = "".join(f'<testcase classname="{cls}" name="shard{i}"/>' for i in range(2, shards + 1 - ("LOST_TEST" in mode)))
with xml.open("w") as f:
    f.write(f'<testsuite><testcase classname="{cls}" name="one">'
            + ('<failure message="boom">boom</failure>' if broken else "") + "</testcase>" + more + "</testsuite>")
"""


class OneProcessTest(unittest.TestCase):
    """The whole script over a stand-in for instrument.py in which core-data's one test fails beside the others."""

    def run_script(self, *options, mode="", prepare=None):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(f"{root}/scripts/ci")
            shutil.copy(f"{HERE}/apksim-device-tests.py", f"{root}/scripts/ci")
            for name, text in (("instrument.py", FAKE_INSTRUMENT), ("mode", mode)):
                with open(f"{root}/{name}", "w") as f:
                    f.write(text)
            if prepare:
                options = (*options, *prepare(Path(root)))
            env = {**os.environ, "APKSIM_INSTRUMENT": f"{sys.executable} {root}/instrument.py"}
            env.pop("GITHUB_STEP_SUMMARY", None)
            done = subprocess.run([sys.executable, f"{root}/scripts/ci/apksim-device-tests.py", "-", f"{root}/out", *options],
                                  env=env, capture_output=True, text=True)
            self.assertTrue(Path(root, "calls.jsonl").exists(), done.stderr)
            with open(f"{root}/calls.jsonl") as f:
                calls = [json.loads(line) for line in f]
            with open(f"{root}/out/results.json") as f:
                return done, calls, json.load(f)

    def test_native_selection_keeps_all_installed_app_tests_isolated(self):
        def prepare(root):
            shutil.copy(f"{HERE}/tandoor_device_apks.py", root / "scripts/ci")
            lock = "[import scope]\nandroid\n"
            record = []
            for suite in ("core-model", "core-data", "shared", "app", "journeys", "e2e"):
                module = {"e2e": "androidApp", "journeys": "app"}.get(suite, suite)
                if suite != "journeys":
                    lock += f"[compile :{module}@androidTest debug]\n"
                    (root / module).mkdir()
                    (root / module / "tandoor.xdl").touch()
                cls = JOURNEY if suite == "journeys" else "a." + suite.replace("-", "")
                path = root / ".tandoor/debug" / (module + "@androidTest") / "kotlin" / (cls.replace(".", "/") + ".class")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"\xca\xfe\xba\xbeone two")
                record.extend(f"{cls}#{method}\t{suite}\twitness\n" for method in ("one", "two"))
            (root / "tandoor.lock").write_text(lock)
            (root / "suites.tsv").write_text("".join(record))
            (root / "selected.txt").write_text("a.shared#one\na.e2e#one\n")
            return ["--selected", str(root / "selected.txt"), "--suites", str(root / "suites.tsv")]

        done, calls, _ = self.run_script("--isolate-e2e", prepare=prepare)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(calls), 2)
        shared, = [call for call in calls if call[0] == call[1]]
        self.assertEqual(shared[shared.index("-e"):], ["-e", "class", "a.shared#one"])
        e2e, = [call for call in calls if call[0] != call[1]]
        self.assertNotIn("-e", e2e)
        self.assertEqual(e2e[e2e.index("--isolate"):], [*script.isolation_args(True), "--grant-permissions"])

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


class PartTest(unittest.TestCase):
    """The two parts CI runs side by side, over the same stand-in."""
    run_script = OneProcessTest.run_script

    def suites(self, *options, **kwargs):
        done, calls, _ = self.run_script("--isolate-e2e", *options, **kwargs)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        first = [call for call in calls if not call[call.index("--xml") + 1].endswith("-rerun.xml")]
        return {Path(call[call.index("--xml") + 1]).stem: call for call in first}

    @staticmethod
    def feature(root):
        (root / "features/new").mkdir(parents=True)
        (root / "features/new/tandoor.xdl").write_text("kmpLibrary { android { deviceTest true } }")
        return []

    def test_the_parts_are_every_suite_once_also_a_new_one(self):
        everything = self.suites(prepare=self.feature)
        app, other = (self.suites("--part", part, prepare=self.feature) for part in script.PARTS)
        self.assertEqual(set(app), {"app", "journeys"})
        self.assertIn("new", other)
        self.assertEqual(sorted([*app, *other]), sorted(everything))
        # The same tests in the same way, except for the number of processes the journeys take.
        for name, call in {**app, **other}.items():
            same = [arg for arg in everything[name]]
            if name == "journeys":
                self.assertEqual([call[i := call.index("--shards")], call[i + 1]], ["--shards", "4"])
                same[same.index("--shards") + 1] = "4"
            strip = lambda args: [Path(arg).name if arg.endswith(".apk") else arg for arg in args]
            self.assertEqual(strip(call), strip(same))

    def test_the_long_end_to_end_suite_starts_before_the_short_ones(self):
        with patch.dict(os.environ, APKSIM_SUITES_AT_ONCE="1"):
            self.assertEqual(next(iter(self.suites("--part", "other"))), "e2e")
            self.assertEqual(next(iter(self.suites("--part", "app"))), "journeys")

    def test_a_part_never_narrows_further_or_changes_the_nightly_run(self):
        for options in (("--part", "other", "--one-process"), ("--part", "app", "--selected", "a", "--suites", "b"),
                        ("--part", ""), ("--part", "both")):
            done = subprocess.run([sys.executable, script.__file__, "-", "out", *options], capture_output=True, text=True)
            self.assertEqual(done.returncode, 2, options)
        with self.assertRaises(ValueError):
            script.in_part("app", "")

    def test_shards_that_end_together_are_still_told_apart(self):
        log = "2 shards, one process each, all at once\n  shard 2 of 2: 128 tests in 9.1 s  shard 1 of 2: 143 tests in 9.1 s\n\n"
        self.assertFalse(script.lost_shards(log, 2, 271))
        for wrong in ((log, 2, 270), (log, 4, 271), (log.replace("128", "0"), 2, 143), (log + log, 2, 542)):
            self.assertTrue(script.lost_shards(*wrong))

    def test_a_lost_or_empty_shard_or_a_lost_test_fails(self):
        for part in ((), ("--part", "app")):
            self.assertEqual(self.run_script("--isolate-e2e", *part)[0].returncode, 0)
            for mode in ("LOST_SHARD", "EMPTY_SHARD", "LOST_TEST"):
                with self.subTest(part=part, mode=mode):
                    done, calls, outcomes = self.run_script("--isolate-e2e", *part, mode=mode)
                    self.assertEqual(done.returncode, 1)
                    self.assertIn("not every shard reported its tests", done.stdout)
                    self.assertEqual(outcomes["(shards)#journeys"], "failed")
                    # It is no flake: nothing runs again to make up for it.
                    self.assertFalse([call for call in calls if "journeys-rerun" in call[call.index("--xml") + 1]])


class NativeRecordingTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.scratch = self.root / ".snapshot"
        self.scratch.mkdir(mode=0o700)
        self.record = self.scratch / "recording"
        scripts = self.root / "scripts/ci"
        scripts.mkdir(parents=True)
        for name in ("apksim-device-tests", "tandoor_device_apks", "tandoor_device_stage",
                     "tandoor_device_parity", "tandoor_host_parity", "tandoor_hosts"):
            shutil.copy(Path(HERE, name + ".py"), scripts)
        self.runner = scripts / "apksim-device-tests.py"
        (self.root / "libexec").mkdir()
        for jar in ("axiom-agent-all.jar", "axiom-boot.jar"):
            (self.root / "libexec" / jar).touch()
        lock = "[import scope]\nandroid\n"
        for module in ("core-model", "core-data", "shared", "app", "androidApp"):
            (self.root / module).mkdir()
            (self.root / module / "tandoor.xdl").touch()
            lock += (f"[compile :{module}@androidTest debug]\n[runtime :{module}@androidTest debug]\n:{module}\n"
                     f"[compile :{module} debug]\n[runtime :{module} debug]\n")
            self.compile(module, "homesafe/Prod")
            self.compile(module + "@androidTest", "homesafe/Test")
        self.compile("app@androidTest", JOURNEY.replace(".", "/"))
        (self.root / "tandoor.lock").write_text(lock)
        (self.root / "instrument.py").write_text(FAKE_INSTRUMENT)

    def compile(self, module, cls):
        path = self.root / ".tandoor/debug" / module / "kotlin" / (cls + ".class")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\xca\xfe\xba\xbe")

    def record_run(self, *args, mode=""):
        (self.root / "mode").write_text("RECORD " + mode)
        env = {**os.environ, "APKSIM_INSTRUMENT": f"{sys.executable} instrument.py",
               "GITHUB_STEP_SUMMARY": str(self.root / "summary")}
        return subprocess.run([sys.executable, "-B", self.runner, "-", self.scratch / "results",
                               "--isolate-e2e", "--record", self.record, "--axiom-home", self.root, *args],
                              env=env, capture_output=True, text=True)

    def test_records_each_suite_and_its_retry_except_installed_app(self):
        stale = self.root / "app/build/classes/kotlin/android/main/outside"
        stale.mkdir(parents=True)
        (stale / "Stale.class").touch()
        result = self.record_run()
        self.assertEqual(0, result.returncode, result.stderr + result.stdout)
        calls = [json.loads(line) for line in (self.root / "calls.jsonl").read_text().splitlines()]
        self.assertEqual(len(calls), 7)
        for call in calls:
            name = Path(call[call.index("--xml") + 1]).stem
            if name == "e2e":
                self.assertEqual(call[call.index("--isolate"):], [*script.isolation_args(True), "--grant-permissions"])
                continue
            self.assertEqual(call[-3:-1], ["--", "--jvm"])
            self.assertIn(f"/{name}-{{pid}}.jsonl,packages={script.RECORDED_PACKAGES},isolation=jvm,env=android", call[-1])
        self.assertTrue((self.record / "witness/core-data-rerun-123.jsonl").exists())
        rows = (self.record / "suites.tsv").read_text().splitlines()
        self.assertEqual(len(rows), 7)  # two journeys, one from each shard
        self.assertIn("e2e.T#one\te2e\talways", rows)
        self.assertIn("shared.T#one\tshared\talways", rows)
        self.assertIn("app.T#one\tapp\twitness", rows)
        self.assertFalse((self.root / "summary").exists())

    def test_a_part_records_its_suites_and_checks_the_packages_of_all(self):
        result = self.record_run("--part", "app")
        self.assertEqual(0, result.returncode, result.stderr + result.stdout)
        owners = {row.split("\t")[1] for row in (self.record / "suites.tsv").read_text().splitlines()}
        self.assertEqual(owners, {"app", "journeys"})

    def test_a_part_rejects_an_unknown_package_of_the_other(self):
        self.compile("core-model", "homesafeevil/Unknown")
        self.assertIn("RECORDED_PACKAGES", self.record_run("--part", "app").stderr)
        self.assertFalse((self.root / "calls.jsonl").exists())

    def test_installed_app_retry_stays_isolated_unrecorded_and_fails(self):
        result = self.record_run(mode="E2E_RETRY FAILS_ALONE")
        self.assertEqual(1, result.returncode)
        calls = [json.loads(line) for line in (self.root / "calls.jsonl").read_text().splitlines()]
        isolated = [call for call in calls if call[0] != call[1]]
        self.assertEqual(len(isolated), 2)
        for call in isolated:
            self.assertNotIn("--jvm", call)
            self.assertIn("--grant-permissions", call)
            self.assertIn("--keep-class-errors", call)

    def test_native_runtime_and_cli_must_be_complete_before_launch(self):
        for args in (("--one-process",), ("--selected", "a", "--suites", "b"), ("--axiom-home", "")):
            self.assertNotEqual(0, self.record_run(*args).returncode)
        self.compile("shared", "homesafeevil/Unknown")
        self.assertIn("RECORDED_PACKAGES", self.record_run().stderr)
        shutil.rmtree(self.root / ".tandoor/debug/shared")
        self.assertNotEqual(0, self.record_run().returncode)
        self.assertFalse((self.root / "calls.jsonl").exists())

    def test_unsafe_destinations_rejected_without_deleting_existing_files(self):
        self.scratch.rmdir()
        self.scratch.symlink_to(self.root)
        self.assertNotEqual(0, self.record_run().returncode)
        self.scratch.unlink()
        self.scratch.mkdir(mode=0o700)
        self.record.mkdir()
        sentinel = self.record / "existing"
        sentinel.touch()
        for folder in (self.root, self.root.parent, self.record):
            self.assertNotEqual(0, self.record_run("--record", str(folder)).returncode)
            self.assertTrue(sentinel.exists())
        self.assertFalse((self.root / "calls.jsonl").exists())

    def test_witness_paths_and_suite_ownership(self):
        witness = self.scratch / "app-1.jsonl"
        witness.write_text('{"test":"a.T#one"}\n')
        with self.assertRaises(SystemExit):
            script.validate_witnesses(self.scratch, [("a.T#one", "shared"), ("b.T#one", "app")])
        witness.unlink()
        witness.symlink_to(self.root / "tandoor.lock")
        with self.assertRaises(SystemExit):
            script.validate_witnesses(self.scratch, [("a.T#one", "app")])


class PinTest(unittest.TestCase):
    def test_every_workflow_pins_the_same_apksim(self):
        pins = {}
        for path in glob.glob(f"{HERE}/../../.github/workflows/*.yml"):
            with open(path) as f:
                for image in re.findall(r"ghcr\.io/aglose/apksim:[\w.-]+", f.read()):
                    pins.setdefault(image, set()).add(os.path.basename(path))
        self.assertEqual(1, len(pins), pins)
        self.assertLessEqual({"tandoor-native.yml", "tandoor-nightly.yml", "ci.yml", "android-cli-journeys.yml"}, next(iter(pins.values())))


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
