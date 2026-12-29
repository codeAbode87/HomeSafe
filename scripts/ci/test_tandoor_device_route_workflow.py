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
REFERENCE = (WORKFLOWS / "apksim.yml").read_text()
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
                "device-full": "true", "native": "true", "model": "false", "preview": "false"}},
            "unit-tests": {"result": "success", "outputs": {"plan": "full"}},
            "android-ui": {"result": "success", "outputs": {"device-audit": SHA}},
            "tandoor-native": {"result": "success", "outputs": {"device-full": SHA}},
            "tandoor-preview": {"result": "skipped"},
            "ios-watch": {"result": "success", "outputs": {"result": "passed"}},
            "ios-hosted": {"result": "skipped"},
        }

    def gate(self, needs, *, success=False, **env):
        variables = dict(os.environ, GITHUB_EVENT_NAME="pull_request", GITHUB_REF="refs/pull/42/merge",
                         GITHUB_SHA=SHA, NEEDS=json.dumps(needs), SAME_REPO_PR="true")
        variables.update(env)
        if variables["GITHUB_EVENT_NAME"] != "pull_request":
            variables["SAME_REPO_PR"] = "false"
        result = subprocess.run(["bash", "-e", "-c", GATE], env=variables, text=True, capture_output=True)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)

    def test_require_success_and_both_proofs_from_the_exact_run_revision(self):
        self.gate(self.needs, success=True)
        for job, output in (("android-ui", "device-audit"), ("tandoor-native", "device-full")):
            for value in ("", "b" * 40, True, None):
                with self.subTest(job=job, value=value):
                    needs = deepcopy(self.needs)
                    needs[job]["outputs"][output] = value
                    self.gate(needs)
            for result in ("failure", "skipped", "cancelled"):
                with self.subTest(job=job, result=result):
                    needs = deepcopy(self.needs)
                    needs[job]["result"] = result
                    self.gate(needs)
            needs = deepcopy(self.needs)
            del needs[job]
            self.gate(needs)
        for short in ("", "abc", "0" * 39, "A" * 40):
            needs = deepcopy(self.needs)
            needs["android-ui"]["outputs"]["device-audit"] = short
            needs["tandoor-native"]["outputs"]["device-full"] = short
            self.gate(needs, GITHUB_SHA=short)

    def test_reject_route_disagreement_or_unrequested_proof(self):
        self.gate(self.needs, SAME_REPO_PR="false")
        self.gate(self.needs, GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_REF="refs/heads/change")
        for route in ("false", "", "true "):
            needs = deepcopy(self.needs)
            needs["already-tested"]["outputs"]["device-full"] = route
            self.gate(needs)
            for job in ("android-ui", "tandoor-native"):
                orphan = deepcopy(needs)
                orphan[job]["outputs"].clear()
                self.gate(orphan)
        needs = deepcopy(self.needs)
        needs["already-tested"]["outputs"]["native"] = "false"
        needs["tandoor-native"]["result"] = "skipped"
        self.gate(needs)

    def test_missing_route_requires_fork_fallback(self):
        for job in ("android-ui", "tandoor-native"):
            self.needs[job]["outputs"].clear()
        del self.needs["already-tested"]["outputs"]["device-full"]
        self.gate(self.needs)
        self.gate(self.needs, success=True, SAME_REPO_PR="false")

    def test_reference_path_requires_device_success_on_pr_main_and_dispatch(self):
        for event, ref, selected in (("pull_request", "refs/pull/42/merge", "true"),
                                     ("pull_request", "refs/pull/42/merge", "false"),
                                     ("push", "refs/heads/main", ""),
                                     ("workflow_dispatch", "refs/heads/change", "true")):
            with self.subTest(event=event, selected=selected):
                needs = deepcopy(self.needs)
                needs["unit-tests"]["outputs"]["plan"] = "capture" if ref == "refs/heads/main" else "full"
                needs["android-ui"]["outputs"].clear()
                needs["tandoor-native"]["outputs"].clear()
                needs["tandoor-native"]["result"] = "success" if selected == "true" else "skipped"
                needs["already-tested"]["outputs"] = (dict(native=selected, model="false", preview="false")
                                                       if selected else {})
                if event == "pull_request" and selected == "true":
                    needs["already-tested"]["outputs"]["device-full"] = "false"
                self.gate(needs, success=True, GITHUB_EVENT_NAME=event, GITHUB_REF=ref)
                needs["android-ui"]["result"] = "skipped"
                self.gate(needs, GITHUB_EVENT_NAME=event, GITHUB_REF=ref)
                del needs["android-ui"]
                self.gate(needs, GITHUB_EVENT_NAME=event, GITHUB_REF=ref)


class DeviceRouting(unittest.TestCase):
    def test_audit_mode_is_only_for_a_selected_same_repository_pr(self):
        selected = CI.split("\n  already-tested:\n", 1)[1].split("\n  android-ui:\n", 1)[0]
        self.assertIn("device-full: ${{ steps.route.outputs.device-full }}", selected)
        route = selected.split("      - id: route\n", 1)[1].split("\n      - ", 1)[0]
        self.assertIn("github.event_name == 'pull_request'", route)
        self.assertIn("github.event.pull_request.head.repo.full_name == github.repository", route)
        self.assertIn("steps.tandoor.outputs.native == 'true'", route)
        self.assertNotIn("continue-on-error", route)
        self.assertIn("scripts/ci/tandoor_device_route.py", route)
        ui = CI.split("\n  android-ui:\n", 1)[1].split("\n  startup-perf:", 1)[0]
        self.assertIn("needs: already-tested", ui)
        self.assertIn("uses: ./.github/workflows/apksim.yml", ui)
        self.assertIn("needs.already-tested.outputs.device-full == 'true' && 'audit' || "
                      "github.event_name == 'pull_request' && 'select' || "
                      "github.ref == 'refs/heads/main' && 'record' || 'all'", ui)
        self.assertIn("require-device-full: ${{ needs.already-tested.outputs.device-full == 'true' }}", CI)
        shadow = CI.split("\n  tandoor-device-parity:\n", 1)[1].split("    steps:", 1)[0]
        self.assertIn("needs.already-tested.outputs.device-full != 'true'", shadow)
        self.assertIn("SAME_REPO_PR: ${{ github.event_name == 'pull_request' && "
                      "github.event.pull_request.head.repo.full_name == github.repository }}", CI)

    def test_gradle_reference_options_unchanged_for_the_other_routes(self):
        self.assertIn("options: [all, one-process, record]", REFERENCE)
        self.assertIn("axiom select --repo . --target android", step(REFERENCE, "Which tests does this change reach?"))
        body = script(step(REFERENCE, "Device tests"))
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            tool = root / "scripts/ci/apksim-device-tests.py"
            tool.parent.mkdir(parents=True)
            tool.write_text('#!/bin/bash\necho "$*"\n')
            tool.chmod(0o700)
            for tests, selected, options in (
                ("select", "true", " --selected apksim-results/selected.txt --suites .axiom/device/suites.tsv"),
                ("select", "false", ""), ("all", "", ""), ("one-process", "", " --one-process"),
                ("record", "true", " --record .axiom/recording --axiom-home /axiom"),
            ):
                with self.subTest(tests=tests, selected=selected):
                    result = subprocess.run(["bash", "-e", "-c", "docker() { :; }\n" + body],
                                            env=dict(os.environ, TESTS=tests, SELECTED=selected,
                                                     APKSIM_IMAGE="image", AXIOM_HOME="/axiom"),
                                            cwd=root, text=True, capture_output=True)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout.strip(), "image apksim-results" + options)

    def test_audit_path_uses_no_reference_assembly_or_device_runner(self):
        self.assertIn("value: ${{ jobs.apksim.outputs.device-audit }}", REFERENCE)
        self.assertIn("device-audit: ${{ steps.audit.outputs.device-audit }}", REFERENCE)
        self.assertIn("needs.already-tested.outputs.device-full != 'true' && secrets.HOMESAFE_CACHE_READER || ''", CI)
        for name in ("Build the test APKs", "Device tests", "Pull apksim's image"):
            self.assertIn("if: inputs.tests != 'audit'", step(REFERENCE, name))
        for action in ("gradle/actions/setup-gradle@", "actions/setup-java@"):
            body = REFERENCE.split("      - uses: " + action, 1)[1].split("\n      - ", 1)[0]
            self.assertIn("if: inputs.tests != 'audit'", body)
        self.assertIn("inputs.tests == 'record' || inputs.tests == 'select'",
                      step(REFERENCE, "Which tests does this change reach?"))
        audit = step(REFERENCE, "Audit the journey model against the current UI")
        self.assertIn("if: inputs.tests == 'audit' || inputs.tests == 'select' || inputs.tests == 'record'", audit)
        self.assertNotIn("continue-on-error", audit)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            output = root / "outputs"
            audit_tool = root / "scripts/journeys.sh"
            audit_tool.parent.mkdir()
            audit_tool.write_text('#!/bin/bash\ntest "$*" = audit || exit 1\ntouch audited\nexit "$FAIL"\n')
            audit_tool.chmod(0o700)
            body = 'python3() { test "$*" = "-m pip install PyYAML==6.0.3"; }\ngit() { echo "$REV"; }\n' + script(audit)
            for mode, rev, fail, ok in (("audit", SHA, "0", True), ("audit", SHA, "1", False),
                                        ("audit", "b" * 40, "0", False), ("select", SHA, "0", True),
                                        ("record", SHA, "0", True)):
                with self.subTest(mode=mode, rev=rev, fail=fail):
                    output.write_text("")
                    (root / "audited").unlink(missing_ok=True)
                    env = dict(os.environ, TESTS=mode, FAIL=fail, GITHUB_SHA=SHA, REV=rev, GITHUB_OUTPUT=str(output))
                    result = subprocess.run(["bash", "-e", "-c", body], env=env, cwd=root, text=True, capture_output=True)
                    self.assertEqual(result.returncode == 0, ok, result.stderr)
                    self.assertTrue((root / "audited").is_file())
                    self.assertEqual(output.read_text(), f"device-audit={SHA}\n" if ok and mode == "audit" else "")

    def test_full_proof_requires_fresh_complete_execution_and_matching_revision(self):
        full = step(NATIVE, "Run every device suite with Tandoor APKs")
        self.assertIn("value: ${{ jobs.native.outputs.device-full }}", NATIVE)
        self.assertIn("device-full: ${{ steps.full.outputs.device-full }}", NATIVE)
        self.assertIn("REQUIRE_DEVICE_FULL: ${{ inputs.require-device-full }}", full)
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
                publish = fault in ("none", "code-only", "icons", "strings", "both")
                self.assertEqual(result.returncode == 0, publish or fault in ("fallback", "wiring", "fork"), result.stderr)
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
        self.assertIn("if: always() && inputs.require-device-full && steps.fresh.outcome == 'success'", stage)
        self.assertIn("if: always() && steps.reports.outcome == 'success'", artifact)
        self.assertIn("if: always() && inputs.tests != 'audit'", REFERENCE)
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
