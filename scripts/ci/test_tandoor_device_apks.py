"""Exercise Tandoor assembly and HomeSafe's apksim layout without an Android SDK."""
import contextlib
import hashlib
import io
import json
import re
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from scripts.ci import tandoor_device_apks as driver


class DeviceApksTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.lock = self.root / "tandoor.lock"
        self.modules = ["app", "core-model", "core-data", "shared", "androidApp", "home"]
        self.lock.write_text("[import scope]\nandroid\n" + "".join(
            f"[compile :{name}@androidTest debug]\n" for name in self.modules
        ))
        for name in self.modules:
            module = self.root / ("features/home" if name == "home" else name)
            module.mkdir(parents=True)
            (module / "tandoor.xdl").touch()
        (self.root / "features/home/tandoor.xdl").write_text("kmpLibrary { android { deviceTest true } }")
        self.helpers = list(driver.ORCHESTRATOR_PAIR)
        for name in self.helpers:
            (self.root / name).write_bytes(name.encode())
        self.enterContext(patch.object(driver, "ORCHESTRATOR_PAIR", {
            name: hashlib.sha256(name.encode()).hexdigest() for name in self.helpers
        }))
        self.commands = []

    def build(self, command, **kwargs):
        self.commands.append(command)
        reports = [self.report(arg[1:]) for arg in command[2:command.index("--variant")]]
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps(reports))

    def report(self, name):
        def make(module):
            path = Path(".tandoor/debug") / module / f"{module}-debug.apk"
            (self.root / path).parent.mkdir(parents=True)
            with ZipFile(self.root / path, "w") as apk:
                apk.writestr("AndroidManifest.xml", module)
                apk.writestr("classes.dex", b"dex")
            return str(path)

        report = dict(ok=True, testApk=make(name + "@androidTest"))
        if name == "androidApp":
            report.update(apk=make(name), orchestrator=True, helperApks=self.helpers)
        return report

    def run_driver(self, build=None):
        with patch.object(driver.subprocess, "run", side_effect=build or self.build), \
                contextlib.redirect_stdout(io.StringIO()):
            driver.assemble(self.root)

    def test_committed_device_runners(self):
        root = Path(__file__).resolve().parents[2]
        modules = driver.suites(root, (root / "tandoor.lock").read_text())
        for name, module in modules.items():
            with self.subTest(module=name):
                key = "runner" if name == "androidApp" else "deviceRunner"
                self.assertEqual(re.findall(rf'\b{key}\s+"([^"]+)"', (module / "tandoor.xdl").read_text()),
                                 ["androidx.test.runner.AndroidJUnitRunner"])

    def test_all_suites_assemble_locked_into_runner_layout(self):
        self.run_driver()
        self.assertEqual(len(self.commands), 1)
        command = self.commands[0]
        self.assertCountEqual([arg[1:] for arg in command[2:command.index("--variant")]], self.modules)
        self.assertEqual(command[:2], ["tandoor", "device-test"])
        self.assertIn("--locked", command)
        self.assertIn("--assemble-only", command)
        for name, dest in [
            ("androidApp", "androidApp/build/outputs/apk/debug/androidApp-debug.apk"),
            ("androidApp@androidTest", "androidApp/build/outputs/apk/androidTest/debug/androidApp-debug-androidTest.apk"),
            ("home@androidTest", "features/home/build/outputs/apk/androidTest/home-androidTest.apk"),
            ("shared@androidTest", "shared/build/outputs/apk/androidTest/shared-androidTest.apk"),
        ]:
            with ZipFile(self.root / dest) as apk:
                self.assertEqual(apk.read("AndroidManifest.xml").decode(), name)

    def test_only_the_known_app_orchestrator_pair_is_supported(self):
        first, second = self.helpers
        for helpers in ([], [first], [first, first], [first, "unknown.apk"], [first, second, first]):
            with self.assertRaises(ValueError):
                driver.check_instrumentation(self.root, "androidApp", dict(orchestrator=True, helperApks=helpers))
        report = dict(orchestrator=True, helperApks=self.helpers)
        with self.assertRaises(ValueError):
            driver.check_instrumentation(self.root, "app", report)
        (self.root / first).write_bytes(b"changed")
        with self.assertRaises(ValueError):
            driver.check_instrumentation(self.root, "androidApp", report)

    def test_stale_lock_omitting_feature_is_rejected(self):
        self.lock.write_text(self.lock.read_text().replace(":home@", ":old@"))
        with self.assertRaisesRegex(ValueError, "device suites"):
            self.run_driver()
        self.assertFalse(self.commands)

    def test_changed_lock_aborts_without_staging(self):
        def changing(*args, **kwargs):
            self.lock.write_text("changed")
            return self.build(*args, **kwargs)

        with self.assertRaisesRegex(ValueError, "lock changed"):
            self.run_driver(changing)
        self.assertFalse(list(self.root.glob("*/build")))

    def test_unexpected_module_and_missing_target_are_rejected(self):
        def broken(*args, **kwargs):
            result = self.build(*args, **kwargs)
            report = json.loads(result.stdout)
            for item in report:
                item.pop("apk", None)
            result.stdout = json.dumps(report)
            return result

        with self.assertRaisesRegex(ValueError, "missing apk"):
            self.run_driver(broken)
        with self.assertRaisesRegex(ValueError, "unexpected"):
            driver.apk(self.root, {"testApk": "tandoor.lock"}, "testApk", "app@androidTest")
        self.assertFalse(list(self.root.glob("*/build")))

    def test_malformed_batch_is_not_staged(self):
        rows = [self.report(name) for name in driver.suites(self.root, self.lock.read_text())]
        for reports in (rows[0], rows[:-1], rows + rows[:1], rows[::-1]):
            result = subprocess.CompletedProcess([], 0, stdout=json.dumps(reports))
            with self.assertRaises(ValueError):
                self.run_driver(lambda *args, **kwargs: result)
            self.assertFalse(list(self.root.glob("*/build")))

    def test_old_feature_apk_cannot_leak_into_run(self):
        old = self.root / "features/old/build/outputs/apk/androidTest/old-androidTest.apk"
        old.parent.mkdir(parents=True)
        old.touch()
        with self.assertRaisesRegex(ValueError, "clean checkout"):
            self.run_driver()
        self.assertFalse(self.commands)
