"""Run the hosted selector with synthetic inventory responses and a fake clock."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest
from unittest.mock import patch


WORKFLOW = (Path(__file__).resolve().parents[2] / ".github/workflows/build-runner.yml").read_text()
DEFAULTS, SELECT = WORKFLOW.split("      - id: select\n")
IDLE = {"labels": [{"name": "homesafe-dmg"}], "busy": False, "status": "online"}
BUSY = dict(IDLE, busy=True)
ANDROID = dict(IDLE, labels=[{"name": "homesafe-android"}])


class RunnerSelection(unittest.TestCase):
    def pick(self, *responses, target="dmg", token="fake", latency=0):
        self.calls = 0
        self.elapsed = 0
        self.delays = []

        def receive(command, *, timeout, stderr):
            self.assertEqual(command, ["gh", "api", "repos/test/repo/actions/runners?per_page=100"])
            self.assertEqual(stderr, subprocess.DEVNULL)
            self.assertGreater(timeout, 0)
            self.assertLessEqual(timeout, min(10, 300 - self.elapsed))
            response = responses[min(self.calls, len(responses) - 1)]
            self.calls += 1
            self.elapsed += latency
            if isinstance(response, Exception):
                raise response
            if isinstance(response, bytes):
                return response
            return json.dumps({"runners": response}).encode()

        def sleep(delay):
            self.assertGreater(delay, 0)
            self.assertLessEqual(delay, 30)
            self.delays.append(delay)
            self.elapsed += delay

        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "out"
            script = textwrap.dedent(DEFAULTS.split("        run: |\n")[1])
            subprocess.run(["bash", "-c", script], check=True, capture_output=True,
                           env=dict(TARGET=target, GITHUB_OUTPUT=str(output)))
            defaults = dict(line.split("=") for line in output.read_text().splitlines())
            output.write_text("")
            env = dict(GH_TOKEN=token, LABEL=defaults["label"], GITHUB_OUTPUT=str(output), GITHUB_REPOSITORY="test/repo")
            with (patch.dict(os.environ, env, clear=True), patch("subprocess.check_output", side_effect=receive),
                  patch("time.monotonic", side_effect=lambda: self.elapsed), patch("time.sleep", side_effect=sleep),
                  redirect_stdout(io.StringIO())):
                exec(textwrap.dedent(SELECT.split("        run: |\n")[1]), {})
            values = dict(line.split("=") for line in output.read_text().splitlines())
            return values.get("runner", defaults["fallback"])

    def test_only_trusted_inventory_step_receives_token(self):
        self.assertIn("steps.select.outputs.runner || steps.defaults.outputs.fallback", DEFAULTS)
        self.assertIn("if: env.TRUSTED == 'true' && env.HOSTED != 'true'", SELECT)
        self.assertIn("GH_TOKEN: ${{ secrets.RUNNER_STATUS_TOKEN }}", SELECT)
        self.assertNotIn("secrets.", DEFAULTS)
        self.assertNotIn("checkout@", WORKFLOW)
        for guard in ("github.repository_id == '1353053709'", "github.actor_id == '7216340'",
                      "github.actor_id == '355892328'", "github.event.pull_request.user.id == 7216340",
                      "github.event.pull_request.user.id == 355892328", "github.ref_protected",
                      "github.event.pull_request.head.repo.full_name == github.repository",
                      "!startsWith(github.head_ref, 'dependabot/')", "github.ref == 'refs/heads/main'",
                      "vars.HOMESAFE_HOSTED_ONLY"):
            self.assertIn(guard, DEFAULTS)
        self.assertEqual(self.pick(token=""), "macos-15")
        self.assertEqual(self.calls, 0)

    def test_busy_then_available(self):
        self.assertEqual(self.pick([BUSY], [BUSY, IDLE]), "homesafe-dmg")
        self.assertEqual(self.delays, [30])
        self.assertEqual(self.pick([IDLE]), "homesafe-dmg")
        self.assertEqual(self.delays, [])

    def test_busy_is_bounded_even_with_slow_inventory(self):
        for latency in (0, 9):
            self.assertEqual(self.pick([BUSY], latency=latency), "macos-15")
            self.assertGreater(self.elapsed, 270)
            self.assertLessEqual(self.elapsed, 300)
            self.assertLessEqual(self.calls, 11)

    def test_unavailable_inventory_ends_wait_immediately(self):
        for result in ([], [dict(BUSY, status="offline")], [ANDROID], b"invalid", b"{}",
                       subprocess.TimeoutExpired("gh", 10), subprocess.CalledProcessError(1, "gh")):
            with self.subTest(result=result):
                self.assertEqual(self.pick(result), "macos-15")
                self.assertEqual(self.delays, [])
                self.assertEqual(self.pick([BUSY], result, [IDLE]), "macos-15")
                self.assertEqual(self.delays, [30])

    def test_android_remains_single_snapshot(self):
        self.assertEqual(self.pick([ANDROID], target="android"), "homesafe-android")
        self.assertEqual(self.pick([dict(ANDROID, busy=True)], [ANDROID], target="android"), "ubuntu-24.04")
        self.assertEqual(self.calls, 1)
        self.assertEqual(self.delays, [])
        self.assertEqual(self.pick([IDLE], target="android"), "ubuntu-24.04")
