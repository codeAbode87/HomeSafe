"""Offline checks for the Android CLI build and the token-free smoke gate."""
from contextlib import chdir
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from scripts.ci import tandoor_journeys as journeys


class Inputs(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.enterContext(chdir(temp.name))
        self.root = Path.cwd()
        self.enterContext(patch.dict(os.environ, dict(
            APKSIM_IMAGE=journeys.preview.APKSIM_IMAGE, ANDROID_HOME=str(self.root / "sdk"),
            TMPDIR=str(self.root), TANDOOR_STORE=str(self.root / "store"),
            GRADLE_USER_HOME=str(self.root / "gradle")), clear=True))
        self.apk = self.root / journeys.APK
        self.apk.parent.mkdir(parents=True)
        with ZipFile(self.apk, "w") as output:
            output.writestr("AndroidManifest.xml", "manifest")
            output.writestr("classes.dex", "dex")
        self.app = dict(ok=True, signed=True, apk=str(self.apk))
        jar = self.root / ".tandoor/main/fake-frigate/fake-frigate.jar"
        jar.parent.mkdir(parents=True)
        clip = Path("fake-frigate/src/main/resources/fake-frigate/two-seconds.mp4")
        clip.parent.mkdir(parents=True)
        clip.write_bytes(b"clip")
        with ZipFile(jar, "w") as output:
            output.writestr("com/meticulouscreations/homesafe/fakefrigate/MainKt.class", "main")
            output.writestr("fake-frigate/two-seconds.mp4", "clip")
        dep = self.root / "store/files/library.jar"
        dep.parent.mkdir(parents=True)
        dep.write_bytes(b"external")
        self.cp = [str(jar), str(dep)]
        self.helper = dict(ok=True, module=":fake-frigate", jar=str(jar), runtimeClasspath=self.cp)
        self.commands = self.enterContext(patch.object(subprocess, "run"))
        self.output = self.enterContext(patch.object(subprocess, "check_output"))
        self.launch = self.enterContext(patch.object(journeys.preview, "check_container"))
        self.result = self.root / "server.classpath"

    def run_build(self, app_id=journeys.APP_ID):
        self.output.side_effect = [json.dumps(self.app).encode(), json.dumps(self.helper).encode(),
                                   f"package: name='{app_id}' versionCode='1'".encode()]
        journeys.prepare()

    def test_locked_pair(self):
        self.run_build()
        self.assertEqual(self.result.read_text(), os.pathsep.join(self.cp))
        args = [call.args[0] for call in self.output.call_args_list]
        self.assertEqual(args[0], ["tandoor", "build", ":androidApp", "--variant", "debug",
                                   "--locked", "--once", "--json"])
        self.assertEqual(args[1], ["tandoor", "build", ":fake-frigate", "--runtime-classpath",
                                   "--locked", "--once", "--json"])
        self.assertEqual(self.commands.call_args.args[0][1:], ["verify", self.apk])
        self.launch.assert_called_once_with(self.apk, "journey", dict(os.environ), notifications=False)

    def test_reject_wrong_application(self):
        with self.assertRaises(ValueError):
            self.run_build(journeys.APP_ID + ".other")
        self.launch.assert_not_called()

    def test_reject_different_image(self):
        os.environ["APKSIM_IMAGE"] = "other"
        with self.assertRaises(ValueError):
            self.run_build()
        self.output.assert_not_called()

    def test_reject_unexpected_apk(self):
        wrong = self.apk.with_name("stale.apk")
        self.apk.rename(wrong)
        self.app["apk"] = str(wrong)
        with self.assertRaises(ValueError):
            self.run_build()
        self.launch.assert_not_called()

    def test_reject_unsigned(self):
        self.app["signed"] = False
        with self.assertRaises(ValueError):
            self.run_build()
        self.launch.assert_not_called()

    def test_reject_unverified_server(self):
        self.cp.reverse()
        with self.assertRaises(ValueError):
            self.run_build()
        self.launch.assert_not_called()

    def test_missing_first_frame_blocks_server(self):
        self.launch.side_effect = journeys.preview.Blocked("missing first frame")
        with self.assertRaises(journeys.preview.Blocked):
            self.run_build()
        self.assertFalse(self.result.exists())

    def test_unchanged_model_required(self):
        self.commands.side_effect = subprocess.CalledProcessError(1, "git")
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_build()
        self.launch.assert_not_called()


class Workflow(unittest.TestCase):
    def test_token_free_smoke_and_apk_only_mount(self):
        path = Path(__file__).resolve().parents[2] / ".github/workflows/android-cli-journeys.yml"
        workflow = path.read_text()
        smoke, agent = workflow.split("      - name: Check for an agent token")
        self.assertIn("      - scripts/ci/tandoor_journeys.py", smoke)
        self.assertIn("      - scripts/ci/test_tandoor_journeys.py", smoke)
        self.assertIn("if: steps.scope.outputs.smoke_only != 'true'", agent)
        self.assertIn("APKSIM_IMAGE: " + journeys.preview.APKSIM_IMAGE, smoke)
        self.assertNotIn("secrets.", smoke)
        self.assertNotIn("gradlew", workflow)
        self.assertIn("TANDOOR_STRICT_IMPORT=1", smoke)
        self.assertIn("python3 -B -m scripts.ci.tandoor_journeys", smoke)
        self.assertIn("http://localhost:8971/api/version", smoke)
        self.assertIn('kill -0 "$server"', smoke)
        self.assertEqual(agent.count("secrets.CLAUDE_CODE_OAUTH_TOKEN"), 2)
        self.assertIn(f'apk="$PWD/{journeys.APK}"', agent)
        self.assertIn("-v $apk:/work/androidApp-debug.apk:ro", agent)
        self.assertIn("path: app/build/journeys/**", agent)
