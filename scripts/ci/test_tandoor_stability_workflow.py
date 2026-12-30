"""The same-repository PR job must test coverage and compare fresh compiler reports."""
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from textwrap import dedent
import unittest

from scripts.ci.tandoor_stability import MODULES


WORKFLOW = (Path(__file__).resolve().parents[2] / ".github/workflows/tandoor-stability.yml").read_text()


class StabilityWorkflowTest(unittest.TestCase):
    def test_triggers_for_existing_and_new_modules(self):
        triggers = WORKFLOW.split("  pull_request:\n    paths:\n", 1)[1].split("\npermissions:", 1)[0]
        paths = set(re.findall(r"^      - '([^']+)'$", triggers, re.M))
        self.assertEqual(paths, {
            ".github/workflows/tandoor-stability.yml", "scripts/ci/tandoor_preview.py",
            "scripts/ci/tandoor_debug_delivery.py", "scripts/ci/test_tandoor_debug_delivery.py",
            "scripts/ci/tandoor_services_*.py", "scripts/ci/test_tandoor_services_*.py",
            "scripts/ci/tandoor_stability*.py",
            "scripts/ci/tandoor_stability/**", "scripts/ci/test_tandoor_stability*.py",
            "compose_stability_config.conf", "**/build.gradle", "**/build.gradle.kts", "settings.gradle",
            "settings.gradle.kts", "gradle/libs.versions.toml", "**/tandoor.xdl", "tandoor.lock",
        })

    def test_dump_tests_run_in_required_ci_too(self):
        workflow = (Path(__file__).resolve().parents[2] / ".github/workflows/ci.yml").read_text()
        group = workflow.split('STABILITY_JARS="$RUNNER_TEMP/jars" python3 -B -m unittest ', 1)[1].split("\n\n", 1)[0]
        for module in ("scripts.ci.test_tandoor_stability_dump", "scripts.ci.test_tandoor_stability_dump_export"):
            self.assertIn(module, group.split())

    def test_coverage_tests_precede_fresh_comparison(self):
        self.assertIn("github.event.pull_request.head.repo.full_name == github.repository", WORKFLOW)
        self.assertIn("permissions:\n  contents: read", WORKFLOW)
        self.assertRegex(WORKFLOW, r"ENGINE_SHA: [0-9a-f]{40}\n")
        job = " ".join(WORKFLOW.replace("\\\n", " ").split())
        tests = job.index('STABILITY_JARS="$RUNNER_TEMP/jars" python3 -B -m unittest '
                          'scripts.ci.test_tandoor_stability scripts.ci.test_tandoor_stability_native '
                          'scripts.ci.test_tandoor_stability_dump scripts.ci.test_tandoor_stability_dump_export '
                          'scripts.ci.test_tandoor_stability_artifacts scripts.ci.test_tandoor_stability_workflow '
                          'scripts.ci.test_tandoor_debug_delivery scripts.ci.test_tandoor_stability_classes '
                          'scripts.ci.test_tandoor_stability_reuse scripts.ci.test_tandoor_services_mode')
        compare = job.index('python3 -B -m "$module" --sha "$GITHUB_SHA" '
                            '--jars "$RUNNER_TEMP/jars" --output "$RUNNER_TEMP/stability-output" >/dev/null 2>&1')
        guard = job.index('test ! -e "$RUNNER_TEMP/stability-output" && test ! -L "$RUNNER_TEMP/stability-output" || exit 1')
        self.assertLess(guard, job.index('env -i PATH="$GITHUB_WORKSPACE/tandoor/engine/target/release:$PATH"'))
        self.assertLess(compare, job.index('python3 -B - "$RUNNER_TEMP/stability-output"'))
        self.assertLess(job.index("gate.check_sources(gate.ROOT)"), job.index("native.artifact("))
        self.assertLess(tests, compare)
        for forbidden in ("continue-on-error", "actions/cache", "download-artifact", "upload-artifact", "secrets."):
            self.assertNotIn(forbidden, WORKFLOW)

    def test_only_explicit_manual_dispatch_can_omit_services(self):
        self.assertIn("inputs:\n      no_services:", WORKFLOW)
        self.assertIn("type: boolean\n        default: false", WORKFLOW)
        self.assertIn("NO_SERVICES: ${{ inputs.no_services }}", WORKFLOW)
        step = WORKFLOW.split("      - name: Verify locked debug delivery", 1)[1]
        command = dedent(step.split("        run: |\n", 1)[1].split('          env -i PATH="$PATH"', 1)[0])
        for event, flag, expected in (
            ("pull_request", "", "debug_delivery"),
            ("pull_request", "true", "debug_delivery"),
            ("workflow_dispatch", "false", "debug_delivery"),
            ("workflow_dispatch", "true", "stability_native"),
        ):
            with self.subTest(event=event, flag=flag), TemporaryDirectory() as tmp:
                # Stand in for both commands and record the module inside the isolated environment.
                stub = Path(tmp) / "python3"
                stub.write_text('#!/bin/sh\nset -eu\ntest -z "${UNRELATED-}"\nprintf "%s" "$3" > "$HOME/module"\n')
                stub.chmod(0o700)
                (Path(tmp) / "home").mkdir()
                env = dict(PATH=tmp + os.pathsep + os.environ["PATH"], UNRELATED="private",
                           GITHUB_WORKSPACE=tmp, RUNNER_TEMP=tmp, GITHUB_SHA="revision",
                           JAVA_HOME=tmp, ANDROID_HOME=tmp, GITHUB_EVENT_NAME=event, NO_SERVICES=flag)
                subprocess.run(["bash", "-c", command], env=env, check=True)
                self.assertEqual((Path(tmp) / "home/module").read_text(), "scripts.ci.tandoor_" + expected)

    def test_a_difference_between_the_apks_is_named(self):
        step = WORKFLOW.split("      - name: Verify locked debug delivery", 1)[1]
        command = dedent(step.split("        run: |\n", 1)[1].split('          env -i PATH="$PATH"', 1)[0])
        for code, message in ((3, "changed what the debug APK holds"), (4, "packed differently"),
                              (1, "stability comparison failed")):
            with self.subTest(code=code), TemporaryDirectory() as tmp:
                stub = Path(tmp) / "python3"
                stub.write_text(f"#!/bin/sh\necho private-content\nexit {code}\n")
                stub.chmod(0o700)
                env = dict(PATH=tmp + os.pathsep + os.environ["PATH"], GITHUB_WORKSPACE=tmp, RUNNER_TEMP=tmp,
                           GITHUB_SHA="revision", JAVA_HOME=tmp, ANDROID_HOME=tmp, GITHUB_EVENT_NAME="pull_request")
                result = subprocess.run(["bash", "-c", command], env=env, capture_output=True, text=True)
                self.assertEqual(result.returncode, 1)
                self.assertIn(message, result.stdout)
                self.assertNotIn("private-content", result.stdout + result.stderr)

    def test_staged_files_are_complete_and_exclusive(self):
        script = dedent(WORKFLOW.split("<<'PYTHON'\n", 1)[1].split("\n          PYTHON", 1)[0])
        with TemporaryDirectory() as temp:
            root = Path(temp) / "stability-output"

            def verify(success, module="debug_delivery"):
                result = subprocess.run([sys.executable, "-B", "-", str(root)], input=script, text=True,
                                        env=dict(os.environ, MODULE="scripts.ci.tandoor_" + module),
                                        cwd=Path(__file__).resolve().parents[2], capture_output=True)
                self.assertEqual(result.returncode == 0, success, result.stderr)
                self.assertNotIn("private-content", result.stdout + result.stderr)

            self.assertEqual(len(MODULES), 11)
            for module in MODULES:
                report = root / "reports" / module / "stability-info.json"
                report.parent.mkdir(parents=True)
                report.write_text("private-content")
            apk = root / "androidApp-debug.apk"
            verify(False)
            apk.touch()
            verify(False)
            apk.write_bytes(b"private-content")
            verify(False)
            verify(True, "stability_native")
            (root / "classes.sha256").write_text("private-content")
            verify(False, "stability_native")
            verify(True)
            extra = root / "extra.log"
            extra.write_text("private-content")
            verify(False)
            extra.unlink()
            other = root / "reports/unknown/stability-info.json"
            other.parent.mkdir()
            report.rename(other)
            verify(False)
            other.rename(Path(temp) / "elsewhere")
            verify(False)
            report.symlink_to(Path(temp) / "elsewhere")
            verify(False)
