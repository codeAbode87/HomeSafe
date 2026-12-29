"""Run the device shadow workflow's shell guards without launching apksim."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import textwrap
import unittest


WORKFLOWS = Path(__file__).resolve().parents[2] / ".github/workflows"
CI = (WORKFLOWS / "ci.yml").read_text()
REFERENCE = (WORKFLOWS / "apksim.yml").read_text()
NATIVE = (WORKFLOWS / "tandoor-native.yml").read_text()
SHADOW = CI.split("\n  tandoor-device-parity:\n", 1)[1].split("\n  tandoor-host-parity:", 1)[0]


def step(workflow, name):
    return workflow.split(f"      - name: {name}\n", 1)[1].split("\n      - ", 1)[0]


def run_script(body, root, **env):
    script = textwrap.dedent(body.split("        run: |\n", 1)[1])
    return subprocess.run(["bash", "-e", "-c", script], cwd=root, text=True, capture_output=True,
                          env=dict(os.environ, **env))


class DeviceParityWorkflow(unittest.TestCase):
    def test_reference_uses_actual_plan_and_native_selection(self):
        export = step(REFERENCE, "Export device reference digest")
        with TemporaryDirectory() as temp:
            root = Path(temp)
            # Fake just the selector and exporter. No APKs, agents or test processes.
            tool = root / "python3"
            tool.write_text("""#!/bin/bash
case "$*" in
  "-I -B scripts/ci/tandoor_checks.py") echo "native=$NATIVE" ;;
  "-B scripts/ci/tandoor_device_parity.py export --plan $EXPECTED --sha $GITHUB_SHA --out $RUNNER_TEMP/device-reference.json") exit "$FAIL" ;;
  *) exit 2 ;;
esac
""")
            tool.chmod(0o755)
            output = root / "output"
            for selected, native, expected, fail, ok in (
                ("true", "true", "select", "0", True), ("false", "true", "fallback", "0", True),
                ("", "true", "", "0", False), ("false", "false", "", "0", True),
                ("true", "true", "select", "1", False),
            ):
                with self.subTest(selected=selected, native=native, fail=fail):
                    output.write_text("")
                    result = run_script(export, root, PATH=temp + ":" + os.environ["PATH"], SELECTED=selected,
                                        NATIVE=native, EXPECTED=expected, FAIL=fail, RUNNER_TEMP=temp,
                                        GITHUB_SHA="a" * 40, GITHUB_OUTPUT=str(output))
                    self.assertEqual(result.returncode == 0, ok, result.stderr)
                    self.assertEqual(output.read_text(), f"plan={expected}\n" if expected and ok else "")

    def test_reject_stale_output_before_selection_or_tests(self):
        for workflow, check, before in (
            (REFERENCE, "Check for a fresh device reference directory", "Which tests does this change reach?"),
            (NATIVE, "Check for a fresh native device directory", "Run every device suite with Tandoor APKs"),
        ):
            self.assertLess(workflow.index(check), workflow.index(before))
            guard = step(workflow, check)
            self.assertIn("github.event_name == 'pull_request'", guard)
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
        full = "Run every device suite with Tandoor APKs"
        probe = "Check native device selection consumption"
        self.assertLess(NATIVE.index(full), NATIVE.index(probe))
        self.assertIn(" apksim-results --isolate-e2e\n", step(NATIVE, full) + "\n")
        self.assertNotIn("--selected", step(NATIVE, full))
        check = step(NATIVE, probe)
        self.assertIn("continue-on-error: true", check)
        self.assertIn('tandoor_device_parity.py check-selection --sha "$GITHUB_SHA"', check)
        self.assertNotIn("apksim-device-tests.py", check)

    def test_staging_probe_is_bounded_and_advisory_after_execution(self):
        probe = "Check native device class staging"
        self.assertLess(NATIVE.index("Run every device suite with Tandoor APKs"), NATIVE.index(probe))
        check = step(NATIVE, probe)
        self.assertIn("continue-on-error: true", check)
        self.assertIn("timeout-minutes: 5", check)
        self.assertIn("python3 -B -m scripts.ci.tandoor_device_stage", check)
        self.assertNotIn("apksim-device-tests.py", check)

    def test_only_named_device_digests_on_selected_prs(self):
        self.assertIn("needs: [already-tested, android-ui, tandoor-native]", SHADOW)
        self.assertIn("github.event_name == 'pull_request' && needs.already-tested.outputs.native == 'true'", SHADOW)
        self.assertIn("    continue-on-error: true", SHADOW.split("    steps:", 1)[0])
        self.assertNotIn("continue-on-error", SHADOW.split("    steps:", 1)[1])
        self.assertNotIn("tandoor-device-parity", CI.split("\n  ci-green:", 1)[1])
        self.assertIn('compare --sha "$GITHUB_SHA" --plan "$PLAN"', SHADOW)
        for workflow, source in ((REFERENCE, "reference"), (NATIVE, "native")):
            export = workflow.split("        id: device\n", 1)[1].split("          retention-days: 3", 1)[0]
            self.assertIn("if: steps.fresh.outcome == 'success'", export)
            self.assertEqual(export.count("continue-on-error: true"), 2)
            self.assertIn(' --sha "$GITHUB_SHA"', export)
            self.assertIn("path: ${{ runner.temp }}/device-" + source + ".json", export)
            self.assertIn("name: device-" + source + "-${{ github.run_attempt }}", export)
        guard = step(SHADOW, "Require both device producers and the actual reference plan")
        for reference, native, plan, ok in (
            ("device-reference-1", "device-native-2", "select", True),
            ("device-reference-2", "device-native-1", "fallback", True),
            ("", "device-native-1", "select", False),
            ("device-reference-1", "host-native-1", "select", False),
            ("device-reference-1", "device-native-1", "record", False),
        ):
            result = run_script(guard, None, REFERENCE=reference, NATIVE=native, PLAN=plan)
            self.assertEqual(result.returncode == 0, ok)
