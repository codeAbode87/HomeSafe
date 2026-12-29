"""Check the locked lint handoff without an Android SDK or actual builds."""
from contextlib import chdir, redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_greenlight, tandoor_lint_parity as parity


ENGINE = os.environ.get("TANDOOR_LINT_ENGINE")


@unittest.skipUnless(ENGINE, "Set TANDOOR_LINT_ENGINE to the pinned engine checkout")
class LockedLintParity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lint = parity.load_lint(Path(ENGINE))

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.ref = self.root / "gradle ref"
        self.app = self.root / "locked model"
        self.gradle = self.ref / "androidApp/build/reports/lint-results-debug.xml"
        self.gradle.parent.mkdir(parents=True)
        self.report = {"ok": True, "vital": False, "reports": []}
        self.outputs = {}
        for name in sorted(tandoor_greenlight.MODULES):
            xml = self.app / ".tandoor/debug" / name / "lint/results.xml"
            xml.parent.mkdir(parents=True)
            xml.write_text("<issues/>")
            self.outputs[name] = xml
            self.report["reports"].append({"module": ":" + name, "ok": True, "files": [str(xml)]})

        def baseline(counts):
            return f'<issue id="LintBaseline" severity="Hint" message="{counts} were filtered out"/>'

        def finding(root, path):
            return (f'<issue id="PrivateRule" severity="Warning" message="Private detail {root}/app/src/A.kt">'
                    f'<location file="{path}" line="8" column="4"/></issue>')

        # Identical diagnostics are distinct occurrences. Gradle reports them
        # together using paths relative to androidApp, native lint per module.
        self.gradle.write_text("<issues>" + baseline("3 errors, 4 warnings and 1 hint")
                               + 2 * finding(self.ref, "../app/src/A.kt") + "</issues>")
        self.outputs["androidApp"].write_text("<issues>" + baseline("1 error and 4 warnings") + "</issues>")
        self.issue = finding(self.app, self.app / "app/src/A.kt")
        self.lib = self.outputs["app"]
        self.lib.write_text("<issues>" + baseline("2 errors and 1 hint") + 2 * self.issue + "</issues>")

    def compare(self, **changes):
        return parity.compare(self.ref, self.app, dict(self.report, **changes), self.lint)

    def reject(self, **changes):
        stream = io.StringIO()
        with redirect_stdout(stream), redirect_stderr(stream), self.assertRaises(ValueError) as caught:
            self.compare(**changes)
        for value in ("Private", str(self.root), "A.kt"):
            self.assertNotIn(value, stream.getvalue() + str(caught.exception))

    def test_all_modules_and_split_baseline_totals(self):
        self.assertEqual(self.compare(reports=self.report["reports"][::-1]), {
            "modules": 17, "active": 2, "baseline_errors": 3, "baseline_warnings": 4, "baseline_hints": 1,
        })

    def test_native_evidence_counts_every_module_without_gradle(self):
        self.gradle.unlink()
        actual, counts = parity.native_evidence(self.app, self.report, self.lint)
        self.assertEqual(counts, dict(modules=17, active=2, baseline_errors=3,
                                      baseline_warnings=4, baseline_hints=1))
        self.assertEqual(actual, self.lint.findings(self.app, list(self.outputs.values())))
        self.reject()  # The default parity path still requires the Gradle report.
        for body in ("<broken", "<issues/>", '<issues><issue id="LintBaseline" severity="Hint" '
                     'message="Private invalid counters"/></issues>'):
            with self.subTest(body=body):
                self.outputs["androidApp"].write_text(body)
                self.lib.write_text("<issues>" + self.issue + "</issues>")
                with self.assertRaises(ValueError) as caught:
                    parity.native_evidence(self.app, self.report, self.lint)
                self.assertNotIn("Private", str(caught.exception))

    def test_require_full_lint_and_clean_modules(self):
        rows = self.report["reports"]
        clean = [i for i, row in enumerate(rows) if row["module"] not in (":app", ":androidApp")]
        i, j = clean[:2]
        swapped = rows.copy()
        swapped[i] = dict(rows[i], files=rows[j]["files"])
        swapped[j] = dict(rows[j], files=rows[i]["files"])
        self.reject(vital=True)
        self.reject(ok=False)
        self.reject(reports=rows[:i] + rows[i + 1:])
        self.reject(reports=rows + [rows[i]])
        self.reject(reports=swapped)

    def test_reject_changed_findings_and_baseline_without_printing_evidence(self):
        original = self.lib.read_text()
        for old, new in ((self.issue * 2, self.issue), (self.issue * 2, self.issue * 3),
                         ("2 errors", "1 error"), ("2 errors", "2 warnings"),
                         ("Private detail", "Private difference"), ('line="8"', 'line="9"'),
                         ("src/A.kt", "src/B.kt"), ('severity="Warning"', 'severity="Error"')):
            with self.subTest(change=new[:12]):
                self.lib.write_text(original.replace(old, new))
                self.reject()

    def test_reject_invalid_xml_and_missing_evidence(self):
        for path in (self.gradle, self.lib):
            original = path.read_text()
            for body in ("<broken", '<issues type="baseline"/>', '<issues><issue id="PrivateRule"/></issues>'):
                path.write_text(body)
                self.reject()
            path.unlink()
            self.reject()
            path.write_text(original)

    def test_reject_linked_evidence(self):
        for path in (self.lib, self.gradle):
            alternate = path.with_suffix(".other")
            path.rename(alternate)
            path.symlink_to(alternate)
            self.reject()
            path.unlink()
            path.hardlink_to(alternate)
            self.reject()
            alternate.unlink()

    def test_cli_checks_a_committed_model_and_rejects_lock_drift(self):
        source = self.root / "source"
        tools = self.root / "bin"
        tools.mkdir()
        for name in ("tandoor.xdl", "tandoor.lock", "androidApp/lint-baseline.xml", "config/greenlight/baseline.txt"):
            path = source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("committed")
        gradle = source / "gradlew"
        gradle.write_text(textwrap.dedent("""\
            #!/usr/bin/env python3
            from pathlib import Path
            import sys
            assert ":androidApp:lintDebug" in sys.argv
            print("Private Gradle diagnostic")
            xml = Path("androidApp/build/reports/lint-results-debug.xml")
            xml.parent.mkdir(parents=True)
            xml.write_text('<issues><issue id="LintBaseline" severity="Hint" message="1 warning"/></issues>')
        """))
        gradle.chmod(0o755)
        native = tools / "tandoor"
        native.write_text(textwrap.dedent(f"""\
            #!/usr/bin/env python3
            import json, sys
            from pathlib import Path
            assert sys.argv[1] == "lint" and "--locked" in sys.argv and "--json" in sys.argv
            assert Path("tandoor.lock").read_text() == "committed"
            assert not Path("androidApp/build/reports/lint-results-debug.xml").exists()
            print("Private native diagnostic", file=sys.stderr)
            reports = []
            for name in {sorted(tandoor_greenlight.MODULES)!r}:
                xml = Path.cwd() / ".tandoor/debug" / name / "lint/results.xml"
                xml.parent.mkdir(parents=True)
                hint = '<issue id="LintBaseline" severity="Hint" message="1 warning"/>'
                xml.write_text("<issues>" + (hint if name == "androidApp" else "") + "</issues>")
                reports.append(dict(module=":" + name, ok=True, files=[str(xml)]))
            print(json.dumps(dict(ok=True, vital=False, reports=reports)))
        """))
        native.chmod(0o755)

        def git(*args):
            return subprocess.check_output(["git", *args], text=True, cwd=source).strip()
        git("init", "-q", "--object-format=sha1")
        git("add", ".")
        git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "fixture")
        sha = git("rev-parse", "HEAD")
        (source / "tandoor.lock").write_text("uncommitted")
        with chdir(source), patch.dict(os.environ, PATH=str(tools) + os.pathsep + os.environ["PATH"],
                                      JAVA_HOME=str(tools), ANDROID_HOME=str(tools), TMPDIR=str(self.root)):
            for expected in (0, 1):
                stream = io.StringIO()
                with redirect_stdout(stream), redirect_stderr(stream):
                    result = parity.main(["--engine", ENGINE, "--sha", sha])
                self.assertNotIn("Private", stream.getvalue())
                self.assertNotIn(str(self.root), stream.getvalue())
                self.assertEqual(result, expected, stream.getvalue())
                self.assertEqual(Path("tandoor.lock").read_text(), "uncommitted")
                if expected == 0:
                    native.write_text(native.read_text() + 'Path("tandoor.lock").write_text("changed")\n')
