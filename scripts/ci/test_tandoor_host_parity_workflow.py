"""Check the actual test plan and isolation of the PR host comparison."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import textwrap
import unittest


WORKFLOWS = Path(__file__).resolve().parents[2] / ".github/workflows"
CI = (WORKFLOWS / "ci.yml").read_text()
NATIVE = (WORKFLOWS / "tandoor-native.yml").read_text()


class HostParityWorkflow(unittest.TestCase):
    def test_reference_plan(self):
        step = CI.split("        id: plan\n", 1)[1].split("\n      - ", 1)[0]
        script = textwrap.dedent(step.split("        run: |\n", 1)[1])
        with TemporaryDirectory() as folder:
            root = Path(folder)

            def git(*args):
                return subprocess.check_output(
                    ["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                     "-c", "commit.gpgSign=false", *args], cwd=root, text=True).strip()

            git("init", "-q")
            git("remote", "add", "origin", root.as_uri())
            selector = root / "scripts/ci/tandoor_checks.py"
            selector.parent.mkdir(parents=True)
            selector.write_bytes(Path(__file__).with_name(selector.name).read_bytes())
            git("add", "scripts")
            git("commit", "-qm", "base")
            sha = git("rev-parse", "HEAD")

            def plan(event="pull_request", ref="refs/pull/1/merge", golden="axiom-v3-golden-main-" + sha):
                output = root / "output"
                output.write_text("")
                env = dict(os.environ, EVENT=event, REF=ref, GITHUB_EVENT_NAME=event,
                           GOLDEN_KEY=golden, GITHUB_OUTPUT=str(output))
                subprocess.run(["bash", "-c", script], cwd=root, env=env, check=True, capture_output=True)
                return output.read_text().strip()

            for path, expected in (("shared/src/commonMain/kotlin/Model.kt", "native"),
                                   ("fake-frigate/src/test/kotlin/ServerTest.kt", "native"),
                                   ("scripts/ci/tandoor_preview.py", "native"),
                                   ("docs/guide.md", "select"),
                                   ("androidApp/src/preview/res/values/strings.xml", "select"),
                                   ("tandoor.lock", "full"),
                                   ("shared/tandoor.xdl", "full"),
                                   ("scripts/ci/tandoor_host_parity.py", "full"),
                                   ("scripts/ci/test_tandoor_host_parity.py", "full"),
                                   (".github/workflows/tandoor-native.yml", "full"),
                                   (".github/workflows/ci.yml", "full"),
                                   ("shared/src/commonTest/kotlin/ModelTest.kt", "native"),
                                   ("shared/build.gradle.kts", "full"),
                                   # A build change since the golden forces a full source-only PR too.
                                   ("app/src/commonMain/kotlin/Screen.kt", "full")):
                with self.subTest(path=path):
                    (root / path).parent.mkdir(parents=True, exist_ok=True)
                    (root / path).write_text("change")
                    git("add", path)
                    git("commit", "-qm", "change")
                    self.assertEqual(plan(), "plan=" + expected)
                    if path == "shared/src/commonTest/kotlin/ModelTest.kt":
                        self.assertEqual(plan(golden=""), "plan=full")
                        self.assertEqual(plan(golden="axiom-v3-golden-main-" + "0" * 40), "plan=full")
                        original = selector.read_bytes()
                        for invalid in ("", "raise SystemExit(1)", "print('native=true')",
                                        "print('native=true\\npreview=false\\nmodel=false\\nnative=false')"):
                            selector.write_text(invalid)
                            self.assertEqual(plan(), "plan=full")
                        selector.write_bytes(original)
            self.assertEqual(plan("push", "refs/heads/main"), "plan=capture")
            self.assertEqual(plan("workflow_dispatch", "refs/heads/main"), "plan=capture")
            self.assertEqual(plan("workflow_dispatch", "refs/heads/feature"), "plan=full")

    def test_native_plan_uses_fresh_full_results_without_gradle(self):
        unit = CI.split("\n  unit-tests:\n", 1)[1].split("\n  already-tested:", 1)[0]
        self.assertIn("plan: ${{ steps.plan.outputs.plan }}", unit)
        steps = unit.split("\n      - ")
        plan = next(i for i, step in enumerate(steps) if "id: plan" in step)
        for action in ("actions/setup-java@", "gradle/actions/setup-gradle@", "mode: install"):
            index, = [i for i, step in enumerate(steps) if action in step]
            self.assertGreater(index, plan)
            self.assertIn("if: steps.plan.outputs.plan != 'native'", steps[index])
        for command, mode in (("mode: pr", "select"), ('./gradlew "${tests[@]}"', "full"),
                              ("-Daxiom.export.tasks=", "capture")):
            step, = [step for step in steps if command in step]
            self.assertIn(f"if: steps.plan.outputs.plan == '{mode}'", step)

        host = NATIVE.split("      - name: Build and run all Android host and JVM server tests", 1)[1]
        host = host.split("\n      - ", 1)[0]
        self.assertNotIn("continue-on-error", host)
        self.assertNotIn("if:", host)
        self.assertIn('tandoor test --variant debug --locked --again --once --json > "$RUNNER_TEMP/host.json"', host)
        self.assertIn('python3 -B scripts/ci/tandoor_hosts.py "$RUNNER_TEMP/host.json"', host)

    def test_missing_producer_outputs_fail_before_download(self):
        guard = CI.split("      - name: Require both producer attempts", 1)[1].split("      - uses:", 1)[0]
        script = textwrap.dedent(guard.split("        run: |\n", 1)[1])
        for reference, native, success in (("host-reference-1", "host-native-2", True),
                                           ("", "host-native-1", False), ("host-reference-1", "", False),
                                           ("host-native-1", "host-reference-1", False)):
            result = subprocess.run(["bash", "-e", "-c", script],
                                    env=dict(os.environ, REFERENCE=reference, NATIVE=native))
            self.assertEqual(result.returncode == 0, success)

    def test_only_shadow_check_requires_digests(self):
        shadow = CI.split("\n  tandoor-host-parity:\n", 1)[1].split("\n  ci-green:", 1)[0]
        self.assertIn("needs: [already-tested, unit-tests, tandoor-native]", shadow)
        self.assertIn("github.event_name == 'pull_request' && needs.already-tested.outputs.native == 'true'"
                      " && needs.unit-tests.outputs.plan == 'full'", shadow)
        self.assertIn("    continue-on-error: true", shadow.split("    steps:", 1)[0])
        self.assertNotIn("continue-on-error", shadow.split("    steps:", 1)[1])
        self.assertIn("if: failure()", shadow)
        comparison = shadow.split("      - name: Compare host test results for this commit", 1)[1]
        comparison = comparison.split("\n      - name:", 1)[0]
        self.assertIn("PLAN: ${{ needs.unit-tests.outputs.plan }}", comparison)
        self.assertIn('tandoor_host_parity.py compare --sha "$GITHUB_SHA" --plan "$PLAN"', comparison)
        self.assertNotIn("tandoor-host-parity", CI.split("\n  ci-green:", 1)[1])
        for workflow, source in ((CI, "reference"), (NATIVE, "native")):
            export = workflow.split("      - name: Export ", 1)[1].split("\n      - name:", 1)[0]
            self.assertIn("github.event_name == 'pull_request'", export)
            self.assertEqual(export.count("continue-on-error: true"), 2)
            self.assertIn("path: ${{ runner.temp }}/" + source + ".json", export)
            self.assertIn("name: host-" + source + "-${{ github.run_attempt }}", export)
            self.assertIn(f'"$RUNNER_TEMP/{source}/{source}.json"', shadow)
