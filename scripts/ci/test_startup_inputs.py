"""Exercise the same git diff the cold-launch gate uses on a PR merge commit."""

from pathlib import Path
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
