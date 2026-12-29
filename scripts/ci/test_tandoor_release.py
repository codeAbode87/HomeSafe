"""Synthetic candidate checks. No signing tools or credentials required."""
import base64
from contextlib import redirect_stderr, redirect_stdout
import hashlib
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts.ci import tandoor_release as release
from scripts.ci.tandoor_release import (
    ReleaseVersion, build_candidate, check_release_model, checkout_model, ci_version, ci_version_inputs,
    representative_version, verify_bundles, verify_candidate, version_preflight,
)


class Blocked(Exception):
    pass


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
        self.assertEqual(version.flags, ["-PversionCode=2", "-PreleasePr=1"])
        self.assertEqual(version.env, {"ORG_GRADLE_PROJECT_versionCode": "2", "ORG_GRADLE_PROJECT_appVersionBase": "2.4.1"})

    def test_without_pr_uses_plain_base(self):
        version = ReleaseVersion(self.project, 42)
        self.assertEqual(version.name, "2.4")
        self.assertEqual(version.flags, ["-PversionCode=42"])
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


class CiVersionTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.project = Path(scratch.name)
        (self.project / "gradle.properties").write_text("appVersionBase=2.4\n")
        self.sha = "ab" * 20
        self.run = {"path": ".github/workflows/ci.yml", "head_branch": "main",
                    "head_sha": self.sha, "event": "push", "run_number": 300}
        self.pull = {"base": {"ref": "main"}, "number": 47,
                     "merge_commit_sha": self.sha, "merged_at": "2026-10-17T06:10:00Z"}
        self.runs = {"total_count": 1, "workflow_runs": [self.run]}
        self.pages = [[self.pull]]

    def inputs(self, offset=""):
        return ci_version_inputs(self.sha, self.runs, self.pages, offset)

    def test_ci_run_offset_merged_pr_and_preflight_handoff(self):
        for event, conclusion in (("push", None), ("workflow_dispatch", "failure")):
            self.run.update(event=event, conclusion=conclusion)
            self.runs.update(total_count=2, workflow_runs=[dict(self.run, event="pull_request"), self.run])
            output = self.project / "outputs"
            output.write_text("")
            (self.project / "runs.json").write_text(json.dumps(self.runs))
            (self.project / "pulls.json").write_text(json.dumps(self.pages))
            with patch.dict("os.environ", GITHUB_SHA=self.sha, GITHUB_RUN_NUMBER="99", OFFSET="22",
                            RUNNER_TEMP=str(self.project), GITHUB_OUTPUT=str(output)), patch.object(Path, "cwd", return_value=self.project):
                version_preflight()
                self.assertEqual(output.read_text(), f'version={{"sha":"{self.sha}","code":322,"pr":47}}\n')
                version = ci_version(self.project, json.loads(output.read_text().removeprefix("version=")))
            self.assertEqual((version.code, version.name), (322, "2.4.47"))
            self.assertEqual(version.flags, ["-PversionCode=322", "-PreleasePr=47"])

    def test_no_matching_merge_uses_base(self):
        for pages in ([[]], [[dict(self.pull, merged_at=None)], [dict(self.pull, base={"ref": "develop"})]]):
            self.pages = pages
            with patch.dict("os.environ", GITHUB_SHA=self.sha, RELEASE_PR="1000"):
                version = ci_version(self.project, self.inputs())
            self.assertEqual((version.code, version.name), (300, "2.4"))
            self.assertEqual(version.flags, ["-PversionCode=300"])

    def test_invalid_main_sha(self):
        for sha in (None, "a" * 39, "f" * 41, "g" * 40, self.sha + "\n"):
            with self.assertRaises(ValueError):
                ci_version_inputs(sha, self.runs, self.pages, "")

    def test_missing_ambiguous_or_truncated_ci_results(self):
        for records in (None, {}, {"total_count": 0, "workflow_runs": []},
                        {"total_count": 2, "workflow_runs": [self.run]},
                        {"total_count": True, "workflow_runs": [self.run]},
                        {"total_count": 2, "workflow_runs": [self.run, dict(self.run, event="workflow_dispatch")]}):
            self.runs = records
            with self.assertRaises(ValueError):
                self.inputs()

    def test_invalid_or_wrong_ci_run(self):
        for key, invalid in (("path", ["ci.yml", ".github/workflows/tandoor-release.yml"]),
                             ("event", ["pull_request", "", "schedule"]), ("head_branch", ["other"]),
                             ("head_sha", ["f" * 40]), ("run_number", [True, 0, -1, 3.2, "1", 2100000001])):
            for value in invalid + [None]:
                self.runs["workflow_runs"] = [dict(self.run, **{key: value})]
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    self.inputs()

    def test_bad_or_multiple_merged_prs(self):
        for pages in (None, [], [None], [[{}]], [[self.pull], [dict(self.pull, number=52)]],
                      [[dict(self.pull, merge_commit_sha="1" * 40)]], [[dict(self.pull, base={})]],
                      [[dict(self.pull, merged_at="invalid")]], [[dict(self.pull, number=True)]],
                      [[dict(self.pull, number=0)]], [[dict(self.pull, number="1")]],
                      [[{k: v for k, v in self.pull.items() if k != "merged_at"}]]):
            self.pages = pages
            with self.assertRaises(ValueError):
                self.inputs()

    def test_offset_and_play_limits(self):
        self.assertEqual(self.inputs("0")["code"], 300)
        self.assertEqual(self.inputs("2099999700")["code"], 2100000000)
        for offset in ("2099999701", "001", " 2", "3\n", "+2", "-1", "１", "2+3", None, True):
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                self.inputs(offset)

    def test_signed_version_has_no_synthetic_fallback(self):
        inputs = self.inputs()
        with patch.dict("os.environ", GITHUB_SHA=self.sha, GITHUB_RUN_NUMBER="99"):
            for data in (None, {}, {"code": 300, "sha": self.sha}, dict(inputs, sha="1" * 40),
                         dict(inputs, code=2100000001), dict(inputs, pr="47")):
                with self.assertRaises(ValueError):
                    ci_version(self.project, data)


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
                with self.assertRaisesRegex(ValueError, "^comparison blocked$"):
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
        self.bundle = self.project / "private.aab"
        self.bundle.touch()
        self.report = {"signed": True, "bundle": str(self.bundle)}
        self.driver = SimpleNamespace(Blocked=Blocked, tandoor=Mock(return_value=self.report))
        self.signing = {"ANDROID_KEY_PASSWORD": "private-password", "PATH": "/usr/bin"}

    def reset(self):
        """A new work folder and the Gradle launchers that a build removes."""
        self.work = Path(tempfile.mkdtemp(dir=self.project.parent))
        for name in release.WRAPPERS:
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"wrapper")

    def build(self):
        return build_candidate(self.driver, self.work, self.project, self.signing, self.store)

    def assertBlocked(self, *codes):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err), self.assertRaises(Exception):
            self.build()
        self.assertEqual(out.getvalue().splitlines(), list(codes))
        self.assertEqual(err.getvalue(), "")
        self.reset()

    def test_locked_success_removes_store(self):
        self.assertEqual(self.build(), self.bundle)
        self.assertFalse(self.store.exists())
        (project, env, *command), _ = self.driver.tandoor.call_args
        self.assertEqual((project, command),
                         (self.project, ["build", "release", ":androidApp", "--bundle", "--once", "--locked"]))
        self.assertEqual(env["ANDROID_KEY_PASSWORD"], "private-password")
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
        self.assertTrue(self.store.exists())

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

    def test_requires_boolean_signed_flag(self):
        for value in (False, 1, "private-password"):
            self.report["signed"] = value
            self.assertBlocked("candidate.signed")
        del self.report["signed"]
        self.assertBlocked("candidate.signed")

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

    def test_cleanup_failure_blocks_comparison(self):
        self.store.unlink()
        self.assertBlocked("candidate.cleanup")


class BuildVerifiedTest(unittest.TestCase):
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
            sanitized_env=lambda work: {"PATH": "/usr/bin", "JAVA_HOME": "/jdk"}, checkout=Mock(),
            normalize_fingerprint=lambda pin: pin, run=self.run_command, tandoor=Mock(), Blocked=Blocked)
        services = {"client": [{"client_info": {"android_client_info": {
            "package_name": "com.meticulouscreations.homesafe"}}}]}
        self.env = dict(GITHUB_SHA="a" * 40, UPLOAD_CERT_SHA256=hashlib.sha256(b"certificate").hexdigest(),
                        ANDROID_KEY_ALIAS="upload", ANDROID_KEYSTORE_PASSWORD="private", ANDROID_KEY_PASSWORD="private",
                        ANDROID_KEYSTORE_BASE64=base64.b64encode(b"store").decode(),
                        GOOGLE_SERVICES_JSON=base64.b64encode(json.dumps(services).encode()).decode())

    def run_command(self, root, env, args, stage):
        return b"certificate" if stage == "certificate" else self.heads[root].encode()

    def build(self, **change):
        env = {k: v for k, v in dict(self.env, **change).items() if v is not None}
        with tempfile.TemporaryDirectory(dir=self.work) as work, patch.dict(os.environ, env, clear=True), \
                patch.dict(sys.modules, homesafe_release=self.driver), patch.object(sys, "path", sys.path.copy()), \
                patch.object(release, "checkout_model", side_effect=InterruptedError) as reached, \
                redirect_stdout(StringIO()) as out:
            with self.assertRaises(Exception) as raised:
                release.build_verified(Path(work), self.workspace, lambda app: ReleaseVersion(app, 43, 42))
            left = [name for name in os.environ if name.startswith("ANDROID_") or name == "GOOGLE_SERVICES_JSON"]
        self.assertNotIn("private", out.getvalue())
        return reached.called and type(raised.exception) is InterruptedError, left

    def test_valid_inputs_reach_the_build_with_no_secret_left_in_the_environment(self):
        self.assertEqual(self.build(), (True, []))

    def test_missing_empty_or_wrong_inputs_never_build(self):
        other = base64.b64encode(b'{"client": [{"client_info": {"android_client_info": '
                                 b'{"package_name": "com.meticulouscreations.homesafe.debug"}}}]}').decode()
        for name in ("ANDROID_KEYSTORE_BASE64", "ANDROID_KEYSTORE_PASSWORD", "ANDROID_KEY_ALIAS",
                     "ANDROID_KEY_PASSWORD", "GOOGLE_SERVICES_JSON", "UPLOAD_CERT_SHA256"):
            for value in (None, ""):
                with self.subTest(name=name, value=value):
                    self.assertFalse(self.build(**{name: value})[0])
        for change in ({"GOOGLE_SERVICES_JSON": other}, {"UPLOAD_CERT_SHA256": "0" * 64}, {"GITHUB_SHA": "b" * 40}):
            with self.subTest(change):
                self.assertFalse(self.build(**change)[0])
        self.driver.checkout.assert_not_called()
        self.driver.tandoor.assert_not_called()

    def test_another_engine_revision_never_builds(self):
        self.heads[self.workspace / "tandoor/engine"] = "f" * 40
        self.assertFalse(self.build()[0])


class CandidateIdentityTest(unittest.TestCase):
    """The finished bundle is checked by itself, whatever Gradle's looks like."""

    def setUp(self):
        self.identity = {"package": "app", "version_code": 43, "version_name": "2.3.42"}
        self.driver = SimpleNamespace(verify_aab_signing=Mock(),
                                      inspect_aab=Mock(side_effect=lambda *_: {"identity": self.identity}))

    def verify(self, label=None):
        with redirect_stdout(StringIO()) as out:
            if label is None:
                verify_candidate(self.driver, "bundle", "pin", "app", SimpleNamespace(code=43, name="2.3.42"), {})
            else:
                with self.assertRaisesRegex(ValueError, "^comparison blocked$"):
                    verify_candidate(self.driver, "bundle", "pin", "app", SimpleNamespace(code=43, name="2.3.42"), {})
        self.assertEqual(out.getvalue(), "" if label is None else f"candidate.{label}\n")

    def test_signer_and_identity(self):
        self.verify()
        self.driver.verify_aab_signing.assert_called_once_with("bundle", {}, "pin", "candidate")
        for key, invalid in (("package", ("app.debug", None)), ("version_code", (1, "43", 43.0, None)),
                             ("version_name", ("2.3", "2.3.42-preview", None))):
            for value in invalid:
                with self.subTest(key=key, value=value), patch.dict(self.identity, {key: value}):
                    self.verify("identity")
        self.driver.verify_aab_signing.side_effect = Blocked("private fingerprint")
        self.verify("signer")


class ReleaseWorkflowTest(unittest.TestCase):
    def test_pinned_bundletool_precedes_signing_inputs(self):
        workflow = Path(__file__).resolve().parents[2] / ".github/workflows/tandoor-release.yml"
        preparation, separator, _ = workflow.read_text().partition("${{ secrets.")
        self.assertTrue(separator)
        self.assertIn('cd "$RUNNER_TEMP"', preparation)
        self.assertIn("--retry 3", preparation)
        self.assertIn("--output bundletool.jar https://github.com/google/bundletool/releases/download/"
                      "1.18.3/bundletool-all-1.18.3.jar", preparation)
        self.assertIn("a099cfa1543f55593bc2ed16a70a7c67fe54b1747bb7301f37fdfd6d91028e29"
                      "  bundletool.jar' | sha256sum --check", preparation)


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
                            expected_version_code=43, expected_version_name="2.3.42",
                            reference_r8="private-ref", candidate_r8="private-candidate", env={})

    def verify(self):
        verify_bundles(self.driver, "reference", "candidate", **self.options)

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
            "reference", "candidate", bundletool=Path("/private/runner/bundletool.jar"), **self.options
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
            ("compression", "AAB ZIP compression differs ({'private': 9})"),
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
