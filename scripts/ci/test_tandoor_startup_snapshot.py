import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock

from scripts.ci import tandoor_startup_snapshot as snapshot


LOCK = b"[import]\nbenchmarkRelease\n" + b"1" * 32 + b"\n\n[import scope]\nandroid\n\n"
FIXTURE = {"TEST_USERNAME": "fixture-only", "TEST_SERVER_URL": "http://localhost"}
FILES = {"tandoor.xdl": b"root", "androidApp/tandoor.xdl": b'"/META-INF/INDEX.LIST"',
         "features/home/tandoor.xdl": b"home", "tandoor.lock": LOCK}


def commit(root):
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.name=fixture", "-c", "user.email=test@example.org",
                    "commit", "--no-gpg-sign", "-qm", "model"], cwd=root, check=True)


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.source, self.target = root / "source", root / "target"
        subprocess.run(["git", "init", "-q", str(self.source)], check=True)
        for name in FILES:
            path = self.source / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(b"debug")
        commit(self.source)
        subprocess.run(["git", "clone", "-q", str(self.source), str(self.target)], check=True)
        for name, data in FILES.items():
            (self.target / name).unlink()
            (self.source / name).write_bytes(data)
        (self.source / ".tandoor").mkdir()
        for name in (".tandoor/gradle.json", "local.properties", "local.credentials.properties"):
            (self.source / name).write_bytes(b"never-copy")
        self.saved = snapshot.capture(self.source, LOCK, FIXTURE)
        self.driver = Mock()
        self.driver.local_fields.return_value = FIXTURE

    def restore(self):
        return snapshot.restore(self.target, self.saved, FIXTURE, self.driver)

    def test_only_model_and_lock_reused(self):
        self.assertNotIn("never-copy", repr(self.saved))
        self.assertNotIn("fixture-only", repr(self.saved))
        (self.source / "tandoor.xdl").write_bytes(b"changed later")
        self.assertEqual(self.restore(), LOCK)
        self.driver.local_fields.assert_called_once_with(self.target, FIXTURE)
        for name, data in FILES.items():
            self.assertEqual((self.target / name).read_bytes(), data)
        self.assertFalse((self.target / ".tandoor").exists())
        self.assertFalse((self.target / "local.credentials.properties").exists())
        self.assertEqual((self.target / "local.properties").read_text(),
                         "TEST_USERNAME=fixture-only\nTEST_SERVER_URL=http://localhost\n")
        with self.assertRaises(ValueError):
            self.restore()

    def test_strict_lock(self):
        for lock in (LOCK.replace(b"benchmarkRelease", b"debug"), LOCK.replace(b"android", b"all"),
                     LOCK + b"[gaps]\n", LOCK + LOCK, LOCK.replace(b"1", b"!"), LOCK + b"/tmp/old"):
            (self.source / "tandoor.lock").write_bytes(lock)
            with self.assertRaises(ValueError):
                snapshot.capture(self.source, lock, FIXTURE)
        with self.assertRaises(ValueError):
            snapshot.capture(self.source, LOCK, FIXTURE)
        (self.source / "tandoor.lock").write_bytes(LOCK)
        (self.source / ".tandoor/import-pending").touch()
        with self.assertRaises(ValueError):
            snapshot.capture(self.source, LOCK, FIXTURE)

    def test_source_drift_or_redirect(self):
        extra = self.source / "features/tandoor.xdl"
        extra.write_text("extra")
        with self.assertRaises(ValueError):
            snapshot.capture(self.source, LOCK, FIXTURE)
        extra.unlink()
        path = self.source / "androidApp/tandoor.xdl"
        for data in (b'path "/private/tmp/project"', b'"C:\\temp"', b'"file:///foo"', b'"/META-INF/other"'):
            path.write_bytes(data)
            with self.assertRaises(ValueError):
                snapshot.capture(self.source, LOCK, FIXTURE)
        path.unlink()
        path.symlink_to(self.source / "tandoor.xdl")
        with self.assertRaises(ValueError):
            snapshot.capture(self.source, LOCK, FIXTURE)

    def test_import_keeps_tracked_metro_reference(self):
        # The importer writes Metro's version as a literal. Only a module whose tracked file names the
        # catalog, and only the catalog's own version, goes back to the reference.
        reference = b"kmpLibrary {\n  metro { version :libs.versions.metro }\n}\n"
        literal = reference.replace(b":libs.versions.metro", b'"1.6.1"')
        path = self.source / "features/home/tandoor.xdl"
        catalog = self.source / "gradle/libs.versions.toml"
        catalog.parent.mkdir()
        catalog.write_text('[versions]\nmetro = "1.6.1"\n')
        other = literal.replace(b"1.6.1", b"1.6.0")
        for tracked, found, expected in ((reference, literal, reference), (literal, literal, literal),
                                         (reference, other, other)):
            with self.subTest(tracked=tracked, found=found):
                path.write_bytes(tracked)
                commit(self.source)
                path.write_bytes(found)
                saved = snapshot.imported(self.source, LOCK, FIXTURE)
                self.assertEqual(dict(saved.files)["features/home/tandoor.xdl"], expected)
                self.assertEqual(path.read_bytes(), expected)
        path.write_bytes(literal)
        catalog.write_text("[versions]\n")
        with self.assertRaises(ValueError):
            snapshot.imported(self.source, LOCK, FIXTURE)

    def test_no_overwrite(self):
        for name in ("tandoor.lock", "local.properties", "features/home/tandoor.xdl", ".tandoor"):
            path = self.target / name
            path.write_bytes(b"existing")
            with self.assertRaises(ValueError):
                self.restore()
            self.assertEqual(path.read_bytes(), b"existing")
            path.unlink()
            path.symlink_to(self.source / "missing")
            with self.assertRaises(ValueError):
                self.restore()
            self.assertTrue(path.is_symlink())
            path.unlink()
        self.driver.local_fields.assert_not_called()

    def test_reject_changed_fixture_or_location(self):
        with self.assertRaises(ValueError):
            snapshot.restore(self.target, self.saved, {"TEST_USERNAME": "other"}, self.driver)
        (self.target / "features/home").rmdir()
        (self.target / "features/home").symlink_to(self.source / "features/home")
        with self.assertRaises(ValueError):
            self.restore()
        (self.target / "features/home").unlink()
        (self.target / "features/home").mkdir()
        commit(self.target)
        with self.assertRaises(ValueError):
            self.restore()

    def test_interrupt_and_late_collision(self):
        self.driver.local_fields.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.restore()
        self.assertFalse(any(os.path.lexists(self.target / name) for name in FILES))

        def collide(root, fields):
            (root / "local.properties").write_bytes(b"other")
            return fields

        self.driver.local_fields.side_effect = collide
        with self.assertRaises(FileExistsError):
            self.restore()
        self.assertEqual((self.target / "local.properties").read_bytes(), b"other")
        self.assertFalse(any(os.path.lexists(self.target / name) for name in FILES))
