"""Exercise the qualification workflow's two build commands without an Android SDK."""
import base64
import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest


WORKFLOW = (Path(__file__).resolve().parents[2] / ".github/workflows/tandoor-baseline.yml").read_text()
STEP = WORKFLOW.split("- name: Build qualification APKs", 1)[1].split("\n      - name:", 1)[0]
SCRIPT = textwrap.dedent(STEP.split("        run: |\n", 1)[1])
STAGE = WORKFLOW.split("- name: Stage optional weekly Firebase client", 1)[1].split("\n      - name:", 1)[0]
DECODE = textwrap.dedent(STAGE.split("        run: |\n", 1)[1])
CLEANUP = WORKFLOW.split("- name: Remove private profile inputs", 1)[1]
SHA = "12345678" * 5


class BaselineReferenceWorkflow(unittest.TestCase):
    def test_gate_precedes_capture_and_tracks_helpers(self):
        paths = WORKFLOW.split("    paths:\n", 1)[1].split("permissions:", 1)[0]
        for script in ("tandoor_baseline*", "test_tandoor_baseline*", "tandoor_preview", "tandoor_benchmark_native"):
            self.assertIn(f"      - 'scripts/ci/{script}.py'", paths)
        self.assertIn("working-directory: app", STEP)
        self.assertNotIn("continue-on-error", WORKFLOW)
        self.assertLess(WORKFLOW.index("headless.sh"), WORKFLOW.index("upload-artifact"))
        self.assertIn("if: (github.event_name == 'workflow_dispatch' || github.event_name == 'schedule') && github.ref == 'refs/heads/main' "
                      "&& github.ref_protected", STAGE)
        self.assertIn("GOOGLE_SERVICES_JSON: ${{ secrets.GOOGLE_SERVICES_JSON }}", STAGE)
        self.assertNotIn("secrets.", WORKFLOW.replace(STAGE, ""))
        self.assertIn("SERVICES_MODE: ${{ steps.services.outputs.mode }}", STEP)
        self.assertIn("if: always()", CLEANUP)
        self.assertLess(WORKFLOW.index("tandoor_baseline_reference.py"), WORKFLOW.index("headless.sh"))

    def test_optional_weekly_input_private_and_fail_closed(self):
        for encoded, expected in (("", "absent"), (base64.b64encode(b"synthetic-only").decode(), "weekly"),
                                  ("not-base64!", None), ("\n", None)):
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                scratch = root / "qualification"
                scratch.mkdir(mode=0o700)
                output = root / "out"
                env = dict(PATH=os.environ["PATH"], RUNNER_TEMP=str(root), GOOGLE_SERVICES_JSON=encoded,
                           GITHUB_OUTPUT=str(output))
                result = subprocess.run(["bash", "-c", DECODE], env=env, capture_output=True)
                self.assertEqual(result.stdout + result.stderr, b"")
                self.assertEqual(result.returncode == 0, expected is not None)
                if expected:
                    self.assertEqual(output.read_text(), f"mode={expected}\n")
                    client = scratch / "services.json"
                    self.assertEqual(client.exists(), expected == "weekly")
                    if client.exists():
                        self.assertEqual(client.read_bytes(), b"synthetic-only")
                        self.assertEqual(client.stat().st_mode & 0o777, 0o600)
                else:
                    self.assertFalse(output.exists())
                (root / "baseline-build").mkdir()
                subprocess.run(["bash", "-c", CLEANUP.split("run: ")[1]], check=True,
                               env=dict(PATH=os.environ["PATH"], RUNNER_TEMP=str(root)))
                self.assertFalse(scratch.exists())
                self.assertFalse((root / "baseline-build").exists())

    def run_gate(self, event, fail=None, mode="", missing=False):
        with tempfile.TemporaryDirectory(prefix="profile inputs ") as tmp:
            root = Path(tmp).resolve()
            scratch = root / "qualification"
            for folder in ("home", "tmp", "bin"):
                (scratch / folder).mkdir(parents=True)
            app = root / "app"
            app.mkdir()
            # Record argument boundaries, require isolation, and reject any
            # reference build that starts before the clean replay is removed.
            fake = scratch / "bin/python3"
            fake.write_text("""#!/bin/bash
set -eu
test "${PRIVATE_INPUT-unset}" = unset
test "${GITHUB_SHA-unset}" = unset
test "$HOME" -ef "$PWD/../qualification/home"
test "${GOOGLE_SERVICES_JSON-unset}" = unset
test "${SERVICES_MODE-unset}" = unset
if [ "$1" = -I ]; then
    test "$3" = scripts/ci/tandoor_baseline_services.py
    test "$4" = fixture
    printf 'synthetic' > "$5"
    printf '%s\\n' "$@" >> "$TMPDIR/commands"
    exit 0
fi
test "$JAVA_HOME" = /jdk
test "$ANDROID_HOME" = /sdk
test "$RUNNER_OS" = Linux
test "$TANDOOR_CMDLINE_TOOLS" = 24.0
test "$TMPDIR" -ef "$PWD/../qualification/tmp"
printf '%s\\n' "$@" >> "$TMPDIR/commands"
if [ "$2" = scripts/ci/tandoor_baseline.py ]; then
    mkdir -p "$4/replay"
else
    test -d "$3"
    test ! -e "$3/replay"
fi
if [ -f "$TMPDIR/fail" ] && [ "$(cat "$TMPDIR/fail")" = "$2" ]; then exit 43; fi
""")
            fake.chmod(0o700)
            if fail:
                (scratch / "tmp/fail").write_text(fail)
            env = dict(PATH=os.environ["PATH"], RUNNER_TEMP=str(root), RUNNER_OS="Linux",
                       JAVA_HOME="/jdk", ANDROID_HOME="/sdk", PRIVATE_INPUT="private",
                       GITHUB_SHA=SHA, GITHUB_EVENT_NAME=event, GOOGLE_SERVICES_JSON="private",
                       SERVICES_MODE=mode)
            client = scratch / "services.json"
            if mode == "weekly" and not missing:
                client.write_text("synthetic")
            result = subprocess.run(["bash", "-c", SCRIPT], cwd=app, env=env, capture_output=True, text=True)
            self.assertNotIn("private", result.stdout + result.stderr)
            if missing:
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((scratch / "tmp/commands").exists())
                return
            self.assertEqual(result.returncode, 43 if fail else 0, result.stderr)
            flags = ["--fixture-weather"] if event == "pull_request" else []
            work = str(root / "baseline-build")
            expected = []
            if event == "pull_request":
                expected.extend(["-I", "-B", "scripts/ci/tandoor_baseline_services.py", "fixture", str(client)])
            if event == "pull_request" or mode == "weekly":
                flags += ["--services", str(client)]
            expected.extend(["-B", "scripts/ci/tandoor_baseline.py", "assemble", work, *flags])
            if fail != "scripts/ci/tandoor_baseline.py":
                expected.extend(["-B", "scripts/ci/tandoor_baseline_reference.py", work, "--sha", SHA, *flags])
            self.assertEqual((scratch / "tmp/commands").read_text().splitlines(), expected)

    def test_common_weather_mode_and_exact_sha(self):
        for event in ("pull_request", "workflow_dispatch", "schedule"):
            with self.subTest(event=event):
                self.run_gate(event)

    def test_protected_manual_uses_weekly_client_when_present(self):
        self.run_gate("workflow_dispatch", mode="weekly")
        self.run_gate("workflow_dispatch", mode="absent")
        self.run_gate("workflow_dispatch", mode="weekly", missing=True)
        self.run_gate("schedule", mode="weekly")
        self.run_gate("schedule", mode="absent")
        self.run_gate("schedule", mode="weekly", missing=True)

    def test_either_failure_blocks_capture(self):
        for script in ("scripts/ci/tandoor_baseline.py", "scripts/ci/tandoor_baseline_reference.py"):
            with self.subTest(script=script):
                self.run_gate("pull_request", fail=script)
