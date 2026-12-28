"""Exercise Tandoor selection and the actual required CI status gate."""
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import textwrap
import unittest

from scripts.ci.tandoor_checks import checks


class TandoorSelection(unittest.TestCase):
    def test_affected_paths(self):
        for name in ("tandoor.lock", "tandoor.xdl", "features/a/tandoor.xdl",
                     "a/build.gradle.kts", "androidApp/lint-baseline.xml", "greenlight.toml",
                     "config/greenlight/baseline.txt", "config/greenlight/compose.yml",
                     "scripts/ci/test_tandoor_hosts.py", ".github/workflows/build-runner.yml",
                     ".github/workflows/tandoor-native.yml", "scripts/ci/apksim-device-tests.py"):
            with self.subTest(name=name):
                self.assertEqual(checks([name]), (True, False))
        self.assertEqual(checks(["androidApp/src/preview/res/values/strings.xml"]), (False, True))
        self.assertEqual(checks(["androidApp/proguard-rules.pro"]), (False, True))
        self.assertEqual(checks([".github/workflows/tandoor-preview.yml"]), (False, True))
        self.assertEqual(checks(["docs/tandoor-android.md", "shared/src/main/Test.kt"]), (False, False))
        for name in ("androidApp/build.gradle.kts", "gradle/libs.versions.toml", "scripts/ci/tandoor_preview.py",
                     ".github/workflows/ci.yml", "scripts/ci/tandoor_checks.py"):
            self.assertEqual(checks([name]), (True, True))

    def test_rename_out_of_preview_on_a_two_commit_checkout(self):
        selector = Path(__file__).with_name("tandoor_checks.py").resolve()
        with TemporaryDirectory() as folder:
            root = Path(folder)

            def git(*args):
                subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                                "-c", "commit.gpgSign=false", *args], cwd=root, check=True, capture_output=True)

            git("init", "-q")
            old = root / "androidApp/src/preview/old.xml"
            old.parent.mkdir(parents=True)
            old.write_text("preview")
            git("add", ".")
            git("commit", "-qm", "base")
            git("mv", str(old), "elsewhere.xml")
            git("commit", "-qm", "move")
            git("clone", "-q", "--depth=2", root.as_uri(), "checkout")
            result = subprocess.check_output(["python3", "-I", "-B", str(selector)],
                                             cwd=root / "checkout", text=True,
                                             env=dict(os.environ, GITHUB_EVENT_NAME="pull_request"))
            self.assertEqual(result.splitlines(), ["native=false", "preview=true"])

    def test_dispatched_branch_compares_every_commit_with_main(self):
        selector = Path(__file__).with_name("tandoor_checks.py").resolve()
        with TemporaryDirectory() as folder:
            root = Path(folder)

            def git(*args):
                subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                                "-c", "commit.gpgSign=false", *args], cwd=root, check=True, capture_output=True)

            def commit(name):
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text(name)
                git("add", ".")
                git("commit", "-qm", name)

            def select():
                git("clone", "-q", "--branch=update", root.as_uri(), "checkout")
                result = subprocess.run(["python3", "-I", "-B", str(selector)], cwd=root / "checkout", text=True,
                                        capture_output=True, env=dict(os.environ, GITHUB_EVENT_NAME="workflow_dispatch"))
                shutil.rmtree(root / "checkout")
                return result

            git("init", "-q", "--initial-branch=main")
            commit("README.md")
            git("switch", "-qc", "update")
            commit("tandoor.lock")
            commit("shared/Repair.kt")
            # What main gained since the branch left it is not the branch's change.
            git("switch", "-q", "main")
            commit("androidApp/src/preview/new.xml")
            git("switch", "-q", "update")
            self.assertEqual(select().stdout.splitlines(), ["native=true", "preview=false"])
            # No base to compare with must fail the job, not select nothing.
            git("branch", "-qm", "main", "elsewhere")
            result = select()
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "")

    def gate(self, native_result="success", preview_result="success", ref="refs/pull/1/merge", **outputs):
        ci = (Path(__file__).resolve().parents[2] / ".github/workflows/ci.yml").read_text()
        gate = ci.split("      - name: Fail unless every job succeeded", 1)[1]
        script = textwrap.dedent(gate.split("        run: |\n", 1)[1].split("      # What already-tested", 1)[0])
        needs = {
            "already-tested": {"result": "success", "outputs": outputs},
            "tandoor-native": {"result": native_result}, "tandoor-preview": {"result": preview_result},
            "ios-watch": {"result": "success", "outputs": {"result": "passed"}},
            "ios-hosted": {"result": "skipped"},
        }
        return subprocess.run(["bash", "-e", "-c", script], capture_output=True,
                              env=dict(os.environ, NEEDS=json.dumps(needs), GITHUB_REF=ref)).returncode

    def test_gate(self):
        selected = {"native": "true", "preview": "true"}
        # A pull request, and a run the automation starts on its branch.
        for ref in ("refs/pull/1/merge", "refs/heads/dependabot/gradle/app"):
            with self.subTest(ref=ref):
                self.assertEqual(self.gate(ref=ref, **selected), 0)
                for result in ("skipped", "failure", "cancelled"):
                    self.assertNotEqual(self.gate(result, "success", ref=ref, **selected), 0)
                    self.assertNotEqual(self.gate("success", result, ref=ref, **selected), 0)
                self.assertEqual(self.gate("skipped", "skipped", ref=ref, native="false", preview="false"), 0)
                # The selector never ran or said nothing.
                self.assertNotEqual(self.gate("skipped", "skipped", ref=ref), 0)
        self.assertEqual(self.gate("skipped", "skipped", ref="refs/heads/main"), 0)
        self.assertNotEqual(self.gate("failure", "skipped", ref="refs/heads/main"), 0)

    def test_selector_runs_wherever_the_gate_needs_it(self):
        ci = (Path(__file__).resolve().parents[2] / ".github/workflows/ci.yml").read_text()
        job = ci.split("\n  already-tested:\n", 1)[1].split("\n  android-ui:\n", 1)[0]
        steps = [step for step in job.split("\n      - ") if "scripts/ci/tandoor_checks.py" in step or "fetch-depth" in step]
        self.assertEqual(len(steps), 2)
        for step in steps:
            self.assertIn("if: github.ref != 'refs/heads/main'\n", step)
        gate = ci.split("\n  ci-green:\n", 1)[1].split("    steps:\n", 1)[0]
        # A skipped required check counts as passed, so the gate itself must always run.
        self.assertIn("\n    if: always()\n", gate)
        for job in ("already-tested", "tandoor-native", "tandoor-preview"):
            self.assertIn(job, gate.split("needs: [", 1)[1].split("]", 1)[0].split(", "))
