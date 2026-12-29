"""Exercise the qualification workflow's two build commands without an Android SDK."""
import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest


WORKFLOW = (Path(__file__).resolve().parents[2] / ".github/workflows/tandoor-baseline.yml").read_text()
STEP = WORKFLOW.split("- name: Build qualification APKs", 1)[1].split("\n      - name:", 1)[0]
SCRIPT = textwrap.dedent(STEP.split("        run: |\n", 1)[1])
SHA = "12345678" * 5


class BaselineReferenceWorkflow(unittest.TestCase):
    def test_gate_precedes_capture_and_tracks_helpers(self):
        paths = WORKFLOW.split("    paths:\n", 1)[1].split("permissions:", 1)[0]
        for script in ("tandoor_baseline*", "test_tandoor_baseline*", "tandoor_preview", "tandoor_benchmark_native"):
            self.assertIn(f"      - 'scripts/ci/{script}.py'", paths)
        self.assertIn("working-directory: app", STEP)
        self.assertNotIn("continue-on-error", WORKFLOW)
        self.assertNotIn("upload-artifact", WORKFLOW)
        self.assertNotIn("secrets.", WORKFLOW)
        self.assertLess(WORKFLOW.index("tandoor_baseline_reference.py"), WORKFLOW.index("headless.sh"))

    def run_gate(self, event, fail=None):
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
                       GITHUB_SHA=SHA, GITHUB_EVENT_NAME=event)
            result = subprocess.run(["bash", "-c", SCRIPT], cwd=app, env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 43 if fail else 0, result.stderr)
            flags = ["--fixture-weather"] if event == "pull_request" else []
            work = str(root / "baseline-build")
            expected = ["-B", "scripts/ci/tandoor_baseline.py", "assemble", work, *flags]
            if fail != "scripts/ci/tandoor_baseline.py":
                expected.extend(["-B", "scripts/ci/tandoor_baseline_reference.py", work, "--sha", SHA, *flags])
            self.assertEqual((scratch / "tmp/commands").read_text().splitlines(), expected)

    def test_common_weather_mode_and_exact_sha(self):
        for event in ("pull_request", "workflow_dispatch"):
            with self.subTest(event=event):
                self.run_gate(event)

    def test_either_failure_blocks_capture(self):
        for script in ("scripts/ci/tandoor_baseline.py", "scripts/ci/tandoor_baseline_reference.py"):
            with self.subTest(script=script):
                self.run_gate("pull_request", fail=script)
