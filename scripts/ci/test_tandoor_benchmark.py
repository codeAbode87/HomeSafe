"""Check the benchmark workflow without Gradle, Android tooling, Docker or network."""
import hashlib
import json
import os
import sys
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import textwrap
import unittest
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED


ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = (ROOT / ".github/workflows/tandoor-benchmark.yml").read_text()


def script(title):
    step = WORKFLOW.split("      - name: " + title + "\n", 1)[1].split("\n      - ", 1)[0]
    return textwrap.dedent(step.split("        run: |\n", 1)[1])


def smoke_trace(mode):
    events = [
        dict(kind="walk_start", contexts=dict(data="household", relay="off", role="admin", window="phone")),
        dict(kind="arrive", node="home", via="start", ok=True),
    ]
    src = "home"
    for node in ("moments", "settings", "home", "quick_switcher"):
        events.append(dict(kind="edge", edge=node, src=src, dst=node, node=node, ok=True))
        events.append(dict(kind="arrive", node=node, via=node, ok=True))
        src = node
    events.append(dict(kind="walk_end", status="passed", steps_run=4, steps_total=4))
    if mode == "blocked":
        events[-1]["status"] = "blocked"
    if mode == "truthy":
        events[1]["ok"] = "false"
    if mode == "incomplete":
        events.pop()
    if mode == "missing-node":
        del events[-3:-1]
    return "".join(json.dumps(dict(e, source="nines", seq=i, scene="s1", walk="w1")) + "\n"
                   for i, e in enumerate(events, 1))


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
        self.assertIn("'ndk;28.2.13676358'", WORKFLOW)
        self.assertIn('test -x "$llvm/llvm-strip"', WORKFLOW)
        self.assertIn('test -x "$llvm/llvm-objcopy"', WORKFLOW)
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
            (root / "app").symlink_to(ROOT, target_is_directory=True)
            self.assertIn("python3 -I -B app/scripts/ci/tandoor_benchmark_native.py", body)
            body = body.replace("python3 -I -B", '"$REAL_PYTHON" -I -B')
            env = dict(PATH=str(tools) + os.pathsep + os.defpath, RUNNER_TEMP=str(root),
                       REAL_PYTHON=sys.executable,
                       GITHUB_SHA="abc", JAVA_HOME="/jdk",
                       ANDROID_HOME="/sdk", UNTRUSTED_INPUT="must be dropped")
            for mode in ("missing", "empty", "bad-zip", "mismatch", "complete"):
                if mode == "empty":
                    (apk / "gradle.apk").write_bytes(b"stub")
                    (apk / "tandoor.apk").touch()
                elif mode == "bad-zip":
                    (apk / "tandoor.apk").write_bytes(b"stub")
                elif mode in ("mismatch", "complete"):
                    self.native_apk(apk / "gradle.apk")
                    self.native_apk(apk / "tandoor.apk", mode)
                result = subprocess.run(["bash", "-c", body], env=env, cwd=root,
                                        capture_output=True, timeout=5)
                self.assertEqual(result.returncode == 0, mode == "complete", result.stderr)
                self.assertEqual((scratch / "qualified.sha256").exists(), mode == "complete")

    def native_apk(self, path, mode="reference"):
        with ZipFile(path, "w") as archive:
            abis = ["arm64-v8a", "armeabi-v7a", "x86", "x86_64"]
            if mode == "complete":
                abis.reverse()
            for abi in abis:
                if mode == "missing-abi" and abi == "x86":
                    continue
                name = f"lib/{abi}/hidden.so"
                data = {"mismatch": b"1235", "empty": b""}.get(mode, b"1234")
                archive.writestr(name, data, ZIP_DEFLATED if mode == "compressed" else ZIP_STORED)
                if mode == "duplicate":
                    with self.assertWarns(UserWarning):
                        archive.writestr(name, data)
            if mode == "extra":
                archive.writestr("lib/x86/extra.so", b"more")
            if mode == "too-many":
                for i in range(1021):
                    archive.writestr(f"lib/x86/extra{i}.so", b"more")
            if mode == "unknown-abi":
                archive.writestr("lib/other/hidden.so", b"more")
            archive.writestr("classes.dex", mode)

    def test_private_native_inventory(self):
        check = ROOT / "scripts/ci/tandoor_benchmark_native.py"
        with TemporaryDirectory() as temp:
            for mode in ("complete", "empty", "missing-abi", "duplicate", "unknown-abi",
                         "compressed", "mismatch", "extra", "too-many"):
                with self.subTest(mode=mode):
                    # Equally malformed archives must also fail.
                    both = mode in ("empty", "missing-abi", "duplicate", "unknown-abi", "too-many")
                    self.native_apk(Path(temp) / "gradle.apk", mode if both else "reference")
                    self.native_apk(Path(temp) / "tandoor.apk", mode)
                    result = subprocess.run([sys.executable, "-I", "-B", check, temp],
                                            capture_output=True, text=True, timeout=5)
                    self.assertEqual(result.returncode == 0, mode == "complete")
                    self.assertEqual(result.stdout, "")
                    self.assertEqual(result.stderr, "" if mode == "complete" else
                                     "Invalid or mismatched benchmark native libraries\n")

    def test_headless_gate_receives_only_local_qualified_pair(self):
        body = script("Compare Gradle and Tandoor cold launches with fake Frigate")
        self.assertIn("env -i ", body)
        self.assertIn('test "$(git rev-parse HEAD)" = "$2"', body)
        self.assertIn('mv "$scratch/apks" build/qualified', body)
        self.assertNotIn("installDist", body)
        self.assertNotIn("gradlew", body)
        self.assertIn("scripts/ci/tandoor_benchmark_server.py", WORKFLOW)
        self.assertLess(body.index('mv "$scratch/apks"'), body.index("build :fake-frigate"))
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
        self.assertIn("PyYAML==6.0.3", WORKFLOW)
        self.assertIn("timeout --kill-after=10s 10m scripts/journeys.sh smoke", body)
        self.assertLess(body.index("scripts/journeys.sh smoke"), body.index("--port 8971 --host ::"))
        model = (ROOT / "journeys/nines.yaml").read_text()
        for item in ("admin: {username: admin, password: correct-horse}", "http://localhost:8971",
                     "fresh: true", '"--no-network"', "id: home_feed", "id: sign_in_connect"):
            self.assertIn(item, model)
        self.assertIn('headless=not getattr(args, "headed", False)', (ROOT / "tools/nines/src/nines/cli.py").read_text())
        self.assertIn('-v "$apk:$apk:ro"', (ROOT / "scripts/ci/apksim").read_text())
        subprocess.run(["bash", "-n"], input=body, text=True, timeout=5, check=True)

    def test_launch_step_requires_complete_measurements_after_child_reads_stdin(self):
        body = script("Compare Gradle and Tandoor cold launches with fake Frigate")
        rows = [{"batch": 1, "build": side, "run": i, "launch.wall": 100 + i,
                 "launch.cpu": 20 + i, "pixel": 200 + i, "notes": "hidden"}
                for side in ("base", "head") for i in range(15)]
        data = "".join(json.dumps(row) + "\n" for row in rows)
        for mode in ("complete", "missing", "empty", "malformed", "failed", "early",
                     "blocked", "truthy", "incomplete", "missing-node", "stale-trace", "no-second-trace",
                     "smoke-failed", "swapped-apk", "busy", "missing-launcher",
                     "build-failed", "malformed-report", "oversized", "wrong-module", "relative",
                     "outside", "separator", "missing-clip", "different-clip", "swapped", "stale"):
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
                stub(tools / "timeout", 'test "$1 $2" = "--kill-after=10s 10m"\nshift 2\nexec "$@"')
                stub(tools / "curl", """for i in {1..100}; do
  test ! -f ready || exit 0
  sleep 0.01
done
exit 1""")
                server = Path("scripts/ci/tandoor_benchmark_server.py")
                (fixture / server).parent.mkdir(parents=True)
                (fixture / server).write_bytes((ROOT / server).read_bytes())
                smoke = Path("scripts/ci/tandoor_benchmark_smoke.py")
                # Exercise the verifier without opening ports on a developer machine.
                probe = 'raise OSError("hidden")' if mode == "busy" else "pass"
                (fixture / smoke).write_text((ROOT / smoke).read_text().replace("    wait_for_port()", "    " + probe))
                hashes = []
                for side in ("gradle", "tandoor"):
                    (scratch / "apks" / f"{side}.apk").write_text(side)
                    hashes.append(f"{hashlib.sha256(side.encode()).hexdigest()}  {side}.apk\n")
                (scratch / "qualified.sha256").write_text("".join(hashes))
                if mode != "missing-launcher":
                    stub(fixture / "scripts/ci/apksim", "exit 1")
                journey = Path("scripts/journeys.sh")
                stub(fixture / journey, (ROOT / journey).read_text())
                (fixture / "gradle-trace").write_text(smoke_trace("complete"))
                (fixture / "tandoor-trace").write_text(smoke_trace(mode))
                (fixture / "mode").write_text(mode)
                stub(fixture / "scripts/ci/nines-bin/nines", """echo hidden
test "$APKSIM_IMAGE" = stub
test -z "${UNTRUSTED_INPUT-}${GRADLE_USER_HOME-}${NINES_HOME-}"
test -x fake-frigate/build/install/fake-frigate/bin/fake-frigate
test -n "$SERVER_CP"
test "$TMPDIR" = "$PWD/build/nines/tmp"
test ! -f started
side=gradle
if test -f walks; then side=tandoor; fi
test "$NINES_APK" = "$PWD/build/qualified/$side.apk"
test "$(cat "$NINES_APK")" = "$side"
test "$*" = "test journeys/nines.yaml --apk $NINES_APK --levels J1 --only-nodes home,moments,settings,quick_switcher --out build/nines/smoke --fail-fast"
echo "$side" >> walks
mkdir build/nines/smoke
if test "$side" = tandoor && test "$(cat mode)" = no-second-trace; then exit 0; fi
cp "$side-trace" build/nines/smoke/trace.jsonl
if test "$(cat mode)" = swapped-apk; then echo hidden >> "$NINES_APK"; fi
if test "$(cat mode)" = smoke-failed; then exit 124; fi""")
                jar = fixture.resolve() / ".tandoor/main/fake-frigate/fake-frigate.jar"
                jar.parent.mkdir(parents=True)
                clip = "fake-frigate/two-seconds.mp4"
                resource = fixture / "fake-frigate/src/main/resources" / clip
                resource.parent.mkdir(parents=True)
                resource.write_bytes(b"clip")
                with ZipFile(jar, "w") as archive:
                    archive.writestr("com/meticulouscreations/homesafe/fakefrigate/MainKt.class", "stub")
                    if mode != "missing-clip":
                        archive.writestr(clip, "test" if mode == "different-clip" else "clip")
                dep = scratch.resolve() / "store/files/test/dependency with spaces.jar"
                dep.parent.mkdir(parents=True)
                dep.touch()
                paths = [str(jar), str(dep)]
                report = dict(ok=mode != "stale", module=":other" if mode == "wrong-module" else ":fake-frigate",
                              jar=str(jar), runtimeClasspath=paths)
                if mode == "relative":
                    paths[1] = "relative.jar"
                if mode == "swapped":
                    paths.reverse()
                if mode in ("outside", "separator"):
                    bad = fixture / "outside.jar" if mode == "outside" else dep.with_name("a:b.jar")
                    bad.touch()
                    paths[1] = str(bad.resolve())
                (fixture / "report").write_text({"malformed-report": "hidden", "oversized": " " * 1048576
                                                + json.dumps(report)}.get(mode, json.dumps(report)))
                stub(tools / "tandoor", """test -z "${UNTRUSTED_INPUT-}"
test "$*" = "build :fake-frigate --runtime-classpath --locked --json --once"
test -d build/qualified
cat >/dev/null
echo hidden >&2
if test "$(cat mode)" = stale-trace; then
  mkdir -p build/nines/smoke
  cp gradle-trace build/nines/smoke/trace.jsonl
fi
cat report
""" + ("exit 1" if mode == "build-failed" else ""))
                stub(scratch / "jdk/bin/java", """echo hidden
touch started
test "$#" = 9
test "$1" = -cp
test "$2" = "$(pwd -P)/.tandoor/main/fake-frigate/fake-frigate.jar:$(cd "$TANDOOR_STORE" && pwd -P)/files/test/dependency with spaces.jar"
test "$3" = com.meticulouscreations.homesafe.fakefrigate.MainKt
shift 3
test "$*" = "--port 8971 --host :: --advertise localhost"
touch ready
exec sleep 20""")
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
                    step = step.replace("timeout --", "cp samples build/startup-perf/runs.jsonl\nexit 0\ntimeout --", 1)
                env = dict(PATH=str(tools) + os.pathsep + os.environ["PATH"], RUNNER_TEMP=str(root),
                           GITHUB_SHA="abc", JAVA_HOME=str(scratch / "jdk"), ANDROID_HOME="/sdk",
                           APKSIM_IMAGE="stub", UNTRUSTED_INPUT="must be dropped")
                result = subprocess.run(["bash", "-c", step], env=env, cwd=root, text=True,
                                        capture_output=True, timeout=5)
                self.assertNotIn("hidden", result.stdout + result.stderr)
                expected = mode in ("complete", "missing", "empty", "malformed", "failed")
                self.assertEqual((fixture / "started").exists(), expected, result.stderr)
                self.assertEqual((fixture / "launched").exists(), expected, result.stderr)
                self.assertEqual(result.returncode == 0, mode == "complete", result.stderr)
                if mode == "complete":
                    self.assertEqual((fixture / "walks").read_text(), "gradle\ntandoor\n")
                    self.assertFalse((fixture / "build/nines").exists())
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
