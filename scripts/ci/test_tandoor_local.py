"""scripts/tandoor, with stand-ins for git, cargo, the JDK and the SDK, and the local tools that use it."""
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/tandoor"
PIN = json.loads((ROOT / "ci/benchmarkRelease/manifest.json").read_text())["engine"]

GIT = """#!/bin/sh
echo "git $*" >> "$TRACE"
[ "$1" = init ] && { mkdir -p "$3/engine"; exit; }
case "$*" in *rev-parse*) echo "$FETCHED" ;; esac
"""
CARGO = """#!/bin/sh
echo "cargo $*" >> "$TRACE"
[ -z "$BROKEN" ] || exit 1
mkdir -p "$3/release"
printf '#!/bin/sh\\necho "engine $* $JAVA_HOME $ANDROID_HOME"\\n' > "$3/release/tandoor"
chmod +x "$3/release/tandoor"
"""


def executable(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


class PinnedTandoor(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="tandoor local ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        executable(self.root / "bin/git", GIT)
        executable(self.root / "bin/cargo", CARGO)
        self.jdk = self.jdk_at("gradle/jdks/vendor/jdk-21/Contents/Home", "21.0.6")
        (self.root / "sdk/platforms").mkdir(parents=True)
        self.trace = self.root / "trace"
        self.program = self.root / f"home/.cache/homesafe-tandoor/{PIN}/tandoor"
        self.env = dict(PATH=f"{self.root / 'bin'}:/usr/bin:/bin", HOME=str(self.root / "home"), TRACE=str(self.trace), FETCHED=PIN,
                        BROKEN="", GRADLE_USER_HOME=str(self.root / "gradle"), ANDROID_HOME=str(self.root / "sdk"))

    def jdk_at(self, folder, version):
        home = self.root / folder
        executable(home / "bin/java", "#!/bin/sh\n")
        (home / "release").write_text(f'JAVA_VERSION="{version}"\n')
        return home

    def run_script(self, *args, **env):
        return subprocess.run([SCRIPT, *args], env=dict(self.env, **env), capture_output=True, text=True, timeout=30)

    def test_the_pinned_revision_is_built_once(self):
        first = self.run_script("build", ":androidApp")
        self.assertEqual((first.returncode, first.stdout), (0, f"engine build :androidApp {self.jdk} {self.root / 'sdk'}\n"), first.stderr)
        trace = self.trace.read_text()
        self.assertIn(f"fetch --quiet --depth 1 https://github.com/aglose/tandoor {PIN}\n", trace)
        self.assertIn("--locked --release -p tandoor", trace)
        self.assertEqual([path.name for path in self.program.parents[1].iterdir()], [PIN])
        self.assertEqual(self.run_script("--path").stdout, f"{self.program}\n")
        self.assertEqual(self.trace.read_text(), trace)

    def test_a_failed_build_leaves_nothing(self):
        for env in (dict(BROKEN="1"), dict(FETCHED="a" * 40)):
            result = self.run_script("--path", **env)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "")
            self.assertEqual(list(self.program.parents[1].iterdir()), [])

    def test_stop_does_not_build_a_tandoor_that_never_ran(self):
        self.assertEqual(self.run_script("stop").returncode, 0)
        self.assertFalse(self.trace.exists())
        self.run_script("--path")
        self.assertIn("engine stop", self.run_script("stop").stdout)

    def test_another_command_gets_the_engine_the_jdk_and_the_sdk(self):
        other = self.root / "other/tandoor"
        executable(other, "#!/bin/sh\necho other\n")
        result = self.run_script("--with", "sh", "-c", 'tandoor; echo "$JAVA_HOME"; echo "$ANDROID_HOME"; exit 3', HOMESAFE_TANDOOR=str(other),
                                 JAVA_HOME=str(self.jdk_at("old", "17.0.1")))
        self.assertEqual((result.returncode, result.stdout), (3, f"other\n{self.jdk}\n{self.root / 'sdk'}\n"), result.stderr)
        self.assertFalse(self.trace.exists())
        chosen = self.jdk_at("chosen", "21.0.1")
        self.assertEqual(self.run_script("--with", "sh", "-c", 'echo "$JAVA_HOME"', JAVA_HOME=str(chosen)).stdout, f"{chosen}\n")


class LocalTools(unittest.TestCase):
    def test_android_tools_build_with_the_pinned_tandoor(self):
        for name in ("preview", "journeys.sh"):
            text = (ROOT / "scripts" / name).read_text()
            self.assertNotIn("gradlew", text)
            self.assertIn("tandoor\" --with" if name == "preview" else "scripts/tandoor --with", text)

    def test_the_journeys_start_what_the_build_makes(self):
        apk = ".tandoor/debug/androidApp/androidApp-debug.apk"
        launcher = "../fake-frigate/build/install/fake-frigate/bin/fake-frigate "
        self.assertIn(f"$PWD/{apk}", (ROOT / "scripts/journeys.sh").read_text())
        self.assertIn(f"${{APK:-{apk}}}", (ROOT / "scripts/run-android-cli-journeys.sh").read_text())
        self.assertIn(f"apk: ../{apk}\n", (ROOT / "journeys/nines.yaml").read_text())
        for model in ("nines", "session"):
            self.assertIn(launcher, (ROOT / f"journeys/{model}.yaml").read_text())

    def test_listing_previews_needs_no_build(self):
        listed = subprocess.run([ROOT / "scripts/preview", "--list"], cwd=ROOT, capture_output=True, text=True, check=True, timeout=60,
                                env=dict(os.environ, HOMESAFE_TANDOOR="/nowhere"))
        self.assertGreater(len(listed.stdout.splitlines()), 300)
        self.assertIn("home_StatusBadgePreview\tStatus badges\n", listed.stdout)


if __name__ == "__main__":
    unittest.main()
