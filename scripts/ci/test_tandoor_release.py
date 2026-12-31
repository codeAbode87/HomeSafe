"""Synthetic release checks. No Android build or release credentials required."""
import base64
from contextlib import redirect_stderr, redirect_stdout
import hashlib
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile
import zlib

from scripts.ci import release_manifest, tandoor_release as release
from scripts.ci.tandoor_release import (
    ReleaseVersion, build_candidate, check_contents, check_release_model, checkout_model,
    representative_version, verify_bundle,
)


class Blocked(Exception):
    pass


SERVICES = json.dumps({"project_info": {"project_number": "123", "project_id": "home"}, "client": [
    {"client_info": {"mobilesdk_app_id": "1:123:android:" + name,
                     "android_client_info": {"package_name": release.PACKAGE + suffix}},
     "api_key": [{"current_key": "key-" + name}]} for name, suffix in (("debug", ".debug"), ("release", ""))]}).encode()


class ReleaseVersionTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.project = Path(scratch.name)
        self.properties = self.project / "gradle.properties"
        self.properties.write_text("appVersionBase=2.4\n")

    def test_representative_inputs_ignore_publish_and_inherited_overrides(self):
        with patch.dict("os.environ", GITHUB_RUN_NUMBER="1", RELEASE_PR="13", VERSION_CODE="42",
                        VERSION_NAME="spoof", ORG_GRADLE_PROJECT_releasePr="3"):
            version = representative_version(self.project)
        self.assertEqual((version.code, version.name), (2, "2.4.1"))
        self.assertEqual(version.env, {"ORG_GRADLE_PROJECT_versionCode": "2", "ORG_GRADLE_PROJECT_appVersionBase": "2.4.1"})

    def test_without_pr_uses_plain_base(self):
        version = ReleaseVersion(self.project, 42)
        self.assertEqual(version.name, "2.4")
        self.assertEqual(version.env, {"ORG_GRADLE_PROJECT_versionCode": "42", "ORG_GRADLE_PROJECT_appVersionBase": "2.4"})

    def test_bad_inputs_block(self):
        for run in ("", "0", "-1", "01", "1\n", "１", "2147483647", "2 -PpreviewBuild=true"):
            with patch.dict("os.environ", GITHUB_RUN_NUMBER=run), self.assertRaises(ValueError):
                representative_version(self.project)
        for code, pr in ((True, 1), (1, True), (0, 2), (1, 0), (1, "3")):
            with self.assertRaises(ValueError):
                ReleaseVersion(self.project, code, pr)
        for contents in ("", "appVersionBase=", "appVersionBase=1\nappVersionBase=2"):
            self.properties.write_text(contents)
            with self.assertRaises(ValueError):
                ReleaseVersion(self.project, 42)


class ReleaseModelTest(unittest.TestCase):
    """The tracked model must sign with the upload key, need Firebase and take the version it is given."""

    def setUp(self):
        self.values = {
            'buildTypes["release"].signing': ":release",
            'signing["release"].storeFile.env': "ANDROID_KEYSTORE_FILE",
            'signing["release"].storePassword.env': "ANDROID_KEYSTORE_PASSWORD",
            'signing["release"].keyAlias.env': "ANDROID_KEY_ALIAS",
            'signing["release"].keyPassword.env': "ANDROID_KEY_PASSWORD",
            "googleServices": "{}", "googleServices.optionalIn[0]": ":debug",
            "versionCode.property": "versionCode", "versionCode.otherwise": 1,
            "versionName.property": "appVersionBase",
        }
        self.report = {"path": ":androidApp", "kind": "androidApplication"}
        self.driver = SimpleNamespace(tandoor=Mock(side_effect=lambda *_: dict(
            self.report, values=[{"path": k, "value": v} for k, v in self.values.items()])))

    def check(self, label=None):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            if label is None:
                check_release_model(self.driver, "project", {})
            else:
                with self.assertRaisesRegex(ValueError, "^release blocked$"):
                    check_release_model(self.driver, "project", {})
        self.assertEqual(out.getvalue(), "" if label is None else f"model.{label}\n")
        self.assertEqual(err.getvalue(), "")

    def test_release_model_matches(self):
        self.check()
        self.driver.tandoor.assert_called_once_with("project", {}, "show", "release", ":androidApp")

    def test_missing_or_malformed_report(self):
        for key, value in (("path", ":app"), ("kind", "androidLibrary"), ("kind", None)):
            with self.subTest(key=key), patch.dict(self.report, {key: value}):
                self.check("report")
        for result in (OSError("/private/model"), {}, None, dict(self.report, values=None)):
            self.driver.tandoor.side_effect = [result]
            self.check("report")

    def test_duplicate_values_block(self):
        rows = [{"path": 'buildTypes["release"].signing', "value": v} for v in (":debug", ":release")]
        self.driver.tandoor.side_effect = [dict(self.report, values=rows)]
        self.check("report")

    def test_debug_fallback_and_unsigned_release(self):
        for value in (":debug", None, "release"):
            with patch.dict(self.values, {'buildTypes["release"].signing': value}):
                self.check("signing")
        del self.values['buildTypes["release"].signing']
        self.check("signing")

    def test_every_signing_input_comes_only_from_its_own_variable(self):
        for name in ("storeFile", "storePassword", "keyAlias", "keyPassword"):
            key = f'signing["release"].{name}'
            for change in ({key + ".env": "OTHER"}, {key + ".otherwise": "android"}, {key: "debug-signing.ks"}):
                with self.subTest(change), patch.dict(self.values, change):
                    self.check("signing")
            with patch.dict(self.values):
                del self.values[key + ".env"]
                self.check("signing")

    def test_release_needs_google_services(self):
        with patch.dict(self.values, {"googleServices.optionalIn[1]": ":release"}):
            self.check("services")
        del self.values["googleServices"]
        self.check("services")

    def test_version_comes_from_the_job(self):
        for key in ("versionCode", "versionName"):
            for value in ("other", None):
                with self.subTest(key=key), patch.dict(self.values, {key + ".property": value}):
                    self.check("version")
            with patch.dict(self.values):
                del self.values[key + ".property"]
                self.check("version")


class CheckoutModelTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.app = self.root / "app"
        self.app.mkdir()
        self.env = dict(PATH=os.environ["PATH"], HOME=str(self.root), GIT_CONFIG_NOSYSTEM="1")
        self.driver = SimpleNamespace(run=self.run_git)
        (self.app / "tandoor.lock").write_text("tracked")
        (self.app / ".gitignore").write_text("google-services.json\n")
        self.git("init", "-q")
        self.git("add", ".")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "model")
        self.sha = self.git("rev-parse", "HEAD").decode().strip()

    def git(self, *args):
        return self.run_git(self.app, self.env, ["git", *args], "")

    def run_git(self, root, env, args, stage):
        return subprocess.run(args, cwd=root, env=env, check=True, stdout=subprocess.PIPE).stdout

    def test_keeps_the_committed_model_and_leaves_out_local_files(self):
        (self.app / "tandoor.lock").write_text("edited")
        (self.app / "google-services.json").write_text("private")
        checkout_model(self.driver, self.app, self.root / "project", self.env, self.sha)
        self.assertEqual((self.root / "project/tandoor.lock").read_text(), "tracked")
        self.assertFalse((self.root / "project/google-services.json").exists())

    def test_another_commit_or_an_unclean_checkout_blocks(self):
        with self.assertRaises(ValueError):
            checkout_model(self.driver, self.app, self.root / "wrong", self.env, "a" * 40)
        for name in ("extra", "google-services.json"):
            def run(root, env, args, stage, name=name):
                result = self.run_git(root, env, args, stage)
                if stage == "clone":
                    Path(args[-1], name).touch()
                return result
            with self.subTest(name=name), self.assertRaises(ValueError):
                checkout_model(SimpleNamespace(run=run), self.app, self.root / f"with-{name}", self.env, self.sha)


class CandidateTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name).resolve()
        self.project = root / "private-project"
        self.project.mkdir()
        self.store = root / "secret-store"
        self.store.touch()
        self.lock = self.project / "tandoor.lock"
        self.lock.write_bytes(b"original")
        self.module = self.project / "androidApp/tandoor.xdl"
        self.module.parent.mkdir()
        for path in (self.project / "tandoor.xdl", self.module):
            path.write_bytes(b"original")
        self.reset()
        self.bundle = self.project / "private-unsigned.aab"
        self.bundle.touch()
        self.report = {"signed": False, "bundle": str(self.bundle)}
        self.driver = SimpleNamespace(Blocked=Blocked, tandoor=Mock(return_value=self.report))
        self.env = {"PATH": "/usr/bin"}

    def reset(self):
        """A new work folder and the Gradle launchers that a build removes."""
        self.work = Path(tempfile.mkdtemp(dir=self.project.parent))
        for name in release.WRAPPERS:
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"wrapper")

    def build(self):
        return build_candidate(self.driver, self.work, self.project, self.env)

    def assertBlocked(self, *codes):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err), self.assertRaises(Exception):
            self.build()
        self.assertEqual(out.getvalue().splitlines(), list(codes))
        self.assertEqual(err.getvalue(), "")
        self.reset()

    def test_locked_success_needs_no_key(self):
        self.assertEqual(self.build(), self.bundle)
        (project, env, *command), _ = self.driver.tandoor.call_args
        self.assertEqual((project, command),
                         (self.project, ["build", "release", ":androidApp", "--bundle", "--unsigned", "--once", "--locked"]))
        self.assertFalse(env.keys() & {*release.RELEASE_SIGNING.values(), "TANDOOR_THREADS", "TANDOOR_HEAP"})
        self.assertEqual(env["TANDOOR_CACHE"], "off")
        self.driver.tandoor.assert_called_once()

    def test_gradle_attempt_or_leftovers_block(self):
        def attempt(project, env, *_):
            subprocess.run(["gradlew"], env=env, check=False)
            return self.report

        def home(project, env, *_):
            Path(env["GRADLE_USER_HOME"], "caches").touch()
            return self.report

        def wrapper(project, env, *_):
            (project / "gradlew").touch()
            return self.report

        for build in (attempt, home, wrapper):
            with self.subTest(build.__name__):
                self.driver.tandoor.side_effect = build
                self.assertBlocked("candidate.gradle")

    def test_only_fixed_labels_from_build_counters(self):
        self.driver.tandoor.side_effect = Blocked(
            "build: gaps=0 order=0 errors={'signing': 234, 'private-password': 1} "
            "failed={'sign': 2, 'r8': 1, 'r8.private': 1, '/secret/path': 1}"
        )
        self.assertBlocked("candidate.build", "candidate.build.error.signing",
                           "candidate.build.step.r8", "candidate.build.step.sign")

    def test_bundle_jdk_signing_categories_at_package_step(self):
        for label in ("signing-store", "signing-entry", "signing-certificate", "signing-operation"):
            with self.subTest(label=label):
                self.driver.tandoor.side_effect = Blocked(
                    f"build: gaps=0 order=0 errors={{'{label}': 876, '{label}-private': 1}} failed={{'package': 1}}"
                )
                self.assertBlocked("candidate.build", "candidate.build.error." + label,
                                   "candidate.build.step.package")

    def test_other_error_and_step_are_allowed(self):
        self.driver.tandoor.side_effect = Blocked(
            "build: gaps=0 order=0 errors={'other': 1} failed={'other': 1}"
        )
        self.assertBlocked("candidate.build", "candidate.build.error.other", "candidate.build.step.other")

    def test_untrusted_errors_never_echoed(self):
        for error in (
            OSError("/secret/store"),
            Blocked("build: gaps=0 order=0 errors={'signing': 1}\n::error::secret"),
            Blocked('{"secret": "private-password"}'),
            Blocked("build: no valid JSON report (exit=secret)"),
        ):
            self.driver.tandoor.side_effect = error
            self.assertBlocked("candidate.build")

    def test_invalid_report_does_not_echo_exit_code(self):
        self.driver.tandoor.side_effect = Blocked("build: no valid JSON report (exit=-9)")
        self.assertBlocked("candidate.build", "candidate.build.invalid-report")

    def test_a_signed_bundle_or_unclear_answer_blocks(self):
        for value in (True, 0, None, "private-password"):
            self.report["signed"] = value
            self.assertBlocked("candidate.unsigned")
        del self.report["signed"]
        self.assertBlocked("candidate.unsigned")

    def test_lock_or_model_changed_during_the_build(self):
        for path in (self.lock, self.module):
            for change in (lambda: path.write_bytes(b"secret"), path.unlink):
                def build(*_):
                    change()
                    return self.report
                self.driver.tandoor.side_effect = build
                self.assertBlocked("candidate.lock")
                path.write_bytes(b"original")
        self.driver.tandoor.side_effect = lambda *_: (self.project / "gradle/tandoor.xdl").touch() or self.report
        self.assertBlocked("candidate.lock")

    def test_missing_or_linked_model_never_builds(self):
        self.lock.unlink()
        self.assertBlocked("candidate.model")
        self.lock.symlink_to(self.module)
        self.assertBlocked("candidate.model")
        self.lock.unlink()
        self.lock.write_bytes(b"original")
        (self.project / "tandoor.xdl").unlink()
        self.assertBlocked("candidate.model")
        self.driver.tandoor.assert_not_called()

    def test_missing_directory_and_escaping_outputs(self):
        del self.report["bundle"]
        self.assertBlocked("candidate.output")
        (self.project / "link").symlink_to(self.store)
        for path in ("missing-secret", ".", "../secret-store", str(self.store), "link"):
            self.report["bundle"] = path
            self.assertBlocked("candidate.output")
        # The name of a signed one.
        signed = self.bundle.rename(self.project / "private.aab")
        self.report["bundle"] = str(signed)
        self.assertBlocked("candidate.output")


class BuildTest(unittest.TestCase):
    """Refusals before anything is built, with a fake driver and made-up inputs."""

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name).resolve()
        self.work, self.workspace = root / "work", root / "workspace"
        self.work.mkdir()
        app, tools = self.workspace / "app", self.workspace / "tandoor/engine/target/release"
        app.mkdir(parents=True)
        tools.mkdir(parents=True)
        (tools / "tandoor").touch(mode=0o700)
        (app / "tandoor.version").write_text("e" * 40 + "\n")
        (app / "gradle.properties").write_text("appVersionBase=2.3\n")
        self.heads = {app: "a" * 40, self.workspace / "tandoor/engine": "e" * 40}
        self.driver = SimpleNamespace(
            sanitized_env=lambda work: {"PATH": "/usr/bin", "JAVA_HOME": "/jdk"},
            normalize_fingerprint=lambda pin: pin, run=self.run_command, tandoor=Mock(), Blocked=Blocked)
        self.env = dict(GITHUB_SHA="a" * 40, VERSION_CODE="43", RELEASE_PR="42", VERSION_NAME="2.3.42",
                        GOOGLE_SERVICES_JSON=base64.b64encode(SERVICES).decode())

    def run_command(self, root, env, args, stage):
        return b"certificate" if stage == "certificate" else self.heads[root].encode()

    def build(self, **change):
        env = {k: v for k, v in dict(self.env, **change).items() if v is not None}
        with tempfile.TemporaryDirectory(dir=self.work) as work, patch.dict(os.environ, env, clear=True), \
                patch.dict(sys.modules, homesafe_release=self.driver), patch.object(sys, "path", sys.path.copy()), \
                patch.object(release, "checkout_model", side_effect=InterruptedError) as reached, \
                redirect_stdout(StringIO()) as out:
            with self.assertRaises(Exception) as raised:
                with patch.object(release, "protected_main"):
                    release.build(Path(work), self.workspace, False)
            left = [name for name in os.environ if name.startswith("ANDROID_") or name == "GOOGLE_SERVICES_JSON"]
        self.assertNotIn("private", out.getvalue())
        return reached.called and type(raised.exception) is InterruptedError, left

    def test_valid_inputs_reach_the_build_with_no_secret_left_in_the_environment(self):
        self.assertEqual(self.build(), (True, []))

    def test_missing_empty_or_wrong_inputs_never_build(self):
        other = base64.b64encode(b'{"client": [{"client_info": {"android_client_info": '
                                 b'{"package_name": "com.meticulouscreations.homesafe.debug"}}}]}').decode()
        for name in ("ANDROID_KEYSTORE_BASE64", "PLAY_SERVICE_ACCOUNT_JSON", "UPLOAD_CERT_SHA256",
                     *release.RELEASE_SIGNING.values()):
            with self.subTest(name=name):
                self.assertFalse(self.build(**{name: "private"})[0])
        for change in ({"GOOGLE_SERVICES_JSON": other}, {"GOOGLE_SERVICES_JSON": None},
                       {"GOOGLE_SERVICES_JSON": ""}, {"GITHUB_SHA": "b" * 40}):
            with self.subTest(change):
                self.assertFalse(self.build(**change)[0])
        self.driver.tandoor.assert_not_called()

    def test_the_build_has_no_key_and_makes_none(self):
        run = Mock(side_effect=self.run_command)
        built = []

        def checkout(driver, app, project, env, sha):
            (project / "androidApp").mkdir(parents=True)

        def candidate(driver, work, project, env):
            built.append(env)
            self.assertFalse([path for path in work.rglob("*") if path.suffix in (".p12", ".jks")])
            return project / "a-unsigned.aab"
        for name, extra in (("clean", {}), ("a key in the tools' environment", {"ANDROID_KEYSTORE_FILE": "/private"})):
            self.driver.sanitized_env = lambda work: {"PATH": "/usr/bin", "JAVA_HOME": "/jdk", **extra}
            built.clear()
            with (self.subTest(name), tempfile.TemporaryDirectory(dir=self.work) as work, patch.dict(os.environ, self.env, clear=True),
                  patch.dict(sys.modules, homesafe_release=self.driver), patch.object(sys, "path", sys.path.copy()),
                  patch.object(self.driver, "run", run), patch.object(release, "protected_main"),
                  patch.object(release, "checkout_model", checkout), patch.object(release, "check_release_model"),
                  patch.object(release, "build_candidate", candidate), patch.object(release, "throwaway") as throwaway,
                  patch.object(release, "stage_unsigned") as staged, redirect_stdout(StringIO())):
                if extra:
                    with self.assertRaises(ValueError):
                        release.build(Path(work), self.workspace, False)
                    self.assertEqual(built, [])
                    continue
                release.build(Path(work), self.workspace, False)
                staged.assert_called_once()
                throwaway.assert_not_called()
            self.assertFalse(built[0].keys() & set(release.RELEASE_SIGNING.values()))
            self.assertEqual(built[0]["ORG_GRADLE_PROJECT_versionCode"], "43")
        self.assertEqual({call.args[3] for call in run.call_args_list}, {"checkout", "engine"})

    def test_another_engine_revision_never_builds(self):
        self.heads[self.workspace / "tandoor/engine"] = "f" * 40
        self.assertFalse(self.build()[0])


class HandoffTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.folder = self.root / "handoff"
        bundle = self.root / "built.aab"
        with ZipFile(bundle, "w") as archive:
            archive.writestr("base/dex/classes.dex", b"payload")
        with ZipFile(self.root / "linked.ap_", "w") as archive:
            archive.writestr("res/raw/data", b"private")
            archive.writestr("resources.pb", b"private")
        reports = [self.root / name for name in ("mapping.txt", "configuration.txt", "seeds.txt")]
        for path, data in zip(reports, ("mapping", "# private\n-keep class Example", "Example")):
            path.write_text(data)
        self.driver = SimpleNamespace(_locate_r8_reports=lambda *_: reports, run=self.run_command)
        output = self.root / "output"
        with patch.dict(os.environ, GITHUB_OUTPUT=str(output)):
            release.stage_unsigned(self.driver, bundle, self.folder)
        outputs = dict(line.split("=") for line in output.read_text().splitlines())
        self.env = {"BUNDLE_SHA256": outputs["bundle"], "REPORTS_SHA256": outputs["reports"]}

    @staticmethod
    def run_command(root, env, args, stage):
        return subprocess.run(args, cwd=root, env=env, capture_output=True, check=True, timeout=30).stdout

    def test_a_bundle_with_a_signature_is_not_handed_over(self):
        for name in ("META-INF/MANIFEST.MF", "meta-inf/TEMP.SF"):
            bundle = self.root / "signed.aab"
            with ZipFile(bundle, "w") as archive:
                archive.writestr("base/dex/classes.dex", b"payload")
                archive.writestr(name, b"signature")
            output = self.root / "none"
            with patch.dict(os.environ, GITHUB_OUTPUT=str(output)), self.assertRaises(ValueError):
                release.stage_unsigned(self.driver, bundle, Path(tempfile.mkdtemp(dir=self.root)) / "handoff")
            self.assertFalse(output.exists())

    def test_only_public_data_crosses_the_boundary(self):
        self.assertEqual({p.name for p in self.folder.iterdir()},
                         {"unsigned.aab", "mapping.txt", "configuration.txt", "seeds.txt", "linked.json"})
        with ZipFile(self.folder / "unsigned.aab") as archive:
            self.assertEqual(archive.namelist(), ["base/dex/classes.dex"])
            self.assertEqual(archive.read("base/dex/classes.dex"), b"payload")
        self.assertEqual(json.loads((self.folder / "linked.json").read_bytes()), ["res/raw/data"])
        for path in self.folder.iterdir():
            self.assertNotIn(b"private", path.read_bytes())
        self.assertEqual(hashlib.sha256((self.folder / "unsigned.aab").read_bytes()).hexdigest(),
                         self.env["BUNDLE_SHA256"])

    def test_changed_missing_or_extra_files_never_reach_the_key(self):
        with patch.dict(os.environ, self.env), patch.object(release, "sign") as sign, redirect_stdout(StringIO()):
            for path in list(self.folder.iterdir()):
                original = path.read_bytes()
                path.write_bytes(original + b"changed")
                with self.subTest(path=path.name), self.assertRaises(ValueError):
                    release.sign_verified(self.root, self.root, False)
                path.unlink()
                with self.assertRaises(ValueError):
                    release.sign_verified(self.root, self.root, False)
                path.write_bytes(original)
            (self.folder / "other").touch()
            with self.assertRaises(ValueError):
                release.sign_verified(self.root, self.root, False)
            sign.assert_not_called()

    def test_signer_cannot_change_the_payload(self):
        (self.root / "app").mkdir()
        (self.root / "app/gradle.properties").write_text("appVersionBase=2.3\n")
        with ZipFile(self.folder / "unsigned.aab") as archive:
            original = archive.read("base/dex/classes.dex")

        def substitute(driver, work, env, unsigned, candidate, rehearsal):
            with ZipFile(candidate, "w") as archive:
                archive.writestr("base/dex/classes.dex", original + b"changed")
            return "0" * 64
        with patch.dict(os.environ, self.env, GITHUB_RUN_NUMBER="42"), redirect_stdout(StringIO()), \
                patch.object(release, "setup", return_value=(self.driver, {})), \
                patch.object(release, "sign", side_effect=substitute) as sign, \
                patch.object(release, "verify_bundle") as verify, self.assertRaises(ValueError):
            release.sign_verified(self.root, self.root, True)
        sign.assert_called_once()
        verify.assert_not_called()

    def test_wrong_upload_certificate_or_missing_credentials_block_signing_and_remove_store(self):
        env = dict(ANDROID_KEYSTORE_BASE64=base64.b64encode(b"store").decode(), ANDROID_KEY_ALIAS="upload",
                   ANDROID_KEYSTORE_PASSWORD="password", ANDROID_KEY_PASSWORD="password", UPLOAD_CERT_SHA256="0" * 64)
        driver = SimpleNamespace(run=Mock(return_value=b"certificate"), normalize_fingerprint=lambda pin: pin)
        for change in ({}, *({key: ""} for key in env)):
            with self.subTest(change=change), patch.dict(os.environ, dict(env, **change)), redirect_stdout(StringIO()):
                with self.assertRaises(ValueError):
                    release.sign(driver, self.root, {"JAVA_HOME": "/jdk"}, "in", "out", False)
                self.assertFalse((self.root / "upload.jks").exists())
        self.assertEqual({call.args[-1] for call in driver.run.call_args_list}, {"certificate"})

    @unittest.skipUnless(os.environ.get("JAVA_HOME"), "requires a configured JDK")
    def test_jdk_signs_the_unchanged_payload_and_discards_the_throwaway_key_before_checks(self):
        (self.root / "app").mkdir()
        (self.root / "app/gradle.properties").write_text("appVersionBase=2.3\n")
        java = Path(os.environ["JAVA_HOME"])
        env = dict(JAVA_HOME=str(java), PATH=os.environ["PATH"], HOME=str(self.root))
        with patch.dict(os.environ, self.env, GITHUB_RUN_NUMBER="42"), redirect_stdout(StringIO()), \
                patch.object(release, "setup", return_value=(self.driver, env)), \
                patch.object(release, "verify_bundle") as verify, patch.object(release, "check_contents") as contents:
            signed = release.sign_verified(self.root, self.root, True)
        verify.assert_called_once()
        self.assertEqual(verify.call_args.kwargs["expected_version_code"], 43)
        self.assertEqual(verify.call_args.kwargs["expected_version_name"], "2.3.42")
        contents.assert_called_once_with(self.driver, signed, release.synthetic_services())
        self.assertFalse((self.root / "throwaway.p12").exists())
        self.run_command(self.root, env, [str(java / "bin/jarsigner"), "-verify", str(signed)], "verify")
        with ZipFile(signed) as archive:
            self.assertIn("META-INF/HOMESAFE.RSA", archive.namelist())
            self.assertEqual(archive.read("base/dex/classes.dex"), b"payload")


def profile(classes, methods):
    body = b"".join(struct.pack("<HHIII", len(name), classes, methods, 0, 9) + name
                    for name in (b"classes.dex", b"classes2.dex"))
    packed = zlib.compress(body)
    return b"pro\x00010\x00" + struct.pack("<BII", 2, len(body), len(packed)) + packed


class ContentsTest(unittest.TestCase):
    """One bundle that passes, then one change at a time."""

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.bundle = Path(scratch.name) / "app.aab"
        self.dex = [b"dex r8-map-id-" + b"a" * 64] * 2
        self.map = b"# compiler: R8\n# pg_map_id: " + b"a" * 64 + b"\n"
        self.meta = dict.fromkeys(release.R8_WORK, True)
        self.profile = profile(3, 40)
        self.linked, self.kept = ("res/raw/used.xml", "res/raw/unused.xml"), ("res/raw/used.xml",)
        self.strings = {"gcm_defaultSenderId": "123", "project_id": "home",
                        "google_app_id": "1:123:android:release", "google_api_key": "key-release"}
        self.changes = []

    def inspect(self, bundle, side):
        strings = {(index, name): (None, (((2, 2, ((4, 2, b"\n" + bytes([len(value)]) + value.encode()),)),),), ())
                   for index, (name, value) in enumerate(self.strings.items())}
        return {"r8_meta": self.meta, "proguard_map_bytes": self.map, "has_profile": self.profile is not None,
                "resource_tables": {"base": {release.PACKAGE: (127, {"string": (1, strings)})}},
                "identity": {"tree": None}}

    def check(self, label=None):
        with ZipFile(self.bundle, "w") as archive:
            for index, data in enumerate(self.dex):
                archive.writestr(f"base/dex/classes{index}.dex", data)
            archive.writestr("prof", self.profile or b"")
            for name in self.kept:
                archive.writestr("base/" + name, b"")
        (self.bundle.parent / "linked.json").write_text(json.dumps(self.linked))
        driver = SimpleNamespace(inspect_aab=self.inspect, PROFILE_ENTRY="prof")
        with redirect_stdout(StringIO()) as out, patch.object(release, "manifest_tree"), \
                patch.object(release_manifest, "differences", return_value=self.changes):
            if label is None:
                check_contents(driver, self.bundle, SERVICES)
            else:
                with self.assertRaisesRegex(ValueError, "^release blocked$"):
                    check_contents(driver, self.bundle, SERVICES)
        self.assertEqual(out.getvalue().splitlines()[-1:], [] if label is None else [f"bundle.{label}"])
        return out.getvalue()

    def test_complete_bundle(self):
        self.check()

    def test_r8_did_all_its_work_and_the_mapping_belongs_to_the_dex(self):
        for name in release.R8_WORK:
            for value in (False, None):
                with self.subTest(name=name), patch.dict(self.meta, {name: value}):
                    self.check("r8")
        for change in ({"dex": []}, {"dex": [self.dex[0], b"dex"]}, {"map": self.map.replace(b"a", b"b")}, {"map": b""}):
            with self.subTest(change), patch.multiple(self, **change):
                self.check("r8")

    def test_profile_is_present_and_not_empty(self):
        for value in (None, profile(0, 0), b""):
            with self.subTest(value), patch.object(self, "profile", value):
                self.check("profile")

    def test_unused_resources_are_gone(self):
        for kept in ((), self.linked, ("res/raw/other.xml",)):
            with self.subTest(kept), patch.object(self, "kept", kept):
                self.check("resources")

    def test_firebase_values_are_the_release_clients(self):
        for name, value in (("google_app_id", "1:123:android:debug"), ("google_api_key", "key-debug"),
                            ("project_id", "other"), ("gcm_defaultSenderId", "1234")):
            with self.subTest(name), patch.dict(self.strings, {name: value}):
                self.check("services")
            with self.subTest(name, missing=True), patch.dict(self.strings):
                del self.strings[name]
                self.check("services")

    def test_manifest_changes_are_named(self):
        self.changes = ["+ uses-permission android.permission.CAMERA"]
        self.assertIn(self.changes[0], self.check("manifest"))


class ManifestTest(unittest.TestCase):
    XML = """<manifest package="com.meticulouscreations.homesafe.preview">
      <uses-permission name="android.permission.INTERNET"/>
      <permission name="com.meticulouscreations.homesafe.preview.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION"/>
      <application><meta-data name="ignored" exported="true"/>
        <activity name="com.meticulouscreations.homesafe.Main" exported="true"/>
        <activity-alias name="com.meticulouscreations.homesafe.Icon" enabled="false" exported="true"/>
        <service name="com.meticulouscreations.homesafe.Push" exported="false"/>
        <service name="library.Private"/>
        <receiver name="library.Open" exported="true" permission="android.permission.DUMP"/>
      </application></manifest>"""
    LINES = ["uses-permission android.permission.INTERNET",
             "permission ${applicationId}.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION",
             "activity com.meticulouscreations.homesafe.Main exported",
             "activity-alias com.meticulouscreations.homesafe.Icon disabled exported",
             "service com.meticulouscreations.homesafe.Push",
             "receiver library.Open exported android.permission.DUMP"]

    def differences(self, xml):
        with tempfile.NamedTemporaryFile("w") as pinned:
            pinned.write("# note\n" + "\n".join(self.LINES))
            pinned.flush()
            with patch.object(release_manifest, "EXPECTED", Path(pinned.name)):
                return release_manifest.differences(ET.fromstring(xml))

    def test_only_a_changed_surface_differs(self):
        self.assertEqual(self.differences(self.XML), [])
        self.assertEqual(self.differences(self.XML.replace(".preview", "")), [])
        self.assertEqual(self.differences(self.XML.replace("library.Private", "library.Renamed")), [])
        for old, new, expected in (
            ('"android.permission.INTERNET"', '"android.permission.CAMERA"',
             ["- uses-permission android.permission.INTERNET", "+ uses-permission android.permission.CAMERA"]),
            ('"library.Private"', '"library.Private" exported="true"', ["+ service library.Private exported"]),
            (' permission="android.permission.DUMP"', "",
             ["- receiver library.Open exported android.permission.DUMP", "+ receiver library.Open exported"]),
            ('<service name="com.meticulouscreations.homesafe.Push" exported="false"/>', "",
             ["- service com.meticulouscreations.homesafe.Push"]),
        ):
            with self.subTest(new):
                self.assertEqual(self.differences(self.XML.replace(old, new)), expected)

    def test_unprintable_names_block(self):
        with self.assertRaises(ValueError):
            self.differences(self.XML.replace("library.Open", "a&#10;::error::b"))


class VerificationTest(unittest.TestCase):
    def setUp(self):
        self.driver = SimpleNamespace(Blocked=Blocked, qualify=Mock())
        environment = patch.dict(os.environ, RUNNER_TEMP="/private/runner")
        environment.start()
        self.addCleanup(environment.stop)
        self.checks = {"identity_matched": True, "signing_verified_and_pinned": True,
                       "debug_cert_rejected": True, "debuggable_false": True,
                       "baseline_profile_present": True, "bundletool": {"devices": 2, "apks": 4}}
        self.result = {"ok": True, "scope": "static-aab-qualification", "checks": self.checks}
        self.driver.qualify.return_value = self.result
        self.options = dict(expected_cert_sha256="private-pin", expected_package="private-package",
                            expected_version_code=43, expected_version_name="2.3.42", env={})

    def verify(self):
        verify_bundle(self.driver, Path("/build/app.aab"), **self.options)

    def assertFailure(self, category, error=None):
        self.driver.qualify.side_effect = error
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err), self.assertRaises(Exception) as raised:
            self.verify()
        if error is not None:
            self.assertIs(raised.exception, error)
        self.assertEqual(out.getvalue(), f"verification.{category}\n")
        self.assertEqual(err.getvalue(), "")

    def test_success_preserves_qualification_arguments(self):
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            self.verify()
        self.assertEqual(out.getvalue() + err.getvalue(), "")
        self.driver.qualify.assert_called_once_with(
            Path("/build/app.aab"), Path("/build/app.aab"), reference_r8=Path("/build"), candidate_r8=Path("/build"),
            expected_abis=("arm64-v8a", "armeabi-v7a", "x86", "x86_64"),
            bundletool=Path("/private/runner/bundletool.jar"), **self.options
        )

    def test_split_report_requires_two_devices_and_at_least_four_matched_pairs(self):
        for report in (None, {}, [], {"devices": 2}, {"apks": 4},
                       {"devices": 2, "apks": 4, "error": "private"},
                       *({"devices": d, "apks": 4} for d in (True, 1, 3, "2", 2.0)),
                       *({"devices": 2, "apks": a} for a in (True, -1, 0, 3, "private", 4.0))):
            with self.subTest(report=report):
                self.checks["bundletool"] = report
                self.assertFailure("invalid-report")
        self.checks["bundletool"] = {"devices": 2, "apks": 7}
        self.verify()

    def test_fixed_categories_discard_counts_and_details(self):
        for category, reason in (
            ("bundletool", "bundletool SHA-256 mismatch"),
            ("bundletool", "split signer differs (private 123)"),
            ("bundletool", "APK splits, launchers or native libraries differ"),
            ("signer", "candidate AAB signing certificate fingerprint does not match expected"),
            ("signer", "unsigned manifest entries in reference AAB (count=123)"),
            ("identity", "AAB identity differs (versionCode)"),
            ("manifest", "AAB decoded manifest differs"),
            ("profile", "baseline profile does not match DEX checksums in candidate AAB"),
            ("r8", "candidate r8.json dexFiles does not match AAB DEX payload"),
            ("r8", "R8 mapping classes differ (only_gradle=987 only_tandoor=321)"),
            ("dex", "AAB DEX version differs"),
            ("resources", "AAB resource table differs (private:changed=123)"),
            ("bundle-config", "AAB BundleConfig.pb semantics differ"),
            ("modules", "AAB module inventory differs (gradle=98 tandoor=99)"),
            ("native", "AAB native library payload differs (count=123)"),
            ("assets", "AAB assets.pb metadata differs"),
            ("services", "AAB service loader entries differ (count=123)"),
            ("services", "service loader provider missing from candidate DEX"),
            ("services", "service loader provider missing from reference DEX"),
            ("dependencies", "AAB dependencies.pb library digests differ (count=123)"),
            ("app-metadata", "AAB app-metadata.properties differs"),
            ("payload", "AAB payload inventory differs (private=123)"),
        ):
            with self.subTest(category=category):
                self.assertFailure(category, Blocked(reason))

    def test_unrecognized_or_malformed_exception_stays_private(self):
        for error in (Blocked(), Blocked(None), Blocked({}), Blocked("private", "pin"),
                      Blocked("manifest\n::error::private"), Blocked("private\x00signer"),
                      Blocked("private-password"), OSError("/private/r8.json"), RuntimeError("signer")):
            self.assertFailure("other", error)

    def test_diagnostics_or_unspecified_scope_cannot_qualify(self):
        self.result.pop("scope")
        self.assertFailure("invalid-report")
        self.result["scope"] = "static-aab-diagnostics-only"
        self.assertFailure("invalid-report")

    def test_invalid_report_fails_without_outputting_values(self):
        for result in (None, "private", {}, [], {"ok": False}, {"ok": 1}, {"ok": True, "checks": []}):
            self.driver.qualify.return_value = result
            self.assertFailure("invalid-report")

    def test_each_required_check_must_be_present_and_true(self):
        for key in self.checks:
            checks = self.checks.copy()
            del checks[key]
            self.driver.qualify.return_value = dict(self.result, checks=checks)
            with self.subTest(key=key, missing=True):
                self.assertFailure("invalid-report")
            for value in (False, 1, "private"):
                with self.subTest(key=key, value=value):
                    checks[key] = value
                    self.assertFailure("invalid-report")
