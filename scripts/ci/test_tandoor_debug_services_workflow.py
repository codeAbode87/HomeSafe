"""Run the workflow shell with stand-ins for the isolated Python commands."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import textwrap
import unittest


WORKFLOWS = Path(__file__).resolve().parents[2] / ".github/workflows"
WORKFLOW = (WORKFLOWS / "tandoor-debug-services.yml").read_text()
SCRIPT = textwrap.dedent(WORKFLOW.rsplit("        run: |\n", 1)[1])


class DebugServicesWorkflow(unittest.TestCase):
    def test_scoped_read_only_checks(self):
        self.assertEqual(WORKFLOW.split("on:\n", 1)[1].split("\npermissions:", 1)[0].strip(), """workflow_dispatch:
  pull_request:
    paths:
      - '.github/workflows/tandoor-debug-services.yml'
      - 'scripts/ci/tandoor_debug_services.py'
      - 'scripts/ci/tandoor_preview.py'
      - 'scripts/ci/test_tandoor_debug_services.py'
      - 'scripts/ci/test_tandoor_debug_services_workflow.py'
      - 'scripts/ci/tandoor_services_*.py'
      - 'scripts/ci/test_tandoor_services_*.py'
      - 'scripts/ci/tandoor_services_overlay.json'
      - '**/*.xdl'
      - 'tandoor.lock'""")
        self.assertIn("github.event_name == 'workflow_dispatch' || "
                      "github.event.pull_request.head.repo.full_name == github.repository", WORKFLOW)
        self.assertIn("permissions:\n  contents: read\n\njobs:", WORKFLOW)
        self.assertEqual(WORKFLOW.count("persist-credentials: false"), 2)
        for forbidden in ("secrets.", "github.token", "upload-artifact", "actions/cache", "continue-on-error",
                          "environment:", "issues:", "google-services.json", "GOOGLE_SERVICES_JSON", "pull_request_target"):
            self.assertNotIn(forbidden, WORKFLOW)

    def test_native_tooling_and_exact_revisions(self):
        native = (WORKFLOWS / "tandoor-native.yml").read_text()
        for line in WORKFLOW.splitlines():
            if line.strip().startswith(("- uses:", "python3 tests/install_sdk.py", "cargo build")):
                self.assertIn(line, native)
        self.assertRegex(WORKFLOW, r"ENGINE_SHA: [0-9a-f]{40}\n")
        self.assertIn("ref: ${{ env.ENGINE_SHA }}", WORKFLOW)
        self.assertIn("ref: ${{ github.sha }}", WORKFLOW)
        self.assertIn('test "$(git rev-parse HEAD)" = "$ENGINE_SHA"', WORKFLOW)
        self.assertIn('test "$(git -C "$GITHUB_WORKSPACE/app" rev-parse HEAD)" = "$GITHUB_SHA"', WORKFLOW)

    def test_isolation_cleanup_and_error_propagation(self):
        commands = ["unittest", "scripts.ci.tandoor_debug_services", "scripts.ci.tandoor_services_unmatched"]
        for fail in ("none", *commands):
            with self.subTest(fail=fail), TemporaryDirectory() as tmp:
                workspace = Path(tmp).resolve() / "test workspace"
                app = workspace / "app"
                engine = workspace / "tandoor/engine"
                binary = engine / "target/release/python3"
                binary.parent.mkdir(parents=True)
                app.mkdir()
                runner = Path(tmp) / "runner"
                runner.mkdir()
                (app / "fail").write_text(fail)
                binary.write_text("""#!/bin/bash
set -eu
test -z "${UNRELATED_ENV-}"
test "$TANDOOR_DEBUG_SERVICES_ENGINE" = "$(dirname "$PWD")/tandoor/engine"
test -d "$HOME"
test -d "$TMPDIR"
test "$JAVA_TOOL_OPTIONS" = "-Duser.home=$HOME -Djava.io.tmpdir=$TMPDIR"
test "$GRADLE_USER_HOME" = "$(dirname "$HOME")/gradle"
test "$TANDOOR_STORE" = "$(dirname "$HOME")/store"
test "$TANDOOR_CACHE" = off
test "$1" = -B
test "$2" = -m
echo "$3" >> calls
if [ "$3" = unittest ]; then
    test "$4" = scripts.ci.test_tandoor_debug_services_workflow
    test "$5" = scripts.ci.test_tandoor_debug_services
    test "$6" = scripts.ci.test_tandoor_services_mode
    test "$7" = scripts.ci.test_tandoor_services_overlay
    test "$8" = scripts.ci.test_tandoor_services_locked
    test "$9" = scripts.ci.test_tandoor_services_unmatched
else
    test "$4" = --engine
    test "$5" = "$TANDOOR_DEBUG_SERVICES_ENGINE"
    test "$6" = --sha
    test "$7" = revision
fi
if [ "$3" = "$(cat fail)" ]; then exit 17; fi
""")
                binary.chmod(0o755)
                result = subprocess.run(["bash", "-c", SCRIPT], cwd=app, capture_output=True, text=True,
                                        env=dict(os.environ, UNRELATED_ENV="excluded", GITHUB_SHA="revision",
                                                 GITHUB_WORKSPACE=str(workspace), RUNNER_TEMP=str(runner),
                                                 JAVA_HOME="java", ANDROID_HOME="sdk", RUNNER_OS="Linux"))
                self.assertEqual(result.returncode, 0 if fail == "none" else 17, result.stderr)
                calls = commands if fail == "none" else commands[:commands.index(fail) + 1]
                self.assertEqual((app / "calls").read_text().splitlines(), calls)
                self.assertEqual(list(runner.iterdir()), [])
