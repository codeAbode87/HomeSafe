"""Offline checks for the native model journeys. No APK builds or simulators."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest


ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = (ROOT / ".github/workflows/journey-model.yml").read_text()
STEPS = WORKFLOW.split("\n      - ")[1:]


def step(prefix):
    match, = (body for body in STEPS if body.startswith(prefix))
    return match


class ModelWorkflow(unittest.TestCase):
    def test_audit_and_native_build_use_pinned_inputs(self):
        cli = (ROOT / ".github/workflows/android-cli-journeys.yml").read_text()
        for key, pattern in (("ENGINE_SHA", "[a-f0-9]{40}"), ("APKSIM_IMAGE", r"ghcr.io/aglose/apksim:[0-9.]+")):
            pin = re.search(f"{key}: {pattern}\n", WORKFLOW).group()
            self.assertIn(pin, cli)
        self.assertIn("permissions:\n  contents: read\n", WORKFLOW)
        self.assertNotIn("secrets.", WORKFLOW)
        self.assertEqual(WORKFLOW.count("persist-credentials: false"), 2)
        self.assertIn("ref: ${{ github.sha }}", WORKFLOW)
        self.assertIn("repository: aglose/tandoor\n          ref: ${{ env.ENGINE_SHA }}", WORKFLOW)
        prepare = step("name: Prepare pinned Tandoor")
        self.assertIn('test "$(git rev-parse HEAD)" = "$GITHUB_SHA"', prepare)
        self.assertIn('test "$(git -C .journey-engine rev-parse HEAD)" = "$ENGINE_SHA"', prepare)
        self.assertIn('mv .journey-engine "$scratch/tandoor"', prepare)
        self.assertIn('mkdir -m 700 "$scratch" "$scratch/home" "$scratch/tmp"', prepare)
        self.assertIn("- uses: ./.github/actions/tandoor-engine\n        with: { path: '.journey-engine' }", WORKFLOW)
        for forbidden in ("setup-gradle", "gradlew", "journeys.sh build", "continue-on-error"):
            self.assertNotIn(forbidden, WORKFLOW)
        order = ["scripts/journeys.sh audit", "scripts.ci.test_journey_model_workflow",
                 "actions/tandoor-engine", 'docker pull "$APKSIM_IMAGE"', "--model-head", "scripts/journeys.sh session",
                 "scripts/journeys.sh nightly", "actions/upload-artifact", "Remove the private journey runtime"]
        positions = [WORKFLOW.index(entry) for entry in order]
        self.assertEqual(positions, sorted(positions))

    def test_pr_session_and_nightly_failure_policy(self):
        self.assertIn("cron: '43 9 * * *'", WORKFLOW)
        self.assertIn("  workflow_dispatch:", WORKFLOW)
        self.assertIn("if: github.event_name != 'pull_request' || "
                      "github.event.pull_request.head.repo.full_name == github.repository", WORKFLOW)
        for path in (".github/workflows/journey-model.yml", "scripts/ci/test_journey_model_workflow.py",
                     "scripts/ci/tandoor_journeys.py", "scripts/ci/test_tandoor_journeys.py"):
            self.assertIn(f"      - {path}\n", WORKFLOW.split("permissions:")[0])
        cache = step("uses: actions/cache@")
        self.assertIn("if: github.event_name != 'pull_request'", cache)
        self.assertIn("path: build/nines/baseline", cache)
        self.assertIn("key: nines-${{ github.ref }}-${{ github.run_id }}", cache)
        self.assertIn("restore-keys: nines-${{ github.ref }}-", cache)
        self.assertIn("NINES_JOBS: '2'", WORKFLOW)
        self.assertEqual(step("run: scripts/journeys.sh session").strip(),
                         "run: scripts/journeys.sh session\n        id: session")
        self.assertIn("if: ${{ !cancelled() && github.event_name != 'pull_request' && "
                      "steps.session.outcome != 'skipped' }}", step("run: scripts/journeys.sh nightly"))
        self.assertIn('cat build/nines/nightly/nightly.md >> "$GITHUB_STEP_SUMMARY"', step("if: always()"))
        artifact = step("uses: actions/upload-artifact@")
        self.assertIn("if: always()", artifact)
        self.assertIn("retention-days: 7", artifact)
        self.assertEqual(artifact.split("path: |")[1].split("retention-days:")[0].split(),
                         ["build/nines/session", "build/nines/nightly"])

    def test_isolated_launcher_survives_both_consumers(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            app = root / "app"
            scratch = root / "journey-model"
            (scratch / "tmp").mkdir(parents=True)
            (scratch / "home").mkdir()
            scripts = app / "scripts/ci"
            scripts.mkdir(parents=True)
            shutil.copyfile(ROOT / "scripts/journeys.sh", app / "scripts/journeys.sh")
            (scripts / "tandoor_journeys.py").write_text("""import os, sys
from pathlib import Path
assert sys.argv[1:] == ["--model-head", "a" * 40]
assert os.environ["TANDOOR_STRICT_IMPORT"] == "1" and os.environ["TANDOOR_THREADS"] == "2"
assert os.environ["TANDOOR_CMDLINE_TOOLS"] == "24.0"
assert "GITHUB_TOKEN" not in os.environ and "GITHUB_SHA" not in os.environ
scratch = Path(os.environ["TMPDIR"]).parent
assert not scratch.is_relative_to(Path.cwd())
assert os.environ["PATH"].split(os.pathsep)[0] == str(scratch / "tandoor/engine/target/release")
if Path("blocked").exists():
    sys.exit(23)
apk = Path(".tandoor/debug/androidApp/androidApp-debug.apk")
apk.parent.mkdir(parents=True)
apk.write_bytes(b"fixture")
runtime = scratch / "tmp/runtime"
runtime.touch()
launcher = Path("fake-frigate/build/install/fake-frigate/bin/fake-frigate")
launcher.parent.mkdir(parents=True)
launcher.write_text(f'#!/bin/sh\\ntest -f "{runtime}"\\n')
launcher.chmod(0o700)
""")
            self.assertIn("NINES_APK: ${{ github.workspace }}/.tandoor/debug/androidApp/androidApp-debug.apk", WORKFLOW)
            apk = app / ".tandoor/debug/androidApp/androidApp-debug.apk"
            env = dict(PATH=os.environ["PATH"], GITHUB_SHA="a" * 40, RUNNER_TEMP=str(root), NINES_APK=str(apk),
                       GITHUB_TOKEN="excluded", JAVA_HOME="/jdk", ANDROID_HOME="/sdk", APKSIM_IMAGE="fixture",
                       NINES_HOME=str(root / "nines"))
            body = textwrap.dedent(step("name: Verify the locked debug APK").split("run: |\n")[1])
            (app / "blocked").touch()
            result = subprocess.run(["bash", "-c", body], cwd=app, env=env)
            self.assertEqual(result.returncode, 23)
            (app / "blocked").unlink()
            subprocess.run(["bash", "-c", body], cwd=app, env=env, check=True)
            for relative, args in ((".venv/bin/nines", 'test "$3" = --apk && test "$4" = "$NINES_APK" || exit 1'),
                                   ("ci/nightly.sh", 'test "$NINES_OUT" = build/nines/nightly')):
                stub = root / "nines" / relative
                stub.parent.mkdir(parents=True)
                stub.write_text(f"""#!/bin/sh
set -eu
{args}
test "$NINES_APK" = "$PWD/.tandoor/debug/androidApp/androidApp-debug.apk"
test -s "$NINES_APK"
fake-frigate/build/install/fake-frigate/bin/fake-frigate
""")
                stub.chmod(0o700)
            for mode in ("session", "nightly"):
                subprocess.run(["bash", "scripts/journeys.sh", mode], cwd=app, env=env, check=True)
            cleanup = step("name: Remove the private journey runtime")
            self.assertIn("if: always()", cleanup)
            subprocess.run(["bash", "-c", cleanup.split("run: ")[1]], cwd=app, env=env, check=True)
            self.assertFalse(scratch.exists())
