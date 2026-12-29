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

    def test_host_artifacts_only_after_an_attempt_and_successful_staging(self):
        host = NATIVE.split("      - name: Build and run all Android host and JVM server tests", 1)[1]
        host, stage = host.split("      - name: Stage native host diagnostics\n", 1)
        self.assertIn("id: hosts\n", host)
        self.assertLess(host.index("tandoor build :androidApp"), host.index('touch "$RUNNER_TEMP/native-host-started"'))
        self.assertLess(host.index('touch "$RUNNER_TEMP/native-host-started"'), host.index("attempted=true"))
        self.assertLess(host.index("attempted=true"), host.index("tandoor test --variant debug"))
        stage, upload = stage.split("      - uses: actions/upload-artifact@", 1)
        self.assertIn("id: junit\n", stage)
        self.assertIn("if: ${{ !cancelled() && github.event_name == 'pull_request' && "
                      "steps.hosts.outputs.attempted == 'true' }}", stage)
        upload = upload.split("\n      - ", 1)[0]
        self.assertIn("if: ${{ !cancelled() && steps.junit.outcome == 'success' && "
                      "steps.junit.outputs.ready == 'true' }}", upload)
        self.assertIn("name: native-host-junit-${{ github.run_attempt }}", upload)
        self.assertIn("path: ${{ runner.temp }}/native-host-junit/*@test/results/TEST-*.xml\n", upload)
        self.assertIn("if-no-files-found: error", upload)
        self.assertIn("retention-days: 7", upload)
        gradle = CI.split("          name: unit-test-reports\n", 1)[0].rsplit("      - uses:", 1)[1]
        self.assertIn("if: ${{ always() && steps.plan.outputs.plan != 'native' }}", gradle)

    def test_native_xml_staging_filters_payloads_and_rejects_stale_or_redirected_reports(self):
        step = NATIVE.split("      - name: Stage native host diagnostics\n", 1)[1].split("\n      - ", 1)[0]
        script = textwrap.dedent(step.split("        run: |\n", 1)[1])
        for mode in ("fresh", "empty", "stale", "symlink", "hardlink"):
            with self.subTest(mode=mode), TemporaryDirectory() as temp:
                root = Path(temp)
                marker = root / "native-host-started"
                marker.touch()
                output = root / "outputs"
                report = Path("shared@test/results/TEST-Example.xml")
                path = root / ".tandoor/debug" / report
                path.parent.mkdir(parents=True)
                (path.parent / "private.log").write_text("private-content")
                if mode != "empty":
                    path.write_text(
                        '<testsuite name="Example" tests="1" failures="1" hostname="private-content">'
                        '<properties><property name="secret" value="private-content"/></properties>'
                        '<testcase classname="Example" name="broken" time="1">'
                        '<failure type="java.lang.AssertionError" message="private-content">'
                        'private-content\n  at Example.broken(Example.kt:7)\n</failure>'
                        '<system-err>private-content</system-err></testcase>'
                        '<system-out>private-content</system-out></testsuite>')
                if mode == "stale":
                    os.utime(path, (1, 1))
                elif mode == "symlink":
                    target = path.rename(root / "other.xml")
                    path.symlink_to(target)
                elif mode == "hardlink":
                    (root / "other.xml").hardlink_to(path)
                result = subprocess.run(["bash", "-c", script], cwd=root, capture_output=True,
                                        env=dict(os.environ, RUNNER_TEMP=temp, GITHUB_OUTPUT=str(output)))
                self.assertEqual(result.returncode == 0, mode in ("fresh", "empty"), result.stderr)
                self.assertNotIn(b"private-content", result.stdout + result.stderr)
                self.assertEqual(output.read_text(), "ready=true\n" if mode == "fresh" else "")
                staged = root / "native-host-junit"
                files = [p.relative_to(staged) for p in staged.rglob("*") if p.is_file()]
                self.assertEqual(files, [report] if mode == "fresh" else [])
                if mode == "fresh":
                    xml = (staged / report).read_text()
                    self.assertNotIn("private-content", xml)
                    self.assertIn('classname="Example"', xml)
                    self.assertIn('type="java.lang.AssertionError"', xml)
                    self.assertIn('at Example.broken(Example.kt:7)', xml)

    def test_native_failure_summary_is_private_and_preserves_status(self):
        step = NATIVE.split("        id: hosts\n", 1)[1].split("\n      - ", 1)[0]
        script = textwrap.dedent(step.split("        run: |\n", 1)[1])
        script = "set -euo pipefail\n" + script[script.index("tandoor test --variant"):]
        with TemporaryDirectory() as temp:
            root = Path(temp)
            helper = root / "scripts/ci/tandoor_host_failure.py"
            helper.parent.mkdir(parents=True)
            helper.write_bytes(Path(__file__).with_name(helper.name).read_bytes())
            helper.with_name("tandoor_hosts.py").write_text("print('verified')")
            command = root / "tandoor"
            command.write_text('#!/bin/sh\nprintf "%s" "$REPORT"\nexit "$STATUS"\n')
            command.chmod(0o700)

            def run(report, status=37):
                result = subprocess.run(["bash", "-c", script], cwd=root,
                                        env=dict(os.environ, PATH=temp + os.pathsep + os.environ["PATH"],
                                                 RUNNER_TEMP=temp, STATUS=str(status), REPORT=report),
                                        text=True, capture_output=True)
                self.assertEqual(result.returncode, status)
                self.assertEqual(result.stderr, "")
                return result.stdout.strip()

            report = ('{"ok":false,"failed":1,"failures":[{"message":"private","trace":"private"}],'
                      '"broken":[{"step":"private","errors":["private"]}],"modules":[{"xml":"private"}]}')
            for data, expected in ((report, "failed cases=1 broken steps=1 reported modules=1"),
                                   ('{"ok":false,"failed":0,"broken":[{}],"failures":[],"modules":[]}',
                                    "failed cases=0 broken steps=1 reported modules=0"),
                                   ('{"ok":false,"failed":1,"broken":[],"failures":[{}],"modules":[{}]}',
                                    "failed cases=1 broken steps=0 reported modules=1"),
                                   (report.replace('"failed":1', '"failed":true'), "unexpected report"),
                                   ('{"ok":false,"broken":"private"}', "unexpected report"),
                                   ("private", "invalid report"), ("", "no report")):
                self.assertEqual(run(data), "Native host tests failed: " + expected)
            self.assertEqual(run("{}", 0), "verified")
            helper.unlink()
            self.assertEqual(run(report), "Native host tests failed: summary unavailable")
