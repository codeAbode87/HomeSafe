"""Exercise private startup server staging without the JVM, network or Android SDK."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


CLI = Path(__file__).resolve().with_name("tandoor_startup_server.py")
VALIDATOR = Path("scripts/ci/tandoor_benchmark_server.py")
LAUNCHER = Path("fake-frigate/build/install/fake-frigate/bin/fake-frigate")
MAIN = "com.meticulouscreations.homesafe.fakefrigate.MainKt"

# Two dependencies share a basename. A sorted or flattened copy of the
# runtime classpath must not accidentally pass the launcher test.
ENGINE = """#!/usr/bin/env python3
from pathlib import Path
import hashlib, json, os, sys
from zipfile import ZipFile

assert sys.argv[1:] == ["build", ":fake-frigate", "--runtime-classpath", "--locked", "--json", "--once"]
assert "ORG_GRADLE_PROJECT_untrusted" not in os.environ
assert os.environ["TANDOOR_THREADS"] == "2" and os.environ["TANDOOR_HEAP"] == "3g"
assert os.environ["TANDOOR_STRICT_IMPORT"] == "1"
assert not Path("private-untracked").exists()
assert Path("tandoor.lock").read_text().startswith("[jvmApplication :fake-frigate]")
trace = Path(__file__).parent
fault = (trace / "fault").read_text()
print("Private diagnostic", file=sys.stderr)
(trace / "called").touch()
if fault == "repository":
    print('{"errors":[{"message":"Private repository unavailable"}]}')
    sys.exit(1)
if fault == "build":
    sys.exit(1)
if fault == "malformed":
    print("Private malformed report")
    sys.exit(0)
if fault == "lock":
    Path("tandoor.lock").write_text("drift")
if fault == "xdl":
    Path("fake-frigate/tandoor.xdl").write_text("drift")
main = Path.cwd() / ".tandoor/main/fake-frigate/fake-frigate.jar"
main.parent.mkdir(parents=True)
clip = "fake-frigate/two-seconds.mp4"
with ZipFile(main, "w") as jar:
    if fault != "class":
        jar.writestr("com/meticulouscreations/homesafe/fakefrigate/MainKt.class", b"server")
    jar.writestr(clip, b"wrong" if fault == "clip" else Path("fake-frigate/src/main/resources", clip).read_bytes())
store = Path(os.environ["TANDOOR_STORE"]) / "files"
gradle = Path(os.environ["GRADLE_USER_HOME"]) / "caches/modules-2/files-2.1"
paths = [main, store / "z/dependency with spaces.jar", store / "a/dependency with spaces.jar", gradle / "dep.jar"]
if fault == "outside":
    paths[1] = Path.cwd() / "unexpected.jar"
for index, path in enumerate(paths[1:], 1):
    path.parent.mkdir(parents=True)
    with ZipFile(path, "w") as jar:
        jar.writestr("Example.class", str(index))
if fault == "link":
    paths[1].unlink()
    paths[1].symlink_to(paths[2])
if fault == "wrong-order":
    paths.reverse()
(trace / "digests").write_text(json.dumps([hashlib.sha256(p.read_bytes()).hexdigest() for p in paths]))
print(json.dumps(dict(ok=fault != "failed", module=":fake-frigate", jar=str(main), runtimeClasspath=list(map(str, paths)))))
"""

JAVA = """#!/usr/bin/env python3
import json, sys
print(json.dumps(sys.argv[1:]))
"""


class StartupServer(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.app = self.root / "app"
        self.runner = self.root / "runner"
        self.scratch = self.runner / "scratch"
        self.scratch.mkdir(parents=True)
        self.runtime = self.runner / "runtime path ' $literal"
        self.engine = self.scratch / "engine-repo"
        self.binary = self.engine / "engine/target/release/tandoor"
        self.java = self.root / "jdk path/bin/java"
        for path, script in ((self.binary, ENGINE), (self.java, JAVA)):
            path.parent.mkdir(parents=True)
            path.write_text(script)
            path.chmod(0o700)
        self.launcher = self.app / LAUNCHER
        self.env = dict(PATH=os.environ["PATH"], HOME=str(self.root), JAVA_HOME=str(self.java.parents[1]),
                        ANDROID_HOME="/sdk", RUNNER_TEMP=str(self.runner), TMPDIR=str(self.scratch),
                        ORG_GRADLE_PROJECT_untrusted="excluded")
        for name, data in (
            ("tandoor.lock", "[jvmApplication :fake-frigate]\n" + "a" * 32 + "\n\n[runtime :fake-frigate]\nexample:lib:1\n"),
            ("tandoor.xdl", "project {}\n"), ("fake-frigate/tandoor.xdl", "jvmLibrary {}\n"),
            ("fake-frigate/src/main/resources/fake-frigate/two-seconds.mp4", "video"),
            (VALIDATOR, CLI.with_name(VALIDATOR.name).read_text()),
        ):
            path = self.app / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(data)
        self.git("init", "-q", "--object-format=sha1")
        self.git("add", ".")
        self.git("commit", "-qm", "fixture")
        self.sha = self.git("rev-parse", "HEAD")
        (self.app / "private-untracked").touch()

    def git(self, *args):
        return subprocess.check_output(["git", "-c", "user.name=test", "-c", "user.email=test@example.com",
                                        "-c", "commit.gpgsign=false", *args], cwd=self.app, text=True).strip()

    def invoke(self, *, success=False, fault="", head=None, runtime=None):
        (self.binary.parent / "fault").write_text(fault)
        result = subprocess.run([sys.executable, "-I", "-B", CLI, "--head", head or self.sha, "--engine",
                                 self.engine, "--runtime", runtime or self.runtime],
                                cwd=self.app, env=self.env, text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0 if success else 1, result.stderr)
        for marker in ("Private", "Traceback", str(self.root), "dependency with spaces"):
            self.assertNotIn(marker, result.stdout + result.stderr)

        return result

    def test_failed_download_keeps_repository_details_private(self):
        self.assertIn("locked build (dependency resolution)", self.invoke(fault="repository").stderr)
        self.assertFalse(self.launcher.exists())

    def test_ordered_private_runtime_survives_cleanup_and_forwards_every_argument(self):
        self.invoke(success=True)
        expected = json.loads((self.binary.parent / "digests").read_text())
        shutil.rmtree(self.scratch)
        self.assertTrue(os.access(self.launcher, os.X_OK))
        self.assertFalse(self.launcher.is_symlink())
        self.assertEqual(self.launcher.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.runtime.stat().st_mode & 0o777, 0o700)
        arguments = ["--port", "8971", "--host", "::", "--advertise", "localhost", "two words", "*", ""]
        argv = json.loads(subprocess.check_output([self.launcher, *arguments], cwd=self.root,
                                                  env=self.env, timeout=5))
        self.assertEqual(argv[0], "-cp")
        self.assertEqual(argv[2:], [MAIN, *arguments])
        jars = [Path(p) for p in argv[1].split(os.pathsep)]
        self.assertEqual(jars, [self.runtime / f"{index:04d}.jar" for index in range(len(expected))])
        self.assertEqual([hashlib.sha256(p.read_bytes()).hexdigest() for p in jars], expected)
        for path in jars:
            self.assertFalse(path.is_symlink())
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(path.stat().st_nlink, 1)

    def test_rejects_invalid_build_and_runtime_evidence(self):
        for fault in ("build", "failed", "malformed", "class", "clip", "wrong-order", "outside", "link", "lock", "xdl"):
            with self.subTest(fault=fault):
                trace = self.binary.parent / "called"
                trace.unlink(missing_ok=True)
                self.invoke(fault=fault)
                self.assertTrue(trace.is_file())
                self.assertFalse(self.launcher.exists())
                self.assertFalse(self.runtime.exists())

    def test_wrong_revision_and_unsafe_runtime_never_stage(self):
        for revision in ("HEAD", self.sha[:12], "0" * 40):
            with self.subTest(revision=revision):
                self.invoke(head=revision)
        for path in (Path("runtime"), self.root / "outside", self.scratch / "inside", self.runner / "bad:name"):
            with self.subTest(path=path):
                self.invoke(runtime=path)
                self.assertFalse((self.app / path).exists())
        self.assertFalse(self.launcher.exists())

    def test_refuses_existing_and_redirected_destinations(self):
        self.runtime.mkdir()
        sentinel = self.runtime / "keep"
        sentinel.write_bytes(b"unchanged")
        self.invoke()
        self.assertEqual(sentinel.read_bytes(), b"unchanged")
        kept = self.runner / "kept"
        self.runtime.rename(kept)
        self.runtime.symlink_to(kept, target_is_directory=True)
        self.invoke()
        self.assertEqual([p.name for p in kept.iterdir()], ["keep"])
        self.runtime.unlink()
        self.launcher.parent.mkdir(parents=True)
        self.launcher.write_bytes(b"existing")
        self.invoke()
        self.assertEqual(self.launcher.read_bytes(), b"existing")
        self.launcher.unlink()
        self.launcher.symlink_to(kept / "missing")
        self.invoke()
        self.assertTrue(self.launcher.is_symlink())
        self.assertFalse((kept / "missing").exists())
        self.assertFalse(self.runtime.exists())

    def test_rejects_links_to_engine_or_launcher_parent(self):
        build = self.app / "fake-frigate/build"
        redirected = self.root / "redirected"
        redirected.mkdir()
        build.symlink_to(redirected, target_is_directory=True)
        self.invoke()
        self.assertEqual(list(redirected.iterdir()), [])
        build.unlink()
        other = self.binary.with_name("other")
        self.binary.rename(other)
        self.binary.symlink_to(other)
        self.invoke()
        self.assertFalse(self.launcher.exists())
        self.assertFalse(self.runtime.exists())
