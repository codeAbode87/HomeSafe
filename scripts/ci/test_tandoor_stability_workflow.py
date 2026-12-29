"""The same-repository PR job must test coverage and compare fresh compiler reports."""
from pathlib import Path
import re
import unittest


WORKFLOW = (Path(__file__).resolve().parents[2] / ".github/workflows/tandoor-stability.yml").read_text()


class StabilityWorkflowTest(unittest.TestCase):
    def test_triggers_for_existing_and_new_modules(self):
        triggers = WORKFLOW.split("  pull_request:\n    paths:\n", 1)[1].split("\npermissions:", 1)[0]
        paths = set(re.findall(r"^      - '([^']+)'$", triggers, re.M))
        self.assertEqual(paths, {
            ".github/workflows/tandoor-stability.yml", "scripts/ci/tandoor_stability*.py",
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
                          'scripts.ci.test_tandoor_stability_workflow')
        compare = job.index('python3 -B -m scripts.ci.tandoor_stability_native --sha "$GITHUB_SHA" '
                            '--jars "$RUNNER_TEMP/jars"')
        self.assertLess(job.index("gate.check_sources(gate.ROOT)"), job.index("native.artifact("))
        self.assertLess(tests, compare)
        for forbidden in ("continue-on-error", "actions/cache", "download-artifact", "upload-artifact", "secrets."):
            self.assertNotIn(forbidden, WORKFLOW)
