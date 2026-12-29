"""Exercise the optional native Axiom steps with stand-ins, without starting apksim."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.ci.test_tandoor_device_parity_workflow import NATIVE, run_script, step

DECIDE = step(NATIVE, "Decide whether to record native device tests")
RECORD = step(NATIVE, "Record all native device tests and check per-suite snapshots")


RESTORE = step(NATIVE, "Restore native device baseline")
SAVE = step(NATIVE, "Save native device baseline")
REPLAY = step(NATIVE, "Compare native device selection with the full run")


class NativeRecordingWorkflow(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.env = dict(PATH=f"{self.bin}:{os.environ['PATH']}", AXIOM_HOME=str(self.root),
                        GITHUB_SHA="a" * 40, RUNNER_TEMP=str(self.root), GITHUB_WORKSPACE=str(self.root.parent),
                        GITHUB_OUTPUT=str(self.root / "output"))

    def tool(self, name, body):
        path = self.bin / name
        path.write_text("#!/bin/bash\nset -eu\n" + body)
        path.chmod(0o755)

    def test_full_run_and_parity_digest_precede_optional_gate(self):
        full = step(NATIVE, "Run every device suite with Tandoor APKs")
        self.assertLess(NATIVE.index(full), NATIVE.index(DECIDE))
        self.assertLess(NATIVE.index("Export native device digest"), NATIVE.index(DECIDE))
        self.assertIn("ref: ${{ github.sha }}", NATIVE)
        self.assertIn("working-directory: app", RECORD)
        self.assertNotIn("--record", full)
        self.assertNotIn("--selected", RECORD)
        self.assertIn("continue-on-error: ${{ github.event_name == 'push' }}", RECORD)
        self.assertNotIn("secrets.", RECORD)
        self.assertIn("github.event_name == 'workflow_dispatch' && inputs.record-device", DECIDE)
        self.assertIn("github.event.pull_request.head.repo.full_name == github.repository", DECIDE)
        self.assertIn("fetch-depth: ${{ github.event_name == 'pull_request' && 2 || 1 }}", NATIVE)
        self.assertIn("default: false", NATIVE.split("record-device:")[1].split("workflow_call:")[0])
        self.assertEqual(2, NATIVE.count("if: steps.record.outputs.enabled == 'true'"))
        self.assertIn("aglose/axiomatic@6cd12f3843db7dc00dcaba9ddb4ef6e43cdb2a7f", NATIVE)
        self.assertNotIn("upload-artifact", NATIVE.split(DECIDE)[1])

    def test_changed_paths_git_errors_and_manual_dispatch(self):
        self.tool("git", """
[[ "$*" == "diff --quiet --no-renames HEAD^1 HEAD -- "* ]]
[[ "$*" == *"scripts/ci/tandoor_device_snapshot.py"* ]]
for adapter in control execution cache replay; do
    [[ "$*" == *"scripts/ci/tandoor_device_${adapter}.py"* ]]
    [[ "$*" == *"scripts/ci/test_tandoor_device_${adapter}.py"* ]]
done
exit "$DIFF"
""")
        for event, diff, success, enabled in (("pull_request", 0, True, False), ("pull_request", 1, True, True),
                                              ("pull_request", 128, False, False), ("workflow_dispatch", 128, True, True),
                                              ("push", 128, True, True)):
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
    [[ "$4" == "$PWD"/.snapshot.*/results && "$5" == --isolate-e2e && "$6" == --record ]]
    [[ "$7" == "${4%/results}/recording" && "$8" == --axiom-home && "$9" == "$PWD" ]]
    echo PRIVATE-DATA
    echo PRIVATE-DATA >&2
    mkdir "$4" "$7"
    test ! -f fail-record ;;
  "-B -m scripts.ci.tandoor_device_snapshot "*)
    [[ "$4" == --scratch && -d "$5/recording" && -d "$5/results" ]]
    [[ "$6" == --sha && "$7" == "$GITHUB_SHA" && "$8" == --started-ns && "$9" == 123 ]]
    touch probed "$5/probed"
    test ! -f fail-probe ;;
  "-B -m scripts.ci.tandoor_device_cache save "*)
    [[ "$5" == --scratch && -f "$6/probed" && "$7" == --started-ns && "$8" == 123 ]]
    [[ "$9" == --sha && "${10}" == "$GITHUB_SHA" && "${11}" == --cache ]]
    if [[ "$GITHUB_EVENT_NAME" == push ]]; then
        test "${12}" = "$GITHUB_WORKSPACE/native-device-cache"
    else
        test "${12}" = "$RUNNER_TEMP/native-device-local"
    fi
    touch saved
    test ! -f fail-save ;;
  "-B -m scripts.ci.tandoor_device_control "*)
    [[ "$4" == --scratch && -f "$5/probed" && -d "$5/recording" && -d "$5/results" ]]
    [[ "$6" == --sha && "$7" == "$GITHUB_SHA" && "$8" == --started-ns && "$9" == 123 ]]
    touch controlled "$5/edited"
    test ! -f fail-control ;;
  *) exit 12 ;;
esac
""")
        for mode in ("wrong-version", "fail-tests", "fail-record", "fail-probe", "fail-save", "fail-control", "main", "success"):
            with self.subTest(mode=mode):
                (self.root / mode).touch()
                run = run_script(RECORD, self.root, **self.env, VERSION="0.13.0" if mode == "wrong-version" else "0.14.0",
                                 APKSIM_INSTRUMENT="forbidden", GITHUB_STEP_SUMMARY="forbidden",
                                 GITHUB_EVENT_NAME="push" if mode == "main" else "pull_request",
                                 GITHUB_REF="refs/heads/main")
                self.assertEqual(run.returncode == 0, mode in ("success", "main"), run.stderr)
                self.assertEqual((self.root / "probed").exists(), mode in ("success", "main", "fail-probe", "fail-save", "fail-control"))
                self.assertEqual((self.root / "saved").exists(), mode in ("success", "main", "fail-save", "fail-control"))
                (self.root / "saved").unlink(missing_ok=True)
                self.assertEqual((self.root / "controlled").exists(), mode in ("success", "fail-control"))
                if mode == "fail-record":
                    self.assertIn("0 reports, 0 witness files", run.stdout)
                self.assertNotIn("PRIVATE-DATA", run.stdout + run.stderr)
                self.assertFalse(list(self.root.glob(".snapshot.*")))
                (self.root / mode).unlink()
                (self.root / "probed").unlink(missing_ok=True)
                (self.root / "controlled").unlink(missing_ok=True)

    def test_exact_shadow_baseline_scopes(self):
        self.assertLess(NATIVE.index("Export native device digest"), NATIVE.index(RESTORE))
        self.assertIn("github.event_name == 'pull_request'", RESTORE)
        self.assertIn("github.event.pull_request.head.repo.full_name == github.repository", RESTORE)
        self.assertIn("github.event.pull_request.base.ref == 'main'", RESTORE)
        self.assertNotIn("restore-keys", RESTORE)
        self.assertIn("github.event_name == 'push' && github.ref == 'refs/heads/main'", SAVE)
        self.assertIn("steps.recording.outcome == 'success'", SAVE)
        for block, sha in ((SAVE, "github.sha"), (RESTORE, "github.event.pull_request.base.sha")):
            self.assertIn("key: homesafe-native-device-axiom-v1-${{ " + sha + " }}", block)
            self.assertIn("path: native-device-cache", block)
            self.assertIn("continue-on-error: true", block)
        self.assertIn("steps.recording.outcome == 'success' || steps.baseline.outputs.cache-hit == 'true'", REPLAY)
        self.assertIn("continue-on-error: ${{ steps.recording.outcome != 'success' }}", REPLAY)
        self.assertIn("RECORDED: ${{ steps.recording.outcome == 'success' }}", REPLAY)
        self.assertIn("steps.replay.outcome == 'failure'", NATIVE)
        self.assertIn("if: always()", step(NATIVE, "Remove temporary device baseline"))

    def test_replay_paths_and_cleanup(self):
        self.tool("axiom", 'echo "axiom 0.14.0"')
        self.tool("git", 'test "$*" = "rev-parse HEAD^1"; echo "$PARENT"')
        self.tool("python3", """
case "$*" in
  "-B -m scripts.ci.tandoor_device_cache replay "*)
    test "$5" = --cache
    test "$7" = --sha
    test "$9" = --out
    test ! -e "${10}"
    if test "$6" = "$GITHUB_WORKSPACE/native-device-cache"; then
        test "$CACHE_HIT" = true
        test "$8" = "$PARENT"
        test "${10##*/}" = plan
        if test -f incompatible; then
            # A stale partial plan must never be consumed by the fallback.
            mkdir "${10}"
            touch "${10}/stale"
            exit 2
        fi
        if test -f corrupt; then exit 1; fi
    else
        test "$6" = "$RUNNER_TEMP/native-device-local"
        test "$8" = "$GITHUB_SHA"
        if test "$CACHE_HIT" = true; then
            test "$RECORDED" = true
            test "${10##*/}" = local-plan
            test -f "${10%/*}/plan/stale"
            touch retried
        fi
        if test -f fail-local; then exit 2; fi
    fi
    mkdir "${10}"
    touch "${10}/selected.txt" "${10}/suites.tsv" ;;
  "-B scripts/ci/apksim-device-tests.py "*)
    [[ -z "${GITHUB_STEP_SUMMARY-}${APKSIM_INSTRUMENT-}" ]]
    [[ "$4" == "$PWD"/.replay.*/results && "$5" == --isolate-e2e && "$6" == --selected ]]
    plan="${4%/results}/plan"
    if test -f retried; then plan="${4%/results}/local-plan"; fi
    test "$7" = "$plan/selected.txt"
    test "$8" = --suites
    test "$9" = "$plan/suites.tsv"
    test -f "$7" && test -f "$9"
    echo PRIVATE-DATA >&2
    mkdir "$4"
    touch selected
    test ! -f fail-selected ;;
  "-B -m scripts.ci.tandoor_device_replay "*)
    [[ "$4" == --plan && -f "$5/selected.txt" && "$6" == --results && -d "$7" ]]
    test "$7" = "${5%/*}/results"
    test "$8" = --sha
    test "$9" = "$GITHUB_SHA"
    if test -f retried; then test "${5##*/}" = local-plan; fi
    touch verified
    test ! -f fail-verify ;;
  *) exit 12 ;;
esac
""")
        for mode in ("hit", "local", "wrong-parent", "incompatible", "corrupt", "fail-selected", "fail-verify",
                     "retry", "retry-fail-local", "retry-fail-selected", "retry-fail-verify", "local-fail-local"):
            with self.subTest(mode=mode):
                retry = mode.startswith("retry")
                local = mode.startswith("local")
                flag = mode.removeprefix("retry-").removeprefix("local-")
                (self.root / flag).touch()
                if retry:
                    (self.root / "incompatible").touch()
                result = run_script(REPLAY, self.root, **self.env, BASE_SHA="b" * 40,
                                    PARENT=("c" if mode == "wrong-parent" else "b") * 40,
                                    CACHE_HIT="" if local else "true",
                                    RECORDED="false" if mode == "incompatible" else "true",
                                    APKSIM_INSTRUMENT="forbidden", GITHUB_STEP_SUMMARY="forbidden")
                self.assertEqual(result.returncode == 0, mode in ("hit", "local", "incompatible", "retry"), result.stderr)
                self.assertIn("Same-build" if local or retry else "Cross-build", result.stdout)
                self.assertEqual("unproven" in result.stdout, retry or mode == "incompatible")
                self.assertEqual((self.root / "retried").exists(), retry)
                self.assertEqual((self.root / "selected").exists(), flag in ("hit", "local", "retry", "fail-selected", "fail-verify"))
                self.assertEqual((self.root / "verified").exists(), flag in ("hit", "local", "retry", "fail-verify"))
                self.assertNotIn("PRIVATE-DATA", result.stdout + result.stderr)
                self.assertFalse(list(self.root.glob(".replay.*")))
                for name in ("verified", "selected", "retried", "incompatible", flag):
                    (self.root / name).unlink(missing_ok=True)
