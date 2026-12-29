"""Exercise the startup model selector against real Git tree records."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_startup_model as model

SOURCE = "app/src/commonMain/kotlin/com/example/Example.kt"


class ModelReuse(unittest.TestCase):
    def test_reviewed_configuration_pin(self):
        source = Path(__file__).resolve().parents[2]
        reviewed = "7af8e4a486cd478fb243fb4f2d90ba1737a46e24"
        if subprocess.run(["git", "cat-file", "-e", reviewed], cwd=source, stderr=subprocess.DEVNULL).returncode:
            self.skipTest("Reviewed revision unavailable in this checkout")
        self.assertEqual(model.configuration(source, os.environ, reviewed), model.CONFIG_SHA256)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.env = dict(PATH=os.environ["PATH"], HOME=temp.name, GIT_CONFIG_NOSYSTEM="1")
        self.git("init", "-q")
        self.write("build.gradle.kts")
        self.write(SOURCE)

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, env=self.env).decode().strip()

    def write(self, path, data="before"):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(data)

    def commit(self):
        self.git("add", "-A")
        self.git("-c", "user.name=test", "-c", "user.email=test@example.org", "commit", "--allow-empty", "-qm", "test")
        return self.git("rev-parse", "HEAD")

    def reuse(self, base, head, pin=None):
        pin = pin or model.configuration(self.root, self.env, base)
        with patch.object(model, "CONFIG_SHA256", pin):
            return model.eligible(self.root, self.env, base, head)

    def test_existing_product_sources(self):
        paths = [SOURCE, "androidApp/src/main/kotlin/Main.kt",
                 "features/finance/src/androidMain/kotlin/Account.android.kt",
                 "shared/src/commonMain/kotlin/Content.kt"]
        for path in paths:
            self.write(path)
        base = self.commit()
        for path in paths:
            self.write(path, "after")
        self.assertTrue(self.reuse(base, self.commit()))

    def test_any_other_edit_requires_two_imports(self):
        for path in ("buildSrc/src/main/kotlin/Plugin.kt", "app/src/commonTest/kotlin/Test.kt",
                     "androidApp/src/androidTest/kotlin/Test.kt", "fake-frigate/src/main/kotlin/App.kt",
                     "features/unknown/src/commonMain/kotlin/App.kt", "app/src/desktopMain/kotlin/App.kt",
                     "app/src/commonMain/kotlin/Line\nBreak.kt", "app/src/commonMain/kotlin/Script.kts",
                     "build.gradle.kts", "README.md"):
            with self.subTest(path=path):
                self.write(path)
                self.write(SOURCE)
                base = self.commit()
                self.write(SOURCE, "after")
                self.write(path, "after")
                self.assertFalse(self.reuse(base, self.commit()))

    def test_tree_shape_and_mode_changes(self):
        base = self.commit()
        path = self.root / SOURCE
        path.rename(path.with_name("Other.kt"))
        renamed = self.commit()
        self.assertFalse(self.reuse(base, renamed))
        self.write(SOURCE)
        added = self.commit()
        self.assertFalse(self.reuse(renamed, added))
        self.assertFalse(self.reuse(added, renamed))
        path.chmod(0o755)
        executable = self.commit()
        self.assertFalse(self.reuse(added, executable))
        path.unlink()
        path.symlink_to("Other.kt")
        linked = self.commit()
        self.assertFalse(self.reuse(added, linked))
        path.unlink()
        path.symlink_to("Another.kt")
        self.assertFalse(self.reuse(linked, self.commit()))

    def test_prior_configuration_changes_invalidate_review(self):
        for name in ("app/build.gradle.kts", "settings.gradle", "gradle.properties", "gradlew",
                     "gradle/wrapper/gradle-wrapper.jar", "gradle/libs.versions.toml",
                     "build-logic/src/main/kotlin/Convention.kt", "buildSrc/src/main/java/Build.java"):
            with self.subTest(name=name):
                pin = model.configuration(self.root, self.env, self.commit())
                self.write(name, "read source")
                base = self.commit()
                self.write(SOURCE, name)
                self.assertFalse(self.reuse(base, self.commit(), pin))

    def test_no_change_missing_history_or_uncertain_diff(self):
        base = self.commit()
        head = self.commit()
        self.assertFalse(self.reuse(base, base))
        self.assertFalse(self.reuse(base, head))
        self.assertFalse(self.reuse(base, "a" * 40))
        self.assertFalse(self.reuse(base, "HEAD"))
        with patch.object(model, "_git", side_effect=subprocess.TimeoutExpired("git", 30)):
            self.assertFalse(model.eligible(self.root, self.env, base, head))
        with patch.object(model, "_git", return_value=b"malformed\0"):
            self.assertFalse(model.eligible(self.root, self.env, base, head))
