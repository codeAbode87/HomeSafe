"""
Checks for the script that makes tandoor.lock again for a Dependabot pull request and commits it.
A small shell script stands in for the engine, and a bare repository for GitHub.

    python3 -m unittest scripts/ci/test_dependency_lock.py

Standard library only; needs git on the path.
"""

import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import dependency_gate  # noqa: E402
import dependency_lock  # noqa: E402

CATALOG = '[versions]\nktor = "3.5.2"\n\n[libraries]\nktor = { module = "io.ktor:ktor", version.ref = "ktor" }\n'
SUM = "a" * 64


def lock(version, extra=""):
    return (f"# Written by Tandoor\nlibrary io.ktor:ktor:{version} ktor-{version}.jar {SUM[:-1]}{version[-1]} mavenCentral\n"
            f"library junit:junit:4 junit-4.jar {SUM} mavenCentral\n"
            f"\n[compile :app debug]\n:core\nio.ktor:ktor:{version}\n\n[import scope]\nandroid\n{extra}")


# Writes the lock for whatever version the catalog names.
ENGINE = """#!/bin/sh
test "$*" = lock || exit 3
version=$(sed -n 's/^ktor = "\\(.*\\)"$/\\1/p' gradle/libs.versions.toml)
last=$(printf %s "$version" | tail -c 1)
sed -e "s/3\\.5\\.2/$version/g" -e "s/a2 mavenCentral/a$last mavenCentral/" main.lock > tandoor.lock
"""


class RegenerateTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "app"
        (self.root / "gradle").mkdir(parents=True)
        self.engine = Path(temp.name) / "tandoor"
        self.engine.write_text(ENGINE)
        self.engine.chmod(0o755)
        self.main(lock("3.5.2"))
        (self.root / "gradle/libs.versions.toml").write_text(CATALOG)

    def main(self, text):
        (self.root / "main.lock").write_text(text)
        (self.root / "tandoor.lock").write_text(text)

    def regenerate(self, catalog):
        return dependency_lock.regenerate(self.root, catalog.encode(), self.engine).decode()

    def assertRefused(self, catalog, because):
        with self.assertRaisesRegex(dependency_lock.LockError, because):
            self.regenerate(catalog)

    def test_new_version(self):
        self.assertEqual(lock("3.6.0"), self.regenerate(CATALOG.replace("3.5.2", "3.6.0")))

    def test_same_catalog(self):
        self.assertEqual(lock("3.5.2"), self.regenerate(CATALOG))

    def test_catalog_with_more_than_versions(self):
        self.assertRefused(CATALOG.replace("io.ktor:ktor", "io.evil:ktor"), "something other than")
        self.assertRefused(CATALOG.replace("3.5.2", "3.+"), "not one exact version")
        self.assertRefused("", "added or removed")

    def test_import_record(self):
        self.main(lock("3.5.2", "\n[import]\ndebug\n0123\n"))
        self.assertRefused(CATALOG.replace("3.5.2", "3.6.0"), r"\[import\] record")

    def test_main_that_does_not_lock_to_itself(self):
        (self.root / "tandoor.lock").write_text(lock("3.5.2", "\n[compile :old debug]\n"))
        self.assertRefused(CATALOG.replace("3.5.2", "3.6.0"), "with no update at all")

    def test_engine_that_fails(self):
        self.engine.write_text("#!/bin/sh\nexit 1\n")
        self.assertRefused(CATALOG.replace("3.5.2", "3.6.0"), "tandoor lock failed")

    def test_engine_sees_nothing_of_the_environment(self):
        os.environ["SOME_TOKEN"] = "secret"
        self.addCleanup(os.environ.pop, "SOME_TOKEN")
        self.engine.write_text("#!/bin/sh\n[ -z \"$SOME_TOKEN\" ] && [ \"$HOME\" != \"" + os.environ["HOME"] + "\" ]\n")
        self.assertEqual(lock("3.5.2"), self.regenerate(CATALOG))


class CheckTest(unittest.TestCase):
    def check(self, text):
        dependency_lock.check(text.encode(), lock("3.5.2").encode())

    def test_what_a_lock_may_be(self):
        self.check(lock("3.5.2"))
        self.check(lock("3.6.0"))

    def test_the_real_lock(self):
        real = (ROOT / "tandoor.lock").read_bytes()
        dependency_lock.check(real, real)

    def test_what_it_may_not(self):
        good = lock("3.6.0")
        for because, text in {
            "does not start": good.replace("# Written", "# Not written"),
            "or end": good.rstrip("\n"),
            "a repository main's": good.replace("mavenCentral", "elsewhere", 1),
            "another checksum than main": good.replace(f"junit-4.jar {SUM}", f"junit-4.jar {'b' * 64}"),
            "a kind of list": good + "\n[gaps]\nnone\n",
            "means nothing": good.replace("\n[compile", "\nrun this\n[compile"),
            "not plain text": good.replace("junit", "jünit"),
        }.items():
            with self.subTest(because), self.assertRaisesRegex(dependency_lock.LockError, because):
                self.check(text)


class CommitTest(unittest.TestCase):
    BRANCH = "dependabot/gradle/ktor"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.github, self.app = os.path.join(temp.name, "github"), os.path.join(temp.name, "app")
        subprocess.run(["git", "init", "--quiet", "--bare", "--initial-branch=main", self.github], check=True)
        subprocess.run(["git", "clone", "--quiet", self.github, self.app], check=True, capture_output=True)
        self.git("checkout", "--quiet", "-b", "main")
        self.save("someone", {"tandoor.lock": lock("3.5.2"), "gradle/libs.versions.toml": CATALOG, "a.kt": "main\n"})
        self.base = self.git("rev-parse", "HEAD")
        self.git("checkout", "--quiet", "-b", "update")
        self.save("dependabot[bot]", {"gradle/libs.versions.toml": CATALOG.replace("3.5.2", "3.6.0"), "a.kt": "theirs\n"})
        self.head = self.git("rev-parse", "HEAD")
        self.git("push", "--quiet", "origin", "main", f"update:refs/heads/{self.BRANCH}")
        self.git("checkout", "--quiet", "main")

    def git(self, *args):
        return subprocess.run(["git", "-C", self.app, "-c", "user.name=t", "-c", "user.email=t@example.com",
                               "-c", "commit.gpgsign=false", "-c", "maintenance.auto=false", *args],
                              check=True, capture_output=True).stdout.decode().strip()

    def save(self, author, files):
        for path, text in files.items():
            full = Path(self.app, path)
            full.parent.mkdir(exist_ok=True)
            full.write_text(text)
        self.git("add", "--all")
        self.git("commit", "--quiet", "-m", "change", f"--author={author} <a@example.com>")

    def on_github(self):
        return subprocess.run(["git", "-C", self.github, "rev-parse", f"refs/heads/{self.BRANCH}"],
                              check=True, capture_output=True).stdout.decode().strip()

    def commit(self, text, branch=BRANCH):
        return dependency_lock.commit(Path(self.app), self.head, branch, text.encode())

    def test_pushes_the_lock_and_nothing_else(self):
        made = self.commit(lock("3.6.0"))
        self.assertEqual(made, self.on_github())
        self.assertEqual(self.head, self.git("rev-parse", f"{made}^"))
        self.assertEqual("tandoor.lock", self.git("diff", "--name-only", self.head, made))
        self.assertIn("[dependabot skip]", self.git("log", "-1", "--format=%B", made))
        # Main is still what is checked out: the pull request's files never were.
        self.assertEqual("main\n", Path(self.app, "a.kt").read_text())
        self.assertEqual("", self.git("status", "--porcelain"))

    def test_the_gate_accepts_what_it_pushed(self):
        self.git("checkout", "--quiet", "--detach", self.head)
        self.git("checkout", "--quiet", self.base, "--", "a.kt")
        self.git("commit", "--quiet", "--amend", "--no-edit")
        self.head = self.git("rev-parse", "HEAD")
        self.git("push", "--quiet", "--force", "origin", f"HEAD:refs/heads/{self.BRANCH}")
        self.git("checkout", "--quiet", "main")
        made = self.commit(lock("3.6.0"))
        repo = dependency_gate.Repo(self.app)
        verdict = dependency_gate.evaluate(repo, self.base, made, lock=lock("3.6.0").encode())
        self.assertTrue(verdict.simple, verdict.as_markdown())
        self.assertFalse(dependency_gate.evaluate(repo, self.base, made, lock=lock("3.6.1").encode()).refresh_lock)

    def test_branch_that_moved(self):
        self.git("push", "--quiet", "--force", "origin", f"{self.base}:refs/heads/{self.BRANCH}")
        with self.assertRaisesRegex(dependency_lock.LockError, "git push"):
            self.commit(lock("3.6.0"))
        self.assertEqual(self.base, self.on_github())

    def test_refusals_push_nothing(self):
        for because, text, branch in (
            ("not one of Dependabot's", lock("3.6.0"), "main"),
            ("already has this lock", lock("3.5.2"), self.BRANCH),
            ("means nothing", "# Written by Tandoor\n#!/bin/sh\n", self.BRANCH),
        ):
            with self.subTest(because), self.assertRaisesRegex(dependency_lock.LockError, because):
                self.commit(text, branch)
        self.assertEqual(self.head, self.on_github())

    def test_command_line(self):
        file = Path(self.app).parent / "lock"
        file.write_text(lock("3.6.0"))
        arguments = ["--root", self.app, "commit", "--head", self.head, "--branch", self.BRANCH, "--lock", str(file)]
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(0, dependency_lock.main(arguments))
            self.assertEqual(1, dependency_lock.main([*arguments, "--branch", "main"]))
        self.assertEqual(self.on_github(), out.getvalue().strip())


class DependabotConfigTest(unittest.TestCase):
    def test_every_android_gradle_plugin_id_is_held(self):
        catalog = (ROOT / "gradle/libs.versions.toml").read_text()
        config = (ROOT / ".github/dependabot.yml").read_text()
        ids = re.findall(r'id = "([^"]+)", version\.ref = "agp"', catalog)
        self.assertTrue(ids)
        for plugin in ids:
            self.assertRegex(config, rf'(?m)^ +- dependency-name: "{re.escape(plugin)}"\n(?! +update-types)')


if __name__ == "__main__":
    unittest.main()
