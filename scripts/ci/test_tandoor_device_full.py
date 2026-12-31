"""Verify the native device gate with local compiler and runner fixtures."""
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_device_full as gate
from scripts.ci import test_tandoor_device_parity as fixture


class FullDeviceEvidence(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, REQUIRE_DEVICE_FULL="false"))
        os.environ.pop("DEVICE_PART", None)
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

    def test_each_part_proves_its_own_suites(self):
        rows = self.run_fixture.rows
        journey = gate.parity.runner.JOURNEYS + ".PrivateJourney"
        counts = []
        for part, cls, suite in (("app", journey, "journeys"), ("other", "Privatee2e", "e2e")):
            self.run_fixture.rows = rows
            self.run_fixture.part(part)
            self.write_summary()
            counts.append(self.verify())
            # A compiled test class of this part that never ran.
            unseen = self.run_fixture.compile(suite, cls + "Unseen", True)
            unseen.write_bytes(b"\xca\xfe\xba\xbeLorg/junit/Test;")
            self.reject()
            unseen.unlink()
            (self.results / f"{suite}.xml").unlink()
            self.reject()
        self.assertEqual(counts, [dict(suites=2, tests=2, flaky=0, e2e=0), dict(suites=4, tests=5, flaky=0, e2e=1)])
        # One part's results can't stand for the other's, nor for all of them.
        self.run_fixture.save()
        self.verify()
        for part in ("app", None):
            os.environ.pop("DEVICE_PART")
            if part:
                os.environ["DEVICE_PART"] = part
            self.reject()
            os.environ["DEVICE_PART"] = "other"

    def test_an_edited_test_is_matched_in_the_part_that_ran_it(self):
        os.environ["REQUIRE_DEVICE_FULL"] = "true"
        edited = ("e2e", "Privatee2e", ("first",))
        rows = self.run_fixture.rows
        with patch.object(gate.route, "changed_tests", return_value=[edited]) as changes, \
                patch.object(gate.methods, "declared", return_value={"first"}):
            for part in ("app", "other"):
                self.run_fixture.rows = rows
                self.run_fixture.part(part)
                self.write_summary()
                self.verify()
                changes.return_value = [("nowhere", "Privatee2e", ("first",))]
                self.reject()
                changes.return_value = [edited]
            self.run_fixture.rows["e2e"] = [("Privatee2e", "other", "")]
            self.run_fixture.save()
            self.write_summary()
            self.reject()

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

    def test_production_first_merge_retains_test_proof_from_sparse_route_to_full_xml(self):
        def git(*args):
            return subprocess.check_output(
                ["git", "-c", "user.name=test", "-c", "user.email=test@example.org",
                 "-c", "commit.gpgsign=false", *args], text=True).strip()

        production = Path("app/src/commonMain/kotlin/example/Screen.kt")
        directory = Path("shared/src/androidDeviceTest/kotlin")
        test = directory / "com/meticulouscreations/homesafe/ExampleTest.kt"
        cls = "com.meticulouscreations.homesafe.ExampleTest"
        git("init", "--quiet", "-b", "main", "--object-format=sha1")
        production.parent.mkdir(parents=True)
        production.write_text("class Screen\n")
        git("add", str(production))
        git("commit", "-qm", "base")
        git("checkout", "-qb", "mixed")
        production.write_text("class Screen(val name: String)\n")
        test.parent.mkdir(parents=True)
        test.write_text("""package com.meticulouscreations.homesafe

import org.junit.Test

class ExampleTest {
    @Test fun first() {}
    @Test fun second() {}
}
""")
        git("add", str(production), str(test))
        git("commit", "-qm", "edit production and add tests")
        git("checkout", "-q", "main")
        git("merge", "--no-ff", "-qm", "merge", "mixed")
        sha = git("rev-parse", "HEAD")
        self.assertEqual(git("diff", "--name-only", "HEAD^1", "HEAD").splitlines(),
                         [str(production), str(test)])
        os.environ.update(GITHUB_SHA=sha, REQUIRE_DEVICE_FULL="true")
        git("sparse-checkout", "set", "--cone", "scripts/ci", str(directory))
        self.assertFalse(production.exists())
        selector = [sys.executable, "-I", "-B", gate.route.__file__]
        self.assertEqual(subprocess.check_output(selector, text=True), "device-full=true\n")
        git("sparse-checkout", "disable")
        self.assertTrue(production.is_file())
        self.assertEqual(subprocess.check_output([*selector, "--resources", "true"], text=True), "none\n")
        self.assertEqual(gate.route.changed_tests(), [("shared", cls, ("first", "second"))])

        compiled = self.run_fixture.compile("shared", cls, True)
        compiled.write_bytes(b"\xca\xfe\xba\xbeLorg/junit/Test;")
        # Only the JVM parser is stubbed. Keep class coverage and summary
        # consistent so a missing method must fail the edit-specific proof.
        with patch.object(gate.methods, "declared", return_value={"first", "second"}) as declared:
            for names in (("first", "second"), ("first",), ("first", "renamed")):
                self.run_fixture.rows["shared"] = [(cls, name, "") for name in names]
                self.run_fixture.save()
                self.write_summary()
                if names == ("first", "second"):
                    gate.verify(self.started, sha)
                    declared.assert_called_once_with(compiled.resolve(), cls)
                else:
                    with patch.dict(os.environ, REQUIRE_DEVICE_FULL="false"):
                        gate.verify(self.started, sha)
                    with self.assertRaises(ValueError):
                        gate.verify(self.started, sha)

    def test_required_edit_matches_compiler_and_executed_ids(self):
        os.environ["REQUIRE_DEVICE_FULL"] = "true"
        edited = ("e2e", "Privatee2e", ("first",))
        with patch.object(gate.route, "inner_apps", side_effect=AssertionError), \
                patch.object(gate.route, "changed_tests", return_value=[edited]) as changes, \
                patch.object(gate.methods, "declared", return_value={"first"}) as declared:
            self.verify()
            declared.assert_called_once_with(self.e2e.resolve(), "Privatee2e")
            for invalid in ([edited, edited], [("app", "Privatee2e", ("first",))],
                            [("e2e", "Other", ("first",))], [("e2e", "Privatee2e", ())],
                            [("e2e", "Privatee2e", ("first", "first"))]):
                changes.return_value = invalid
                self.reject()
            changes.return_value = [edited]
            for invalid in (set(), {"another"}, {"first", "second"}):
                declared.return_value = invalid
                self.reject()
            changes.side_effect = ValueError
            self.reject()

    def test_edited_methods_require_exact_xml_multiplicity(self):
        os.environ["REQUIRE_DEVICE_FULL"] = "true"
        edited = ("shared", "Privateshared", ("second", "first"))
        with patch.object(gate.route, "changed_tests", return_value=[edited]), \
                patch.object(gate.methods, "declared", return_value={"first", "second"}):
            for names in (("first", "second", "second"), ("first",), ("first", "second", "third"),
                          ("first", "different"), ("first", "second")):
                self.run_fixture.rows["shared"] = [("Privateshared", name, "") for name in names]
                self.run_fixture.save()
                self.write_summary()
                if names == ("first", "second"):
                    self.verify()
                else:
                    self.reject()

    def test_reference_path_skips_edit_proof_and_empty_production_diff_needs_no_parser(self):
        with patch.object(gate.route, "changed_tests", return_value=[]) as changes, \
                patch.object(gate.methods, "declared") as declared:
            self.verify()
            changes.assert_not_called()
            os.environ["REQUIRE_DEVICE_FULL"] = "true"
            self.verify()
            changes.assert_called_once_with()
            declared.assert_not_called()

    def test_parameterized_journeys_require_every_named_case_exactly_once(self):
        os.environ["REQUIRE_DEVICE_FULL"] = "true"
        handoff = gate.parity.runner.JOURNEYS + ".AppHandoffJourneyTest"
        replacement = gate.parity.runner.JOURNEYS + ".AppReplacementJourneyTest"
        edited = [("journeys", handoff, ("first", "second")), ("journeys", replacement, ("switch",))]
        for _, cls, _ in edited:
            self.run_fixture.compile("journeys", cls, True)
        apps = ("FINANCE", "WEATHER", "FITNESS")
        pairs = ("FINANCE to WEATHER", "FINANCE to FITNESS", "WEATHER to FINANCE",
                 "WEATHER to FITNESS", "FITNESS to FINANCE", "FITNESS to WEATHER")
        cases = [(handoff, f"{method}[{app}]", "") for method in ("first", "second") for app in apps]
        cases += [(replacement, f"switch[{pair}]", "") for pair in pairs]

        def save(rows):
            self.run_fixture.rows["journeys"] = rows
            self.run_fixture.save()
            self.write_summary()

        declared = {handoff: {"first", "second"}, replacement: {"switch"}}
        with patch.object(gate.route, "changed_tests", return_value=edited), \
                patch.object(gate.methods, "declared", side_effect=lambda path, cls: declared[cls]), \
                patch.object(gate.route, "inner_apps", return_value=apps) as enum:
            save(list(reversed(cases)))  # XML ordering is irrelevant.
            self.verify()
            enum.assert_called_once_with()
            for bad in (cases[1:], cases + [cases[0]], cases[:-1],
                        [(handoff, "first[UNKNOWN]", "")] + cases[1:],
                        [(handoff, "first", "")] + cases[1:],
                        cases[:-1] + [(replacement, "switch[WEATHER to FITNESS]", "")],
                        cases[:-1] + [(replacement, "switch[WEATHER to WEATHER]", "")],
                        cases[:-1] + [(replacement, "switch[FITNESS, WEATHER]", "")]):
                save(bad)
                self.reject()
            save(cases)
            declared[handoff] = {"first[FINANCE]", "second"}
            self.reject()
            declared[handoff] = {"first", "second"}
            enum.side_effect = ValueError
            self.reject()
