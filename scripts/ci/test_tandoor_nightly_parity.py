import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_nightly_parity as parity


def write(folder, suites):
    outcomes = {}
    heading = "### Device tests on apksim"
    if "journeys" not in suites:
        heading += ", each suite in one process"
    lines = [heading, "",
             "| Suite | Tests | Passed | Failed | Flaky (passed on a rerun) | Skipped | Wall time |",
             "|---|---|---|---|---|---|---|"]
    total = 0
    for name, cases in suites.items():
        xml = "".join(f'<testcase classname="Private" name="{method}"/>' for method in cases)
        (folder / f"{name}.xml").write_text(
            f'<testsuite name="apksim" tests="{len(cases)}" failures="0" skipped="0">{xml}</testsuite>')
        outcomes.update({f"Private#{method}": "passed" for method in cases})
        n = len(set(cases))
        total += n
        lines.append(f"| {name} | {n} | {n} | 0 | 0 | 0 | 10 s |")
    lines.append(f"| **all** | {total} | | 0 | 0 | | 15 s |")
    (folder / "summary.md").write_text("\n".join(lines) + "\n")
    (folder / "results.json").write_text(json.dumps(outcomes))


class NightlyParity(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.sharded, self.single = root / "sharded", root / "single"
        self.sharded.mkdir()
        self.single.mkdir()
        suites = dict(app=["ui"], journeys=["trip", "trip"], e2e=["end"], feature=["other"])
        self.enterContext(patch.object(parity, "inventory", return_value=list(suites)))
        write(self.sharded, suites)
        self.merged = dict(app=["trip", "ui", "trip"], e2e=["end"], feature=["other"])
        write(self.single, self.merged)

    def check(self, status=1):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = parity.main(["--sharded", str(self.sharded), "--one-process", str(self.single)])
        self.assertEqual(code, status)
        self.assertNotIn("Private", out.getvalue() + err.getvalue())
        return json.loads(out.getvalue()) if out.getvalue() else None

    def test_merged_reordered_duplicates(self):
        self.assertEqual(self.check(0), dict(suites=3, matched=5, missing=0, extra=0))

    def test_comparison_preserves_multiplicity_and_suite(self):
        write(self.single, dict(self.merged, app=["ui", "trip"]))
        self.assertEqual(self.check()["missing"], 1)
        write(self.single, dict(self.merged, e2e=["other"], feature=["end"]))
        self.assertEqual(self.check(), dict(suites=3, matched=3, missing=2, extra=2))

    def test_incomplete_or_additional_evidence(self):
        for name in ("app-rerun.xml", "e2e-rerun.log", "journeys.xml", "unexpected.xml"):
            extra = self.single / name
            extra.touch()
            self.check()
            extra.unlink()
        for name in ("e2e.xml", "results.json", "summary.md", "feature.xml"):
            path = self.single / name
            saved = path.rename(self.single.parent / name)
            self.check()
            path.symlink_to(saved)
            self.check()
            path.unlink()
            saved.rename(path)
        saved = self.sharded.rename(self.sharded.parent / "real")
        self.sharded.symlink_to(saved, target_is_directory=True)
        self.check()

    def test_reject_bad_xml_even_if_summary_passes(self):
        path = self.sharded / "app.xml"
        original = path.read_text()
        for body in ('<skipped/>', '<error/>', '<failure/>',
                     '<properties><property name="apksim.retried" value="1"/>'
                     '<property name="apksim.shared_failure" value="Private"/></properties>'):
            path.write_text(original.replace('name="ui"/>', f'name="ui">{body}</testcase>')
                            .replace('failures="0"', f'failures="{int(body == "<failure/>")}"'))
            self.check()
        for xml in ("", original.replace('tests="1"', 'tests="2"'), original.replace('skipped="0"', 'skipped="1"')):
            path.write_text(xml)
            self.check()

    def test_reject_stale_or_ambiguous_summaries(self):
        path = self.single / "summary.md"
        original = path.read_text()
        for text in (original + "selected\n", original.replace(", each suite in one process", ""),
                     original.replace("app | 2", "app | 3"), original.replace("**all** | 4", "**all** | 5")):
            path.write_text(text)
            self.check()
        path.write_text(original)
        path = self.sharded / "results.json"
        original = path.read_text()
        for text in ("{}", original.replace("passed", "flaky"), '{"Private#ui":"failed",' + original[1:]):
            path.write_text(text)
            self.check()


if __name__ == "__main__":
    unittest.main()
