"""Exercise the nightly workflow with fake assembly, test and comparison commands."""
import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest


WORKFLOWS = Path(__file__).resolve().parents[2] / ".github/workflows"
WORKFLOW = (WORKFLOWS / "tandoor-nightly.yml").read_text()
SCRIPT = textwrap.dedent(WORKFLOW.split("      - name: Assemble once and compare both nightly runs\n")[1]
                         .split("        run: |\n")[1].split("\n      - uses:", 1)[0])


class NightlyWorkflow(unittest.TestCase):
    def test_scoped_read_only_qualification(self):
        self.assertEqual(WORKFLOW.split("  workflow_dispatch:\n", 1)[1].split("\npermissions:", 1)[0].strip(), """pull_request:
    paths:
      - '.github/workflows/device-tests-nightly.yml'
      - 'scripts/ci/test_tandoor_nightly_report.py'
      - '.github/workflows/tandoor-nightly.yml'
      - 'scripts/ci/tandoor_nightly_parity.py'
      - 'scripts/ci/test_tandoor_nightly_parity.py'
      - 'scripts/ci/test_tandoor_nightly_workflow.py'
      - 'scripts/ci/test_nightly_reference.py'""")
        self.assertIn("github.event_name == 'workflow_dispatch' || "
                      "github.event.pull_request.head.repo.full_name == github.repository", WORKFLOW)
        self.assertIn("permissions:\n  contents: read\n\njobs:", WORKFLOW)
        self.assertEqual(WORKFLOW.count("persist-credentials: false"), 2)
        for forbidden in ("secrets.", "github.token", "gradle", "issues:",
                          "continue-on-error", "report-issue", "APKSIM_INSTRUMENT"):
            self.assertNotIn(forbidden, WORKFLOW)

    def test_nightly_outputs_and_artifacts_are_scoped(self):
        self.assertIn("workflow_call:\n    inputs:\n      report:\n        type: boolean\n        default: false", WORKFLOW)
        guard = "inputs.report && (github.event_name == 'schedule' || github.event_name == 'workflow_dispatch')"
        self.assertIn("REPORT: ${{ " + guard + " }}", WORKFLOW)
        uploads = WORKFLOW.split("      - uses: actions/upload-artifact@v7")[1:]
        self.assertEqual(len(uploads), 2)
        for block, key, mode, suffix in zip(uploads, ("sharded", "single"), ("sharded", "one-process"), ("", "-one-process")):
            self.assertIn("!cancelled() && " + guard + " &&", block)
            self.assertIn(f"steps.device.outputs.{key}_reports == 'true'", block)
            self.assertIn("name: apksim-results" + suffix + "\n", block)
            self.assertIn("path: ${{ runner.temp }}/reports-" + mode + "/\n", block)
            self.assertIn("retention-days: 7", block)
            self.assertIn("if-no-files-found: error", block)
            self.assertIn("value: ${{ jobs.qualify.outputs." + key + " }}", WORKFLOW)
            self.assertIn(key + ": ${{ steps.device.outputs." + key + " || 'failure' }}", WORKFLOW)

    def test_tooling_matches_native(self):
        native = (WORKFLOWS / "tandoor-native.yml").read_text()
        for line in WORKFLOW.splitlines():
            if line.strip().startswith(("- uses:", "python3 tests/install_sdk.py", "cargo build")):
                self.assertIn(line, native)
        self.assertIn('test "$(git rev-parse HEAD)" = "$GITHUB_SHA"', WORKFLOW)
        self.assertIn('test "$(git -C ../tandoor rev-parse HEAD)" = "$ENGINE_SHA"', WORKFLOW)
        self.assertIn("ref: ${{ env.ENGINE_SHA }}", WORKFLOW)
        self.assertIn("ref: " + WORKFLOW.split("ENGINE_SHA: ")[1].splitlines()[0], native)
        self.assertIn(WORKFLOW.split("APKSIM_IMAGE: ")[1].splitlines()[0], native)

    def run_case(self, fault="", stale=False, report=False):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for path in ("scripts/ci", "app", "features/example"):
                (root / path).mkdir(parents=True)
            for path in ("tandoor.lock", "tandoor.xdl", "app/tandoor.xdl"):
                (root / path).write_text("locked")
            def git(*args):
                return subprocess.check_output(["git", *args], cwd=root, text=True).strip()
            git("init", "-q")
            git("add", ".")
            git("-c", "user.email=test@example.org", "-c", "user.name=test", "commit", "-qm", "fixture")
            if stale:
                (root / "one-process").symlink_to("missing")
            (root / "fault").write_text(fault)
            (root / "scripts/ci/tandoor_device_apks.py").write_text("""from pathlib import Path
def suites(root, lock):
    return {"androidApp": root / "androidApp"}

if __name__ == "__main__":
    Path("calls").write_text("assemble\\n")
    print("private build log")
    fault = Path("fault").read_text()
    out = Path("androidApp/build/outputs/apk")
    for file in ("debug/androidApp-debug.apk", "androidTest/debug/androidApp-debug-androidTest.apk"):
        apk = out / file
        apk.parent.mkdir(parents=True)
        apk.write_bytes(b"test")
    if fault == "missing":
        apk.unlink()
    if fault == "extra-apk":
        (out / "extra.apk").write_bytes(b"old")
    if fault == "build":
        Path("tandoor.lock").write_text("changed")
""")
            runner = root / "scripts/ci/apksim-device-tests.py"
            runner.write_text("""#!/bin/bash
set -eu
test -z "${APKSIM_INSTRUMENT-}${GITHUB_STEP_SUMMARY-}"
echo "$*" >> calls
echo "private device log" >&2
touch "$2/summary.md" "$2/results.json" "$2/app.xml" "$2/app.log" "$2/private.xml"
echo private > private-file
ln -s ../private-file "$2/other.xml"
ln private-file "$2/other-rerun.xml"
case "$(cat fault)-$2" in
  flaky-sharded) touch "$2/app-rerun.xml" ;;
  apk-sharded) echo changed > androidApp/build/outputs/apk/debug/androidApp-debug.apk ;;
  extra-sharded) touch features/example/tandoor.xdl ;;
  model-one-process) echo changed > app/tandoor.xdl ;;
  sharded-sharded|one-process-one-process) exit 1 ;;
esac
""")
            runner.chmod(0o755)
            (root / "scripts/ci/tandoor_nightly_parity.py").write_text("""from pathlib import Path
import sys
def inventory():
    return ["app", "other", "journeys"]

def collect(folder, names, single):
    assert names == ({"app", "other"} if single else set(inventory()))
    assert single == (folder.name == "one-process")
    if (folder / "app-rerun.xml").exists():
        raise ValueError("private flaky case")

if __name__ == "__main__":
    with open("calls", "a") as f:
        print(*sys.argv[1:], file=f)
    sys.exit(int(Path("fault").read_text() == "compare"))
""")
            result = subprocess.run(["bash", "-c", SCRIPT], cwd=root, text=True, capture_output=True,
                                    env=dict(os.environ, RUNNER_TEMP=temp, GITHUB_WORKSPACE=temp,
                                             JAVA_HOME=temp, ANDROID_HOME=temp, APKSIM_IMAGE="image",
                                             GITHUB_SHA=git("rev-parse", "HEAD"), APKSIM_INSTRUMENT="local",
                                             GITHUB_OUTPUT=str(root / "output"), REPORT=str(report).lower(),
                                             GITHUB_STEP_SUMMARY="summary"))
            self.assertNotIn("private", result.stdout + result.stderr)
            self.assertEqual(result.returncode == 0, not fault and not stale, result.stderr)
            self.assertFalse(list(root.glob("nightly.*")))
            output = root / "output"
            statuses = dict(row.split("=") for row in output.read_text().splitlines()) if output.exists() else {}
            for mode, key in (("sharded", "sharded"), ("one-process", "single")):
                folder = root / ("reports-" + mode)
                if not report:
                    self.assertFalse(folder.exists())
                    self.assertNotIn(key + "_reports", statuses)
                    continue
                failed = fault == mode or (fault == "flaky" and mode == "sharded")
                self.assertEqual(statuses[key], "failure" if failed else "success")
                self.assertEqual(statuses[key + "_reports"], "true")
                expected = {"summary.md", "results.json", "app.xml"}
                if fault == "flaky" and mode == "sharded":
                    expected.add("app-rerun.xml")
                self.assertEqual({p.name for p in folder.iterdir()}, expected)
            return (root / "calls").read_text().splitlines()

    def test_both_passes_and_compare_preserve_each_failure(self):
        for fault in ("", "sharded", "one-process", "compare"):
            with self.subTest(fault=fault):
                self.assertEqual(self.run_case(fault), [
                    "assemble", "image sharded", "image one-process --one-process",
                    "--sharded sharded --one-process one-process",
                ])

    def test_report_preserves_mode_outcomes_and_excludes_private_files(self):
        for fault in ("", "sharded", "one-process", "flaky", "compare"):
            with self.subTest(fault=fault):
                self.assertEqual(len(self.run_case(fault, report=True)), 4)

    def test_changed_inputs_or_stale_results_abort(self):
        for fault in ("build", "missing", "extra-apk"):
            self.assertEqual(self.run_case(fault), ["assemble"])
        for fault in ("apk", "extra"):
            self.assertEqual(self.run_case(fault), ["assemble", "image sharded"])
        self.assertEqual(self.run_case(stale=True), ["assemble", "image sharded"])
        self.assertEqual(self.run_case("model"), ["assemble", "image sharded", "image one-process --one-process"])
