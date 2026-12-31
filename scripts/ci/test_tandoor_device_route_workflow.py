"""Exercise the production device route and required status using synthetic job metadata."""
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import textwrap
import unittest

from scripts.ci.tandoor_device_parity import runner


WORKFLOWS = Path(__file__).resolve().parents[2] / ".github/workflows"
CI = (WORKFLOWS / "ci.yml").read_text()
NATIVE = (WORKFLOWS / "tandoor-native.yml").read_text()
SHA = "a" * 40
EVIDENCE = {"device-app": SHA, "device-other": SHA, "host-lint": SHA, "model": "",
            "classes-app": "c" * 64, "classes-other": "c" * 64}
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
            "gradle": {"result": "success", "outputs": {"classes": "c" * 64}},
            "tandoor-native": {"result": "success", "outputs": dict(EVIDENCE)},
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
                needs["tandoor-native"]["outputs"]["device-other"] = value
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
            needs["tandoor-native"]["outputs"].update({"device-app": short, "device-other": short, "host-lint": short})
            self.gate(needs, GITHUB_SHA=short)

    def test_no_part_of_the_split_job_can_go_missing(self):
        # Each part reports the commit it passed on. A successful workflow with a part that was
        # skipped, cancelled or lost has no such report, or another commit's.
        for part in ("device-app", "device-other", "host-lint"):
            for value in ("", "b" * 40, True, None):
                with self.subTest(part=part, value=value):
                    needs = deepcopy(self.needs)
                    needs["tandoor-native"]["outputs"][part] = value
                    self.gate(needs)
                    del needs["tandoor-native"]["outputs"][part]
                    self.gate(needs)
        self.needs["already-tested"]["outputs"]["model"] = "true"
        self.gate(self.needs)
        self.needs["tandoor-native"]["outputs"]["model"] = "b" * 40
        self.gate(self.needs)
        self.needs["tandoor-native"]["outputs"]["model"] = SHA
        self.gate(self.needs, success=True)

    def test_the_analyzer_must_not_change_the_debug_classes(self):
        for job, output in (("gradle", "classes"), ("tandoor-native", "classes-app"), ("tandoor-native", "classes-other")):
            for value in ("", None, "d" * 64):
                with self.subTest(job=job, output=output, value=value):
                    needs = deepcopy(self.needs)
                    needs[job]["outputs"][output] = value
                    self.gate(needs)
        for value in ("", None, "short"):
            needs = deepcopy(self.needs)
            needs["gradle"]["outputs"]["classes"] = value
            needs["tandoor-native"]["outputs"].update({"classes-app": value, "classes-other": value})
            self.gate(needs)
        # Nothing to compare with when the change reaches no Android code.
        self.needs["already-tested"]["outputs"]["native"] = "false"
        self.needs["tandoor-native"] = {"result": "skipped", "outputs": {}}
        self.gate(self.needs, success=True)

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
                self.needs["tandoor-native"] = {"result": result, "outputs": dict(EVIDENCE)}
                self.gate(self.needs, success=success, **main)
        self.needs["already-tested"]["outputs"] = {"skip": "false"}
        self.needs["tandoor-native"] = {"result": "success", "outputs": {}}
        self.gate(self.needs, **main)


def native_job(name):
    return re.split(r"^  [\w-]+:\n", NATIVE.split(f"\n  {name}:\n", 1)[1], maxsplit=1, flags=re.M)[0]


class SplitJobs(unittest.TestCase):
    def test_both_jobs_always_run_and_report_what_they_proved(self):
        native, checks = native_job("native"), native_job("checks")
        for output, job in (("device-app", "native"), ("device-other", "native"), ("host-lint", "checks"),
                            ("model", "checks"), ("classes-app", "native"), ("classes-other", "native")):
            self.assertIn(f"      {output}:\n        value: ${{{{ jobs.{job}.outputs.{output} }}}}\n", NATIVE)
        for job in (native, checks):
            header = job.split("    steps:\n", 1)[0]
            self.assertNotRegex(header, r"(?m)^    (if|continue-on-error):")
            # A whole hosted runner needs no limits. The self-hosted guest may run other jobs, so it gets them.
            self.assertEqual("      TANDOOR_THREADS: '4'\n      TANDOOR_HEAP: 6g\n" in header, job is native)
            self.assertIn("scripts/ci/tandoor_downloads.py", job)
        self.assertIn("needs: runner\n", native)
        self.assertIn("runs-on: ${{ matrix.part == 'app' && 'ubuntu-24.04' || needs.runner.outputs.runner }}\n", native)
        # Waiting for the one self-hosted guest would put the jobs one after the other again.
        self.assertNotIn("needs:", checks)
        self.assertIn("runs-on: ubuntu-24.04\n", checks)

    def test_every_part_of_the_suites_has_a_runner_and_an_output(self):
        # Must be the runner script's own list: a part without a job would leave its suites out.
        header = native_job("native").split("    steps:\n", 1)[0]
        parts = re.findall(r"(?m)^          - part: (.+)$", header)
        self.assertEqual(sorted(parts), sorted(runner.PARTS))
        self.assertEqual(len(set(re.findall(r"(?m)^            name: (.+)$", header))), len(parts))
        self.assertIn("      fail-fast: false\n", header)
        self.assertIn("      DEVICE_PART: ${{ matrix.part }}\n", header)
        self.assertNotIn("DEVICE_PART:", native_job("checks"))
        for part in parts:
            self.assertIn(f"      device-{part}: ${{{{ steps.full.outputs.device-{part} }}}}\n", header)
            self.assertIn(f"      classes-{part}: ${{{{ steps.classes.outputs.classes-{part} }}}}\n", header)
            self.assertIn(f'.outputs["device-{part}"] == $sha', GATE)
            self.assertIn(f'.gradle.outputs.classes == .["tandoor-native"].outputs["classes-{part}"]', GATE)
        fingerprint = step(NATIVE, "Fingerprint the classes compiled without the stability analyzer")
        self.assertIn('echo "classes-$DEVICE_PART=$classes" >> "$GITHUB_OUTPUT"', fingerprint)

    def test_each_gate_runs_once_and_blocks(self):
        native, checks = native_job("native"), native_job("checks")
        for command, job, other in (
            ("apksim-device-tests.py ghcr.io", native, checks), ("scripts/ci/tandoor_hosts.py", checks, native),
            ("scripts/ci/tandoor_greenlight.py", checks, native), ("scripts/ci/tandoor_model.sh", checks, native),
            ("actions/cache/save@", checks, native), ("scripts.ci.tandoor_stability_classes", native, checks),
        ):
            with self.subTest(command=command):
                self.assertIn(command, job)
                self.assertNotIn(command, other)
        for name in ("Run this part's device suites with Tandoor APKs", "Fingerprint the classes compiled without the stability analyzer",
                     "Run all Android host and JVM server tests", "Gate locked lint reports with Greenlight"):
            for word in ("continue-on-error", "\n        if:"):
                self.assertNotIn(word, "\n" + step(NATIVE, name))
        self.assertNotIn("continue-on-error", step(NATIVE, "Compare the tracked model with Gradle"))

    def test_evidence_follows_the_check_it_stands_for(self):
        for name, check, output in (("Gate locked lint reports with Greenlight", "python3", "host-lint"),
                                    ("Compare the tracked model with Gradle", "scripts/ci/tandoor_model.sh", "model")):
            command = script(step(native_job("checks").rstrip(), name))
            for passed in (True, False):
                with self.subTest(name=name, passed=passed), TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    (root / "scripts/ci").mkdir(parents=True)
                    for tool in (root / "python3", root / "scripts/ci/tandoor_model.sh"):
                        tool.write_text("#!/bin/bash\nexit " + ("0" if passed else "1") + "\n")
                        tool.chmod(0o700)
                    (root / "git").write_text("#!/bin/bash\necho " + SHA + "\n")
                    (root / "git").chmod(0o700)
                    output_file = root / "output"
                    output_file.touch()
                    result = subprocess.run(["bash", "-e", "-c", command], cwd=root, capture_output=True, text=True, env=dict(
                        os.environ, PATH=tmp + os.pathsep + os.environ["PATH"], GITHUB_SHA=SHA, GITHUB_WORKSPACE=tmp,
                        RUNNER_TEMP=tmp, GITHUB_OUTPUT=str(output_file)))
                    self.assertEqual(result.returncode == 0, passed, result.stderr)
                    self.assertEqual(output_file.read_text(), f"{output}={SHA}\n" if passed else "")

    def test_main_saves_the_downloads_of_both_jobs(self):
        checks = native_job("checks")
        condition = ("        if: github.event_name != 'pull_request' && github.ref == 'refs/heads/main' && "
                     "steps.downloads.outputs.cache-hit != 'true'\n")
        self.assertEqual(checks.count(condition), 2)
        fill = step(NATIVE, "Download the device test libraries before saving")
        self.assertIn(condition, fill)
        self.assertIn("scripts/ci/tandoor_device_apks.py", fill)
        self.assertLess(checks.index(fill), checks.index("actions/cache/save@"))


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
        # Axiom may record a second run, but only after the full one is done, never to narrow it.
        self.assertNotIn("aglose/axiomatic@", CI)
        self.assertLess(NATIVE.index("scripts/ci/tandoor_device_full.py"), NATIVE.index("aglose/axiomatic@"))
        native = CI.split("\n  tandoor-native:\n", 1)[1].split("\n  tandoor-preview:", 1)[0]
        self.assertIn("if: needs.already-tested.outputs.native == 'true' || (github.ref == 'refs/heads/main' && "
                      "needs.already-tested.outputs.skip != 'true')\n", native)
        # The nightly run on main must never cancel the one a release waits for.
        self.assertIn("  group: tandoor-native-${{ github.workflow }}-${{ github.ref }}\n", NATIVE)
        publish = CI.split("\n  sign-internal:\n", 1)[1].split("    runs-on:", 1)[0]
        self.assertIn("needs: [publish-internal, already-tested, gradle, tandoor-native, ", publish)
        self.assertIn("&& (needs.tandoor-native.result == 'success'\n      || (needs.tandoor-native.result == 'skipped' && "
                      "needs.already-tested.outputs.skip == 'true'))\n", publish)

    def test_full_proof_requires_fresh_complete_execution_and_matching_revision(self):
        full = step(NATIVE, "Run this part's device suites with Tandoor APKs")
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
        # The jobs of the parts run these too, but there a failure of theirs is only advice.
        for module in ("device_full", "device_parity", "device_stage"):
            self.assertRegex(step(NATIVE, "Test CI adapters"), rf"scripts\.ci\.test_tandoor_{module}\b(?!_)")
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
test "$#" -eq 5 && test "$2" = apksim-results && test "$3" = --isolate-e2e || exit 2
test "$4" = --part && test "$5" = "$DEVICE_PART" || exit 2
touch ran
exit "$TEST_RESULT"
""")
                runner.chmod(0o700)
                if fault == "stale":
                    (root / "apksim-results").symlink_to("missing")
                part = "app" if fault in ("tests", "validator", "code-only") else "other"
                env = dict(os.environ, GITHUB_EVENT_NAME="pull_request", GITHUB_SHA=SHA, RUNNER_TEMP=tmp, DEVICE_PART=part,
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
                self.assertEqual(output.read_text(), f"device-{part}={SHA}\n" if publish else "")

    def test_reused_run_owns_only_allowlisted_fresh_diagnostics_even_on_failure(self):
        artifact, = [a for a in NATIVE.split("\n      - ") if "name: apksim-results${{" in a]
        # Two parts can't upload under one name.
        self.assertIn("name: apksim-results${{ matrix.part == 'app' && '-app' || '' }}\n", artifact)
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
