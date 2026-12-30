"""CI's publish job may upload only a bundle that passed every release check."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import textwrap
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_release as release


WORKFLOWS = Path(__file__).resolve().parents[2] / ".github/workflows"
BUILD, SIGN = (WORKFLOWS / "ci.yml").read_text().split("\n  publish-internal:\n", 1)[1].split("\n  sign-internal:\n")
CHECK = (WORKFLOWS / "tandoor-release.yml").read_text()
CHECK_BUILD, CHECK_SIGN = CHECK.split("\n  check:\n")


def step(job, text):
    found, = (item for item in job.split("\n      - ")[1:] if text in item)
    return found.split("\n      #", 1)[0].strip()


def script(job, text):
    return textwrap.dedent(step(job, text).split("        run: |\n", 1)[1])


class PublishWorkflowTest(unittest.TestCase):
    def test_only_the_checked_bundle_is_uploaded(self):
        self.assertIn("needs: [publish-internal, ", SIGN)
        self.assertIn("needs.publish-internal.result == 'success'", SIGN)
        self.assertIn("needs.publish-internal.outputs.publish == 'true'", SIGN)
        self.assertIn("environment: play-internal", SIGN)
        self.assertIn("if: env.STILL_NEWEST == 'true'", step(SIGN, "--publish release build/play"))
        self.assertNotIn("continue-on-error", step(SIGN, "--publish release build/play"))
        self.assertNotIn("gradlew", BUILD + SIGN)
        uploads = [item for item in SIGN.split("\n      - ") if "r0adkll/upload-google-play" in item]
        self.assertEqual(len(uploads), 2)
        for upload in uploads:
            self.assertIn("releaseFiles: build/play/androidApp-release.aab\n", upload)
            self.assertIn("mappingFile: build/play/mapping.txt\n", upload)
        self.assertLess(SIGN.index("--publish release build/play"), SIGN.index("r0adkll/upload-google-play"))
        self.assertIn("sleep 60", SIGN)
        self.assertIn("if: steps.upload.outcome == 'failure'", uploads[1])
        self.assertIn("if: steps.upload.outcome == 'success' || steps.retry.outcome == 'success'", SIGN)
        self.assertEqual(SIGN.count("secrets.PLAY_SERVICE_ACCOUNT_JSON"), 2)

    def test_release_runners_are_isolated_and_never_restore_compiled_outputs(self):
        # The environment also holds the upload key, which a job only receives by naming it.
        self.assertEqual(re.findall(r"\bsecrets\b.*", BUILD.replace("only the secrets\n", "")),
                         ["secrets.GOOGLE_SERVICES_JSON }}"])
        for job in (BUILD, SIGN, CHECK_BUILD, CHECK_SIGN):
            self.assertIn("runs-on: ubuntu-24.04", job)
            self.assertEqual(job.count("persist-credentials: false"), 2)
            self.assertNotRegex(job, r"actions/cache|tandoor-outputs|uses: \./|cargo build|cache:")
            for action in re.findall(r"uses: (\S+)", job):
                self.assertRegex(action, r"@[a-f0-9]{40}$")
        for job in (SIGN, CHECK_SIGN):
            self.assertNotIn("install_prebuilt", job)
            self.assertNotIn("--build", job)
        for word in ("secrets.", "environment:", "upload-google-play", "pull_request_target", "continue-on-error"):
            self.assertNotIn(word, CHECK)

    def test_pull_requests_exercise_the_same_install_transfer_and_verification(self):
        for real, check, steps in (
            (BUILD, CHECK_BUILD, ("install_prebuilt.py", "Prepare the Android SDK", "id: transfer")),
            (SIGN, CHECK_SIGN, ("prepare bundletool", "actions/download-artifact")),
        ):
            for name in steps:
                self.assertEqual(step(real, name).replace("        if: env.STILL_NEWEST == 'true'\n", ""),
                                 step(check, name))
        self.assertIn("a099cfa1543f55593bc2ed16a70a7c67fe54b1747bb7301f37fdfd6d91028e29", SIGN)
        self.assertEqual(re.findall("ENGINE_SHA: .*", BUILD + SIGN), re.findall("ENGINE_SHA: .*", CHECK))
        self.assertIn("tandoor_release.py --check-build release", CHECK_BUILD)
        self.assertIn("tandoor_release.py --check release", CHECK_SIGN)
        for builder, signer, name in ((BUILD, SIGN, "publish-internal"), (CHECK_BUILD, CHECK_SIGN, "build")):
            self.assertIn("retention-days: 1\n", builder)
            self.assertIn("unsigned-${{ github.run_id }}-${{ github.run_attempt }}", builder)
            self.assertIn("artifact-ids: ${{ env.ARTIFACT_ID }}", signer)
            for key, source in (("artifact", "transfer.outputs.artifact-id"), ("bundle", "build.outputs.bundle"),
                                ("reports", "build.outputs.reports")):
                self.assertIn(key + ": ${{ steps." + source + " }}", builder)
                self.assertIn("needs." + name + ".outputs." + key, signer)

    def test_strict_install_rejects_bad_pins_checkouts_and_verification_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pin = root / "release/app/.github/actions/tandoor-engine/linux-x64.pin"
            pin.parent.mkdir(parents=True)
            installer = root / "release/tandoor/engine/install_prebuilt.py"
            installer.parent.mkdir(parents=True)
            sha, digest = "a" * 40, "1" * 64
            (root / "release/app/tandoor.version").write_text(sha)
            git = root / "git"
            git.write_text('#!/bin/sh\necho "$HEAD_SHA"\n')
            git.chmod(0o755)
            installer.write_text('import os, sys\nassert sys.argv[1:] == ["a"*40, "--sha256", "1"*64]\n'
                                 'sys.exit(int(os.environ["STATUS"]))\n')
            for value, head, status, ok in ((None, sha, 0, False), ("bad", sha, 0, False),
                                            ("b" * 40 + ":" + digest, sha, 0, False),
                                            (sha + ":" + digest, "b" * 40, 0, False),
                                            (sha + ":" + digest, sha, 3, False),
                                            (sha + ":" + digest, sha, 1, False),
                                            (sha + ":" + digest, sha, 0, True)):
                if value:
                    pin.write_text(value)
                env = dict(PATH=tmp + os.pathsep + os.environ["PATH"], ENGINE_SHA=sha, HEAD_SHA=head,
                           GITHUB_SHA=sha, STATUS=str(status))
                result = subprocess.run(["bash", "-c", script(BUILD, "install_prebuilt.py")], cwd=root, env=env,
                                        capture_output=True)
                self.assertEqual(result.returncode == 0, ok, result.stderr)

    def test_reruns_recheck_main_and_previous_success_and_recompute_the_same_version(self):
        gate = script(BUILD, "id: current")
        version = script(BUILD, "Work out the Play version")
        self.assertEqual(gate, script(SIGN, "id: current"))
        self.assertEqual(version, script(SIGN, "Work out the Play version"))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gh = root / "gh"
            gh.write_text('#!/bin/sh\ncase "$*" in\n*commits/main*) echo "$TIP";;\n'
                          '*filter=all*) echo "$CONFIRMED";;\n*pulls*) echo 42;;\n*) exit 1;;\nesac\n')
            gh.chmod(0o755)
            (root / "release/app").mkdir(parents=True)
            (root / "release/app/gradle.properties").write_text("appVersionBase=2.3\n")
            out = root / "env"
            for attempt, tip, confirmed, proceed in ((1, "a", "", True), (2, "a", "", True),
                                                     (2, "b", "", False), (3, "a", "yes", False)):
                out.write_text("")
                env = dict(PATH=tmp + os.pathsep + os.environ["PATH"], GITHUB_RUN_NUMBER="13", OFFSET="30",
                           GITHUB_RUN_ATTEMPT=str(attempt), TIP=tip, CONFIRMED=confirmed, GITHUB_ENV=str(out),
                           GITHUB_OUTPUT=str(root / "outputs"), GITHUB_SHA="a", GITHUB_REPOSITORY="repo", GITHUB_RUN_ID="1")
                subprocess.run(["bash", "-c", gate], cwd=root, env=env, check=True, capture_output=True)
                self.assertEqual("STILL_NEWEST=true" in out.read_text(), proceed)
                if proceed:
                    subprocess.run(["bash", "-c", version], cwd=root, env=env, check=True)
                    self.assertIn("VERSION_CODE=43\nRELEASE_PR=42\nVERSION_NAME=2.3.42", out.read_text())


class PublishTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        (self.root / "gradle.properties").write_text("appVersionBase=2.3\n")
        self.bundle = self.root / "bundle/app.aab"
        self.bundle.parent.mkdir()
        self.bundle.write_bytes(b"bundle")
        (self.bundle.parent / "mapping.txt").write_bytes(b"mapping")
        self.output = self.root / "build/play"
        event = self.root / "event.json"
        event.write_text(json.dumps({"repository": {"id": 1353053709, "default_branch": "main"}}))
        env = patch.dict(os.environ, GITHUB_EVENT_PATH=str(event), GITHUB_EVENT_NAME="push",
                         GITHUB_REF="refs/heads/main", GITHUB_REF_PROTECTED="true",
                         VERSION_CODE="43", RELEASE_PR="42", VERSION_NAME="2.3.42")
        env.start()
        self.addCleanup(env.stop)

    def publish(self, **build):
        with patch.object(release, "sign_verified", **(build or {"return_value": self.bundle})) as built:
            release.publish(self.root, self.root, self.output)
        return built

    def test_stages_the_verified_bundle_and_its_mapping(self):
        for event in ("push", "workflow_dispatch"):
            with patch.dict(os.environ, GITHUB_EVENT_NAME=event):
                self.publish()
            self.assertEqual({p.name: p.read_bytes() for p in self.output.iterdir()},
                             {"androidApp-release.aab": b"bundle", "mapping.txt": b"mapping"})
            for path in self.output.iterdir():
                path.unlink()
            self.output.rmdir()

    def test_a_blocked_release_stages_nothing(self):
        with self.assertRaises(ValueError):
            self.publish(side_effect=ValueError("release blocked"))
        self.assertFalse(self.output.exists())

    def test_missing_mapping_or_existing_output_blocks(self):
        (self.bundle.parent / "mapping.txt").write_bytes(b"")
        with self.assertRaises(ValueError):
            self.publish()
        self.assertFalse(self.output.exists())
        self.output.mkdir(parents=True)
        with self.assertRaises(ValueError):
            self.publish()

    def test_only_protected_main_builds(self):
        for change in ({"GITHUB_EVENT_NAME": "pull_request"}, {"GITHUB_REF": "refs/heads/other"},
                       {"GITHUB_REF_PROTECTED": "false"}):
            with self.subTest(change), patch.dict(os.environ, change), self.assertRaises(ValueError), \
                    patch.object(release, "sign_verified") as built:
                release.publish(self.root, self.root, self.output)
            built.assert_not_called()

    def test_version_matches_the_job(self):
        version = release.publish_version(self.root)
        self.assertEqual((version.code, version.name), (43, "2.3.42"))
        with patch.dict(os.environ, RELEASE_PR="", VERSION_NAME="2.3"):
            self.assertEqual(release.publish_version(self.root).name, "2.3")
        for change in ({"VERSION_NAME": "2.3"}, {"VERSION_CODE": "0"}, {"VERSION_CODE": ""}, {"RELEASE_PR": "x"}):
            with self.subTest(change), patch.dict(os.environ, change), self.assertRaises(ValueError):
                release.publish_version(self.root)


if __name__ == "__main__":
    unittest.main()
