"""Check that the native device run is fresh and that its follow-up probes stay advisory."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import textwrap
import unittest


WORKFLOWS = Path(__file__).resolve().parents[2] / ".github/workflows"
NATIVE = (WORKFLOWS / "tandoor-native.yml").read_text()


def step(workflow, name):
    return workflow.split(f"      - name: {name}\n", 1)[1].split("\n      - ", 1)[0]


def run_script(body, root, **env):
    script = textwrap.dedent(body.split("        run: |\n", 1)[1])
    return subprocess.run(["bash", "-e", "-c", script], cwd=root, text=True, capture_output=True,
                          env=dict(os.environ, **env))


class DeviceParityWorkflow(unittest.TestCase):
    def test_reject_stale_output_before_selection_or_tests(self):
        check = "Check for a fresh native device directory"
        self.assertLess(NATIVE.index(check), NATIVE.index("Run this part's device suites with Tandoor APKs"))
        guard = step(NATIVE, check)
        self.assertNotIn("        if:", guard)
        self.assertIn("continue-on-error: true", guard)
        with TemporaryDirectory() as temp:
            results = Path(temp) / "apksim-results"
            self.assertEqual(run_script(guard, temp).returncode, 0)
            results.mkdir()
            self.assertNotEqual(run_script(guard, temp).returncode, 0)
            results.rmdir()
            results.symlink_to("missing")
            self.assertNotEqual(run_script(guard, temp).returncode, 0)

    def test_selection_check_only_reads_after_full_native_execution(self):
        full = "Run this part's device suites with Tandoor APKs"
        probe = "Check native device selection consumption"
        self.assertLess(NATIVE.index(full), NATIVE.index(probe))
        self.assertIn(" apksim-results --isolate-e2e --part \"$DEVICE_PART\"\n", step(NATIVE, full) + "\n")
        self.assertNotIn("--selected", step(NATIVE, full))
        check = step(NATIVE, probe)
        # Selection keeps every end-to-end test, so it can only be checked where those ran.
        self.assertIn("        if: matrix.part == 'other'\n", check)
        self.assertIn("continue-on-error: true", check)
        self.assertIn('tandoor_device_parity.py check-selection --sha "$GITHUB_SHA"', check)
        self.assertNotIn("apksim-device-tests.py", check)

    def test_staging_probe_is_bounded_and_advisory_after_execution(self):
        probe = "Check native device class staging"
        self.assertLess(NATIVE.index("Run this part's device suites with Tandoor APKs"), NATIVE.index(probe))
        check = step(NATIVE, probe)
        self.assertNotIn("        if:", check)  # each part checks its own suites
        self.assertIn("continue-on-error: true", check)
        self.assertIn("timeout-minutes: 5", check)
        self.assertIn("python3 -B -m scripts.ci.tandoor_device_stage", check)
        self.assertNotIn("apksim-device-tests.py", check)
