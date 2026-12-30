"""Exercise Tandoor selection and the actual required CI status gate."""
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import textwrap
import unittest

from scripts.ci.tandoor_checks import checks


class TandoorSelection(unittest.TestCase):
    def test_affected_paths(self):
        for name in ("features/a/tandoor.xdl",
                     "a/build.gradle.kts", "settings.gradle", "gradle.properties", "app/gradle.lockfile",
                     "gradle/gradle-daemon-jvm.properties", "gradle/wrapper/gradle-wrapper.jar",
                     "gradle/wrapper/gradle-wrapper.properties", "gradlew", "gradlew.bat",
                     "buildSrc/src/main/kotlin/Plugins.kt", ".github/workflows/tandoor-native.yml"):
            with self.subTest(name=name):
                self.assertEqual(checks([name]), (True, False, True))
        for name in ("androidApp/lint-baseline.xml", "greenlight.toml",
                     "config/greenlight/baseline.txt", "config/greenlight/compose.yml",
                     "scripts/ci/test_tandoor_hosts.py", ".github/workflows/build-runner.yml",
                     ".github/workflows/tandoor-nightly.yml",
                     "scripts/ci/tandoor_nightly_parity.py", "scripts/ci/test_tandoor_nightly_parity.py",
                     "scripts/ci/test_tandoor_nightly_workflow.py", "scripts/ci/test_tandoor_nightly_report.py",
                     ".github/workflows/device-tests-nightly.yml",
                     "scripts/ci/apksim-device-tests.py"):
            with self.subTest(name=name):
                self.assertEqual(checks([name]), (True, False, False))
        self.assertEqual(checks(["androidApp/src/preview/res/values/strings.xml"]), (False, True, False))
        self.assertEqual(checks(["androidApp/proguard-rules.pro"]), (False, True, False))
        self.assertEqual(checks([".github/workflows/tandoor-preview.yml"]), (False, True, False))
        self.assertEqual(checks(["docs/tandoor-android.md"]), (False, False, False))
        for name in ("androidApp/build.gradle.kts", "gradle/libs.versions.toml", "scripts/ci/test_tandoor_checks.py",
                     "tandoor.lock", "tandoor.xdl", "androidApp/tandoor.xdl",
                     ".github/workflows/ci.yml", "scripts/ci/tandoor_checks.py"):
            self.assertEqual(checks([name]), (True, True, True))
        self.assertEqual(checks(["scripts/ci/preview_notifications.py"]), (False, True, False))
        self.assertEqual(checks(["androidApp/release-manifest.txt"]), (False, True, False))
        for name in ("androidApp/src/main/AndroidManifest.xml", "features/home/src/androidMain/AndroidManifest.xml"):
            self.assertEqual(checks([name]), (True, True, False))
        self.assertEqual(checks(["scripts/ci/test_tandoor_preview.py"]), (True, True, False))
        self.assertEqual(checks(["scripts/ci/tandoor_preview.py"]), (True, True, False))

    def test_module_build_logic_excludes_source_packages(self):
        for path in ("features/home/build-logic/src/main/kotlin/Android.kt",
                     "shared/buildSrc/src/main/groovy/Rules.groovy",
                     "app/gradle/dependencies.toml", "features/atlas/plugins/src/Main.java",
                     "core-data/build-plugin/src/Plugin.kt"):
            with self.subTest(path=path):
                self.assertEqual(checks([path]), (True, False, True))
        for path in ("shared/src/commonMain/kotlin/example/plugins/Plugin.kt",
                     "features/home/src/androidMain/kotlin/example/gradle/Config.kt"):
            with self.subTest(path=path):
                self.assertEqual(checks([path]), (True, False, False))

    def test_native_inputs_without_gradle_comparison(self):
        for path in ("androidApp/src/debug/res/values/strings.xml",
                     "androidApp/src/main/assets/data.bin", "androidApp/src/androidTest/kotlin/Login.kt",
                     "baselineprofile/src/main/kotlin/Profile.kt", "features/home/src/uiTest/kotlin/Home.kt",
                     "app/src/integrationTest/kotlin/Login.kt", "shared/src/androidDeviceTest/AndroidManifest.xml",
                     "shared/src/androidHostTest/kotlin/Host.kt", "shared/src/androidMain/res/drawable/icon.xml",
                     "core-model/src/commonTest/kotlin/Model.kt", "testing/src/commonMain/kotlin/Fixture.kt",
                     "resources/src/commonMain/composeResources/values/strings.xml",
                     "fake-frigate/src/main/resources/frame.jpg", "fake-frigate/src/test/kotlin/Server.kt",
                     "database/schemas/example.Database/1.json", "compose_stability_config.conf",
                     "androidApp/debug-signing.ks", "new/module/src/intermediateMain/kotlin/Shared.kt"):
            with self.subTest(path=path):
                self.assertEqual(checks([path]), (True, False, False))

    def test_isolated_inputs(self):
        for path in ("desktopApp/src/main/kotlin/App.kt", "iosApp/src/main/App.swift",
                     "shared/src/iosMain/kotlin/Phone.kt", "shared/src/iosTest/kotlin/Test.kt",
                     "app/src/desktopTest/kotlin/Login.kt", "kit/src/skiaMain/kotlin/Icon.kt",
                     "features/home/src/desktopMain/kotlin/Home.kt", "tools/nines/src/main/kotlin/Tool.kt",
                     "androidApp/src/journeysTest/login.journey.xml", "androidApp/src/screenshotTest/kotlin/Ui.kt",
                     "androidApp/src/release/generated/baselineProfiles/baseline-prof.txt"):
            with self.subTest(path=path):
                self.assertEqual(checks([path]), (False, False, False))

    def test_renames_on_a_two_commit_checkout(self):
        for old, new, expected in (
            ("androidApp/src/preview/old.xml", "elsewhere.xml", ["native=false", "preview=true"]),
            ("shared/src/commonMain/kotlin/A.kt", "shared/src/iosMain/kotlin/A.kt", ["native=true", "preview=false"]),
            ("elsewhere.xml", "androidApp/src/main/res/xml/new.xml", ["native=true", "preview=false"]),
        ):
            with self.subTest(old=old, new=new):
                self.assert_rename(old, new, expected)

    def assert_rename(self, source, destination, expected):
        selector = Path(__file__).with_name("tandoor_checks.py").resolve()
        with TemporaryDirectory() as folder:
            root = Path(folder)

            def git(*args):
                subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                                "-c", "commit.gpgSign=false", *args], cwd=root, check=True, capture_output=True)

            git("init", "-q")
            old = root / source
            old.parent.mkdir(parents=True, exist_ok=True)
            old.write_text("preview")
            git("add", ".")
            git("commit", "-qm", "base")
            (root / destination).parent.mkdir(parents=True, exist_ok=True)
            git("mv", str(old), destination)
            git("commit", "-qm", "move")
            git("clone", "-q", "--depth=2", root.as_uri(), "checkout")
            result = subprocess.check_output(["python3", "-I", "-B", str(selector)],
                                             cwd=root / "checkout", text=True,
                                             env=dict(os.environ, GITHUB_EVENT_NAME="pull_request"))
            self.assertEqual(result.splitlines(), expected + ["model=false"])

    def test_dispatched_branch_compares_every_commit_with_main(self):
        selector = Path(__file__).with_name("tandoor_checks.py").resolve()
        with TemporaryDirectory() as folder:
            root = Path(folder)

            def git(*args):
                subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                                "-c", "commit.gpgSign=false", *args], cwd=root, check=True, capture_output=True)

            def commit(name):
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text(name)
                git("add", ".")
                git("commit", "-qm", name)

            def select():
                git("clone", "-q", "--branch=update", root.as_uri(), "checkout")
                result = subprocess.run(["python3", "-I", "-B", str(selector)], cwd=root / "checkout", text=True,
                                        capture_output=True, env=dict(os.environ, GITHUB_EVENT_NAME="workflow_dispatch"))
                shutil.rmtree(root / "checkout")
                return result

            git("init", "-q", "--initial-branch=main")
            commit("README.md")
            git("switch", "-qc", "update")
            commit("features/a/tandoor.xdl")
            commit("shared/Repair.kt")
            # What main gained since the branch left it is not the branch's change.
            git("switch", "-q", "main")
            commit("androidApp/src/preview/new.xml")
            git("switch", "-q", "update")
            self.assertEqual(select().stdout.splitlines(), ["native=true", "preview=false", "model=true"])
            # No base to compare with must fail the job, not select nothing.
            git("branch", "-qm", "main", "elsewhere")
            result = select()
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "")

    def test_model_step_checks_every_variant_of_the_committed_checkout(self):
        root = Path(__file__).resolve().parents[2]
        ci = (root / ".github/workflows/ci.yml").read_text()
        self.assertIn("model: ${{ steps.tandoor.outputs.model }}", ci)
        self.assertIn("check-model: ${{ needs.already-tested.outputs.model == 'true' }}", ci)
        native = (root / ".github/workflows/tandoor-native.yml").read_text()
        step = native.split("      - name: Compare the tracked model with Gradle\n", 1)[1]
        self.assertTrue(step.startswith("        if: inputs.check-model\n"))
        self.assertIn('scripts/ci/tandoor_model.sh "$GITHUB_WORKSPACE/tandoor/engine/target/release/tandoor" "$GITHUB_SHA" ', step)
        with TemporaryDirectory() as folder:
            temp = Path(folder).resolve()
            app = temp / "app"
            (app / "androidApp").mkdir(parents=True)
            for name in ("tandoor.lock", "tandoor.xdl", "androidApp/tandoor.xdl"):
                (app / name).write_text("committed")
            subprocess.run(["git", "init", "-q", str(app)], check=True)
            subprocess.run(["git", "add", "."], cwd=app, check=True)
            subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                            "-c", "commit.gpgSign=false", "commit", "-qm", "base"], cwd=app, check=True)
            sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=app, text=True).strip()
            (app / "tandoor.lock").write_text("dirty")
            tool = temp / "tandoor"
            env = dict(os.environ, ANDROID_HOME="/sdk", JAVA_HOME="/jdk", TANDOOR_STORE="cached",
                       GH_TOKEN="sentinel", GRADLE_USER_HOME="cached", ANDROID_KEYSTORE_FILE="private")
            for number, (command, failed) in enumerate((("true", ""), ('test "$5" != preview', " preview"),
                                                        ("exit 3", " debug preview benchmarkRelease nonMinifiedRelease release"),
                                                        ("echo drift > tandoor.lock", None))):
                scratch = temp / f"scratch{number}"
                tool.write_text(f"""#!/bin/bash
set -eu
echo "$5" >> "{temp}/ran{number}"
test "${{*:1:4}}" = 'check --gradle --android-only --variant'
test "$TANDOOR_STRICT_IMPORT$ORG_GRADLE_PROJECT_previewType" = 1true
test -z "${{GH_TOKEN-}}${{TANDOOR_STORE-}}"
test "$GRADLE_USER_HOME:$HOME" = "{scratch}/gradle:{scratch}/home"
if [ "$5" = release ]; then
  test "$ANDROID_KEYSTORE_FILE" = "$PWD/androidApp/debug-signing.ks"
  test -f androidApp/google-services.json
else
  test -z "${{ANDROID_KEYSTORE_FILE-}}"
  test ! -e androidApp/google-services.json
fi
""" + command + "\n")
                tool.chmod(0o755)
                result = subprocess.run([root / "scripts/ci/tandoor_model.sh", tool, sha, scratch],
                                        cwd=app, env=env, capture_output=True, text=True, timeout=15)
                self.assertEqual((temp / f"ran{number}").read_text().split(),
                                 ["debug", "preview", "benchmarkRelease", "nonMinifiedRelease", "release"])
                self.assertEqual(result.returncode, int(failed != ""), result.stderr)
                if failed:
                    self.assertIn(f"differs from Gradle for:{failed}\n", result.stderr)
                self.assertEqual((app / "tandoor.lock").read_text(), "dirty")

    def gate(self, native_result="success", preview_result="success", ref="refs/pull/1/merge",
             *, event=None, skip="false", **outputs):
        ci = (Path(__file__).resolve().parents[2] / ".github/workflows/ci.yml").read_text()
        gate = ci.split("      - name: Fail unless every job succeeded", 1)[1]
        script = textwrap.dedent(gate.split("        run: |\n", 1)[1].split("      # What already-tested", 1)[0])
        event = event or ("pull_request" if ref.startswith("refs/pull/") else "workflow_dispatch")
        needs = {
            "already-tested": {"result": "success", "outputs": dict(outputs, skip=skip)},
            "journey-audit": {"result": "success"},
            "tandoor-native": {"result": native_result, "outputs": {"device-full": "a" * 40}},
            "tandoor-preview": {"result": preview_result},
            "ios-watch": {"result": "success", "outputs": {"result": "passed"}},
            "ios-hosted": {"result": "skipped"},
        }
        if native_result is None:
            del needs["tandoor-native"]
        return subprocess.run(["bash", "-e", "-c", script], capture_output=True,
                              env=dict(os.environ, NEEDS=json.dumps(needs), GITHUB_REF=ref, GITHUB_SHA="a" * 40,
                                       GITHUB_EVENT_NAME=event)).returncode

    def test_gate(self):
        selected = {"native": "true", "preview": "true", "model": "true"}
        # A pull request, and a run the automation starts on its branch.
        for ref in ("refs/pull/1/merge", "refs/heads/dependabot/gradle/app"):
            with self.subTest(ref=ref):
                self.assertEqual(self.gate(ref=ref, **selected), 0)
                for result in ("skipped", "failure", "cancelled"):
                    self.assertNotEqual(self.gate(result, "success", ref=ref, **selected), 0)
                    self.assertNotEqual(self.gate("success", result, ref=ref, **selected), 0)
                skipped = dict(ref=ref, native="false", preview="false")
                self.assertEqual(self.gate("skipped", "skipped", model="false", **skipped), 0)
                self.assertNotEqual(self.gate("skipped", "skipped", model="true", **skipped), 0)
                self.assertNotEqual(self.gate("skipped", "skipped", **skipped), 0)
                # The selector never ran or said nothing.
                self.assertNotEqual(self.gate("skipped", "skipped", ref=ref), 0)
        self.assertEqual(self.gate("success", "skipped", ref="refs/heads/main"), 0)
        self.assertEqual(self.gate("skipped", "skipped", ref="refs/heads/main", skip="true"), 0)
        self.assertNotEqual(self.gate("skipped", "skipped", ref="refs/heads/main"), 0)
        self.assertNotEqual(self.gate("failure", "skipped", ref="refs/heads/main"), 0)

    def test_selector_runs_wherever_the_gate_needs_it(self):
        ci = (Path(__file__).resolve().parents[2] / ".github/workflows/ci.yml").read_text()
        job = ci.split("\n  already-tested:\n", 1)[1].split("\n  journey-audit:\n", 1)[0]
        steps = [step for step in job.split("\n      - ") if "scripts/ci/tandoor_checks.py" in step or "fetch-depth" in step]
        self.assertEqual(len(steps), 2)
        for step in steps:
            self.assertIn("if: github.ref != 'refs/heads/main'\n", step)
        gate = ci.split("\n  ci-green:\n", 1)[1].split("    steps:\n", 1)[0]
        # A skipped required check counts as passed, so the gate itself must always run.
        self.assertIn("\n    if: always()\n", gate)
        for job in ("already-tested", "journey-audit", "tandoor-native", "tandoor-preview"):
            self.assertIn(job, gate.split("needs: [", 1)[1].split("]", 1)[0].split(", "))
