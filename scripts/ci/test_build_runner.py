"""Exercise the actual hosted selector with a fake runner inventory."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest


WORKFLOW = Path(__file__).resolve().parents[2] / ".github/workflows/build-runner.yml"


class RunnerSelection(unittest.TestCase):
    def pick(self, target="dmg", label="homesafe-dmg", status="online", busy=False,
             trusted="true", hosted="false", token="fake", failure=False):
        script = textwrap.dedent(WORKFLOW.read_text().split("        run: |\n", 1)[1])
        with tempfile.TemporaryDirectory() as tmp:
            gh = Path(tmp) / "gh"
            gh.write_text('#!/bin/sh\nexit 1\n' if failure else '#!/bin/sh\necho "$INVENTORY"\n')
            gh.chmod(0o700)
            output = Path(tmp) / "out"
            inventory = {"runners": [{"labels": [{"name": label}], "busy": busy, "status": status}]}
            env = dict(PATH=tmp + os.pathsep + os.environ["PATH"], TARGET=target,
                       GH_TOKEN=token, TRUSTED=trusted, HOSTED=hosted, GITHUB_OUTPUT=str(output),
                       GITHUB_REPOSITORY="test/repo", INVENTORY=json.dumps(inventory))
            subprocess.run(["bash", "-c", script], env=env, check=True, capture_output=True)
            return output.read_text().strip()

    def test_idle_matching_runner(self):
        self.assertEqual(self.pick(), "runner=homesafe-dmg")
        self.assertEqual(self.pick(target="android", label="homesafe-android"), "runner=homesafe-android")

    def test_fallback(self):
        for change in [dict(busy=True), dict(status="offline"), dict(label="homesafe-ios"),
                       dict(trusted="false"), dict(hosted="true"), dict(token=""), dict(failure=True)]:
            with self.subTest(change=change):
                self.assertEqual(self.pick(**change), "runner=macos-15")
        self.assertEqual(self.pick(target="android"), "runner=ubuntu-24.04")
