"""Check which commits the cold-launch job may treat as the same app."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from scripts.ci import tandoor_startup_inputs as inputs


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = Path(inputs.__file__).resolve()
MODEL = "androidApp/tandoor.xdl"
IGNORED = ("docs/notes.md", "README.md", "AGENTS.md", "CLAUDE.md", ".github/workflows/ci.yml", ".claude/settings.json",
           "scripts/ci/tandoor_hosts.py", "scripts/journeys.sh", "iosApp/iosApp/App.swift", "desktopApp/src/main/App.kt",
           "relay/relay.py", "server/README.md", "tools/nines/run.py", "journeys/nines.yaml", "design/icon.png",
           "tandoor.version")
INPUTS = ("androidApp/src/main/kotlin/Main.kt", "shared/src/commonMain/kotlin/A.kt", "shared/src/commonTest/kotlin/T.kt",
          "androidApp/src/release/generated/baselineProfiles/startup-prof.txt", "androidApp/proguard-rules.pro",
          "androidApp/debug-signing.ks", "resources/src/commonMain/composeResources/values/s.xml",
          "database/schemas/1.json", "gradle/libs.versions.toml", "gradle.properties", "tandoor.lock", "tandoor.xdl",
          "compose_stability_config.conf", ".gitattributes", "scripts/ci/startup-build.sh", "ci/benchmarkRelease/x",
          "newmodule/src/New.kt", "unknown.file", "features/home/docs/kept.md", "documents/a.md")


class StartupInputs(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "app"
        self.root.mkdir()
        self.git("init", "-q")
        self.base = self.commit({MODEL: "model"})

    def git(self, *args):
        return subprocess.check_output(["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *args],
                                       cwd=self.root, text=True).strip()

    def commit(self, files):
        for name, text in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-qm", "test", "--allow-empty")
        return self.git("rev-parse", "HEAD")

    def digest(self, commit="HEAD"):
        return inputs.fingerprint(self.root, self.git("rev-parse", commit))

    def test_what_no_module_reads_keeps_the_fingerprint(self):
        before = self.digest()
        self.assertRegex(before, "^[0-9a-f]{64}$")
        for step in ("added", "changed"):
            self.commit({name: step for name in IGNORED})
            self.assertEqual(before, self.digest())
        shutil.rmtree(self.root / "docs")
        self.commit({})
        self.assertEqual(before, self.digest())

    def test_every_other_path_changes_it(self):
        seen = {self.digest()}
        for name in INPUTS:
            for text in ("added", "changed"):
                with self.subTest(name=name, text=text):
                    digest = inputs.fingerprint(self.root, self.commit({name: text}))
                    self.assertIsNotNone(digest)
                    self.assertNotIn(digest, seen)
                    seen.add(digest)
        for args in (("rm", "-q", "unknown.file"), ("mv", "gradle.properties", "gradle2.properties"),
                     ("mv", "tandoor.lock", "docs2"), ("update-index", "--chmod=+x", "androidApp/proguard-rules.pro")):
            with self.subTest(args=args):
                self.git(*args)
                self.git("commit", "-qm", "test")
                self.assertNotIn(self.digest(), seen)
                seen.add(self.digest())

    def test_undoing_a_change_matches_the_earlier_commit(self):
        self.commit({"shared/A.kt": "new"})
        self.assertNotEqual(self.digest(self.base), self.digest())
        (self.root / "shared/A.kt").unlink()
        self.commit({})
        self.assertEqual(self.digest(self.base), self.digest())

    def test_uncommitted_files_do_not_count(self):
        before = self.digest()
        (self.root / "shared.kt").write_text("untracked")
        (self.root / MODEL).write_text("edited")
        self.assertEqual(before, self.digest())

    def test_what_cannot_be_judged_has_no_fingerprint(self):
        for commit in ("", "HEAD", self.base[:12], "0" * 40, "--help", self.git("rev-parse", f"HEAD:{MODEL}")):
            self.assertIsNone(inputs.fingerprint(self.root, commit))
        self.assertIsNone(inputs.fingerprint(self.root / "missing", self.base))
        cases = {
            "file in place of folder": lambda: self.commit({"docs": "input"}),
            "folder in place of file": lambda: self.commit({"README.md/a": "input"}),
            "link in ignored folder": lambda: ((self.root / "docs").mkdir(),
                                                (self.root / "docs/link").symlink_to("../shared"), self.commit({})),
            "a module in an ignored folder": lambda: self.commit({"tools/widget/tandoor.xdl": "model"}),
            "a constant from git": lambda: self.commit({"shared/tandoor.xdl": 'SHA: { git "revision" }'}),
            "one in the old overlay": lambda: self.commit({"ci/benchmarkRelease/tandoor.xdl.snapshot": "{git :branch}"}),
            "a link": lambda: ((self.root / "shared.kt").symlink_to("docs/a.kt"), self.commit({})),
            "an ignored folder that is a link": lambda: ((self.root / "docs").symlink_to("shared"), self.commit({})),
            "a submodule": lambda: (self.git("update-index", "--add", "--cacheinfo", f"160000,{self.base},library"),
                                    self.git("commit", "-qm", "test")),
            "no Android application": lambda: ((self.root / MODEL).unlink(), self.commit({})),
        }
        for name, change in cases.items():
            with self.subTest(name):
                self.git("reset", "-q", "--hard", self.base)
                self.git("clean", "-qfd")
                self.assertIsNotNone(self.digest())
                change()
                self.assertIsNone(self.digest())

    def test_prune_deletes_exactly_what_the_fingerprint_leaves_out(self):
        names = INPUTS
        self.commit({name: "text" for name in (*IGNORED, *names)})
        tracked = self.git("ls-files").splitlines()
        inputs.prune(self.root)
        left = {str(path.relative_to(self.root)) for path in self.root.rglob("*")
                if path.is_file() and ".git" not in path.relative_to(self.root).parts}
        self.assertEqual(left, {name for name in tracked if not inputs.ignored(name)} - {inputs.FIXTURE})
        self.assertLessEqual({*names} - {inputs.FIXTURE}, left)
        inputs.prune(self.root)

    def environment(self):
        java = self.root.parent / "java"
        java.mkdir(exist_ok=True)
        (java / "release").write_text('JAVA_VERSION="21.0.1"\n')
        return dict(PATH=os.environ["PATH"], HOME=str(self.root), JAVA_HOME=str(java), ENGINE_SHA="a" * 40,
                    SDK_PACKAGES="ndk;1 build-tools;2", IMAGE="ubuntu24")

    def test_key_changes_with_the_engine_and_every_tool(self):
        env = self.environment()
        first = inputs.key(self.root, self.base, env)
        self.assertRegex(first, "^startup-apk-v2-[0-9a-f]{64}$")
        self.assertEqual(first, inputs.key(self.root, self.commit({"docs/a.md": "a"}), env))
        seen = {first, inputs.key(self.root, self.commit({"shared/A.kt": "a"}), env)}
        for name, value in (("ENGINE_SHA", "b" * 40), ("SDK_PACKAGES", "ndk;1 build-tools;3"), ("IMAGE", "ubuntu26")):
            seen.add(inputs.key(self.root, self.base, dict(env, **{name: value})))
        (Path(env["JAVA_HOME"]) / "release").write_text('JAVA_VERSION="21.0.2"\n')
        seen.add(inputs.key(self.root, self.base, env))
        self.assertEqual(len(seen), 6)
        self.assertNotIn("", seen)

    def test_key_changes_with_the_builder(self):
        env = self.environment()
        ci = self.root.parent / "ci"
        ci.mkdir()
        for name in inputs.BUILDER:
            shutil.copyfile(SCRIPT.with_name(name), ci / name)
        seen = set()
        for name in (None, *inputs.BUILDER):
            if name:
                with (ci / name).open("a") as out:
                    out.write("# changed\n")
            seen.add(self.cli(env, ci / SCRIPT.name))
        self.assertEqual(len(seen), 1 + len(inputs.BUILDER))

    def cli(self, env, script=SCRIPT, head=None):
        return subprocess.check_output([sys.executable, "-I", "-B", script, "--base", self.base,
                                        "--head", head or self.base], cwd=self.root, env=env, text=True)

    def test_command_writes_a_key_for_each_side_and_none_when_unsure(self):
        env = self.environment()
        same = self.commit({"docs/a.md": "a"})
        base, head = (line.split("=", 1) for line in self.cli(env, head=same).splitlines())
        self.assertEqual((base[0], head[0], base[1]), ("base-key", "head-key", head[1]))
        self.assertTrue(base[1])
        (self.root / "shared.kt").symlink_to("docs/a.md")
        unsure = self.cli(env, head=self.commit({})).splitlines()
        self.assertEqual(unsure, [f"base-key={base[1]}", "head-key="])
        nothing = "base-key=\nhead-key=\n"
        for name in ("JAVA_HOME", "ENGINE_SHA", "SDK_PACKAGES", "IMAGE"):
            with self.subTest(name=name):
                self.assertEqual(self.cli({k: v for k, v in env.items() if k != name}), nothing)
                self.assertEqual(self.cli(dict(env, **{name: ""})), nothing)

    def test_this_repository_can_be_judged(self):
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        self.assertIsNotNone(inputs.fingerprint(ROOT, head))


if __name__ == "__main__":
    unittest.main()
