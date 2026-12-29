"""Synthetic-only profile client and generated resource checks."""
import hashlib
import json
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET

from scripts.ci import tandoor_baseline_services as services


class ProfileServices(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()
        self.root = self.work / "project"
        self.app = self.root / "androidApp"
        self.app.mkdir(parents=True)
        self.dest = self.app / "google-services.json"
        self.source = self.work / "synthetic.json"
        self.values = self.work / "replay.xml"
        services.fixture(self.source)
        self.doc = json.loads(self.source.read_text())
        self.expected = {"project_id": "synthetic", "gcm_defaultSenderId": "123456789",
                         "google_app_id": "1:123456789:android:abcdef02",
                         "google_api_key": "synthetic-abcdef02",
                         "google_crash_reporting_api_key": "synthetic-abcdef02"}

    def write_xml(self, values):
        root = ET.Element("resources")
        for name, value in values:
            ET.SubElement(root, "string", name=name, translatable="false").text = value
        ET.ElementTree(root).write(self.values, encoding="utf-8", xml_declaration=True)

    def test_fixture_cli_and_exact_production_copy(self):
        path = self.work / "private-input.json"
        command = [sys.executable, "-I", "-B", services.__file__, "fixture", str(path)]
        subprocess.run(command, check=True)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        clients = json.loads(path.read_text())["client"]
        self.assertEqual([c["client_info"]["android_client_info"]["package_name"] for c in clients],
                         [services.PACKAGE + ".debug", services.PACKAGE])
        original = path.read_bytes()
        result = subprocess.run(command, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(path.name.encode(), result.stderr + result.stdout)
        self.assertEqual(path.read_bytes(), original)
        digest = hashlib.sha256(original).hexdigest()
        self.assertEqual(services.stage(self.root, path), digest)
        self.assertEqual(services.evidence(self.root), digest)
        self.assertEqual(stat.S_IMODE(self.dest.stat().st_mode), 0o600)
        self.assertEqual(self.dest.read_bytes(), original)
        self.write_xml(self.expected.items())
        services.verify(self.root, self.values)
        with self.assertRaises(ValueError):
            services.stage(self.root, path)
        self.dest.write_bytes(original + b" ")
        self.assertNotEqual(services.evidence(self.root), digest)
        self.dest.write_bytes(b'{"sensitive":')
        with self.assertRaises(ValueError):
            services.evidence(self.root)

    def test_optional_generated_resources(self):
        self.doc["project_info"].update(storage_bucket="test.example", firebase_url="https://test.example")
        self.doc["client"][1].update(oauth_client=[{"client_type": 3, "client_id": "web"}], services={
            "maps_service": {"status": 2}, "analytics_service": {
                "status": "2", "analytics_property": {"tracking_id": "UA-1"}}})
        self.source.write_text(json.dumps(self.doc))
        services.stage(self.root, self.source)
        self.expected.update(google_storage_bucket="test.example", firebase_database_url="https://test.example",
                             default_web_client_id="web", google_maps_key=self.expected["google_api_key"],
                             ga_trackingId="UA-1")
        self.write_xml(self.expected.items())
        services.verify(self.root, self.values)
        self.expected.pop("google_maps_key")
        self.write_xml(self.expected.items())
        with self.assertRaises(ValueError):
            services.verify(self.root, self.values)

    def test_absent_config_and_override(self):
        self.assertIsNone(services.stage(self.root, None))
        self.assertIsNone(services.evidence(self.root))
        services.verify(self.root, self.values)
        self.write_xml(self.expected.items())
        with self.assertRaises(ValueError):
            services.verify(self.root, self.values)
        override = self.app / "src/nonMinifiedRelease/google-services.json"
        override.parent.mkdir(parents=True)
        override.write_bytes(self.source.read_bytes())
        with self.assertRaises(ValueError):
            services.stage(self.root, self.source)
        with self.assertRaises(ValueError):
            services.evidence(self.root)

    def test_invalid_config_never_staged(self):
        debug, prod = self.doc["client"]
        info = self.doc["project_info"]
        for invalid in ({"client": [debug]}, {"client": [prod, prod]},
                        {"project_info": dict(info, project_number="999")},
                        {"project_info": dict(info, project_number="bad")},
                        {"client": [dict(prod, api_key=[])]}, {"client": [dict(prod, api_key=prod["api_key"] * 2)]},
                        {"client": [dict(prod, api_key=[{"current_key": " "}])]}):
            self.source.write_text(json.dumps(dict(self.doc, **invalid)))
            with self.assertRaises(ValueError):
                services.stage(self.root, self.source)
            self.assertFalse(self.dest.exists())
        self.source.write_text('{"sensitive":1,"sensitive":2}')
        with self.assertRaisesRegex(ValueError, "^Invalid profile Google Services evidence$"):
            services.stage(self.root, self.source)

    def test_reject_missing_wrong_extra_and_duplicate_xml(self):
        services.stage(self.root, self.source)
        with self.assertRaises(ValueError):
            services.verify(self.root, self.values)
        pairs = list(self.expected.items())
        for invalid in [pairs[:-1], pairs + pairs[:1], pairs + [("unknown", "extra")],
                        *[list(dict(self.expected, **{name: "sensitive"}).items()) for name in self.expected]]:
            self.write_xml(invalid)
            with self.assertRaisesRegex(ValueError, "^Invalid profile Google Services evidence$"):
                services.verify(self.root, self.values)

    def test_no_redirects(self):
        link = self.work / "link"
        link.symlink_to(self.source)
        with self.assertRaises(ValueError):
            services.stage(self.root, link)
        self.dest.symlink_to(self.work / "missing")
        with self.assertRaises(ValueError):
            services.stage(self.root, None)
        self.dest.unlink()
        services.stage(self.root, self.source)
        self.write_xml(self.expected.items())
        link.unlink()
        link.symlink_to(self.values)
        with self.assertRaises(ValueError):
            services.verify(self.root, link)
