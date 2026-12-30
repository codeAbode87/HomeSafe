"""Exercise CI's native Android delivery steps without downloading tools or building apps."""
import base64
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from textwrap import dedent
import unittest

from scripts.ci.tandoor_stability import MODULES


WORKFLOW = (Path(__file__).resolve().parents[2] / ".github/workflows/ci.yml").read_text()


def job(name):
    return re.split(r"^  [\w-]+:", WORKFLOW.split(f"\n  {name}:\n", 1)[1], maxsplit=1, flags=re.M)[0]


def step(name):
    return re.split(r"^      - ", job("gradle").split(f"      - name: {name}\n", 1)[1], maxsplit=1, flags=re.M)[0]


def script(name):
    body = step(name).split("        run: ", 1)[1]
    if body.startswith("|\n"):
        return dedent(body[2:].split("\n      #", 1)[0])
    return body.splitlines()[0]


class DebugGate(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve() / "workspace with spaces"
        self.app = self.root / "app"
        self.temp = self.root / "temp"
        self.outputs = self.root / "outputs"
        self.delivery = self.temp / "stability-output"
        self.config = self.temp / "debug-services/androidApp/google-services.json"
        self.app.mkdir(parents=True)
        (self.app / "scripts").symlink_to(Path(__file__).resolve().parents[1], target_is_directory=True)
        self.temp.mkdir()
        self.env = dict(PATH=os.environ["PATH"], RUNNER_TEMP=str(self.temp), GITHUB_WORKSPACE=str(self.root),
                        GITHUB_SHA="a" * 40, GITHUB_OUTPUT=str(self.outputs), JAVA_HOME="jdk", ANDROID_HOME="sdk")
        self.synthetic = b'{"fixture":"private-content"}'
        self.encoded = base64.b64encode(self.synthetic).decode()

    def shell(self, name, success=True, **extra):
        self.outputs.unlink(missing_ok=True)
        result = subprocess.run(["bash", "-eo", "pipefail", "-c", script(name)], cwd=self.app,
                                env=dict(self.env, **extra), capture_output=True, timeout=15)
        self.last_stdout = result.stdout
        self.assertNotIn(b"private-content", result.stdout + result.stderr)
        self.assertNotIn(self.encoded.encode(), result.stdout + result.stderr)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        return set(self.outputs.read_text().splitlines()) if self.outputs.exists() else set()

    def test_existing_merge_and_play_gates_still_require_debug_success(self):
        required = job("ci-green")
        self.assertIn("needs: [already-tested, tandoor-native, tandoor-preview, gradle, greenlight, "
                      "relay, journey-audit, startup-perf, ios-runner, ios-watch, ios-hosted]", required)
        self.assertIn('del(."tandoor-native", ."tandoor-preview") | to_entries', required)
        self.assertIn('.value.result != "success"', required)
        self.assertNotRegex(required, r'not_run=.*gradle')
        publish = job("publish-internal")
        self.assertIn("needs: [already-tested, gradle, tandoor-native, greenlight, relay, journey-audit, startup-perf]", publish)
        self.assertIn("""    if: >-
      !cancelled()
      && (github.event_name == 'push' || github.event_name == 'workflow_dispatch') && github.ref == 'refs/heads/main'
      && needs.gradle.result == 'success' && needs.journey-audit.result == 'success'
      && (needs.tandoor-native.result == 'success'
      || (needs.tandoor-native.result == 'skipped' && needs.already-tested.outputs.skip == 'true'))
      && needs.greenlight.result == 'success'
      && needs.relay.result == 'success' && needs.startup-perf.result == 'success'
""", publish)
        self.assertIn("environment: play-internal", publish)
        self.assertNotIn("play-internal", job("gradle"))

    def test_pinned_checkout_and_native_checks(self):
        gate = job("gradle")
        self.assertIn("name: Android build and stability gate", gate)
        self.assertEqual(len(re.findall(r"uses: actions/checkout@[0-9a-f]{40}\b", gate)), 2)
        self.assertEqual(gate.count("persist-credentials: false"), 2)
        self.assertIn("repository: aglose/tandoor", gate)
        self.assertRegex(gate, r"ENGINE_SHA: [a-f0-9]{40}\b")
        self.assertIn("ref: ${{ github.sha }}", gate)
        self.assertIn("ref: ${{ env.ENGINE_SHA }}", gate)
        self.assertIn('test "$(git rev-parse HEAD)" = "$GITHUB_SHA"', gate)
        self.assertIn('test "$(git -C ../tandoor rev-parse HEAD)" = "$ENGINE_SHA"', gate)
        self.assertIn("scripts.ci.test_tandoor_debug_gate", gate)
        for forbidden in ("./gradlew", "gradle/actions", ":androidApp:assembleDebug", "continue-on-error",
                          "secrets.ANDROID_", "secrets.PLAY_", "actions/cache"):
            self.assertNotIn(forbidden, gate)

    def test_synthetic_input_and_cleanup(self):
        self.assertIn("always()", step("Remove private debug inputs"))
        for value in ("", self.encoded):
            self.shell("Prepare private debug inputs")
            self.shell("Decode trusted debug services", GOOGLE_SERVICES_JSON=value)
            if value:
                self.assertEqual(self.config.read_bytes(), self.synthetic)
                self.assertEqual(self.config.parent.stat().st_mode & 0o077, 0)
            else:
                self.assertFalse(self.config.exists())
            self.assertFalse((self.app / "androidApp/google-services.json").exists())
            self.shell("Remove private debug inputs")
            self.assertFalse((self.temp / "debug-services").exists())

    def test_bad_input_and_stale_output_fail(self):
        self.shell("Prepare private debug inputs")
        self.shell("Decode trusted debug services", success=False, GOOGLE_SERVICES_JSON="not%base64")
        self.shell("Remove private debug inputs")
        self.assertFalse((self.temp / "debug-services").exists())
        self.delivery.symlink_to(self.temp / "missing")
        self.shell("Prepare private debug inputs", success=False)

    def test_isolated_builder_propagates_failure(self):
        tools = self.root / "tandoor/engine/target/release"
        tools.mkdir(parents=True)
        python = tools / "python3"
        python.write_text("""#!/bin/bash
set -eu
test -z "${GOOGLE_SERVICES_JSON-}${PRIVATE_ENV-}"
test "$1" = -B
test "$2" = -m
test "$3" = scripts.ci.tandoor_stability_native
printf '%s\\n' "$@" > "$HOME/args"
echo private-content >&2
if test -e "$HOME/fail"; then exit 1; fi
""")
        python.chmod(0o700)
        git = tools / "git"
        git.write_text("#!/bin/bash\ntest \"$1\" = diff\n")
        git.chmod(0o700)
        for name, body in (("date", 'if [[ -e "$RUNNER_TEMP/started" ]]; then echo 170; else touch "$RUNNER_TEMP/started"; echo 100; fi'),
                           ("stat", 'test "$1 $2 $3" = "-c %Z --" && test "$4" = "$RUNNER_TEMP/stability-output/androidApp-debug.apk" && echo 140')):
            tool = tools / name
            tool.write_text("#!/bin/bash\n" + body + "\n")
            tool.chmod(0o700)
        self.env["PATH"] = str(tools) + os.pathsep + self.env["PATH"]
        home = self.temp / "home"
        home.mkdir()
        for success in (True, False):
            if not success:
                (home / "fail").touch()
            self.shell("Build locked debug and check Compose stability", success=success,
                       PRIVATE_ENV="private-content", GOOGLE_SERVICES_JSON=self.encoded)
            if success:
                self.assertIn(b"verified debug APK export: 40 s", self.last_stdout)
                self.assertIn(b"stability analysis and cleanup: 30 s", self.last_stdout)
            else:
                self.assertNotIn(b"Time through", self.last_stdout)
            args = (home / "args").read_text().splitlines()
            self.assertEqual(len(args), 11)
            self.assertEqual(dict(zip(args[3::2], args[4::2])), {
                "--sha": self.env["GITHUB_SHA"], "--jars": str(self.temp / "jars"),
                "--services-root": str(self.temp / "debug-services"), "--output": str(self.delivery),
            })

    def test_comparator_failure_preserves_only_verified_artifacts(self):
        self.delivery.mkdir()
        apk = self.delivery / "androidApp-debug.apk"
        apk.write_bytes(b"private-content")
        self.shell("Check verified exports", success=False, DELIVERY_OUTCOME="success")
        self.assertEqual(self.shell("Check verified exports", DELIVERY_OUTCOME="failure"), {"apk=true"})
        for module in MODULES:
            path = self.delivery / "reports" / module / "stability-info.json"
            path.parent.mkdir(parents=True)
            path.write_text("private-content")
        for outcome in ("success", "failure"):
            self.assertEqual(self.shell("Check verified exports", DELIVERY_OUTCOME=outcome),
                             {"apk=true", "reports=true"})
        path.unlink()
        self.shell("Check verified exports", success=False, DELIVERY_OUTCOME="failure")
        path.write_text("private-content")
        (self.delivery / "private.log").touch()
        self.shell("Check verified exports", success=False, DELIVERY_OUTCOME="failure")
        (self.delivery / "private.log").unlink()
        (self.root / "alias").hardlink_to(apk)
        self.shell("Check verified exports", success=False, DELIVERY_OUTCOME="success")

    def test_trusted_input_is_scoped_to_decode_step(self):
        decode = step("Decode trusted debug services")
        gate = job("gradle")
        self.assertEqual(gate.count("secrets."), 1)
        self.assertIn("GOOGLE_SERVICES_JSON: ${{ secrets.GOOGLE_SERVICES_JSON }}", decode)
        condition = decode.split("if: >-", 1)[1].split("env:", 1)[0]
        self.assertEqual(" ".join(condition.split()), (
            "!startsWith(github.ref, 'refs/heads/dependabot/') && "
            "!startsWith(github.head_ref, 'dependabot/') && "
            "github.actor != 'dependabot[bot]' && "
            "(github.event_name != 'pull_request' || "
            "(github.event.pull_request.head.repo.full_name == github.repository && "
            "github.event.pull_request.user.login != 'dependabot[bot]'))"
        ))
        self.assertIn("umask 077", decode)
        self.assertIn("set -o noclobber", decode)
        self.assertNotIn("set -x", decode)
        self.assertLess(gate.index("Decode trusted debug services"), gate.index("Build locked debug"))
        self.assertLess(gate.index("Build locked debug"), gate.index("Remove private debug inputs"))
        self.assertLess(gate.index("Remove private debug inputs"), gate.index("Check verified exports"))

    def test_upload_contract_does_not_require_comparator_success(self):
        exports = step("Check verified exports")
        self.assertIn("!cancelled() && (steps.delivery.outcome == 'success' || steps.delivery.outcome == 'failure')",
                      exports)
        self.assertIn("DELIVERY_OUTCOME: ${{ steps.delivery.outcome }}", exports)
        uploads = job("gradle").split("      - uses: actions/upload-artifact@")[1:]
        self.assertEqual(len(uploads), 2)
        for block, (kind, name, path, days) in zip(uploads, (
            ("apk", "homesafe-debug-apk", "androidApp-debug.apk", 14),
            ("reports", "android-reports", "reports/**/stability-info.json", 7),
        )):
            self.assertIn("if: ${{ !cancelled() && steps.exports.outcome == 'success' && "
                          "steps.exports.outputs." + kind + " == 'true' }}", block)
            self.assertIn("name: " + name + "\n", block)
            self.assertIn("path: ${{ runner.temp }}/stability-output/" + path + "\n", block)
            self.assertIn("if-no-files-found: error", block)
            self.assertIn("retention-days: " + str(days), block)
