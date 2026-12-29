"""Exercise CI's startup routing and isolated native command without real builds."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest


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
    def test_only_same_repository_pr_uses_pair_without_gradle_apk_caches(self):
        self.assertIn("NATIVE_PAIR: ${{ github.event_name == 'pull_request' && "
                      "github.event.pull_request.head.repo.full_name == github.repository }}", JOB)
        self.assertNotIn("already-tested.outputs.skip", JOB)
        self.assertIn("fetch-depth: 0", JOB)
        pin = re.search(r"ENGINE_SHA: ([a-f0-9]{40})\n", JOB).group(1)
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
        self.assertIn("github.ref == 'refs/heads/main' || steps.journey.outputs.smoke == 'true'", JOB)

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

    def route(self, event, native, base=None):
        for path in ("output", "env"):
            (self.root / path).unlink(missing_ok=True)
        subprocess.run(["bash", "-e", "-c", shell("Check there is a base")], cwd=self.app, check=True,
                       stdout=subprocess.PIPE, env=dict(self.env, EVENT_BASE_SHA=base or self.base,
                       GITHUB_EVENT_NAME=event, GITHUB_REF="refs/heads/main", NATIVE_PAIR=native))
        return ((self.root / "output").read_text(), (self.root / "env").read_text())

    def test_pr_skips_docs_and_main_retains_its_own_comparison(self):
        self.commit(self.app / "README.md")
        self.assertIn("build=false", self.route("pull_request", "true")[0])
        self.commit(self.app / "runtime.kt")
        for event, native in (("pull_request", "true"), ("pull_request", "false"),
                              ("push", "false"), ("workflow_dispatch", "false")):
            with self.subTest(event=event, native=native):
                outputs, env = self.route(event, native)
                self.assertEqual(outputs.splitlines(), ["build=true", "compare=true"])
                for side in ("BASE_APK", "HEAD_APK"):
                    self.assertEqual(f"{side}=" in env, native == "false")
        self.assertIn("compare=false", self.route("push", "false", "0" * 40)[0])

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
                                env=dict(self.env, ENGINE_SHA=pin, BASE_SHA=self.base, GITHUB_SHA=head),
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
