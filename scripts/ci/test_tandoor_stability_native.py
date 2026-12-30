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
from urllib.error import HTTPError
from zipfile import ZipFile

from scripts.ci import tandoor_stability_native as native
from scripts.ci import tandoor_stability_reuse as reuse
from scripts.ci.tandoor_services_mode import synthetic_config
from scripts.ci.tandoor_stability import MODULES, ROOT


class Downloads(unittest.TestCase):
    def fetch(self, *answers):
        with patch.object(native, "urlopen", side_effect=answers) as opened, patch.object(native.time, "sleep") as slept:
            try:
                return native.download("https://example.invalid/a.jar"), opened.call_count, slept.call_args_list
            except HTTPError as error:
                return error.code, opened.call_count, slept.call_args_list

    @staticmethod
    def refused(code):
        return HTTPError("https://example.invalid/a.jar", code, "", {}, None)

    def test_waits_out_a_rate_limit(self):
        limited = HTTPError("https://example.invalid/a.jar", 429, "", {"Retry-After": "7"}, None)
        data, calls, waits = self.fetch(limited, self.refused(503), io.BytesIO(b"jar"))
        self.assertEqual((data, calls, [wait.args[0] for wait in waits]), (b"jar", 3, [7, 10]))

    def test_gives_up(self):
        self.assertEqual(self.fetch(self.refused(404))[:2], (404, 1))
        self.assertEqual(self.fetch(*[self.refused(429)] * 5)[:2], (429, 5))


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

    def test_only_the_chosen_modules_get_the_analyzer(self):
        for module in MODULES:
            target = self.scratch / module / "tandoor.xdl"
            target.parent.mkdir(parents=True)
            target.write_bytes((ROOT / module / target.name).read_bytes())
        native.overlay(self.scratch, self.reports, self.compiler, ("app", "features/home"))
        for module in MODULES:
            changed = (self.scratch / module / "tandoor.xdl").read_bytes() != (ROOT / module / "tandoor.xdl").read_bytes()
            self.assertEqual(changed, module in ("app", "features/home"), module)
        # The lock may then change for those two alone, and for none if there are none.
        original = (ROOT / "tandoor.lock").read_text()

        def updated(*names):
            text = original
            for name in names:
                text = re.sub(rf"^({name}(?:@test)?) [a-f0-9]{{16}}$", r"\1 aaaaaaaaaaaaaaaa", text, flags=re.MULTILINE)
                text += f"\n[plugin {name} {native.PLUGIN}]\n{native.COMPILER}\n"
            return text
        native.verify_lock(original, updated(":app", ":home"), ("app", "features/home"))
        native.verify_lock(original, original, ())
        for names, modules in (((":app", ":home"), ("app",)), ((":app",), ("app", "features/home")), ((":app",), ())):
            with self.subTest(names=names, modules=modules), self.assertRaises(ValueError):
                native.verify_lock(original, updated(*names), modules)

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
        with self.assertRaisesRegex(ValueError, "pre-existing"):
            native.build(self.scratch, env, b"fixture", instrumented=True)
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
        apk.unlink()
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
            lock.write_bytes(original + b"\n[import]\ndebug\n" + b"a" * 32 + b"\n")
            with self.assertRaisesRegex(ValueError, "import records"):
                run("imported")
            self.assertFalse((self.tmp / "imported/original").exists())

    def test_one_build_analyzes_before_the_services_arrive(self):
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

        def overlay(checkout, reports, compiler, modules):
            self.assertFalse((checkout / config).exists())
            self.assertEqual(modules, MODULES)
            self.report = reports / "app/stability-info.json"
            (checkout / "instrumented").touch()

        def tandoor(checkout, env, expected):
            strict = env.get("TANDOOR_STRICT_IMPORT") == "1"
            self.assertEqual(expected, (checkout / "tandoor.lock").read_bytes())
            self.assertNotIn("PRIVATE_TEST", env)
            self.assertNotIn("PRIVATE_TEST", os.environ)
            self.assertEqual(env["TANDOOR_CACHE"], "off")
            self.assertFalse((checkout / apk).exists())
            print("private diagnostic")
            kind = "plain" if not (checkout / "instrumented").exists() else "delivery" if strict else "analysis"
            contents = b"apk"
            if kind == "analysis":
                self.assertFalse((checkout / config).exists())
                self.report.parent.mkdir()
                self.report.write_text("report")
                contents = b"without services"
            elif kind == "delivery":
                self.assertEqual((checkout / config).exists(), mode not in ("absent", "unmatched"))
                if mode == "again":
                    # The same bytes, but written by an analyzer that ran next to the services.
                    self.report.unlink()
                    self.report.write_text("report")
            elif mode == "repacked":
                contents = b"repacked"
            (checkout / apk).parent.mkdir(parents=True, exist_ok=True)
            (checkout / apk).write_bytes(contents)
            events.append((kind, checkout))
            steps = [dict(step=f":{kind} kotlin", why="first time", start=0.5, seconds=2.0)]
            return checkout / apk, dict(ok=True, warnings=["private diagnostic"], steps=steps)

        def payload(path):
            return {"classes.dex": b"other" if mode == "payload" and path.parent == self.tmp / mode else b"dex"}

        def export_apk(checkout, source, output, env):
            self.assertEqual(events[-1][0], "delivery")
            (output / apk.name).write_bytes(source.read_bytes())

        def digest(checkout):
            plain = not (checkout / "instrumented").exists()
            return ("d" if plain and mode == "classes" else "c") * 64

        def export(reports, output):
            (output / "reports").mkdir()

        apk = native.artifacts.APK
        once = ["clone", "analysis", "delivery"]
        both = once + ["clone", "plain"]
        with (patch.object(native, "clone", clone), patch.object(native, "artifact"),
              patch.object(native, "tandoor", tandoor), patch.object(native, "verify_lock"),
              patch.object(native.artifacts, "export_apk", export_apk),
              patch.object(native.subprocess, "run"), patch.object(native.gate, "inputs", return_value=["row"]),
              patch.object(native.gate, "compare") as compare, patch.object(native.artifacts, "export_reports", export),
              patch.object(native.classes, "digest", digest), patch.object(native, "payload", payload),
              patch.object(native, "overlay", side_effect=overlay) as instrumented,
              patch.dict(os.environ, PRIVATE_TEST="private diagnostic")):
            for mode, content, code, expected in (
                ("absent", None, 0, once), ("unmatched", release_only, 0, once), ("debug", sample, 0, once),
                ("same", sample, 0, both), ("payload", sample, native.PAYLOAD_CHANGED, both),
                ("classes", sample, native.PAYLOAD_CHANGED, both), ("repacked", sample, native.BYTES_CHANGED, both),
                ("unstable", sample, 1, once), ("again", sample, 1, once),
                ("invalid", {}, 1, ["clone", "analysis"]), ("failure", sample, 1, ["clone"]),
            ):
                with self.subTest(mode=mode):
                    events.clear()
                    output = self.tmp / mode
                    if content is not None:
                        (source / config).write_text(json.dumps(content))
                    instrumented.side_effect = RuntimeError("private diagnostic") if mode == "failure" else overlay
                    # Any comparison failure ends the run as such, never as a difference between APKs.
                    compare.return_value = 3 if mode == "unstable" else 0
                    identity = expected == both or mode == "unstable"
                    log = io.StringIO()
                    with redirect_stderr(log), redirect_stdout(log):
                        found = native.main(["--sha", "a" * 40, "--jars", str(self.tmp),
                                             "--services-root", str(source), "--output", str(output),
                                             "--times", str(self.tmp / f"{mode}.txt"),
                                             *(["--check-identity"] if identity else [])])
                    times = (self.tmp / f"{mode}.txt").read_text()
                    self.assertNotIn("private", times)
                    self.assertEqual(":analysis kotlin" in times, mode != "failure")
                    # Not a word about the build beside the services but its time.
                    self.assertNotIn(":delivery", times)
                    self.assertNotIn("private diagnostic", log.getvalue())
                    self.assertEqual(os.environ["PRIVATE_TEST"], "private diagnostic")
                    self.assertEqual(found, code)
                    self.assertEqual([e for e, _ in events], expected)
                    self.assertFalse(any(path.exists() for _, path in events))
                    # What was finished stays reviewable. The fingerprint comes last.
                    self.assertEqual((output / "reports").exists(), mode != "failure")
                    self.assertEqual((output / apk.name).exists(), mode not in ("failure", "invalid"))
                    self.assertEqual((output / native.CLASSES).exists(), mode not in ("failure", "invalid", "again"))
                    if content is not None:
                        self.assertEqual((source / config).read_text(), json.dumps(content))

    def test_options_of_a_delivery_need_one(self):
        args = ["--sha", "a" * 40, "--jars", str(self.tmp), "--output", str(self.tmp / "out")]
        for more in (["--check-identity"], ["--outputs", str(self.tmp)], ["--times", str(self.tmp / "times")]):
            with self.subTest(more=more), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                native.main([*args, *more])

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
