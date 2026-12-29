"""Regenerate using local Git and a synthetic importer without a JVM or SDK."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts.ci import regenerate_startup_model as command
from scripts.ci import tandoor_startup_overlay as overlay


LOCK = b"[import]\nbenchmarkRelease\n" + b"a" * 32 + b"\n\n[import scope]\nandroid\n"
FIXTURE = {"FIELD": "fixture-must-stay-private"}


def git(root, *args):
    return subprocess.check_output(["git", "-c", "user.name=test", "-c", "user.email=test@example.org",
                                    "-c", "commit.gpgSign=false", *args], cwd=root).decode().strip()


def commit(root):
    git(root, "init", "-q")
    git(root, "add", ".")
    git(root, "commit", "-qm", "clean")
    return git(root, "rev-parse", "HEAD")


class StartupRegeneration(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.source = self.root / "source"
        self.engine = self.root / "engine"
        self.dest = self.root / "result"
        binary = self.engine / "engine/target/release/tandoor"
        binary.parent.mkdir(parents=True)
        binary.touch(mode=0o700)
        self.pin = commit(self.engine)
        for name in (*overlay.OVERRIDES, overlay.LOCK):
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("tracked")
        self.head = commit(self.source)
        self.driver = Mock()
        self.driver.FIELDS = {"key": "FIELD"}
        self.driver.environment.side_effect = lambda root, settings: dict(settings, TANDOOR_STRICT_IMPORT="1")
        self.driver.checkout.side_effect = lambda src, dest, *_: git(src, "clone", "-q", str(src), str(dest))
        self.driver.prepare.return_value = FIXTURE
        self.driver.local_fields.return_value = FIXTURE
        self.driver.import_check.side_effect = self.strict
        config = overlay.model.configuration(self.source, os.environ, "HEAD")
        for item in (patch.object(overlay, "ENGINE_SHA", self.pin),
                     patch.object(overlay.model, "CONFIG_SHA256", config),
                     patch.object(command.startup, "load_driver", return_value=self.driver)):
            item.start()
            self.addCleanup(item.stop)

    def strict(self, project, env, fixture):
        self.assertNotIn("UNRELATED", env)
        self.assertEqual(fixture, FIXTURE)
        self.assertNotEqual(project, self.source)
        (project / "local.properties").write_text(FIXTURE["FIELD"])
        (project / "tandoor.lock").write_bytes(LOCK)
        for name in overlay.OVERRIDES:
            (project / name).write_text('defaultVariant "benchmarkRelease" benchmarkRelease: {}')
        return LOCK

    def generate(self):
        with patch.dict(os.environ, UNRELATED="private"):
            command.regenerate(self.source, self.engine, self.head, self.dest)

    def test_export_only_reviewable_files(self):
        self.generate()
        files = {p.relative_to(self.dest).as_posix(): p.read_bytes() for p in self.dest.rglob("*") if p.is_file()}
        self.assertEqual(set(files), command.OUTPUTS)
        self.assertEqual(files["tandoor.lock.snapshot"], LOCK)
        self.assertNotIn(FIXTURE["FIELD"].encode(), b"".join(files.values()))
        self.assertEqual(self.dest.stat().st_mode & 0o777, 0o700)
        self.assertEqual(git(self.source, "status", "--porcelain"), "")
        self.assertEqual(git(self.engine, "status", "--porcelain"), "")
        with self.assertRaises(command.startup.StageError):
            self.generate()

    def test_bad_pins_dirty_checkout_or_unsafe_path(self):
        with patch.object(overlay, "ENGINE_SHA", "0" * 40), self.assertRaises(command.startup.StageError):
            self.generate()
        with patch.object(self, "head", "0" * 40), self.assertRaises(command.startup.StageError):
            self.generate()
        for root in (self.engine, self.source):
            with patch.object(self, "dest", root / "new"), self.assertRaises(command.startup.StageError):
                self.generate()
            (root / "dirty").touch()
            with self.assertRaises(command.startup.StageError):
                self.generate()
            (root / "dirty").unlink()
        self.dest.symlink_to(self.root / "elsewhere")
        with self.assertRaises(command.startup.StageError):
            self.generate()
        self.driver.prepare.assert_not_called()

    def test_invalid_fixture_untrusted_outputs_and_interruption(self):
        self.driver.local_fields.return_value = {}
        with self.assertRaises(command.startup.StageError):
            self.generate()
        self.driver.local_fields.return_value = FIXTURE
        for extra in ({"../redirect": b"bad"}, {"manifest.json": FIXTURE["FIELD"].encode()}):
            files = dict.fromkeys(command.OUTPUTS, b"ok") | extra
            with patch.object(overlay, "encode", return_value=files), self.assertRaises(command.startup.StageError):
                self.generate()
        with patch.object(Path, "rename", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.generate()
        self.assertEqual(set(self.root.iterdir()), {self.source, self.engine})
