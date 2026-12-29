"""Offline tests of the public release-bundle comparison. No signing or builds."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from scripts.ci import tandoor_bundle_fixture as fixture


class BundleFixtureTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.app = self.root / "app"
        self.engine = self.root / "tandoor/engine"
        self.tmp = self.root / "tmp"
        self.tmp.mkdir()
        binary = self.engine / "target/release/tandoor"
        binary.parent.mkdir(parents=True)
        binary.touch(mode=0o700)
        key = self.app / "androidApp/debug-signing.ks"
        key.parent.mkdir(parents=True)
        key.write_bytes(b"fixture")
        (self.app / "gradle.properties").write_text("appVersionBase=2.0\n")
        self.sha = "a" * 40
        self.signed = True
        self.verify = Mock()
        self.driver = SimpleNamespace(
            __file__=str(self.engine / "tests/homesafe_release.py"),
            sanitized_env=lambda work, base_env: dict(base_env, TANDOOR_STRICT_IMPORT="1"),
            checkout=self.checkout, run=self.run_command, tandoor=self.tandoor, Blocked=RuntimeError,
        )

    def checkout(self, source, dest, env, services):
        self.assertIsNone(services)
        self.assertEqual(source, self.app)
        self.assertTrue(Path(env["HOME"]).is_relative_to(self.tmp))
        self.assertTrue(Path(env["TMPDIR"]).is_relative_to(self.tmp))
        self.assertNotIn("GOOGLE_SERVICES_JSON", env)
        self.assertNotIn("ANDROID_KEYSTORE_PASSWORD", env)
        shutil.copytree(source, dest, symlinks=True)

    def run_command(self, root, env, command, stage):
        if stage == "checkout":
            self.assertEqual(command, ["git", "rev-parse", "HEAD"])
            return self.sha.encode()
        self.assertEqual(stage, "reference")
        self.assertFalse((root / "tandoor.lock").exists())
        self.assertEqual(command[-4:], ["-PrequireReleaseSigning=true", "-PversionCode=8",
                                       "-PreleasePr=7", ":androidApp:bundleRelease"])
        self.assertIn("--no-build-cache", command)
        self.assertEqual(env["ANDROID_KEYSTORE_FILE"], self.store)
        self.assertEqual(env["ANDROID_KEY_ALIAS"], "androiddebugkey")
        self.assertEqual(env["ANDROID_KEYSTORE_PASSWORD"], "android")
        self.assertEqual(env["ANDROID_KEY_PASSWORD"], "android")
        outputs = root / "androidApp/build/outputs"
        (outputs / "bundle/release").mkdir(parents=True)
        (outputs / "bundle/release/app.aab").write_bytes(b"reference")

    def tandoor(self, root, env, stage, variant, *args):
        self.assertEqual(variant, "release")
        self.assertEqual(env["TANDOOR_STRICT_IMPORT"], "1")
        self.assertEqual(env["ORG_GRADLE_PROJECT_versionCode"], "8")
        self.assertEqual(env["ORG_GRADLE_PROJECT_releasePr"], "7")
        if stage == "import":
            self.store = env["ANDROID_KEYSTORE_FILE"]
            self.assertEqual(Path(self.store).parent, root.parent)
            self.assertEqual(Path(self.store).read_bytes(), b"fixture")
            self.assertEqual(env["ANDROID_KEYSTORE_PASSWORD"], "model-only")
            props = dict(versionName="2.0.7", versionCode=8)
            model = dict(path=":androidApp", variant="release",
                         android=dict(**props, keys=dict(release=self.store),
                                      buildTypes=[dict(name="release", signing="release")]),
                         effective=dict(**props, signing=dict(file=self.store, alias="androiddebugkey")))
            (root / ".tandoor").mkdir()
            (root / ".tandoor/gradle.json").write_text(json.dumps({"modules": [model]}))
            (root / "tandoor.xdl").touch()
            (root / "tandoor.lock").write_bytes(b"[import scope]\nandroid\n")
        elif stage == "check":
            self.assertIn("--offline", args)
        else:
            self.assertEqual(stage, "build")
            self.assertEqual(args, (":androidApp", "--bundle", "--once", "--locked"))
            self.assertEqual(env["RELEASE_STORE_FILE"], self.store)
            self.assertEqual(env["RELEASE_KEY_ALIAS"], "androiddebugkey")
            self.assertEqual(env["RELEASE_STORE_PASSWORD"], "android")
            self.assertEqual(env["RELEASE_KEY_PASSWORD"], "android")
            (root / ".tandoor/test.aab").write_bytes(b"candidate")
            return dict(signed=self.signed, bundle=".tandoor/test.aab")

    def invoke(self, *, pin=fixture.preview.PUBLIC_DEBUG_CERT_SHA256, fail=False):
        env = dict(PATH=os.environ["PATH"], GITHUB_WORKSPACE=str(self.root), GITHUB_RUN_NUMBER="7",
                   GITHUB_SHA="a" * 40, JAVA_HOME="/jdk", ANDROID_HOME="/sdk", TANDOOR_CMDLINE_TOOLS="24.0",
                   TMPDIR=str(self.tmp), ANDROID_KEYSTORE_PASSWORD="private", GOOGLE_SERVICES_JSON="private")
        modules = {"homesafe_release": self.driver,
                   "scripts.ci.tandoor_bundle_evidence": SimpleNamespace(verify=self.verify)}
        logs = StringIO()
        with patch.dict(os.environ, env, clear=True), patch.dict(sys.modules, modules), \
                patch.object(sys, "path", sys.path.copy()), patch.object(Path, "cwd", return_value=self.app), \
                patch.object(os, "umask"), redirect_stdout(logs), redirect_stderr(logs), \
                patch.object(fixture.preview, "export_debug_keystore_sha256", return_value=pin) as cert:
            if fail:
                with self.assertRaisesRegex(SystemExit, "^Public bundle fixture blocked at the last reported stage[.]$"):
                    fixture.main()
            else:
                fixture.main()
                cert.assert_called_once()
                self.assertEqual(str(cert.call_args.args[0]), self.store)
        self.assertNotIn("private", logs.getvalue())
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_signed_pair_and_evidence(self):
        def verify(driver, reference, candidate, reference_r8, candidate_r8, version, env):
            self.assertIs(driver, self.driver)
            self.assertEqual(reference.read_bytes(), b"reference")
            self.assertEqual(candidate.read_bytes(), b"candidate")
            self.assertEqual(reference_r8, reference.parents[2] / "mapping/release")
            self.assertEqual(candidate_r8, candidate.parent)
            self.assertFalse(Path(self.store).exists())
            self.assertEqual((version.code, version.name), (8, "2.0.7"))
            self.assertNotIn("RELEASE_STORE_FILE", env)
        self.verify.side_effect = verify
        self.invoke()
        self.verify.assert_called_once()

    def test_rejects_credential_inputs_before_import(self):
        for name in ("androidApp/google-services.json", "androidApp/src/release/google-services.json",
                     "local.credentials.properties", "keystore.properties"):
            with self.subTest(name=name):
                path = self.app / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
                self.invoke(fail=True)
                path.unlink()
                self.assertFalse(hasattr(self, "store"))

    def test_rejects_existing_build_or_redirected_fixture(self):
        build = self.app / "androidApp/build"
        build.mkdir()
        self.invoke(fail=True)
        build.rmdir()
        key = self.app / "androidApp/debug-signing.ks"
        key.rename(self.root / "external")
        key.symlink_to(self.root / "external")
        self.invoke(fail=True)
        self.assertFalse(hasattr(self, "store"))

    def test_rejects_wrong_key_and_revision(self):
        self.invoke(pin="0" * 64, fail=True)
        self.sha = "b" * 40
        self.invoke(fail=True)
        self.assertFalse(hasattr(self, "store"))

    def test_unsigned_candidate_fails_before_evidence(self):
        self.signed = False
        self.invoke(fail=True)
        self.verify.assert_not_called()

    def test_failed_comparison_is_redacted_and_cleaned(self):
        self.verify.side_effect = ValueError("private")
        self.invoke(fail=True)
        self.verify.assert_called_once()
