"""Exercise the real preview workflow shells with synthetic APKs and an offline gh."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest

from scripts.ci.tandoor_checks import checks


WORKFLOWS = Path(__file__).resolve().parents[2] / ".github/workflows"
DELIVERY = (WORKFLOWS / "preview-apk.yml").read_text()
COMPARISON = (WORKFLOWS / "tandoor-preview.yml").read_text()
APK = "HomeSafe-Preview-pr42.apk"
DIGEST = hashlib.sha256(b"synthetic").hexdigest()
HEAD = "a" * 40
REPO = "owner/HomeSafe"


def script(workflow, step):
    block = workflow.split("- name: " + step, 1)[1].split("        run: |\n", 1)[1]
    return textwrap.dedent(block.split("\n      - ", 1)[0])


class PreviewDelivery(unittest.TestCase):
    def test_selection_and_permissions(self):
        self.assertEqual(checks([".github/workflows/preview-apk.yml"]), (False, True, False))
        self.assertEqual(checks(["scripts/ci/test_tandoor_preview_delivery.py"]), (True, True, False))
        build, publish = DELIVERY.split("\n  publish:\n")
        self.assertIn("contents: read", build)
        self.assertIn("uses: ./.github/workflows/tandoor-preview.yml", build)
        self.assertIn("deliver: true", build)
        self.assertIn("needs: build", publish)
        self.assertIn("contents: write", publish)
        self.assertIn("pull-requests: read", publish)
        self.assertIn("needs.build.outputs.apk-sha256", publish)
        self.assertIn("github.event.pull_request.head.sha", publish)
        self.assertNotIn("checkout", publish)
        for text in (build, COMPARISON):
            self.assertIn("github.event.pull_request.head.repo.full_name == github.repository", text)
            self.assertIn("contains(github.event.pull_request.labels.*.name, 'preview-apk')", text)
            self.assertNotIn("contents: write", text)
            self.assertNotIn("github.token", text)
        for text in (DELIVERY, COMPARISON):
            self.assertNotIn("secrets:", text)
            self.assertNotIn("secrets.", text)
            self.assertNotIn("environment:", text)
            self.assertNotIn("pull_request_target", text)
        self.assertIn("ref: ${{ github.sha }}", COMPARISON)
        self.assertIn("default: false", COMPARISON)
        self.assertIn("inputs.deliver && github.event_name == 'pull_request'", COMPARISON)
        self.assertIn("retention-days: 14", COMPARISON)
        self.assertIn("if-no-files-found: error", COMPARISON)
        self.assertIn('if: always()\n        run: rm -rf -- "$RUNNER_TEMP/preview-export"', COMPARISON)
        self.assertNotIn("deliver: true", (WORKFLOWS / "ci.yml").read_text())

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.output = self.root / "outputs"
        self.log = self.root / "calls"
        self.env = dict(PATH=f"{self.root}:{os.environ['PATH']}", GITHUB_REPOSITORY=REPO,
                        PR="42", PREVIEW_PR="42", SHA=HEAD, EXPECTED=DIGEST,
                        RUNNER_TEMP=str(self.root), GITHUB_WORKSPACE=str(self.root),
                        GITHUB_OUTPUT=str(self.output), GITHUB_RUN_NUMBER="77")
        self.current = dict(state="open", head=dict(sha=HEAD, repo=dict(full_name=REPO)),
                            labels=[dict(name="preview-apk")])
        gh = self.root / "gh"
        gh.write_text('''#!/bin/sh
echo "$*" >> calls
case "$1 $2" in
  "api repos/owner/HomeSafe/pulls/42") echo "$RESPONSE";;
  "release view"|"release delete"|"release create") exit 0;;
  *) exit 2;;
esac
''')
        gh.chmod(0o700)
        self.apk = self.root / "preview" / APK
        self.apk.parent.mkdir()
        self.apk.write_bytes(b"synthetic")

    def execute(self, body, **env):
        return subprocess.run(["bash", "-c", body], cwd=self.root, env={**self.env, **env},
                              capture_output=True, text=True)

    def test_gate_requires_validated_exact_bytes(self):
        fake = self.root / "scripts/ci/tandoor_preview.py"
        fake.parent.mkdir(parents=True)
        fake.write_text('''import os, sys
from pathlib import Path
args = sys.argv[1:]
assert args[:4] == ["gate", os.getcwd(), "--first-frame", "--offline-notifications"]
assert "--json" in args
assert args[args.index("--version-code")+1] == "77"
assert args[args.index("--release-pr")+1] == "42"
Path(args[args.index("--export-apk")+1]).write_bytes(b"synthetic")
print(os.environ["REPORT"])
''')
        body = script(COMPARISON, "Verify both preview APKs")
        verified = dict(abis=["private"], native_libraries=3, version_code=77, debug_signing_verified_and_matched=True,
                        play_upload_cert_rejected=True, apksim_first_frame=True,
                        apksim_offline_notifications=True, exported_sha256=DIGEST)
        for field in ("valid", *verified):
            with self.subTest(field=field), tempfile.TemporaryDirectory(dir=self.root) as tmp:
                report = dict(ok=True, credential_free=True, checks=verified.copy())
                if field != "valid":
                    report["checks"][field] = "f" * 64 if field == "exported_sha256" else False
                run = self.execute(body, REPORT=json.dumps(report), RUNNER_TEMP=tmp)
                self.assertEqual(run.returncode == 0, field == "valid", run.stderr)
                self.assertNotIn(DIGEST, run.stdout + run.stderr)
                self.assertNotIn("private", run.stdout)
                if field == "valid":
                    self.assertIn("Verified versionCode=77 ABIs=1 native_libs=3 first_frame=passed offline_notifications=passed", run.stdout)
                    self.assertEqual(self.output.read_text(), f"sha256={DIGEST}\n")
                    self.assertEqual((Path(tmp) / "preview-export" / APK).read_bytes(), b"synthetic")
                    self.output.unlink()
                else:
                    self.assertIn("Preview failed during verify exported file", run.stderr)
                    self.assertFalse(self.output.exists())

    def publish(self, **env):
        run = self.execute(script(DELIVERY, "Check the APK"), RESPONSE=json.dumps(self.current), **env)
        calls = self.log.read_text() if self.log.exists() else ""
        self.log.unlink(missing_ok=True)
        if run.returncode:
            self.assertNotIn("release ", calls)
        return run, calls

    def test_publish_targets_pr_head(self):
        run, calls = self.publish()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("release delete preview-pr42", calls)
        self.assertIn(f"release create preview-pr42 {self.apk} --repo {REPO} --target {HEAD} --prerelease", calls)

    def test_reject_stale_or_untrusted(self):
        for change in (dict(state="closed"), dict(labels=[]), dict(head=dict(sha="b" * 40, repo=dict(full_name=REPO))),
                       dict(head=dict(sha=HEAD, repo=dict(full_name="fork/HomeSafe")))):
            with self.subTest(change=change):
                original = self.current
                self.current = {**original, **change}
                self.assertNotEqual(self.publish()[0].returncode, 0)
                self.current = original

    def test_reject_wrong_or_extra_files_before_api(self):
        for env in (dict(SHA=""), dict(EXPECTED=""), dict(EXPECTED="f" * 64)):
            self.assertEqual(self.publish(**env)[1], "")
        extra = self.apk.parent / ".hidden"
        extra.write_bytes(b"unexpected")
        self.assertEqual(self.publish()[1], "")
        extra.unlink()
        self.apk.unlink()
        self.assertEqual(self.publish()[1], "")
        other = self.root / "other"
        other.write_bytes(b"synthetic")
        self.apk.symlink_to(other)
        self.assertEqual(self.publish()[1], "")
