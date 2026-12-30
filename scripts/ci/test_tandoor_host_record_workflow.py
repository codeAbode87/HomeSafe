"""Exercise private host recording with a fake CLI and a local cache round trip."""
import os
import re
from pathlib import Path
import shutil
import subprocess
import tempfile
import textwrap
import unittest


ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = (ROOT / ".github/workflows/tandoor-host-record.yml").read_text()
REV = (ROOT / "tandoor.version").read_text().strip()
MAIN = "github.ref == 'refs/heads/main'"
SAVE = MAIN + " && (github.event_name == 'push' || github.event_name == 'workflow_dispatch' && inputs.mode == 'record')"
KEY = ("homesafe-host-golden-v2-${{ runner.os }}-${{ runner.arch }}-${{ env.TANDOOR_REV }}-axiom-0.17.0-"
       "${{ hashFiles('app/tandoor.lock') }}-${{ github.sha }}")


def step(name):
    return WORKFLOW.split(f"      - name: {name}\n", 1)[1].split("\n      - ", 1)[0]


def script(name):
    command = step(name).split("        run: ", 1)[1]
    return textwrap.dedent(command.removeprefix("|\n"))


class RecordWorkflow(unittest.TestCase):
    def test_cache_is_written_on_main_only_and_immutable(self):
        self.assertIn("github.repository == 'codeAbode87/HomeSafe' &&", WORKFLOW)
        self.assertIn("github.event.pull_request.head.repo.full_name == github.repository", WORKFLOW)
        self.assertIn("MODE: ${{ github.event_name == 'pull_request' && 'check' || github.event_name == 'push' && 'record' || inputs.mode }}", WORKFLOW)
        self.assertIn(f"((github.event_name == 'push' && {MAIN}) ||\n", WORKFLOW)
        self.assertIn(f"(github.event_name == 'workflow_dispatch' && {MAIN} &&", WORKFLOW)
        self.assertIn("  push:\n    branches: [main]\n", WORKFLOW)
        # Only a push may fail without turning red, and only as a whole: no step hides its own failure.
        self.assertEqual(re.findall("continue-on-error.*", WORKFLOW),
                         ["continue-on-error: ${{ github.event_name == 'push' }}"])
        self.assertIn("permissions:\n  contents: read\n\n", WORKFLOW)
        self.assertIn("cancel-in-progress: false", WORKFLOW)
        self.assertIn(f"TANDOOR_REV: {REV}\n", WORKFLOW)
        self.assertIn('test "$(git rev-parse HEAD)" = "$TANDOOR_REV"', WORKFLOW)
        self.assertIn("ref: ${{ github.sha }}", WORKFLOW)
        self.assertIn("ref: ${{ env.TANDOOR_REV }}", WORKFLOW)
        self.assertIn("version: v0.17.0", WORKFLOW)
        self.assertEqual(WORKFLOW.count("persist-credentials: false"), 2)
        for line in WORKFLOW.splitlines():
            if "uses:" in line and "uses: ./app/.github/actions/" not in line:
                self.assertRegex(line, r"@[0-9a-f]{40} ")
        for forbidden in ("upload-artifact", "pull_request_target", "secrets.", "GITHUB_OUTPUT",
                          "GITHUB_STEP_SUMMARY", "gradlew", "self-hosted"):
            self.assertNotIn(forbidden, WORKFLOW)
        entries = [s for s in WORKFLOW.split("\n      - ") if "uses: actions/cache" in s and "host-record-cache" in s]
        self.assertEqual(len(entries), 3)
        for i, entry in enumerate(entries):
            action = "save" if i == 1 else "restore"
            self.assertIn(f"actions/cache/{action}@caa296126883cff596d87d8935842f9db880ef25", entry)
            self.assertIn(f"key: {KEY}\n", entry)
            self.assertNotIn("restore-keys", entry)
            self.assertIn("path: ${{ runner.temp }}/host-record-cache\n", entry)
            condition = SAVE if i else f"github.event_name != 'pull_request' && {MAIN}"
            self.assertIn(f"if: {condition}\n", entry)
        self.assertIn("lookup-only: ${{ env.MODE == 'record' }}", entries[0])
        self.assertIn("fail-on-cache-miss: ${{ env.MODE == 'replay' }}", entries[0])
        self.assertIn("fail-on-cache-miss: true", entries[2])
        self.assertIn("if: always()", step("Remove private data"))

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="record fixture "))).resolve()
        self.app = self.root / "app"
        self.app.mkdir()
        self.scratch = self.root / "host-record"
        self.cache = self.root / "host-record-cache"
        cli = self.root / "tandoor/engine/target/release/python3"
        cli.parent.mkdir(parents=True)
        cli.write_text("""#!/bin/bash
set -eu
test "$#" = 6
test "$1 $2 $3" = "-I -B scripts/ci/tandoor_host_record.py"
test "$PWD/build/classes/tandoor" = "$TANDOOR_OUT"
test "$TANDOOR_CACHE" = off
test "$TANDOOR_STORE" = "$(dirname "$5")/tandoor-store"
test "$TANDOOR_STRICT_IMPORT" = 1
test "$HOME" = "$5/home"
test "$TMPDIR" = "$5/tmp"
test "$TANDOOR_REV" = "$(cat "$AXIOM_HOME/revision")"
test "$GITHUB_REPOSITORY" = codeAbode87/HomeSafe
test "$GITHUB_SHA" = "$(git rev-parse HEAD)"
test -n "$JAVA_HOME" && test -n "$ANDROID_HOME" || exit 1
test -z "${PRIVATE_SENTINEL:-}"
echo "private test identity"
echo "private diagnostics" >&2
case "$4" in
    record)
        mkdir "$6"
        echo private > "$6/golden.axb"
        echo "$GITHUB_RUN_ID" > "$6/receipt.json"
        if [[ -f "$AXIOM_HOME/extra" ]]; then touch "$6/witness"; fi ;;
    replay)
        test "$(cat "$6/receipt.json")" != "$GITHUB_RUN_ID" ;;
    check)
        test "$GITHUB_EVENT_NAME" = pull_request
        test ! -e "$6" ;;
    *) exit 1 ;;
esac
echo "$4" >> "$AXIOM_HOME/invocations"
test ! -e "$AXIOM_HOME/fail"
""")
        cli.chmod(0o700)
        (self.root / "revision").write_text(REV)
        (self.root / "invocations").touch()

        def git(*args):
            return subprocess.check_output(["git", "-c", "user.name=test", "-c", "user.email=test@example.com",
                                            "-c", "commit.gpgsign=false", *args], cwd=self.app, text=True).strip()
        git("init", "-q")
        # Exercise the real isolated file validator around the fake capture.
        scripts = self.app / "scripts/ci"
        scripts.mkdir(parents=True)
        for name in ("host_record_cache", "axiom_control", "host_parity", "hosts"):
            shutil.copy(Path(__file__).with_name(f"tandoor_{name}.py"), scripts)
        git("add", "scripts")
        git("commit", "-qm", "fixture")
        self.env = dict(PATH=os.environ["PATH"], RUNNER_TEMP=str(self.root), GITHUB_WORKSPACE=str(self.root),
                        JAVA_HOME="/jdk", ANDROID_HOME="/sdk", TANDOOR_HEAP="3g", TANDOOR_THREADS="2",
                        TANDOOR_CMDLINE_TOOLS="24.0", AXIOM_HOME=str(self.root), PRIVATE_SENTINEL="secret",
                        GITHUB_SHA=git("rev-parse", "HEAD"), TANDOOR_REV=REV, GITHUB_REPOSITORY="codeAbode87/HomeSafe",
                        GITHUB_REF="refs/heads/main", GITHUB_RUN_ID="1", GITHUB_EVENT_NAME="workflow_dispatch")
        self.run_step("Prepare private directories")

    def run_step(self, name, ok=True, **env):
        result = subprocess.run(["bash", "-e", "-c", script(name)], cwd=self.app, env={**self.env, **env},
                                capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        self.assertNotIn("private", result.stdout + result.stderr)

    def tearDown(self):
        self.run_step("Remove private data")
        self.assertFalse(self.cache.exists() or self.scratch.exists())

    def test_record_readback_and_new_replay(self):
        self.run_step("Qualify native host recording or replay", MODE="record", HIT="")
        self.run_step("Move the original record aside")
        shutil.copytree(self.scratch / "original", self.cache)
        self.run_step("Require the exact recorded bytes", HIT="true")
        self.run_step("Require the exact recorded bytes", ok=False, HIT="false")
        self.run_step("Qualify native host recording or replay", MODE="replay", HIT="true", GITHUB_RUN_ID="2")
        (self.cache / "receipt.json").write_text("another run")
        self.run_step("Require the exact recorded bytes", ok=False, HIT="true")

    def test_push_to_main_records(self):
        self.run_step("Qualify native host recording or replay", MODE="record", HIT="", GITHUB_EVENT_NAME="push")
        self.assertTrue((self.cache / "golden.axb").is_file())

    def test_readback_rejects_unsafe_restored_files_even_with_matching_bytes(self):
        self.assertIn("working-directory: app", step("Require the exact recorded bytes"))
        self.run_step("Qualify native host recording or replay", MODE="record", HIT="")
        self.run_step("Move the original record aside")
        original = self.scratch / "original"
        shutil.copytree(original, self.cache)

        def reject():
            self.run_step("Require the exact recorded bytes", ok=False, HIT="true")

        for path in (self.cache, self.cache / "golden.axb", self.cache / "receipt.json"):
            mode = path.stat().st_mode & 0o777
            path.chmod(mode | 0o040)
            reject()
            path.chmod(mode)
        extra = self.cache / "witness"
        extra.touch()
        reject()
        extra.unlink()
        receipt = self.cache / "receipt.json"
        receipt.unlink()
        receipt.hardlink_to(original / "receipt.json")
        reject()
        receipt.unlink()
        receipt.symlink_to(original / "receipt.json")
        reject()
        receipt.unlink()
        receipt.mkdir(mode=0o700)
        reject()

    def test_no_fallback_or_collision(self):
        for mode, hit in (("replay", "false"), ("replay", ""), ("record", "true"), ("record", "false")):
            self.run_step("Qualify native host recording or replay", ok=False, MODE=mode, HIT=hit)
        self.run_step("Qualify native host recording or replay", ok=False, MODE="record", HIT="",
                      GITHUB_REF="refs/heads/other")
        self.run_step("Qualify native host recording or replay", ok=False, MODE="record", HIT="",
                      GITHUB_EVENT_NAME="pull_request")
        self.run_step("Qualify native host recording or replay", ok=False, MODE="record", HIT="",
                      GITHUB_EVENT_NAME="push", GITHUB_REF="refs/heads/other")
        self.run_step("Qualify native host recording or replay", ok=False, MODE="replay", HIT="true",
                      GITHUB_EVENT_NAME="push")
        self.assertFalse((self.root / "invocations").read_text())
        (self.root / "extra").touch()
        self.run_step("Qualify native host recording or replay", ok=False, MODE="record", HIT="")
        self.assertEqual((self.root / "invocations").read_text(), "record\n")

    def test_check_is_uncached_and_failure_is_private(self):
        args = dict(MODE="check", HIT="", GITHUB_EVENT_NAME="pull_request", GITHUB_REF="refs/pull/1/merge")
        self.run_step("Qualify native host recording or replay", **args)
        (self.root / "fail").touch()
        self.run_step("Qualify native host recording or replay", ok=False, **args)
        self.assertEqual((self.root / "invocations").read_text(), "check\ncheck\n")
        self.assertFalse(self.cache.exists())
