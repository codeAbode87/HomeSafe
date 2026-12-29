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
        for name in ("tandoor.lock", "tandoor.xdl", "features/a/tandoor.xdl",
                     "a/build.gradle.kts", "settings.gradle", "gradle.properties", "app/gradle.lockfile",
                     "gradle/gradle-daemon-jvm.properties", "gradle/wrapper/gradle-wrapper.jar",
                     "gradle/wrapper/gradle-wrapper.properties", "gradlew", "gradlew.bat",
                     "buildSrc/src/main/kotlin/Plugins.kt", ".github/workflows/tandoor-native.yml"):
            with self.subTest(name=name):
                self.assertEqual(checks([name]), (True, False, True))
        for name in ("androidApp/lint-baseline.xml", "greenlight.toml",
                     "config/greenlight/baseline.txt", "config/greenlight/compose.yml",
                     "scripts/ci/test_tandoor_hosts.py", ".github/workflows/build-runner.yml",
                     ".github/workflows/tandoor-nightly.yml", "scripts/ci/test_nightly_reference.py",
                     "scripts/ci/tandoor_nightly_parity.py", "scripts/ci/test_tandoor_nightly_parity.py",
                     "scripts/ci/test_tandoor_nightly_workflow.py", "scripts/ci/test_tandoor_nightly_report.py",
                     ".github/workflows/device-tests-nightly.yml",
                     "scripts/ci/apksim-device-tests.py", ".github/workflows/apksim.yml"):
            with self.subTest(name=name):
                self.assertEqual(checks([name]), (True, False, False))
        self.assertEqual(checks(["androidApp/src/preview/res/values/strings.xml"]), (False, True, False))
        self.assertEqual(checks(["androidApp/proguard-rules.pro"]), (False, True, False))
        self.assertEqual(checks([".github/workflows/tandoor-preview.yml"]), (False, True, False))
        self.assertEqual(checks(["docs/tandoor-android.md"]), (False, False, False))
        for name in ("androidApp/build.gradle.kts", "gradle/libs.versions.toml", "scripts/ci/test_tandoor_checks.py",
                     ".github/workflows/ci.yml", "scripts/ci/tandoor_checks.py"):
            self.assertEqual(checks([name]), (True, True, True))
        self.assertEqual(checks(["scripts/ci/preview_notifications.py"]), (False, True, False))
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
        for path in ("androidApp/src/main/AndroidManifest.xml", "androidApp/src/debug/res/values/strings.xml",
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
            commit("tandoor.lock")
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

    def test_model_step_checks_only_the_committed_checkout(self):
        workflows = Path(__file__).resolve().parents[2] / ".github/workflows"
        ci = (workflows / "ci.yml").read_text()
        self.assertIn("model: ${{ steps.tandoor.outputs.model }}", ci)
        self.assertIn("check-model: ${{ needs.already-tested.outputs.model == 'true' }}", ci)
        native = (workflows / "tandoor-native.yml").read_text()
        step = native.split("      - name: Compare the committed debug model with Gradle\n", 1)[1]
        self.assertTrue(step.startswith("        if: inputs.check-model\n"))
        script = textwrap.dedent(step.split("        run: |\n", 1)[1].split("\n      - ", 1)[0])
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            app = root / "app"
            subprocess.run(["git", "init", "-q", str(app)], check=True)
            (app / "tandoor.lock").write_text("committed")
            subprocess.run(["git", "add", "."], cwd=app, check=True)
            subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                            "-c", "commit.gpgSign=false", "commit", "-qm", "base"], cwd=app, check=True)
            sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=app, text=True).strip()
            subprocess.run(["git", "checkout", "--detach", "-q", sha], cwd=app, check=True)
            (app / "tandoor.lock").write_text("dirty")
            tool = root / "tandoor/engine/target/release/tandoor"
            tool.parent.mkdir(parents=True)
            temp = root / "temp"
            temp.mkdir()
            env = dict(os.environ, GITHUB_SHA=sha, GITHUB_WORKSPACE=str(root), RUNNER_TEMP=str(temp),
                       RUNNER_OS="Linux", ANDROID_HOME="/sdk", JAVA_HOME="/jdk", TANDOOR_STORE="cached",
                       GH_TOKEN="sentinel", GRADLE_USER_HOME="cached")
            for command in ("true", "exit 3", "echo drift > tandoor.lock"):
                tool.write_text("""#!/bin/bash
set -eu
test "$*" = 'check --gradle --android-only --variant debug'
test "$TANDOOR_STRICT_IMPORT" = 1
test "$(cat tandoor.lock)" = committed
test -z "${GH_TOKEN-}${TANDOOR_STORE-}"
test "$GRADLE_USER_HOME" = "$(dirname "$PWD")/gradle"
test "$HOME" = "$(dirname "$PWD")/home"
""" + command + "\n")
                tool.chmod(0o755)
                result = subprocess.run(["bash", "-c", script], cwd=root, env=env, capture_output=True, timeout=15)
                self.assertEqual(result.returncode, {"true": 0, "exit 3": 3}.get(command, 1), result.stderr)
                self.assertEqual(list(temp.iterdir()), [])
                self.assertEqual((app / "tandoor.lock").read_text(), "dirty")

    def gate(self, native_result="success", preview_result="success", ref="refs/pull/1/merge",
             *, plan=None, unit_result="success", event=None, **outputs):
        ci = (Path(__file__).resolve().parents[2] / ".github/workflows/ci.yml").read_text()
        gate = ci.split("      - name: Fail unless every job succeeded", 1)[1]
        script = textwrap.dedent(gate.split("        run: |\n", 1)[1].split("      # What already-tested", 1)[0])
        event = event or ("pull_request" if ref.startswith("refs/pull/") else "workflow_dispatch")
        if plan is None:
            plan = "capture" if ref == "refs/heads/main" else "full"
        needs = {
            "unit-tests": {"result": unit_result, "outputs": {"plan": plan} if plan else {}},
            "already-tested": {"result": "success", "outputs": outputs},
            "android-ui": {"result": "success", "outputs": {}},
            "tandoor-native": {"result": native_result}, "tandoor-preview": {"result": preview_result},
            "ios-watch": {"result": "success", "outputs": {"result": "passed"}},
            "ios-hosted": {"result": "skipped"},
        }
        if native_result is None:
            del needs["tandoor-native"]
        return subprocess.run(["bash", "-e", "-c", script], capture_output=True,
                              env=dict(os.environ, NEEDS=json.dumps(needs), GITHUB_REF=ref,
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
        self.assertEqual(self.gate("skipped", "skipped", ref="refs/heads/main"), 0)
        self.assertNotEqual(self.gate("failure", "skipped", ref="refs/heads/main"), 0)

    def test_native_host_plan_requires_the_full_native_job(self):
        selected = dict(plan="native", native="true", model="false", preview="false", preview_result="skipped")
        self.assertEqual(self.gate(**selected), 0)
        for result in (None, "skipped", "failure", "cancelled"):
            with self.subTest(result=result):
                self.assertNotEqual(self.gate(native_result=result, **selected), 0)
                self.assertNotEqual(self.gate(unit_result=result, **selected), 0)
        # A skipped native job is normally valid when the selector returns
        # false. It must fail if the independent host plan relied on that job.
        for conflict in (dict(native="false", native_result="skipped"), dict(model="true"),
                         dict(native=""), dict(model=""), dict(plan=""), dict(plan="unknown"),
                         dict(ref="refs/heads/feature", event="workflow_dispatch"), dict(plan="capture")):
            with self.subTest(conflict=conflict):
                self.assertNotEqual(self.gate(**(selected | conflict)), 0)
        self.assertEqual(self.gate("skipped", "skipped", native="false", model="false", preview="false",
                                   plan="select"), 0)
        self.assertEqual(self.gate("skipped", "skipped", ref="refs/heads/main", event="push", plan="capture"), 0)

    def test_selector_runs_wherever_the_gate_needs_it(self):
        ci = (Path(__file__).resolve().parents[2] / ".github/workflows/ci.yml").read_text()
        job = ci.split("\n  already-tested:\n", 1)[1].split("\n  android-ui:\n", 1)[0]
        steps = [step for step in job.split("\n      - ") if "scripts/ci/tandoor_checks.py" in step or "fetch-depth" in step]
        self.assertEqual(len(steps), 2)
        for step in steps:
            self.assertIn("if: github.ref != 'refs/heads/main'\n", step)
        gate = ci.split("\n  ci-green:\n", 1)[1].split("    steps:\n", 1)[0]
        # A skipped required check counts as passed, so the gate itself must always run.
        self.assertIn("\n    if: always()\n", gate)
        for job in ("already-tested", "unit-tests", "tandoor-native", "tandoor-preview"):
            self.assertIn(job, gate.split("needs: [", 1)[1].split("]", 1)[0].split(", "))
