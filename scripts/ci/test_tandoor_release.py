"""Synthetic candidate checks. No signing tools or credentials required."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock

from scripts.ci.tandoor_release import build_candidate


class Blocked(Exception):
    pass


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
