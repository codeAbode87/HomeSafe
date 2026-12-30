"""Exercise CI's startup routing and isolated native command without real builds."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest

from scripts.ci import tandoor_startup, tandoor_startup_key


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
    def test_every_event_uses_the_tandoor_pair_without_gradle(self):
        self.assertIn("EVENT_BASE_SHA: ${{ github.event_name == 'pull_request' && "
                      "github.event.pull_request.base.sha || github.event.before }}", JOB)
        self.assertNotIn("already-tested.outputs.skip", JOB)
        self.assertIn("fetch-depth: 0", JOB)
        pin = re.search(r"ENGINE_SHA: ([a-f0-9]{40})\n", JOB).group(1)
        self.assertEqual(pin, tandoor_startup.ENGINE_SHA)
        steps = JOB.split("\n      - ")[1:]
        for gradle in ("setup-gradle@", "gradlew", "startup-build.sh"):
            self.assertNotIn(gradle, JOB)
        # The one cache: the APK main built from the base's inputs, saved by main alone.
        restore, newest, save = [s for s in steps if "actions/cache" in s]
        # An APK of other inputs is never downloaded: only its name, to say what differs.
        self.assertIn("lookup-only: true", newest)
        self.assertIn("restore-keys: " + tandoor_startup_key.PREFIX + "\n", newest)
        self.assertIn("steps.startup-cache.outputs.cache-hit != 'true'\n", newest)
        self.assertNotIn("startup-newest", JOB.split("id: native-pair", 1)[1])
        self.assertTrue(restore.startswith("uses: actions/cache/restore@"))
        self.assertTrue(save.startswith("uses: actions/cache/save@"))
        self.assertNotIn("restore-keys", restore)
        self.assertIn("id: startup-cache", restore)
        self.assertIn("BASE_CACHE_HIT: ${{ steps.startup-cache.outputs.cache-hit }}", JOB)
        for step, side in ((restore, "base"), (save, "head")):
            self.assertIn("key: ${{ steps.inputs.outputs.%s-key }}\n" % side, step + "\n")
            self.assertIn("steps.inputs.outputs.%s-key != ''" % side, step)
        identify = next(s for s in steps if "id: inputs" in s)
        self.assertIn("if: steps.base.outputs.build == 'true'\n", identify)
        self.assertIn('--base "$BASE_SHA" --head "$GITHUB_SHA"', identify)
        self.assertLess(JOB.index("actions/setup-java@"), JOB.index("id: inputs"))
        self.assertLess(JOB.index("id: inputs"), JOB.index("id: startup-cache"))
        for step in (restore, save):
            self.assertIn("path: ${{ runner.temp }}/startup-saved\n", step)
        keep = next(s for s in steps if "id: keep" in s)
        self.assertIn("if: github.ref == 'refs/heads/main' && steps.compare.outcome == 'success'\n", keep)
        self.assertIn("steps.keep.outcome == 'success' && ", save)
        self.assertNotIn("||", save.split("steps.keep.outcome == 'success'")[1].split("(")[0])
        self.assertLess(JOB.index("name: Require both startup checks"), JOB.index("id: keep"))
        engine = next(s for s in steps if "repository: aglose/tandoor" in s)
        self.assertIn("persist-credentials: false", engine)
        self.assertIn("ref: ${{ env.ENGINE_SHA }}", engine)
        pair = next(s for s in steps if "Build both benchmark APKs with pinned Tandoor" in s)
        for step in (engine, pair):
            self.assertIn("if: steps.base.outputs.build == 'true'", step)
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

    def route(self, event, base=None, *, ref=None, fail=False, head=None):
        for path in ("output", "env"):
            (self.root / path).unlink(missing_ok=True)
        if not ref:
            ref = "refs/pull/123/merge" if event == "pull_request" else "refs/heads/main"
        env = dict(self.env, EVENT_BASE_SHA=self.base if base is None else base, GITHUB_EVENT_NAME=event,
                   GITHUB_REF=ref, GITHUB_SHA=head or self.git("rev-parse", "HEAD"))
        result = subprocess.run(["bash", "-e", "-c", shell("Check there is a base")], cwd=self.app,
                                capture_output=True, text=True, env=env)
        output = self.root / "output"
        if fail:
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertFalse(output.exists() and "build=true" in output.read_text())
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        env = self.root / "env"
        return output.read_text(), env.read_text() if env.exists() else ""

    def test_pr_skips_docs_but_main_push_and_manual_run_both_build(self):
        docs = self.commit(self.app / "README.md")
        self.assertIn("build=false", self.route("pull_request")[0])
        for event in ("push", "workflow_dispatch"):
            self.assertEqual(self.route(event)[0].splitlines(), ["build=true", "compare=true"])
        # An ordinary app change is left to main as well.
        self.commit(self.app / "runtime.kt")
        self.assertIn("build=false", self.route("pull_request")[0])
        self.commit(self.app / "tandoor.lock")
        self.git("update-ref", "refs/remotes/origin/main", docs)
        for event, ref, expected in (
                ("pull_request", None, self.base),
                ("push", None, self.base),
                ("workflow_dispatch", None, self.git("rev-parse", "HEAD^")),
                ("workflow_dispatch", "refs/heads/topic", docs)):
            with self.subTest(event=event, ref=ref):
                outputs, env = self.route(event, ref=ref)
                self.assertEqual(outputs.splitlines(), ["build=true", "compare=true"])
                self.assertIn("BASE_SHA=" + expected, env.splitlines())
        # A branch with nothing of its own has nothing to compare, but main never skips.
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.assertEqual(self.route("workflow_dispatch", ref="refs/heads/topic")[0].splitlines(),
                         ["compare=false", "build=false"])

    def test_native_rejects_invalid_identical_and_unrelated_bases(self):
        # A root commit cannot supply the parent required by manual main.
        self.route("workflow_dispatch", fail=True)
        head = self.commit(self.app / "runtime.kt")
        unrelated = self.git("-c", "user.name=CI", "-c", "user.email=ci@example.org",
                             "commit-tree", "HEAD^{tree}", "-m", "unrelated")
        for event in ("pull_request", "push"):
            for base in ("", "HEAD^", "0" * 40, "f" * 40, head, unrelated):
                with self.subTest(event=event, base=base):
                    self.route(event, base, fail=True)
        for event in ("pull_request", "push", "workflow_dispatch"):
            self.route(event, fail=True, head=self.base)
        # Inject bad manual parent resolutions without replacing the ancestry
        # checks or the HEAD lookup with a stub.
        self.env["REAL_GIT"] = shutil.which("git")
        executable(self.root / "git", """case "$*" in
  *"HEAD^"*) echo "$PARENT" ;;
  *) exec "$REAL_GIT" "$@" ;;
esac""")
        for parent in ("invalid", head, unrelated):
            self.env["PARENT"] = parent
            self.route("workflow_dispatch", fail=True)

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
                                        env=dict(self.env, APKSIM_IMAGE="fake", STATUS=str(status)),
                                        text=True, capture_output=True)
                self.assertEqual(result.returncode, status, result.stderr)
        self.assertFalse((self.root / "gradle-ran").exists())

    def test_equal_inputs_get_one_key_from_the_workflow_step(self):
        for name in (*tandoor_startup_key.BUILDER, "tandoor_startup_key.py"):
            shutil.copyfile(ROOT / "scripts/ci" / name, self.app / "scripts/ci" / name)
        (self.root / "java").mkdir()
        (self.root / "java/release").write_text("21")
        (self.app / "androidApp").mkdir()
        (self.app / "androidApp/tandoor.xdl").write_text("model")
        self.git("add", "-A")
        base = self.commit(self.app / "gradle.properties")
        docs = self.commit(self.app / "README.md")
        app = self.commit(self.app / "runtime.kt")
        step = JOB.split("id: inputs", 1)[1].split("        run: ", 1)[1].split("\n", 1)[0]
        keys = []
        for head in (docs, app):
            (self.root / "output").unlink(missing_ok=True)
            subprocess.run(["bash", "-e", "-c", step], cwd=self.app, check=True,
                           env=dict(self.env, BASE_SHA=base, GITHUB_SHA=head, ENGINE_SHA="a" * 40,
                                    SDK_PACKAGES="ndk;28", RUNNER_OS="Linux"))
            keys.append(dict(line.split("=", 1) for line in (self.root / "output").read_text().splitlines()))
        self.assertTrue(keys[0]["base-key"])
        self.assertEqual(keys[0]["base-key"], keys[0]["head-key"])
        self.assertEqual(keys[0]["base-key"], keys[1]["base-key"])
        self.assertNotIn(keys[1]["head-key"], ("", keys[1]["base-key"]))

    def native_build(self, hit="true", pair_status=0, server_status=0, restored="false", ref="refs/pull/123/merge"):
        # Even a partial restore can leave an APK behind. Only an exact hit may use it.
        saved = self.root / "startup-saved/head.apk"
        saved.parent.mkdir()
        saved.write_text("stale")
        args = ["--saved-base", str(saved)] if hit == "true" else []
        if hit == "true" and ref != "refs/heads/main":
            args.append("--reuse-head")
        if restored == "true":
            args += ["--outputs", "/main/outputs"]
        head = self.commit(self.app / "runtime.kt")
        engine = self.app / ".startup-engine-101"
        sdk = engine / "engine/tests/install_sdk.py"
        sdk.parent.mkdir(parents=True)
        sdk.write_text("import sys\nassert sys.argv[1:] == ['ndk;28', 'platform-tools']  # no SDK downloads")
        self.git("init", "-q", cwd=engine)
        pin = self.commit(engine / "pin", cwd=engine)
        for binary in ("llvm-strip", "llvm-objcopy"):
            executable(self.root / "sdk/ndk/28.2.13676358/toolchains/llvm/prebuilt/linux-x86_64/bin" / binary, ":")
        # What .github/actions/tandoor-engine leaves behind; this step no longer compiles.
        executable(engine / "engine/target/release/tandoor", ":")
        self.assertNotIn("gradlew", shell("Build both benchmark APKs"))
        def overlap(side, other, status):
            return f"""# Neither builder can complete unless the other is already running.
import time
Path("{side}-started").touch()
for _ in range(500):
    if Path("{other}-started").exists():
        break
    time.sleep(0.01)
assert Path("{other}-started").exists()
if {status}:
    sys.exit({status})
"""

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
%s
runtime.mkdir(mode=0o700)
(runtime / "fixture").touch()
launcher = Path("fake-frigate/build/install/fake-frigate/bin/fake-frigate")
launcher.parent.mkdir(parents=True)
launcher.write_text(f'#!/bin/sh\\ntest -f "{runtime}/fixture"\\n')
launcher.chmod(0o700)
''' % (head, overlap("server", "pair", server_status)))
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
assert sys.argv[7:] == %r
%s
assert engine.is_absolute() and not engine.is_relative_to(Path.cwd())
assert (engine / "engine/target/release/tandoor").is_file()
out = Path("build/startup-perf")
out.mkdir(parents=True)
for side in ("base", "head"):
    (out / f"{side}.apk").write_text(side)
''' % (self.base, head, args, overlap("pair", "server", pair_status)))
        result = subprocess.run(["bash", "-c", shell("Build both benchmark APKs")], cwd=self.app,
                                env=dict(self.env, ENGINE_SHA=pin, SDK_PACKAGES="ndk;28 platform-tools", BASE_SHA=self.base, GITHUB_SHA=head,
                                         GITHUB_EVENT_NAME="pull_request", BASE_CACHE_HIT=hit, GITHUB_REF=ref,
                                         RESTORED=restored, OUTPUTS="/main/outputs"),
                                text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, server_status or pair_status, result.stderr)
        self.assertTrue((self.app / "fixture-tested").is_file())
        self.assertFalse(list(self.root.glob("startup-pair.*")))

    def test_a_pull_request_starts_from_what_main_compiled(self):
        self.assertIn("with: { mode: restore, family: benchmarkRelease, ", JOB)
        self.native_build(restored="true")

    def test_main_never_reuses_a_head(self):
        self.native_build(ref="refs/heads/main")

    def test_a_miss_is_explained_in_one_notice(self):
        for name in (*tandoor_startup_key.BUILDER, "tandoor_startup_key.py"):
            shutil.copyfile(ROOT / "scripts/ci" / name, self.app / "scripts/ci" / name)
        result = subprocess.run(["bash", "-e", "-c", shell("Say why there is no saved base")], cwd=self.app, text=True,
                                env=dict(self.env, WANTED="startup-apk-v3-a", NEWEST=""), capture_output=True, check=True)
        self.assertEqual(result.stdout, "::notice title=Cold launch base::main has no saved APK for the base. "
                                        "main has saved none that GitHub still keeps.\n")

    def test_miss_ignores_stale_apk(self):
        self.native_build(hit="")

    def test_partial_restore_and_failed_server_block_launches(self):
        self.native_build(hit="false", server_status=19)
        self.assertTrue((self.app / "build/startup-perf/head.apk").exists())

    def test_failed_pair_still_waits_for_server(self):
        self.native_build(pair_status=23)
        self.assertTrue((self.root / "startup-server-101-2/fixture").exists())

    def test_native_step_keeps_the_locked_server_for_smoke_and_timings(self):
        self.native_build()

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
