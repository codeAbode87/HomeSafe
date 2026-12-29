import json
import os
from pathlib import Path
import tempfile
import unittest

from scripts.ci.tandoor_debug_services import synthetic_config
from scripts.ci.tandoor_services_mode import classify, stage


class ServicesModeTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.source = root / "source"
        self.project = root / "project"
        self.config = self.source / "androidApp/google-services.json"
        self.target = self.project / "androidApp/google-services.json"
        self.config.parent.mkdir(parents=True)
        self.target.parent.mkdir(parents=True)

    def check_mode(self, mode):
        self.assertEqual(mode, classify(self.source))
        self.assertEqual(mode, stage(self.source, self.project))

    def test_missing_and_release_only_skip_plugin(self):
        self.check_mode("absent")
        self.assertFalse(self.target.exists())
        release = synthetic_config()
        release["client"].pop()
        self.config.write_text(json.dumps(release))
        self.check_mode("unmatched")
        self.assertFalse(self.target.exists())

    def test_debug_copies_exact_bytes_once_privately(self):
        original = json.dumps(synthetic_config(), indent=2).encode()
        self.config.write_bytes(original)
        self.check_mode("debug")
        self.assertEqual(self.target.read_bytes(), original)
        self.assertEqual(self.target.stat().st_mode & 0o077, 0)
        self.assertFalse(self.target.samefile(self.config))
        with self.assertRaises(ValueError):
            stage(self.source, self.project)
        self.assertEqual(self.config.read_bytes(), original)

    def reject(self):
        for function, args in [(classify, (self.source,)), (stage, (self.source, self.project))]:
            with self.assertRaises(ValueError) as caught:
                function(*args)
            self.assertNotIn("synthetic", str(caught.exception))
        self.assertFalse(self.target.exists())

    def test_invalid_json_or_ambiguous_clients(self):
        fixture = synthetic_config()
        debug = fixture["client"][1]
        for raw in (b"", b"synthetic", b"\xff", b"null", b'{"client":[]}', b'{"client":[{}]}',
                    b'{"client":"synthetic"}', b'{"client":[{"client_info":true}]}',
                    json.dumps(fixture).replace('"client":', '"client": [], "client":').encode(),
                    json.dumps(fixture).replace('"package_name":', '"package_name":"synthetic","package_name":').encode(),
                    json.dumps(dict(fixture, client=[debug, debug])).encode(),
                    json.dumps(dict(fixture, client=[dict(debug, api_key=[])])).encode(),
                    json.dumps(dict(fixture, client=[dict(debug, api_key=debug["api_key"] * 2)])).encode(),
                    json.dumps(dict(fixture, project_info={})).encode()):
            self.config.write_bytes(raw)
            self.reject()

    def test_source_links_and_variant_override(self):
        other = self.source / "synthetic"
        self.config.symlink_to(other)
        self.reject()
        other.write_text(json.dumps(synthetic_config()))
        self.reject()
        self.config.unlink()
        os.link(other, self.config)
        self.reject()
        other.unlink()
        for variant in ("", "main", "debug", "Debug"):
            for path in (self.config, self.target):
                override = path.parent / "src" / variant / "google-services.json"
                override.parent.mkdir(parents=True, exist_ok=True)
                override.write_bytes(self.config.read_bytes())
                if path == self.config:
                    self.reject()
                else:
                    with self.assertRaises(ValueError):
                        stage(self.source, self.project)
                    self.assertFalse(self.target.exists())
                override.unlink()

    def test_no_destination_overwrite_or_alias(self):
        self.config.write_text(json.dumps(synthetic_config()))
        with self.assertRaises(ValueError):
            stage(self.source, self.source)
        for path in (self.target, self.project / "google-services.json"):
            path.write_text("existing")
            with self.assertRaises(ValueError):
                stage(self.source, self.project)
            self.assertEqual(path.read_text(), "existing")
            path.unlink()
        self.target.symlink_to(self.source / "missing")
        with self.assertRaises(ValueError):
            stage(self.source, self.project)
        self.assertFalse((self.source / "missing").exists())
        self.target.unlink()
        overlay = self.target.parent / "src"
        overlay.symlink_to(self.source)
        with self.assertRaises(ValueError):
            stage(self.source, self.project)
        self.assertFalse(self.target.exists())
        overlay.unlink()
        self.target.parent.rmdir()
        self.target.parent.symlink_to(self.source)
        with self.assertRaises(ValueError):
            stage(self.source, self.project)
        self.assertFalse((self.source / "google-services.json").exists())
