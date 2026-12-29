"""CI's publish job may upload only a Tandoor bundle that matched Gradle's."""
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_release as release


WORKFLOWS = Path(__file__).resolve().parents[2] / ".github/workflows"
JOB = (WORKFLOWS / "ci.yml").read_text().split("\n  publish-internal:\n", 1)[1]
PROTECTED = (WORKFLOWS / "tandoor-release.yml").read_text()
STEPS = re.split(r"\n      - ", JOB)


def step(text):
    found, = (item for item in STEPS if text in item)
    return found


class PublishWorkflowTest(unittest.TestCase):
    def test_each_build_runs_only_when_chosen(self):
        self.assertIn("PLAY_BUILDER: ${{ vars.PLAY_BUILDER || 'tandoor' }}", JOB)
        self.assertIn("*) echo \"::error::PLAY_BUILDER must be tandoor or gradle\"; exit 1", STEPS[1])
        native = "if: env.STILL_NEWEST == 'true' && env.PLAY_BUILDER == 'tandoor'"
        for text in ("path: release/app", "path: release/tandoor", "name: Prepare Tandoor", "--publish release build/play"):
            self.assertIn(native, step(text))
        self.assertIn("if: env.STILL_NEWEST == 'true' && env.PLAY_BUILDER == 'gradle'", step("name: ./gradlew"))
        for text in ("gradle/actions/setup-gradle", "name: Write google-services.json", "name: Write the release keystore"):
            self.assertIn("if: env.PLAY_BUILDER == 'gradle'", step(text))

    def test_no_silent_fallback_and_both_uploads_use_the_staged_files(self):
        self.assertNotIn("continue-on-error", step("--publish release build/play"))
        self.assertNotIn("PLAY_BUILDER=", JOB)
        uploads = [item for item in STEPS if "r0adkll/upload-google-play" in item]
        self.assertEqual(len(uploads), 2)
        for upload in uploads:
            self.assertIn("releaseFiles: build/play/androidApp-release.aab\n", upload)
            self.assertIn("mappingFile: build/play/mapping.txt\n", upload)
        self.assertLess(JOB.index("--publish release build/play"), JOB.index("r0adkll/upload-google-play"))

    def test_same_certificate_and_bundletool_as_the_protected_comparison(self):
        for pattern in (r"UPLOAD_CERT_SHA256: '[0-9A-F:]{95}'", r"[a-f0-9]{64}(?=  \S*bundletool\.jar)",
                        r"https://github.com/google/bundletool/releases/download/\S+"):
            expected = set(re.findall(pattern, PROTECTED))
            self.assertEqual(len(expected), 1)
            self.assertEqual(set(re.findall(pattern, JOB)), expected)

    def test_engine_is_built_without_secrets(self):
        for text in ("path: release/app", "path: release/tandoor", "name: Prepare Tandoor"):
            self.assertNotIn("secrets.", step(text))
        for text in ("path: release/app", "path: release/tandoor"):
            self.assertIn("persist-credentials: false", step(text))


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
        with patch.object(release, "build_verified", **(build or {"return_value": self.bundle})) as built:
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

    def test_a_blocked_comparison_stages_nothing(self):
        with self.assertRaises(ValueError):
            self.publish(side_effect=ValueError("comparison blocked"))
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
                    patch.object(release, "build_verified") as built:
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
