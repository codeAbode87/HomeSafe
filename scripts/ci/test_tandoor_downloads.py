import hashlib
from pathlib import Path
import tempfile
import unittest

from scripts.ci.tandoor_downloads import restore


class Downloads(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.files = self.root / "files"
        self.lock = self.root / "tandoor.lock"
        self.digest = hashlib.sha256(b"ok").hexdigest()
        self.lock.write_text(f"library g:a:1 a.jar {self.digest} mavenCentral\n")
        self.jar = self.files / self.digest / "a.jar"

    def test_cold_and_corrupt(self):
        self.assertEqual(restore(self.lock, self.files), 0)
        self.jar.parent.mkdir(parents=True)
        self.jar.write_bytes(b"wrong")
        self.assertEqual(restore(self.lock, self.files), 0)
        self.assertFalse(self.jar.exists())

    def test_only_locked_download_survives(self):
        self.jar.parent.mkdir(parents=True)
        self.jar.write_bytes(b"ok")
        self.jar.with_name("old.jar").write_bytes(b"ok")
        self.assertEqual(restore(self.lock, self.files), 1)
        self.assertEqual(self.jar.read_bytes(), b"ok")
        self.assertFalse(self.jar.with_name("old.jar").exists())

    def test_redirected_file_and_directory(self):
        outside = self.root / "a.jar"
        outside.write_bytes(b"ok")
        self.jar.parent.mkdir(parents=True)
        self.jar.symlink_to(outside)
        self.assertEqual(restore(self.lock, self.files), 0)
        self.files.mkdir()
        self.jar.parent.symlink_to(self.root)
        self.assertEqual(restore(self.lock, self.files), 0)
        self.assertEqual(outside.read_bytes(), b"ok")

    def test_bad_lock_path(self):
        self.files.mkdir()
        self.lock.write_text(f"library g:a:1 ../a.jar {self.digest} mavenCentral\n")
        with self.assertRaises(ValueError):
            restore(self.lock, self.files)
