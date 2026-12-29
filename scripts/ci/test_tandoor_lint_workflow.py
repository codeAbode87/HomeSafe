"""Run the workflow shell with stand-ins for the Gradle and Python commands."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import textwrap
import unittest


WORKFLOWS = Path(__file__).resolve().parents[2] / ".github/workflows"
WORKFLOW = (WORKFLOWS / "tandoor-lint-parity.yml").read_text()
SCRIPT = textwrap.dedent(WORKFLOW.rsplit("        run: |\n", 1)[1])


class LockedLintWorkflow(unittest.TestCase):
    def test_scoped_read_only_checks(self):
        self.assertEqual(WORKFLOW.split("on:\n", 1)[1].split("\npermissions:", 1)[0].strip(), """workflow_dispatch:
  pull_request:
    paths:
      - '.github/workflows/tandoor-lint-parity.yml'
      - '.github/workflows/android-lint-nightly.yml'
      - 'scripts/ci/tandoor_downloads.py'
      - 'scripts/ci/test_tandoor_downloads.py'
      - 'scripts/ci/tandoor_nightly_lint.py'
      - 'scripts/ci/test_tandoor_nightly_lint*.py'
      - 'scripts/ci/tandoor_services_*'
      - 'scripts/ci/tandoor_lint_parity.py'
      - 'scripts/ci/test_tandoor_lint_parity.py'
      - 'scripts/ci/test_tandoor_lint_workflow.py'
      - 'scripts/ci/tandoor_greenlight.py'
      - 'scripts/ci/test_tandoor_greenlight.py'
      - 'greenlight.toml'
      - 'config/greenlight/**'
      - 'androidApp/lint-baseline.xml'""")
        self.assertIn("github.event_name == 'workflow_dispatch' || "
                      "github.event.pull_request.head.repo.full_name == github.repository", WORKFLOW)
        self.assertIn("permissions:\n  contents: read\n\njobs:", WORKFLOW)
        self.assertEqual(WORKFLOW.count("persist-credentials: false"), 2)
        for forbidden in ("secrets.", "github.token", "upload-artifact", "actions/cache/save", "actions/cache@", "continue-on-error",
                          "environment:", "issues:", "google-services.json"):
            self.assertNotIn(forbidden, WORKFLOW)

    def test_native_tooling_and_exact_revisions(self):
        native = (WORKFLOWS / "tandoor-native.yml").read_text()
        for line in WORKFLOW.splitlines():
            if line.strip().startswith(("- uses:", "python3 tests/install_sdk.py", "cargo build")):
                self.assertIn(line, native)
        install = WORKFLOW.split("        id: greenlight\n", 1)[1].split("      - name:", 1)[0]
        self.assertIn("uses: aglose/greenlight@06b1bf87f67e0ac7bc34d598e004e8ad03a555b4 # v0.6.0", install)
        self.assertIn("version: v0.6.0", install)
        self.assertIn("args: ''", install)
        self.assertIn("cache: 'false'", install)
        self.assertIn("GREENLIGHT_BIN: ${{ steps.greenlight.outputs.binary-path }}", WORKFLOW)
        self.assertIn("GREENLIGHT_VERSION: ${{ steps.greenlight.outputs.version }}", WORKFLOW)
        self.assertRegex(WORKFLOW, r"ENGINE_SHA: [0-9a-f]{40}\n")
        self.assertIn("ref: ${{ env.ENGINE_SHA }}", WORKFLOW)
        self.assertIn("ref: ${{ github.sha }}", WORKFLOW)
        self.assertIn('test "$(git rev-parse HEAD)" = "$ENGINE_SHA"', WORKFLOW)
        self.assertIn('test "$(git -C "$GITHUB_WORKSPACE/app" rev-parse HEAD)" = "$GITHUB_SHA"', WORKFLOW)

    def test_isolation_cleanup_and_error_propagation(self):
        calls = ["unittest", "inputs", "gradle", "inputs", "scripts.ci.tandoor_nightly_lint", "inputs"]
        for fail in ("none", "unittest", "gradle", "scripts.ci.tandoor_nightly_lint"):
            with self.subTest(fail=fail), TemporaryDirectory() as tmp:
                workspace = Path(tmp).resolve() / "test workspace"
                app = workspace / "app"
                engine = workspace / "tandoor/engine"
                binary = engine / "target/release/python3"
                binary.parent.mkdir(parents=True)
                app.mkdir()
                greenlight = workspace / "greenlight"
                greenlight.write_text("#!/bin/bash\nexit 1\n")
                greenlight.chmod(0o700)
                runner = Path(tmp) / "runner"
                runner.mkdir()
                (app / "fail").write_text(fail)
                gradle = app / "gradlew"
                gradle.write_text("""#!/bin/bash
set -eu
test -z "${UNRELATED_ENV-}"
test "$*" = "--no-daemon --no-scan --no-build-cache --max-workers=2 :androidApp:lintDebug"
echo gradle >> calls
if [ "$(cat fail)" = gradle ]; then exit 17; fi
""")
                gradle.chmod(0o755)
                binary.write_text("""#!/bin/bash
set -eu
test -z "${UNRELATED_ENV-}"
test "$(command -v greenlight)" = "$(dirname "$PWD")/greenlight"
test "$TANDOOR_LINT_ENGINE" = "$(dirname "$PWD")/tandoor/engine"
test -d "$HOME"
test -d "$TMPDIR"
test "$JAVA_TOOL_OPTIONS" = "-Duser.home=$HOME -Djava.io.tmpdir=$TMPDIR"
test "$GRADLE_USER_HOME" = "$(dirname "$HOME")/gradle"
test "$TANDOOR_STORE" = "$(dirname "$HOME")/store"
test "$TANDOOR_CACHE" = off
test "$1" = -B
if [ "$2" = - ]; then
    test "$3" = revision
    grep -q 'check_inputs(Path.cwd()' || exit 1
    echo inputs >> calls
    exit 0
fi
test "$2" = -m
echo "$3" >> calls
if [ "$3" = unittest ]; then
    test "$4" = scripts.ci.test_tandoor_lint_workflow
    test "$5" = scripts.ci.test_tandoor_lint_parity
    test "$6" = scripts.ci.test_tandoor_nightly_lint_workflow
    test "$7" = scripts.ci.test_tandoor_nightly_lint
    test "$8" = scripts.ci.test_tandoor_greenlight
    test "$9" = scripts.ci.test_tandoor_downloads
else
    test "$4" = --engine
    test "$5" = "$TANDOOR_LINT_ENGINE"
    test "$6" = --sha
    test "$7" = revision
    test "$8" = --downloads
    test "$9" = "$(dirname "$(dirname "$TMPDIR")")/tandoor-store/files"
    test "$#" = 9
fi
if [ "$3" = "$(cat fail)" ]; then exit 17; fi
""")
                binary.chmod(0o755)
                result = subprocess.run(["bash", "-c", SCRIPT], cwd=app, capture_output=True, text=True,
                                        env=dict(os.environ, UNRELATED_ENV="excluded", GITHUB_SHA="revision",
                                                 GREENLIGHT_BIN=str(greenlight), GREENLIGHT_VERSION="v0.6.0",
                                                 PATH=f"{workspace}:{os.environ['PATH']}",
                                                 GITHUB_WORKSPACE=str(workspace), RUNNER_TEMP=str(runner),
                                                 JAVA_HOME="java", ANDROID_HOME="sdk", RUNNER_OS="Linux"))
                expected = calls if fail == "none" else calls[:calls.index(fail) + 1]
                self.assertEqual(result.returncode, {"none": 0, "gradle": 1}.get(fail, 17), result.stderr)
                self.assertEqual((app / "calls").read_text().splitlines(), expected)
                self.assertEqual(list(runner.iterdir()), [])
