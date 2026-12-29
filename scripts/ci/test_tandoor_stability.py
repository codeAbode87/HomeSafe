"""Exercise the native report adapter, including the pinned Skydoves comparator when cached."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_stability as gate

PLUGIN = "alias(libs.plugins.composeStabilityAnalyzer)"
BASE = """// Generated fixture
@Composable
public fun example.Card(x: kotlin.String): kotlin.Unit
  skippable: true
  restartable: true
  params:
    - x: STABLE (immutable)
"""
CARD = dict(qualifiedName="example.Card", simpleName="Card", visibility="public",
            returnType="kotlin.Unit", skippable=True, restartable=True,
            parameters=[dict(name="x", type="kotlin.String", stability="STABLE", reason="updated")])


def data(*items):
    return json.dumps(dict(composables=items))


class Stability(unittest.TestCase):
    def test_project_coverage(self):
        gate.check_sources(gate.ROOT)
        files = {str(p.parent.parent.relative_to(gate.ROOT)): p
                 for pattern in ("*/stability/*.stability", "features/*/stability/*.stability")
                 for p in gate.ROOT.glob(pattern)}
        self.assertEqual(set(files), set(gate.MODULES))
        for path in files.values():
            self.assertTrue(gate.baseline(path.read_text()))

    def test_anonymous_receiver_and_reasons(self):
        current = dict(CARD, parameters=[dict(name="<this>", type="Receiver", stability="UNKNOWN"), *CARD["parameters"]])
        self.assertEqual(gate.baseline(BASE), gate.report(data(current, dict(CARD, qualifiedName="<anonymous>"))))

    def test_broken_inputs(self):
        for text in ("", BASE.replace("STABLE", "INVALID"), BASE.replace("true", "1"),
                     BASE.replace("  params:", ""), BASE + "bad"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                gate.baseline(text)
        for text in ("{", data(), data(dict(CARD, skippable="true")), data(dict(CARD, parameters={})),
                     data(dict(CARD, qualifiedName="foo\tbar")), '{"composables":[],"composables":[]}'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                gate.report(text)

    @patch.object(gate, "MODULES", ("app",))
    def test_module_inventory(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            reference = root / "app/stability/app.stability"
            reference.parent.mkdir(parents=True)
            reference.write_text(BASE)
            script = root / "app/build.gradle.kts"
            script.write_text(f"plugins {{ {PLUGIN} }}")
            (root / "build.gradle.kts").write_text(f"plugins {{ {PLUGIN} apply false }}")
            gate.check_sources(root)

            extra = root / "features/new/build.gradle.kts"
            extra.parent.mkdir(parents=True)
            for plugin in (PLUGIN, 'id("com.github.skydoves.compose.stability.analyzer")'):
                extra.write_text(f"plugins {{ {plugin} }}")
                with self.assertRaisesRegex(ValueError, "unexpected analyzer module"):
                    gate.check_sources(root)
            extra.write_text(f"// {PLUGIN}")
            duplicate = reference.with_name("extra.stability")
            duplicate.write_text(BASE)
            with self.assertRaisesRegex(ValueError, "unexpected baseline"):
                gate.check_sources(root)
            duplicate.unlink()
            script.write_text(f"plugins {{ /* {PLUGIN} */ }}")
            with self.assertRaisesRegex(FileNotFoundError, "missing analyzer"):
                gate.check_sources(root)
            script.write_text(f"plugins {{ {PLUGIN} }}")
            for path in (script, reference, reference.parent, root / "app"):
                with self.subTest(path=path):
                    saved = root / "saved"
                    path.rename(saved)
                    path.symlink_to(saved)
                    with self.assertRaisesRegex(ValueError, "redirected"):
                        gate.check_sources(root)
                    path.unlink()
                    saved.rename(path)

    @patch.object(gate, "MODULES", ("app",))
    def test_stale_missing_or_redirected_report(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            reference = root / "app/stability/app.stability"
            reference.parent.mkdir(parents=True)
            reference.write_text(BASE)
            (root / "app/build.gradle.kts").write_text(f"plugins {{ {PLUGIN} }}")
            marker = root / "start"
            marker.touch()
            os.utime(marker, (100, 100))
            current = root / "reports/app/stability-info.json"
            current.parent.mkdir(parents=True)

            def read():
                return list(gate.inputs(root, root / "reports", marker))

            with self.assertRaises(FileNotFoundError):
                read()
            current.symlink_to(reference)
            with self.assertRaisesRegex(ValueError, "redirected"):
                read()
            current.unlink()
            current.write_text(data(CARD))
            os.utime(current, (100, 100))
            with self.assertRaisesRegex(ValueError, "stale"):
                read()
            os.utime(current, (101, 101))
            self.assertEqual(len(read()), 2)
            surplus = root / "reports/features/new/stability-info.json"
            surplus.parent.mkdir(parents=True)
            surplus.write_text(data(CARD))
            with self.assertRaisesRegex(ValueError, "unexpected report"):
                read()
            surplus.unlink()
            with self.assertRaisesRegex(ValueError, "redirected"):
                (root / "reports/alias").symlink_to(current.parent)
                read()
            (root / "reports/alias").unlink()
            current.write_text(data({}))
            with self.assertRaisesRegex(ValueError, "invalid"):
                read()
            reference.unlink()
            with self.assertRaises(FileNotFoundError):
                read()

    def test_bad_jar(self):
        with self.assertRaisesRegex(ValueError, "checksum"):
            gate.compare([], Path(__file__), Path(__file__))

    @patch.object(gate.subprocess, "run")
    @patch.object(gate, "MODULES", ("app",))
    def test_failed_jvm(self, run):
        path = Path(__file__)
        digest = gate.hashlib.sha256(path.read_bytes()).hexdigest()
        with patch.multiple(gate, COMPARATOR=digest, STDLIB=digest):
            rows = ["app\tbaseline\t" + gate.baseline(BASE)[0] + "\n", "app\tcurrent\t" + gate.report(data(CARD))[0] + "\n"]
            for incomplete in ([], rows[:1], rows[1:], rows + ["extra\tbaseline\tbad\n"]):
                with self.assertRaisesRegex(ValueError, "comparison inputs"):
                    gate.compare(incomplete, path, path)
            run.assert_not_called()
            run.return_value.returncode = 137
            self.assertEqual(gate.compare(rows, path, path), 137)
            run.side_effect = FileNotFoundError("java")
            with self.assertRaises(FileNotFoundError):
                gate.compare(rows, path, path)

    @patch.object(gate, "MODULES", ("app",))
    def test_actual_comparator(self):
        cache = Path(os.environ.get("GRADLE_USER_HOME", Path.home() / ".gradle")) / "caches/modules-2/files-2.1"
        comparator = next(cache.glob("com.github.skydoves/compose-stability-gradle/0.15.0/*/compose-stability-gradle-0.15.0.jar"), None)
        stdlib = next(cache.glob("org.jetbrains.kotlin/kotlin-stdlib/2.5.0/*/kotlin-stdlib-2.5.0.jar"), None)
        if "STABILITY_JARS" in os.environ:
            directory = Path(os.environ["STABILITY_JARS"])
            comparator = directory / "compose-stability-gradle-0.15.0.jar"
            stdlib = directory / "kotlin-stdlib-2.5.0.jar"
        if not comparator or not stdlib:
            self.skipTest("pinned Skydoves and Kotlin artifacts unavailable locally")

        def check(reference, *items):
            rows = ["app\tbaseline\t" + line + "\n" for line in gate.baseline(reference)]
            rows.extend("app\tcurrent\t" + line + "\n" for line in gate.report(data(*items)))
            return gate.compare(rows, comparator, stdlib)

        changed = dict(CARD, parameters=[dict(name="x", type="kotlin.String", stability="UNSTABLE")])
        other = dict(CARD, qualifiedName="example.Other")
        self.assertEqual(check(BASE.replace("STABLE", "UNKNOWN") + BASE, changed, CARD), 0)
        for reference, items in (
            (BASE.replace("STABLE", "UNKNOWN"), [CARD]),
            (BASE, [changed]), (BASE, [dict(CARD, restartable=False)]),
            (BASE, [dict(CARD, skippable=False)]), (BASE, [CARD, other]),
            (BASE + BASE.replace("Card", "Other"), [CARD]), (BASE.replace("STABLE", "UNSTABLE"), [CARD]),
        ):
            with self.subTest(items=items, reference=reference):
                self.assertEqual(check(reference, *items), 1)
