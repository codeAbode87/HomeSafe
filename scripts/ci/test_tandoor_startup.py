"""Build a cold-launch pair from local Git revisions with a synthetic engine."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from scripts.ci import tandoor_outputs_check, tandoor_startup_build


ADAPTER = Path(__file__).resolve().with_name("tandoor_startup.py")
MODEL = ("tandoor.xdl", "androidApp/tandoor.xdl", "baselineprofile/tandoor.xdl", "tandoor.lock")

# Exercise the CLI, its engine import, the real Git revision selection and APK
# inventory with a stand-in for the benchmark driver.
DRIVER = r"""
from pathlib import Path
import shutil
import subprocess
from zipfile import ZipFile

SOURCE = "app/src/commonMain/kotlin/Fixture.kt"
VARIANT = "benchmarkRelease"
ROOT = Path(__file__).resolve().parents[2]
FAULT = (ROOT / "fault").read_text()

def environment(work, source):
    assert "ORG_GRADLE_PROJECT_untrusted" not in source
    return dict(source, TANDOOR_STRICT_IMPORT="0" if FAULT == "strict" else "1",
                TANDOOR_STORE=str(work / "store"), TANDOOR_CACHE="off")

def prepare(project):
    assert not (project / "private-untracked").exists() and (project / "gradlew").exists()
    assert (project / "docs/notes.md").exists()
    name = (project / SOURCE).read_text()
    return {"TEST_SERVER_URL": "different" if FAULT == "fixture" and name == "base" else "synthetic"}

def tandoor(project, env, *args):
    assert args == ("build", VARIANT, ":androidApp", "--once", "--locked")
    assert shutil.which("tandoor", path=env["PATH"]) == str(ROOT / "engine/target/release/tandoor")
    assert not any(Path(env["GRADLE_USER_HOME"]).iterdir())
    assert not any((project / p).exists() for p in (".gradle", "gradle/wrapper/gradle-wrapper.jar",
                                                    "gradlew", "gradlew.bat"))
    assert (project / "gradle/wrapper/gradle-wrapper.properties").read_text() == "tracked"
    assert (project / "local.properties").read_text() == "TEST_SERVER_URL=synthetic\n"
    # A build sees nothing the fingerprint ignores, unless there is no fingerprint.
    assert (project / "docs/notes.md").exists() == (project / "link").is_symlink()
    name = (project / SOURCE).read_text()
    for path in ("tandoor.xdl", "androidApp/tandoor.xdl", "baselineprofile/tandoor.xdl", "tandoor.lock"):
        assert (project / path).read_text() == name + " benchmarkRelease: {} " + path
    assert not (project / ".tandoor").exists()
    with (ROOT / "builds").open("a") as trace:
        print(name, file=trace)
    with (ROOT / "stores").open("a") as trace:
        store = Path(env["TANDOOR_STORE"]) / "actions"
        print(env["TANDOOR_CACHE"], len([p for p in store.rglob("*") if p.is_file()]), file=trace)
    # What a real build leaves for the next one in this store: checked steps, and seeds that nothing checks.
    assert not (store.parent / "seeds").exists()
    for path in (store / "ac" / name, store.parent / "seeds/kotlin" / name):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name)
    folder = project / ".tandoor" / VARIANT / "androidApp"
    folder.mkdir(parents=True)
    apk = folder / "androidApp-benchmarkRelease.apk"
    fault = FAULT if name == "head" else ""
    if fault == "repository":
        raise Exception("build: gaps=0 order=0 errors={'repository': 1, 'private-failure-detail': 2}")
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
    report = {"ok": True, "apk": str(apk), "signed": fault != "unsigned", "seconds": 1, "steps": []}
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
        for name in (*MODEL, "docs/notes.md", "gradlew", "gradlew.bat", "gradle/wrapper/gradle-wrapper.jar",
                     "gradle/wrapper/gradle-wrapper.properties"):
            path = self.app / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("tracked")
        self.git("add", ".")
        self.old = self.commit("old")
        self.adapter = self.root / "scripts/ci" / ADAPTER.name
        self.adapter.parent.mkdir(parents=True)
        for name in (ADAPTER.name, "tandoor_startup_build.py", "tandoor_startup_inputs.py", "tandoor_benchmark_native.py", "tandoor_outputs.py"):
            shutil.copyfile(ADAPTER.with_name(name), self.adapter.with_name(name))
        (self.root / "tandoor.version").write_text(pin + "\n")
        self.overlaid = self.model_commit("overlaid", "ci/benchmarkRelease/{}.snapshot")
        self.git("rm", "-qr", "ci")
        self.base = self.model_commit("base")
        self.head = self.model_commit("head")

    def model_commit(self, label, location="{}"):
        for name in MODEL:
            path = self.app / location.format(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"{label} benchmarkRelease: {{}} {name}")
            self.git("add", str(path))
        return self.commit(label)

    def git(self, *args):
        return subprocess.check_output(["git", "-c", "user.name=test", "-c", "user.email=test@example.com",
                                        *args], cwd=self.app, env=self.env, text=True).strip()

    def commit(self, label):
        self.kotlin.write_text(label)
        self.git("add", str(self.kotlin))
        self.git("commit", "-qm", label)
        return self.git("rev-parse", "HEAD")

    def invoke(self, *, base=None, head=None, fault="", success=False, saved=None, outputs=None, reuse=False):
        (self.engine / "fault").write_text(fault)
        result = subprocess.run([sys.executable, "-I", "-B", self.adapter, "--engine", self.engine,
                                 "--base", base or self.base, "--head", head or self.head,
                                 *(["--saved-base", saved] if saved else []), *(["--reuse-head"] if reuse else []),
                                 *(["--outputs", outputs] if outputs else [])],
                                cwd=self.app, env=self.env, text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode == 0, success, result)
        self.assertNotIn("private-failure-detail", result.stdout + result.stderr)
        self.assertNotIn(str(self.root), result.stdout + result.stderr)
        return result

    def test_builds_both_committed_revisions_and_stages_the_right_apks(self):
        (self.app / "private-untracked").write_text("excluded")
        self.kotlin.write_text("dirty")
        result = self.invoke(success=True)
        self.assertIn("Verified both locked benchmarkRelease APKs", result.stdout)
        self.assertEqual((self.engine / "builds").read_text().splitlines(), ["head", "base"])
        self.assertCountEqual((self.engine / "inspected").read_text().splitlines(), ["base", "head"])
        self.assertEqual({p.name for p in self.output.iterdir()}, {"base.apk", "head.apk"})
        for name in ("base", "head"):
            apk = self.output / (name + ".apk")
            self.assertFalse(apk.is_symlink())
            with ZipFile(apk) as z:
                self.assertEqual(z.read("revision").decode(), name)
        self.assertEqual(self.kotlin.read_text(), "dirty")
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)

    def saved(self, *, libraries=True):
        path = self.root / "saved/head.apk"
        path.parent.mkdir(exist_ok=True)
        with ZipFile(path, "w") as z:
            z.writestr("revision", "saved base")
            for abi in ("arm64-v8a", "armeabi-v7a", "x86", "x86_64") if libraries else ():
                z.writestr("lib/" + abi + "/libfixture.so", b"base")
        return path

    def test_an_apk_main_saved_replaces_only_the_base_build(self):
        saved = self.saved()
        self.assertIn("base saved by main", self.invoke(saved=saved, success=True).stdout)
        self.assertEqual((self.engine / "builds").read_text().splitlines(), ["head"])
        self.assertEqual((self.engine / "inspected").read_text().splitlines(), ["head"])
        self.assertEqual((self.output / "base.apk").read_bytes(), saved.read_bytes())
        with ZipFile(self.output / "head.apk") as z:
            self.assertEqual(z.read("revision").decode(), "head")

    def test_without_a_saved_apk_the_base_is_built(self):
        result = self.invoke(saved=self.root / "saved/head.apk", success=True)
        self.assertIn("base built here", result.stdout)
        self.assertEqual((self.engine / "builds").read_text().splitlines(), ["head", "base"])

    def test_the_head_starts_from_nothing_and_a_missing_base_from_its_steps(self):
        # On main the head is what a release is cleared with.
        self.invoke(success=True)
        stores = self.engine / "stores"
        self.assertEqual(stores.read_text().splitlines(), ["on 0", "on 1"])
        # Main's outputs only when given.
        stores.unlink()
        shutil.rmtree(self.output)
        entry = self.root / "outputs/ac/aa" / ("a" * 64)
        entry.parent.mkdir(parents=True)
        entry.write_text("manifest")
        self.invoke(success=True, outputs=self.root / "outputs")
        self.assertEqual(stores.read_text().splitlines(), ["on 1", "on 2"])

    def docs_commit(self):
        (self.app / "docs/notes.md").write_text("more")
        self.git("add", "docs")
        self.git("commit", "-qm", "docs")
        return self.git("rev-parse", "HEAD")

    def test_revisions_with_the_same_inputs_need_one_build(self):
        docs = self.docs_commit()
        result = self.invoke(base=self.head, head=docs, success=True)
        self.assertIn("base the head's, built from the same inputs; head built here", result.stdout)
        self.assertEqual((self.engine / "builds").read_text().splitlines(), ["head"])
        self.assertEqual((self.engine / "inspected").read_text().splitlines(), ["head"])
        self.assertEqual({p.name for p in self.output.iterdir()}, {"base.apk", "head.apk"})
        self.assertEqual((self.output / "base.apk").read_bytes(), (self.output / "head.apk").read_bytes())
        self.assertFalse((self.output / "base.apk").samefile(self.output / "head.apk"))

    def test_a_pull_request_with_a_saved_base_and_the_same_inputs_builds_nothing(self):
        saved = self.saved()
        result = self.invoke(base=self.head, head=self.docs_commit(), saved=saved, reuse=True, success=True)
        self.assertIn("(base saved by main; head the same APK, saved by main from the same inputs)", result.stdout)
        self.assertFalse((self.engine / "builds").exists())
        for name in ("base.apk", "head.apk"):
            self.assertEqual((self.output / name).read_bytes(), saved.read_bytes())

    def test_the_apk_main_saves_is_the_one_the_pair_would_build(self):
        self.invoke(success=True)
        (self.engine / "fault").write_text("")
        for whole in (False, True):
            with TemporaryDirectory(dir=self.root) as folder, patch.dict(os.environ, self.env, clear=True):
                self.addCleanup(sys.modules.pop, "homesafe_benchmark", None)
                make = lambda: tandoor_outputs_check.build_benchmark(
                    self.app, self.head, Path(folder), Path(folder) / "store", self.engine, True, whole)
                if whole:
                    # The stand-in engine refuses a checkout that still has what the pair deletes.
                    with self.assertRaises(tandoor_startup_build.StageError):
                        make()
                    continue
                built = make()
                with ZipFile(Path(folder) / "head.apk") as mine, ZipFile(self.output / "head.apk") as pair:
                    self.assertEqual({n: mine.read(n) for n in mine.namelist()}, {n: pair.read(n) for n in pair.namelist()})
                self.assertEqual(built.apks["androidApp"], tandoor_outputs_check.sha256(Path(folder) / "head.apk"))

    def test_the_outputs_check_can_start_from_saved_entries_and_from_nothing_else(self):
        (self.engine / "fault").write_text("")
        for name, allowed in (("actions", True), ("seeds", False)):
            with self.subTest(name), TemporaryDirectory(dir=self.root) as folder, patch.dict(os.environ, self.env, clear=True):
                self.addCleanup(sys.modules.pop, "homesafe_benchmark", None)
                store = Path(folder) / "store"
                (store / name).mkdir(parents=True)
                make = lambda: tandoor_outputs_check.build_benchmark(
                    self.app, self.head, Path(folder), store, self.engine, False, False)
                if allowed:
                    self.assertIn("androidApp", make().apks)
                else:
                    self.assertRaises(ValueError, make)

    def test_reusing_the_head_needs_the_same_inputs_and_a_saved_apk(self):
        self.invoke(saved=self.saved(), reuse=True, success=True)
        self.assertEqual((self.engine / "builds").read_text().splitlines(), ["head"])
        with ZipFile(self.output / "head.apk") as z:
            self.assertEqual(z.read("revision").decode(), "head")
        shutil.rmtree(self.output)
        self.invoke(base=self.head, head=self.docs_commit(), reuse=True, success=True)
        self.assertEqual((self.engine / "builds").read_text().splitlines(), ["head", "head"])

    def test_main_builds_its_head_even_when_it_saved_the_same_inputs(self):
        saved = self.saved()
        result = self.invoke(base=self.head, head=self.docs_commit(), saved=saved, success=True)
        self.assertIn("base saved by main; head built here", result.stdout)
        self.assertEqual((self.engine / "builds").read_text().splitlines(), ["head"])
        self.assertEqual((self.output / "base.apk").read_bytes(), saved.read_bytes())

    def test_same_app_that_cannot_be_judged_is_built_twice(self):
        (self.app / "link").symlink_to("docs/notes.md")
        self.git("add", "link")
        self.git("commit", "-qm", "link")
        base = self.git("rev-parse", "HEAD")
        self.invoke(base=base, head=self.docs_commit(), success=True)
        self.assertEqual((self.engine / "builds").read_text().splitlines(), ["head", "head"])

    def test_only_known_engine_labels_are_logged(self):
        result = self.invoke(base=self.head, head=self.docs_commit(), fault="repository")
        self.assertIn("head: locked build (repository)", result.stderr)
        self.assertFalse(self.output.exists())

    def test_a_failed_shared_build_publishes_nothing(self):
        docs = self.docs_commit()
        for fault in ("lock", "unsigned", "libraries", "inspect", "mutation", "gradle", "xdl"):
            with self.subTest(fault=fault):
                self.assertIn("head: ", self.invoke(base=self.head, head=docs, fault=fault).stderr)
                self.assertFalse(self.output.exists())

    def test_unusable_saved_apk_or_changed_fixture_fails(self):
        self.assertIn("base: saved APK", self.invoke(saved=self.saved(libraries=False)).stderr)
        same = dict(base=self.head, head=self.docs_commit(), reuse=True)
        self.assertIn("head: saved APK", self.invoke(saved=self.saved(libraries=False), **same).stderr)
        self.git("reset", "-q", "--hard", self.head)
        saved = self.saved()
        saved.write_bytes(b"")
        self.assertIn("base: saved APK", self.invoke(saved=saved).stderr)
        saved.unlink()
        saved.symlink_to(self.root / "missing")
        self.assertIn("base: saved APK", self.invoke(saved=saved).stderr)
        saved.unlink()
        self.assertIn("base: fixture", self.invoke(saved=self.saved(), fault="fixture").stderr)
        self.assertFalse(self.output.exists())

    def test_base_with_the_old_overlay_builds_from_it(self):
        self.invoke(base=self.overlaid, success=True)
        self.assertEqual((self.engine / "builds").read_text().splitlines(), ["head", "overlaid"])

    def test_incomplete_overlay_or_model_without_benchmark_is_never_built(self):
        result = self.invoke(base=self.old)
        self.assertIn("base: benchmark model", result.stderr)
        self.git("checkout", self.overlaid, "--", "ci")
        self.git("rm", "-qf", "ci/benchmarkRelease/tandoor.lock.snapshot")
        incomplete = self.commit("incomplete")
        self.git("rm", "-qr", "ci")
        result = self.invoke(base=incomplete, head=self.model_commit("head"))
        self.assertIn("base: benchmark model", result.stderr)
        self.assertEqual(set((self.engine / "builds").read_text().splitlines()), {"head"})
        self.assertFalse(self.output.exists())

    def test_wrong_engine_revision_fails_before_build(self):
        self.git("-C", str(self.engine), "commit", "--allow-empty", "-qm", "unexpected")
        self.invoke()
        self.assertFalse((self.engine / "builds").exists())

    def test_strict_and_changed_base_model_publish_nothing(self):
        for fault, builds in (("strict", []), ("base-lock", ["head", "base"])):
            with self.subTest(fault=fault):
                self.invoke(fault=fault)
                self.assertFalse(self.output.exists())
                path = self.engine / "builds"
                self.assertEqual(path.read_text().splitlines() if path.exists() else [], builds)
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
