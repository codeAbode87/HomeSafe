"""Offline checks for the synthetic debug comparison. No SDK or Firebase inputs required."""
from contextlib import chdir, redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_debug_services as services


XML = """<resources>
    <string name="gcm_defaultSenderId" translatable="false">123456789</string>
    <string name="google_api_key" translatable="false">synthetic-debug</string>
    <string name="google_app_id" translatable="false">1:123456789:android:debug</string>
    <string name="google_crash_reporting_api_key" translatable="false">synthetic-debug</string>
    <string name="project_id" translatable="false">synthetic</string>
</resources>"""


class DebugServices(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.engine = self.root / "engine"
        driver = self.engine / "tests/homesafe.py"
        driver.parent.mkdir(parents=True)
        driver.touch()
        self.app = self.root / "app"
        self.app.mkdir()
        self.sha = "b" * 40
        self.gradle = XML
        self.native = XML
        self.locked = XML
        self.change_lock = False
        self.signed = True
        self.compared = []
        self.comparison_failure = False
        self.calls = []
        self.count = 3

    def gate(self, source, work, variant, services_path, import_only):
        self.calls.append((source, work, variant, import_only))
        self.config = json.loads(services_path.read_bytes())
        for folder, xml in ((work / "reference/androidApp/build/generated/res/processDebugGoogleServices", self.gradle),
                            (work / "project/.tandoor/debug/androidApp/generated-res/google-services", self.native)):
            if xml:
                (folder / "values").mkdir(parents=True)
                (folder / "values/values.xml").write_text(xml)
        self.gradle_apk = work / "reference/androidApp/build/outputs/apk/debug/reference.apk"
        self.gradle_apk.parent.mkdir(parents=True)
        self.gradle_apk.touch()
        config = work / "project/androidApp/google-services.json"
        config.parent.mkdir(parents=True)
        config.write_bytes(services_path.read_bytes())
        print("private driver detail")
        return self.count

    def clone(self, source, env, args, stage):
        work = self.calls[-1][1]
        self.assertEqual(source, self.app)
        self.assertEqual(args, ["git", "clone", "--quiet", "--local", "--shared", "--",
                                str(source), str(work / "locked")])
        root = Path(__file__).resolve().parents[2]
        for item in ["tandoor.lock", *self.models]:
            target = work / "locked" / item
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((root / item).read_bytes())

    def build(self, project, env, *args):
        work = self.calls[-1][1]
        self.assertEqual(args, ("build", "debug", ":androidApp", "--once", "--locked"))
        self.assertEqual(project, work / "locked")
        self.assertNotIn("UNRELATED_ENV", env)
        self.assertEqual((env["RUNNER_OS"], env["TANDOOR_THREADS"], env["TANDOOR_HEAP"]), ("Linux", "2", "3g"))
        self.assertEqual(env["TANDOOR_STORE"], str(work / "store"))
        self.assertEqual(env["TANDOOR_CACHE"], "off")
        self.assertIn("googleServices {}", (project / "androidApp/tandoor.xdl").read_text())
        self.assertEqual(json.loads((project / "androidApp/google-services.json").read_bytes()), self.config)
        if self.change_lock:
            (project / "tandoor.lock").write_text("changed")
        values = project / ".tandoor/debug/androidApp/generated-res/google-services/values/values.xml"
        values.parent.mkdir(parents=True)
        if self.locked:
            values.write_text(self.locked)
        apk = ".tandoor/debug/androidApp/androidApp-debug.apk"
        (project / apk).touch()
        return {"signed": self.signed, "apk": apk}

    def compare(self, reference, apk, env):
        self.assertEqual(reference, self.gradle_apk)
        self.assertEqual(apk, self.calls[-1][1] / "locked/.tandoor/debug/androidApp/androidApp-debug.apk")
        self.compared.append(apk)
        if self.comparison_failure:
            raise RuntimeError("private")

    @classmethod
    def setUpClass(cls):
        cls.models = subprocess.check_output(["git", "ls-files", "*.xdl"],
                                             cwd=Path(__file__).resolve().parents[2]).decode().splitlines()

    def execute(self, expected, sha=None, pin=None):
        def rev(command, *, cwd, stderr):
            self.assertEqual(command, ["git", "rev-parse", "HEAD"])
            return ((pin or services.ENGINE_SHA) if cwd == self.engine else self.sha).encode()

        stream = io.StringIO()
        with (chdir(self.app), patch.object(subprocess, "check_output", side_effect=rev),
              patch.object(services.importlib, "import_module") as load,
              patch.dict(os.environ, UNRELATED_ENV="private", RUNNER_OS="Linux", TANDOOR_HEAP="12g"),
              redirect_stderr(stream), redirect_stdout(stream)):
            load.return_value.__file__ = str(self.engine / "tests/homesafe.py")
            load.return_value.gate = self.gate
            load.return_value.run = self.clone
            load.return_value.tandoor = self.build
            load.return_value.compare = self.compare
            result = services.main(["--engine", str(self.engine), "--sha", sha or self.sha])
        self.assertEqual(result, expected, stream.getvalue())
        if not expected:
            load.return_value.isolate_build_home.assert_called_once()
            self.assertEqual(load.return_value.isolate_build_home.call_args.args[1], self.calls[-1][1])
            self.assertEqual(len(self.compared), 1)
        for text in ("private", "synthetic-debug", str(self.root), "google_api_key"):
            self.assertNotIn(text, stream.getvalue())
        if expected:
            self.assertEqual(stream.getvalue().strip(), "Synthetic Google Services debug comparison failed")
        if self.calls:
            self.assertFalse(self.calls[-1][1].exists())

    def test_gate_uses_disposable_services_and_full_debug_comparison(self):
        local = self.app / "androidApp/google-services.json"
        local.parent.mkdir()
        local.write_text("private ignored file")
        self.execute(0)
        self.assertEqual(local.read_text(), "private ignored file")
        self.assertEqual(len(self.calls), 1)
        source, work, variant, import_only = self.calls[0]
        self.assertEqual((source, variant, import_only), (self.app, "debug", False))
        self.assertFalse(work.is_relative_to(self.app))
        for client, name, suffix in zip(self.config["client"], ["release", "debug"], ["", ".debug"], strict=True):
            self.assertEqual(client["client_info"]["android_client_info"]["package_name"],
                             "com.meticulouscreations.homesafe" + suffix)
            self.assertEqual(client["client_info"]["mobilesdk_app_id"], "1:123456789:android:" + name)
            self.assertEqual(client["api_key"], [{"current_key": "synthetic-" + name}])

    def test_locked_failures_are_private(self):
        self.change_lock = True
        self.execute(1)
        self.change_lock = False
        self.signed = False
        self.execute(1)
        self.assertFalse(self.compared)
        self.signed = True
        self.comparison_failure = True
        self.execute(1)
        self.assertEqual(len(self.compared), 1)

    def test_wrong_or_missing_values_in_any_build(self):
        for field in ("gradle", "native", "locked"):
            for xml in ("", "<broken", XML.replace(":debug", ":release"),
                        XML.replace("synthetic-debug", "synthetic-release"),
                        XML.replace("</resources>", '<string name="extra">synthetic-release</string></resources>'),
                        XML.replace("google_api_key", "google_app_id"), XML.replace("123456789", "123")):
                with self.subTest(field=field, size=len(xml)):
                    setattr(self, field, xml)
                    self.execute(1)
                    setattr(self, field, XML)

    def test_rejects_linked_files(self):
        path = self.root / "link.xml"
        target = self.root / "file.xml"
        target.write_text(XML)
        path.symlink_to(target)
        with self.assertRaises(ValueError):
            services.verify_values(path)
        path.unlink()
        path.hardlink_to(target)
        with self.assertRaises(ValueError):
            services.verify_values(path)

    def test_rejects_drift_before_invoking_gate(self):
        self.execute(1, pin="c" * 40)
        self.execute(1, sha="d" * 40)
        self.execute(1, sha="HEAD")
        self.assertFalse(self.calls)

    def test_empty_tests_and_driver_errors_are_private(self):
        for count in (None, 0, True):
            self.count = count
            self.execute(1)
        with patch.object(self, "gate", side_effect=RuntimeError("private")):
            self.execute(1)
