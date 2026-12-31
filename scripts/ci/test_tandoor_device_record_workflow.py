"""Exercise the optional native Axiom steps with stand-ins, without starting apksim."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.ci.test_tandoor_device_parity_workflow import NATIVE, run_script, step

DECIDE = step(NATIVE, "Decide whether to record native device tests")
RECORD = step(NATIVE, "Record all native device tests and check per-suite snapshots")


class NativeRecordingWorkflow(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.env = dict(PATH=f"{self.bin}:{os.environ['PATH']}", AXIOM_HOME=str(self.root),
                        GITHUB_SHA="a" * 40, GITHUB_OUTPUT=str(self.root / "output"), DEVICE_PART="other")

    def tool(self, name, body):
        path = self.bin / name
        path.write_text("#!/bin/bash\nset -eu\n" + body)
        path.chmod(0o755)

    def test_full_run_precedes_optional_gate(self):
        full = step(NATIVE, "Run this part's device suites with Tandoor APKs")
        self.assertLess(NATIVE.index(full), NATIVE.index(DECIDE))
        self.assertIn("ref: ${{ github.sha }}", NATIVE)
        self.assertIn("working-directory: app", RECORD)
        self.assertNotIn("--record", full)
        self.assertNotIn("--selected", RECORD)
        self.assertNotIn("continue-on-error", RECORD)
        self.assertNotIn("secrets.", RECORD)
        self.assertIn("github.event_name == 'workflow_dispatch' && inputs.record-device", DECIDE)
        self.assertIn("github.event.pull_request.head.repo.full_name == github.repository", DECIDE)
        self.assertIn("fetch-depth: ${{ github.event_name == 'pull_request' && 2 || 1 }}", NATIVE)
        self.assertIn("default: false", NATIVE.split("record-device:")[1].split("workflow_call:")[0])
        self.assertEqual(2, NATIVE.count("if: steps.record.outputs.enabled == 'true'"))
        self.assertIn("aglose/axiomatic@8308606ab9f5f5c6647bc42a2e01c38f7ffccd18", NATIVE)
        self.assertNotIn("upload-artifact", NATIVE.split(DECIDE)[1])

    def test_changed_paths_git_errors_and_manual_dispatch(self):
        self.tool("git", """
[[ "$*" == "diff --quiet --no-renames HEAD^1 HEAD -- "* ]]
[[ "$*" == *"scripts/ci/tandoor_device_snapshot.py"* ]]
for adapter in control execution; do
    [[ "$*" == *"scripts/ci/tandoor_device_${adapter}.py"* ]]
    [[ "$*" == *"scripts/ci/test_tandoor_device_${adapter}.py"* ]]
done
exit "$DIFF"
""")
        for event, diff, success, enabled in (("pull_request", 0, True, False), ("pull_request", 1, True, True),
                                              ("pull_request", 128, False, False), ("workflow_dispatch", 128, True, True)):
            output = self.root / "output"
            output.write_text("")
            run = run_script(DECIDE, self.root, **self.env, GITHUB_EVENT_NAME=event, DIFF=str(diff))
            self.assertEqual(run.returncode == 0, success, run.stderr)
            self.assertEqual(output.read_text(), "enabled=true\n" if enabled else "")

    def test_record_probe_and_control_failures_block_and_cleanup(self):
        self.tool("axiom", 'echo "axiom $VERSION"')
        self.tool("python3", """
case "$*" in
  "-B -m unittest "*)
    [[ "$*" == *scripts.ci.test_tandoor_device_control* && "$*" == *scripts.ci.test_tandoor_device_execution* ]]
    test ! -f fail-tests ;;
  "-c "*) echo 123 ;;
  "-B scripts/ci/apksim-device-tests.py "*)
    [[ -z "${GITHUB_STEP_SUMMARY-}${APKSIM_INSTRUMENT-}" ]]
    [[ "$4" == "$PWD"/.snapshot.*/results && "$5" == --isolate-e2e && "$6" == --part ]]
    [[ "$7" == "$(cat part)" && "$8" == --record ]]
    [[ "$9" == "${4%/results}/recording" && "${10}" == --axiom-home && "${11}" == "$PWD" ]]
    echo PRIVATE-DATA
    echo PRIVATE-DATA >&2
    mkdir "$4" "$9"
    test ! -f fail-record ;;
  "-B -m scripts.ci.tandoor_device_snapshot "*)
    [[ "$4" == --scratch && -d "$5/recording" && -d "$5/results" ]]
    [[ "$6" == --sha && "$7" == "$GITHUB_SHA" && "$8" == --started-ns && "$9" == 123 ]]
    touch probed "$5/probed"
    test ! -f fail-probe ;;
  "-B -m scripts.ci.tandoor_device_control "*)
    [[ "$4" == --scratch && -f "$5/probed" && -d "$5/recording" && -d "$5/results" ]]
    [[ "$6" == --sha && "$7" == "$GITHUB_SHA" && "$8" == --started-ns && "$9" == 123 ]]
    touch controlled "$5/edited"
    test ! -f fail-control ;;
  *) exit 12 ;;
esac
""")
        (self.root / "part").write_text("other")
        for mode in ("wrong-version", "fail-tests", "fail-record", "fail-probe", "fail-control", "success"):
            with self.subTest(mode=mode):
                (self.root / mode).touch()
                run = run_script(RECORD, self.root, **self.env, VERSION="0.13.0" if mode == "wrong-version" else "0.17.0",
                                 APKSIM_INSTRUMENT="forbidden", GITHUB_STEP_SUMMARY="forbidden")
                self.assertEqual(run.returncode == 0, mode == "success", run.stderr)
                self.assertEqual((self.root / "probed").exists(), mode in ("success", "fail-probe", "fail-control"))
                self.assertEqual((self.root / "controlled").exists(), mode in ("success", "fail-control"))
                if mode == "fail-record":
                    self.assertIn("0 reports, 0 witness files", run.stdout)
                self.assertNotIn("PRIVATE-DATA", run.stdout + run.stderr)
                self.assertFalse(list(self.root.glob(".snapshot.*")))
                (self.root / mode).unlink()
                (self.root / "probed").unlink(missing_ok=True)
                (self.root / "controlled").unlink(missing_ok=True)
        # The other part records its own suites, and has no recording of the one the control edits.
        (self.root / "part").write_text("app")
        run = run_script(RECORD, self.root, **{**self.env, "DEVICE_PART": "app"}, VERSION="0.17.0")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertTrue((self.root / "probed").exists())
        self.assertFalse((self.root / "controlled").exists())
