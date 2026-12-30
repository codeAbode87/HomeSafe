"""Checks for the isolated HomeSafe baseline qualification, without Android tools."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest
from unittest.mock import patch

if __package__:
    from . import tandoor_baseline as gate
else:
    import tandoor_baseline as gate


class Qualification(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name).resolve()
        self.work = self.base / "session"
        self.source = self.base / "checkout"
        self.source.mkdir()
        self.enterContext(patch.dict(os.environ, JAVA_HOME="/jdk", ANDROID_HOME="/sdk",
                                     TEST_PASSWORD="private", TANDOOR_OUT="/elsewhere",
                                     JAVA_TOOL_OPTIONS="-Duser.home=/outside"))
        self.env = gate.environment(self.work)
        self.fetch = self.enterContext(patch.object(gate.tandoor_baseline_merge, "download"))
        self.contents = self.enterContext(patch.object(gate.tandoor_baseline_payload, "check"))
        self.logs = self.enterContext(redirect_stdout(io.StringIO()))

    def test_only_head_and_fake_inputs(self):
        def git(*args):
            subprocess.run(["git", *args], cwd=self.source, check=True, capture_output=True)

        git("init")
        key = self.source / gate.KEY
        key.parent.mkdir()
        key.write_text("fixture")
        (self.source / "tandoor.xdl").write_text("tracked model")
        (self.source / "tandoor.lock").write_text("tracked lock")
        git("add", ".")
        git("-c", "user.name=fixture", "-c", "user.email=test@example.test", "commit", "-m", "fixture")
        for name in ("tandoor.xdl", "tandoor.lock", "local.properties"):
            (self.source / name).write_text("private")
        (self.source / "keystore.properties").write_text("private")
        self.work.mkdir()
        with patch.object(gate, "KEY_SHA", gate.digest(key)):
            gate.snapshot(self.source, self.work, self.env, gate.revision(self.source, self.env))
        app = self.work / "app"
        self.assertFalse((app / "keystore.properties").exists())
        self.assertEqual((app / "tandoor.xdl").read_text(), "tracked model")
        self.assertEqual((app / "tandoor.lock").read_text(), "tracked lock")
        self.assertEqual((app / "local.properties").read_text(),
                         "TEST_SERVER_URL=http://10.0.2.2:8971\nTEST_USERNAME=admin\nTEST_PASSWORD=correct-horse\n")
        self.assertEqual((self.source / "local.properties").read_text(), "private")
        self.assertNotIn("TEST_PASSWORD", self.env)
        self.assertNotIn("TANDOOR_OUT", self.env)
        self.assertNotIn("/outside", self.env["JAVA_TOOL_OPTIONS"])
        git("add", "keystore.properties")
        git("-c", "user.name=fixture", "-c", "user.email=test@example.test", "commit", "-m", "unsafe")
        other = self.base / "other"
        other.mkdir()
        with self.assertRaises(gate.Blocked):
            gate.snapshot(self.source, other, self.env, gate.revision(self.source, self.env))

    def test_linux_mirror_in_isolated_environment(self):
        with patch.dict(os.environ, RUNNER_OS="Linux", HOMESAFE_CACHE_PASSWORD="private"):
            env = gate.environment(self.work)
            self.assertEqual(env["RUNNER_OS"], "Linux")
            self.assertNotIn("HOMESAFE_CACHE_PASSWORD", env)
        with patch.dict(os.environ, RUNNER_OS="unexpected"):
            self.assertNotIn("RUNNER_OS", gate.environment(self.work))

    def test_isolated_only(self):
        for path in (self.source, self.source / "generated"):
            with self.assertRaises(gate.Blocked):
                gate.assemble(self.source, path)

    def failed_capture(self, report, expected, code=1):
        payload = report if isinstance(report, bytes) else json.dumps(report).encode()
        result = subprocess.CompletedProcess([], code, payload)
        with patch.object(subprocess, "run", return_value=result):
            with self.assertRaises(gate.Blocked) as error:
                gate.engine(self.work, self.env, "device-test", "--profile-output", "private")
        self.assertEqual(str(error.exception), "device-test failed. " + expected)
        self.assertNotIn("private", self.logs.getvalue())

    def test_private_capture_categories(self):
        for marker, category in (
            ("Sign-in form without the autofill button", "Sign-in autofill"),
            ("No Connect button", "Sign-in connect"),
            ("Sign-in form still visible after Connect", "Sign-in form remained"),
            ("Home feed missing after declining biometric offer", "Home after biometric offer"),
            ("Home feed did not appear within 30000ms", "Home feed timeout"),
            ("The weather app did not open from homesafe://weather", "Weather launch"),
            ("No place search field", "Weather place search"),
            ('No place found for "private"', "Weather geocoding"),
            ("No forecast within 30000ms", "Weather forecast timeout"),
            ("No Forecast tab", "Weather forecast tab"),
            ("weather_today not back on screen", "Weather today tab"),
            ("Generated Profile is empty, before filtering", "AndroidX profile generation"),
            ("java.util.concurrent.TimeoutException", "Instrumentation timeout"),
            ("Process crashed", "Instrumentation process crash"),
            ("java.lang.AssertionError", "Generator assertion"),
            ("androidx.benchmark.macro.BaselineProfilesKt", "AndroidX benchmark"),
        ):
            with self.subTest(category=category):
                trace = f"{marker} /private/path\n::error::private"
                self.failed_capture(dict(ok=False, failed=1, failures=[dict(trace=trace)]), category)
        for message, category in (
            ("adb install failed", "APK installation"),
            ("adb instrument failed", "Instrumentation runner"),
            ("adb create profile output failed", "Profile output setup"),
            ("adb pull profile failed", "Profile transfer"),
            ("invalid AndroidX profile descriptor", "Profile merge"),
        ):
            self.failed_capture(dict(ok=False, errors=[dict(message=message + " /private/path")]), category)
        self.failed_capture(dict(ok=False, skipped=1), "Generator skipped", code=0)
        self.failed_capture(dict(ok=True), "Unclassified capture failure")

    def test_local_capture_evidence_is_bounded_to_expected_files(self):
        results = self.work / "app/.tandoor" / gate.VARIANT / "baselineprofile/results"
        results.mkdir(parents=True)
        transcript = results / "instrumentation.txt"
        xml = results / "TEST-instrumentation.xml"
        errors = dict(ok=False, errors=[dict(message="missing, ambiguous or invalid AndroidX profile report")])
        transcript.write_text("INSTRUMENTATION_CODE: -1\n")
        self.failed_capture(errors, "AndroidX profile records missing")
        transcript.write_text("INSTRUMENTATION_STATUS: additionalTestOutputFile_private=/private/path\n"
                              "INSTRUMENTATION_CODE: -1\n")
        self.failed_capture(errors, "AndroidX profile records rejected")
        transcript.write_text("INSTRUMENTATION_RESULT: shortMsg=Process crashed private")
        self.failed_capture(b"invalid private", "Instrumentation process crash")
        transcript.unlink()
        xml.write_text("<failure>No forecast within 30000ms private</failure>")
        self.failed_capture(b"invalid private", "Weather forecast timeout")
        outside = self.base / "private"
        xml.rename(outside)
        xml.symlink_to(outside)
        self.failed_capture(dict(ok=False, xml=str(outside)), "Unclassified capture failure")

    def test_capture_timeout_is_private(self):
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired(["private"], 2700)) as run:
            with self.assertRaisesRegex(gate.Blocked, "^Device capture timed out$"):
                gate.engine(self.work, self.env, "device-test", "--profile-output", "private")
            self.assertEqual(run.call_args.kwargs["timeout"], 2700)
        self.assertNotIn("private", self.logs.getvalue())

    def weather_source(self, root):
        (root / "androidApp").mkdir(parents=True, exist_ok=True)
        path = root / gate.weather.WEATHER_API
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(f'        private const val {k} = "{v}"\n' for k, v in gate.weather.ORIGINS.items()))
        (root / "androidApp/tandoor.xdl").write_text("model")
        return path

    def checkout(self, root):
        self.weather_source(root)
        for name in ("tandoor.lock", *gate.WRAPPERS):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("original")

    MODEL = {
        ":androidApp": {
            "applicationId": gate.APP, "debugKeystore": "debug-signing.ks",
            'buildTypes["release"].minify': True, 'buildTypes["release"].signing': ":release",
            'buildTypes["benchmarkRelease"].like': ":release", 'buildTypes["benchmarkRelease"].profileable': True,
            'buildTypes["benchmarkRelease"].signing': ":debug",
            'buildTypes["nonMinifiedRelease"].like': ":benchmarkRelease", 'buildTypes["nonMinifiedRelease"].minify': False},
        ":baselineprofile": {
            "namespace": gate.TEST, "selfInstrumenting": True, "testing.device.runner": gate.RUNNER,
            'buildTypes["nonMinifiedRelease"].debuggable': True, 'buildTypes["nonMinifiedRelease"].signing': ":debug",
            'testing.device.runnerArguments["targetAppId"]': gate.APP,
            'testing.device.runnerArguments["androidx.benchmark.suppressErrors"]': "EMULATOR,LOW-BATTERY,UNLOCKED"},
    }

    def test_only_the_expected_tracked_build_types(self):
        def check(module=None, **change):
            models = {name: {**rows, **(change if name == module else {})} for name, rows in self.MODEL.items()}

            def show(cwd, env, tool, command, name, *flags):
                self.assertEqual((cwd, tool, command, flags), (self.work / "app", "tandoor", "show", ("--json", "--once")))
                return json.dumps(dict(values=[dict(path=k, value=v) for k, v in models[name].items()]))

            with patch.object(gate, "run", show):
                gate.check_model(self.work, self.env)

        check()
        build = f'buildTypes["{gate.VARIANT}"].'
        arguments = "testing.device.runnerArguments"
        for module, change in (
            (":androidApp", {build + "minify": True}), (":androidApp", {build + "signing": ":release"}),
            (":androidApp", {build + "debuggable": True}), (":androidApp", {build + "profileable": False}),
            (":androidApp", {build + "like": ":release"}), (":androidApp", {build + "applicationIdSuffix": ".other"}),
            (":androidApp", {"applicationId": "other"}), (":androidApp", {"debugKeystore": "other.ks"}),
            (":baselineprofile", {build + "minify": True}), (":baselineprofile", {build + "signing": ":release"}),
            (":baselineprofile", {build + "debuggable": False}), (":baselineprofile", {"namespace": "other"}),
            (":baselineprofile", {"selfInstrumenting": False}), (":baselineprofile", {"testing.device.runner": "other"}),
            (":baselineprofile", {arguments + '["targetAppId"]': "other"}),
            (":baselineprofile", {arguments + '["androidx.benchmark.suppressErrors"]': "EMULATOR"}),
        ):
            with self.subTest(module=module, change=change), self.assertRaisesRegex(gate.Blocked, "^Wrong "):
                check(module, **change)

    def test_only_pr_workflow_requests_synthetic_weather(self):
        workflow = (Path(__file__).resolve().parents[2] / ".github/workflows/tandoor-baseline.yml").read_text()
        self.assertIn("features/weather/src/commonMain/**/WeatherApis.kt", workflow)
        self.assertIn("test -s scripts/ci/test_tandoor_baseline_weather.py", workflow)
        self.assertNotIn("upload-artifact", workflow.split("        id: export", 1)[0])
        block = workflow.split("- name: Build qualification APKs", 1)[1].split("        run: |\n", 1)[1]
        body = textwrap.dedent(block.split("          # Capture rechecks", 1)[0])
        fake = self.base / "qualification/bin/python3"
        fake.parent.mkdir(parents=True)
        fake.write_text('#!/bin/sh\nif [ "$4" = fixture ]; then echo synthetic > "$5"; fi\necho "$@"\n')
        fake.chmod(0o700)
        for event in ("pull_request", "workflow_dispatch", "schedule"):
            env = dict(self.env, GITHUB_EVENT_NAME=event, RUNNER_TEMP=str(self.base), RUNNER_OS="Linux")
            result = subprocess.run(["bash", "-c", body], env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            services = self.base / "qualification/services.json"
            suffix = f" --fixture-weather --services {services}" if event == "pull_request" else ""
            services.unlink(missing_ok=True)
            self.assertEqual(result.stdout.splitlines()[-1],
                             f"-B scripts/ci/tandoor_baseline.py assemble {self.base}/baseline-build{suffix}")

    def test_fixture_is_archived_before_build_and_bound_to_capture(self):
        source = self.weather_source(self.source)
        original = source.read_bytes()
        root = self.work / "app"

        def snapshot(*args):
            self.checkout(root)

        def modeled(*args):
            self.assertTrue(gate.weather.fixture_staged(root))

        def inspect(*args):
            pair = {}
            for name, path in gate.apk_paths(self.work, self.env).items():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(name)
                pair[name] = gate.digest(path)
            return pair

        with patch.object(gate, "snapshot", snapshot), patch.object(gate, "check_model", modeled), \
                patch.object(gate, "engine"), patch.object(gate, "inspect_pair", inspect), patch.object(gate, "run", return_value="a" * 40):
            gate.assemble(self.source, self.work, fixture_weather=True)
        self.assertEqual(source.read_bytes(), original)
        proof = self.work / "qualified.json"
        qualified = json.loads(proof.read_text())
        api = root / gate.weather.WEATHER_API
        self.assertEqual(qualified["sha"], "a" * 40)
        self.assertEqual(qualified["weather"], gate.digest(api))
        self.enterContext(patch.object(gate, "run", side_effect=lambda *args: "34" if args[-1].endswith("sdk") else "1"))
        launch = self.enterContext(patch.object(gate.weather, "weather_server"))
        runner = self.enterContext(patch.object(gate, "engine"))
        for invalid in (None, False, "wrong"):
            proof.write_text(json.dumps({**qualified, "weather": invalid}))
            with self.assertRaisesRegex(gate.Blocked, "weather mode"):
                gate.capture(self.work, "emulator-5554")
        proof.write_text(json.dumps(qualified))
        staged = api.read_bytes()
        for changed in (original, staged + b"// changed"):
            api.write_bytes(changed)
            with self.assertRaisesRegex(gate.Blocked, "weather mode"):
                gate.capture(self.work, "emulator-5554")
        launch.assert_not_called()
        runner.assert_not_called()
        api.write_bytes(staged)
        server = launch.return_value.__enter__.return_value
        server.verify.side_effect = ValueError("private")
        with self.assertRaisesRegex(gate.Blocked, "^Synthetic weather search or forecast was not verified$"):
            gate.capture(self.work, "emulator-5554")
        runner.assert_called_once()
        server.verify.assert_called_once()
        launch.return_value.__exit__.assert_called_once()
        self.assertFalse((self.work / "profiles").exists())
        self.assertNotIn("private", self.logs.getvalue())

    def test_services_staged_before_build_and_verified_in_original_and_replay(self):
        services = self.base / "services.json"
        gate.firebase.fixture(services)
        expected = gate.digest(services)
        pair = {"apk": "target", "testApk": "producer"}

        def snapshot(source, work, env, sha):
            self.checkout(work / "app")

        def modeled(work, env):
            self.assertEqual(gate.firebase.evidence(work / "app"), expected)

        self.enterContext(patch.object(gate, "snapshot", snapshot))
        self.enterContext(patch.object(gate, "check_model", modeled))
        self.enterContext(patch.object(gate, "engine"))
        self.enterContext(patch.object(gate, "run", return_value="a" * 40))
        self.enterContext(patch.object(gate, "inspect_pair", return_value=pair))
        for failure in (1, 2, None):
            work = self.base / f"build-{failure}"
            checks = []

            def verify(root, xml):
                self.assertEqual(gate.firebase.evidence(root), expected)
                checks.append(xml)
                if len(checks) == failure:
                    raise ValueError("private")

            with patch.object(gate.firebase, "verify", verify):
                if failure:
                    with self.assertRaisesRegex(gate.Blocked, "^Invalid Google Services input or generated resources$"):
                        gate.assemble(self.source, work, services=services)
                    self.assertFalse((work / "qualified.json").exists())
                else:
                    gate.assemble(self.source, work, services=services)
                    proof = (work / "qualified.json").read_text()
                    self.assertEqual(json.loads(proof)["services"], expected)
                    self.assertNotIn("synthetic-", proof)
            values = "nonMinifiedRelease/androidApp/generated-res/google-services/values/values.xml"
            self.assertEqual(checks, [work / "app/.tandoor" / values, work / "replay" / values][:failure])
        self.assertNotIn("private", self.logs.getvalue())
        self.assertNotIn("synthetic-", self.logs.getvalue())

    def test_missing_download_or_wrong_contents_stop_before_the_replay(self):
        self.enterContext(patch.object(gate, "snapshot", lambda source, work, *_: self.checkout(work / "app")))
        self.enterContext(patch.object(gate, "check_model"))
        self.enterContext(patch.object(gate, "run", return_value="a" * 40))
        self.enterContext(patch.object(gate, "inspect_pair", return_value={}))
        engine = self.enterContext(patch.object(gate, "engine"))
        for step, builds, message in ((self.fetch, 0, "^Cannot download"), (self.contents, 1, "^Invalid profile payload")):
            step.side_effect = ValueError("Invalid profile payload (app)")
            work = self.base / f"stop-{builds}"
            with self.assertRaisesRegex(gate.Blocked, message):
                gate.assemble(self.source, work)
            self.assertEqual(engine.call_count, builds)
            self.assertFalse((work / "qualified.json").exists())
            step.side_effect = None

    def test_clean_replay(self):
        def snapshot(source, work, env, sha):
            self.assertEqual(sha, "a" * 40)
            self.checkout(work / "app")

        self.enterContext(patch.object(gate, "snapshot", snapshot))
        self.enterContext(patch.object(gate, "check_model"))
        calls = self.enterContext(patch.object(gate, "engine"))
        pair = {"apk": "target", "testApk": "generator"}
        git = self.enterContext(patch.object(gate, "run"))
        for case in ("apk", "testApk", "lock", "first-lock", "model", "added-model", "sha",
                     "gradle", "app/.gradle", "app/gradlew", "ok"):
            git.side_effect = ["a" * 40, ("b" if case == "sha" else "a") * 40]
            work = self.base / case.replace("/", "-")
            results = [pair, {**pair, case: "other"} if case in pair else pair]

            def inspect(*args):
                if len(results) == (2 if case == "first-lock" else 1):
                    if case in ("lock", "first-lock"):
                        (work / "app/tandoor.lock").write_text("changed")
                    elif case == "model":
                        (work / "app/androidApp/tandoor.xdl").write_text("changed")
                    elif case == "added-model":
                        (work / "app/tandoor.xdl").touch()
                    elif case in ("gradle", "app/.gradle", "app/gradlew"):
                        (work / case).touch()
                return results.pop(0)

            with patch.object(gate, "inspect_pair", inspect):
                if case == "ok":
                    gate.assemble(self.source, work)
                else:
                    with self.assertRaises(gate.Blocked):
                        gate.assemble(self.source, work)
            self.assertEqual((work / "qualified.json").exists(), case == "ok")
            if case == "first-lock":
                continue
            original, replay = calls.call_args_list[-2:]
            self.assertEqual(original.args[2:], ("device-test", ":baselineprofile", "--assemble-only", "--locked"))
            self.assertNotIn("TANDOOR_OUT", original.args[1])
            self.assertEqual(replay.args[1]["TANDOOR_OUT"], str(work / "replay"))
            self.assertEqual(replay.args[1]["TANDOOR_CACHE"], "off")
            self.assertEqual(replay.args[2:], ("device-test", ":baselineprofile", "--assemble-only", "--locked", "--offline"))

    START = "HSPLcom/meticulouscreations/homesafe/MainActivity;->onCreate(Landroid/os/Bundle;)V"
    WEATHER = ("PLcom/meticulouscreations/homesafe/weather/ui/WeatherAppKt;->WeatherApp("
               "Lkotlin/jvm/functions/Function0;Landroidx/compose/runtime/Composer;II)V")

    def profiles(self):
        folder = self.work / "capture"
        folder.mkdir(parents=True)
        rows = []
        for name in gate.PROFILES:
            path = folder / name
            path.write_text(self.START + "\n" + self.WEATHER)
            rows.append(dict(path=str(path), rules=2))
        return folder, dict(ok=True, passed=1, failed=0, skipped=0, profiles=rows)

    def test_reject_incomplete_or_wrong_profiles(self):
        folder, report = self.profiles()
        gate.validate_profiles(folder, report)
        for change in (dict(skipped=1), dict(passed=True), dict(failed=1), dict(ok=False),
                       dict(profiles=report["profiles"][:1] * 2)):
            with self.assertRaises(gate.Blocked):
                gate.validate_profiles(folder, {**report, **change})
        for row in report["profiles"]:
            with patch.dict(row, rules=1), self.assertRaisesRegex(gate.Blocked, "Invalid HomeSafe"):
                gate.validate_profiles(folder, report)
        path = folder / "startup-prof.txt"
        for content in ("", "Lother/Package;", "Lcom/meticulouscreations/homesafe/X;\ninvalid"):
            path.write_text(content)
            with self.assertRaises(gate.Blocked):
                gate.validate_profiles(folder, report)
        path.unlink()
        path.symlink_to(folder / "baseline-prof.txt")
        with self.assertRaises(gate.Blocked):
            gate.validate_profiles(folder, report)

    def test_profiles_must_be_distinct_files_with_identical_normalized_bytes(self):
        folder, report = self.profiles()
        path = folder / "startup-prof.txt"
        path.write_text(self.START + "\n" + "H" + self.WEATHER)
        with self.assertRaisesRegex(gate.Blocked, "profiles differ"):
            gate.validate_profiles(folder, report)
        path.unlink()
        path.hardlink_to(folder / "baseline-prof.txt")
        with self.assertRaisesRegex(gate.Blocked, "Linked profile"):
            gate.validate_profiles(folder, report)

    def test_reject_trivial_or_incomplete_journeys_even_when_profiles_match(self):
        folder, report = self.profiles()
        for lines in (["Lcom/meticulouscreations/homesafe/MainActivity;"],
                      [self.START], [self.WEATHER], [self.START.replace("HSP", "P"), self.WEATHER],
                      [self.START, self.WEATHER.split("->")[0]],
                      [self.START, self.WEATHER.replace("->WeatherApp(", "->WeatherAppHelper(")],
                      [self.START, self.WEATHER.replace("homesafe/", "other/")]):
            with self.subTest(lines=lines), self.assertRaises(gate.Blocked):
                for row in report["profiles"]:
                    Path(row["path"]).write_text("\n".join(lines))
                    row["rules"] = len(lines)
                gate.validate_profiles(folder, report)

    DATED = "BaselineProfileGenerator_generate-startup-prof-2026-12-25-12-00-00.txt"

    def stage_capture(self):
        def produce(*args):
            folder, report = self.profiles()
            inputs = folder / "inputs"
            inputs.mkdir()
            (inputs / self.DATED).write_text(self.WEATHER + "\n" + self.START + "\n")
            return report

        def merge(root, *args):
            self.assertEqual([p.name for p in (root / "dated").iterdir()], [self.DATED])
            (root / "merged").mkdir()
            for name in gate.PROFILES:
                (root / "merged" / name).write_text(self.START + "\n" + self.WEATHER)

        lock = self.work / "app/tandoor.lock"
        lock.parent.mkdir(parents=True)
        lock.write_text("locked")
        pair = {}
        for key, path in gate.apk_paths(self.work, self.env).items():
            path.parent.mkdir(parents=True)
            path.write_text("apk")
            pair[key] = gate.digest(path)
        self.weather_source(self.work / "app")
        self.enterContext(patch.object(gate.weather, "weather_server", side_effect=AssertionError("live mode")))
        proof = dict(sha="a" * 40, lock=gate.digest(lock), pair=pair, **gate.inputs(self.work / "app"))
        (self.work / "qualified.json").write_text(json.dumps(proof))
        runner = self.enterContext(patch.object(gate, "engine", side_effect=produce))
        self.enterContext(patch.object(gate, "inspect_pair", return_value=pair))
        self.enterContext(patch.object(gate.tandoor_baseline_merge, "tools", return_value=("lib", "plugin")))
        driver = self.enterContext(patch.object(gate.tandoor_baseline_merge, "merge", side_effect=merge))
        self.enterContext(patch.object(gate, "run", side_effect=lambda *args: "34" if args[-1].endswith("sdk") else "1"))
        return lock, runner, driver

    def test_changed_pair_or_live_inputs_stop_capture(self):
        _, runner, _ = self.stage_capture()
        apk = gate.apk_paths(self.work, self.env)["apk"]
        apk.write_text("changed")
        with self.assertRaisesRegex(gate.Blocked, "capture inputs"):
            gate.capture(self.work, "emulator-5554")
        apk.write_text("apk")
        root = self.work / "app"
        weather = root / gate.weather.WEATHER_API
        original = weather.read_bytes()
        weather.write_bytes(original + b"// different live client")
        with self.assertRaisesRegex(gate.Blocked, "capture inputs"):
            gate.capture(self.work, "emulator-5554")
        weather.write_bytes(original)
        gate.firebase.fixture(root / "androidApp/google-services.json")
        with self.assertRaisesRegex(gate.Blocked, "capture inputs"):
            gate.capture(self.work, "emulator-5554")
        runner.assert_not_called()

    def test_fixture_capture_verifies_weather_before_same_input_merge(self):
        _, runner, driver = self.stage_capture()
        self.weather_source(self.source)
        gate.weather.stage(self.source)
        client = self.work / "app" / gate.weather.WEATHER_API
        client.write_bytes((self.source / gate.weather.WEATHER_API).read_bytes())
        proof = self.work / "qualified.json"
        proof.write_text(json.dumps({**json.loads(proof.read_text()), **gate.inputs(self.work / "app")}))
        with patch.object(gate.weather, "weather_server") as launch:
            server = launch.return_value.__enter__.return_value
            server.verify.side_effect = lambda: driver.assert_not_called()
            gate.capture(self.work, "emulator-5554")
            server.verify.assert_called_once()
        driver.assert_called_once()
        self.assertIn("--keep-profile-inputs", runner.call_args.args)
        self.assertEqual({p.name for p in (self.work / "profiles").iterdir()}, gate.PROFILES)

    def test_failed_comparison_never_publishes(self):
        _, _, driver = self.stage_capture()
        driver.side_effect = ValueError("private")
        with self.assertRaisesRegex(gate.Blocked, "^AndroidX baseline merge comparison failed$"):
            gate.capture(self.work, "emulator-5554")
        self.assertFalse((self.work / "profiles").exists())
        self.assertTrue((self.work / "capture/inputs" / self.DATED).is_file())
        self.assertNotIn("private", self.logs.getvalue())

    def test_merge_agreement_does_not_replace_journey_checks(self):
        self.WEATHER = "Lcom/meticulouscreations/homesafe/weather/ui/WeatherAppKt;"
        _, _, driver = self.stage_capture()
        with self.assertRaisesRegex(gate.Blocked, "weather UI method"):
            gate.capture(self.work, "emulator-5554")
        driver.assert_called_once()
        self.assertFalse((self.work / "profiles").exists())
        self.assertFalse((self.work / "capture/inputs").exists())

    def test_unvalidated_files_never_removed_or_published(self):
        self.stage_capture()
        inputs = self.work / "capture/inputs"

        def extra(*args):
            (inputs / "other").write_text("preserve")
            return (inputs / self.DATED,)

        with patch.object(gate.tandoor_baseline_merge, "compare", side_effect=extra):
            with self.assertRaisesRegex(gate.Blocked, "Changed profile inputs"):
                gate.capture(self.work, "emulator-5554")
        self.assertFalse((self.work / "profiles").exists())
        self.assertEqual((inputs / "other").read_text(), "preserve")
        self.assertTrue((inputs / self.DATED).is_file())

    def test_capture_requires_qualified_inputs_and_dedicated_emulator(self):
        lock, runner, driver = self.stage_capture()
        with patch.object(gate, "run", return_value="33"):
            for serial in ("physical", "emulator-5554"):
                with self.assertRaises(gate.Blocked):
                    gate.capture(self.work, serial)
        lock.write_text("other")
        with self.assertRaises(gate.Blocked):
            gate.capture(self.work, "emulator-5554")
        runner.assert_not_called()
        lock.write_text("locked")
        gate.capture(self.work, "emulator-5554")
        self.assertEqual(runner.call_args.args[2:], ("device-test", ":baselineprofile", "--locked", "--offline",
                         "--device", "emulator-5554", "--only", gate.GENERATOR, "--profile-output", str(self.work / "capture"),
                         "--keep-profile-inputs"))
        driver.assert_called_once()
        self.assertFalse((self.work / "capture").exists())
        self.assertNotIn(self.DATED, self.logs.getvalue())
        self.assertEqual({p.name for p in (self.work / "profiles").iterdir()}, gate.PROFILES)
        with self.assertRaises(gate.Blocked):
            gate.capture(self.work, "emulator-5554")
        runner.assert_called_once()
