"""Exercise qualification with real Git and disposable model files, without a JVM."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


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
    for path in ("tandoor.lock", "tandoor.xdl", "androidApp/tandoor.xdl"):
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
    lock = b"[import]\nbenchmarkRelease\n" + (b"b" if fault == "lock" else b"a") * 32 + b"\n\n[import scope]\nandroid\n\n"
    (project / "tandoor.lock").write_bytes(lock)
    (project / "tandoor.xdl").write_text("root model")
    (project / "androidApp/tandoor.xdl").write_text("changed" if fault == "xdl" else "app model")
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
        (self.source / "androidApp").mkdir()
        for name in ("tandoor.lock", "tandoor.xdl", "androidApp/tandoor.xdl", "build.gradle.kts"):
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
        self.assertIn("Matched 2 XDL files", result.stdout)
        self.assertEqual((self.engine / "calls").read_text().splitlines(), ["base", "fresh"])

    def test_rejects_bad_revision_or_ineligible_change_before_import(self):
        self.assertEqual(self.run_probe(head="0" * 40).returncode, 1)
        self.assertEqual(self.run_probe("pin").returncode, 1)
        self.assertFalse((self.engine / "calls").exists())

    def test_rejects_drift_and_gradle_transfer(self):
        for fault in ("xdl", "lock", "props", "fixture", "leak"):
            with self.subTest(fault=fault):
                result = self.run_probe(fault)
                self.assertEqual(result.returncode, 1, result)
                self.assertIn("edited: restore" if fault == "fixture" else "edited: model parity", result.stderr)
