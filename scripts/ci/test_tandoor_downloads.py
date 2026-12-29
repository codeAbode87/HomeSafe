import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.ci.tandoor_downloads import restore, seed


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


class Seed(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.files = self.root / "cache/files"
        self.dest = self.root / "store/files"
        self.dest.parent.mkdir(mode=0o700)
        self.lock = self.root / "tandoor.lock"
        self.digest = hashlib.sha256(b"ok").hexdigest()
        self.line = f"library g:a:1 a.jar {self.digest} mavenCentral\n"
        self.lock.write_text(self.line)
        self.jar = self.files / self.digest / "a.jar"
        self.jar.parent.mkdir(parents=True)
        self.jar.write_bytes(b"ok")

    def test_only_valid_locked_files_copied_once_without_mutating_source(self):
        bad = self.jar.with_name("bad.jar")
        bad.write_bytes(b"bad")
        self.jar.with_name("unlocked.jar").write_bytes(b"ok")
        self.lock.write_text(self.line * 2 + self.line.replace("a.jar", "bad.jar")
                             + self.line.replace("a.jar", "missing.jar"))
        self.assertEqual(seed(self.lock, self.files, self.dest), 1)
        copy = self.dest / self.digest / "a.jar"
        self.assertEqual(copy.read_bytes(), b"ok")
        self.assertFalse(copy.samefile(self.jar))
        self.assertEqual(self.dest.stat().st_mode & 0o777, 0o700)
        self.assertEqual(list(copy.parent.iterdir()), [copy])
        self.assertEqual(bad.read_bytes(), b"bad")
        copy.write_bytes(b"other")
        self.assertEqual(self.jar.read_bytes(), b"ok")

    def test_absent_cache_and_stale_destination(self):
        self.assertEqual(seed(self.lock, self.root / "cold", self.dest), 0)
        self.assertFalse(self.dest.exists())
        self.dest.mkdir()
        with self.assertRaises(ValueError):
            seed(self.lock, self.files, self.dest)

    def test_links_never_seed_even_with_matching_bytes(self):
        alias = self.root / "alias"
        alias.symlink_to(self.files.parent)
        with self.assertRaises(ValueError):
            seed(self.lock, alias / "files", self.dest)
        outside = self.root / "a.jar"
        outside.hardlink_to(self.jar)
        self.assertEqual(seed(self.lock, self.files, self.dest), 0)
        self.jar.unlink()
        self.jar.symlink_to(outside)
        self.assertEqual(seed(self.lock, self.files, self.dest), 0)
        self.jar.unlink()
        self.jar.parent.rmdir()
        self.jar.parent.symlink_to(self.root)
        self.assertEqual(seed(self.lock, self.files, self.dest), 0)
        self.assertFalse(self.dest.exists())

    def test_traversal_or_redirected_destination_rejected(self):
        self.dest.symlink_to(self.root / "missing")
        with self.assertRaises(ValueError):
            seed(self.lock, self.files, self.dest)
        self.dest.unlink()
        for name in ("../escape", ".", "..", "/tmp/escape"):
            self.lock.write_text(self.line + self.line.replace("a.jar", name))
            with self.assertRaises(ValueError):
                seed(self.lock, self.files, self.dest)
            self.assertFalse(self.dest.exists())

    def test_corrupt_or_interrupted_copy_cannot_publish(self):
        def corrupt(src, dst, length):
            self.assertGreater(length, 0)
            dst.write(b"partial")

        with patch("shutil.copyfileobj", side_effect=corrupt):
            self.assertEqual(seed(self.lock, self.files, self.dest), 0)
        with patch("shutil.copyfileobj", side_effect=FileNotFoundError):
            with self.assertRaises(FileNotFoundError):
                seed(self.lock, self.files, self.dest)
        self.assertEqual(list(self.dest.parent.iterdir()), [])
        self.assertEqual(self.jar.read_bytes(), b"ok")
