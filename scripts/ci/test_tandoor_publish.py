"""CI's publish job may upload only a bundle that passed every release check."""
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
CHECK = (WORKFLOWS / "tandoor-release.yml").read_text()
STEPS = re.split(r"\n      - ", JOB)


def step(text):
    found, = (item for item in STEPS if text in item)
    return found


class PublishWorkflowTest(unittest.TestCase):
    def test_only_the_checked_bundle_is_built_and_uploaded(self):
        for text in ("path: release/app", "path: release/tandoor", "name: Prepare Tandoor", "--publish release build/play"):
            self.assertIn("if: env.STILL_NEWEST == 'true'\n", step(text))
        self.assertNotIn("continue-on-error", step("--publish release build/play"))
        self.assertNotIn("gradlew", JOB)
        uploads = [item for item in STEPS if "r0adkll/upload-google-play" in item]
        self.assertEqual(len(uploads), 2)
        for upload in uploads:
            self.assertIn("releaseFiles: build/play/androidApp-release.aab\n", upload)
            self.assertIn("mappingFile: build/play/mapping.txt\n", upload)
        self.assertLess(JOB.index("--publish release build/play"), JOB.index("r0adkll/upload-google-play"))

    def test_pull_requests_check_the_same_way_without_secrets(self):
        prepare = "      - name: Prepare Tandoor and bundletool without credentials\n"
        script = [text.split(prepare, 1)[1].split("        run: |\n", 1)[1].split("      - name:", 1)[0]
                  for text in (JOB, CHECK)]
        self.assertEqual(*script)
        self.assertIn("a099cfa1543f55593bc2ed16a70a7c67fe54b1747bb7301f37fdfd6d91028e29", script[0])
        self.assertEqual(re.findall("ENGINE_SHA: .*", JOB), re.findall("ENGINE_SHA: .*", CHECK))
        self.assertIn("tandoor_release.py --check release\n", CHECK)
        for word in ("secrets.", "github.token", "environment:", "upload", "pull_request_target", "continue-on-error"):
            self.assertNotIn(word, CHECK.split("\non:\n", 1)[1])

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
