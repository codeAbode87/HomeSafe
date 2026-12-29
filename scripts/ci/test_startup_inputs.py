"""Exercise the same git diff the cold-launch gate uses on a PR merge commit."""

from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).with_name("startup-inputs.py").resolve()


class StartupInputsTest(unittest.TestCase):
    def setUp(self):
        repo = tempfile.TemporaryDirectory()
        self.addCleanup(repo.cleanup)
        self.root = Path(repo.name)
        self.git("init", "-q")
        self.commit("app/src/Main.kt")

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.root, check=True)

    def commit(self, *paths):
        for name in paths:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("test\n")
        self.git("add", "-A")
        self.git("-c", "user.name=CI", "-c", "user.email=ci@example.org", "commit", "-qm", "test")

    def decision(self, base="HEAD^"):
        return subprocess.check_output(
            [sys.executable, SCRIPT, base], cwd=self.root, text=True, stderr=subprocess.PIPE,
        ).strip()

    def test_smoke_only_for_journey_and_harness_inputs(self):
        def smoke(base="HEAD^"):
            return subprocess.check_output(
                [sys.executable, SCRIPT, "--smoke", base], cwd=self.root, text=True, stderr=subprocess.PIPE,
            ).strip()

        self.commit("journeys/README.md", "app/src/Main.kt", "scripts/ci/startup-perf.py",
                    "fake-frigate/src/test/ServerTest.kt", "scripts/ci/apksim-device-tests.py")
        self.assertEqual("false", smoke())
        for path in ("journeys/nines.yaml", "journeys/shell.yaml", "scripts/journeys.sh", "scripts/ci/apksim",
                     "scripts/ci/startup-ffmpeg.sh", "scripts/ci/test_tandoor_startup_ffmpeg.py",
                     "scripts/ci/nines-bin/nines", "tools/nines/src/nines/runner.py", "scripts/ci/startup-build.sh",
                     "fake-frigate/src/main/Server.kt", "scripts/ci/startup-inputs.py",
                     ".github/workflows/ci.yml", "scripts/ci/tandoor_startup.py",
                     "scripts/ci/tandoor_startup_server.py", "scripts/ci/tandoor_benchmark_server.py",
                     "scripts/ci/test_tandoor_startup_server.py", "scripts/ci/tandoor_startup_overlay.py",
                     "scripts/ci/regenerate_startup_model.py", "scripts/ci/test_tandoor_startup_regeneration.py",
                     "ci/benchmarkRelease/tandoor.lock.snapshot", "ci/benchmarkRelease/manifest.json",
                     "ci/benchmarkRelease/androidApp/tandoor.xdl.snapshot", "shared/tandoor.xdl", "tandoor.lock",
                     "buildSrc/src/main/Plugin.kt", "build-logic/settings.gradle.kts", "gradle.properties",
                     "gradle/wrapper/gradle-wrapper.jar", "androidApp/src/main/AndroidManifest.xml",
                     "gradle/libs.versions.toml", "androidApp/build.gradle.kts", "compose_stability_config.conf",
                     "scripts/ci/tandoor_startup_model.py", "scripts/ci/tandoor_startup_snapshot.py",
                     "scripts/ci/test_tandoor_startup_model.py", "scripts/ci/test_tandoor_startup_snapshot.py",
                     "scripts/ci/qualify_startup_model.py", "scripts/ci/test_tandoor_startup_qualification.py",
                     "scripts/ci/test_tandoor_startup.py", "scripts/ci/test_tandoor_startup_workflow.py"):
            with self.subTest(path=path):
                self.commit(path)
                self.assertEqual("true", self.decision())
                self.assertEqual("true", smoke())
        (self.root / "journeys/nines.yaml").unlink()
        self.commit("docs/notes.md")
        self.assertEqual("true", smoke())
        self.assertEqual("true", smoke("missing"))

    def test_docs_and_relay_only(self):
        self.commit("README.md", "docs/build.md", "relay/relay.py")
        self.assertEqual("false", self.decision())

    def test_apksim_and_other_test_suites_do_not_require_a_launch_comparison(self):
        self.commit("app/src/integrationTest/kotlin/Journey.kt", "features/home/src/uiTest/Screen.kt",
                    "androidApp/src/androidTest/AppTest.kt", "app/src/androidDeviceTest/ClipJourneyTest.kt",
                    "core-data/src/commonTest/RepositoryTest.kt", "fake-frigate/src/test/ServerTest.kt",
                    "shared/src/androidHostTest/GlyphTest.kt", "androidApp/src/journeysTest/login.md")
        self.assertEqual("false", self.decision())

    def test_non_android_sources(self):
        self.commit("shared/src/iosMain/Bridge.kt", "iosApp/iosApp/App.swift",
                    "features/home/src/desktopMain/Player.kt", "desktopApp/src/main/App.kt")
        self.assertEqual("false", self.decision())

    def test_production_changes_still_run_even_alongside_tests(self):
        for i, path in enumerate(("app/src/commonMain/Test.kt", "shared/src/skiaMain/Shader.kt",
                                  "app/src/androidMain/assets/src/commonTest/file", "fake-frigate/src/main/Server.kt",
                                  "androidApp/build.gradle.kts", "scripts/ci/startup-perf.py",
                                  "features/home/src/unknown/File.kt", "app/src/commonTestFixtures/Inputs.kt")):
            with self.subTest(path=path):
                self.commit(path, f"app/src/commonTest/Test{i}.kt")
                self.assertEqual("true", self.decision())

    def test_mixed_and_unusual_paths(self):
        self.commit("docs/readme.md", "core-data/src/file\nname.kt")
        self.assertEqual("true", self.decision())

    def test_rename_out_of_app(self):
        (self.root / "app/src/Main.kt").unlink()
        self.commit("docs/Main.kt")
        self.assertEqual("true", self.decision())

    def test_unknown_or_empty_diff(self):
        self.assertEqual("true", self.decision("missing"))
        self.assertEqual("true", self.decision("HEAD"))

    def apk(self, rev="HEAD"):
        return subprocess.check_output(
            [sys.executable, SCRIPT, "--apk", rev], cwd=self.root, text=True, stderr=subprocess.PIPE,
        ).strip()

    def test_a_push_that_leaves_the_apk_alone_reuses_it(self):
        before = self.apk()
        self.commit("docs/build.md", "relay/relay.py", ".github/workflows/tandoor-native.yml", ".claude/skills/apksim/SKILL.md",
                    "scripts/ci/startup-perf.py", "tools/nines/ci/pr.sh", "journeys/shell.yaml",
                    "fake-frigate/src/main/Server.kt", "app/src/integrationTest/Journey.kt")
        self.assertEqual(before, self.apk())
        # The launches are still compared: the harness changed.
        self.assertEqual("true", self.decision())

    def test_anything_that_can_reach_the_apk_builds_a_new_one(self):
        seen = {self.apk()}
        for path in ("app/src/commonMain/New.kt", "features/fitness/src/commonMain/ViewModel.kt",
                     "androidApp/src/release/generated/baselineProfiles/startup-prof.txt", "androidApp/proguard-rules.pro",
                     "resources/src/commonMain/composeResources/values/strings.xml", "gradle/libs.versions.toml",
                     "gradle.properties", "settings.gradle.kts", "app/build.gradle.kts", "fake-frigate/build.gradle.kts",
                     ".github/workflows/ci.yml", "features/home/src/unknown/File.kt", "app/scripts/File.kt",
                     "somewhere-new/File.kt", "core-data/src/file\nname.kt"):
            with self.subTest(path=path):
                self.commit(path, "docs/build.md")
                self.assertNotIn(self.apk(), seen)
                seen.add(self.apk())

    def test_edits_modes_renames_and_deletions_change_the_apk(self):
        main = self.root / "app/src/Main.kt"
        seen = {self.apk()}
        for change in (lambda: main.write_text("edited\n"), lambda: main.chmod(0o755),
                       lambda: main.rename(main.with_name("Renamed.kt")), lambda: main.with_name("Renamed.kt").unlink()):
            change()
            self.commit("docs/build.md")
            self.assertNotIn(self.apk(), seen)
            seen.add(self.apk())

    def test_the_same_files_are_the_same_apk_on_any_commit(self):
        before = self.apk()
        self.commit("app/src/New.kt")
        (self.root / "app/src/New.kt").unlink()
        self.commit("docs/build.md")
        self.assertEqual(before, self.apk())

    def test_every_kept_apk_is_stored_by_its_inputs_and_the_build_script(self):
        workflow = (SCRIPT.parents[2] / ".github/workflows/ci.yml").read_text()
        keys = re.findall(r"key: benchmark-apk-(.*)", workflow)
        script = "-${{ hashFiles('scripts/ci/startup-build.sh') }}"
        self.assertEqual([f"${{{{ env.{side} }}}}{script}" for side in ("HEAD_APK", "BASE_APK", "HEAD_APK")], keys)

    def test_an_unreadable_revision_has_no_apk(self):
        with self.assertRaises(subprocess.CalledProcessError):
            self.apk("missing")
