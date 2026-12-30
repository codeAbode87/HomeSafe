"""Check the name of a saved startup APK, and the reason given when there is none."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from scripts.ci import tandoor_startup_key as keys


SCRIPT = Path(keys.__file__).resolve()
FORM = "^startup-apk-v3-([0-9a-f]{12}-){6}[0-9a-f]{64}$"


class StartupKey(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "app"
        self.root.mkdir()
        self.git("init", "-q")
        self.base = self.commit({"androidApp/tandoor.xdl": "model"})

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

    def environment(self):
        java = self.root.parent / "java"
        java.mkdir(exist_ok=True)
        (java / "release").write_text('JAVA_VERSION="21.0.1"\n')
        return dict(PATH=os.environ["PATH"], HOME=str(self.root), JAVA_HOME=str(java), ENGINE_SHA="a" * 40,
                    SDK_PACKAGES="ndk;1 build-tools;2", IMAGE="ubuntu24")

    def test_key_changes_with_the_engine_and_every_tool(self):
        env = self.environment()
        first = keys.key(self.root, self.base, env)
        self.assertRegex(first, FORM)
        self.assertEqual(first, keys.key(self.root, self.commit({"docs/a.md": "a"}), env))
        seen = {first, keys.key(self.root, self.commit({"shared/A.kt": "a"}), env)}
        for name, value in (("ENGINE_SHA", "b" * 40), ("SDK_PACKAGES", "ndk;1 build-tools;3"), ("IMAGE", "ubuntu26")):
            seen.add(keys.key(self.root, self.base, dict(env, **{name: value})))
        (Path(env["JAVA_HOME"]) / "release").write_text('JAVA_VERSION="21.0.2"\n')
        seen.add(keys.key(self.root, self.base, env))
        self.assertEqual(len(seen), 6)
        self.assertNotIn("", seen)

    def test_key_changes_with_the_builder(self):
        env = self.environment()
        ci = self.root.parent / "ci"
        ci.mkdir()
        for name in (SCRIPT.name, *keys.BUILDER):
            shutil.copyfile(SCRIPT.with_name(name), ci / name)
        seen = set()
        for name in (None, *keys.BUILDER):
            if name:
                with (ci / name).open("a") as out:
                    out.write("# changed\n")
            seen.add(self.cli(env, ci / SCRIPT.name))
        self.assertEqual(len(seen), 1 + len(keys.BUILDER))
        self.assertNotIn(None, seen)

    def test_the_builder_reads_no_script_the_key_leaves_out(self):
        for name in keys.BUILDER:
            text = SCRIPT.with_name(name).read_text()
            for module in re.findall(r"from \.?(?:scripts\.ci\.)?(tandoor_\w+) import", text):
                self.assertIn(module + ".py", keys.BUILDER, name)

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

    def test_a_miss_names_what_differs_in_plain_words(self):
        env = self.environment()
        wanted = keys.key(self.root, self.base, env)
        cases = {
            "the app's sources differ": keys.key(self.root, self.commit({"shared/A.kt": "a"}), env),
            "another Tandoor engine": keys.key(self.root, self.base, dict(env, ENGINE_SHA="b" * 40)),
            "other Android SDK packages": keys.key(self.root, self.base, dict(env, SDK_PACKAGES="ndk;2")),
            "another runner image": keys.key(self.root, self.base, dict(env, IMAGE="ubuntu26")),
        }
        (Path(env["JAVA_HOME"]) / "release").write_text('JAVA_VERSION="21.0.2"\n')
        cases["another JDK"] = keys.key(self.root, self.base, env)
        for words, newest in cases.items():
            with self.subTest(words):
                said = keys.explain(wanted, newest)
                self.assertIn(words, said)
                self.assertEqual([other for other in keys.PARTS.values() if other in said and words not in other], [])
        both = keys.key(self.root, self.base, dict(env, ENGINE_SHA="b" * 40, IMAGE="ubuntu26"))
        self.assertEqual(keys.explain(wanted, both), "Compared with the newest one main saved: another Tandoor engine; "
                                                     "another JDK; another runner image.")
        self.assertIn("just after", keys.explain(wanted, wanted))
        for nothing in ("", "startup-apk-v3-other", "startup-apk-v2-" + "a" * 64):
            self.assertIn("saved none", keys.explain(wanted, nothing))
        self.assertIn("can't be identified", keys.explain("", wanted))

    def test_the_reason_holds_no_path_commit_or_digest(self):
        env = self.environment()
        wanted = keys.key(self.root, self.base, env)
        newest = keys.key(self.root, self.commit({"private/name.kt": "a"}), env)
        said = subprocess.check_output([sys.executable, "-I", "-B", SCRIPT, "--explain", wanted, "--newest", newest],
                                       cwd=self.root, env=env, text=True)
        self.assertEqual(len(said.splitlines()), 1)
        self.assertNotRegex(said, "[0-9a-f]{8}|private|/")


if __name__ == "__main__":
    unittest.main()
