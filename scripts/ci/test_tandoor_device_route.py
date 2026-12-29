"""Exercise the native device route with raw Git records and actual merges."""
from contextlib import chdir
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from scripts.ci import tandoor_device_route as route
from unittest.mock import patch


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

    def test_known_resource_additions_and_edits_only(self):
        root = route.RESOURCE_ROOT + b"/"
        for relative in (b"values/strings.xml", b"values-es/today.xml", b"files/car/body.car",
                         b"files/movement/a/b/x.json", b"files/car/day.env", b"files/car/image.webp",
                         b"files/movement/Notice.txt", b"files/car/shadow.bin", b"drawable/compose-multiplatform.xml",
                         b"drawable/backyard.jpg", b"font/medium.ttf"):
            for added in (True, False):
                record = change(root + relative, added)
                self.assertTrue(route.eligible(record), relative)
                self.assertTrue(route.eligible(change() + record), relative)
                self.assertFalse(route.eligible(record.replace(b"100644", b"120000")))
        for relative in (b"values-fr/messages.xml", b"values-en/strings.xml", b"values-es/words.json",
                         b"drawable-night/logo.xml", b"font/f.ttf.zip", b"drawable/sub/app.xml",
                         b"files/.secret.txt", b"files/../file.txt", b"files/item.kt", b"font/f.otf",
                         b"values/strings.xml\n", b"drawable/\xff.jpg"):
            self.assertFalse(route.eligible(change() + change(root + relative)), relative)

    def test_only_supported_android_strings(self):
        for path in (b"androidApp/src/main/res/values/strings.xml",
                     b"androidApp/src/main/res/values-es/strings.xml",
                     b"androidApp/src/debug/res/values/strings.xml",
                     b"shared/src/androidMain/res/values/strings.xml",
                     b"shared/src/androidMain/res/values-es/strings.xml"):
            for added in (True, False):
                record = change(path, added)
                self.assertTrue(route.eligible(record), path)
                self.assertTrue(route.eligible(change() + record), path)
                self.assertFalse(route.eligible(record.replace(b"100644", b"120000")))
        for path in (b"androidApp/src/preview/res/values/strings.xml",
                     b"androidApp/src/release/res/values/strings.xml",
                     b"androidApp/src/debug/res/values-es/strings.xml",
                     b"shared/src/androidMain/res/values-fr/strings.xml",
                     b"shared/src/androidMain/res/values/strings.xml\n",
                     b"androidApp/src/main/res/values/themes.xml"):
            self.assertFalse(route.eligible(change() + change(path)), path)

    def test_sparse_and_full_android_string_routes_agree(self):
        from scripts.ci import test_tandoor_string_link as fixture

        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(chdir(root))
        files, inventory = fixture.fixture()
        self.enterContext(patch.object(fixture.link, "INVENTORY", inventory))

        def git(*args):
            return subprocess.check_output(["git", "-c", "user.name=test", "-c", "user.email=test@example.org",
                                            "-c", "commit.gpgsign=false", *args], stderr=subprocess.PIPE).strip()

        git("init", "--quiet", "-b", "main", "--object-format=sha1")
        for name, data in files.items():
            path = Path(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        git("add", ".")
        git("commit", "-qm", "base")
        for i, (name, old, new, full) in enumerate((
            (fixture.SPANISH, b"Hola", b"Saludos", True),
            (fixture.SHARED, b">one<", b">single<", True),
            (fixture.SHARED, b"Weather", b"Other", False),
            (fixture.SPANISH, b"Clima", b"Otro", False),
            (fixture.MAIN, b"HomeSafe", b"Hidden", False),
            (fixture.DEBUG, b"HomeSafe Debug", b"Visible", True),
            (fixture.SPANISH, b"Hola", b"<invalid>", False),
        )):
            git("checkout", "-qb", f"pr-{i}", "main")
            Path(name).write_bytes(files[name].replace(old, new))
            git("commit", "-qam", "edit")
            git("checkout", "-qb", f"merge-{i}", "main")
            git("merge", "--no-ff", "-qm", "merge", f"pr-{i}")
            head = git("rev-parse", "HEAD")
            git("sparse-checkout", "set", "--cone", "scripts/ci", *(str(Path(key).parent) for key in files))
            expected = (full, False, False, full)
            self.assertEqual(route.decisions(expected=head), expected)
            git("sparse-checkout", "disable")
            self.assertEqual(route.decisions(expected=head), expected)
            if full:
                Path(name).write_bytes(files[name])
                self.assertFalse(route.route())
                git("restore", name)

    def test_only_effective_debug_icons(self):
        for path in (b"androidApp/src/debug/res/drawable/ic_launcher_background.xml",
                     b"androidApp/src/main/res/drawable/ic_launcher_foreground.xml",
                     b"androidApp/src/main/res/mipmap-anydpi/ic_launcher_round.xml",
                     b"shared/src/androidMain/res/drawable/ic_notification_door.xml",
                     b"shared/src/androidMain/res/drawable/ic_shortcut_camera.xml"):
            for added in (True, False):
                record = change(path, added)
                self.assertTrue(route.eligible(record), path)
                self.assertFalse(route.eligible(record.replace(b"100644", b"120000")))
        for path in (b"androidApp/src/main/res/drawable/ic_launcher_background.xml",
                     b"androidApp/src/main/res/mipmap-anydpi-v26/ic_launcher.xml",
                     b"androidApp/src/debug/res/drawable/ic_launcher_foreground.xml",
                     b"shared/src/androidMain/res/drawable/ic_notification_door.png",
                     b"shared/src/androidMain/res/drawable/ic_shortcut_camera.xml\n",
                     b"shared/src/androidMain/res/values/text.xml"):
            self.assertFalse(route.eligible(change() + change(path)), path)

    def test_limit_xml_blobs_before_requesting_contents(self):
        oid = b"b" * 40
        entry = b"100644 blob " + oid + b"\t" + route.RESOURCE_ROOT + b"/values/x.xml\0"
        for count, size in ((1, 0), (1, 4194305), (5, 4194304)):
            with patch.object(route, "git", side_effect=[
                entry * count, (oid + b" blob %d\n" % size) * count
            ]) as git:
                self.assertFalse(route.resources_supported("HEAD"))
                self.assertEqual(git.call_count, 2)

    def test_sparse_resource_merges_check_unchanged_tree_and_qualify_wiring(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()

        def git(*args):
            subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.org",
                            "-c", "commit.gpgsign=false", *args], cwd=root, check=True, capture_output=True)

        def write(path, data):
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(data)

        def expect(full, verify):
            head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()

            def cli(*args, sha=head):
                return subprocess.run([sys.executable, "-I", "-B", route.__file__, *args], cwd=root,
                                      text=True, capture_output=True, env=dict(os.environ, GITHUB_SHA=sha))
            flag = str(full).lower()
            self.assertEqual(cli().stdout, f"device-full={flag}\n")
            check = cli("--resources", flag)
            self.assertEqual(check.returncode, 0, check.stderr)
            self.assertEqual(check.stdout, verify + "\n")
            self.assertNotEqual(cli("--resources", str(not full).lower()).returncode, 0)
            if verify == "icons":
                for sha in ("", "a" * 40):
                    self.assertNotEqual(cli("--resources", flag, sha=sha).returncode, 0)

        git("init", "--quiet", "-b", "main", "--object-format=sha1")
        assets = Path(route.RESOURCE_ROOT.decode())
        strings = assets / "values-es/strings.xml"
        write(strings, '<resources><string name="ok">Sí</string></resources>')
        write(assets / "font/regular.ttf", "font")
        git("add", ".")
        git("commit", "-qm", "base")
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
        no_merge = subprocess.run([sys.executable, "-I", "-B", route.__file__, "--resources", "false"],
                                  cwd=root, env=dict(os.environ, GITHUB_SHA=head), capture_output=True)
        self.assertNotEqual(no_merge.returncode, 0)
        self.assertFalse(no_merge.stdout)
        for i, (path, content, full, verify) in enumerate((
            (assets / "files/car/body.car", "edited", True, "compose"),
            ("scripts/ci/tandoor_device_resources.py", "qualification", False, "compose"),
            (strings, "<resources><array/></resources>", False, "none"),
            (assets / "font/regular.ttf", "changed", False, "none"),
            (strings, '<resources><string name="ok">Sí</string></resources>', True, "compose"),
            ("androidApp/src/main/res/drawable/ic_launcher_foreground.xml", "icon", True, "icons"),
            (assets / "font/regular.ttf", "mixed", True, "compose+icons"),
            ("shared/src/androidMain/res/values-es/strings.xml", "text", False, "none"),
            ("scripts/ci/tandoor_device_strings.py", "text verifier", False, "strings"),
            ("scripts/ci/test_tandoor_device_strings.py", "text tests", False, "strings"),
            ("scripts/ci/tandoor_string_link.py", "text linker", False, "strings"),
            ("scripts/ci/test_tandoor_string_link.py", "link tests", False, "strings"),
            ("scripts/ci/tandoor_device_icons.py", "verifier", False, "icons"),
            ("scripts/ci/test_tandoor_icon_link.py", "link", False, "icons"),
            (".github/workflows/tandoor-native.yml", "wiring", False, "compose+icons+strings"),
            (assets / "unknown/data.txt", "other", False, "none"),
            (assets / "font/regular.ttf", "updated", False, "none"),
            (APP.decode(), "code", True, "none"),
        )):
            branch = f"pr-{i}"
            git("checkout", "-qb", branch)
            write(path, content)
            if verify == "compose+icons" and full:
                write("androidApp/src/main/res/drawable/ic_launcher_foreground.xml", "also changed")
            git("add", ".")
            git("commit", "-qm", branch)
            git("checkout", "-q", "main")
            git("merge", "--no-ff", "-qm", "merge", branch)
            git("sparse-checkout", "set", "--cone", "scripts/ci", str(assets / "values"), str(assets / "values-es"))
            self.assertFalse((root / assets / "font/regular.ttf").exists())
            expect(full, verify)
            git("sparse-checkout", "disable")

    def test_device_test_count_and_class_must_be_unambiguous(self):
        record = change(b"app/src/androidDeviceTest/kotlin/com/meticulouscreations/homesafe/ExampleTest.kt")
        case = ("app", "com.meticulouscreations.homesafe.ExampleTest", ("example",))
        with patch.object(route, "read_test", return_value=case) as read:
            self.assertFalse(route.eligible(record * 65))
            read.assert_not_called()
            self.assertFalse(route.eligible(record + record.replace(b"app/src/", b"shared/src/")))
            proof = []
            self.assertTrue(route.eligible(record + change(), proof))
            self.assertEqual(proof, [case])

    def test_test_only_sparse_route_rechecks_git_source_and_revision(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        directory = Path("app/src/androidDeviceTest/kotlin")
        path = root / directory / "com/meticulouscreations/homesafe/integration/ExampleTest.kt"
        source = """package com.meticulouscreations.homesafe.integration

import org.junit.Test

class ExampleTest {
    @Test
    fun example() {}
}
"""

        def git(*args):
            return subprocess.check_output(["git", "-c", "user.name=test", "-c", "user.email=test@example.org",
                                            "-c", "commit.gpgsign=false", *args], cwd=root, text=True).strip()

        def merge(name, file, content):
            git("checkout", "-qb", name)
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(content)
            git("add", ".")
            git("commit", "-qm", name)
            git("checkout", "-q", "main")
            git("merge", "--no-ff", "-qm", "merge", name)
            return git("rev-parse", "HEAD")

        def expect(allowed):
            self.assertEqual(subprocess.check_output(
                [sys.executable, "-I", "-B", route.__file__], cwd=root, text=True),
                f"device-full={str(allowed).lower()}\n")

        def proof(sha):
            with patch.dict(os.environ, GITHUB_SHA=sha), chdir(root):
                return route.changed_tests()

        git("init", "--quiet", "-b", "main", "--object-format=sha1")
        git("commit", "--allow-empty", "-qm", "base")
        first = merge("add", path, source)
        git("sparse-checkout", "set", "--cone", "scripts/ci", str(directory))
        expect(True)
        expected = ("journeys", "com.meticulouscreations.homesafe.integration.ExampleTest", ("example",))
        self.assertEqual(proof(first), [expected])
        path.write_text(source.replace("example()", "stale()"))
        expect(False)
        with self.assertRaises(ValueError):
            proof(first)
        path.write_text(source)
        git("sparse-checkout", "disable")
        second = merge("modify", path, source.replace("example()", "nextTest()"))
        expect(True)
        self.assertEqual(proof(second), [(*expected[:2], ("nextTest",))])
        with self.assertRaises(ValueError):
            proof(first)
        production = merge("code", root / APP.decode(), "code")
        expect(True)
        self.assertEqual(proof(production), [])
        invalid = merge("helper", path, source.replace("@Test", ""))
        expect(False)
        with self.assertRaises(ValueError):
            proof(invalid)

    def test_parameterized_routes_require_the_merge_enum_even_when_unchanged(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        checkout = Path(__file__).resolve().parents[2]
        enum = root / route.INNER_APP

        def git(*args):
            return subprocess.check_output(["git", "-c", "user.name=test", "-c", "user.email=test@example.org",
                                            "-c", "commit.gpgsign=false", *args], cwd=root, text=True).strip()

        git("init", "--quiet", "-b", "main", "--object-format=sha1")
        enum.parent.mkdir(parents=True)
        original = "package com.meticulouscreations.homesafe.ui.screens\n\nenum class InnerApp { FIRST, SECOND }\n"
        enum.write_text(original)
        git("add", ".")
        git("commit", "-qm", "enum")
        base = git("rev-parse", "HEAD")
        git("checkout", "-qb", "pr")
        tests = []
        for cls in sorted(route.PARAMETER_ARITY):
            name = "app/src/androidDeviceTest/kotlin/" + cls.replace(".", "/") + ".kt"
            data = (checkout / name).read_bytes()
            tests.append(route.parse(name, data))
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_bytes(data)
        git("add", ".")
        git("commit", "-qm", "journeys")
        git("checkout", "-q", "main")
        git("merge", "--no-ff", "-qm", "merge", "pr")
        head = git("rev-parse", "HEAD")
        git("sparse-checkout", "set", "--cone", "app/src/androidDeviceTest/kotlin", str(Path(route.INNER_APP).parent))
        with chdir(root), patch.dict(os.environ, GITHUB_SHA=head):
            self.assertTrue(route.route())
            self.assertEqual(route.changed_tests(), tests)
            self.assertEqual(route.inner_apps(), ("FIRST", "SECOND"))
            with patch.dict(os.environ, GITHUB_SHA=base):
                self.assertFalse(route.route())
                with self.assertRaises(ValueError):
                    route.inner_apps()
            enum.write_text(original.replace("FIRST", "THIRD"))
            self.assertFalse(route.route())
            with self.assertRaises(ValueError):
                route.changed_tests()
            enum.unlink()
            self.assertFalse(route.route())
            (root / "copy.kt").write_text(original)
            enum.symlink_to(root / "copy.kt")
            self.assertFalse(route.route())
            enum.unlink()
            enum.write_text(" " * 4096 + original)
            with self.assertRaises(ValueError):
                route.inner_apps()

    def test_only_simple_unique_inner_app_entries(self):
        sha = "a" * 40
        entry = b"100644 blob " + b"b" * 40 + b"\t" + route.INNER_APP.encode() + b"\0"
        with patch.dict(os.environ, GITHUB_SHA=sha), patch.object(route, "checked_source") as read:
            def declaration(entries):
                return b"package com.meticulouscreations.homesafe.ui.screens\nenum class InnerApp { " + entries + b" }"

            def names(blob=entry):
                with patch.object(route, "git", side_effect=[sha.encode(), blob]):
                    return route.inner_apps()

            valid = tuple("APP_" + str(i) for i in range(16))
            read.return_value = declaration(", ".join(valid).encode())
            self.assertEqual(names(), valid)
            for bad in (b"", entry * 2, entry.replace(b"100644", b"120000"), entry.replace(b"100644", b"100755")):
                with self.assertRaises(ValueError):
                    names(bad)
            for bad in (b"A", b"A, A", b"A, B, A", b"A, lowercase", b"A, 1B", b"A, B()", b"A, B; fun f() {}",
                        b"A, /* skip */ B", b"A, B, ", b"A, B\xff", ", ".join((*valid, "LAST")).encode()):
                read.return_value = declaration(bad)
                with self.assertRaises(ValueError):
                    names()
            read.return_value = declaration(b"A, B").replace(b"ui.screens", b"ui.other")
            with self.assertRaises(ValueError):
                names()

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
