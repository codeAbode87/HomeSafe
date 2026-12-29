"""Run startup qualification against two local Git revisions and a synthetic engine."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from scripts.ci import tandoor_startup_overlay as overlay


ADAPTER = Path(__file__).resolve().with_name("tandoor_startup.py")

# Exercise the CLI, its engine import, the real Git revision selection and APK
# inventory. Pin the synthetic configuration and use the real routing and
# snapshot logic with a stand-in for the benchmark driver.
DRIVER = r"""
from pathlib import Path
import shutil
import subprocess
from zipfile import ZipFile

SOURCE = "app/src/commonMain/kotlin/Fixture.kt"
VARIANT = "benchmarkRelease"
LOCK = b"[import]\nbenchmarkRelease\n" + b"a" * 32 + b"\n\n[import scope]\nandroid\n\n"
ROOT = Path(__file__).resolve().parents[2]
FAULT = (ROOT / "fault").read_text()

def environment(work, source):
    assert "ORG_GRADLE_PROJECT_untrusted" not in source
    return dict(source, TANDOOR_STRICT_IMPORT="0" if FAULT == "strict" else "1")

def checkout(source, dest, env, services):
    assert services is None
    subprocess.run(["git", "clone", "-q", "--local", "--", source, dest], check=True, env=env)

    for path in ("tandoor.xdl", "androidApp/tandoor.xdl", "baselineprofile/tandoor.xdl", "tandoor.lock"):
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
    assert name in ("old", "base") and (project / "gradlew").exists()
    (project / ".gradle").mkdir()
    (project / "tandoor.xdl").write_text(name + ' defaultVariant "benchmarkRelease"')
    (project / "baselineprofile/tandoor.xdl").write_text("benchmarkRelease: {}")
    (project / "androidApp/tandoor.xdl").write_text("benchmarkRelease: {}")
    (project / "local.properties").write_text("TEST_SERVER_URL=synthetic\n")
    (project / "tandoor.lock").write_bytes(LOCK)
    if FAULT == "upgrade-xdl":
        (project / "baselineprofile/tandoor.xdl").write_text("benchmarkRelease: {changed}")
    if FAULT == "upgrade-lock":
        updated = LOCK.replace(b"a" * 32, b"b" * 32)
        (project / "tandoor.lock").write_bytes(updated)
        return updated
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
    assert shutil.which("tandoor", path=env["PATH"]) == str(ROOT / "engine/target/release/tandoor")
    assert not any(Path(env["GRADLE_USER_HOME"]).iterdir())
    assert not any((project / p).exists() for p in (".gradle", "gradle/wrapper/gradle-wrapper.jar",
                                                    "gradlew", "gradlew.bat"))
    assert (project / "gradle/wrapper/gradle-wrapper.properties").read_text() == "tracked"
    assert (project / "local.properties").read_text() == "TEST_SERVER_URL=synthetic\n"
    name = (project / SOURCE).read_text()
    assert (project / "tandoor.lock").read_bytes() == LOCK
    assert (project / "tandoor.xdl").read_text() == name + ' defaultVariant "benchmarkRelease"'
    assert (project / "androidApp/tandoor.xdl").read_text() == "benchmarkRelease: {}"
    assert not (project / ".tandoor").exists()
    with (ROOT / "builds").open("a") as trace:
        print(name, file=trace)
    folder = project / ".tandoor" / VARIANT / "androidApp"
    folder.mkdir(parents=True)
    apk = folder / "androidApp-benchmarkRelease.apk"
    fault = FAULT if name == "head" else ""
    if fault == "lock" or (FAULT == "base-lock" and name == "base"):
        (project / "tandoor.lock").write_text("changed")
    if fault == "gradle":
        assert shutil.which("gradle", path=env["PATH"]) == str(project.parent / "guard/gradle")
        subprocess.run(["gradle"], env=env)
    if fault == "gradle-home":
        (Path(env["GRADLE_USER_HOME"]) / "cache").touch()
    if fault == "xdl":
        (project / "tandoor.xdl").write_text("changed")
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
        engine = ("-C", str(self.engine))
        self.git(*engine, "init", "-q")
        self.git(*engine, "add", ".")
        self.git(*engine, "commit", "-qm", "engine")
        pin = self.git(*engine, "rev-parse", "HEAD")
        for name in (*overlay.OVERRIDES, "tandoor.lock", "build.gradle.kts", "gradlew", "gradlew.bat",
                     "gradle/wrapper/gradle-wrapper.jar", "gradle/wrapper/gradle-wrapper.properties"):
            path = self.app / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("tracked")
        self.git("add", ".")
        self.historical = self.commit("old")
        config = overlay.model.configuration(self.app, self.env, "HEAD")
        # Use the real codec and snapshot checks with pins for these synthetic Git trees.
        self.adapter = self.root / ADAPTER.name
        for name in (ADAPTER.name, "tandoor_startup_snapshot.py", "tandoor_startup_overlay.py", "tandoor_release.py",
                     "tandoor_startup_model.py", "tandoor_benchmark_native.py"):
            shutil.copyfile(ADAPTER.with_name(name), self.root / name)
        with (self.root / "tandoor_startup_overlay.py").open("a") as script:
            print(f"\nENGINE_SHA = {pin!r}\nmodel.CONFIG_SHA256 = {config!r}", file=script)
        with patch.object(overlay, "ENGINE_SHA", pin), patch.object(overlay.model, "CONFIG_SHA256", config):
            self.base = self.locked_commit("base")
            self.head = self.locked_commit("head")

    def locked_commit(self, name):
        files = {"tandoor.xdl": (name + ' defaultVariant "benchmarkRelease"').encode(),
                 "androidApp/tandoor.xdl": b"benchmarkRelease: {}",
                 "baselineprofile/tandoor.xdl": b"benchmarkRelease: {}"}
        lock = b"[import]\nbenchmarkRelease\n" + b"a" * 32 + b"\n\n[import scope]\nandroid\n\n"
        digest = overlay.snapshot._fixture({"TEST_SERVER_URL": "synthetic"})
        snapshot = overlay.snapshot.Snapshot(tuple(sorted(files.items())), lock, digest)
        for key, data in overlay.encode(self.app, self.env, snapshot).items():
            path = self.app / overlay.ROOT / key
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        self.git("add", overlay.ROOT)
        return self.commit(name)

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
        result = subprocess.run([sys.executable, "-I", "-B", self.adapter, "--engine", self.engine,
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
        self.assertIn("Restored both committed benchmark models", result.stdout)
        self.assertFalse((self.engine / "imports").exists())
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

    def test_historical_base_imports_only_in_separate_checkout(self):
        result = self.invoke(base=self.historical, success=True)
        self.assertIn("Imported the historical base model", result.stdout)
        self.assertEqual((self.engine / "imports").read_text().splitlines(), ["old"])
        for trace in ("builds", "inspected"):
            self.assertEqual((self.engine / trace).read_text().splitlines(), ["old", "head"])

    def test_historical_import_failure_does_not_retry(self):
        self.invoke(base=self.historical, fault="capture")
        self.assertEqual((self.engine / "imports").read_text().splitlines(), ["old"])
        self.assertFalse((self.engine / "builds").exists())

    def test_shallow_history_does_not_allow_import(self):
        (self.app / ".git/shallow").write_text(self.historical + "\n")
        self.invoke(base=self.historical)
        self.assertFalse((self.engine / "imports").exists())

    def test_deleted_overlay_on_either_revision_never_imports(self):
        self.git("rm", "-qr", overlay.ROOT)
        removed = self.commit("removed")
        self.invoke(head=removed)
        self.git("checkout", self.head, "--", overlay.ROOT)
        restored = self.commit("head")
        self.invoke(base=removed, head=restored)
        self.assertFalse((self.engine / "imports").exists())
        self.assertFalse((self.engine / "builds").exists())

    def test_broken_base_never_imports(self):
        (self.app / overlay.ROOT / "manifest.json").write_text("{}")
        self.git("commit", "-qam", "broken base")
        broken = self.git("rev-parse", "HEAD")
        self.git("checkout", self.head, "--", overlay.ROOT)
        self.invoke(base=broken, head=self.commit("head"))
        self.assertFalse((self.engine / "imports").exists())
        self.assertFalse((self.engine / "builds").exists())

    def engine_upgrade(self):
        workflow = self.app / ".github/workflows/ci.yml"
        workflow.parent.mkdir(parents=True)
        prefix = "jobs:\n  startup-perf:\n    env:\n      ENGINE_SHA: "
        config = overlay.model.configuration(self.app, self.env, "HEAD")
        pin = self.git("-C", str(self.engine), "rev-parse", "HEAD")
        with patch.object(overlay.model, "CONFIG_SHA256", config):
            with patch.object(overlay, "ENGINE_SHA", "a" * 40):
                workflow.write_text(prefix + overlay.ENGINE_SHA + "\n")
                self.git("add", str(workflow))
                base = self.locked_commit("base")
            with patch.object(overlay, "ENGINE_SHA", pin):
                workflow.write_text(prefix + pin + "\n")
                self.git("add", str(workflow))
                head = self.locked_commit("head")
        return base, head

    def test_engine_upgrade_reimports_only_base(self):
        base, head = self.engine_upgrade()
        self.invoke(base=base, head=head, success=True)
        self.assertEqual((self.engine / "imports").read_text().splitlines(), ["base"])
        self.assertEqual((self.engine / "builds").read_text().splitlines(), ["base", "head"])

    def test_engine_upgrade_detects_any_changed_snapshot_before_build(self):
        base, head = self.engine_upgrade()
        for fault in ("upgrade-xdl", "upgrade-lock"):
            with self.subTest(fault=fault):
                result = self.invoke(base=base, head=head, fault=fault)
                self.assertIn("base: engine upgrade changed the committed model", result.stderr)
                self.assertFalse((self.engine / "builds").exists())
                self.assertFalse(self.output.exists())

    def updated_configuration(self):
        (self.app / "build.gradle.kts").write_text("updated")
        self.git("commit", "-qam", "updated configuration")
        config = overlay.model.configuration(self.app, self.env, "HEAD")
        pin = self.git("-C", str(self.engine), "rev-parse", "HEAD")
        with patch.object(overlay, "ENGINE_SHA", pin), patch.object(overlay.model, "CONFIG_SHA256", config):
            return config, self.locked_commit("updated")

    def test_previous_base_pin_valid_with_new_head_pin(self):
        config, head = self.updated_configuration()
        with (self.root / "tandoor_startup_overlay.py").open("a") as script:
            print(f"model.CONFIG_SHA256 = {config!r}", file=script)
        self.invoke(head=head, success=True)
        self.assertEqual((self.engine / "builds").read_text().splitlines(), ["base", "updated"])
        self.assertFalse((self.engine / "imports").exists())

    def test_consistent_overlay_cannot_bypass_head_pin(self):
        _, head = self.updated_configuration()
        self.invoke(head=head)
        self.assertEqual((self.engine / "builds").read_text().splitlines(), ["base"])
        self.assertFalse((self.engine / "imports").exists())
        self.assertFalse(self.output.exists())

    def test_stale_head_never_imports(self):
        (self.app / "build.gradle.kts").write_text("changed")
        self.git("commit", "-qam", "build changes")
        self.invoke(head=self.git("rev-parse", "HEAD"))
        self.assertFalse((self.engine / "imports").exists())
        self.assertFalse(self.output.exists())
        self.assertEqual((self.engine / "builds").read_text().splitlines(), ["base"])

    def test_wrong_engine_revision_fails_before_build(self):
        self.git("-C", str(self.engine), "commit", "--allow-empty", "-qm", "unexpected")
        self.invoke()
        self.assertFalse((self.engine / "builds").exists())

    def test_strict_and_invalid_model_never_build_head_or_retry(self):
        for fault in ("strict", "restore", "base-lock"):
            with self.subTest(fault=fault):
                self.invoke(fault=fault)
                self.assertFalse(self.output.exists())
                self.assertFalse((self.engine / "imports").exists())
                path = self.engine / "builds"
                self.assertEqual(path.read_text().splitlines() if path.exists() else [],
                                 ["base"] if fault == "base-lock" else [])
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
        for fault in ("fixture", "lock", "unsigned", "missing", "path", "link", "libraries", "inspect",
                      "mutation", "gradle", "gradle-home", "xdl"):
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
