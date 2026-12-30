"""Offline checks for the Android CLI build and the token-free smoke gate."""
from contextlib import chdir, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from scripts.ci import journey_shards, tandoor_journeys as journeys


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
        journeys.main([])

    def model_fixture(self):
        scratch = self.enterContext(TemporaryDirectory(dir=self.root.parent))
        self.tmp = Path(scratch).resolve()
        os.environ["TMPDIR"] = str(self.tmp)
        self.launcher = self.root / journeys.startup.LAUNCHER
        self.runtime = self.tmp / "runtime"
        self.sha = "d" * 40
        (self.root / "tandoor.lock").write_text("[runtime :fake-frigate]\n")
        (self.root / "fake-frigate/tandoor.xdl").write_text("fixture")
        (self.root / ".tandoor").rename(self.root / "fixture")

        def build(command, **kwargs):
            if command[0] != "tandoor":
                return f"package: name='{journeys.APP_ID}' versionCode='1'".encode()
            if command[2] == ":androidApp":
                (self.root / "fixture").rename(self.root / ".tandoor")
                return json.dumps(self.app).encode()
            return json.dumps(self.helper).encode()

        self.output.side_effect = build
        self.commands.return_value.stdout = self.sha.encode()

    def test_model_installs_only_verified_classpath_in_order(self):
        self.model_fixture()
        journeys.main(["--model-head", self.sha])
        self.assertFalse((self.tmp / "server.classpath").exists())
        self.assertTrue(os.access(self.launcher, os.X_OK))
        self.assertIn(journeys.startup.MAIN + ' "$@"', self.launcher.read_text())
        paths = sorted(self.runtime.iterdir())
        self.assertEqual([p.read_bytes() for p in paths], [Path(x).read_bytes() for x in self.cp])
        self.assertIn(os.pathsep.join(map(str, paths)), self.launcher.read_text())
        self.assertEqual([c.args[0] for c in self.commands.call_args_list].count(
            ("git", "rev-parse", "HEAD")), 2)
        self.launch.assert_called_once_with(self.apk, "journey", dict(os.environ), notifications=False)

    def test_local_build_replaces_the_last_launcher_without_a_container(self):
        os.environ["JAVA_HOME"] = str(self.root / "a jdk")
        launcher = self.root / journeys.startup.LAUNCHER
        launcher.parent.mkdir(parents=True)
        launcher.write_text("installed by Gradle")
        java = self.root / "a jdk/bin/java"
        java.parent.mkdir(parents=True)
        java.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
        java.chmod(0o755)
        del os.environ["APKSIM_IMAGE"]
        for _ in range(2):
            self.output.side_effect = [json.dumps(self.app).encode(), f"package: name='{journeys.APP_ID}' ".encode(),
                                       json.dumps(self.helper).encode()]
            with redirect_stdout(io.StringIO()) as said:
                journeys.main(["--local"])
            self.assertEqual(said.getvalue(), f"{self.apk}\n{launcher}\n")
        self.launch.assert_not_called()
        # os.popen starts its shell with subprocess.Popen, which these tests leave alone.
        with os.popen(f"'{launcher}' --port 1") as started:
            flag, classpath, *rest = started.read().splitlines()
        self.assertEqual((flag, rest), ("-cp", [journeys.startup.MAIN, "--port", "1"]))
        self.assertEqual([Path(jar).read_bytes() for jar in classpath.split(os.pathsep)], [Path(jar).read_bytes() for jar in self.cp])

    def test_local_build_shows_the_compiler_errors(self):
        report = json.dumps({"ok": False, "failed": [{"errors": [{"file": "a.kt", "line": 1, "message": "No."}]}]})
        self.output.side_effect = subprocess.CalledProcessError(1, ["tandoor"], report.encode())
        with self.assertRaises(SystemExit) as error:
            journeys.main(["--local"])
        self.assertIn("a.kt:1: No.", str(error.exception))

    def test_model_requires_clean_head_and_fresh_destinations(self):
        self.model_fixture()
        for head in ("", self.sha[:8], "a" * 40):
            with self.assertRaises(SystemExit):
                journeys.main(["--model-head", head])
        self.launcher.parent.mkdir(parents=True)
        for path in (self.runtime, self.launcher, self.root / ".tandoor"):
            path.symlink_to(self.tmp / "missing")
            with self.assertRaises(SystemExit):
                journeys.main(["--model-head", self.sha])
            self.assertTrue(path.is_symlink())
            path.unlink()
        self.tmp.chmod(0o755)
        with self.assertRaises(SystemExit):
            journeys.main(["--model-head", self.sha])
        self.output.assert_not_called()

    def test_model_drift_after_build_blocks_install(self):
        self.model_fixture()
        self.launch.side_effect = lambda *a, **k: setattr(self.commands.return_value, "stdout", b"other")
        with self.assertRaises(SystemExit):
            journeys.main(["--model-head", self.sha])
        self.assertFalse(self.runtime.exists())
        self.assertFalse(self.launcher.exists())

    def test_model_smoke_failure_is_redacted_and_blocks_install(self):
        self.model_fixture()
        self.launch.side_effect = journeys.preview.Blocked("private message")
        with self.assertRaises(SystemExit) as error:
            journeys.main(["--model-head", self.sha])
        self.assertNotIn("private", str(error.exception))
        self.assertFalse(self.runtime.exists())
        self.assertFalse(self.launcher.exists())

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
        self.assertIn(f'archive.write("{journeys.APK}", "androidApp-debug.apk")', agent)
        self.assertIn('apk="$RUNNER_TEMP/journeys/androidApp-debug.apk"', agent)
        self.assertIn('echo "$APK_SHA  $scratch/androidApp-debug.apk" | sha256sum --check', agent)
        self.assertIn('echo "$DIGEST  $RUNNER_TEMP/inputs.zip" | sha256sum --check', agent)
        self.assertIn("if: needs.build.outputs.enabled == 'true'", agent)
        self.assertIn('fail-fast: false', agent)
        self.assertIn('needs: [build, shard]\n    if: always()', agent)
        self.assertIn('name: Android CLI journeys (apksim)', agent)
        self.assertIn("-v $apk:/work/androidApp-debug.apk:ro", agent)
        self.assertIn("path: app/build/journeys/**", agent)


    def test_check_accepts_only_success_or_intentional_smoke_only(self):
        path = Path(__file__).resolve().parents[2] / ".github/workflows/android-cli-journeys.yml"
        check = path.read_text().split("      - name: Require successful build and all expected shards")[1]
        command = check.split("        run: |\n")[1]
        for build in ("success", "failure", "cancelled", "skipped"):
            for enabled in ("true", "false", ""):
                for result in ("success", "failure", "cancelled", "skipped"):
                    with self.subTest(build=build, enabled=enabled, result=result):
                        proc = subprocess.run(["bash", "-e", "-c", command],
                                              env=dict(BUILD=build, ENABLED=enabled, SHARD=result))
                        expected = build == "success" and (enabled, result) in {
                            ("true", "success"), ("false", "skipped")}
                        self.assertEqual(proc.returncode == 0, expected)


class Shards(unittest.TestCase):
    def test_partition_matches_every_xml_including_new_journeys(self):
        root = Path(__file__).resolve().parents[2] / journey_shards.ROOT
        expected = [p.name.removesuffix(".journey.xml") for p in root.rglob("*.journey.xml")]
        names = journey_shards.inventory(root)
        for selected, want in ((names, expected), (names + ["new"], expected + ["new"]),
                               ([], []), (names[:1], names[:1]), (names[:2], names[:2])):
            groups = journey_shards.plan(selected)
            self.assertEqual(len(groups), min(len(want), 3))
            self.assertTrue(all(group["names"] for group in groups))
            actual = [name for group in groups for name in group["names"]]
            self.assertCountEqual(actual, want)
            self.assertEqual(len(actual), len(set(actual)))

    def test_new_file_is_discovered_and_unsupported_path_blocks_plan(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        (root / "new.journey.xml").touch()
        self.assertEqual(journey_shards.inventory(root), ["new"])
        (root / "sub").mkdir()
        (root / "sub/other.journey.xml").touch()
        with self.assertRaises(ValueError):
            journey_shards.inventory(root)

    def test_merge_rejects_skips_failures_duplicates_and_wrong_shards(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        groups = journey_shards.plan(["one", "two"])
        row = "one\tpass\t1\t1\t10\n"
        for group in groups:
            folder = root / f"journey-report-{group['id']}"
            folder.mkdir()
            (folder / "summary.tsv").write_text(row.replace("one", group["names"][0]))
        first = root / "journey-report-1"
        (first / "one.logcat").write_text("log")
        journey_shards.merge(groups, root, root / "merged")
        self.assertEqual((root / "merged/one.logcat").read_text(), "log")
        self.assertEqual((root / "merged/summary.tsv").read_text(), row + row.replace("one", "two"))
        for i, contents in enumerate(("", row * 2, row.replace("pass", "fail"),
                                      row.replace("one", "two"), row.replace("1\t1", "0\t1"))):
            (first / "summary.tsv").write_text(contents)
            with self.assertRaises(ValueError):
                journey_shards.merge(groups, root, root / str(i))


class JourneyPermissions(unittest.TestCase):
    def test_each_fresh_simulator_requires_a_local_network_grant_before_sign_in(self):
        runner = Path(__file__).resolve().parents[1] / "run-android-cli-journeys.sh"
        # Exercise the complete runner with shell stand-ins, including cleanup
        # on failure. No simulator, device, Android CLI or agent is used.
        script = r"""
android() { mkdir -p "$(dirname "$SKILL")"; touch "$SKILL"; }
simulator() { while [ ! -e quit ]; do sleep 0.01; done; }
adb() {
  echo "$*" >> events
  case "$*" in
    'shell getprop sys.boot_completed') echo 1 ;;
    'shell apksim permission grant ACCESS_LOCAL_NETWORK')
      [ "$ANDROID_SERIAL" = localhost:15037 ] || return 1
      printf '%s\r\n' "$REPLY_TEXT"
      return "$REPLY_STATUS" ;;
    'shell apksim quit') touch quit ;;
    'disconnect '*) rm -f quit ;;
    'shell pidof '*) echo 10 ;;
  esac
}
claude() { echo agent >> events; echo '### Action: Connect ✅' > "$result"; }
# Avoid the real device's five-second startup delay.
sleep() { command sleep 0.02; }
source "$RUNNER" example.journey.xml example.journey.xml
"""
        for simulator, reply, status, success in (
            ("simulator", "ok", 0, True),
            ("simulator", "unknown command", 0, False),
            ("simulator", "ok", 1, False),
            ("", "", 0, True),
        ):
            with self.subTest(simulator=simulator, reply=reply, status=status), TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "example.journey.xml").write_text("<action>Connect</action>\n")
                result = subprocess.run(["bash", "-c", script], cwd=root, capture_output=True, text=True,
                                        timeout=10, env=dict(PATH="/usr/bin:/bin", RUNNER=str(runner),
                                                             APKSIM=simulator, REPLY_TEXT=reply,
                                                             REPLY_STATUS=str(status)))
                self.assertEqual(result.returncode, 0 if success else 1, result.stderr)
                events = (root / "events").read_text().splitlines()
                if simulator:
                    expected = ["shell getprop sys.boot_completed",
                                "shell apksim permission grant ACCESS_LOCAL_NETWORK"]
                    if success:
                        expected.append("agent")
                    expected.append("shell apksim quit")
                    self.assertEqual([e for e in events if e == "agent" or e.startswith("shell ")], expected * 2)
                else:
                    self.assertEqual(events.count("agent"), 2)
                    self.assertFalse(any("permission" in e for e in events))
