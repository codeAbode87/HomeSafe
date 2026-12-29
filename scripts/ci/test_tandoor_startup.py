"""Run startup qualification against two local Git revisions and a synthetic engine."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile


ADAPTER = Path(__file__).resolve().with_name("tandoor_startup.py")

# Exercise the CLI, its engine import, the real Git revision selection and APK
# inventory. Pin the synthetic configuration and use the real routing and
# snapshot logic with a stand-in for the benchmark driver.
DRIVER = r"""
from pathlib import Path
import subprocess
from zipfile import ZipFile

import tandoor_startup_model as model

SOURCE = "app/src/commonMain/kotlin/Fixture.kt"
VARIANT = "benchmarkRelease"
LOCK = b"[import]\nbenchmarkRelease\n" + b"a" * 32 + b"\n\n[import scope]\nandroid\n\n"
ROOT = Path(__file__).resolve().parents[2]
FAULT = (ROOT / "fault").read_text()

def environment(work, source):
    assert "ORG_GRADLE_PROJECT_untrusted" not in source
    model.CONFIG_SHA256 = model.configuration(Path.cwd(), source, "HEAD^")
    return dict(source, TANDOOR_STRICT_IMPORT="0" if FAULT == "strict" else "1")

def checkout(source, dest, env, services):
    assert services is None
    subprocess.run(["git", "clone", "-q", "--local", "--", source, dest], check=True, env=env)

    for path in ("tandoor.xdl", "androidApp/tandoor.xdl", "tandoor.lock"):
        (dest / path).unlink()

def prepare(project):
    assert not (project / "private-untracked").exists()
    name = (project / SOURCE).read_text()
    return {"TEST_SERVER_URL": "different" if FAULT == "fixture" and name == "head" else "synthetic"}

def import_check(project, env, constants):
    assert constants == prepare(project)
    name = (project / SOURCE).read_text()
    with (ROOT / "imports").open("a") as trace:
        print(name, file=trace)
    (project / "tandoor.xdl").write_text("base model")
    (project / "androidApp/tandoor.xdl").write_text("app model")
    (project / "local.properties").write_text("TEST_SERVER_URL=synthetic\n")
    (project / "tandoor.lock").write_bytes(LOCK)
    if FAULT == "capture":
        (project / "tandoor.xdl").unlink()
    return LOCK

def local_fields(project, fixture):
    if FAULT == "restore":
        raise ValueError("private-failure-detail")
    return fixture

def regular(path):
    assert path.resolve(strict=True) == path
    return path

def tandoor(project, env, *args):
    assert args == ("build", VARIANT, ":androidApp", "--once", "--locked")
    assert Path(env["PATH"].split(":")[0]) == ROOT / "engine/target/release"
    name = (project / SOURCE).read_text()
    assert (project / "tandoor.lock").read_bytes() == LOCK
    assert (project / "tandoor.xdl").read_text() == "base model"
    assert (project / "androidApp/tandoor.xdl").read_text() == "app model"
    assert not (project / ".tandoor").exists()
    with (ROOT / "builds").open("a") as trace:
        print(name, file=trace)
    folder = project / ".tandoor" / VARIANT / "androidApp"
    folder.mkdir(parents=True)
    apk = folder / "androidApp-benchmarkRelease.apk"
    fault = FAULT if name == "head" else ""
    if fault == "lock" or (FAULT == "base-lock" and name == "base"):
        (project / "tandoor.lock").write_text("changed")
    if fault == "path":
        apk = project / apk.name
    with ZipFile(apk, "w") as z:
        z.writestr("revision", name)
        if fault != "libraries":
            for abi in ("arm64-v8a", "armeabi-v7a", "x86", "x86_64"):
                z.writestr("lib/" + abi + "/libfixture.so", name.encode())
    if fault == "link":
        other = project / "other.apk"
        apk.rename(other)
        apk.symlink_to(other)
    report = {"ok": True, "apk": str(apk), "signed": fault != "unsigned"}
    if fault == "missing":
        del report["signed"]
    return report

def inspect(apk, reports, env, constants):
    assert reports == apk.parent
    assert constants["TEST_SERVER_URL"] in ("synthetic", "different")
    with ZipFile(apk) as z:
        revision = z.read("revision").decode()
    if revision == "head" and FAULT == "inspect":
        raise ValueError("private-failure-detail")
    if revision == "head" and FAULT == "mutation":
        with ZipFile(apk, "a") as z:
            z.writestr("unverified", "late edit")
    with (ROOT / "inspected").open("a") as trace:
        print(revision, file=trace)
    return ("fixture", {})
"""


class StartupPair(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.app = self.root / "app"
        self.app.mkdir()
        self.output = self.app / "build/startup-perf"
        self.engine = self.root / "engine-checkout"
        binary = self.engine / "engine/target/release/tandoor"
        binary.parent.mkdir(parents=True)
        binary.write_text("#!/bin/sh\nexit 1\n")
        binary.chmod(0o700)
        driver = self.engine / "engine/tests/homesafe_benchmark.py"
        driver.parent.mkdir()
        driver.write_text(DRIVER)
        self.env = dict(HOME=str(self.root), TMPDIR=str(self.root), PATH=os.environ["PATH"],
                        JAVA_HOME="/fake/jdk", ANDROID_HOME="/fake/sdk", GIT_CONFIG_NOSYSTEM="1",
                        ORG_GRADLE_PROJECT_untrusted="excluded")
        self.git("init", "-q")
        self.kotlin = self.app / "app/src/commonMain/kotlin/Fixture.kt"
        self.kotlin.parent.mkdir(parents=True)
        (self.app / "androidApp").mkdir()
        for path in ("tandoor.xdl", "androidApp/tandoor.xdl", "tandoor.lock", "build.gradle.kts"):
            (self.app / path).write_text("tracked")
        self.git("add", ".")
        self.base = self.commit("base")
        self.head = self.commit("head")

    def git(self, *args):
        return subprocess.check_output(["git", "-c", "user.name=test", "-c", "user.email=test@example.com",
                                        *args], cwd=self.app, env=self.env, text=True).strip()

    def commit(self, label):
        self.kotlin.write_text(label)
        self.git("add", str(self.kotlin))
        self.git("commit", "-qm", label)
        return self.git("rev-parse", "HEAD")

    def invoke(self, *, base=None, head=None, fault="", success=False):
        (self.engine / "fault").write_text(fault)
        result = subprocess.run([sys.executable, "-I", "-B", ADAPTER, "--engine", self.engine,
                                 "--base", base or self.base, "--head", head or self.head],
                                cwd=self.app, env=self.env, text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode == 0, success, result)
        self.assertNotIn("private-failure-detail", result.stdout + result.stderr)
        self.assertNotIn(str(self.root), result.stdout + result.stderr)
        return result

    def test_inspects_both_committed_revisions_and_stages_the_right_apks(self):
        (self.app / "private-untracked").write_text("excluded")
        self.kotlin.write_text("dirty")
        result = self.invoke(success=True)
        self.assertIn("Reused the verified base benchmark model", result.stdout)
        self.assertEqual((self.engine / "imports").read_text().splitlines(), ["base"])
        self.assertEqual((self.engine / "builds").read_text().splitlines(), ["base", "head"])
        self.assertCountEqual((self.engine / "inspected").read_text().splitlines(), ["base", "head"])
        self.assertEqual({p.name for p in self.output.iterdir()}, {"base.apk", "head.apk"})
        for name in ("base", "head"):
            apk = self.output / (name + ".apk")
            self.assertFalse(apk.is_symlink())
            with ZipFile(apk) as z:
                self.assertEqual(z.read("revision").decode(), name)
        self.assertEqual(self.kotlin.read_text(), "dirty")
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)

    def test_mixed_diff_requires_both_imports(self):
        (self.app / "build.gradle.kts").write_text("changed")
        self.git("commit", "-qam", "build changes")
        result = self.invoke(success=True, head=self.git("rev-parse", "HEAD"))
        self.assertIn("Imported both benchmark models independently", result.stdout)
        for trace in ("imports", "builds", "inspected"):
            self.assertEqual((self.engine / trace).read_text().splitlines(), ["base", "head"])

    def test_strict_and_invalid_model_never_build_head_or_retry(self):
        for fault in ("strict", "capture", "restore", "base-lock"):
            with self.subTest(fault=fault):
                self.invoke(fault=fault)
                self.assertFalse(self.output.exists())
                for trace, expected in (("imports", [] if fault == "strict" else ["base"]),
                                        ("builds", ["base"] if fault in ("restore", "base-lock") else [])):
                    path = self.engine / trace
                    self.assertEqual(path.read_text().splitlines() if path.exists() else [], expected)
                    path.unlink(missing_ok=True)

    def test_rejects_wrong_or_unavailable_revisions(self):
        unrelated = self.git("commit-tree", self.git("rev-parse", "HEAD^{tree}"), "-m", "unrelated root")
        self.git("update-ref", "refs/heads/unrelated", unrelated)
        for base, head in [(unrelated, self.head), (self.head, self.base), (self.head, self.head), ("HEAD^", self.head),
                           (self.base[:12], self.head), ("0" * 40, self.head), (self.base, "HEAD")]:
            with self.subTest(base=base, head=head):
                self.invoke(base=base, head=head)
                self.assertFalse(self.output.exists())

    def test_failed_pair_never_publishes_one_side(self):
        for fault in ("fixture", "lock", "unsigned", "missing", "path", "link", "libraries", "inspect", "mutation"):
            with self.subTest(fault=fault):
                self.invoke(fault=fault)
                self.assertFalse(self.output.exists())

    def test_rejects_redirected_engine(self):
        binary = self.engine / "engine/target/release/tandoor"
        other = self.root / "other"
        binary.rename(other)
        binary.symlink_to(other)
        self.invoke()
        self.assertFalse(self.output.exists())
        self.assertFalse((self.engine / "inspected").exists())

    def test_rejects_stale_or_redirected_outputs(self):
        self.output.mkdir(parents=True)
        kept = self.output / "head.apk"
        kept.write_bytes(b"existing")
        self.invoke()
        self.assertEqual(kept.read_bytes(), b"existing")
        self.assertFalse((self.output / "base.apk").exists())
        kept.unlink()
        self.output.rmdir()
        self.output.parent.rmdir()
        other = self.root / "other"
        other.mkdir()
        self.output.parent.symlink_to(other, target_is_directory=True)
        self.invoke()
        self.assertEqual(list(other.iterdir()), [])
