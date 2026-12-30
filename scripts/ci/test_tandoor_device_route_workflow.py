"""Exercise the production device route and required status using synthetic job metadata."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import textwrap
import unittest


WORKFLOWS = Path(__file__).resolve().parents[2] / ".github/workflows"
CI = (WORKFLOWS / "ci.yml").read_text()
NATIVE = (WORKFLOWS / "tandoor-native.yml").read_text()
SHA = "a" * 40
GATE = textwrap.dedent(CI.split("      - name: Fail unless every job succeeded", 1)[1]
                       .split("        run: |\n", 1)[1].split("      # What already-tested", 1)[0])


def step(workflow, name):
    return workflow.split(f"      - name: {name}\n", 1)[1].split("\n      - ", 1)[0]


def script(body):
    return textwrap.dedent(body.split("        run: |\n", 1)[1])


class DeviceGate(unittest.TestCase):
    def setUp(self):
        self.needs = {
            "already-tested": {"result": "success", "outputs": {
                "skip": "false", "native": "true", "model": "false", "preview": "false"}},
            "journey-audit": {"result": "success"},
            "tandoor-native": {"result": "success", "outputs": {"device-full": SHA}},
            "host-tests": {"result": "skipped"},
            "tandoor-preview": {"result": "skipped"},
            "ios-watch": {"result": "success", "outputs": {"result": "passed"}},
            "ios-hosted": {"result": "skipped"},
        }

    def gate(self, needs, *, success=False, **env):
        variables = dict(os.environ, GITHUB_EVENT_NAME="pull_request", GITHUB_REF="refs/pull/42/merge",
                         GITHUB_SHA=SHA, NEEDS=json.dumps(needs))
        variables.update(env)
        result = subprocess.run(["bash", "-e", "-c", GATE], env=variables, text=True, capture_output=True)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)

    def test_require_the_device_proof_from_the_exact_run_revision(self):
        self.gate(self.needs, success=True)
        for value in ("", "b" * 40, True, None):
            with self.subTest(value=value):
                needs = deepcopy(self.needs)
                needs["tandoor-native"]["outputs"]["device-full"] = value
                self.gate(needs)
        for job in ("journey-audit", "tandoor-native"):
            for result in ("failure", "skipped", "cancelled"):
                with self.subTest(job=job, result=result):
                    needs = deepcopy(self.needs)
                    needs[job]["result"] = result
                    self.gate(needs)
        needs = deepcopy(self.needs)
        del needs["tandoor-native"]
        self.gate(needs)
        for short in ("", "abc", "0" * 39, "A" * 40):
            needs = deepcopy(self.needs)
            needs["tandoor-native"]["outputs"]["device-full"] = short
            self.gate(needs, GITHUB_SHA=short)

    def test_forks_and_dispatched_branches_need_the_same_proof(self):
        dispatch = dict(GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_REF="refs/heads/change")
        self.gate(self.needs, success=True, **dispatch)
        self.needs["tandoor-native"]["outputs"].clear()
        self.gate(self.needs, **dispatch)
        self.gate(self.needs)

    def test_main_runs_the_tests_unless_its_pull_request_passed_on_this_tree(self):
        main = dict(GITHUB_EVENT_NAME="push", GITHUB_REF="refs/heads/main")
        for skip, result, success in (("false", "success", True), ("false", "skipped", False),
                                      ("false", "failure", False), ("true", "skipped", True),
                                      ("", "skipped", False), ("", "success", False)):
            with self.subTest(skip=skip, result=result):
                self.needs["already-tested"]["outputs"] = {"skip": skip}
                self.needs["tandoor-native"] = {"result": result, "outputs": {"device-full": SHA}}
                self.needs["host-tests"] = {"result": "success" if skip == "true" else "skipped"}
                self.gate(self.needs, success=success, **main)
        self.needs["host-tests"] = {"result": "skipped"}
        self.needs["already-tested"]["outputs"] = {"skip": "false"}
        self.needs["tandoor-native"] = {"result": "success", "outputs": {}}
        self.gate(self.needs, **main)


class DeviceRouting(unittest.TestCase):
    def test_edited_tests_are_matched_only_on_a_selected_same_repository_pr(self):
        selected = CI.split("\n  already-tested:\n", 1)[1].split("\n  journey-audit:\n", 1)[0]
        self.assertIn("edited-tests: ${{ steps.route.outputs.device-full }}", selected)
        route = selected.split("      - id: route\n", 1)[1].split("\n      - ", 1)[0]
        self.assertIn("github.event_name == 'pull_request'", route)
        self.assertIn("github.event.pull_request.head.repo.full_name == github.repository", route)
        self.assertIn("steps.tandoor.outputs.native == 'true'", route)
        self.assertNotIn("continue-on-error", route)
        self.assertIn("scripts/ci/tandoor_device_route.py", route)
        self.assertIn("check-edited-tests: ${{ needs.already-tested.outputs.edited-tests == 'true' }}", CI)

    def test_the_audit_job_only_audits(self):
        audit = CI.split("\n  journey-audit:\n", 1)[1].split("\n  startup-perf:", 1)[0]
        self.assertIn("scripts/journeys.sh audit", audit)
        for word in ("gradle", "docker", "continue-on-error", "if:"):
            self.assertNotIn(word, audit)

    def test_nothing_tests_android_with_gradle_and_play_waits_for_tandoor(self):
        for name in ("testAndroidHostTest", "assembleAndroidDeviceTest"):
            self.assertNotIn(name, CI)
            self.assertNotIn(name, NATIVE)
        # Axiom narrows the host tests of a pull request only. It may record a second device run, but
        # only after the full one is done, never to narrow it.
        self.assertNotIn("aglose/axiomatic@", CI)
        host, device = [part for part in NATIVE.split("\n      - ") if "aglose/axiomatic@" in part]
        self.assertTrue(host.startswith("name: Install Axiomatic to select host tests\n"))
        self.assertIn("if: github.event_name == 'pull_request'\n", host)
        self.assertLess(NATIVE.index("scripts/ci/tandoor_device_full.py"), NATIVE.index(device))
        native = CI.split("\n  tandoor-native:\n", 1)[1].split("\n  host-tests:", 1)[0]
        self.assertIn("if: needs.already-tested.outputs.native == 'true' || (github.ref == 'refs/heads/main' && "
                      "needs.already-tested.outputs.skip != 'true')\n", native)
        # The nightly run on main must never cancel the one a release waits for.
        self.assertIn("  group: tandoor-native-${{ github.workflow }}-${{ github.ref }}\n", NATIVE)
        publish = CI.split("\n  publish-internal:\n", 1)[1].split("    runs-on:", 1)[0]
        self.assertIn("needs: [already-tested, gradle, tandoor-native, ", publish)
        self.assertIn("&& (needs.tandoor-native.result == 'success'\n      || (needs.tandoor-native.result == 'skipped' && "
                      "needs.already-tested.outputs.skip == 'true'\n      && needs.host-tests.result == 'success'))\n", publish)

    def test_full_proof_requires_fresh_complete_execution_and_matching_revision(self):
        full = step(NATIVE, "Run every device suite with Tandoor APKs")
        self.assertIn("value: ${{ jobs.native.outputs.device-full }}", NATIVE)
        self.assertIn("device-full: ${{ steps.full.outputs.device-full }}", NATIVE)
        self.assertIn("REQUIRE_DEVICE_FULL: ${{ inputs.check-edited-tests || false }}", full)
        self.assertIn("SAME_REPO_PR: ${{ github.event_name == 'pull_request' && "
                      "github.event.pull_request.head.repo.full_name == github.repository }}", full)
        self.assertIn("path: app\n          fetch-depth: ${{ github.event_name == 'pull_request' && 2 || 1 }}", NATIVE)
        selector = CI.split("  already-tested:\n", 1)[1].split("      - id: tandoor", 1)[0]
        for locale in ("values", "values-es"):
            self.assertIn(f"resources/src/commonMain/composeResources/{locale}\n", selector)
            self.assertIn(f"androidApp/src/main/res/{locale}\n", selector)
            self.assertIn(f"shared/src/androidMain/res/{locale}\n", selector)
        self.assertIn("androidApp/src/debug/res/values\n", selector)
        self.assertIn("androidApp/src/androidTest/kotlin\n", selector)
        self.assertIn("shared/src/commonMain/kotlin/com/meticulouscreations/homesafe/ui/screens\n", selector)
        for module in ("app", "shared", "core-data", "core-model", "features/atlas", "features/car3d",
                       "features/finance", "features/fitness", "features/home", "features/packages", "features/weather"):
            self.assertIn(f"{module}/src/androidDeviceTest/kotlin\n", selector)
        for module in ("device_resources", "compose_values", "device_sources", "device_methods", "device_icons", "icon_link",
                       "device_strings", "string_link"):
            self.assertIn(f"scripts.ci.test_tandoor_{module}", step(NATIVE, "Test CI adapters"))
        self.assertNotIn("continue-on-error", full)
        self.assertNotIn("--selected", full)
        self.assertNotIn("gradlew", full)
        # Replace every tool in this step. The real validator has separate XML tests.
        hooks = """
git() {
  case "$1" in
    diff) return 0 ;;
    rev-parse) echo "$REV" ;;
    *) return 2 ;;
  esac
}
python3() {
  case "$*" in
    "-B scripts/ci/tandoor_device_apks.py") touch assembled ;;
    "-I -B scripts/ci/tandoor_device_route.py --resources $REQUIRE_DEVICE_FULL")
      test -f assembled || return 1
      echo "$RESOURCE_ROUTE"
      ;;
    "-I -B scripts/ci/tandoor_device_resources.py")
      test -f assembled && test ! -e ran || return 1
      touch verified
      return "$RESOURCE_RESULT"
      ;;
    "-I -B scripts/ci/tandoor_device_icons.py")
      test -f assembled && test ! -e ran || return 1
      touch icons
      return "$ICON_RESULT"
      ;;
    "-I -B scripts/ci/tandoor_device_strings.py")
      test -f assembled && test ! -e ran || return 1
      touch strings
      return "$STRING_RESULT"
      ;;
    "-I -B -c "*) echo 123 ;;
    "-I -B scripts/ci/tandoor_device_full.py")
      test "$TANDOOR_DEVICE_STARTED_NS" = 123 && test -f ran || return 3
      test "$REQUIRE_DEVICE_FULL" = "$EXPECTED_FULL" || return 4
      touch validated
      return "$VALIDATION"
      ;;
    *) return 2 ;;
  esac
}
"""
        for fault in ("none", "tests", "validator", "sha", "stale", "fallback", "fork",
                      "untrusted", "bad-route", "empty", "resource", "icons", "icon-error", "string-error", "strings",
                      "wiring", "code-only", "both"):
            with self.subTest(fault=fault), TemporaryDirectory() as tmp:
                root = Path(tmp)
                output = root / "outputs"
                output.touch()
                runner = root / "scripts/ci/apksim-device-tests.py"
                runner.parent.mkdir(parents=True)
                runner.write_text("""#!/bin/bash
set -eu
test -f assembled
test "$#" -eq 3 && test "$2" = apksim-results && test "$3" = --isolate-e2e || exit 2
touch ran
exit "$TEST_RESULT"
""")
                runner.chmod(0o700)
                if fault == "stale":
                    (root / "apksim-results").symlink_to("missing")
                env = dict(os.environ, GITHUB_EVENT_NAME="pull_request", GITHUB_SHA=SHA, RUNNER_TEMP=tmp,
                           GITHUB_OUTPUT=str(output), SAME_REPO_PR="false" if fault in ("fork", "untrusted") else "true",
                           REQUIRE_DEVICE_FULL="false" if fault in ("fallback", "fork", "wiring") else "true",
                           EXPECTED_FULL="false" if fault in ("fallback", "fork", "wiring") else "true",
                           ANDROID_HOME="/sdk", ICON_RESULT="1" if fault == "icon-error" else "0",
                           STRING_RESULT="1" if fault == "string-error" else "0",
                           RESOURCE_ROUTE={"bad-route": "bad", "empty": "", "fallback": "none",
                                           "icons": "icons", "icon-error": "icons", "both": "compose+icons",
                                           "strings": "strings", "string-error": "strings",
                                           "code-only": "none", "wiring": "compose+icons+strings"}.get(fault, "compose"),
                           RESOURCE_RESULT="1" if fault == "resource" else "0",
                           REV="b" * 40 if fault == "sha" else SHA, VALIDATION="1" if fault == "validator" else "0",
                           TEST_RESULT="1" if fault == "tests" else "0")
                result = subprocess.run(["bash", "-e", "-c", hooks + script(full)], cwd=root, env=env,
                                        text=True, capture_output=True)
                publish = fault in ("none", "code-only", "icons", "strings", "both", "fallback", "wiring", "fork")
                self.assertEqual(result.returncode == 0, publish, result.stderr)
                self.assertEqual((root / "verified").exists(),
                                 fault in ("none", "tests", "validator", "stale", "resource", "wiring", "both"))
                self.assertEqual((root / "icons").exists(), fault in ("icons", "icon-error", "both", "wiring"))
                self.assertEqual((root / "strings").exists(), fault in ("strings", "string-error", "wiring"))
                ran = fault not in ("sha", "stale", "untrusted", "bad-route", "empty", "resource", "icon-error", "string-error")
                self.assertEqual((root / "ran").exists(), ran)
                self.assertEqual((root / "validated").exists(), ran and fault != "tests")
                self.assertEqual(output.read_text(), f"device-full={SHA}\n" if publish else "")

    def test_reused_run_owns_only_allowlisted_fresh_diagnostics_even_on_failure(self):
        artifact, = [a for a in NATIVE.split("\n      - ") if "name: apksim-results\n" in a]
        self.assertIn("uses: actions/upload-artifact@", artifact)
        stage = step(NATIVE, "Stage native device diagnostics")
        self.assertIn("if: always() && steps.fresh.outcome == 'success' && steps.full.outcome != 'skipped'", stage)
        self.assertIn("if: always() && steps.reports.outcome == 'success'", artifact)
        self.assertIn("path: ${{ runner.temp }}/device-reports", artifact)
        self.assertNotIn("app/apksim-results", artifact)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = root / "apksim-results"
            result.mkdir()
            scripts = root / "scripts/ci"
            scripts.mkdir(parents=True)
            (scripts.parent / "__init__.py").touch()
            (scripts / "__init__.py").touch()
            (scripts / "tandoor_device_parity.py").write_text(
                "def inventory(): return ['app', 'e2e', 'journeys', 'weather']\n")
            marker = root / "tandoor-device-started"
            expected = {"app.xml", "app-rerun.xml", "journeys.xml", "summary.md", "results.json"}
            for name in expected | {"selected.txt", "app.log", "unknown.xml", "suites.tsv", "weather.xml"}:
                (result / name).write_text(name)
            os.utime(result / "weather.xml", (50, 50))
            (result / "e2e.xml").symlink_to("selected.txt")
            (result / "e2e-rerun.xml").hardlink_to(result / "suites.tsv")
            env = dict(os.environ, RUNNER_TEMP=tmp)
            command = ["bash", "-e", "-c", script(stage)]
            self.assertNotEqual(subprocess.run(command, cwd=root, env=env, capture_output=True).returncode, 0)
            self.assertFalse((root / "device-reports").exists())
            marker.touch()
            os.utime(marker, (100, 100))
            staged = subprocess.run(command, cwd=root, env=env, text=True, capture_output=True)
            self.assertEqual(staged.returncode, 0, staged.stderr)
            reports = root / "device-reports"
            self.assertEqual({p.name: p.read_text() for p in reports.iterdir()}, {n: n for n in expected})
            # A stale destination cannot be mixed with new evidence.
            self.assertNotEqual(subprocess.run(command, cwd=root, env=env, capture_output=True).returncode, 0)
