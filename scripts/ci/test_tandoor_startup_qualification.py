"""Exercise qualification with real Git and disposable model files, without a JVM."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_startup_overlay as overlay


SCRIPT = Path(__file__).with_name("qualify_startup_model.py").resolve()
GREETING = "shared/src/commonMain/kotlin/com/meticulouscreations/homesafe/Greeting.kt"
DRIVER = r'''
from pathlib import Path
import subprocess
import tandoor_startup_model as model

ROOT = Path(__file__).resolve().parents[2]
FAULT = (ROOT / "fault").read_text()

def environment(work, source):
    assert "UNRELATED" not in source
    if FAULT != "pin":
        model.CONFIG_SHA256 = model.configuration(Path.cwd(), source, "HEAD")
    return dict(source, TANDOOR_STRICT_IMPORT="1")

def checkout(source, dest, env, services):
    assert services is None
    subprocess.run(["git", "clone", "-q", "--local", "--shared", "--", source, dest], check=True, env=env)
    for path in ("tandoor.lock", "tandoor.xdl", "androidApp/tandoor.xdl", "baselineprofile/tandoor.xdl", "shared/tandoor.xdl"):
        (dest / path).unlink()

def prepare(project):
    greeting, = project.rglob("Greeting.kt")
    assert (' + " updated"' in greeting.read_text()) == (project.name != "base")
    return {"FIELD": "other" if FAULT == "fixture" and project.name == "restored" else "synthetic"}

def import_check(project, env, fields):
    assert project.name in ("base", "fresh")
    print("private-driver-detail")
    with (ROOT / "calls").open("a") as trace:
        print(project.name, file=trace)
    fault = FAULT if project.name == "fresh" else ""
    if project.name == "base" and FAULT.startswith("base-"):
        fault = FAULT.removeprefix("base-")
    if fault == "blocked":
        raise RuntimeError("import: gaps=0 order=0 errors={'repository': 3, 'private-driver-detail': 1}")
    if fault == "crash":
        raise RuntimeError("private-driver-detail")
    lock = b"[import]\nbenchmarkRelease\n" + (b"b" if fault == "lock" else b"a") * 32 + b"\n\n[import scope]\nandroid\n\n"
    (project / "tandoor.lock").write_bytes(lock)
    (project / "tandoor.xdl").write_text('defaultVariant "benchmarkRelease"')
    (project / "androidApp/tandoor.xdl").write_text("changed" if fault == "xdl" else "benchmarkRelease: app")
    (project / "baselineprofile/tandoor.xdl").write_text("benchmarkRelease: profile")
    (project / "shared/tandoor.xdl").write_text("changed" if fault == "shared" else "tracked")
    (project / "local.properties").write_text("private-driver-detail" if fault == "props" else "FIELD=synthetic\n")
    (project / ".tandoor").mkdir()
    (project / ".tandoor/gradle.json").write_text("private-driver-detail")
    return lock

def local_fields(project, fixture):
    assert project.name == "restored"
    if FAULT == "leak":
        (project / ".tandoor").mkdir()
        (project / ".tandoor/gradle.json").touch()
    return fixture
'''


class StartupQualification(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.source = root / "source"
        greeting = self.source / GREETING
        greeting.parent.mkdir(parents=True)
        greeting.write_text("class Greeting {\n    fun greet(): String = sayHello(platform.name)\n}\n")
        benchmark = {
            "tandoor.xdl": b'defaultVariant "benchmarkRelease"',
            "androidApp/tandoor.xdl": b"benchmarkRelease: app",
            "baselineprofile/tandoor.xdl": b"benchmarkRelease: profile",
            "shared/tandoor.xdl": b"tracked",
            "tandoor.lock": b"[import]\nbenchmarkRelease\n" + b"a" * 32 + b"\n\n[import scope]\nandroid\n\n",
        }
        for name in (*benchmark, "build.gradle.kts"):
            (self.source / name).parent.mkdir(parents=True, exist_ok=True)
            (self.source / name).write_text("tracked")
        self.engine = root / "engine"
        driver = self.engine / "engine/tests/homesafe_benchmark.py"
        driver.parent.mkdir(parents=True)
        driver.write_text(DRIVER)
        binary = self.engine / "engine/target/release/tandoor"
        binary.parent.mkdir(parents=True)
        binary.touch(mode=0o700)
        self.work = root / "scratch"
        self.work.mkdir()
        self.env = dict(PATH=os.environ["PATH"], HOME=str(root), TMPDIR=str(self.work),
                        GIT_CONFIG_NOSYSTEM="1", UNRELATED="private-driver-detail")
        self.git("init", "-q")
        self.git("add", ".")
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "initial")
        for name, data in benchmark.items():
            (self.source / name).write_bytes(data)
        saved = overlay.snapshot.capture(self.source, benchmark["tandoor.lock"], {"FIELD": "synthetic"})
        config = overlay.model.configuration(self.source, self.env, "HEAD")
        with patch.object(overlay.model, "CONFIG_SHA256", config):
            for name, data in overlay.encode(self.source, self.env, saved).items():
                path = self.source / overlay.ROOT / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
        for name in benchmark:
            (self.source / name).write_text("tracked")
        self.git("add", overlay.ROOT)
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "model")
        self.head = self.git("rev-parse", "HEAD")

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.source, env=self.env, text=True).strip()

    def run_probe(self, fault="", head=None):
        (self.engine / "fault").write_text(fault)
        result = subprocess.run([sys.executable, "-I", "-B", SCRIPT, "--head", head or self.head,
                                 "--engine", self.engine], env=self.env, cwd=self.source,
                                capture_output=True, text=True, timeout=20)
        self.assertNotIn("private-driver-detail", result.stdout + result.stderr)
        self.assertNotIn(str(self.source.parent), result.stdout + result.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(list(self.work.iterdir()), [])
        return result

    def test_independent_imports_and_restore(self):
        result = self.run_probe()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Matched 4 XDL files", result.stdout)
        self.assertEqual((self.engine / "calls").read_text().splitlines(), ["base", "fresh"])

    def test_rejects_bad_revision_or_ineligible_change_before_import(self):
        self.assertEqual(self.run_probe(head="0" * 40).returncode, 1)
        self.assertEqual(self.run_probe("pin").returncode, 1)
        self.assertFalse((self.engine / "calls").exists())

    def test_tracked_model_must_match_first_import_before_edit(self):
        for fault in ("base-xdl", "base-shared", "base-lock"):
            with self.subTest(fault=fault):
                trace = self.engine / "calls"
                trace.unlink(missing_ok=True)
                result = self.run_probe(fault)
                self.assertEqual(result.returncode, 1, result)
                self.assertIn("(base: tracked model parity)", result.stderr)
                self.assertEqual(trace.read_text().splitlines(), ["base"])

    def test_import_failures_report_only_allowlisted_causes(self):
        for fault, side, cause in (("base-blocked", "base", " [import.blocked, import.error.repository]"),
                                   ("blocked", "edited", " [import.blocked, import.error.repository]"),
                                   ("base-crash", "base", "")):
            with self.subTest(fault=fault):
                result = self.run_probe(fault)
                self.assertEqual(result.returncode, 1, result)
                self.assertIn(f"({side}: strict import{cause})", result.stderr)

    def test_rejects_drift_and_gradle_transfer(self):
        for fault in ("xdl", "lock", "props", "base-props", "fixture", "leak"):
            with self.subTest(fault=fault):
                result = self.run_probe(fault)
                self.assertEqual(result.returncode, 1, result)
                self.assertIn("edited: restore" if fault == "fixture" else "edited: model parity", result.stderr)
