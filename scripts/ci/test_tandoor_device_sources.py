"""Test source eligibility without compiling or executing any app code."""
from pathlib import Path
import re
import unittest

from scripts.ci.tandoor_device_sources import PARAMETER_ARITY, parse


PACKAGE = "com.meticulouscreations.homesafe"
PATH = f"app/src/androidDeviceTest/kotlin/{PACKAGE.replace('.', '/')}/ExampleTest.kt"
SOURCE = f"""package {PACKAGE}
import kotlin.test.Test

class ExampleTest {{
    @Test
    fun example() {{}}
}}
"""


class DeviceSources(unittest.TestCase):
    def test_module_and_class_identity(self):
        for module, suite in (("app", "app"), ("core-model", "core-model"), ("core-data", "core-data"),
                              ("shared", "shared"), ("features/finance", "finance"), ("androidApp", "e2e")):
            path = PATH.replace("app/", module + "/")
            if module == "androidApp":
                path = path.replace("androidDeviceTest", "androidTest")
            self.assertEqual(parse(path, SOURCE.encode()), (suite, PACKAGE + ".ExampleTest", ("example",)))
        name = PACKAGE + ".integration.sub"
        path = PATH.replace("ExampleTest", "integration/sub/ExampleTest")
        source = SOURCE.replace(PACKAGE, name).replace("kotlin.test", "org.junit")
        source = source.replace("fun example() {}", 'fun example() { println("}") }\n    @Test fun second() = runTest {}')
        self.assertEqual(parse(path, source.encode()), ("journeys", name + ".ExampleTest", ("example", "second")))

    def test_rejects_unknown_and_mismatched_paths(self):
        for path in ("../" + PATH, "/" + PATH, PATH.replace("app/", "features/other/"),
                     PATH.replace("androidDeviceTest", "androidHostTest"), PATH.replace("kotlin/", "java/"),
                     PATH.replace("ExampleTest", "OtherTest"), PATH.replace("homesafe/", "homesafe/other/")):
            with self.subTest(path=path), self.assertRaises(ValueError):
                parse(path, SOURCE.encode())

    def test_rejects_ambiguous_declarations(self):
        cases = [
            ("import kotlin.test.Test", replacement)
            for replacement in ("", "import kotlin.test.*", "import org.junit.Ignore as Test", "import other.Test",
                                "import org.junit.Test\nimport kotlin.test.Test")
        ] + [
            ("class ExampleTest", replacement)
            for replacement in ("@RunWith(Parameterized::class)\nclass ExampleTest", "class ExampleTest : Base()",
                                "class Extra\nclass ExampleTest", "@Ignore\nclass ExampleTest")
        ] + [
            ("@Test", replacement)
            for replacement in ("", "@Ignore @Test", "@Test()", "@Before @Test", "private @Test", "@Test @Test", "@Test private",
                                "@Test(expected = Error::class)", "@JvmName(\"other\") @Test",
                                "/* @Test */", "// @Test", "@Test fun example() {}\n    @Test",
                                'val text = """@Test fun example() {}"""\n    @Test')
        ] + [
            ("fun example() {}", replacement)
            for replacement in ("fun example(arg: Int) {}", "fun `complex name`() {}", "suspend fun example() {}",
                                "fun example() { @Test fun nested() {} }", "fun example() {}\nclass Extra {}",
                                "fun example() {", "fun example() {} /*", "fun example() {}\n}\nobject Extra {")
        ]
        for original, changed in cases:
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                parse(PATH, SOURCE.replace(original, changed).encode())

    def test_literals_and_comments_cannot_supply_test_declarations(self):
        for code in ('val text = "@Test fun falsePositive() {}"', '/* @Test fun hidden() {} */',
                     '// @Test fun hidden() {}', '/* nested /* @Test */ */', 'val x = """private"""'):
            with self.assertRaises(ValueError):
                parse(PATH, SOURCE.replace("@Test\n    fun example() {}", code).encode())
        for data in (b"private\xff", b"private\x00", b" " * 262145):
            with self.assertRaisesRegex(ValueError, "^(Unsupported|Invalid) device test source$"):
                parse(PATH, data)

    def test_single_line_raw_json_is_one_token(self):
        def with_literal(value):
            return SOURCE.replace("example() {}", "example() { val data = " + value + " }").encode()

        for value in ('"""{"label":"Example"}"""', '"""{"rows":[{"latitude":47.5,"name":"}"}]}"""'):
            self.assertEqual(parse(PATH, with_literal(value))[2], ("example",))
        for value in ('"""{"label":"$name"}"""', '"""{"label":"${name}"}"""',
                      '"""{"label":"@Test fun fake() {}"}"""', '"""{"n":\n1}"""',
                      '""""{"n":1}"""', '"""{"n":1}""""', '"""{"n":1}', '"""not JSON"""',
                      '"""{"n":invalid}"""', '"""{"n":1}""" @Test fun fake() {}'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse(PATH, with_literal(value))

    def test_only_audited_inner_app_generators(self):
        root = Path(__file__).resolve().parents[2]
        self.assertEqual(PARAMETER_ARITY, {
            PACKAGE + ".integration.AppHandoffJourneyTest": 1,
            PACKAGE + ".integration.AppReplacementJourneyTest": 2,
        })
        for cls, arity in PARAMETER_ARITY.items():
            path = "app/src/androidDeviceTest/kotlin/" + cls.replace(".", "/") + ".kt"
            source = (root / path).read_text()
            suite, actual, methods = parse(path, source.encode())
            self.assertEqual((suite, actual), ("journeys", cls))
            self.assertTrue(methods == tuple(re.findall(r"@Test\s+fun (\w+)\(\)", source)))
            name = cls.rsplit(".", 1)[1]
            ordinary = SOURCE.replace(PACKAGE, PACKAGE + ".integration").replace("ExampleTest", name)
            with self.assertRaises(ValueError):
                parse(path, ordinary.encode())
            with self.assertRaises(ValueError):
                parse(path.replace("app/", "shared/"), source.encode())
            changes = [
                ("org.junit.runners.Parameterized", "other.Parameterized"),
                ("org.junit.runner.RunWith", "other.RunWith"),
                ("kotlin.test.Test", "org.junit.Test"),
                ("ui.screens.InnerApp", "ui.other.InnerApp"),
                ("@RunWith(Parameterized::class)", "@RunWith(AndroidJUnit4::class)"),
                ("@RunWith(", "/*\n@RunWith("),
                ("private val", "val"),
                ("@JvmStatic", ""),
                ('name = "{0}', 'name = "{index}'),
                ("InnerApp.entries", "InnerApp.entries.drop(1)"),
                ("InnerApp.entries.toList()", "InnerApp.entries.reversed()") if arity == 1
                else ("arrayOf(from, to)", "arrayOf(to, from)"),
            ]
            for old, new in changes:
                self.assertIn(old, source)
                with self.subTest(arity=arity, old=old), self.assertRaises(ValueError):
                    parse(path, source.replace(old, new).encode())

    def test_real_inventory_supported_suites(self):
        root = Path(__file__).resolve().parents[2]
        covered = set()
        for pattern in ("*/src/androidDeviceTest/kotlin/**/*Test.kt", "features/*/src/androidDeviceTest/kotlin/**/*Test.kt",
                        "androidApp/src/androidTest/kotlin/**/*Test.kt"):
            for path in root.glob(pattern):
                data = path.read_bytes()
                try:
                    suite, cls, methods = parse(path.relative_to(root).as_posix(), data)
                except ValueError:
                    continue  # Unsupported test files stay on Gradle.
                self.assertTrue(cls.rsplit(".", 1)[1] == path.stem)
                self.assertTrue(methods == tuple(re.findall(r"@Test\s+fun\s+(\w+)\s*\(\s*\)", data.decode())))
                covered.add(suite)
        self.assertTrue({"app", "journeys", "shared", "e2e", "finance", "weather"} <= covered)
