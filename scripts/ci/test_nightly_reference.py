"""Exercise the Gradle device plan on a PR merge with a usable cached record."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import textwrap
import unittest


WORKFLOW = (Path(__file__).resolve().parents[2] / ".github/workflows/apksim.yml").read_text()
PLAN = textwrap.dedent(WORKFLOW.split("        id: plan\n", 1)[1].split("        run: |\n", 1)[1]
                      .split("\n      - ", 1)[0])


class NightlyReference(unittest.TestCase):
    def plan(self, path, event="pull_request"):
        with TemporaryDirectory() as temp:
            root = Path(temp)

            def git(*args):
                return subprocess.check_output(["git", *args], cwd=root, text=True).strip()

            git("init", "-q", "-b", "main")
            git("config", "user.name", "Test")
            git("config", "user.email", "test@example.invalid")
            git("remote", "add", "origin", ".")
            git("commit", "-qm", "base", "--allow-empty")
            git("checkout", "-qb", "change")
            file = root / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text("change")
            git("add", path)
            git("commit", "-qm", "change")
            git("checkout", "-q", "main")
            git("merge", "--no-ff", "-qm", "merge", "change")
            # The cached diff is empty. Only HEAD^1 sees the PR's change.
            key = "axiom-v3-device-main-" + git("rev-parse", "HEAD")
            output = root / "output"
            env = dict(os.environ, GITHUB_EVENT_NAME=event, GOLDEN_KEY=key, GITHUB_OUTPUT=str(output))
            result = subprocess.run(["bash", "-c", 'axiom() { test "$1" = select; }\n' + PLAN],
                                    cwd=root, env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            return output.read_text().strip()

    def test_nightly_changes_run_every_test(self):
        self.assertIn("fetch-depth: ${{ github.event_name == 'pull_request' && 2 || 1 }}", WORKFLOW)
        for path in (".github/workflows/device-tests-nightly.yml", "scripts/ci/test_tandoor_nightly_report.py",
                     ".github/workflows/tandoor-nightly.yml", "scripts/ci/tandoor_nightly_parity.py",
                     "scripts/ci/test_tandoor_nightly_parity.py", "scripts/ci/test_tandoor_nightly_workflow.py",
                     "scripts/ci/test_nightly_reference.py"):
            with self.subTest(path=path):
                self.assertEqual(self.plan(path), "selected=false")

    def test_ordinary_pr_and_main_keep_selection(self):
        self.assertEqual(self.plan("app/Example.kt"), "selected=true")
        self.assertEqual(self.plan(".github/workflows/tandoor-nightly.yml", "push"), "selected=true")
