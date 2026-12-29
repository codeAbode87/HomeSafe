"""Exercise the disposable stability overlay without network or Android builds."""
import json
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from scripts.ci import tandoor_stability_native as native
from scripts.ci.tandoor_stability import MODULES, ROOT


class StabilityOverlay(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.scratch = self.tmp / "app"
        self.scratch.mkdir()
        self.compiler = self.tmp / "plugin.jar"
        self.compiler.write_bytes(b"fixture")
        self.reports = self.tmp / "reports"

    def test_real_kmp_models(self):
        for module in MODULES:
            target = self.scratch / module / "tandoor.xdl"
            target.parent.mkdir(parents=True)
            target.write_bytes((ROOT / module / target.name).read_bytes())
        native.overlay(self.scratch, self.reports, self.compiler)
        for module in MODULES:
            model = self.scratch / module / "tandoor.xdl"
            text = model.read_text()
            self.assertEqual(text.count(f'id "{native.PLUGIN}"'), 1)
            self.assertEqual(text.count("-Xcompiler-plugin-order="), 1)
            self.assertIn('  kotlin { compilerArguments ["-Xexpect-actual-classes", '
                          '"-Xcompiler-plugin-order=com.skydoves.compose.stability.compiler>'
                          'androidx.compose.compiler.plugins.kotlin"] }', text.splitlines())
            self.assertIn(f"stabilityOutputDir={self.reports / module}", text)
            self.assertIn('"traceAll=false"', text)
            self.assertEqual((model.parent / self.compiler.name).read_bytes(), b"fixture")
        with self.assertRaisesRegex(ValueError, "unexpected KMP"):
            native.overlay(self.scratch, self.reports, self.compiler)
        with self.assertRaisesRegex(ValueError, "disposable"):
            native.overlay(ROOT, self.reports, self.compiler)

    def test_refuse_unexpected_kotlin_options(self):
        model = self.scratch / MODULES[0] / "tandoor.xdl"
        model.parent.mkdir()
        original = (ROOT / MODULES[0] / model.name).read_text()
        for changed in (original.replace("-Xexpect-actual-classes", "-Xother"),
                        original + '  kotlin { compilerArguments ["-Xcompiler-plugin-order=a>b"] }\n'):
            model.write_text(changed)
            with self.assertRaisesRegex(ValueError, "unexpected KMP"):
                native.overlay(self.scratch, self.reports, self.compiler)
            self.assertEqual(model.read_text(), changed)
            self.assertFalse((model.parent / self.compiler.name).exists())

    def test_lock_allows_only_pinned_overlay(self):
        original = (ROOT / "tandoor.lock").read_text()
        proof = re.search(r"\n\[jvmApplication :fake-frigate\]\n[^\n]+\n", original).group()
        updated = original.replace(proof, "")
        for module in MODULES:
            name = ":" + Path(module).name
            updated = re.sub(rf"^({name}(?:@test)?) [a-f0-9]{{16}}$", r"\1 aaaaaaaaaaaaaaaa",
                             updated, flags=re.MULTILINE)
            updated += f"\n[plugin {name} {native.PLUGIN}]\n{native.COMPILER}\n"
        native.verify_lock(original, updated)
        runtime = re.search(r"\[runtime :fake-frigate\]\n(.+?)\n\n", original, re.S).group(1)
        reordered = "\n".join(reversed(runtime.splitlines()))
        for bad in (original.replace(proof, ""), original.replace(proof, proof * 2),
                    original.replace(proof, "\n[jvmApplication :fake-frigate]\ninvalid\n")):
            with self.assertRaises(ValueError):
                native.verify_lock(bad, updated)
        for broken in (updated + proof, updated + proof.replace(":fake-frigate", ":other"),
                       updated.replace("[runtime :fake-frigate]", "[runtime :other]"),
                       updated.replace("[runtime :fake-frigate]\n" + runtime,
                                       "[runtime :fake-frigate]\n" + reordered),
                       updated.replace(native.COMPILER, "0" * 64, 1),
                       updated.replace("[import]\ndebug", "[import]\nrelease"),
                       updated.replace("library ", "library changed:", 1),
                       updated.replace("[runtime :app debug]", "[runtime :app debug]\n:other"),
                       re.sub(r"^:androidApp [a-f0-9]{16}$", ":androidApp 0000000000000000",
                              updated, flags=re.MULTILINE),
                       updated + "\n[plugin :other unknown]\nabc\n"):
            with self.assertRaises(ValueError):
                native.verify_lock(original, broken)

    def test_corrupt_tool_is_rejected_before_execution(self):
        (self.tmp / "compose-stability-compiler-0.15.0.jar").write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "checksum"):
            native.artifact(self.tmp, "compose-stability-compiler")

    def test_scratch_clone_matches_expected_head(self):
        sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        with patch.object(native.subprocess, "run") as run:
            with patch.object(native.subprocess, "check_output", side_effect=[sha, "f" * 40]):
                with self.assertRaisesRegex(ValueError, "revision"):
                    native.clone(ROOT, self.scratch, sha)
            self.assertIn("--no-local", run.call_args.args[0])

    @patch.object(native.subprocess, "run")
    def test_strict_flag_and_lock_preserved(self, run):
        (self.scratch / "tandoor.lock").write_bytes(b"fixture")
        apk = self.scratch / ".tandoor/debug/androidApp/app.apk"
        apk.parent.mkdir(parents=True)
        with ZipFile(apk, "w") as archive:
            archive.writestr("AndroidManifest.xml", "manifest")
            archive.writestr("classes.dex", "dex")
            archive.writestr("META-INF/CERT.RSA", "signature")
            archive.writestr("META-INF/other.version", "version")
        report = dict(ok=True, warnings=[], apk=str(apk))
        run.return_value.stdout = json.dumps(report)
        env = {"TANDOOR_STRICT_IMPORT": "1"}
        result = native.build(self.scratch, env, b"fixture", instrumented=False)
        self.assertEqual(set(result), {"classes.dex", "AndroidManifest.xml", "META-INF/other.version"})
        self.assertIn("--locked", run.call_args.args[0])
        self.assertEqual(run.call_args.kwargs["env"]["TANDOOR_STRICT_IMPORT"], "1")
        with self.assertRaisesRegex(ValueError, "lock changed"):
            native.build(self.scratch, env, b"other", instrumented=False)
        report["warnings"] = [{"message": "compiler plugin inputs differ since the comparison"}]
        run.return_value.stdout = json.dumps(report)
        with self.assertRaisesRegex(ValueError, "import comparison"):
            native.build(self.scratch, env, b"fixture", instrumented=False)
        run.side_effect = subprocess.CalledProcessError(1, ["tandoor"])
        with self.assertRaises(subprocess.CalledProcessError):
            native.build(self.scratch, env, b"fixture", instrumented=True)
