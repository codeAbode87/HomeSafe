"""Check the benchmark workflow without Gradle, Android tooling, Docker or network."""
import json
import os
import sys
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import textwrap
import unittest


ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = (ROOT / ".github/workflows/tandoor-benchmark.yml").read_text()


def script(title):
    step = WORKFLOW.split("      - name: " + title + "\n", 1)[1].split("\n      - ", 1)[0]
    return textwrap.dedent(step.split("        run: |\n", 1)[1])


class BenchmarkWorkflow(unittest.TestCase):
    def test_scope_and_permissions(self):
        self.assertIn("  workflow_dispatch:\n  pull_request:\n    paths:\n", WORKFLOW)
        self.assertIn("      - '.github/workflows/tandoor-benchmark.yml'", WORKFLOW)
        self.assertIn("      - 'scripts/ci/test_tandoor_benchmark.py'", WORKFLOW)
        self.assertIn("if: github.event_name == 'workflow_dispatch' || "
                      "github.event.pull_request.head.repo.full_name == github.repository", WORKFLOW)
        self.assertIn("permissions:\n  contents: read\n\n", WORKFLOW)
        self.assertIn("runs-on: ubuntu-24.04", WORKFLOW)
        for denied in ("pull_request_target", "secrets.", "environment:", "write", "continue-on-error",
                       "upload-artifact", "actions/cache", "GITHUB_TOKEN", "GITHUB_STEP_SUMMARY"):
            self.assertNotIn(denied, WORKFLOW)

    def test_pinned_inputs(self):
        actions = re.findall(r"uses: (\S+)", WORKFLOW)
        self.assertEqual(len(actions), 3)
        for action in actions:
            self.assertRegex(action, r"^actions/(checkout|setup-java)@[0-9a-f]{40}$")
        self.assertEqual(WORKFLOW.count("persist-credentials: false"), 2)
        self.assertIn("ref: ${{ github.sha }}", WORKFLOW)
        self.assertIn("ref: ${{ env.ENGINE_SHA }}", WORKFLOW)
        self.assertRegex(WORKFLOW, r"ENGINE_SHA: [0-9a-f]{40}\n")
        verify = script("Verify both revisions and the comparison harness")
        self.assertIn('test "$(git -C app rev-parse HEAD)" = "$GITHUB_SHA"', verify)
        self.assertIn('test "$(git -C tandoor rev-parse HEAD)" = "$ENGINE_SHA"', verify)
        self.assertIn("java-version: '21'", WORKFLOW)
        self.assertIn("'build-tools;36.0.0' 'cmdline-tools;24.0' 'platform-tools'", WORKFLOW)
        self.assertIn("--locked --release -j 2 -p tandoor", WORKFLOW)

    def test_clean_environment_and_both_apks_required(self):
        body = script("Compare matched benchmarkRelease APKs")
        self.assertIn("python3 -B tandoor/engine/tests/homesafe_benchmark.py app --startup-output", body)
        with TemporaryDirectory() as temp:
            root = Path(temp)
            scratch = root / "benchmark"
            tools = scratch / "bin"
            tools.mkdir(parents=True)

            def stub(name, contents):
                path = tools / name
                path.write_text("#!/bin/bash\nset -eu\n" + contents)
                path.chmod(0o700)

            stub("git", 'test "$*" = "-C app diff --exit-code --quiet abc"\n')
            stub("python3", '''test -z "${UNTRUSTED_INPUT-}"
test "${HOME%/home}/tmp" = "$TMPDIR"
test "$TANDOOR_CMDLINE_TOOLS" = 24.0
test "$#" = 5 && test "$4" = --startup-output || exit 1
test "$5" = "${HOME%/home}/apks"
''')
            apk = scratch / "apks"
            apk.mkdir()
            env = dict(PATH=str(tools) + os.pathsep + os.defpath, RUNNER_TEMP=str(root),
                       GITHUB_SHA="abc", JAVA_HOME="/jdk",
                       ANDROID_HOME="/sdk", UNTRUSTED_INPUT="must be dropped")
            for mode in ("missing", "empty", "complete"):
                if mode == "empty":
                    (apk / "gradle.apk").write_bytes(b"stub")
                    (apk / "tandoor.apk").touch()
                elif mode == "complete":
                    (apk / "tandoor.apk").write_bytes(b"stub")
                result = subprocess.run(["bash", "-c", body], env=env, cwd=root,
                                        capture_output=True, timeout=5)
                self.assertEqual(result.returncode == 0, mode == "complete", result.stderr)

    def test_headless_gate_receives_only_local_qualified_pair(self):
        body = script("Compare Gradle and Tandoor cold launches with fake Frigate")
        self.assertIn("env -i ", body)
        self.assertIn('test "$(git rev-parse HEAD)" = "$2"', body)
        self.assertIn('mv "$scratch/apks" build/qualified', body)
        self.assertIn(':fake-frigate:installDist', body)
        self.assertIn('PATH="$ANDROID_HOME/platform-tools:$PATH"', body)
        self.assertLess(body.index("mkdir -m 700 build build/startup-perf"),
                        body.index("scripts/ci/go2rtc-testsrc.sh build/startup-perf"))
        self.assertIn('scripts/ci/startup-perf.py "$3" build/qualified/gradle.apk build/qualified/tandoor.apk', body)
        self.assertIn('> "$scratch/launch.log" 2>&1', body)
        self.assertNotIn("--runs", body)
        launcher = (ROOT / "scripts/ci/startup-perf.py").read_text()
        self.assertIn('"apksim", "--headless"', launcher)
        self.assertIn("APKSIM_IMAGE: ghcr.io/aglose/apksim:0.104.0", WORKFLOW)
        self.assertIn("if: always()", WORKFLOW)
        subprocess.run(["bash", "-n"], input=body, text=True, timeout=5, check=True)

    def test_launch_step_requires_complete_measurements_after_gradle_reads_stdin(self):
        body = script("Compare Gradle and Tandoor cold launches with fake Frigate")
        rows = [{"batch": 1, "build": side, "run": i, "launch.wall": 100 + i,
                 "launch.cpu": 20 + i, "pixel": 200 + i, "notes": "hidden"}
                for side in ("base", "head") for i in range(15)]
        data = "".join(json.dumps(row) + "\n" for row in rows)
        for mode in ("complete", "missing", "empty", "malformed", "failed", "early"):
            with self.subTest(mode=mode), TemporaryDirectory() as temp:
                root = Path(temp)
                scratch = root / "benchmark"
                fixture = scratch / "fixture"
                tools = scratch / "bin"
                for folder in (tools, scratch / "home", scratch / "tmp", scratch / "apks"):
                    folder.mkdir(parents=True)

                def stub(path, contents):
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text("#!/bin/bash\nset -eu\n" + contents + "\n")
                    path.chmod(0o700)

                stub(tools / "git", 'if test "$1" = rev-parse; then echo abc; fi')
                stub(tools / "adb", "exit 1")
                stub(tools / "curl", "exit 0")
                stub(fixture / "gradlew", 'test -z "${UNTRUSTED_INPUT-}"\ncat >/dev/null')
                stub(fixture / "fake-frigate/build/install/fake-frigate/bin/fake-frigate", "exit 0")
                stub(fixture / "scripts/ci/go2rtc-testsrc.sh", "exit 0")
                (fixture / "samples").write_text({"empty": "", "malformed": "hidden"}.get(mode, data))
                launch = 'echo hidden\ntouch launched\n'
                if mode != "missing":
                    launch += 'cp samples build/startup-perf/runs.jsonl\n'
                if mode == "failed":
                    launch += 'exit 1'
                stub(fixture / "scripts/ci/startup-perf.py", launch)
                step = body
                if mode == "early":
                    # Even valid rows cannot substitute for a completed launch gate.
                    step = step.replace("./gradlew ", "cp samples build/startup-perf/runs.jsonl\nexit 0\n./gradlew ", 1)
                env = dict(PATH=str(tools) + os.pathsep + os.environ["PATH"], RUNNER_TEMP=str(root),
                           GITHUB_SHA="abc", JAVA_HOME="/jdk", ANDROID_HOME="/sdk",
                           APKSIM_IMAGE="stub", UNTRUSTED_INPUT="must be dropped")
                result = subprocess.run(["bash", "-c", step], env=env, cwd=root, text=True,
                                        capture_output=True, timeout=5)
                self.assertNotIn("hidden", result.stdout + result.stderr)
                self.assertEqual((fixture / "launched").exists(), mode != "early", result.stderr)
                self.assertEqual(result.returncode == 0, mode == "complete", result.stderr)
                if mode == "complete":
                    self.assertEqual(result.stdout.splitlines(), [
                        f"Batch 1 {label} n=15 median ms launch.wall=107 launch.cpu=27 pixel=207"
                        for label in ("Gradle", "Tandoor")])
                else:
                    self.assertEqual(result.stdout, "")

    def test_summary_emits_only_complete_numeric_medians(self):
        body = script("Compare Gradle and Tandoor cold launches with fake Frigate")
        code = body.split("<<'SUMMARY'\n", 1)[1].split("\nSUMMARY", 1)[0]
        with TemporaryDirectory() as temp:
            path = Path(temp) / "build/startup-perf/runs.jsonl"
            path.parent.mkdir(parents=True)

            def summarize(rows):
                path.write_text("".join(json.dumps(row) + "\n" for row in rows))
                result = subprocess.run([sys.executable, "-I", "-B", "-"], input=code, text=True,
                                        capture_output=True, cwd=temp, timeout=5)
                self.assertNotIn("hidden", result.stdout + result.stderr)
                return result

            rows = [{"batch": batch, "build": side, "run": i, "launch.wall": 100 + i,
                     "launch.cpu": 20 + i, "pixel": batch * 200 + i, "notes": "hidden"}
                    for batch in (1, 2) for side in ("base", "head") for i in range(15)]
            for count in (30, 60):
                report = summarize(rows[:count])
                self.assertEqual(report.returncode, 0, report.stderr)
                self.assertEqual(len(report.stdout.splitlines()), count // 15)
                self.assertIn("Batch 1 Gradle n=15 median ms launch.wall=107 launch.cpu=27 pixel=207", report.stdout)
                self.assertIn(f"Batch {count // 30} Tandoor n=15", report.stdout)
            for bad in (rows[:-1], rows[30:], [rows[1], *rows[1:]], [], [dict(rows[0], notes="hidden" * 11000)]):
                self.assertNotEqual(summarize(bad).returncode, 0)
            for invalid in ("hidden", True, -1, 600001, float("nan")):
                self.assertNotEqual(summarize([dict(rows[0], pixel=invalid), *rows[1:]]).returncode, 0)
