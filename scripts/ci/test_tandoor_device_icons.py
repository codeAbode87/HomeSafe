"""Synthetic Git checkouts for native debug icon routing and staging."""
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
    from . import tandoor_device_icons as icons
else:
    import tandoor_device_icons as icons


class DeviceIcons(unittest.TestCase):
    def git(self, *args):
        return subprocess.check_output(
            ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
             "-c", "commit.gpgsign=false", *args], cwd=self.root).decode().strip()

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "fixture")
        self.sha = self.git("rev-parse", "HEAD")

    def write(self, name, data=b"<vector/>"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.git("init", "-q")
        self.write(".gitignore", b"androidApp/build/\nprivate.xml\n")
        self.shadow = self.write(icons.MAIN + "/" + icons.BACKGROUND, b"main")
        self.background = self.write(icons.DEBUG + "/" + icons.BACKGROUND, b"debug")
        self.notification = self.write(icons.SHARED + "/drawable/ic_notification_car.xml")
        self.write(icons.MAIN + "/drawable/ic_launcher_foreground.xml")
        self.write(icons.MAIN + "/mipmap-anydpi/ic_launcher.xml", b"<adaptive-icon/>")
        self.write(icons.MAIN + "/values/strings.xml", b"<resources/>")
        self.apk = self.write(icons.APK, b"synthetic APK")
        self.script = self.root / "scripts/ci/tandoor_device_icons.py"
        self.script.parent.mkdir(parents=True)
        shutil.copyfile(icons.__file__, self.script)
        self.linker = self.script.with_name("tandoor_icon_link.py")
        self.linker.write_text("""
def verify(apk, files):
    assert apk.read_bytes() == b"synthetic APK"
    assert files == {"drawable/ic_launcher_background.xml": b"debug",
                     "drawable/ic_launcher_foreground.xml": b"<vector/>",
                     "drawable/ic_notification_car.xml": b"<vector/>",
                     "mipmap-anydpi/ic_launcher.xml": b"<adaptive-icon/>"}
    return len(files) + 1
""")
        self.commit()

    def cli(self, sha=None):
        return subprocess.run([sys.executable, "-I", "-B", str(self.script)], cwd=self.root,
                              env={**os.environ, "GITHUB_SHA": self.sha if sha is None else sha},
                              capture_output=True, text=True)

    def reject(self):
        with self.assertRaises((ValueError, OSError)):
            icons.sources(self.root, self.sha)

    def test_only_visible_edits_of_supported_types(self):
        for name in ("androidApp/src/main/res/drawable/ic_launcher_foreground.xml",
                     "androidApp/src/main/res/drawable/ic_launcher_arcade_background.xml",
                     "androidApp/src/main/res/mipmap-anydpi/ic_launcher_round.xml",
                     "androidApp/src/debug/res/drawable/ic_launcher_background.xml",
                     "shared/src/androidMain/res/drawable/ic_shortcut_atlas.xml",
                     "shared/src/androidMain/res/drawable/ic_notification_weather_mix.xml"):
            self.assertIsNotNone(icons.ICON.fullmatch(name.encode()))
        for name in ("androidApp/src/main/res/drawable/ic_launcher_background.xml",
                     "androidApp/src/debug/res/drawable/ic_launcher_foreground.xml",
                     "androidApp/src/preview/res/drawable/ic_launcher_background.xml",
                     "shared/src/androidMain/res/drawable-night/ic_notification_car.xml",
                     "shared/src/androidMain/res/drawable/ic_notification_car.png"):
            self.assertIsNone(icons.ICON.fullmatch(name.encode()))

    def test_cli_checks_effective_files_and_redacts_link_failures(self):
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"icons": 4, "linked": 5})
        self.assertFalse(result.stderr)
        for outcome in ("return 3", "raise ValueError('private payload')"):
            self.linker.write_text("def verify(apk, files): " + outcome + "\n")
            result = self.cli()
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stdout, "")
            self.assertEqual(result.stderr, "Invalid or mismatched HomeSafe debug icons\n")

    def test_wrong_head_and_hidden_index(self):
        for sha in ("HEAD", "0" * 40, self.sha[:8]):
            self.assertEqual(self.cli(sha).returncode, 1)
        for flag in ("assume-unchanged", "skip-worktree"):
            self.git("update-index", "--" + flag, str(self.notification))
            self.reject()
            self.git("update-index", "--no-" + flag, str(self.notification))
        self.shadow.write_bytes(b"edit")
        self.reject()
        self.git("add", ".")
        self.shadow.write_bytes(b"main")
        self.reject()

    def test_untracked_ignored_and_alternate_configuration(self):
        for name in ("drawable/private.xml", "drawable/ic_launcher_new_foreground.xml",
                     "drawable-night/ic_launcher_foreground.xml", "mipmap/ic_launcher.xml"):
            path = self.write(icons.MAIN + "/" + name)
            self.reject()
            path.unlink()
            if not any(path.parent.iterdir()):
                path.parent.rmdir()
        self.write(icons.DEBUG + "/drawable/ic_launcher_foreground.xml")
        self.commit()
        self.reject()

    def test_both_background_inputs_required(self):
        self.background.unlink()
        self.commit()
        self.reject()
        self.background.write_bytes(b"debug")
        self.shadow.unlink()
        self.commit()
        self.reject()

    def test_redirected_file_folder_and_apk(self):
        target = self.notification.rename(self.root / "other")
        self.notification.symlink_to(target)
        self.reject()
        self.notification.unlink()
        target.rename(self.notification)
        folder = self.notification.parent
        moved = folder.rename(self.root / "moved")
        folder.symlink_to(moved, target_is_directory=True)
        self.reject()
        folder.unlink()
        moved.rename(folder)
        other = self.apk.rename(self.root / "redirect")
        self.apk.symlink_to(other)
        self.assertEqual(self.cli().returncode, 1)

    def test_bounded_files_and_empty_apk(self):
        for limit in ("MAX_FILE", "MAX_TOTAL"):
            with patch.object(icons, limit, 1):
                self.reject()
        self.apk.write_bytes(b"")
        self.assertEqual(self.cli().returncode, 1)
