"""Exercise the disposable stability overlay without network or Android builds."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from scripts.ci import tandoor_stability_native as native
from scripts.ci.tandoor_services_mode import synthetic_config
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
        updated = original
        for module in MODULES:
            name = ":" + Path(module).name
            updated = re.sub(rf"^({name}(?:@test)?) [a-f0-9]{{16}}$", r"\1 aaaaaaaaaaaaaaaa",
                             updated, flags=re.MULTILINE)
            updated += f"\n[plugin {name} {native.PLUGIN}]\n{native.COMPILER}\n"
        native.verify_lock(original, updated)
        runtime = re.search(r"\[runtime :fake-frigate\]\n(.+?)\n\n", original, re.S).group(1)
        reordered = "\n".join(reversed(runtime.splitlines()))
        for broken in (updated.replace("[runtime :fake-frigate]", "[runtime :other]"),
                       updated.replace("[runtime :fake-frigate]\n" + runtime,
                                       "[runtime :fake-frigate]\n" + reordered),
                       updated.replace(native.COMPILER, "0" * 64, 1),
                       updated.replace("[import scope]\nandroid", "[import scope]\nall"),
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
        native.build(self.scratch, env, b"fixture", instrumented=True, output=self.tmp)
        self.assertEqual(run.call_args.kwargs["env"], env)
        export.assert_called_once()
        run.side_effect = subprocess.CalledProcessError(1, ["tandoor"])
        with self.assertRaises(subprocess.CalledProcessError):
            native.build(self.scratch, env, b"fixture", instrumented=True)

    @patch.object(native.subprocess, "run")
    def test_analysis_needs_only_the_locked_app_library(self, run):
        lock = self.scratch / "tandoor.lock"
        lock.write_bytes(b"locked")
        run.return_value.stdout = b'{"ok":true}'
        def analyze(**kwargs):
            return native.build(self.scratch, {}, b"locked", reports_only=True, **kwargs)

        with self.assertRaisesRegex(ValueError, "cannot deliver"):
            analyze(instrumented=False)
        with self.assertRaisesRegex(ValueError, "cannot deliver"):
            analyze(instrumented=True, output=self.tmp)
        run.assert_not_called()
        self.assertIsNone(analyze(instrumented=True))
        self.assertEqual(run.call_args.args[0], ["tandoor", "build", ":app", "--variant", "debug",
                                               "--locked", "--once", "--json"])
        self.assertTrue(run.call_args.kwargs["check"])
        run.return_value.stdout = b'{"ok":false}'
        with self.assertRaisesRegex(ValueError, "build failed"):
            analyze(instrumented=True)
        lock.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "lock changed"):
            analyze(instrumented=True)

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
            lock.write_bytes(original + b"\n[import]\ndebug\n" + b"a" * 32 + b"\n")
            with self.assertRaisesRegex(ValueError, "import records"):
                run("imported")
            self.assertFalse((self.tmp / "imported/original").exists())

    def test_private_delivery_uses_a_separate_unconfigured_analysis_tree(self):
        names = subprocess.check_output(
            ["git", "ls-files", "-z", "--", "*.xdl", "tandoor.lock", "*/tandoor.lock"], cwd=ROOT
        ).decode().split("\0")
        files = {name: (ROOT / name).read_bytes() for name in names if name}
        source = self.tmp / "services"
        config = Path("androidApp/google-services.json")
        (source / "androidApp").mkdir(parents=True)
        sample = synthetic_config()
        release_only = dict(sample, client=sample["client"][:1])
        events = []

        def clone(root, checkout, sha):
            for name, contents in files.items():
                path = checkout / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(contents)
            events.append(("clone", checkout))

        def build(checkout, env, expected, *, instrumented, output=None, reports_only=False):
            self.assertEqual(reports_only, instrumented)
            self.assertEqual(expected, (checkout / "tandoor.lock").read_bytes())
            self.assertNotIn("PRIVATE_TEST", env)
            self.assertNotIn("PRIVATE_TEST", os.environ)
            self.assertEqual(env["TANDOOR_CACHE"], "off")
            print("private diagnostic")
            if instrumented:
                self.assertIsNone(output)
                self.assertFalse(events[0][1].exists())
                self.assertNotEqual(events[0][1], checkout)
                self.assertFalse((checkout / config).exists())
                self.assertEqual(expected, files["tandoor.lock"])
                events.append(("analysis", checkout))
            else:
                self.assertEqual((checkout / config).exists(), mode in ("debug", "failure"))
                self.assertEqual(expected, files["tandoor.lock"])
                (output / "original").touch()
                events.append(("delivery", checkout))
            return None  # Trying to compare payloads across these builds would fail.

        with (patch.object(native, "clone", clone), patch.object(native, "artifact"),
              patch.object(native, "build", build), patch.object(native, "verify_lock"),
              patch.object(native.subprocess, "run"), patch.object(native.gate, "inputs", return_value=["row"]),
              patch.object(native.gate, "compare", return_value=0), patch.object(native.artifacts, "export_reports"),
              patch.object(native, "overlay") as overlay, patch.dict(os.environ, PRIVATE_TEST="private diagnostic")):
            for mode, content in (("absent", None), ("unmatched", release_only), ("debug", sample),
                                  ("invalid", {}), ("failure", sample)):
                with self.subTest(mode=mode):
                    events.clear()
                    output = self.tmp / mode
                    if content is not None:
                        (source / config).write_text(json.dumps(content))
                    if mode == "failure":
                        overlay.side_effect = RuntimeError("private diagnostic")
                    log = io.StringIO()
                    with redirect_stderr(log), redirect_stdout(log):
                        code = native.main(["--sha", "a" * 40, "--jars", str(self.tmp),
                                            "--services-root", str(source), "--output", str(output)])
                    self.assertNotIn("private diagnostic", log.getvalue())
                    self.assertEqual(os.environ["PRIVATE_TEST"], "private diagnostic")
                    self.assertEqual(code, int(mode in ("invalid", "failure")))
                    self.assertEqual((output / "original").exists(), mode != "invalid")
                    if mode == "invalid":
                        self.assertEqual([e for e, _ in events], ["clone"])
                    elif mode == "failure":
                        self.assertEqual([e for e, _ in events], ["clone", "delivery", "clone"])
                    else:
                        self.assertEqual([e for e, _ in events], ["clone", "delivery", "clone", "analysis"])
                    self.assertFalse(any(path.exists() for _, path in events))
                    if content is not None:
                        self.assertEqual((source / config).read_text(), json.dumps(content))

    def test_ci_phases_run_one_build_each(self):
        def clone(checkout, sha):
            (checkout / "androidApp").mkdir(parents=True)
            lock = checkout / "tandoor.lock"
            lock.write_bytes(b"locked")
            return lock

        common = ["--sha", "a" * 40, "--output"]
        with (patch.object(native, "checked_clone", clone), patch.object(native, "artifact") as jar,
              patch.object(native, "stage") as stage, patch.object(native, "build") as build,
              patch.object(native, "overlay") as overlay, patch.object(native, "verify_lock") as verify,
              patch.object(native.subprocess, "run"), patch.object(native.gate, "inputs", return_value=["row"]),
              patch.object(native.gate, "compare", return_value=1) as compare,
              patch.object(native.artifacts, "export_reports") as export):
            apk = self.tmp / "delivery"
            self.assertEqual(native.main([*common, str(apk), "--phase", "delivery",
                                          "--services-root", str(self.scratch)]), 0)
            stage.assert_called_once()
            build.assert_called_once()
            self.assertEqual(build.call_args.kwargs, dict(instrumented=False, output=apk))
            jar.assert_not_called()
            overlay.assert_not_called()
            export.assert_not_called()
            compare.assert_not_called()
            build.reset_mock()
            reports = self.tmp / "analysis"
            self.assertEqual(native.main([*common, str(reports), "--phase", "analysis",
                                          "--jars", str(self.tmp)]), 1)
            stage.assert_called_once()
            build.assert_called_once()
            self.assertEqual(build.call_args.kwargs, dict(instrumented=True, reports_only=True))
            overlay.assert_called_once()
            verify.assert_called_once()
            export.assert_called_once()
            self.assertEqual(export.call_args.args[1], reports)
            compare.assert_called_once()

    def test_ci_phases_reject_misplaced_services(self):
        args = ["--sha", "a" * 40, "--jars", str(self.tmp), "--output", str(self.tmp / "out")]
        for flags in (["--phase", "delivery"], ["--phase", "analysis", "--services-root", str(self.scratch)]):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                native.main(args + flags)

    def test_private_delivery_requires_separate_output(self):
        args = ["--sha", "a" * 40, "--jars", str(self.tmp), "--services-root", str(self.scratch)]
        with patch.object(native, "run") as run, redirect_stderr(io.StringIO()):
            self.assertEqual(native.main(args), 1)
            self.assertEqual(native.main([*args, "--output", str(self.scratch / "inside")]), 1)
            run.assert_not_called()

    def test_no_tracked_configuration_in_either_clone(self):
        with patch.object(native, "clone"):
            for name in (*native.FORBIDDEN_CHECKOUT_ENTRIES, "androidApp/src/debug/google-services.json"):
                path = self.scratch / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, "unexpected tracked"):
                    native.checked_clone(self.scratch, "a" * 40)
                path.unlink()

    def test_private_child_environment_and_streams(self):
        script = """
import os, subprocess, sys
from scripts.ci.tandoor_stability_native import private_process
before = os.environ.copy()
try:
    with private_process():
        assert os.environ.get("PRIVATE_TEST") is None
        assert os.environ.get("JAVA_TOOL_OPTIONS") != before["JAVA_TOOL_OPTIONS"]
        assert os.environ["HOME"] != before["HOME"]
        print("private diagnostic")
        subprocess.run([sys.executable, "-c", "import os; os.write(1, b'private'); os.write(2, b'private')"],
                       check=True)
        raise ValueError
except ValueError:
    pass
assert os.environ == before
print("restored")
"""
        result = subprocess.run([sys.executable, "-B", "-c", script], cwd=ROOT, capture_output=True, text=True,
                                env={"HOME": str(self.tmp), "PATH": os.environ["PATH"], "PRIVATE_TEST": "fixture",
                                     "JAVA_TOOL_OPTIONS": "fixture", "PYTHONDONTWRITEBYTECODE": "1"}, check=True)
        self.assertEqual(result.stdout, "restored\n")
        self.assertEqual(result.stderr, "")
