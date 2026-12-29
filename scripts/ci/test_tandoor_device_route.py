"""Exercise the native device route with raw Git records and actual merges."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from scripts.ci import tandoor_device_route as route


APP = b"app/src/commonMain/kotlin/example/Screen.kt"


def change(path=APP, added=False):
    header = b"000000 100644 " + b"0" * 40 if added else b"100644 100644 " + b"a" * 40
    return b":" + header + b" " + b"b" * 40 + (b" A\0" if added else b" M\0") + path + b"\0"


class DeviceRoute(unittest.TestCase):
    def test_allowed_merges_need_production_code(self):
        other = (change(b"docs/path/feature.md", True) + change(b"core-data/src/commonTest/kotlin/Test.kt")
                 + change(b"features/home/src/androidHostTest/java/Host.java", True))
        self.assertFalse(route.eligible(other))
        for path in (APP, b"features/car3d/src/androidMain/kotlin/ui/X.kt", b"androidApp/src/main/java/X.java"):
            for added in (True, False):
                self.assertTrue(route.eligible(other + change(path, added)))

    def test_no_ambiguous_or_unapproved_paths(self):
        for path in (b"app/src/androidDeviceTest/kotlin/T.kt", b"app/src/uiTest/kotlin/T.kt",
                     b"androidApp/src/androidTest/java/T.java", b"androidApp/src/release/kotlin/Main.kt",
                     b"app/src/commonMain/kotlin/Example.kts", b"app/src/commonMain/kotlin/a\nMain.kt",
                     b"app/src/commonMain/kotlin/\xff.kt", b"features/new/src/commonMain/kotlin/Main.kt",
                     b"fake-frigate/src/main/kotlin/T.kt", b"features/new/build.gradle.kts", b"tandoor.lock",
                     b"scripts/ci/route.py", b".github/workflows/ci.yml", b"docs/infra.sh"):
            self.assertFalse(route.eligible(change() + change(path)), path)
        for diff in (b"", change()[:-1], change() + b"extra\0", change().replace(b" M\0", b" D\0"),
                     change().replace(b"100644", b"120000"), change().replace(b"100644", b"100755")):
            self.assertFalse(route.eligible(diff))

    def test_git_first_parent_and_missing_history(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()

        def git(*args):
            return subprocess.check_output(["git", "-c", "user.name=test", "-c", "user.email=test@example.org",
                                            "-c", "commit.gpgsign=false", *args], cwd=root)

        def expect(cwd, value):
            completed = subprocess.run([sys.executable, "-I", "-B", route.__file__], cwd=cwd,
                                       text=True, capture_output=True, check=True)
            self.assertEqual(completed.stdout, f"device-full={value}\n")
            self.assertEqual(completed.stderr, "")

        git("init", "--quiet", "-b", "main", "--object-format=sha1")
        path = root / APP.decode()
        path.parent.mkdir(parents=True)
        path.write_text("one")
        git("add", ".")
        git("commit", "-qm", "base")
        git("checkout", "-qb", "pr")
        path.write_text("two")
        git("commit", "-qam", "feature")
        expect(root, "false")
        git("checkout", "-q", "main")
        (root / "infra").touch()
        git("add", "infra")
        git("commit", "-qm", "infra")
        git("merge", "--no-ff", "-qm", "merge", "pr")
        expect(root, "true")
        for depth, expected in (("1", "false"), ("2", "true")):
            git("clone", "-q", "--no-local", "--depth", depth, ".", depth)
            expect(root / depth, expected)
        git("checkout", "-qb", "rename")
        git("mv", APP.decode(), str(path.with_name("Other.kt")))
        git("commit", "-qm", "rename")
        git("checkout", "-q", "main")
        git("merge", "--no-ff", "-qm", "merge rename", "rename")
        expect(root, "false")
