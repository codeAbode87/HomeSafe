"""Checks for the isolated HomeSafe baseline qualification, without Android tools."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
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
        self.logs = self.enterContext(redirect_stdout(io.StringIO()))

    def test_only_head_and_fake_inputs(self):
        def git(*args):
            subprocess.run(["git", *args], cwd=self.source, check=True, capture_output=True)

        git("init")
        key = self.source / gate.KEY
        key.parent.mkdir()
        key.write_text("fixture")
        (self.source / "tandoor.xdl").write_text("stale")
        (self.source / "tandoor.lock").write_text("stale")
        git("add", ".")
        git("-c", "user.name=fixture", "-c", "user.email=test@example.test", "commit", "-m", "fixture")
        (self.source / "local.credentials.properties").write_text("private")
        (self.source / "keystore.properties").write_text("private")
        self.work.mkdir()
        with patch.object(gate, "KEY_SHA", gate.digest(key)):
            gate.snapshot(self.source, self.work, self.env)
        app = self.work / "app"
        self.assertFalse((app / "keystore.properties").exists())
        self.assertFalse((app / "tandoor.xdl").exists())
        self.assertFalse((app / "tandoor.lock").exists())
        self.assertNotIn("private", (app / "local.credentials.properties").read_text())
        self.assertEqual((self.source / "local.credentials.properties").read_text(), "private")
        self.assertNotIn("TEST_PASSWORD", self.env)
        self.assertNotIn("TANDOOR_OUT", self.env)
        self.assertNotIn("/outside", self.env["JAVA_TOOL_OPTIONS"])
        git("add", "keystore.properties")
        git("-c", "user.name=fixture", "-c", "user.email=test@example.test", "commit", "-m", "unsafe")
        other = self.base / "other"
        other.mkdir()
        with self.assertRaises(gate.Blocked):
            gate.snapshot(self.source, other, self.env)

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

    def test_strict_checks_and_no_logs(self):
        for report in (dict(ok=True, variant="release", gaps=[], order=[]),
                       dict(ok=True, variant=gate.VARIANT, gaps=["private"], order=[]),
                       dict(ok=True, variant=gate.VARIANT, gaps=[], order=["private"]),
                       dict(ok=False, errors=[dict(message="private")])):
            with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, json.dumps(report))):
                with self.assertRaises(gate.Blocked):
                    gate.engine(self.work, self.env, "check")
        self.assertNotIn("private", self.logs.getvalue())

    def test_clean_replay(self):
        def snapshot(source, work, env):
            (work / "app").mkdir()
            (work / "app/tandoor.lock").write_text("original")

        self.enterContext(patch.object(gate, "snapshot", snapshot))
        self.enterContext(patch.object(gate, "import_project"))
        calls = self.enterContext(patch.object(gate, "engine"))
        pair = {"apk": "target", "testApk": "generator"}
        for case in ("apk", "testApk", "lock", "ok"):
            work = self.base / case
            results = [pair, {**pair, case: "other"} if case in pair else pair]

            def inspect(*args):
                if case == "lock" and len(results) == 1:
                    (work / "app/tandoor.lock").write_text("changed")
                return results.pop(0)

            with patch.object(gate, "inspect_pair", inspect):
                if case == "ok":
                    gate.assemble(self.source, work)
                else:
                    with self.assertRaises(gate.Blocked):
                        gate.assemble(self.source, work)
            self.assertEqual((work / "qualified.json").exists(), case == "ok")
            original, replay = calls.call_args_list[-2:]
            self.assertNotIn("TANDOOR_OUT", original.args[1])
            self.assertEqual(replay.args[1]["TANDOOR_OUT"], str(work / "replay"))
            self.assertEqual(replay.args[1]["TANDOOR_CACHE"], "off")
            self.assertEqual(replay.args[2:], ("device-test", ":baselineprofile", "--assemble-only", "--locked", "--offline"))

    def profiles(self):
        folder = self.work / "capture"
        folder.mkdir(parents=True)
        rows = []
        for name in gate.PROFILES:
            path = folder / name
            path.write_text("Lcom/meticulouscreations/homesafe/Main;")
            rows.append(dict(path=str(path), rules=1))
        return folder, dict(ok=True, passed=1, failed=0, skipped=0, profiles=rows)

    def test_reject_incomplete_or_wrong_profiles(self):
        folder, report = self.profiles()
        gate.validate_profiles(folder, report)
        for change in (dict(skipped=1), dict(passed=True), dict(failed=1), dict(ok=False),
                       dict(profiles=report["profiles"][:1] * 2)):
            with self.assertRaises(gate.Blocked):
                gate.validate_profiles(folder, {**report, **change})
        path = folder / "startup-prof.txt"
        for content in ("", "Lother/Package;", "Lcom/meticulouscreations/homesafe/X;\ninvalid"):
            path.write_text(content)
            with self.assertRaises(gate.Blocked):
                gate.validate_profiles(folder, report)
        path.unlink()
        path.symlink_to(folder / "baseline-prof.txt")
        with self.assertRaises(gate.Blocked):
            gate.validate_profiles(folder, report)

    def test_capture_requires_qualified_inputs_and_dedicated_emulator(self):
        lock = self.work / "app/tandoor.lock"
        lock.parent.mkdir(parents=True)
        lock.write_text("locked")
        pair = {}
        for key, path in gate.apk_paths(self.work, self.env).items():
            path.parent.mkdir(parents=True)
            path.write_text("apk")
            pair[key] = gate.digest(path)
        (self.work / "qualified.json").write_text(json.dumps(dict(lock=gate.digest(lock), pair=pair)))
        runner = self.enterContext(patch.object(gate, "engine", side_effect=lambda *args: self.profiles()[1]))
        self.enterContext(patch.object(gate, "inspect_pair", return_value=pair))
        with patch.object(gate, "run", return_value="33"):
            for serial in ("physical", "emulator-5554"):
                with self.assertRaises(gate.Blocked):
                    gate.capture(self.work, serial)
        with patch.object(gate, "run", side_effect=lambda *args: "34" if args[-1].endswith("sdk") else "1"):
            lock.write_text("other")
            with self.assertRaises(gate.Blocked):
                gate.capture(self.work, "emulator-5554")
            runner.assert_not_called()
            lock.write_text("locked")
            gate.capture(self.work, "emulator-5554")
            self.assertEqual(runner.call_args.args[2:], ("device-test", ":baselineprofile", "--locked", "--offline",
                             "--device", "emulator-5554", "--only", gate.GENERATOR, "--profile-output", str(self.work / "capture")))
            self.assertEqual({p.name for p in (self.work / "profiles").iterdir()}, gate.PROFILES)
            with self.assertRaises(gate.Blocked):
                gate.capture(self.work, "emulator-5554")
            runner.assert_called_once()
