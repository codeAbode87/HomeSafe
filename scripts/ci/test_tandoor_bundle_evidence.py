"""Synthetic fixture signatures, static diagnostics and split checks, without keys or a JVM."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from scripts.ci import tandoor_bundle_evidence as evidence
from scripts.ci.tandoor_preview import PUBLIC_DEBUG_CERT_SHA256, PLAY_UPLOAD_CERT_SHA256


def bundle(path, blocks=("FIXTURE.RSA",)):
    with ZipFile(path, "w") as archive:
        archive.writestr("META-INF/FIXTURE.SF", b"fixture")
        for block in blocks:
            archive.writestr("META-INF/" + block, b"fixture")
        archive.writestr("base/private", b"private bytes")


class BundleEvidence(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.env = dict(PATH="/tools", JAVA_HOME="/jdk", HOME="/home", TMPDIR="/tmp", UNRELATED="private")
        self.version = SimpleNamespace(code=42, name="1.0.8")
        self.grad, self.native = self.root / "gradle", self.root / "tandoor"
        self.reference = self.grad / "fixture.aab"
        self.candidate = self.native / "fixture.aab"
        for path in (self.reference, self.candidate):
            path.parent.mkdir()
            bundle(path)
        self.result = dict(ok=True, scope="static-aab-diagnostics-only", authorizes_qualification=False,
                           external_r8_checked=True, findings=[], summary={"baseline_profile_present": True,
                                                                    "abis": ["arm64-v8a", "x86_64"]})
        self.split = Mock(return_value={"devices": 2, "apks": 6})
        self.enterContext(patch.dict(sys.modules, homesafe_splits=SimpleNamespace(compare_splits=self.split)))
        self.enterContext(patch.dict(os.environ, TANDOOR_BUNDLETOOL="/tools/bundletool.jar"))
        self.driver = Mock()
        self.driver.SIG_SF_RE = re.compile(r"META-INF/([^/]+)\.SF")
        self.driver.SIG_BLOCK_RE = re.compile(r"META-INF/([^/]+)\.(RSA|DSA|EC)")
        self.driver.diagnose_aabs.return_value = self.result
        self.driver.parse_keytool_signers.return_value = [(PUBLIC_DEBUG_CERT_SHA256, True)]
        self.tools = self.enterContext(patch.object(subprocess, "run"))
        self.tools.return_value.stdout = b"private JDK output"

    def verify(self):
        evidence.verify(self.driver, self.reference, self.candidate, self.grad, self.native, self.version, self.env)

    def reject(self, stage, *categories):
        logs = StringIO()
        with redirect_stdout(logs), redirect_stderr(logs), self.assertRaises(ValueError) as caught:
            self.verify()
        self.assertEqual(logs.getvalue().splitlines(), ["fixture." + stage, *categories])
        self.assertEqual(str(caught.exception), f"Public bundle fixture failed during {stage}")

    def test_pinned_debug_signers_static_diagnostics_and_splits(self):
        self.verify()
        self.assertEqual(self.tools.call_count, 4)
        for invocation, (apk, tool, flags) in zip(self.tools.call_args_list, [
            (apk, tool, flags) for apk in (self.reference, self.candidate)
            for tool, flags in (("jarsigner", ["-verify"]), ("keytool", ["-printcert", "-jarfile"]))
        ]):
            command, = invocation.args
            self.assertEqual(command[0], Path("/jdk/bin") / tool)
            self.assertEqual(command[-len(flags)-1:], [*flags, apk])
            self.assertEqual(set(invocation.kwargs["env"]), {"PATH", "JAVA_HOME", "HOME", "TMPDIR"})
            self.assertEqual(invocation.kwargs["stdin"], subprocess.DEVNULL)
            self.assertEqual(invocation.kwargs["stdout"], subprocess.PIPE)
            self.assertEqual(invocation.kwargs["stderr"], subprocess.STDOUT)
            self.assertTrue(invocation.kwargs["check"])
        self.assertEqual(self.driver.check_jarsigner_output.call_count, 2)
        self.assertEqual(self.driver.parse_keytool_signers.call_count, 2)
        self.driver.diagnose_aabs.assert_called_once_with(
            self.reference, self.candidate, reference_r8=self.grad, candidate_r8=self.native,
            expected_package="com.meticulouscreations.homesafe", expected_version_code=42,
            expected_version_name="1.0.8", allow_unsigned=False)
        self.split.assert_called_once_with(
            self.reference, self.candidate, bundletool=Path("/tools/bundletool.jar"),
            expected_package="com.meticulouscreations.homesafe", expected_version_code=42,
            expected_abis=["arm64-v8a", "x86_64"], env=self.env)
        self.driver.qualify.assert_not_called()
        self.driver.verify_aab_signing.assert_not_called()

    def test_any_other_signer_or_duplicate_signer_blocks_both_sides(self):
        valid = [(PUBLIC_DEBUG_CERT_SHA256, True)]
        for invalid in ([], valid * 2, [(PLAY_UPLOAD_CERT_SHA256, False)], [("0" * 64, True)]):
            self.driver.parse_keytool_signers.side_effect = [invalid]
            self.reject("signer.gradle")
            self.driver.parse_keytool_signers.side_effect = [valid, invalid]
            self.reject("signer.tandoor")
        self.driver.diagnose_aabs.assert_not_called()
        self.split.assert_not_called()

    def test_tool_failure_policy_warning_and_ambiguous_block(self):
        self.tools.side_effect = subprocess.CalledProcessError(1, "private path")
        self.reject("signer.gradle")
        self.tools.side_effect = None
        self.driver.check_jarsigner_output.side_effect = [None, RuntimeError("private warning")]
        self.reject("signer.tandoor")
        self.driver.check_jarsigner_output.side_effect = None
        for blocks in ((), ("OTHER.RSA",), ("FIXTURE.RSA", "FIXTURE.EC")):
            bundle(self.reference, blocks)
            self.reject("signer.gradle")
        self.driver.diagnose_aabs.assert_not_called()
        self.split.assert_not_called()

    def test_reject_incomplete_or_qualifying_diagnostics(self):
        for changes in (dict(ok=1), dict(scope="static-aab-qualification"), dict(authorizes_qualification=0),
                        dict(authorizes_qualification=True), dict(external_r8_checked=False),
                        dict(findings=[{"message": "private finding"}]), dict(summary={}),
                        dict(summary={"baseline_profile_present": False})):
            self.driver.diagnose_aabs.return_value = {**self.result, **changes}
            self.reject("static")
        self.driver.diagnose_aabs.side_effect = RuntimeError("private diagnostic")
        self.reject("static")

        self.split.assert_not_called()

    def test_requires_both_device_abis_and_forwards_the_full_inventory(self):
        summary = self.result["summary"]
        del summary["abis"]
        self.reject("static")
        for invalid in (None, "arm64-v8a", [1], [""], [], ["arm64-v8a"], ["x86_64"],
                        ["arm64-v8a", "x86_64", "x86_64"]):
            summary["abis"] = invalid
            self.reject("static")
        self.split.assert_not_called()
        summary["abis"] = ["arm64-v8a", "armeabi-v7a", "x86_64"]
        self.verify()
        self.assertEqual(self.split.call_args.kwargs["expected_abis"], summary["abis"])

    def test_missing_tool_incomplete_split_reports_and_tool_failure_are_redacted(self):
        with patch.dict(os.environ):
            del os.environ["TANDOOR_BUNDLETOOL"]
            self.reject("splits")
        self.split.assert_not_called()
        for invalid in (None, {}, {"devices": 1, "apks": 8}, {"devices": 2, "apks": 3},
                        {"devices": 2, "apks": "6"}, {"devices": 2, "apks": 6, "private": "detail"}):
            self.split.return_value = invalid
            self.reject("splits")
        self.split.side_effect = RuntimeError("private tool output")
        self.reject("splits")

    def test_split_comparison_cannot_change_either_bundle(self):
        for path in (self.reference, self.candidate):
            def mutate(*args, **kwargs):
                path.write_bytes(b"private replacement")
                return {"devices": 2, "apks": 6}

            self.split.side_effect = mutate
            self.reject("splits")
            bundle(path)

    def test_only_fixed_deduplicated_finding_labels_are_logged(self):
        findings = [{"category": category, "message": "private filename"}
                    for category in ("r8_reports", "private", "resources", "r8_reports", "dex\nprivate", [])]
        self.driver.diagnose_aabs.return_value = dict(self.result, findings=findings, ok=False)
        self.reject("static", "fixture.static.resources", "fixture.static.r8_reports")

    def test_changed_bundle_redirected_input_and_shared_r8_disallowed(self):
        def replace(*args, **kwargs):
            self.candidate.write_bytes(b"private replacement")
            return self.result

        self.driver.diagnose_aabs.side_effect = replace
        self.reject("static")
        self.split.assert_not_called()
        self.candidate.unlink()
        self.candidate.symlink_to(self.reference)
        self.reject("inputs")
        self.candidate.unlink()
        bundle(self.candidate)
        self.native = self.grad
        self.reject("inputs")
