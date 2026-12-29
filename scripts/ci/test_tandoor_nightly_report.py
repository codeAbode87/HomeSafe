"""Run the scheduled report step against synthetic downloaded artifacts."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest


WORKFLOW = (Path(__file__).resolve().parents[2] / ".github/workflows/device-tests-nightly.yml").read_text()
CHECK = textwrap.dedent(WORKFLOW.split("        id: check\n")[1].split("        run: |\n")[1]
                        .split("\n      - name: Report in an issue")[0])
MODES = ("apksim-results", "apksim-results-one-process")


class NightlyReport(unittest.TestCase):
    def test_schedule_and_manual_dispatch_share_a_single_build(self):
        self.assertIn("cron: '23 10 * * *'", WORKFLOW)
        self.assertIn("  workflow_dispatch:", WORKFLOW)
        self.assertNotIn("pull_request:", WORKFLOW)
        self.assertNotIn("workflows/apksim.yml", WORKFLOW)
        self.assertEqual(WORKFLOW.count("uses: ./.github/workflows/tandoor-nightly.yml"), 1)
        self.assertIn("report: true", WORKFLOW)
        self.assertIn("needs: devices\n    if: ${{ !cancelled() }}", WORKFLOW)
        for variable, source in (("BUILD_AND_PARITY", "needs.devices.result"),
                                 ("SHARDED", "needs.devices.outputs.sharded"),
                                 ("SINGLE", "needs.devices.outputs.single"),
                                 ("DOWNLOAD", "steps.download.outcome")):
            self.assertIn(variable + ": ${{ " + source + " }}", WORKFLOW)
        self.assertIn("if: failure() && steps.check.outcome == 'failure' && github.event_name == 'schedule'", WORKFLOW)
        self.assertIn("scripts/ci/report-issue.sh 'Nightly device tests failed on apksim' body.md", WORKFLOW)

    def check(self, *, modify=None, passed=False, **statuses):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folders = [root / "results" / name for name in MODES]
            for folder in folders:
                folder.mkdir(parents=True)
                (folder / "results.json").write_text(json.dumps({"Example#test": "passed"}))
                (folder / "summary.md").write_text(f"Summary of {folder.name}.")
            if modify:
                modify(folders)
            env = dict(os.environ, BUILD_AND_PARITY="success", SHARDED="success", SINGLE="success",
                       DOWNLOAD="success", GITHUB_STEP_SUMMARY=str(root / "step.md"))
            result = subprocess.run(["bash", "-eo", "pipefail", "-c", CHECK], cwd=root,
                                    env={**env, **statuses}, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0 if passed else 1, result.stderr)
            report = (root / "report.md").read_text()
            self.assertEqual((root / "step.md").read_text().strip(), report.strip())
            self.assertIn("Every test", report)
            self.assertIn("Each suite in one process", report)
            return report

    def test_only_pass_with_both_complete_runs(self):
        report = self.check(passed=True)
        for mode in MODES:
            self.assertIn(f"Summary of {mode}.", report)

    def test_failed_parity_download_or_mode_cannot_be_masked_by_passing_tests(self):
        for var in ("BUILD_AND_PARITY", "DOWNLOAD", "SHARDED", "SINGLE"):
            for outcome in ("failure", ""):
                with self.subTest(var=var, outcome=outcome):
                    report = self.check(**{var: outcome})
                    for mode in MODES:
                        self.assertIn(f"Summary of {mode}.", report)

    def test_bad_results_and_missing_summaries_still_report_other_mode(self):
        for idx in (0, 1):
            for data in (None, "", "{}", "invalid", '{"Example#test":"skipped"}', '{"Example#test":"failed"}',
                         '{"Example#test":"flaky"}', '{"Example#test":"flaky","Example#test":"passed"}',
                         '{"Different#test":"passed"}'):
                def change(folders):
                    path = folders[idx] / "results.json"
                    if data is None:
                        path.unlink()
                    else:
                        path.write_text(data)
                with self.subTest(mode=idx, results=data):
                    report = self.check(modify=change)
                    self.assertIn(f"Summary of {MODES[1-idx]}.", report)
            report = self.check(modify=lambda folders: (folders[idx] / "summary.md").unlink())
            self.assertIn("Missing test summary", report)
            self.assertIn(f"Summary of {MODES[1-idx]}.", report)
