"""Offline checks against a real temporary Git history and synthetic APKs."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

if __package__:
    from . import tandoor_device_resources as verifier
else:
    import tandoor_device_resources as verifier


class DeviceResourcesTests(unittest.TestCase):
    def git(self, *args):
        return subprocess.check_output(
            ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
             "-c", "commit.gpgsign=false", *args], cwd=self.root).decode().strip()

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "fixture")
        self.sha = self.git("rev-parse", "HEAD")

    def write(self, name, data):
        path = self.source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.source = self.root / verifier.SOURCE
        self.apk = self.root / verifier.APK
        self.apk.parent.mkdir(parents=True)
        self.git("init", "-q")
        (self.root / ".gitignore").write_text("androidApp/build/\n*.ignored\n")
        self.raw = self.write("files/car/model.car", b"private payload")
        self.write("drawable/icon.xml", b"<vector/>")
        self.write("font/title.ttf", b"font")
        self.write("values/strings.xml", b'<resources><string name="hello">Hello</string></resources>')
        self.write("values-es/strings.xml", b'<resources><string name="hello">Hola</string></resources>')
        self.commit()
        self.entries = {
            "files/car/model.car": b"private payload", "drawable/icon.xml": b"<vector/>",
            "font/title.ttf": b"font", "values/strings.commonMain.cvr": b"version:0\nstring|hello|SGVsbG8=\n",
            "values-es/strings.commonMain.cvr": b"version:0\nstring|hello|SG9sYQ==\n",
        }
        self.package()

    def package(self, entries=None, extra=()):
        with ZipFile(self.apk, "w", compression=ZIP_DEFLATED) as archive:
            archive.writestr("classes.dex", b"unrelated")
            for name, data in (self.entries if entries is None else entries).items():
                archive.writestr(verifier.PREFIX + name, data)
            for name, data in extra:
                archive.writestr(name, data)

    def cli(self, sha):
        return subprocess.run([sys.executable, "-I", "-B", str(Path(verifier.__file__).resolve())],
                              cwd=self.root, env={**os.environ, "GITHUB_SHA": sha},
                              capture_output=True, text=True)

    def rejected(self):
        with self.assertRaises((ValueError, OSError)):
            verifier.verify(self.root, self.sha)

    def test_cli_counts_only_and_wrong_head(self):
        result = self.cli(self.sha)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"resources": 5, "converted": 2})
        self.assertEqual(result.stderr, "")
        for sha in ("HEAD", "0" * 40, self.sha[:7]):
            self.assertEqual(self.cli(sha).returncode, 1)

    def test_missing_extra_and_changed_bytes(self):
        for key in self.entries:
            with self.subTest(key=key):
                self.package({k: v for k, v in self.entries.items() if k != key})
                self.rejected()
                self.package({**self.entries, key: b"X" + self.entries[key][1:]})
                self.rejected()
        self.package({**self.entries, "files/private.txt": b"extra"})
        self.rejected()

    def test_malformed_xml_and_redaction(self):
        self.write("values-es/strings.xml", b"<resources>private payload")
        self.commit()
        result = self.cli(self.sha)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "Invalid or mismatched HomeSafe Compose resources\n")

    def test_archive_aliases_duplicates_and_symlinks(self):
        with self.assertWarns(UserWarning):
            self.package(extra=[("classes.dex", b"other")])
        self.rejected()
        with self.assertWarns(UserWarning):
            self.package(extra=[(verifier.PREFIX + "font/title.ttf", b"font")])
        self.rejected()
        self.package({**self.entries, "files/../font/title.ttf": b"font"})
        self.rejected()
        link = ZipInfo(verifier.PREFIX + "font/title.ttf")
        link.external_attr = 0o120777 << 16
        self.package({k: v for k, v in self.entries.items() if k != "font/title.ttf"}, [(link, b"font")])
        self.rejected()
        self.package()
        actual = self.apk.rename(self.root / "copy.apk")
        self.apk.symlink_to(actual)
        self.rejected()

    def test_drift_despite_matching_package_or_reverted_index_contents(self):
        self.raw.write_bytes(b"changed")
        self.package({**self.entries, "files/car/model.car": b"changed"})
        self.rejected()
        self.git("add", ".")
        self.raw.write_bytes(b"private payload")
        self.package()
        self.rejected()

    def test_untracked_ignored_and_redirected_inputs(self):
        for key in ("files/extra.txt", "files/private.ignored"):
            extra = self.write(key, b"new")
            self.rejected()
            extra.unlink()
        moved = self.raw.parent.rename(self.root / "moved")
        self.raw.parent.symlink_to(moved, target_is_directory=True)
        self.rejected()

    def test_tracked_redirect(self):
        self.raw.unlink()
        self.raw.symlink_to(self.source / "font/title.ttf")
        self.commit()
        self.rejected()

    def test_unknown_layout_and_empty_inventory(self):
        self.write("values-fr/strings.xml", b"<resources/>")
        self.commit()
        self.rejected()
        self.git("rm", "-qr", str(verifier.SOURCE))
        self.commit()
        self.package({})
        self.rejected()

    def test_size_limits(self):
        for limit in ("MAX_FILE", "MAX_TOTAL"):
            with patch.object(verifier, limit, 1):
                self.rejected()
