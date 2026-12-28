"""Exercise Tandoor selection and the actual required CI status gate."""
import json
import os
from pathlib import Path
import subprocess
import textwrap
import unittest

from scripts.ci.tandoor_checks import checks


class TandoorSelection(unittest.TestCase):
    def test_affected_paths(self):
        for name in ("tandoor.lock", "tandoor.xdl", "features/a/tandoor.xdl",
                     "a/build.gradle.kts", "gradle/libs.versions.toml",
                     "scripts/ci/test_tandoor_hosts.py", ".github/workflows/build-runner.yml",
                     ".github/workflows/tandoor-native.yml"):
            with self.subTest(name=name):
                self.assertEqual(checks([name]), (True, False))
        self.assertEqual(checks(["androidApp/src/preview/res/values/strings.xml"]), (False, True))
        self.assertEqual(checks([".github/workflows/tandoor-preview.yml"]), (False, True))
        self.assertEqual(checks(["docs/tandoor-android.md", "shared/src/main/Test.kt"]), (False, False))
        for name in ("androidApp/build.gradle.kts", "scripts/ci/tandoor_preview.py",
                     ".github/workflows/ci.yml", "scripts/ci/tandoor_checks.py"):
            self.assertEqual(checks([name]), (True, True))

    def gate(self, native_result="success", preview_result="success", event="pull_request", **outputs):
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
                              env=dict(os.environ, NEEDS=json.dumps(needs), GITHUB_EVENT_NAME=event)).returncode

    def test_gate(self):
        selected = {"native": "true", "preview": "true"}
        self.assertEqual(self.gate(**selected), 0)
        for result in ("skipped", "failure", "cancelled"):
            self.assertNotEqual(self.gate(result, "success", **selected), 0)
            self.assertNotEqual(self.gate("success", result, **selected), 0)
        self.assertEqual(self.gate("skipped", "skipped", native="false", preview="false"), 0)
        self.assertNotEqual(self.gate("skipped", "skipped"), 0)
        for event in ("push", "workflow_dispatch"):
            self.assertEqual(self.gate("skipped", "skipped", event=event), 0)
