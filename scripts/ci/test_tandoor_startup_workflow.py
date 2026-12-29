"""Exercise CI's startup routing and isolated native command without real builds."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest

from scripts.ci import tandoor_startup_overlay as overlay


ROOT = Path(__file__).resolve().parents[2]
JOB = (ROOT / ".github/workflows/ci.yml").read_text().split("\n  startup-perf:\n", 1)[1].split("\n  # Where the iOS", 1)[0]


def shell(step):
    body = JOB.split("- name: " + step, 1)[1].split("        run: |\n", 1)[1]
    return textwrap.dedent(body.split("\n      - ", 1)[0])


def executable(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nset -eu\n" + text + "\n")
    path.chmod(0o700)


class StartupWorkflow(unittest.TestCase):
    def test_main_and_same_repository_pr_use_pair_without_gradle_apk_caches(self):
        self.assertIn("NATIVE_PAIR: ${{ (github.event_name == 'pull_request' && "
                      "github.event.pull_request.head.repo.full_name == github.repository) || "
                      "((github.event_name == 'push' || github.event_name == 'workflow_dispatch') && "
                      "github.ref == 'refs/heads/main') }}", " ".join(JOB.split()))
        self.assertIn("EVENT_BASE_SHA: ${{ github.event_name == 'pull_request' && "
                      "github.event.pull_request.base.sha || github.event.before }}", JOB)
        self.assertNotIn("already-tested.outputs.skip", JOB)
        self.assertIn("fetch-depth: 0", JOB)
        pin = re.search(r"ENGINE_SHA: ([a-f0-9]{40})\n", JOB).group(1)
        self.assertEqual(pin, overlay.ENGINE_SHA)
        self.assertIn(f"ENGINE_SHA: {pin}\n", (ROOT / ".github/workflows/tandoor-benchmark.yml").read_text())
        steps = JOB.split("\n      - ")[1:]
        gradle = [s for s in steps if any(x in s for x in ("cache/restore@", "cache/save@", "setup-gradle@",
                                                          "startup-build.sh ", "Keep this benchmark APK\n"))]
        self.assertEqual(7, len(gradle))
        for step in gradle:
            self.assertIn("if: env.NATIVE_PAIR != 'true' &&", step)
        engine = next(s for s in steps if "repository: aglose/tandoor" in s)
        self.assertIn("persist-credentials: false", engine)
        self.assertIn("ref: ${{ env.ENGINE_SHA }}", engine)
        pair = next(s for s in steps if "Build both benchmark APKs with pinned Tandoor" in s)
        for step in (engine, pair):
            self.assertIn("if: env.NATIVE_PAIR == 'true' && steps.base.outputs.build == 'true'", step)
            self.assertNotIn("secrets.", step)
            self.assertNotIn("*android-gradle", step)
        self.assertIn('NINES_APK="$PWD/build/startup-perf/head.apk" scripts/journeys.sh smoke', JOB)
        self.assertIn('scripts/ci/startup-perf.py "$APKSIM_IMAGE" build/startup-perf/base.apk build/startup-perf/head.apk', JOB)
        smoke = next(s for s in steps if "id: smoke" in s)
        timing = next(s for s in steps if s.startswith("name: Compare cold launches"))
        self.assertIn("if: steps.base.outputs.build == 'true' && (github.ref == 'refs/heads/main' "
                      "|| steps.journey.outputs.smoke == 'true')", smoke)
        self.assertIn("id: compare", timing)
        self.assertIn("if: steps.base.outputs.compare == 'true'\n", timing)
        guard = next(s for s in steps if s.startswith("name: Require both startup checks"))
        self.assertIn("if: github.ref == 'refs/heads/main' && (steps.native-pair.outcome != 'success' || "
                      "steps.smoke.outcome != 'success' || steps.compare.outcome != 'success')", guard)
        self.assertLess(JOB.index("id: compare"), JOB.index("name: Require both startup checks"))
        blocked = subprocess.run(["bash", "-e", "-c", shell("Require both startup checks")],
                                 env=self.env, cwd=self.app, capture_output=True)
        self.assertEqual(blocked.returncode, 1)
        for step in (pair, smoke, timing, guard):
            self.assertNotIn("continue-on-error", step)
        self.assertLess(JOB.index("id: native-pair"), JOB.index("id: smoke"))
        self.assertLess(JOB.index("id: smoke"), JOB.index("name: Compare cold launches"))

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.app = self.root / "app"
        self.app.mkdir()
        self.env = dict(PATH=f"{self.root}:{os.environ['PATH']}", RUNNER_TEMP=str(self.root),
                        HOME=str(self.root), GITHUB_OUTPUT=str(self.root / "output"),
                        GITHUB_ENV=str(self.root / "env"), GITHUB_RUN_ID="101", GITHUB_RUN_ATTEMPT="2",
                        ANDROID_HOME=str(self.root / "sdk"), JAVA_HOME=str(self.root / "java"),
                        HOMESAFE_CACHE_PASSWORD="must-not-reach-either-build", ALREADY_TESTED="true")
        self.git("init", "-q")
        self.base = self.commit(self.app / "app.kt")
        scripts = self.app / "scripts/ci"
        scripts.mkdir(parents=True)
        shutil.copyfile(ROOT / "scripts/ci/startup-inputs.py", scripts / "startup-inputs.py")

    def git(self, *args, cwd=None):
        return subprocess.check_output(["git", *args], cwd=cwd or self.app, env=self.env, text=True).strip()

    def commit(self, path, cwd=None):
        path.write_text("fixture")
        self.git("add", path.name, cwd=cwd)
        self.git("-c", "user.name=CI", "-c", "user.email=ci@example.org", "commit", "-qm", "fixture", cwd=cwd)
        return self.git("rev-parse", "HEAD", cwd=cwd)

    def route(self, event, native, base=None, *, ref=None, fail=False, head=None):
        for path in ("output", "env"):
            (self.root / path).unlink(missing_ok=True)
        if not ref:
            ref = "refs/pull/123/merge" if event == "pull_request" else "refs/heads/main"
        env = dict(self.env, EVENT_BASE_SHA=self.base if base is None else base, GITHUB_EVENT_NAME=event,
                   GITHUB_REF=ref, NATIVE_PAIR=native, GITHUB_SHA=head or self.git("rev-parse", "HEAD"))
        result = subprocess.run(["bash", "-e", "-c", shell("Check there is a base")], cwd=self.app,
                                capture_output=True, text=True, env=env)
        output = self.root / "output"
        if fail:
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertFalse(output.exists() and "build=true" in output.read_text())
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        return output.read_text(), (self.root / "env").read_text()

    def test_pr_skips_docs_but_main_push_and_manual_run_both_build(self):
        docs = self.commit(self.app / "README.md")
        self.assertIn("build=false", self.route("pull_request", "true")[0])
        for event in ("push", "workflow_dispatch"):
            self.assertEqual(self.route(event, "true")[0].splitlines(), ["build=true", "compare=true"])
        self.commit(self.app / "runtime.kt")
        self.git("update-ref", "refs/remotes/origin/main", docs)
        for event, native, ref, expected in (
                ("pull_request", "true", None, self.base),
                ("pull_request", "false", None, self.base),
                ("push", "true", None, self.base),
                ("workflow_dispatch", "true", None, docs),
                ("workflow_dispatch", "false", "refs/heads/topic", docs)):
            with self.subTest(event=event, native=native):
                outputs, env = self.route(event, native, ref=ref)
                self.assertEqual(outputs.splitlines(), ["build=true", "compare=true"])
                self.assertIn("BASE_SHA=" + expected, env.splitlines())
                for side in ("BASE_APK", "HEAD_APK"):
                    self.assertEqual(f"{side}=" in env, native == "false")

    def test_native_rejects_invalid_identical_and_unrelated_bases(self):
        # A root commit cannot supply the parent required by manual main.
        self.route("workflow_dispatch", "true", fail=True)
        head = self.commit(self.app / "runtime.kt")
        unrelated = self.git("-c", "user.name=CI", "-c", "user.email=ci@example.org",
                             "commit-tree", "HEAD^{tree}", "-m", "unrelated")
        for event in ("pull_request", "push"):
            for base in ("", "HEAD^", "0" * 40, "f" * 40, head, unrelated):
                with self.subTest(event=event, base=base):
                    self.route(event, "true", base, fail=True)
        for event in ("pull_request", "push", "workflow_dispatch"):
            self.route(event, "true", fail=True, head=self.base)
        # Inject bad manual parent resolutions without replacing the ancestry
        # checks or the HEAD lookup with a stub.
        self.env["REAL_GIT"] = shutil.which("git")
        executable(self.root / "git", """case "$*" in
  *"HEAD^"*) echo "$PARENT" ;;
  *) exec "$REAL_GIT" "$@" ;;
esac""")
        for parent in ("invalid", head, unrelated):
            self.env["PARENT"] = parent
            self.route("workflow_dispatch", "true", fail=True)

    def test_go2rtc_uses_only_verified_ffmpeg_directory(self):
        step = shell("Start the fake Frigate and go2rtc test patterns")
        for removed in ("apt-get", "pkill", "dpkg", "ffmpeg-install", "GITHUB_PATH"):
            self.assertNotIn(removed, JOB)
        self.assertIn("unittest discover -s scripts/ci -p 'test_tandoor_startup*.py'", JOB)
        (self.app / "build/startup-perf").mkdir(parents=True)
        scripts = self.app / "scripts/ci"
        executable(scripts / "startup-ffmpeg.sh", 'echo "$BIN"; exit "$STATUS"')
        executable(self.root / "nohup", ":")
        executable(self.root / "curl", ":")
        executable(self.root / "ffmpeg", "exit 99")
        executable(scripts / "go2rtc-testsrc.sh", 'test "$1" = build/startup-perf; ffmpeg')
        good = self.root / "verified bin"
        executable(good / "ffmpeg", 'touch "$RUNNER_TEMP/patterns"')
        disabled = self.root / "disabled"
        disabled.mkdir()
        (disabled / "ffmpeg").touch()
        for directory, status in (("", 0), ("relative", 0), (str(good) + ":" + str(self.root), 0),
                                  (str(good) + "\nextra", 0), (str(disabled), 0), (str(good), 19),
                                  (str(good), 0)):
            with self.subTest(directory=directory, status=status):
                result = subprocess.run(["bash", "-e", "-c", step], cwd=self.app, capture_output=True,
                                        env=dict(self.env, BIN=directory, STATUS=str(status)), timeout=5)
                passed = directory == str(good) and status == 0
                self.assertEqual(result.returncode == 0, passed, result.stderr)
                self.assertEqual((self.root / "patterns").exists(), passed)

    def test_native_smoke_and_timings_use_fresh_output_and_propagate_failures(self):
        output = self.app / "build/startup-perf"
        output.mkdir(parents=True)
        for side in ("base", "head"):
            (output / f"{side}.apk").write_text(side)
        executable(self.root / "python3", 'test "$1 $2" = "-m pip"')
        executable(self.root / "docker", 'test "$*" = "pull --quiet $APKSIM_IMAGE"')
        executable(self.app / "gradlew", 'touch "$RUNNER_TEMP/gradle-ran"; exit 99')
        executable(self.app / "scripts/journeys.sh", """test "$1" = smoke
test "$NINES_APK" = "$PWD/build/startup-perf/head.apk"
test "$(cat "$NINES_APK")" = head
exit "$STATUS" """)
        executable(self.app / "scripts/ci/startup-perf.py", """test "$1" = "$APKSIM_IMAGE"
test "$(cat "$2")" = base
test "$(cat "$3")" = head
exit "$STATUS" """)
        for step in ("Sign in and navigate", "Compare cold launches"):
            for status in (0, 23):
                result = subprocess.run(["bash", "-e", "-c", shell(step)], cwd=self.app,
                                        env=dict(self.env, NATIVE_PAIR="true", APKSIM_IMAGE="fake", STATUS=str(status)),
                                        text=True, capture_output=True)
                self.assertEqual(result.returncode, status, result.stderr)
        self.assertFalse((self.root / "gradle-ran").exists())

    def test_model_qualification_routing_and_failure(self):
        step = shell("Build both benchmark APKs")
        start = step.index("isolated=(")
        self.assertLess(step.index("install -m 700"), start)
        script = step[start:step.index('"${isolated[@]}" python3 -I -B scripts/ci/tandoor_startup.py')]
        marker = self.app / "qualified"
        scripts = self.app / "scripts/ci"

        def run(event, base, head, expected, status=0):
            marker.unlink(missing_ok=True)
            (scripts / "qualify_startup_model.py").write_text("""import os, sys
from pathlib import Path
assert sys.flags.isolated and sys.dont_write_bytecode
assert sys.argv[1:] == ["--engine", "fixture-engine", "--head", %r]
assert "HOMESAFE_CACHE_PASSWORD" not in os.environ
assert os.environ["TANDOOR_THREADS"] == "2" and os.environ["TANDOOR_CMDLINE_TOOLS"] == "24.0"
assert set(os.environ) <= {"PATH", "HOME", "TMPDIR", "JAVA_HOME", "ANDROID_HOME", "TANDOOR_THREADS",
                           "TANDOOR_CMDLINE_TOOLS", "LC_CTYPE", "__CF_USER_TEXT_ENCODING"}
Path("qualified").touch()
sys.exit(%d)
""" % (head, status))
            env = dict(self.env, scratch=str(self.root), engine="fixture-engine", BASE_SHA=base,
                       GITHUB_SHA=head, GITHUB_EVENT_NAME=event)
            result = subprocess.run(["bash", "-euo", "pipefail", "-c", script + "echo continued"],
                                    cwd=self.app, env=env, capture_output=True)
            self.assertEqual(marker.exists(), expected, result.stderr)
            return result.returncode

        base = self.base
        for filename in ("tandoor_startup_model.py", "tandoor_startup_snapshot.py", "qualify_startup_model.py",
                         "test_tandoor_startup_model.py", "test_tandoor_startup_snapshot.py",
                         "test_tandoor_startup_qualification.py", "tandoor_startup_overlay.py",
                         "test_tandoor_startup_overlay.py", "tandoor_startup.py",
                         "regenerate_startup_model.py", "test_tandoor_startup_regeneration.py"):
            with self.subTest(filename=filename):
                head = self.commit(scripts / filename, cwd=scripts)
                self.assertEqual(run("pull_request", base, head, True), 0)
                base = head
        for filename in ("ci/benchmarkRelease/manifest.json", ".github/workflows/ci.yml", "tandoor.lock",
                         "features/home/tandoor.xdl", "gradle/libs.versions.toml", "androidApp/build.gradle.kts"):
            with self.subTest(filename=filename):
                path = self.app / filename
                path.parent.mkdir(exist_ok=True, parents=True)
                head = self.commit(path, cwd=path.parent)
                self.assertEqual(run("pull_request", base, head, True), 0)
                base = head
        for event in ("workflow_dispatch", "push"):
            self.assertEqual(run(event, self.base, head, False), 0)
        self.assertEqual(run("pull_request", self.base, head, True, 23), 23)
        unrelated = self.commit(self.app / "runtime.kt")
        self.assertEqual(run("pull_request", head, unrelated, False), 0)
        self.assertNotEqual(run("pull_request", "f" * 40, unrelated, False), 0)

    def test_native_step_keeps_the_locked_server_for_smoke_and_timings(self):
        head = self.commit(self.app / "runtime.kt")
        engine = self.app / ".startup-engine-101"
        sdk = engine / "engine/tests/install_sdk.py"
        sdk.parent.mkdir(parents=True)
        sdk.write_text("# no SDK downloads")
        self.git("init", "-q", cwd=engine)
        pin = self.commit(engine / "pin", cwd=engine)
        for binary in ("llvm-strip", "llvm-objcopy"):
            executable(self.root / "sdk/ndk/28.2.13676358/toolchains/llvm/prebuilt/linux-x86_64/bin" / binary, ":")
        executable(self.root / "cargo", 'mkdir -p "$3/release"\necho fixture > "$3/release/tandoor"')
        self.assertNotIn("gradlew", shell("Build both benchmark APKs"))
        (self.app / "scripts/ci/tandoor_startup_server.py").write_text('''import os, sys
from pathlib import Path
assert sys.flags.isolated and sys.dont_write_bytecode
required = {"PATH", "HOME", "TMPDIR", "RUNNER_TEMP", "JAVA_HOME", "ANDROID_HOME", "TANDOOR_CMDLINE_TOOLS"}
assert required <= set(os.environ) <= required | {"LC_CTYPE", "__CF_USER_TEXT_ENCODING"}
assert os.environ["TANDOOR_CMDLINE_TOOLS"] == "24.0"
assert sys.argv[1:4] == ["--head", %r, "--engine"]
assert (Path(sys.argv[4]) / "engine/target/release/tandoor").is_file()
assert sys.argv[5] == "--runtime"
runtime = Path(sys.argv[6])
assert runtime == Path(os.environ["RUNNER_TEMP"]) / "startup-server-101-2"
for key in ("HOME", "TMPDIR"):
    assert Path(os.environ[key]).is_relative_to(runtime.parent)
    assert not Path(os.environ[key]).is_relative_to(Path.cwd())
for side in ("base", "head"):
    assert Path(f"build/startup-perf/{side}.apk").read_text() == side
runtime.mkdir(mode=0o700)
(runtime / "fixture").touch()
launcher = Path("fake-frigate/build/install/fake-frigate/bin/fake-frigate")
launcher.parent.mkdir(parents=True)
launcher.write_text(f'#!/bin/sh\\ntest -f "{runtime}/fixture"\\n')
launcher.chmod(0o700)
''' % head)
        # Exercise the real discovery glob. Python 3.14 returns 5 for an empty suite.
        (self.app / "scripts/ci/test_tandoor_startup_fixture.py").write_text("""import unittest
from pathlib import Path


class Fixture(unittest.TestCase):
    def test_discovered(self):
        Path("fixture-tested").touch()
""")
        (self.app / "scripts/ci/tandoor_startup.py").write_text('''import os, sys
from pathlib import Path
assert sys.flags.isolated and sys.dont_write_bytecode
assert "HOMESAFE_CACHE_PASSWORD" not in os.environ
assert os.environ["TANDOOR_CMDLINE_TOOLS"] == "24.0"
assert sys.argv[1:6] == ["--base", %r, "--head", %r, "--engine"]
engine = Path(sys.argv[6])
assert engine.is_absolute() and not engine.is_relative_to(Path.cwd())
assert (engine / "engine/target/release/tandoor").is_file()
out = Path("build/startup-perf")
out.mkdir(parents=True)
for side in ("base", "head"):
    (out / f"{side}.apk").write_text(side)
''' % (self.base, head))
        result = subprocess.run(["bash", "-c", shell("Build both benchmark APKs")], cwd=self.app,
                                env=dict(self.env, ENGINE_SHA=pin, BASE_SHA=self.base, GITHUB_SHA=head,
                                         GITHUB_EVENT_NAME="pull_request"),
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.app / "fixture-tested").is_file())
        self.assertFalse(list(self.root.glob("startup-pair.*")))

        launcher = "fake-frigate/build/install/fake-frigate/bin/fake-frigate"
        self.assertIn(launcher, (ROOT / "journeys/nines.yaml").read_text())
        self.assertIn("nohup " + launcher, JOB)
        subprocess.run([self.app / launcher], cwd=self.app, check=True)
        self.assertIn("cleanup=true", (self.root / "output").read_text().splitlines())
        self.assertIn("if: always() && steps.native-pair.outputs.cleanup == 'true'", JOB)
        cleanup = "Remove the locked startup server runtime"
        self.assertLess(JOB.index("scripts/journeys.sh smoke"), JOB.index(cleanup))
        self.assertLess(JOB.index("scripts/ci/startup-perf.py"), JOB.index(cleanup))
        subprocess.run(["bash", "-e", "-c", shell(cleanup)], env=self.env, cwd=self.app, check=True)
        self.assertFalse((self.root / "startup-server-101-2").exists())
