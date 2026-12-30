"""Exercise the delivery smoke with an in-process driver and synthetic AAPT2 output."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_debug_delivery as delivery


SHA = "b" * 40
REPORT = json.dumps({"composables": [{
    "simpleName": "Card", "qualifiedName": "example.Card", "visibility": "public", "returnType": "kotlin.Unit",
    "parameters": [], "skippable": True, "restartable": True,
}]})
TABLE = b"""    resource 0x7f10005f string/gcm_defaultSenderId
      () "123456789"
    resource 0x7f100063 string/google_api_key
      () "synthetic-debug"
    resource 0x7f100064 string/google_app_id
      () "1:123456789:android:debug"
    resource 0x7f100065 string/google_crash_reporting_api_key
      () "synthetic-debug"
    resource 0x7f100126 string/project_id
      () "synthetic"
"""


class DebugDeliveryTest(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.jars = self.root / "jars"
        self.jars.mkdir()
        self.output = self.root / "output"
        self.args = ["--sha", SHA, "--jars", str(self.jars), "--output", str(self.output)]
        self.report = self.output / "reports/app/stability-info.json"

    def driver(self, argv):
        self.argv = argv
        self.fixture = Path(argv[-1])
        config = self.fixture / "androidApp/google-services.json"
        self.config = json.loads(config.read_bytes())
        # Keep the fixture deterministic even on a coarse filesystem clock.
        fresh = config.stat().st_mtime_ns + 1_000_000_000
        self.output.mkdir()
        self.apk = self.output / "androidApp-debug.apk"
        self.apk.write_bytes(b"synthetic apk")
        classes = self.output / "classes.sha256"
        classes.write_text("c" * 64 + "\n")
        for path in (self.apk, classes):
            os.utime(path, ns=(fresh, fresh))
        for module in delivery.gate.MODULES:
            path = self.output / "reports" / module / "stability-info.json"
            path.parent.mkdir(parents=True)
            path.write_text(REPORT)
            os.utime(path, ns=(fresh, fresh))
        print("private driver output")
        return 0

    def execute(self, expected, driver):
        stream = io.StringIO()
        with (patch.object(delivery.native, "main", side_effect=driver),
              patch.dict(os.environ, ANDROID_HOME="/sdk"),
              patch.object(delivery.subprocess, "check_output", return_value=TABLE) as tool,
              redirect_stdout(stream), redirect_stderr(stream)):
            self.assertEqual(delivery.main(self.args), expected)
        for text in ("private", "synthetic-debug", str(self.root)):
            self.assertNotIn(text, stream.getvalue())
        if expected:
            tool.assert_not_called()
        else:
            self.assertEqual(tool.call_args.args[0], [Path("/sdk/build-tools/36.0.0/aapt2"), "dump", "resources", self.apk])
        if hasattr(self, "fixture"):
            self.assertFalse(self.fixture.exists())

    def test_only_synthetic_input_and_verified_output(self):
        self.execute(0, self.driver)
        self.assertEqual(self.argv, self.args + ["--check-identity", "--services-root", str(self.fixture)])
        self.assertEqual(self.config, delivery.synthetic_config())
        self.assertEqual(len(list(self.output.rglob("*.json"))), 11)

    def test_refuse_existing_output(self):
        self.output.mkdir()
        self.execute(1, AssertionError("unexpected invocation"))
        self.assertFalse(hasattr(self, "fixture"))

    def test_failures_are_private(self):
        for result in (None, False, 1, RuntimeError("private")):
            with self.subTest(result=result):
                def driver(args):
                    self.fixture = Path(args[-1])
                    if isinstance(result, Exception):
                        raise result
                    return result

                self.execute(1, driver)

    def test_a_different_apk_fails_with_its_own_code(self):
        for code in (delivery.native.PAYLOAD_CHANGED, delivery.native.BYTES_CHANGED):
            with self.subTest(code=code):
                def driver(args):
                    self.driver(args)
                    return code

                self.output = self.root / str(code)
                self.args[-1] = str(self.output)
                self.execute(code, driver)

    def test_missing_stale_linked_invalid_or_unexpected_files(self):
        changes = [
            lambda: self.report.unlink(),
            lambda: self.apk.unlink(),
            lambda: (self.output / "classes.sha256").unlink(),
            lambda: self.report.write_text("{}"),
            lambda: os.utime(self.report, (1, 1)),
            lambda: (self.output / "hidden").mkdir(),
            lambda: (self.report.parent / ".hidden").touch(),
            lambda: (self.root / "alias").hardlink_to(self.apk),
            lambda: (self.apk.rename(self.root / "old"), self.apk.symlink_to(self.root / "old")),
        ]
        for index, change in enumerate(changes):
            with self.subTest(index=index):
                self.output = self.root / str(index)
                self.args[-1] = str(self.output)
                self.report = self.output / "reports/app/stability-info.json"

                def driver(args):
                    self.driver(args)
                    change()
                    return 0

                self.execute(1, driver)

    def test_missing_duplicate_qualified_or_release_resources(self):
        bad = [
            TABLE.replace(b"google_api_key", b"other"),
            TABLE.replace(b'"123456789"', b'"987"'),
            TABLE.replace(b"synthetic-debug", b"synthetic-release"),
            TABLE.replace(b'android:debug"', b'android:release"'),
            TABLE + b'    resource 0x7f100127 string/other\n      () "synthetic-release"\n',
            TABLE + b'      (en) "synthetic"\n',
            TABLE + TABLE,
        ]
        with patch.dict(os.environ, ANDROID_HOME="/sdk"):
            for table in bad:
                with (patch.object(delivery.subprocess, "check_output", return_value=table),
                      self.assertRaises(ValueError)):
                    delivery.verify_resources(self.output / "androidApp-debug.apk")
