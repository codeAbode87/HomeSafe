"""The same-repository PR job must test coverage and compare fresh compiler reports."""
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from textwrap import dedent
import unittest

from scripts.ci.tandoor_stability import MODULES


WORKFLOW = (Path(__file__).resolve().parents[2] / ".github/workflows/tandoor-stability.yml").read_text()


class StabilityWorkflowTest(unittest.TestCase):
    def test_triggers_for_existing_and_new_modules(self):
        triggers = WORKFLOW.split("  pull_request:\n    paths:\n", 1)[1].split("\npermissions:", 1)[0]
        paths = set(re.findall(r"^      - '([^']+)'$", triggers, re.M))
        self.assertEqual(paths, {
            ".github/workflows/tandoor-stability.yml", "scripts/ci/tandoor_preview.py",
            "scripts/ci/tandoor_stability*.py",
            "scripts/ci/tandoor_stability/**", "scripts/ci/test_tandoor_stability*.py",
            "**/*.stability", "compose_stability_config.conf", "**/build.gradle", "**/build.gradle.kts", "settings.gradle",
            "settings.gradle.kts", "gradle/libs.versions.toml", "**/tandoor.xdl", "tandoor.lock",
            "**/src/commonMain/**/*.kt", "**/src/androidMain/**/*.kt",
        })

    def test_coverage_tests_precede_fresh_comparison(self):
        self.assertIn("github.event.pull_request.head.repo.full_name == github.repository", WORKFLOW)
        self.assertIn("permissions:\n  contents: read", WORKFLOW)
        job = " ".join(WORKFLOW.replace("\\\n", " ").split())
        tests = job.index('STABILITY_JARS="$RUNNER_TEMP/jars" python3 -B -m unittest '
                          'scripts.ci.test_tandoor_stability scripts.ci.test_tandoor_stability_native '
                          'scripts.ci.test_tandoor_stability_artifacts scripts.ci.test_tandoor_stability_workflow')
        compare = job.index('python3 -B -m scripts.ci.tandoor_stability_native --sha "$GITHUB_SHA" '
                            '--jars "$RUNNER_TEMP/jars" --output "$RUNNER_TEMP/stability-output" >/dev/null 2>&1')
        guard = job.index('test ! -e "$RUNNER_TEMP/stability-output" && test ! -L "$RUNNER_TEMP/stability-output" || exit 1')
        self.assertLess(guard, job.index('env -i PATH="$GITHUB_WORKSPACE/tandoor/engine/target/release:$PATH"'))
        self.assertLess(compare, job.index('python3 -B - "$RUNNER_TEMP/stability-output"'))
        self.assertLess(job.index("gate.check_sources(gate.ROOT)"), job.index("native.artifact("))
        self.assertLess(tests, compare)
        for forbidden in ("continue-on-error", "actions/cache", "download-artifact", "upload-artifact", "secrets."):
            self.assertNotIn(forbidden, WORKFLOW)

    def test_staged_files_are_complete_and_exclusive(self):
        script = dedent(WORKFLOW.split("<<'PYTHON'\n", 1)[1].split("\n          PYTHON", 1)[0])
        with TemporaryDirectory() as temp:
            root = Path(temp) / "stability-output"

            def verify(success):
                result = subprocess.run([sys.executable, "-B", "-", str(root)], input=script, text=True,
                                        cwd=Path(__file__).resolve().parents[2], capture_output=True)
                self.assertEqual(result.returncode == 0, success, result.stderr)
                self.assertNotIn("private-content", result.stdout + result.stderr)

            self.assertEqual(len(MODULES), 11)
            for module in MODULES:
                report = root / "reports" / module / "stability-info.json"
                report.parent.mkdir(parents=True)
                report.write_text("private-content")
            apk = root / "androidApp-debug.apk"
            verify(False)
            apk.touch()
            verify(False)
            apk.write_bytes(b"private-content")
            verify(True)
            extra = root / "extra.log"
            extra.write_text("private-content")
            verify(False)
            extra.unlink()
            other = root / "reports/unknown/stability-info.json"
            other.parent.mkdir()
            report.rename(other)
            verify(False)
            other.rename(Path(temp) / "elsewhere")
            verify(False)
            report.symlink_to(Path(temp) / "elsewhere")
            verify(False)
