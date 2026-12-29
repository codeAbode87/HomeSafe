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

    def test_output_directory_is_independent_and_new(self):
        output = self.tmp / "output"
        alias = self.tmp / "alias"
        alias.symlink_to(self.tmp)
        self.assertEqual(native.prepare_output(alias / output.name), output)
        self.assertEqual(output.stat().st_mode & 0o777, 0o700)
        broken = self.tmp / "broken"
        broken.symlink_to(self.tmp / "missing")
        for path in (Path("relative"), output, ROOT / "test-output", broken):
            with self.subTest(path=path), self.assertRaises(ValueError):
                native.prepare_output(path)

    @patch.object(native.artifacts, "export_apk")
    @patch.object(native.subprocess, "run")
    def test_strict_flag_and_lock_preserved(self, run, export):
        (self.scratch / "tandoor.lock").write_bytes(b"fixture")
        apk = self.scratch / native.artifacts.APK
        apk.parent.mkdir(parents=True)
        report = dict(ok=True, signed=True, warnings=[], apk=str(apk))
        env = {"TANDOOR_STRICT_IMPORT": ""}

        def execute(*args, **kwargs):
            with ZipFile(apk, "w") as archive:
                archive.writestr("AndroidManifest.xml", "manifest")
                archive.writestr("classes.dex", "dex")
                archive.writestr("META-INF/CERT.RSA", "signature")
                archive.writestr("META-INF/other.version", "version")
            return subprocess.CompletedProcess(args, 0, json.dumps(report))

        run.side_effect = execute
        result = native.build(self.scratch, env, b"fixture", instrumented=False, output=self.tmp)
        self.assertEqual(set(result), {"classes.dex", "AndroidManifest.xml", "META-INF/other.version"})
        self.assertIn("--locked", run.call_args.args[0])
        self.assertEqual(run.call_args.kwargs["env"]["TANDOOR_STRICT_IMPORT"], "1")
        self.assertEqual(env["TANDOOR_STRICT_IMPORT"], "")
        export.assert_called_once_with(self.scratch, apk, self.tmp, run.call_args.kwargs["env"])
        with self.assertRaisesRegex(ValueError, "pre-existing"):
            native.build(self.scratch, env, b"fixture", instrumented=False)
        apk.unlink()
        with self.assertRaisesRegex(ValueError, "lock changed"):
            native.build(self.scratch, env, b"other", instrumented=False)
        apk.unlink()
        report["signed"] = False
        with self.assertRaisesRegex(ValueError, "build failed"):
            native.build(self.scratch, env, b"fixture", instrumented=False, output=self.tmp)
        apk.unlink()
        report["signed"] = True
        report["warnings"] = [{"message": "compiler plugin inputs differ since the comparison"}]
        with self.assertRaisesRegex(ValueError, "import comparison"):
            native.build(self.scratch, env, b"fixture", instrumented=False)
        native.build(self.scratch, env, b"fixture", instrumented=True, output=self.tmp)
        self.assertEqual(run.call_args.kwargs["env"], env)
        export.assert_called_once()
        run.side_effect = subprocess.CalledProcessError(1, ["tandoor"])
        with self.assertRaises(subprocess.CalledProcessError):
            native.build(self.scratch, env, b"fixture", instrumented=True)

    def test_export_order_and_failure_boundaries(self):
        original = (ROOT / "tandoor.lock").read_bytes()
        lock = self.scratch / "tandoor.lock"
        lock.write_bytes(original)
        events = []

        def clone(source, checkout, sha):
            self.assertEqual(checkout, checkout.resolve())
            checkout.mkdir()
            (checkout / "tandoor.lock").write_bytes(lock.read_bytes())

        def build(checkout, env, expected, *, instrumented, output=None):
            if not instrumented:
                (output / "original").touch()
            else:
                self.assertIsNone(output)
            return {}

        def inputs(root, reports, marker):
            yield "row"
            events.append("validated")

        def export(reports, output):
            self.assertEqual(reports, reports.resolve())
            (output / "reports").mkdir()
            events.append("reports")

        def compare(rows, comparator, stdlib):
            self.assertEqual(rows, ["row"])
            events.append("compare")
            return 1

        def run(name):
            return native.main(["--sha", "a" * 40, "--jars", str(self.tmp), "--output", str(self.tmp / name)])

        with (patch.object(native.gate, "ROOT", self.scratch), patch.object(native, "clone", clone),
              patch.object(native, "artifact"), patch.object(native, "build", build),
              patch.object(native, "overlay"), patch.object(native.subprocess, "run"),
              patch.object(native, "verify_lock"), patch.object(native.gate, "compare", compare),
              patch.object(native.artifacts, "export_reports", export)):
            with patch.object(native.gate, "inputs", inputs):
                self.assertEqual(run("failed"), 1)
                self.assertEqual(events, ["validated", "reports", "compare"])
                self.assertTrue((self.tmp / "failed/original").is_file())
                self.assertTrue((self.tmp / "failed/reports").is_dir())
            with patch.object(native.gate, "inputs", side_effect=ValueError("invalid report")):
                with self.assertRaisesRegex(ValueError, "invalid report"):
                    run("invalid")
                self.assertTrue((self.tmp / "invalid/original").is_file())
                self.assertFalse((self.tmp / "invalid/reports").exists())
            lock.write_bytes(original.replace(b"[jvmApplication :fake-frigate]", b"[other]"))
            with self.assertRaisesRegex(ValueError, "JVM runtime proof"):
                run("missing-proof")
            self.assertFalse((self.tmp / "missing-proof/original").exists())
