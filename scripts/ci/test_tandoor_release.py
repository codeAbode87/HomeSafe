"""Synthetic candidate checks. No signing tools or credentials required."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
import json
import tempfile
import unittest
from unittest.mock import Mock

from scripts.ci.tandoor_release import build_candidate, check_release_signing, verify_bundles


class Blocked(Exception):
    pass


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
        self.modules = [{"path": ":shared"}, self.app]

    def check(self, label=None):
        self.file.read_bytes.return_value = json.dumps({"modules": self.modules}).encode()
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            if label is None:
                check_release_signing(self.file, self.store, self.alias)
            else:
                with self.assertRaisesRegex(ValueError, "^comparison blocked$"):
                    check_release_signing(self.file, self.store, self.alias)
        self.assertEqual(out.getvalue(), "" if label is None else f"model.signing.{label}\n")
        self.assertEqual(err.getvalue(), "")

    def test_release_config_and_effective_selection_match(self):
        self.check()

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

    def test_isolated_jdk_signing_categories(self):
        for label in ("signing-store", "signing-entry", "signing-certificate", "signing-operation"):
            with self.subTest(label=label):
                self.driver.tandoor.side_effect = Blocked(
                    f"build: gaps=0 order=0 errors={{'{label}': 876, '{label}-private': 1}} failed={{'sign': 1}}"
                )
                self.assertBlocked("candidate.build", "candidate.build.error." + label, "candidate.build.step.sign")

    def test_bundle_step_classified_as_other_by_driver(self):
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


class VerificationTest(unittest.TestCase):
    def setUp(self):
        self.driver = SimpleNamespace(Blocked=Blocked, qualify=Mock())
        self.options = dict(expected_cert_sha256="private-pin", expected_package="private-package",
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
        self.driver.qualify.return_value = {"ok": True, "checks": {"signing_verified_and_pinned": True}}
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            self.verify()
        self.assertEqual(out.getvalue() + err.getvalue(), "")
        self.driver.qualify.assert_called_once_with("reference", "candidate", **self.options)

    def test_fixed_categories_discard_counts_and_details(self):
        for category, reason in (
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

    def test_invalid_report_fails_without_outputting_values(self):
        for result in (None, "private", {}, [], {"ok": False}, {"ok": 1}, {"ok": True, "checks": []},
                       {"ok": True, "checks": {"signing_verified_and_pinned": 1}},
                       {"ok": True, "checks": {"signing_verified_and_pinned": "private"}}):
            self.driver.qualify.return_value = result
            self.assertFailure("invalid-report")
