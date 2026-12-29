import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_services_locked as locked
from scripts.ci.tandoor_debug_services import synthetic_config
from scripts.ci.tandoor_services_overlay import derive


ROOT = Path(__file__).resolve().parents[2]
CONFIG = Path("androidApp/google-services.json")


class LockedServicesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        names = subprocess.check_output(
            ["git", "ls-files", "-z", "--", "*.xdl", "tandoor.lock", "*/tandoor.lock"], cwd=ROOT
        ).decode().split("\0")
        cls.model = {name: (ROOT / name).read_bytes() for name in names if name}

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.source = self.copy_model("source")

    def copy_model(self, name):
        project = self.root / name
        for file, data in self.model.items():
            path = project / file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        return project

    def snapshot(self, project):
        return {name: (project / name).read_bytes() for name in self.model}

    def test_tracked_model_all_modes(self):
        config = synthetic_config()
        release_only = dict(config, client=config["client"][:1])
        for mode, data in (("absent", None), ("unmatched", release_only), ("debug", config)):
            with self.subTest(mode=mode):
                project = self.copy_model(mode)
                if data:
                    (self.source / CONFIG).write_text(json.dumps(data))
                self.assertEqual(mode, locked.stage_locked(self.source, project))
                self.assertEqual(self.snapshot(self.source), self.model)
                if data:
                    self.assertEqual((self.source / CONFIG).read_text(), json.dumps(data))
                else:
                    self.assertFalse((self.source / CONFIG).exists())
                if mode == "debug":
                    self.assertEqual((project / CONFIG).read_bytes(), (self.source / CONFIG).read_bytes())
                    self.assertEqual(derive(self.source, project), json.loads(locked.OVERLAY.read_bytes()))
                else:
                    self.assertFalse((project / CONFIG).exists())
                    self.assertEqual(self.snapshot(project), self.model)

    def test_stale_project_discards_config_and_preserves_model(self):
        project = self.copy_model("changed")
        (self.source / CONFIG).write_text(json.dumps(synthetic_config()))
        (project / "tandoor.xdl").write_bytes(self.model["tandoor.xdl"] + b"\n")
        before = self.snapshot(project)
        with self.assertRaises(ValueError):
            locked.stage_locked(self.source, project)
        self.assertFalse((project / CONFIG).exists())
        self.assertEqual(self.snapshot(project), before)

    def test_invalid_overlays_do_not_leave_config_or_patch_files(self):
        (self.source / CONFIG).write_text(json.dumps(synthetic_config()))
        raw = locked.OVERLAY.read_bytes()
        path = self.root / "overlay.json"
        stale = dict(json.loads(raw), imported_sha256="0" * 64)
        with patch.object(locked, "OVERLAY", path):
            for index, data in enumerate((b"{", b"{}\n", raw.replace(b"{", b'{"line":0,'),
                                          (json.dumps(stale, indent=2, sort_keys=True) + "\n").encode())):
                path.write_bytes(data)
                project = self.copy_model(str(index))
                with self.assertRaises(ValueError):
                    locked.stage_locked(self.source, project)
                self.assertFalse((project / CONFIG).exists())
                self.assertEqual(self.snapshot(project), self.model)
