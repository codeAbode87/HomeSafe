"""Exercise the credential-free release import without invoking Gradle."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from scripts.ci.tandoor_release_import import check_import


class ReleaseImportTest(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.work = Path(scratch.name)
        self.app = self.work / "source"
        self.project = self.work / "project"
        self.public = self.project / "androidApp/debug-signing.ks"
        self.store = self.work / "upload.jks"
        self.lock = self.project / "tandoor.lock"
        self.env = {"TANDOOR_STRICT_IMPORT": "1"}
        self.driver = SimpleNamespace(sanitized_env=Mock(return_value=self.env), checkout=Mock(),
                                      tandoor=Mock(side_effect=self.stage))
        self.public.parent.mkdir(parents=True)
        (self.project / "gradle.properties").write_text("appVersionBase=2.3\n")
        self.public.write_bytes(b"public fixture")
        self.config = "release"
        self.pending = self.change_lock = False
        self.scope = b"[import scope]\nandroid\n"

    def stage(self, project, env, operation, *args):
        if operation == "import":
            (project / "tandoor.xdl").touch()
            self.lock.write_bytes(self.scope)
            state = project / ".tandoor"
            state.mkdir()
            if self.pending:
                (state / "import-pending").touch()
            app = {"path": ":androidApp", "variant": "release",
                   "android": {"keys": {"release": str(self.store)},
                               "buildTypes": [{"name": "release", "signing": self.config}]},
                   "effective": {"signing": {"file": str(self.store), "alias": "androiddebugkey"}}}
            for values in (app["android"], app["effective"]):
                values.update(versionCode=43, versionName="2.3.42")
            (state / "gradle.json").write_text(json.dumps({"modules": [app]}))
        elif operation == "check" and self.change_lock:
            self.lock.write_bytes(b"changed")

    def check(self):
        with patch.dict("os.environ", GITHUB_RUN_NUMBER="42"), redirect_stdout(StringIO()):
            check_import(self.driver, self.app, self.work)

    def test_only_import_and_offline_check_with_public_copy(self):
        self.check()
        self.driver.sanitized_env.assert_called_once_with(self.work)
        self.driver.checkout.assert_called_once_with(self.app, self.project, self.env, None)
        self.assertEqual(self.store.read_bytes(), self.public.read_bytes())
        self.assertFalse(self.store.samefile(self.public))
        env = dict(TANDOOR_STRICT_IMPORT="1", ANDROID_KEYSTORE_FILE=str(self.store),
                   ANDROID_KEY_ALIAS="androiddebugkey", RELEASE_KEY_ALIAS="androiddebugkey",
                   RELEASE_STORE_FILE=str(self.store), ANDROID_KEYSTORE_PASSWORD="model-only",
                   ANDROID_KEY_PASSWORD="model-only", ORG_GRADLE_PROJECT_requireReleaseSigning="true",
                   ORG_GRADLE_PROJECT_versionCode="43", ORG_GRADLE_PROJECT_releasePr="42")
        self.assertEqual(self.driver.tandoor.call_args_list, [
            call(self.project, env, "import", "release", "--android-only"),
            call(self.project, env, "check", "release", "--android-only", "--offline",
                 "--model", ".tandoor/gradle.json"),
        ])

    def test_missing_or_linked_public_store_blocks_before_import(self):
        self.public.unlink()
        with self.assertRaises(ValueError):
            self.check()
        target = self.work / "other"
        target.touch()
        self.public.symlink_to(target)
        with self.assertRaises(ValueError):
            self.check()
        self.driver.tandoor.assert_not_called()

    def test_fallback_stops_before_offline_check(self):
        self.config = "debug"
        with self.assertRaises(ValueError):
            self.check()
        self.driver.tandoor.assert_called_once()

    def test_wrong_scope(self):
        self.scope = b"[import scope]\nall\n"
        with self.assertRaises(ValueError):
            self.check()

    def test_pending_import(self):
        self.pending = True
        with self.assertRaises(ValueError):
            self.check()

    def test_check_cannot_change_lock(self):
        self.change_lock = True
        with self.assertRaises(ValueError):
            self.check()
