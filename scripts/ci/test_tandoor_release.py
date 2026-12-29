"""Synthetic candidate checks. No signing tools or credentials required."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
import json
import os
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts.ci.tandoor_release import (
    ReleaseVersion, build_candidate, check_release_signing, ci_version, ci_version_inputs,
    representative_version, verify_bundles, version_preflight,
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
        self.assertEqual(version.env, {"ORG_GRADLE_PROJECT_versionCode": "2", "ORG_GRADLE_PROJECT_releasePr": "1"})

    def test_without_pr_uses_plain_base(self):
        version = ReleaseVersion(self.project, 42)
        self.assertEqual(version.name, "2.4")
        self.assertEqual(version.flags, ["-PversionCode=42"])
        self.assertEqual(version.env, {"ORG_GRADLE_PROJECT_versionCode": "42"})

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


class SigningModelTest(unittest.TestCase):
    def setUp(self):
        self.file = Mock()
        self.store = Path("/private/work/upload.jks")
        self.alias = "Private Alias"
        self.release = {"name": "release", "signing": "release"}
        self.android = {"buildTypes": [{"name": "debug", "signing": "debug"}, self.release],
                        "keys": {"debug": "/private/debug.ks", "release": str(self.store)}}
        self.signing = {"file": str(self.store), "alias": self.alias}
        self.app = {"path": ":androidApp", "variant": "release", "android": self.android,
                    "effective": {"signing": self.signing}}
        self.version = SimpleNamespace(code=43, name="2.3.42")
        for values in (self.android, self.app["effective"]):
            values.update(versionCode=43, versionName="2.3.42")
        self.modules = [{"path": ":shared"}, self.app]

    def check(self, label=None):
        self.file.read_bytes.return_value = json.dumps({"modules": self.modules}).encode()
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            if label is None:
                check_release_signing(self.file, self.store, self.alias, self.version)
            else:
                with self.assertRaisesRegex(ValueError, "^comparison blocked$"):
                    check_release_signing(self.file, self.store, self.alias, self.version)
        self.assertEqual(out.getvalue(), "" if label is None else f"model.signing.{label}\n")
        self.assertEqual(err.getvalue(), "")

    def test_release_config_and_effective_selection_match(self):
        self.check()

    def test_requires_exact_declared_and_effective_version(self):
        for values in (self.android, self.app["effective"]):
            for key, invalid in (("versionCode", (1, "43", 43.0, True)), ("versionName", ("2.3", "2.3.42-preview", None))):
                original = values.pop(key)
                self.check("version")
                for value in invalid:
                    values[key] = value
                    self.check("version")
                values[key] = original

    def test_requires_one_release_app(self):
        self.modules.append(self.app)
        self.check("variant")
        self.modules.pop()
        self.app["variant"] = "debug"
        self.check("variant")
        self.modules.pop()
        self.check("variant")

    def test_missing_or_malformed_model(self):
        for value in (OSError("/private/model"), b"::error::private", b'{"modules":null}'):
            self.file.read_bytes.side_effect = [value]
            self.check("variant")

    def test_debug_fallback_and_unsigned_release(self):
        for config in ("debug", None):
            self.release["signing"] = config
            self.check("config")
        del self.release["signing"]
        self.check("config")

    def test_requires_both_store_paths(self):
        for entry, key in ((self.android["keys"], "release"), (self.signing, "file")):
            for value in ("upload.jks", "/private/other.jks", None):
                entry[key] = value
                self.check("store")
            del entry[key]
            self.check("store")
            entry[key] = str(self.store)
        self.app["effective"]["signing"] = None
        self.check("store")

    def test_missing_or_changed_alias(self):
        self.signing["alias"] = "::error::private"
        self.check("alias")
        del self.signing["alias"]
        self.check("alias")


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
        self.bundle = self.project / "private.aab"
        self.bundle.touch()
        self.report = {"signed": True, "bundle": str(self.bundle)}
        self.driver = SimpleNamespace(Blocked=Blocked, tandoor=Mock(return_value=self.report))
        self.signing = {"RELEASE_KEY_PASSWORD": "private-password"}

    def build(self):
        return build_candidate(self.driver, self.project, self.signing, self.lock, b"original", self.store)

    def assertBlocked(self, *codes):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err), self.assertRaises(Exception):
            self.build()
        self.assertEqual(out.getvalue().splitlines(), list(codes))
        self.assertEqual(err.getvalue(), "")

    def test_locked_success_removes_store(self):
        self.assertEqual(self.build(), self.bundle)
        self.assertFalse(self.store.exists())
        self.driver.tandoor.assert_called_once_with(
            self.project, self.signing, "build", "release", ":androidApp", "--bundle", "--once", "--locked"
        )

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

    def test_lock_changed_or_missing(self):
        self.lock.write_bytes(b"secret")
        self.assertBlocked("candidate.lock")
        self.lock.unlink()
        self.assertBlocked("candidate.lock")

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
