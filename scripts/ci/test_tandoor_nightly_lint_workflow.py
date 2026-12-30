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


def shell(name):
    step = NIGHT.split("- name: " + name, 1)[1].split("\n      - ", 1)[0]
    return textwrap.dedent(step.split("        run: |\n", 1)[1])


class NightlyLintWorkflow(unittest.TestCase):
    def test_pins_permissions_and_order(self):
        native = (WORKFLOWS / "tandoor-native.yml").read_text()
        for line in NIGHT.splitlines():
            if line.strip().startswith(("- uses:", "ENGINE_SHA:", "python3 tests/install_sdk.py")) and "- uses: ./" not in line:
                self.assertIn(line.strip().removeprefix("ENGINE_SHA: "), native)
        self.assertEqual(NIGHT.count("persist-credentials: false"), 2)
        self.assertEqual(NIGHT.count("secrets."), 1)
        self.assertIn("github.repository == 'codeAbode87/HomeSafe' && github.ref == 'refs/heads/main'", NIGHT)
        self.assertIn("if: github.event_name != 'pull_request' || "
                      "github.event.pull_request.head.repo.full_name == github.repository", NIGHT)
        for forbidden in ("continue-on-error", "upload-artifact", "gradlew", "setup-gradle"):
            self.assertNotIn(forbidden, NIGHT)
        order = ("uses: ./.github/actions/tandoor-engine", 'test "$(git rev-parse HEAD)" = "$GITHUB_SHA"', 'cd "$RUNNER_TEMP/nightly-lint/tandoor/engine"',
                 'test "$(git rev-parse HEAD)" = "$ENGINE_SHA"', "python3 tests/install_sdk.py",
                 "id: greenlight",
                 "secrets.GOOGLE_SERVICES_JSON", "id: lint", "Remove private inputs", "Report in an issue")
        positions = [NIGHT.index(item) for item in order]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("if: failure() && github.event_name == 'schedule'", NIGHT)
        self.assertIn("uses: aglose/greenlight@353b1118db8fce0b690501ac1d661298cd4e54fc # v1.0.1\n        with:\n"
                      "          version: v1.0.1\n          cache: 'false'\n          args: ''", NIGHT)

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
        self.env = dict(GREENLIGHT_BIN=str(greenlight), GREENLIGHT_VERSION="v1.0.1",
                        PATH=f"{self.root}:{os.environ['PATH']}", GITHUB_SHA="ab" * 20, RUNNER_TEMP=str(self.root),
                        JAVA_HOME="java", ANDROID_HOME="sdk", RUNNER_OS="Linux",
                        RESTORED="false", OUTPUTS="")

    def invoke(self, name, **env):
        return subprocess.run(["bash", "-c", shell(name)], cwd=self.app, text=True, capture_output=True,
                              env=dict(self.env, **env))

    def test_only_native_downloads_restored_before_private_inputs(self):
        native = (WORKFLOWS / "tandoor-native.yml").read_text()
        action = "actions/cache/restore@caa296126883cff596d87d8935842f9db880ef25"
        key = "homesafe-tandoor-files-v1-${{ runner.os }}-${{ runner.arch }}-${{ hashFiles('app/tandoor.lock') }}"
        self.assertIn(action, native)
        self.assertIn(key, native)
        self.assertEqual(NIGHT.count("actions/cache"), 1)
        self.assertNotIn("restore-keys", NIGHT)
        self.assertNotIn("fail-on-cache-miss", NIGHT)
        self.assertIn("path: ${{ runner.temp }}/tandoor-store/files\n          key: "
                      + key.replace("app/tandoor.lock", "tandoor.lock") + "\n", NIGHT)
        self.assertLess(NIGHT.index("Reserve fresh download staging"), NIGHT.index(action))
        self.assertLess(NIGHT.index(action), NIGHT.index("scripts.ci.tandoor_nightly_lint --engine"))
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

    def test_lint_refuses_missing_or_shadowed_greenlight(self):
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

    def test_lint_without_inherited_tokens_and_cleanup_after_failure(self):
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

    def test_starts_from_outputs_only_when_some_were_restored(self):
        self.assertIn("with: { mode: restore, family: debug, ", NIGHT)
        binary = self.scratch / "tandoor/engine/target/release/python3"
        binary.parent.mkdir(parents=True)
        binary.write_text('#!/bin/bash\n[[ "$*" == *"/files --outputs /main/outputs" ]]\n')
        binary.chmod(0o700)
        for restored in ("true", "false"):
            result = self.invoke("Run locked", RESTORED=restored, OUTPUTS="/main/outputs")
            self.assertEqual(result.returncode == 0, restored == "true", result.stderr)
            for name in ("home", "tmp"):
                (self.scratch / name).rmdir()

    def test_lint_is_private_and_propagates_failure(self):
        binary = self.scratch / "tandoor/engine/target/release/python3"
        wrapper = """#!/bin/bash
set -eu
test -z "${GOOGLE_SERVICES_JSON-}${GH_TOKEN-}${GRADLE_USER_HOME-}"
test "$*" = "-B -m scripts.ci.tandoor_nightly_lint --engine $(dirname "$HOME")/tandoor/engine --sha %s --downloads $(dirname "$(dirname "$HOME")")/tandoor-store/files"
test "$TANDOOR_STRICT_IMPORT" = 1
test -d "$TMPDIR"
test ! -e androidApp/build
if [[ -e androidApp/google-services.json ]]; then
    echo "Nightly native lint failed during Greenlight import" >&2
    exit 17
fi
echo '{"warnings": 3}'
""" % self.env["GITHUB_SHA"]
        for expected in (0, 17):
            binary.parent.mkdir(parents=True)
            binary.write_text(wrapper)
            binary.chmod(0o700)
            if expected:
                self.services.write_text("synthetic")
            result = self.invoke("Run locked", GOOGLE_SERVICES_JSON="unused",
                                 GH_TOKEN="unused", GRADLE_USER_HOME="unused")
            self.assertEqual(result.returncode, expected)
            if expected:
                self.assertEqual(result.stderr.strip(), "Nightly native lint failed during Greenlight import")
                self.assertEqual(result.stdout, "")
            else:
                self.assertEqual(result.stdout.strip(), '{"warnings": 3}')
                self.assertEqual(result.stderr, "")
            self.assertEqual(self.invoke("Remove private").returncode, 0)
            self.assertFalse(self.services.exists())
            self.assertFalse(self.scratch.exists())

    def test_issue_distinguishes_lint_from_setup_failures(self):
        gh = self.root / "gh"
        gh.write_text('#!/bin/sh\necho "$*" >> calls\n')
        gh.chmod(0o700)
        for tandoor, expected in (("failure", "Tandoor lint failed"), ("skipped", "workflow failed"),
                                  ("", "workflow failed")):
            result = self.invoke("Report in an issue", TANDOOR=tandoor, RUN_URL="offline")
            self.assertEqual(result.returncode, 0, result.stderr)
            calls = self.app / "calls"
            self.assertIn("issue create --title Nightly Android lint: " + expected, calls.read_text())
            if tandoor == "failure":
                self.assertIn("`tandoor lint :androidApp --variant debug --locked`", (self.app / "body.md").read_text())
            calls.unlink()
