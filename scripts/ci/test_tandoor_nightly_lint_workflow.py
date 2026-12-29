"""Exercise the nightly workflow with synthetic config and offline stand-ins."""
import base64
import os
from pathlib import Path
import re
import subprocess
import tempfile
import textwrap
import unittest


WORKFLOWS = Path(__file__).resolve().parents[2] / ".github/workflows"
NIGHT = (WORKFLOWS / "android-lint-nightly.yml").read_text()
PR = (WORKFLOWS / "tandoor-lint-parity.yml").read_text()


def shell(name):
    step = NIGHT.split("- name: " + name, 1)[1].split("\n      - ", 1)[0]
    return textwrap.dedent(step.split("        run: |\n", 1)[1])


class NightlyLintWorkflow(unittest.TestCase):
    def test_pin_permissions_order_and_artifact(self):
        pin = re.search(r"ENGINE_SHA: ([a-f0-9]{40})\n", PR).group(1)
        self.assertIn(f"ENGINE_SHA: {pin}\n", NIGHT)
        self.assertEqual(NIGHT.count("persist-credentials: false"), 2)
        self.assertEqual(NIGHT.count("secrets."), 1)
        self.assertIn("github.repository == 'codeAbode87/HomeSafe' && github.ref == 'refs/heads/main'", NIGHT)
        self.assertNotIn("pull_request", NIGHT)
        self.assertNotIn("continue-on-error", NIGHT)
        order = ('test "$(git rev-parse HEAD)" = "$GITHUB_SHA"', 'cd "$RUNNER_TEMP/nightly-lint/tandoor/engine"',
                 'test "$(git rev-parse HEAD)" = "$ENGINE_SHA"', "python3 tests/install_sdk.py",
                 "cargo build --target-dir target --locked --release -j 2 -p tandoor", "secrets.GOOGLE_SERVICES_JSON",
                 "id: lint", "id: gate", "id: parity", "Remove private inputs", "upload-artifact", "Report in an issue")
        positions = [NIGHT.index(item) for item in order]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(NIGHT.count("run: ./gradlew :androidApp:lintDebug"), 1)
        self.assertIn("!cancelled() && env.NATIVE_ONLY != 'true' && steps.lint.outcome != 'skipped'", NIGHT)
        self.assertIn("--imported-only --require-imports --import-lint androidApp/build/reports/lint-results-debug.xml", NIGHT)
        self.assertIn("if: failure() && github.event_name == 'schedule'", NIGHT)
        self.assertIn("name: lint-reports\n          path: androidApp/build/reports/lint-results-debug.*\n"
                      "          retention-days: 14", NIGHT)
        self.assertEqual(NIGHT.count("upload-artifact"), 1)
        self.assertEqual(NIGHT.count("uses: aglose/greenlight@"), 2)
        self.assertEqual(NIGHT.count("uses: aglose/greenlight@06b1bf87f67e0ac7bc34d598e004e8ad03a555b4 # v0.6.0"), 2)
        self.assertIn("version: v0.6.0", NIGHT)
        self.assertIn("GREENLIGHT_BIN: ${{ steps.gate.outputs.binary-path || steps.standalone.outputs.binary-path }}", NIGHT)
        self.assertIn("GREENLIGHT_VERSION: ${{ steps.gate.outputs.version || steps.standalone.outputs.version }}", NIGHT)

    def test_only_explicit_manual_native_run_skips_gradle_and_reports(self):
        self.assertIn("type: choice\n        default: parity\n        options:\n          - parity\n          - native-only", NIGHT)
        self.assertIn("NATIVE_ONLY: ${{ github.event_name == 'workflow_dispatch' && inputs.mode == 'native-only' }}", NIGHT)
        self.assertIn("uses: gradle/actions/setup-gradle@v6\n        if: env.NATIVE_ONLY != 'true'", NIGHT)
        self.assertIn("id: lint\n        if: env.NATIVE_ONLY != 'true'", NIGHT)
        self.assertIn("uses: actions/upload-artifact@v7\n        if: always() && env.NATIVE_ONLY != 'true'", NIGHT)
        install = NIGHT.split("id: standalone", 1)[1].split("      - name:", 1)[0]
        self.assertIn("if: env.NATIVE_ONLY == 'true'", install)
        self.assertIn("version: v0.6.0\n          cache: 'false'\n          args: ''", install)
        self.assertLess(NIGHT.index("id: standalone"), NIGHT.index("secrets.GOOGLE_SERVICES_JSON"))

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.app = self.root / "app"
        (self.app / "androidApp").mkdir(parents=True)
        self.services = self.app / "androidApp/google-services.json"
        self.scratch = self.root / "nightly-lint"
        greenlight = self.root / "greenlight"
        greenlight.write_text("#!/bin/bash\nexit 1\n")
        greenlight.chmod(0o700)
        self.env = dict(NATIVE_ONLY="false", GREENLIGHT_BIN=str(greenlight), GREENLIGHT_VERSION="v0.6.0",
                        PATH=f"{self.root}:{os.environ['PATH']}", GITHUB_SHA="ab" * 20, RUNNER_TEMP=str(self.root),
                        JAVA_HOME="java", ANDROID_HOME="sdk", RUNNER_OS="Linux")

    def invoke(self, name, **env):
        return subprocess.run(["bash", "-c", shell(name)], cwd=self.app, text=True, capture_output=True,
                              env=dict(self.env, **env))

    def test_only_native_downloads_restored_before_private_inputs(self):
        native = (WORKFLOWS / "tandoor-native.yml").read_text()
        action = "actions/cache/restore@caa296126883cff596d87d8935842f9db880ef25"
        key = "homesafe-tandoor-files-v1-${{ runner.os }}-${{ runner.arch }}-${{ hashFiles('app/tandoor.lock') }}"
        self.assertIn(action, native)
        self.assertIn(key, native)
        for workflow, lock in ((NIGHT, "tandoor.lock"), (PR, "app/tandoor.lock")):
            self.assertEqual(workflow.count("actions/cache"), 1)
            self.assertNotIn("restore-keys", workflow)
            self.assertNotIn("fail-on-cache-miss", workflow)
            self.assertIn("path: ${{ runner.temp }}/tandoor-store/files\n          key: "
                          + key.replace("app/tandoor.lock", lock) + "\n", workflow)
            self.assertLess(workflow.index("Reserve fresh download staging"), workflow.index(action))
            self.assertLess(workflow.index(action), workflow.index("scripts.ci.tandoor_nightly_lint --engine"))
            guard = workflow.split("- name: Reserve fresh download staging", 1)[1].split("      - uses:", 1)[0]
            self.assertEqual(textwrap.dedent(guard.split("        run: |\n")[1]).strip(),
                             shell("Reserve fresh").replace("tandoor.lock", lock).strip())
        self.assertLess(NIGHT.index(action), NIGHT.index("secrets.GOOGLE_SERVICES_JSON"))

    def test_download_staging_requires_lock_and_fresh_directory(self):
        lock = self.app / "tandoor.lock"
        stage = self.root / "tandoor-store"
        self.assertNotEqual(self.invoke("Reserve fresh").returncode, 0)
        lock.write_text("lock")
        stage.symlink_to("missing")
        self.assertNotEqual(self.invoke("Reserve fresh").returncode, 0)
        stage.unlink()
        self.assertEqual(self.invoke("Reserve fresh").returncode, 0)
        self.assertEqual(stage.stat().st_mode & 0o777, 0o700)
        self.assertFalse((stage / "files").exists())
        self.assertNotEqual(self.invoke("Reserve fresh").returncode, 0)

    def test_config_optional_private_and_never_overwritten(self):
        step = "Write google-services.json"
        self.assertEqual(self.invoke(step, GOOGLE_SERVICES_JSON="").returncode, 0)
        self.assertFalse(self.services.exists())
        value = base64.b64encode(b"synthetic-only").decode()
        result = self.invoke(step, GOOGLE_SERVICES_JSON=value)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.services.read_bytes(), b"synthetic-only")
        self.assertEqual(self.services.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(value, result.stdout + result.stderr)
        self.assertNotEqual(self.invoke(step, GOOGLE_SERVICES_JSON="eA==").returncode, 0)
        self.assertEqual(self.services.read_bytes(), b"synthetic-only")
        self.services.unlink()
        self.assertNotEqual(self.invoke(step, GOOGLE_SERVICES_JSON="!").returncode, 0)

    def test_compare_refuses_missing_or_shadowed_greenlight(self):
        binary = self.scratch / "tandoor/engine/target/release/python3"
        binary.parent.mkdir(parents=True)
        binary.write_text("#!/bin/bash\ntouch invoked\n")
        binary.chmod(0o700)
        self.assertNotEqual(self.invoke("Run locked", GREENLIGHT_VERSION="latest").returncode, 0)
        binary.with_name("greenlight").symlink_to(binary)
        self.assertNotEqual(self.invoke("Run locked").returncode, 0)
        binary.with_name("greenlight").unlink()
        (self.root / "greenlight").unlink()
        self.assertNotEqual(self.invoke("Run locked").returncode, 0)
        self.assertFalse((self.app / "invoked").exists())

    def test_compare_without_inherited_tokens_and_cleanup_after_failure(self):
        binary = self.scratch / "tandoor/engine/target/release/python3"
        binary.parent.mkdir(parents=True)
        self.services.write_text("synthetic")
        binary.write_text("""#!/bin/bash
set -eu
test -z "${GOOGLE_SERVICES_JSON-}${GH_TOKEN-}${ORG_GRADLE_PROJECT_fake-}"
test "$*" = "-B -m scripts.ci.tandoor_nightly_lint --engine $(dirname "$HOME")/tandoor/engine --sha %s --downloads $(dirname "$(dirname "$HOME")")/tandoor-store/files"
test "$TMPDIR" = "$(dirname "$HOME")/tmp"
test -d "$TMPDIR"
test "$(command -v greenlight)" = "$(dirname "$(dirname "$HOME")")/greenlight"
test -s androidApp/google-services.json
exit 17
""" % self.env["GITHUB_SHA"])
        binary.chmod(0o700)
        result = self.invoke("Run locked", GOOGLE_SERVICES_JSON="unused", GH_TOKEN="unused",
                             ORG_GRADLE_PROJECT_fake="unused")
        self.assertEqual(result.returncode, 17, result.stderr)
        self.assertIn("Remove private inputs and scratch files\n        if: always()", NIGHT)
        self.assertEqual(self.invoke("Remove private").returncode, 0)
        self.assertFalse(self.services.exists())
        self.assertFalse(self.scratch.exists())

    def test_native_lint_private_without_reference_and_propagates_failure(self):
        binary = self.scratch / "tandoor/engine/target/release/python3"
        wrapper = """#!/bin/bash
set -eu
test -z "${GOOGLE_SERVICES_JSON-}${GH_TOKEN-}${NATIVE_ONLY-}${GRADLE_USER_HOME-}"
test "$*" = "-B -m scripts.ci.tandoor_nightly_lint --engine $(dirname "$HOME")/tandoor/engine --sha %s --downloads $(dirname "$(dirname "$HOME")")/tandoor-store/files --native-only"
test "$TANDOOR_STRICT_IMPORT" = 1
test -d "$TMPDIR"
test ! -e androidApp/build
if [[ -e androidApp/google-services.json ]]; then
    echo "Nightly native lint failed during Greenlight import" >&2
    exit 17
fi
echo '{"mode": "native-only", "warnings": 3}'
""" % self.env["GITHUB_SHA"]
        for expected in (0, 17):
            binary.parent.mkdir(parents=True)
            binary.write_text(wrapper)
            binary.chmod(0o700)
            if expected:
                self.services.write_text("synthetic")
            result = self.invoke("Run locked", NATIVE_ONLY="true", GOOGLE_SERVICES_JSON="unused",
                                 GH_TOKEN="unused", GRADLE_USER_HOME="unused")
            self.assertEqual(result.returncode, expected)
            if expected:
                self.assertEqual(result.stderr.strip(), "Nightly native lint failed during Greenlight import")
                self.assertEqual(result.stdout, "")
            else:
                self.assertEqual(result.stdout.strip(), '{"mode": "native-only", "warnings": 3}')
                self.assertEqual(result.stderr, "")
            self.assertEqual(self.invoke("Remove private").returncode, 0)
            self.assertFalse(self.services.exists())
            self.assertFalse(self.scratch.exists())

    def test_issue_distinguishes_parity_failures_from_findings(self):
        gh = self.root / "gh"
        gh.write_text('#!/bin/sh\necho "$*" >> calls\n')
        gh.chmod(0o700)
        for lint, gate, parity, findings, expected in (
                ("success", "success", "failure", "0", "Tandoor comparison failed"),
                ("success", "failure", "skipped", "4", "lint found what greenlight let through"),
                ("failure", "failure", "skipped", "", "workflow failed")):
            result = self.invoke("Report in an issue", LINT=lint, GATE=gate, PARITY=parity,
                                 FINDINGS=findings, RUN_URL="offline")
            self.assertEqual(result.returncode, 0, result.stderr)
            calls = self.app / "calls"
            self.assertIn("issue create --title Nightly Android lint: " + expected, calls.read_text())
            if parity == "failure":
                self.assertIn("native Greenlight gate", (self.app / "body.md").read_text())
            calls.unlink()
