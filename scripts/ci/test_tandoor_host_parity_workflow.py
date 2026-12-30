"""Check the required host test run and what its diagnostics may publish."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import textwrap
import unittest


WORKFLOWS = Path(__file__).resolve().parents[2] / ".github/workflows"
NATIVE = (WORKFLOWS / "tandoor-native.yml").read_text()


class HostWorkflow(unittest.TestCase):
    def test_every_host_test_is_required(self):
        host = NATIVE.split("      - name: Build and run all Android host and JVM server tests", 1)[1]
        host = host.split("\n      - ", 1)[0]
        self.assertNotIn("continue-on-error", host)
        self.assertNotIn("if:", host)
        self.assertIn('tandoor test --variant debug --locked --again --once --json > "$RUNNER_TEMP/host.json"', host)
        self.assertIn('python3 -B scripts/ci/tandoor_hosts.py "$RUNNER_TEMP/host.json" "$reason"', host)

    def test_host_artifacts_only_after_an_attempt_and_successful_staging(self):
        host = NATIVE.split("      - name: Build and run all Android host and JVM server tests", 1)[1]
        host, stage = host.split("      - name: Stage native host diagnostics\n", 1)
        self.assertIn("id: hosts\n", host)
        self.assertLess(host.index('touch "$RUNNER_TEMP/native-host-started"'), host.index("attempted=true"))
        # Selected tests write reports as well, before the application is built.
        self.assertLess(host.index("attempted=true"), host.index("tandoor_host_select.py"))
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

    def test_native_xml_staging_filters_payloads_and_rejects_stale_or_redirected_reports(self):
        step = NATIVE.split("      - name: Stage native host diagnostics\n", 1)[1].split("\n      - ", 1)[0]
        script = textwrap.dedent(step.split("        run: |\n", 1)[1])
        for mode in ("fresh", "selected", "empty", "stale", "symlink", "hardlink"):
            with self.subTest(mode=mode), TemporaryDirectory() as temp:
                root = Path(temp).resolve()
                output_root = ".tandoor/debug"
                if mode == "selected":
                    mode, output_root = "fresh", "build/classes/tandoor/debug"
                marker = root / "native-host-started"
                marker.touch()
                output = root / "outputs"
                report = Path("shared@test/results/TEST-Example.xml")
                path = root / output_root / report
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
        script = "set -euo pipefail\nreason=test\n" + script[script.index("tandoor test --variant"):]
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
