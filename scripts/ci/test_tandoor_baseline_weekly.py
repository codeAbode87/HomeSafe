"""Exercise the weekly profile handoff without an emulator, GitHub or tokens."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import textwrap
import unittest


WORKFLOWS = Path(__file__).resolve().parents[2] / ".github/workflows"
WEEKLY = (WORKFLOWS / "baseline-profile.yml").read_text()
CAPTURE = (WORKFLOWS / "tandoor-baseline.yml").read_text()
PROFILE_DIR = "androidApp/src/release/generated/baselineProfiles"


def step(workflow, marker):
    return next(s for s in workflow.split("\n      - ") if marker in s)


def script(workflow, marker):
    return textwrap.dedent(step(workflow, marker).split("        run: |\n", 1)[1])


class WeeklyProfiles(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="weekly profiles ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.app = self.root / "app"
        self.app.mkdir()
        self.env = dict(PATH=f"{self.root}:{os.environ['PATH']}", RUNNER_TEMP=str(self.root),
                        PROFILE_DIR=PROFILE_DIR, GITHUB_REPOSITORY="codeAbode87/HomeSafe",
                        GITHUB_OUTPUT=str(self.root / "outputs"), GITHUB_RUN_ATTEMPT="2", GITHUB_RUN_ID="834")
        self.git("init", "-q")
        (self.app / PROFILE_DIR).mkdir(parents=True)
        (self.app / PROFILE_DIR / "baseline-prof.txt").write_text("original")
        self.commit()

    def git(self, *args):
        return subprocess.check_output(["git", "-c", "user.name=fixture", "-c", "user.email=test@example.org",
                                        *args], cwd=self.app, env=self.env, text=True).strip()

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "fixture", "--no-gpg-sign")
        self.env["GITHUB_SHA"] = self.git("rev-parse", "HEAD")

    def shell(self, body, ok=True, cwd=None, **fields):
        output = self.root / "outputs"
        output.unlink(missing_ok=True)
        result = subprocess.run(["bash", "-eo", "pipefail", "-c", body], env=dict(self.env, **fields),
                                cwd=cwd or self.app, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        return dict(line.split("=", 1) for line in output.read_text().splitlines()) if output.exists() else {}

    def fake(self, name, body):
        path = self.root / name
        path.write_text("#!/bin/bash\nset -eu\n" + body)
        path.chmod(0o700)

    def test_weekly_gate_and_manual_force(self):
        count = script(WEEKLY.split("\n  generate:")[0], "id: count")
        self.assertEqual(self.shell(count, FORCE="")["generate"], "false")
        self.assertEqual(self.shell(count, FORCE="true")["generate"], "true")
        (self.app / "source").touch()
        self.commit()
        output = self.shell(count, FORCE="false")
        self.assertEqual(output["generate"], "true")
        self.assertEqual(output["commits"], "1")
        self.shell(count, ok=False, FORCE="true", GITHUB_SHA="0" * 40)

    def test_caller_and_secret_boundaries(self):
        gate, rest = WEEKLY.split("\n  generate:")
        generate, publish = rest.split("\n  publish:")
        self.assertIn("cron: '0 7 * * 1'", gate)
        self.assertNotIn("secrets.", gate)
        self.assertIn("needs: gate", generate)
        self.assertIn("if: needs.gate.outputs.generate == 'true'", generate)
        self.assertIn("uses: ./.github/workflows/tandoor-baseline.yml", generate)
        self.assertIn("deliver: true", generate)
        self.assertEqual(generate.split("    secrets:\n")[1].strip(),
                         "GOOGLE_SERVICES_JSON: ${{ secrets.GOOGLE_SERVICES_JSON }}")
        self.assertNotIn("GOOGLE_SERVICES_JSON", publish)
        self.assertNotIn("continue-on-error", WEEKLY)
        self.assertIn("needs.generate.result == 'success'", publish)
        self.assertNotIn("gradlew", WEEKLY)
        protected = ("github.repository_id == '1353053709' && github.ref == 'refs/heads/main' && "
                     "github.ref_protected && (github.event_name == 'schedule' || github.event_name == 'workflow_dispatch')")
        for job in (gate, publish):
            self.assertIn(protected, " ".join(job.split()))
            self.assertIn("ref: ${{ github.sha }}", job)
            self.assertIn("persist-credentials: false", job)
        self.assertIn("  workflow_dispatch:\n  pull_request:", CAPTURE)
        self.assertIn("      - '.github/workflows/baseline-profile.yml'", CAPTURE)
        export = step(CAPTURE, "id: export")
        guard = " ".join(export.split("if: >-")[1].split("env:")[0].split())
        self.assertEqual(guard, "inputs.deliver && " + protected + " && github.workflow_ref == "
                         "format('{0}/.github/workflows/baseline-profile.yml@refs/heads/main', github.repository)")
        self.assertIn("SERVICES_MODE: ${{ steps.services.outputs.mode }}", export)
        self.assertIn("inputs.deliver && 'weekly' || 'check'", CAPTURE)
        for name in ("artifact", "digest"):
            self.assertIn("value: ${{ jobs.qualify.outputs." + name + " }}", CAPTURE)
            self.assertIn(name + ": ${{ steps.export.outputs." + name + " }}", CAPTURE)
        self.assertNotIn("BASELINE_PROFILE_TOKEN", CAPTURE)

    def test_only_two_files_from_successful_capture(self):
        self.assertEqual(CAPTURE.count("actions/upload-artifact@"), 1)
        upload = step(CAPTURE, "actions/upload-artifact@")
        self.assertIn("if: steps.export.outcome == 'success'", upload)
        self.assertIn("if-no-files-found: error", upload)
        self.assertIn("name: ${{ steps.export.outputs.artifact }}", upload)
        names = ["baseline-prof.txt", "startup-prof.txt"]
        paths = upload.split("path: |")[1].split("if-no-files-found:")[0]
        self.assertEqual([s.strip() for s in paths.splitlines() if s.strip()],
                         ["${{ runner.temp }}/profile-export/" + n for n in names])
        self.assertIn("name: ${{ needs.generate.outputs.artifact }}", step(WEEKLY, "actions/download-artifact@"))
        publish = step(WEEKLY, "create-pull-request@")
        self.assertIn("token: ${{ secrets.BASELINE_PROFILE_TOKEN }}", publish)
        self.assertIn("branch: automation/baseline-profile", publish)
        self.assertIn("base: main", publish)
        self.assertEqual(publish.split("add-paths: |")[1].split("commit-message:")[0].split(),
                         [f"{PROFILE_DIR}/{name}" for name in names])
        order = ["Require a profile pair", "actions/download-artifact@", "id: install",
                 "Require main to still match", "create-pull-request@"]
        offsets = [WEEKLY.index(name) for name in order]
        self.assertEqual(offsets, sorted(offsets))

    def test_delivery_binds_revision_run_and_digest(self):
        sha = self.env["GITHUB_SHA"]
        digest = "a" * 64
        artifact = f"baseline-profile-{sha}-834-2"
        self.env.update(RUNNER_OS="Linux", HOME=str(self.root), JAVA_HOME="/jdk", ANDROID_HOME="/sdk",
                        PRIVATE_INPUT="must not reach adapter")
        self.fake("python3", """test -z "${PRIVATE_INPUT-}"
test "$1" = -B
test "$2" = scripts/ci/tandoor_baseline_delivery.py
printf '%s\\n' "$@" > "$PWD/arguments"
if test "$3" = export; then cat "$PWD/digest"; fi
""")
        export = script(CAPTURE, "id: export")
        (self.app / "digest").write_text("invalid")
        self.assertEqual(self.shell(export, ok=False, cwd=self.root, SERVICES_MODE="absent"), {})
        (self.app / "digest").write_text(digest)
        for mode in ("weekly", "absent"):
            self.assertEqual(self.shell(export, cwd=self.root, SERVICES_MODE=mode),
                             {"digest": digest, "artifact": artifact})
            self.assertEqual((self.app / "arguments").read_text().splitlines()[2:], [
                "export", str(self.root / "baseline-build"), str(self.root / "profile-export"),
                "--sha", sha, "--services-mode", mode])
        require = script(WEEKLY, "Require a profile pair")
        for name, checksum in (("", digest), (artifact.replace(sha, "0" * 40), digest),
                               (artifact.replace("-834-", "-835-"), digest), (artifact, "bad")):
            self.shell(require, ok=False, ARTIFACT=name, PROFILE_DIGEST=checksum)
            self.assertFalse((self.root / "profile-install").exists())
        self.shell(require, ARTIFACT=artifact, PROFILE_DIGEST=digest)
        self.shell(script(WEEKLY, "id: install"), PROFILE_DIGEST=digest)
        self.assertEqual((self.app / "arguments").read_text().splitlines()[2:], [
            "install", str(self.root / "profile-install"), "--sha", sha, "--digest", digest])

    def test_moved_main_or_unavailable_api_blocks_publication(self):
        token = script(WEEKLY, "Check for the pull request token")
        self.shell(token, HAS_TOKEN="true")
        self.shell(token, ok=False, HAS_TOKEN="false")
        self.fake("gh", """test "$*" = "api repos/$GITHUB_REPOSITORY/git/ref/heads/main --jq .object.sha"
echo "$CURRENT"
exit "$STATUS"
""")
        guard = script(WEEKLY, "Require main to still match")
        self.shell(guard, CURRENT=self.env["GITHUB_SHA"], STATUS="0")
        self.shell(guard, ok=False, CURRENT="0" * 40, STATUS="0")
        self.shell(guard, ok=False, CURRENT=self.env["GITHUB_SHA"], STATUS="1")
