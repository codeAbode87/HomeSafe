"""Exercise the replay CLI with real native class filters and private XML fixtures."""
import contextlib
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from scripts.ci import tandoor_device_replay as replay
from scripts.ci import test_tandoor_device_parity as fixtures


class Replay(unittest.TestCase):
    def setUp(self):
        # Reuse the six-suite fixture, including a repeated display name in shared.
        self.full = fixtures.DeviceParity()
        self.addCleanup(self.full.doCleanups)
        self.full.setUp()
        self.plan = Path("plan")
        self.results = Path("results")
        self.plan.mkdir()
        self.results.mkdir()
        self.control = "Privateshared#first"
        self.index = {}
        for suite, rows in self.full.rows.items():
            for cls, method, _ in rows:
                kind = "always" if suite in ("app", "e2e") else "witness"
                self.index[f"{cls}#{method}"] = (suite, kind)
        self.select(self.control)
        self.run_cases({"app", "shared", "e2e"}, omit={"Privateshared#second"})

    def select(self, *selected):
        (self.plan / "selected.txt").write_text("".join(key + "\n" for key in selected))
        (self.plan / "suites.tsv").write_text("".join(
            f"{key}\t{suite}\t{kind}\n" for key, (suite, kind) in self.index.items()))

    def run_cases(self, names, omit=()):
        for path in self.results.glob("*.xml"):
            path.unlink()
        summary = {}
        for suite in names:
            root = ET.parse(fixtures.OUT / f"{suite}.xml").getroot()
            for case in root.findall("testcase"):
                key = case.get("classname") + "#" + case.get("name")
                if key in omit:
                    root.remove(case)
                else:
                    summary[key] = "passed"
            root.set("tests", str(len(root.findall("testcase"))))
            ET.ElementTree(root).write(self.results / f"{suite}.xml")
        (self.results / "results.json").write_text(json.dumps(summary))

    def verify(self, success=False, sha=fixtures.SHA):
        log = io.StringIO()
        with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log), \
                patch.object(replay.subprocess, "check_output", return_value=fixtures.SHA):
            status = replay.main(["--sha", sha, "--plan", str(self.plan), "--results", str(self.results)])
        self.assertNotIn("Private", log.getvalue())
        self.assertEqual(status, 0 if success else 1, log.getvalue())
        return log.getvalue()

    def test_narrowed_and_mandatory_suites(self):
        self.assertIn("3 of 8", self.verify(True))
        for missing in ("app", "shared", "e2e"):
            with self.subTest(missing=missing):
                self.run_cases({"app", "shared", "e2e"} - {missing}, omit={"Privateshared#second"})
                self.verify()

    def test_class_expansion_requires_every_occurrence(self):
        self.select("Privateshared#second", self.control)
        self.verify()
        self.run_cases({"app", "shared", "e2e"})
        self.assertIn("5 of 8", self.verify(True))
        path = self.results / "shared.xml"
        tree = ET.parse(path)
        tree.getroot().remove(tree.getroot().findall("testcase")[-1])
        tree.getroot().set("tests", "2")
        tree.write(path)
        self.verify()

    def test_new_case_must_run_even_if_runner_omits_it(self):
        self.full.rows["core-data"].append(("Privatecore-data", "newCase", ""))
        self.full.save()
        self.verify()
        self.select(self.control, "Privatecore-data#newCase")
        self.run_cases({"app", "shared", "core-data", "e2e"}, omit={"Privateshared#second"})
        self.verify(True)

    def test_whole_suite_and_conservative_fallback(self):
        self.select("Privateshared#removed")
        self.verify()
        self.run_cases({"app", "shared", "e2e"})
        self.verify(True)
        self.select("PrivateMissing#deleted")
        self.verify()
        self.run_cases(self.full.rows)
        self.assertIn("full coverage, no narrowing", self.verify(True))

    def test_reject_unplanned_cases_wrong_revision_and_stale_summary(self):
        self.verify(sha="b" * 40)
        self.run_cases({"app", "shared", "e2e"})
        self.verify()
        self.run_cases({"app", "shared", "e2e"}, omit={"Privateshared#second"})
        (self.results / "results.json").write_text("{}")
        self.verify()

    def test_redirected_or_ambiguous_evidence(self):
        self.select(self.control, self.control)
        self.verify()
        self.select(self.control)
        self.results = fixtures.OUT
        self.verify()
        self.results = Path("results")
        path = self.results / "e2e.xml"
        path.unlink()
        path.symlink_to((fixtures.OUT / "e2e.xml").resolve())
        self.verify()

    def test_skip_failure_and_retry_drift(self):
        path = self.results / "app.xml"
        for tag in ("skipped", "failure", "error", "properties"):
            tree = ET.parse(fixtures.OUT / "app.xml")
            child = ET.SubElement(tree.find("testcase"), tag)
            if tag == "properties":
                ET.SubElement(child, "property", name="apksim.retried", value="1")
                ET.SubElement(child, "property", name="apksim.shared_failure", value="Private")
            tree.write(path)
            self.verify()

    def test_escaped_parameter_and_oversized_suite_filter(self):
        method = r"sample[a,b\c]"
        self.full.rows["shared"].append(("Privateshared", method, ""))
        self.full.compile("shared", "Privateshared", True).write_bytes(b"\xca\xfe\xba\xbe sample first second")
        self.full.save()
        self.select("Privateshared#" + method)
        self.run_cases({"app", "shared", "e2e"}, omit={self.control, "Privateshared#second"})
        self.verify(True)
        with patch.object(replay.parity.runner, "MAX_CLASS_ARG", 3):
            self.verify()
            self.run_cases({"app", "shared", "e2e"})
            self.verify(True)

    def test_matching_flaky_retry_must_have_a_successful_report(self):
        self.full.rows["app"] = [("Privateapp", "first", "<failure/>")]
        self.full.save()
        fixtures.write("app-rerun", [("Privateapp", "first", "")])
        self.run_cases({"app", "shared", "e2e"}, omit={"Privateshared#second"})
        summary = self.results / "results.json"
        outcomes = json.loads(summary.read_text())
        outcomes["Privateapp#first"] = "flaky"
        summary.write_text(json.dumps(outcomes))
        self.verify()
        retry = self.results / "app-rerun.xml"
        retry.write_bytes((fixtures.OUT / "app-rerun.xml").read_bytes())
        self.verify(True)
        retry.write_bytes((fixtures.OUT / "app.xml").read_bytes())
        self.verify()
