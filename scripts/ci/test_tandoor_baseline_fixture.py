"""Check the baseline workflow's fixture handoff without building or starting a server."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile


WORKFLOW = (Path(__file__).resolve().parents[2] / ".github/workflows/tandoor-baseline.yml").read_text()


class BaselineFixture(unittest.TestCase):
    def test_checkout_and_fixture_discovery(self):
        self.assertRegex(WORKFLOW, r"ENGINE_SHA: [0-9a-f]{40}\n")
        self.assertIn('test "$(git -C tandoor rev-parse HEAD)" = "$ENGINE_SHA"', WORKFLOW)
        self.assertEqual(WORKFLOW.count("persist-credentials: false"), 2)
        self.assertNotIn("BASELINE_PROFILE_TOKEN", WORKFLOW)
        self.assertNotIn("create-pull-request", WORKFLOW)
        self.assertEqual(WORKFLOW.count("secrets."), 1)
        self.assertIn("GOOGLE_SERVICES_JSON: ${{ secrets.GOOGLE_SERVICES_JSON }}", WORKFLOW)
        self.assertIn('cd app\n          test -s scripts/ci/test_tandoor_baseline.py', WORKFLOW)
        self.assertIn('discover("scripts/ci", pattern="test_tandoor_baseline*.py")', WORKFLOW)
        self.assertIn("working-directory: tandoor/engine", WORKFLOW)
        self.assertEqual(WORKFLOW.count("working-directory: app\n"), 2)

    def test_locked_server_and_emulator_arguments(self):
        self.assertNotIn("./gradlew", WORKFLOW)
        self.assertNotIn("installDist", WORKFLOW)
        self.assertIn('git clone --quiet --no-local --no-tags --depth=1 . "$scratch/server"', WORKFLOW)
        self.assertIn('test "$(git rev-parse HEAD)" = "$GITHUB_SHA"', WORKFLOW)
        self.assertIn('TANDOOR_STORE="$scratch/store" TANDOOR_THREADS=2 TANDOOR_STRICT_IMPORT=1', WORKFLOW)
        self.assertIn('> "$scratch/server.json" 2> "$scratch/server-build.log"', WORKFLOW)
        self.assertIn('build :fake-frigate --runtime-classpath --locked --json --once',
                      " ".join(WORKFLOW.replace("\\\n", " ").split()))
        self.assertIn('git diff --quiet "$GITHUB_SHA" -- tandoor.lock tandoor.xdl', WORKFLOW)
        self.assertIn('"$JAVA_HOME/bin/java" -cp "$cp_server" com.meticulouscreations.homesafe.fakefrigate.MainKt', WORKFLOW)
        self.assertIn('--port 8971 --host 127.0.0.1 --advertise 10.0.2.2 > "$scratch/server.log" 2>&1 &', WORKFLOW)

    def test_validate_in_server_clone_before_launch(self):
        run = WORKFLOW.split("<<'RUN'\n", 1)[1]
        script = run[:run.index("python3 -I -B app/scripts/ci/tandoor_server_port.py")] + 'printf "%s" "$cp_server"\n'
        with tempfile.TemporaryDirectory() as tmp:
            scratch = Path(tmp).resolve() / "qualification"
            validator = scratch / "server/scripts/ci/tandoor_benchmark_server.py"
            validator.parent.mkdir(parents=True)
            validator.write_text("""import os, sys
from pathlib import Path
scratch = Path.cwd().parent
assert Path.cwd().name == "server"
assert Path(os.environ["TANDOOR_STORE"]) == scratch / "store"
assert Path(os.environ["GRADLE_USER_HOME"]) == scratch / "gradle"
value = sys.stdin.read()
print(value)
sys.exit(value == "invalid")
""")
            for value in ("", "invalid", "first.jar:second.jar"):
                with self.subTest(value=value):
                    (scratch / "server.json").write_text(value)
                    result = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                                            env=dict(PATH=os.environ["PATH"], RUNNER_TEMP=str(scratch.parent)))
                    self.assertEqual(result.returncode == 0, value.endswith(".jar"))
                    self.assertEqual(result.stdout, value if result.returncode == 0 else "")

    def test_real_validator_accepts_locked_jar_and_rejects_wrong_store(self):
        run = WORKFLOW.split("<<'RUN'\n", 1)[1]
        script = run.split("python3 -I -B app/scripts/ci/tandoor_server_port.py", 1)[0]
        script += 'printf "%s" "$cp_server"\n'
        with tempfile.TemporaryDirectory(prefix="server path ") as tmp:
            scratch = Path(tmp).resolve() / "qualification"
            root = scratch / "server"
            validator = root / "scripts/ci/tandoor_benchmark_server.py"
            validator.parent.mkdir(parents=True)
            validator.write_bytes(Path(__file__).with_name(validator.name).read_bytes())
            clip = "fake-frigate/two-seconds.mp4"
            source = root / "fake-frigate/src/main/resources" / clip
            source.parent.mkdir(parents=True)
            source.write_bytes(b"test clip")
            jar = root / ".tandoor/main/fake-frigate/fake-frigate.jar"
            jar.parent.mkdir(parents=True)
            with ZipFile(jar, "w") as z:
                z.writestr("com/meticulouscreations/homesafe/fakefrigate/MainKt.class", b"class")
                z.writestr(clip, source.read_bytes())
            for folder, good in (("store/files", True), ("gradle/caches/modules-2/files-2.1", True),
                                 ("elsewhere", False)):
                dep = scratch / folder / "lib.jar"
                dep.parent.mkdir(parents=True)
                dep.touch()
                cp = [str(jar), str(dep)]
                (scratch / "server.json").write_text(json.dumps(dict(
                    ok=True, module=":fake-frigate", jar=str(jar), runtimeClasspath=cp)))
                result = subprocess.run(["bash", "-c", script], cwd=tmp, text=True, capture_output=True,
                                        env=dict(PATH=os.environ["PATH"], RUNNER_TEMP=str(scratch.parent)))
                self.assertEqual(result.returncode == 0, good)
                self.assertEqual(result.stdout, os.pathsep.join(cp) if good else "")

    def test_validator_rejects_other_reports_and_incomplete_jars(self):
        main = "com/meticulouscreations/homesafe/fakefrigate/MainKt.class"
        clip = "fake-frigate/two-seconds.mp4"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            source = root / "fake-frigate/src/main/resources" / clip
            jar = root / ".tandoor/main/fake-frigate/fake-frigate.jar"
            dep = root / "store/files/lib.jar"
            joined = root / "store/files/a:b.jar"
            for path in (source, jar, dep, joined):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"clip")
            good = dict(ok=True, module=":fake-frigate", jar=str(jar), runtimeClasspath=[str(jar), str(dep)])
            files = {main: "class", clip: "clip"}
            env = dict(TANDOOR_STORE=str(root / "store"), GRADLE_USER_HOME=str(root / "gradle"))
            for report, entries, valid in (
                (good, files, True), (dict(good, ok=False), files, False), (dict(good, module=":other"), files, False),
                *((dict(good, runtimeClasspath=cp), files, False) for cp in
                  ([str(jar)], [str(dep), str(jar)], [str(jar), "lib.jar"], [str(jar), str(joined)])),
                (good, {main: "class"}, False), (good, {clip: "clip"}, False), (good, {main: "class", clip: "test"}, False),
            ):
                with self.subTest(report=report, entries=entries):
                    with ZipFile(jar, "w") as z:
                        for name, data in entries.items():
                            z.writestr(name, data)
                    result = subprocess.run([sys.executable, "-I", "-B", Path(__file__).with_name("tandoor_benchmark_server.py")],
                                            cwd=root, env=env, input=json.dumps(report), text=True, capture_output=True)
                    self.assertEqual(result.returncode == 0, valid)
                    self.assertEqual(bool(result.stdout), valid)

    def test_require_both_services_before_and_after_headless_capture(self):
        run = WORKFLOW.split("<<'RUN'\n", 1)[1].split("\n          RUN\n", 1)[0]
        checks = run[run.index("check_services()"):]
        script = """
set -eu
server=11 cameras=12 scratch="$TMPDIR"
stage=before
kill() { test "$#" -eq 2 && test "$1" = -0 && test "$stage-$2" != "$fault"; }
bash() {
    test "$*" = "tandoor/engine/tests/headless.sh bash $scratch/capture.sh"
    echo private-log
    echo private-error >&2
    echo captured >&3
    stage=after
    test "$fault" != driver
}
""" + checks
        for fault in ("none", "driver", "before-11", "before-12", "after-11", "after-12"):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                result = subprocess.run(["bash", "-c", script], text=True, capture_output=True,
                                        env=dict(PATH=os.environ["PATH"], TMPDIR=tmp, fault=fault))
                self.assertEqual(result.stderr, "")
                self.assertEqual(result.returncode == 0, fault == "none", result.stderr)
                self.assertEqual(result.stdout, "" if fault.startswith("before-") else "captured\n")

    def test_capture_only_on_expected_emulator_and_api(self):
        capture = WORKFLOW.split("<<'CAPTURE'\n", 1)[1].split("\n          CAPTURE\n", 1)[0]
        script = """
exec 3>&1 >/dev/null
adb() {
    test "$1" = -s
    test "$2" = emulator-5554
    if [[ "$4" = getprop ]]; then echo "$sdk"; fi
}
python3() { echo "$PWD $*"; }
""" + capture
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp).resolve() / "app"
            app.mkdir()
            for serial, sdk, good in (("emulator-5554", "34", True),
                                      ("emulator-5554", "33", False), ("physical", "34", False)):
                result = subprocess.run(["bash", "-c", script, "capture", "--device", serial], cwd=tmp,
                                        capture_output=True, text=True,
                                        env=dict(PATH=os.environ["PATH"], RUNNER_TEMP=tmp, sdk=sdk))
                self.assertEqual(result.returncode == 0, good, result.stderr)
                self.assertEqual(result.stdout,
                                 f"{app} -B scripts/ci/tandoor_baseline.py capture {tmp}/baseline-build {serial}\n"
                                 if good else "")
