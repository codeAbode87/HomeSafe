"""Synthetic merge checkouts for the Android string verifier. No SDK required."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from . import tandoor_device_strings as strings
else:
    import tandoor_device_strings as strings


PATHS = ("androidApp/src/main/res/values/strings.xml", "androidApp/src/main/res/values-es/strings.xml",
         "androidApp/src/debug/res/values/strings.xml", "shared/src/androidMain/res/values/strings.xml",
         "shared/src/androidMain/res/values-es/strings.xml")


class DeviceStrings(unittest.TestCase):
    def git(self, *args):
        return subprocess.check_output(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
             "-c", "commit.gpgsign=false", *args], cwd=self.root, text=True).strip()

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "fixture")
        self.sha = self.git("rev-parse", "HEAD")

    def write(self, name, data=b"private"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.git("init", "-q", "--object-format=sha1")
        self.write(".gitignore", b"androidApp/build/\nignored.xml\n")
        self.files = {name: f"private {i}".encode() for i, name in enumerate(PATHS)}
        for name, data in self.files.items():
            self.write(name, data)
        self.colors = self.write("androidApp/src/main/res/values/colors.xml", b"<resources><color/></resources>")
        self.write("androidApp/src/main/res/values/themes.xml", b"<resources><style><item/></style></resources>")
        self.write("androidApp/src/preview/res/values/strings.xml")
        self.apk = self.write(strings.icons.APK)
        self.script = self.root / "scripts/ci/tandoor_device_strings.py"
        self.script.parent.mkdir(parents=True)
        shutil.copyfile(strings.__file__, self.script)
        shutil.copyfile(strings.icons.__file__, self.script.with_name("tandoor_device_icons.py"))
        self.linker = self.script.with_name("tandoor_string_link.py")
        self.linker.write_text(f"""def verify(apk, files):
    assert apk.read_bytes() == b"private"
    assert files == {self.files!r}
    return 123
""")
        self.commit()

    def cli(self):
        return subprocess.run([sys.executable, "-I", "-B", str(self.script)], cwd=self.root,
                              env=dict(os.environ, GITHUB_SHA=self.sha), text=True, capture_output=True)

    def reject(self):
        with self.assertRaises((OSError, ValueError)):
            strings.sources(self.root, self.sha)

    def test_only_five_paths_and_private_cli(self):
        self.assertEqual(strings.sources(self.root, self.sha), self.files)
        for name in PATHS:
            self.assertIsNotNone(strings.STRING.fullmatch(name.encode()))
        for name in ("androidApp/src/debug/res/values-es/strings.xml", "androidApp/src/main/res/values/colors.xml",
                     "androidApp/src/preview/res/values/strings.xml", "shared/src/androidMain/res/values/stringsXxml",
                     "shared/src/androidMain/res/values-night/strings.xml"):
            self.assertIsNone(strings.STRING.fullmatch(name.encode()))
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"files": 5, "linked": 123})
        self.assertFalse(result.stderr)
        for action in ("return True", "return 0", "raise ValueError('private')"):
            self.linker.write_text("def verify(apk, files): " + action + "\n")
            result = self.cli()
            self.assertEqual(result.returncode, 1)
            self.assertFalse(result.stdout)
            self.assertEqual(result.stderr, "Invalid or mismatched HomeSafe debug strings\n")

    def test_head_index_hidden_flags_and_worktree(self):
        for sha in ("HEAD", self.sha[:8], "0" * 40):
            with self.assertRaises(ValueError):
                strings.sources(self.root, sha)
        for flag in ("assume-unchanged", "skip-worktree"):
            self.git("update-index", "--" + flag, PATHS[0])
            self.reject()
            self.git("update-index", "--no-" + flag, PATHS[0])
        path = self.write(PATHS[0])
        self.reject()
        self.git("add", PATHS[0])
        path.write_bytes(self.files[PATHS[0]])
        self.reject()

    def test_ignored_alternate_and_committed_overlay(self):
        for name in ("androidApp/src/main/res/values/ignored.xml", "androidApp/src/debug/res/values-es/strings.xml",
                     "shared/src/androidMain/res/values-night/strings.xml", "shared/src/androidDebug/res/values/strings.xml"):
            path = self.write(name)
            self.reject()
            path.unlink()
            if not any(path.parent.iterdir()):
                path.parent.rmdir()
        self.colors.write_bytes(b'<resources><item type="string">private</item></resources>')
        self.commit()
        self.reject()

    def test_links_missing_files_and_limits(self):
        with patch.object(strings.icons, "MAX_FILE", 1):
            self.reject()
        path = self.root / PATHS[-1]
        saved = path.rename(self.root / "saved")
        path.symlink_to(saved)
        self.reject()
        path.unlink()
        path.hardlink_to(saved)
        self.reject()
        path.unlink()
        saved.rename(path)
        moved = path.parent.rename(self.root / "moved")
        path.parent.symlink_to(moved, target_is_directory=True)
        self.reject()
        path.parent.unlink()
        moved.rename(path.parent)
        path.unlink()
        self.commit()
        self.reject()

    def test_missing_empty_or_redirected_apk(self):
        moved = self.apk.rename(self.root / "moved")
        self.assertEqual(self.cli().returncode, 1)
        self.apk.symlink_to(moved)
        self.assertEqual(self.cli().returncode, 1)
        self.apk.unlink()
        self.apk.touch()
        self.assertEqual(self.cli().returncode, 1)
