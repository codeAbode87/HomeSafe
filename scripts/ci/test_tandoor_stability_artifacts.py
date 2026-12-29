"""Offline artifact tests. No SDK, signing material or real app builds required."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_stability_artifacts as artifacts


DIGEST = "a" * 64
CERT = f"Number of signers: 1\nSigner #1 certificate SHA-256 digest: {DIGEST}\n".encode()
BADGING = b"""package: name='com.meticulouscreations.homesafe.debug' versionCode='1' versionName='1.0-debug'
minSdkVersion:'33'
targetSdkVersion:'37'
application-label:'HomeSafe Debug'
application-debuggable
"""
REPORT = json.dumps({"composables": [{
    "simpleName": "Card", "qualifiedName": "example.Card", "visibility": "public", "returnType": "kotlin.Unit",
    "parameters": [], "skippable": True, "restartable": True,
}]}).encode()


class StabilityArtifacts(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.checkout = self.root / "app"
        self.output = self.root / "output"
        self.output.mkdir()
        self.apk = self.checkout / artifacts.APK
        self.apk.parent.mkdir(parents=True)
        self.apk.write_bytes(b"original")
        self.key = self.checkout / artifacts.preview.DEBUG_KEYSTORE_REL
        self.key.parent.mkdir()
        self.key.touch()
        self.reports = self.root / "reports"
        self.paths = [Path(module) / "stability-info.json" for module in artifacts.gate.MODULES]
        for name in self.paths:
            path = self.reports / name
            path.parent.mkdir(parents=True)
            path.write_bytes(REPORT)

    def publish(self, cert=CERT, badging=BADGING):
        env = {"ANDROID_HOME": "sdk"}
        with (patch.object(artifacts.preview, "export_debug_keystore_sha256", return_value=DIGEST) as signer,
              patch.object(artifacts.preview, "run", side_effect=[cert, badging]) as run):
            exported = artifacts.export_apk(self.checkout, self.apk, self.output, env)
        signer.assert_called_once_with(self.key, env)
        verify, inspect = [call.args[2] for call in run.call_args_list]
        self.assertEqual(verify[1:-1], ["verify", "--verbose", "--print-certs"])
        self.assertEqual(inspect[1:-1], ["dump", "badging"])
        self.assertEqual(verify[-1], inspect[-1])
        self.assertNotEqual(self.apk, verify[-1])
        return exported

    def test_original_apk_survives_instrumentation_and_cannot_be_replaced(self):
        exported = self.publish()
        self.assertEqual(exported, self.output / "androidApp-debug.apk")
        self.apk.write_bytes(b"instrumented")
        with self.assertRaises(ValueError):
            self.publish()
        self.assertEqual(exported.read_bytes(), b"original")
        self.assertEqual(exported.stat().st_nlink, 1)

    def test_invalid_signer_or_identity_never_published(self):
        for cert, badging in ((CERT.replace(b"a" * 64, b"b" * 64), BADGING),
                              (CERT.replace(b"signers: 1", b"signers: 2"), BADGING),
                              (CERT, BADGING.replace(b".debug", b".preview")),
                              (CERT, BADGING.replace(b"application-debuggable", b""))):
            with self.assertRaises((ValueError, artifacts.preview.Blocked)):
                self.publish(cert, badging)
            self.assertEqual(list(self.output.iterdir()), [])

    def test_unexpected_apk_path_and_aliases(self):
        with self.assertRaises(ValueError):
            artifacts.export_apk(self.checkout, self.key, self.output, {})
        alias = self.root / "alias"
        alias.symlink_to(self.output)
        with self.assertRaises(ValueError):
            artifacts.export_apk(self.checkout, self.apk, alias, {})
        for path in (self.apk, self.key):
            other = path.with_suffix(".other")
            path.rename(other)
            path.symlink_to(other)
            with self.assertRaises(ValueError):
                self.publish()
            path.unlink()
            other.rename(path)
        (self.output / self.apk.name).symlink_to(self.root / "missing")
        with self.assertRaises(ValueError):
            self.publish()
        self.assertFalse((self.root / "missing").exists())

    def test_reports_exclude_marker_logs_and_temporary_files(self):
        self.publish()
        (self.reports / "started").touch()
        (self.reports / self.paths[0].parent / "extra.json").touch()
        target = artifacts.export_reports(self.reports, self.output)
        self.assertEqual(target, self.output / "reports")
        self.assertEqual({p.relative_to(target) for p in target.rglob("*") if p.is_file()}, set(self.paths))
        for path in self.paths:
            self.assertEqual((target / path).read_bytes(), REPORT)
        with self.assertRaises(ValueError):
            artifacts.export_reports(self.reports, self.output)

    def test_reports_are_all_or_nothing(self):
        def reject():
            with self.assertRaises(ValueError):
                artifacts.export_reports(self.reports, self.output)
            self.assertEqual(list(self.output.iterdir()), [])

        extra = self.reports / "stability-info.json"
        extra.write_bytes(REPORT)
        reject()
        extra.unlink()
        last = self.reports / sorted(self.paths)[-1]
        last.write_text("{}")
        reject()
        last.unlink()
        reject()
        last.symlink_to(self.reports / self.paths[0])
        reject()
        last.unlink()
        last.hardlink_to(self.reports / self.paths[0])
        reject()
