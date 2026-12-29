"""Synthetic release service checks require neither a build nor credentials."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.ci import tandoor_bundle_services as services


XML = """<?xml version="1.0" encoding="utf-8"?>
<resources>
    <string name="google_api_key" translatable="false">synthetic-release</string>
    <string name="google_app_id" translatable="false">1:123456789:android:release</string>
    <string name="google_crash_reporting_api_key" translatable="false">synthetic-release</string>
    <string name="gcm_defaultSenderId" translatable="false">123456789</string>
    <string name="project_id" translatable="false">synthetic</string>
</resources>"""


class BundleServices(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.reference, self.candidate = base / "reference", base / "candidate"
        self.roots = (self.reference, self.candidate)
        self.outputs = (
            self.reference / "androidApp/build/generated/res/processReleaseGoogleServices/values/values.xml",
            self.candidate / ".tandoor/release/androidApp/generated-res/google-services/values/values.xml",
        )
        for root, path in zip(self.roots, self.outputs):
            (root / "androidApp").mkdir(parents=True)
            services.stage(root)
            path.parent.mkdir(parents=True)
            path.write_text(XML)

    def blocked(self):
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(output), self.assertRaises(ValueError) as error:
            services.verify(*self.roots)
        self.assertEqual(output.getvalue(), "")
        self.assertNotIn("PRIVATE", str(error.exception))

    def test_debug_first_and_release_selected(self):
        app = "com.meticulouscreations.homesafe"
        for root in self.roots:
            path = root / "androidApp/google-services.json"
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            clients = json.loads(path.read_bytes())["client"]
            self.assertEqual([c["client_info"]["android_client_info"]["package_name"] for c in clients],
                             [app + ".debug", app])
            self.assertEqual([c["api_key"][0]["current_key"] for c in clients],
                             ["synthetic-debug", "synthetic-release"])
        services.verify(*self.roots)

    def test_stage_never_overwrites_or_follows_redirects(self):
        original = self.reference / services.CONFIG
        original.write_bytes(b"PRIVATE")
        with self.assertRaises(ValueError):
            services.stage(self.reference)
        self.assertEqual(original.read_bytes(), b"PRIVATE")
        original.unlink()
        other = self.candidate / "androidApp"
        (other / "google-services.json").unlink()
        other.rmdir()
        other.symlink_to(original.parent)
        with self.assertRaises(ValueError):
            services.stage(self.candidate)
        self.assertFalse(original.exists())

    def test_both_inputs_must_remain_byte_identical(self):
        for root in self.roots:
            path = root / services.CONFIG
            data = path.read_bytes()
            path.write_bytes(data + b" ")
            self.blocked()
            path.unlink()
            self.blocked()
            path.write_bytes(data)

    def test_both_xml_outputs_must_contain_only_expected_release_resources(self):
        extra = '<string name="extra" translatable="false">PRIVATE</string>'
        for path in self.outputs:
            for invalid in (
                XML.replace("release", "debug"), XML.replace("false", "true", 1),
                XML.replace("</resources>", extra + "</resources>"),
                XML.replace("google_api_key", "project_id"),
                XML.replace("synthetic-release", "PRIVATE"),
                XML.replace("synthetic-release", "<nested/>"),
                XML.replace("<resources>", '<!DOCTYPE resources><resources>'),
                "<resources/>", "<PRIVATE",
            ):
                with self.subTest(output=path.name):
                    path.write_text(invalid)
                    self.blocked()
            path.unlink()
            self.blocked()
            path.write_text(XML)

    def test_links_on_either_input_or_output_are_rejected(self):
        for path in (*self.outputs, *(root / services.CONFIG for root in self.roots)):
            actual = path.with_suffix(".original")
            path.rename(actual)
            for link in (path.symlink_to, path.hardlink_to):
                link(actual)
                self.blocked()
                path.unlink()
            actual.rename(path)
