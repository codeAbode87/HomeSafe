"""Verify the native device gate with local compiler and runner fixtures."""
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest

from scripts.ci import tandoor_device_full as gate
from scripts.ci import test_tandoor_device_parity as fixture


class FullDeviceEvidence(unittest.TestCase):
    def setUp(self):
        self.started = time.time_ns()
        self.run_fixture = fixture.DeviceParity()
        self.addCleanup(self.run_fixture.doCleanups)
        self.run_fixture.setUp()
        self.e2e = self.run_fixture.compile("e2e", "Privatee2e", True)
        self.e2e.write_bytes(b"\xca\xfe\xba\xbeLorg/junit/Test;")
        self.results = fixture.OUT
        self.summary = self.results / "summary.md"
        self.write_summary()

    def write_summary(self, flaky=None):
        lines = ["### Device tests on apksim", "",
                 "| Suite | Tests | Passed | Failed | Flaky (passed on a rerun) | Skipped | Wall time |",
                 "|---|---|---|---|---|---|---|"]
        total = 0
        for name, cases in self.run_fixture.rows.items():
            n = len({(cls, method) for cls, method, _ in cases})
            total += n
            f = int(name == flaky)
            lines.append(f"| {name} | {n} | {n - f} | 0 | {f} | 0 | 10 s |")
        lines.append(f"| **all** | {total} | | 0 | {int(bool(flaky))} | | 10 s |")
        if flaky:
            lines += ["", "**Flaky: failed, then passed in a process of its own**", "", "- `Private#first` (e2e): private"]
        self.summary.write_text("\n".join(lines) + "\n")

    def verify(self):
        return gate.verify(self.started, fixture.SHA)

    def reject(self):
        with self.assertRaises((ValueError, OSError)):
            self.verify()

    def test_full_native_evidence_and_no_private_output(self):
        self.assertEqual(self.verify(), dict(suites=6, tests=7, flaky=0, e2e=1))
        for selected in (False, True):
            if selected:
                (self.results / "selected.txt").touch()
            proc = subprocess.run([sys.executable, "-I", "-B", gate.__file__], text=True, capture_output=True,
                                  env=dict(os.environ, TANDOOR_DEVICE_STARTED_NS=str(self.started), GITHUB_SHA=fixture.SHA))
            self.assertEqual(proc.returncode, int(selected), proc.stderr)
            self.assertNotIn("Private", proc.stdout + proc.stderr)

    def test_full_summary_and_fresh_regular_files(self):
        text = self.summary.read_text()
        for value in ("", text + "\naxiom selected these from 100 tests\n", text.replace("e2e | 1", "e2e | 2"),
                      text.replace("apksim", "apksim, each suite in one process")):
            self.summary.write_text(value)
            self.reject()
        self.summary.write_text(text)
        link = Path("redirected")
        link.hardlink_to(self.summary)
        self.reject()
        link.unlink()
        os.utime(self.summary, (10, 10))
        self.reject()
        self.summary.unlink()
        self.summary.symlink_to(self.results.resolve() / "e2e.xml")
        self.reject()

    def test_missing_compiled_test_class_and_missing_suite(self):
        original = self.e2e.read_bytes()
        self.e2e.write_bytes(b"\xca\xfe\xba\xbeHelper")
        self.reject()
        self.e2e.write_bytes(original)
        helper = self.run_fixture.compile("e2e", "PrivateHelper", True)
        self.verify()
        helper.write_bytes(b"\xca\xfe\xba\xbeLorg/junit/Test;")
        self.reject()
        helper.unlink()
        (self.results / "e2e.xml").unlink()
        self.reject()
        (self.results / "e2e.xml").write_text('<testsuite name="apksim" tests="0" failures="0" skipped="0"/>')
        self.reject()

    def test_require_exact_successful_rerun_and_matching_flaky_summary(self):
        cls, method, _ = self.run_fixture.rows["e2e"][0]
        failed = (cls, method, "<failure>private</failure>")
        self.run_fixture.rows["e2e"] = [failed]
        self.run_fixture.save()
        self.reject()
        self.write_summary(flaky="e2e")
        for row in (failed, (cls, "different", ""), (cls, method, "<skipped/>")):
            fixture.write("e2e-rerun", [row])
            self.reject()
        fixture.write("e2e-rerun", [(cls, method, "")])
        self.assertEqual(self.verify()["flaky"], 1)
        self.write_summary()
        self.reject()
