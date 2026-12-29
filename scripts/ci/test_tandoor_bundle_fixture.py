"""Offline tests of the public release-bundle comparison. No signing or builds."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from scripts.ci import tandoor_bundle_fixture as fixture, tandoor_release as release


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
        for name in ("tandoor.lock", "tandoor.xdl", "androidApp/tandoor.xdl"):
            (self.app / name).write_text("tracked")
        (self.app / "gradle.properties").write_text("appVersionBase=2.0\n")
        for name in ("gradlew", "gradlew.bat"):
            (self.app / name).write_text("wrapper")
        wrapper = self.app / "gradle/wrapper"
        wrapper.mkdir(parents=True)
        (wrapper / "gradle-wrapper.jar").write_bytes(b"wrapper")
        (wrapper / "gradle-wrapper.properties").write_text("fixture")
        self.failure = None
        self.stages = []
        self.probes = []
        self.wrong_sha = None
        self.dirty = None
        self.extra = None
        self.signing_type = ":release"
        self.probe = None
        self.gradle_home_write = False
        self.sha = "a" * 40
        self.signed = True
        self.verify = Mock()
        self.stage_services = Mock(side_effect=self.write_services)
        self.verify_services = Mock(side_effect=self.check_services)
        self.driver = SimpleNamespace(
            __file__=str(self.engine / "tests/homesafe_release.py"),
            sanitized_env=lambda work, base_env: dict(base_env, TANDOOR_STRICT_IMPORT="1",
                                                      GRADLE_USER_HOME=str(work / "gradle-home"),
                                                      TANDOOR_STORE=str(work / "store")),
            checkout=self.checkout, run=self.run_command, tandoor=self.tandoor, Blocked=RuntimeError,
        )

    def checkout(self, source, dest, env, services):
        self.assertIsNone(services)
        self.clone(source, dest, env)
        for name in ("tandoor.lock", "tandoor.xdl", "androidApp/tandoor.xdl"):
            (dest / name).unlink()

    def clone(self, source, dest, env):
        self.assertEqual(source, self.app)
        self.assertTrue(Path(env["HOME"]).is_relative_to(self.tmp))
        self.assertTrue(Path(env["TMPDIR"]).is_relative_to(self.tmp))
        self.assertNotIn("GOOGLE_SERVICES_JSON", env)
        self.assertNotIn("ANDROID_KEYSTORE_PASSWORD", env)
        shutil.copytree(source, dest, symlinks=True)
        if self.extra and dest.name == self.extra[0]:
            (dest / self.extra[1]).touch()

    def write_services(self, root):
        self.assertIn(root.name, ("project", "reference"))
        with (root / "androidApp/google-services.json").open("xb") as services:
            services.write(b"synthetic")

    def check_services(self, reference, candidate):
        self.assertEqual(self.stages, ["show", "reference", "build"])
        self.assertEqual(reference, self.project.parent / "reference")
        self.assertEqual(candidate, self.project)
        for root in (reference, candidate):
            self.assertEqual((root / "androidApp/google-services.json").read_bytes(), b"synthetic")

    def run_command(self, root, env, command, stage):
        if stage == "clone":
            self.assertEqual(command[:2], ["git", "clone"])
            self.project = Path(command[-1])
            self.clone(Path(command[-2]), self.project, env)
            return b""
        if command == ["git", "status", "--porcelain", "--ignored"]:
            return self.dirty or b""
        if stage == "checkout":
            self.assertEqual(command, ["git", "rev-parse", "HEAD"])
            return (self.wrong_sha if root.name == "project" and self.wrong_sha else self.sha).encode()
        self.stages.append(stage)
        self.assertEqual(stage, "reference")
        self.assertEqual(root, self.project.parent / "reference")
        self.assertEqual((root / "androidApp/google-services.json").read_bytes(), b"synthetic")
        self.assertTrue((root / "gradlew").exists())
        self.assertEqual(command[0], "./gradlew")
        self.gradle_env = env
        self.store = env["ANDROID_KEYSTORE_FILE"]
        self.assertEqual(Path(self.store).parent, root.parent)
        self.assertEqual(Path(self.store).read_bytes(), b"fixture")
        self.assertFalse(list(root.rglob("tandoor.*")))
        self.assertFalse([name for name in env if name.startswith("ORG_GRADLE_PROJECT_")])
        self.assertEqual(command[-4:], ["-PrequireReleaseSigning=true", "-PversionCode=8",
                                       "-PreleasePr=7", ":androidApp:bundleRelease"])
        self.assertIn("--no-build-cache", command)
        self.assertEqual(env["ANDROID_KEY_ALIAS"], "androiddebugkey")
        self.assertEqual(env["ANDROID_KEYSTORE_PASSWORD"], "android")
        self.assertEqual(env["ANDROID_KEY_PASSWORD"], "android")
        outputs = root / "androidApp/build/outputs"
        (outputs / "bundle/release").mkdir(parents=True)
        (outputs / "bundle/release/app.aab").write_bytes(b"reference")

    def tandoor(self, root, env, stage, variant, *args):
        self.stages.append(stage)
        if self.failure and stage == self.failure[0]:
            raise self.driver.Blocked(*self.failure[1:])
        self.assertEqual((root / "androidApp/google-services.json").read_bytes(), b"synthetic")
        self.assertEqual(variant, "release")
        self.assertEqual(env["TANDOOR_STRICT_IMPORT"], "1")
        self.assertEqual(root, self.project)
        if stage == "show":
            self.assertEqual(args, (":androidApp",))
            values = {'buildTypes["release"].signing': self.signing_type, **release.RELEASE_SIGNING,
                      "googleServices": "{}", "versionCode.property": "versionCode",
                      "versionName.property": "appVersionBase"}
            return dict(path=":androidApp", kind="androidApplication",
                        values=[dict(path=k, value=v) for k, v in values.items()])
        else:
            self.assertEqual(stage, "build")
            self.assertEqual(args, (":androidApp", "--bundle", "--once", "--locked"))
            self.assertEqual(env["ORG_GRADLE_PROJECT_versionCode"], "8")
            self.assertEqual(env["ORG_GRADLE_PROJECT_appVersionBase"], "2.0.7")
            self.assertNotIn("ORG_GRADLE_PROJECT_releasePr", env)
            for name in ("FILE", "PASSWORD"):
                self.assertEqual(env["ANDROID_KEYSTORE_" + name], self.gradle_env["ANDROID_KEYSTORE_" + name])
            self.assertEqual(env["ANDROID_KEY_ALIAS"], "androiddebugkey")
            self.assertEqual(env["ANDROID_KEY_PASSWORD"], "android")
            self.assertEqual((root / "tandoor.lock").read_text(), "tracked")
            self.assertEqual((root / "gradle/wrapper/gradle-wrapper.properties").read_text(), "fixture")
            for name in ("gradlew", "gradlew.bat", "gradle/wrapper/gradle-wrapper.jar", ".tandoor", ".gradle"):
                self.assertFalse(os.path.lexists(root / name))
            for name in ("GRADLE_USER_HOME", "HOME", "TMPDIR"):
                self.assertNotEqual(env[name], self.gradle_env[name])
                self.assertEqual(list(Path(env[name]).iterdir()), [])
            self.assertEqual(env["TANDOOR_STORE"], self.gradle_env["TANDOOR_STORE"])
            if self.probe:
                # Never execute anything from the real toolchain.
                guard = root.parent / "no-gradle" / self.probe
                self.assertEqual(shutil.which(self.probe, path=env["PATH"]), str(guard))
                attempt = subprocess.run([self.probe], cwd=root, env=env, capture_output=True, timeout=5)
                self.assertEqual(attempt.returncode, 127)
                self.assertTrue((guard.parent / "invoked").is_file())
                self.probes.append(self.probe)
            if self.gradle_home_write:
                (Path(env["GRADLE_USER_HOME"]) / "cache").touch()
            (root / ".tandoor").mkdir()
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
                patch.object(fixture.tandoor_bundle_services, "stage", self.stage_services), \
                patch.object(fixture.tandoor_bundle_services, "verify", self.verify_services), \
                patch.object(sys, "path", sys.path.copy()), patch.object(Path, "cwd", return_value=self.app), \
                patch.object(os, "umask"), redirect_stdout(logs), redirect_stderr(logs), \
                patch.object(fixture.preview, "export_debug_keystore_sha256", return_value=pin) as cert:
            if fail:
                with self.assertRaisesRegex(SystemExit, "^Public bundle fixture blocked at the last reported stage[.]$"):
                    fixture.main()
            else:
                fixture.main()
                self.assertEqual([c.args[0] for c in cert.call_args_list], [Path(self.store)])
                self.assertNotIn(self.store, logs.getvalue())
        self.assertNotIn("private", logs.getvalue())
        self.assertEqual(list(self.tmp.iterdir()), [])
        return logs.getvalue()

    def test_a_model_that_could_sign_with_the_debug_key_never_starts_either_build(self):
        self.signing_type = ":debug"
        self.assertIn("model.signing\n", self.invoke(fail=True))
        self.assertEqual(self.stages, ["show"])
        self.verify.assert_not_called()

    def test_an_unreadable_model_is_redacted_and_never_starts_either_build(self):
        self.failure = ("show", "show: gaps=0 order=0 errors={'private': 1}\n::error::private")
        self.assertIn("model.report\n", self.invoke(fail=True))
        self.assertEqual(self.stages, ["show"])

    def test_signed_pair_and_evidence(self):
        def verify(driver, reference, candidate, reference_r8, candidate_r8, version, env):
            self.assertIs(driver, self.driver)
            self.assertEqual(reference.read_bytes(), b"reference")
            self.assertEqual(candidate.read_bytes(), b"candidate")
            self.assertEqual(reference_r8, reference.parents[2] / "mapping/release")
            self.assertEqual(candidate_r8, candidate.parent)
            self.assertFalse(Path(self.store).exists())
            self.assertEqual((version.code, version.name), (8, "2.0.7"))
            self.assertNotIn("ANDROID_KEYSTORE_FILE", env)
        self.verify.side_effect = verify
        log = self.invoke()
        self.assertIn("passed with synthetic Firebase configuration", log)
        self.assertEqual([call.args[0] for call in self.stage_services.call_args_list],
                         [self.project, self.project.parent / "reference"])
        self.verify_services.assert_called_once()
        self.assertFalse((self.app / "androidApp/google-services.json").exists())
        self.verify.assert_called_once()

    def test_failed_synthetic_staging_blocks_both_builds(self):
        self.stage_services.side_effect = ValueError("private")
        self.invoke(fail=True)
        self.assertEqual(self.stages, [])
        self.verify_services.assert_not_called()
        self.verify.assert_not_called()

    def test_google_services_mismatch_is_redacted_and_blocks_success(self):
        self.verify_services.side_effect = ValueError("private")
        log = self.invoke(fail=True)
        self.assertEqual(self.stages, ["show", "reference", "build"])
        self.assertIn("Verifying synthetic release Google Services resources", log)
        self.assertNotIn("comparison passed", log)
        self.verify_services.assert_called_once()
        self.verify.assert_not_called()

    def test_ignored_gradle_exit_still_rejects_candidate(self):
        for name in ("gradle", "gradle.bat", "gradlew", "gradlew.bat"):
            with self.subTest(command=name):
                self.probes.clear()
                self.probe = name
                self.invoke(fail=True)
                self.assertEqual(self.probes, [name])
                self.verify.assert_not_called()

    def test_gradle_home_must_stay_empty(self):
        self.gradle_home_write = True
        self.invoke(fail=True)
        self.verify.assert_not_called()

    def test_reject_wrong_revision_and_unexpected_inputs(self):
        self.wrong_sha = "c" * 40
        self.invoke(fail=True)
        self.wrong_sha = None
        self.dirty = b"!! androidApp/build/"
        self.invoke(fail=True)
        self.dirty = None
        for extra in ("androidApp/google-services.json", "androidApp/other.jks", "local.properties", ".gradle"):
            for side in ("project", "reference"):
                with self.subTest(side=side, extra=extra):
                    self.extra = side, extra
                    self.invoke(fail=True)
        self.assertEqual(self.stages, [])
        self.verify.assert_not_called()

    def test_rejects_credential_inputs_before_either_build(self):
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
