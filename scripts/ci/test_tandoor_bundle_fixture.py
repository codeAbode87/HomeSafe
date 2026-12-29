"""Offline tests of the public release-bundle comparison. No signing or builds."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import subprocess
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
        for name in ("gradlew", "gradlew.bat"):
            (self.app / name).write_text("wrapper")
        wrapper = self.app / "gradle/wrapper"
        wrapper.mkdir(parents=True)
        (wrapper / "gradle-wrapper.jar").write_bytes(b"wrapper")
        (wrapper / "gradle-wrapper.properties").write_text("fixture")
        self.failure = None
        self.stages = []
        self.probes = []
        self.checkouts = []
        self.candidate_sha = None
        self.extra = None
        self.probe = None
        self.gradle_home_write = False
        self.sha = "a" * 40
        self.signed = True
        self.portable = False
        self.built_store = None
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
        self.assertEqual(source, self.app)
        self.assertTrue(Path(env["HOME"]).is_relative_to(self.tmp))
        self.assertTrue(Path(env["TMPDIR"]).is_relative_to(self.tmp))
        self.assertNotIn("GOOGLE_SERVICES_JSON", env)
        self.assertNotIn("ANDROID_KEYSTORE_PASSWORD", env)
        shutil.copytree(source, dest, symlinks=True)
        self.checkouts.append(dest.name)
        if dest.name == "candidate" and self.extra:
            (dest / self.extra).touch()

    def write_services(self, root):
        self.assertIn(root.name, ("project", "candidate"))
        self.assertEqual(root.name, self.checkouts[-1])
        with (root / "androidApp/google-services.json").open("xb") as services:
            services.write(b"synthetic")

    def check_services(self, reference, candidate):
        self.assertEqual(self.stages, ["import", "check", "reference", "build"])
        self.assertEqual(reference, self.project.parent / "reference")
        self.assertEqual(candidate, self.project.parent / "candidate")
        for root in (reference, candidate):
            self.assertEqual((root / "androidApp/google-services.json").read_bytes(), b"synthetic")

    def stage(self, project, candidate, original):
        self.assertEqual((candidate / "androidApp/google-services.json").read_bytes(), b"synthetic")
        self.assertEqual(project, self.project)
        self.assertEqual(candidate, project.parent / "candidate")
        self.assertEqual(self.checkouts, ["project", "candidate"])
        self.assertTrue((project / ".tandoor/gradle.json").exists())
        self.assertFalse((candidate / ".tandoor").exists())
        self.assertFalse((candidate / "androidApp/build").exists())
        for name in ("tandoor.lock", "tandoor.xdl"):
            self.assertFalse((candidate / name).exists())
            shutil.copyfile(project / name, candidate / name)
        self.assertEqual((candidate / "tandoor.lock").read_bytes(), original)
        return candidate / "tandoor.lock"

    def run_command(self, root, env, command, stage):
        if stage == "checkout":
            self.assertEqual(command, ["git", "rev-parse", "HEAD"])
            if root.name == "candidate" and self.candidate_sha:
                return self.candidate_sha.encode()
            return self.sha.encode()
        self.stages.append(stage)
        self.assertEqual(stage, "reference")
        self.assertEqual(root, self.project.parent / "reference")
        self.assertEqual((root / "androidApp/google-services.json").read_bytes(), b"synthetic")
        self.assertTrue((root / "gradlew").exists())
        self.assertEqual(command[0], "./gradlew")
        self.assertEqual(env["GRADLE_USER_HOME"], self.import_env["GRADLE_USER_HOME"])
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
        self.stages.append(stage)
        if self.failure and stage == self.failure[0]:
            raise self.driver.Blocked(*self.failure[1:])
        self.assertEqual((root / "androidApp/google-services.json").read_bytes(), b"synthetic")
        self.assertEqual(variant, "release")
        self.assertEqual(env["TANDOOR_STRICT_IMPORT"], "1")
        self.assertEqual(env["ORG_GRADLE_PROJECT_versionCode"], "8")
        self.assertEqual(env["ORG_GRADLE_PROJECT_releasePr"], "7")
        if stage == "import":
            self.project = root
            self.import_env = env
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
            self.built_store = Path(env["RELEASE_STORE_FILE"])
            if self.portable:
                self.assertFalse(os.path.lexists(self.store))
                self.assertNotEqual(self.built_store.parent, Path(self.store).parent)
                self.assertEqual(self.built_store.parent.stat().st_mode & 0o777, 0o700)
                self.assertEqual(self.built_store.stat().st_mode & 0o777, 0o600)
            else:
                self.assertEqual(self.built_store, Path(self.store))
            self.assertEqual(self.built_store.read_bytes(), b"fixture")
            self.assertEqual(env["RELEASE_KEY_ALIAS"], "androiddebugkey")
            self.assertEqual(env["RELEASE_STORE_PASSWORD"], "android")
            self.assertEqual(env["RELEASE_KEY_PASSWORD"], "android")
            self.assertEqual(root, self.project.parent / "candidate")
            self.assertEqual((root / "gradle/wrapper/gradle-wrapper.properties").read_text(), "fixture")
            for name in ("gradlew", "gradlew.bat", "gradle/wrapper/gradle-wrapper.jar", ".tandoor", ".gradle"):
                self.assertFalse(os.path.lexists(root / name))
            for name in ("GRADLE_USER_HOME", "HOME", "TMPDIR"):
                self.assertNotEqual(env[name], self.import_env[name])
                self.assertEqual(list(Path(env[name]).iterdir()), [])
            self.assertEqual(env["TANDOOR_STORE"], self.import_env["TANDOOR_STORE"])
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

    def invoke(self, *, pin=fixture.preview.PUBLIC_DEBUG_CERT_SHA256, fail=False, moved_pin=None):
        env = dict(PATH=os.environ["PATH"], GITHUB_WORKSPACE=str(self.root), GITHUB_RUN_NUMBER="7",
                   GITHUB_SHA="a" * 40, JAVA_HOME="/jdk", ANDROID_HOME="/sdk", TANDOOR_CMDLINE_TOOLS="24.0",
                   TMPDIR=str(self.tmp), ANDROID_KEYSTORE_PASSWORD="private", GOOGLE_SERVICES_JSON="private")
        modules = {"homesafe_release": self.driver,
                   "scripts.ci.tandoor_bundle_evidence": SimpleNamespace(verify=self.verify)}
        self.checkouts.clear()
        logs = StringIO()
        with patch.dict(os.environ, env, clear=True), patch.dict(sys.modules, modules), \
                patch.object(fixture.tandoor_bundle_services, "stage", self.stage_services), \
                patch.object(fixture.tandoor_bundle_services, "verify", self.verify_services), \
                patch.object(sys, "path", sys.path.copy()), patch.object(Path, "cwd", return_value=self.app), \
                patch.object(fixture.tandoor_bundle_model, "stage", side_effect=self.stage), \
                patch.object(fixture.tandoor_bundle_model, "portable", return_value=self.portable) as portable, \
                patch.object(os, "umask"), redirect_stdout(logs), redirect_stderr(logs), \
                patch.object(fixture.preview, "export_debug_keystore_sha256",
                             side_effect=[pin, moved_pin or pin]) as cert:
            if fail:
                with self.assertRaisesRegex(SystemExit, "^Public bundle fixture blocked at the last reported stage[.]$"):
                    fixture.main()
            else:
                fixture.main()
                portable.assert_called_once_with(self.project.parent / "candidate")
                expected = [Path(self.store)] + ([self.built_store] if self.portable else [])
                self.assertEqual([c.args[0] for c in cert.call_args_list], expected)
                self.assertNotIn(self.store, logs.getvalue())
        self.assertNotIn("private", logs.getvalue())
        self.assertEqual(list(self.tmp.iterdir()), [])
        return logs.getvalue()

    def test_import_check_failures_are_allowlisted_and_never_start_either_build(self):
        for failure, expected in (
            (("import", "import: gaps=123 order=456 errors={'lock': 899, 'private': 7, 'gradle': 2} "
                        "failed={'private': 1, 'r8': 12}"),
             ["import.blocked", "import.gaps", "import.order", "import.error.lock",
              "import.error.gradle", "import.step.r8"]),
            (("check", "check: gaps=0 order=1 errors={'dependency': 42, 'processor-private': 3}"),
             ["check.blocked", "check.order", "check.error.dependency"]),
            (("import", "import: gaps=0 order=0 errors={}"), ["import.blocked"]),
            (("import", "import: no valid JSON report (exit=-137)"), ["import.invalid-report"]),
            (("check", "check: executable not found"), ["check.missing-executable"]),
            (("check", "check: incomplete comparison"), ["check.incomplete-comparison"]),
            (("import", "import: gaps=3 order=0 errors={'gradle': 1}\n::error::private"), ["import.blocked"]),
            (("check", "private", 42), ["model.blocked"]),
        ):
            with self.subTest(expected=expected):
                self.failure = failure
                self.stages.clear()
                logs = self.invoke(fail=True)
                self.assertEqual([s for s in logs.splitlines() if s.startswith("fixture.")],
                                 ["fixture." + label for label in expected])
                self.assertEqual(self.stages, ["import"] if failure[0] == "import" else ["import", "check"])
                self.assertEqual(self.checkouts, ["project"])
                self.verify.assert_not_called()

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
        log = self.invoke()
        self.assertIn("Keeping the literal public signing fixture path", log)
        self.assertIn("passed with synthetic Firebase configuration", log)
        self.assertEqual([call.args[0] for call in self.stage_services.call_args_list],
                         [self.project, self.project.parent / "candidate"])
        self.verify_services.assert_called_once()
        self.assertFalse((self.app / "androidApp/google-services.json").exists())
        self.verify.assert_called_once()

    def test_failed_synthetic_staging_blocks_import(self):
        self.stage_services.side_effect = ValueError("private")
        self.invoke(fail=True)
        self.assertEqual(self.stages, [])
        self.verify_services.assert_not_called()
        self.verify.assert_not_called()

    def test_google_services_mismatch_is_redacted_and_blocks_success(self):
        self.verify_services.side_effect = ValueError("private")
        log = self.invoke(fail=True)
        self.assertEqual(self.stages, ["import", "check", "reference", "build"])
        self.assertIn("Verifying synthetic release Google Services resources", log)
        self.assertNotIn("comparison passed", log)
        self.verify_services.assert_called_once()
        self.verify.assert_not_called()

    def test_portable_store_is_moved_and_reverified_before_candidate(self):
        self.portable = True
        self.assertIn("Relocating the environment-bound public signing fixture", self.invoke())
        self.assertNotEqual(self.built_store, Path(self.store))
        self.verify.assert_called_once()

    def test_unknown_binding_cannot_fall_back_to_literal(self):
        self.portable = None
        log = self.invoke(fail=True)
        self.assertNotIn("Keeping the literal public signing fixture path", log)
        self.assertIsNone(self.built_store)
        self.verify.assert_not_called()

    def test_moved_store_certificate_mismatch_blocks_build(self):
        self.portable = True
        log = self.invoke(moved_pin="0" * 64, fail=True)
        self.assertIn("Relocating the environment-bound public signing fixture", log)
        self.assertNotIn("Building locked Tandoor fixture bundle", log)
        self.assertIsNone(self.built_store)
        self.verify.assert_not_called()

    def test_ignored_gradle_exit_still_rejects_candidate(self):
        for name in ("gradle", "gradle.bat", "gradlew", "gradlew.bat"):
            with self.subTest(command=name):
                self.probes.clear()
                self.probe = name
                self.invoke(fail=True)
                self.assertEqual(self.checkouts, ["project", "candidate"])
                self.assertEqual(self.probes, [name])
                self.verify.assert_not_called()

    def test_gradle_home_must_stay_empty(self):
        self.gradle_home_write = True
        self.invoke(fail=True)
        self.verify.assert_not_called()

    def test_reject_candidate_revision_and_unexpected_inputs(self):
        self.candidate_sha = "c" * 40
        self.invoke(fail=True)
        self.candidate_sha = None
        for extra in ("androidApp/google-services.json", "androidApp/other.jks", "local.properties", ".gradle"):
            with self.subTest(extra=extra):
                self.extra = extra
                self.invoke(fail=True)
                self.assertEqual(self.checkouts, ["project", "candidate"])
        self.verify.assert_not_called()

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
