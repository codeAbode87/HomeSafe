"""Small fixtures for the native lint handoff. No Android SDK or Gradle required."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from scripts.ci import tandoor_greenlight as lint


class GreenlightGate(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        for name in ("tandoor.lock", "androidApp/lint-baseline.xml", "config/greenlight/baseline.txt"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("original")
        self.report = {"ok": True, "vital": False, "reports": []}
        for module in sorted(lint.MODULES):
            xml = self.root / ".tandoor" / "debug" / module / "lint/results.xml"
            xml.parent.mkdir(parents=True)
            xml.write_text("<issues/>")
            self.report["reports"].append({"module": ":" + module, "ok": True, "files": [str(xml)]})
        self.app = self.root / ".tandoor/debug/androidApp/lint/results.xml"
        self.app.write_text('<issues><issue id="LintBaseline" severity="Hint" message="1 warning"/></issues>')
        self.lib = self.root / ".tandoor/debug/app/lint/results.xml"

    def test_handoff_keeps_active_findings_and_propagates_greenlight_failure(self):
        self.lib.write_text(f'''<issues>
            <issue id="LintBaselineFixed" severity="Hint" message="old"/>
            <issue id="UnsafeOptInUsageError" severity="Warning" message="new">
              <location file="{self.root}/app/src/A.kt" line="42"/>
            </issue></issues>''')

        def run(command, **kwargs):
            self.assertTrue(kwargs["check"])
            self.assertEqual(kwargs["cwd"], self.root)
            if command[0] == "tandoor":
                self.assertIn("--locked", command)
                return subprocess.CompletedProcess(command, 0, stdout=json.dumps(self.report))
            self.assertEqual(command[:-1], ["greenlight", "check", ".", "--imported-only",
                                            "--require-imports", "--import-lint"])
            issues = ET.parse(self.root / command[-1]).getroot()
            self.assertEqual([e.get("id") for e in issues], ["UnsafeOptInUsageError"])
            self.assertEqual(issues[0][0].attrib, {"file": "app/src/A.kt", "line": "42"})
            raise subprocess.CalledProcessError(1, command)

        with patch.object(subprocess, "run", side_effect=run), self.assertRaises(subprocess.CalledProcessError):
            lint.gate(self.root)

    def test_rejects_incomplete_or_duplicate_modules_and_cross_module_paths(self):
        rows = self.report["reports"]
        self.assertEqual(len(lint.collect(self.root, self.report)), 0)
        for bad in (rows[:-1], rows + rows[:1], [dict(rows[0], ok=False)] + rows[1:],
                    [dict(rows[0], files=rows[1]["files"])] + rows[1:]):
            with self.assertRaises(ValueError):
                lint.collect(self.root, dict(self.report, reports=bad))

    def test_rejects_unusable_reports(self):
        for body in ('<issues type="baseline"/>', '<issues><issue id="X" message="new" severity="Warning"/></issues>',
                     '<issues><issue id="X" message="new" severity="Warning"><location file="/outside.kt"/></issue></issues>',
                     '<issues><issue id="LintBaseline" severity="Error" message="failure"/></issues>'):
            self.lib.write_text(body)
            with self.assertRaises(ValueError):
                lint.collect(self.root, self.report)
        self.lib.unlink()
        with self.assertRaises(FileNotFoundError):
            lint.collect(self.root, self.report)

    def test_rejects_missing_baseline_evidence(self):
        self.app.write_text("<issues/>")
        with self.assertRaises(ValueError):
            lint.collect(self.root, self.report)

    def test_lock_drift_blocks_before_greenlight(self):
        def change(command, **kwargs):
            (self.root / "tandoor.lock").write_text("changed")
            return subprocess.CompletedProcess(command, 0, stdout=json.dumps(self.report))

        with patch.object(subprocess, "run", side_effect=change) as run, self.assertRaises(ValueError):
            lint.gate(self.root)
        self.assertEqual(run.call_count, 1)
