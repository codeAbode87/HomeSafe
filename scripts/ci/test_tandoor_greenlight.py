"""Small fixtures for the native lint handoff. No Android SDK or Gradle required."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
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
        self.report = {"ok": True, "vital": False, "reports": [], "warnings": [], "reused": 0}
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
            self.assertEqual(kwargs["cwd"], self.root)
            if command[0] == "tandoor":
                self.assertEqual(command, lint.OFFLINE)
                self.assertTrue({"--locked", "--offline"} <= set(command))
                return subprocess.CompletedProcess(command, 0, stdout=json.dumps(self.report))
            self.assertEqual(command[:-1], ["greenlight", "check", ".", "--imported-only",
                                            "--require-imports", "--import-lint"])
            self.assertTrue(kwargs["check"])
            self.assertIsNone(kwargs["env"])
            self.assertIsNone(kwargs["stdout"])
            self.assertIsNone(kwargs["stderr"])
            issues = ET.parse(self.root / command[-1]).getroot()
            self.assertEqual([e.get("id") for e in issues], ["UnsafeOptInUsageError"])
            self.assertEqual(issues[0][0].attrib, {"file": "app/src/A.kt", "line": "42"})
            raise subprocess.CalledProcessError(1, command)

        with patch.object(subprocess, "run", side_effect=run), self.assertRaises(subprocess.CalledProcessError):
            lint.gate(self.root)

    def test_quiet_report_is_private_and_removed_after_success_or_failure(self):
        merged = lint.collect(self.root, self.report)
        output = self.root / ".tandoor"
        env = {"PATH": "/isolated/bin"}

        def check(command, **kwargs):
            self.assertEqual(kwargs, dict(cwd=self.root, env=env, check=True,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
            self.assertEqual(command[:-1], ["greenlight", "check", ".", "--imported-only",
                                            "--require-imports", "--import-lint"])
            report = self.root / command[-1]
            self.assertEqual(report.parent.parent, output)
            self.assertEqual(report.resolve(), report)
            self.assertEqual(report.parent.stat().st_mode & 0o777, 0o700)
            self.assertEqual(report.stat().st_mode & 0o777, 0o600)
            self.assertEqual(ET.tostring(ET.parse(report).getroot()), ET.tostring(merged))
            if failed:
                raise subprocess.CalledProcessError(1, command)

        for failed in (False, True):
            with patch.object(subprocess, "run", side_effect=check) as run:
                if failed:
                    with self.assertRaises(subprocess.CalledProcessError):
                        lint.gate_report(self.root, merged, env=env, quiet=True)
                else:
                    lint.gate_report(self.root, merged, env=env, quiet=True)
                run.assert_called_once()
            self.assertEqual(list(output.iterdir()), [output / "debug"])

    @unittest.skipUnless(shutil.which("greenlight"), "Greenlight is not installed")
    def test_real_quiet_import_policy_and_cleanup(self):
        source = self.root / "app/src/main/java/com/example/Fixture.kt"
        source.parent.mkdir(parents=True)
        source.write_text("package com.example\nclass Fixture\n")
        config = self.root / "greenlight.toml"
        config.write_text("[lint]\nmin-sdk = 33\n")
        env = {"PATH": str(Path(shutil.which("greenlight")).parent), "HOME": str(self.root)}
        output = self.root / ".tandoor"

        def check():
            try:
                lint.gate_report(self.root, merged, env=env, quiet=True)
            finally:
                self.assertEqual(list(output.iterdir()), [output / "debug"])

        merged = lint.collect(self.root, self.report)
        check()
        self.lib.write_text(f'<issues><issue id="NewApi" severity="Warning" message="Fixture warning">'
                            f'<location file="{source}" line="2" column="1"/></issue></issues>')
        merged = lint.collect(self.root, self.report)
        check()  # Greenlight 0.6.0 permits imported warnings.
        # collect() blocks errors upstream. Exercise the importer directly too.
        merged[0].set("severity", "Error")
        with self.assertRaises(subprocess.CalledProcessError) as error:
            check()
        self.assertEqual(error.exception.returncode, 1)
        merged = ET.Element("issues", format="6")
        config.write_text("[lint\n")
        with self.assertRaises(subprocess.CalledProcessError):
            check()

    def test_rejects_redirected_directory_before_running_tools(self):
        merged = lint.collect(self.root, self.report)
        directory = self.root / ".tandoor"
        moved = directory.rename(self.root / "moved")
        directory.symlink_to(moved, target_is_directory=True)
        with patch.object(subprocess, "run") as run:
            with self.assertRaises(ValueError):
                lint.gate_report(self.root, merged)
            with self.assertRaises(ValueError):
                lint.gate(self.root)
            run.assert_not_called()
        self.assertEqual(list(moved.iterdir()), [moved / "debug"])

    def test_quiet_mode_never_inherits_environment(self):
        merged = lint.collect(self.root, self.report)
        with patch.object(subprocess, "run") as run:
            for env in (None, {}, {"PATH": ""}):
                with self.assertRaises(ValueError):
                    lint.gate_report(self.root, merged, env=env, quiet=True)
            run.assert_not_called()

    def test_serialization_failure_cleans_private_directory(self):
        output = self.root / ".tandoor"
        with patch.object(ET.ElementTree, "write", side_effect=OSError), patch.object(subprocess, "run") as run:
            with self.assertRaises(OSError):
                lint.gate_report(self.root, lint.collect(self.root, self.report))
            run.assert_not_called()
        self.assertEqual(list(output.iterdir()), [output / "debug"])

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

    def gate(self, *answers, ref="refs/pull/1/merge"):
        """Run the gate with these answers of Tandoor. Returns its commands, whether Greenlight ran, and the log."""
        commands, answers = [], list(answers)

        def run(command, **kwargs):
            commands.append(command)
            code, out = answers.pop(0)
            if code and kwargs.get("check"):
                raise subprocess.CalledProcessError(code, command)
            return subprocess.CompletedProcess(command, code, stdout=out if isinstance(out, bytes) else json.dumps(out).encode())
        log = io.StringIO()
        with (patch.object(subprocess, "run", side_effect=run), patch.object(lint, "gate_report") as imported,
              patch.dict(os.environ, GITHUB_REF=ref), redirect_stdout(log)):
            try:
                lint.gate(self.root)
            except (ValueError, subprocess.CalledProcessError) as error:
                self.assertFalse(imported.called)
                return commands, type(error), log.getvalue()
        self.assertTrue(imported.called)
        return commands, None, log.getvalue()

    def test_only_a_missing_library_allows_one_run_with_the_network(self):
        missing = b'{"ok":false,"errors":["a.b:c-d:1.0: c-d-1.0.aar is not on this machine, and with --offline Tandoor does not get it"]}'
        online = [argument for argument in lint.OFFLINE if argument != "--offline"]
        commands, error, log = self.gate((1, missing), (0, self.report))
        self.assertEqual((commands, error), ([lint.OFFLINE, online], None))
        self.assertIn("to fetch c-d-1.0.aar", log)
        self.assertEqual(self.gate((1, missing), (1, missing))[:2], ([lint.OFFLINE, online], subprocess.CalledProcessError))
        # Findings, or anything else, fail at once.
        self.assertEqual(self.gate((1, b'{"ok":false}'))[:2], ([lint.OFFLINE], subprocess.CalledProcessError))
        self.assertEqual(self.gate((1, b""))[:2], ([lint.OFFLINE], subprocess.CalledProcessError))

    def test_main_reuses_nothing_and_the_number_is_checked(self):
        for reused, ref, error in ((0, "refs/heads/main", None), (1, "refs/heads/main", ValueError), (17, "refs/pull/1/merge", None),
                                   (18, "refs/pull/1/merge", ValueError), (-1, "refs/heads/a", ValueError), (True, "refs/heads/a", ValueError)):
            with self.subTest(reused=reused, ref=ref):
                _, found, log = self.gate((0, dict(self.report, reused=reused)), ref=ref)
                self.assertEqual(found, error)
                if not error:
                    self.assertIn(f"{reused} reports reused from main", log)

    def test_reused_reports_are_checked_like_new_ones(self):
        self.lib.write_text('<issues><issue id="X" message="old" severity="Error"/></issues>')
        self.assertEqual(self.gate((0, dict(self.report, reused=17)))[1], ValueError)

    def test_says_why_a_result_cannot_be_reused(self):
        warnings = [":kit: lint runs each time, because LINT_OPTS is set", ":app: lint runs each time, because LINT_OPTS is set", "other"]
        log = self.gate((0, dict(self.report, warnings=warnings)))[2]
        self.assertEqual(log.count("Lint can't be reused, because LINT_OPTS is set\n"), 1)
        self.assertNotIn("other", log)
