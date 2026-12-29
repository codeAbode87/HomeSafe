"""Exercise the benchmark model codec against real local Git blobs."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts.ci import tandoor_startup_overlay as overlay


FIXTURE = {"TEST_USERNAME": "synthetic-only"}
LOCK = b"[import]\nbenchmarkRelease\n" + b"1" * 32 + b"\n\n[import scope]\nandroid\n"
FILES = {"tandoor.xdl": b'project { defaultVariant "benchmarkRelease" }',
         "androidApp/tandoor.xdl": b'androidApplication { benchmarkRelease: {} }',
         "baselineprofile/tandoor.xdl": b'androidTest { benchmarkRelease: {} }',
         "features/home/tandoor.xdl": b"unchanged"}


class StartupOverlayTest(unittest.TestCase):
    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.org",
                        "-c", "commit.gpgSign=false", *args], cwd=self.project, check=True)

    def commit(self, *paths):
        self.git("add", "--", *paths)
        self.git("commit", "-qm", "model")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name).resolve()
        self.root = self.project / overlay.ROOT
        self.git("init", "-q")
        for name in (*FILES, "tandoor.lock"):
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"debug" if name in (*overlay.OVERRIDES, "tandoor.lock") else FILES[name])
        self.commit(".")
        pin = overlay.model.configuration(self.project, os.environ, "HEAD")
        patched = patch.object(overlay.model, "CONFIG_SHA256", pin)
        patched.start()
        self.addCleanup(patched.stop)
        self.capture = overlay.snapshot.Snapshot(tuple(sorted(FILES.items())), LOCK, overlay.snapshot._fixture(FIXTURE))
        self.data = overlay.encode(self.project, os.environ, self.capture)
        for name, data in self.data.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        self.commit(overlay.ROOT)
        for name in (*FILES, "tandoor.lock"):
            (self.project / name).unlink()

    def load(self):
        return overlay.load(self.project, os.environ, FIXTURE)

    def test_roundtrip_missing_worktree_debug_model(self):
        self.assertEqual(self.load(), self.capture)
        self.assertEqual(set(self.data), {"manifest.json", "tandoor.lock.snapshot",
                                         "tandoor.xdl.snapshot", "baselineprofile/tandoor.xdl.snapshot",
                                         "androidApp/tandoor.xdl.snapshot"})
        self.assertNotIn(b"synthetic-only", b"".join(self.data.values()))
        self.assertEqual(self.data, overlay.encode(self.project, os.environ, self.load()))
        with self.assertRaises(ValueError):
            overlay.load(self.project, os.environ, {"TEST_USERNAME": "different"})
        with patch.object(overlay, "ENGINE_SHA", "0" * 40), self.assertRaises(ValueError):
            self.load()

    def test_library_entries_need_a_source_repository(self):
        entry = b"\nlibrary a:b:1 b-1.aar " + b"0" * 64 + b" %s\n"
        for source, valid in ((b"google", True), (b"google b.aar", True), (b"?", False), (b"? b.aar", False)):
            with self.subTest(source=source):
                capture = self.capture._replace(lock=LOCK + entry % source)
                if valid:
                    overlay.encode(self.project, os.environ, capture)
                else:
                    with self.assertRaises(ValueError):
                        overlay.encode(self.project, os.environ, capture)

    def test_reject_invalid_overrides_and_locks(self):
        for lock in (LOCK + b"[gaps]\n", LOCK.replace(b"android", b"all"),
                     LOCK.replace(b"benchmarkRelease", b"debug"), LOCK + b"/tmp/checkout", LOCK + b"../outside", LOCK * 2):
            with self.assertRaises(ValueError):
                overlay.encode(self.project, os.environ, self.capture._replace(lock=lock))
        for name, value in (("../extra", b"more"), ("features/home/tandoor.xdl", b"changed"),
                            ("androidApp/tandoor.xdl", b'benchmarkRelease: { TEST_PASSWORD: "value" }'),
                            ("tandoor.xdl", b"wrong variant")):
            files = tuple(sorted(dict(FILES, **{name: value}).items()))
            with self.assertRaises(ValueError):
                overlay.encode(self.project, os.environ, self.capture._replace(files=files))

    def test_changed_worktree_and_recommitted_manifest(self):
        manifest = self.root / "manifest.json"
        manifest.write_bytes(manifest.read_bytes() + b" ")
        with self.assertRaises(ValueError):
            self.load()
        self.commit(overlay.ROOT)
        with self.assertRaises(ValueError):
            self.load()

    def test_stale_debug_dependency(self):
        path = self.project / "features/home/tandoor.xdl"
        path.write_bytes(b"revised")
        self.commit(path)
        path.unlink()
        with self.assertRaises(ValueError):
            self.load()

    def test_base_survives_reviewed_configuration_upgrade_only(self):
        # The new verifier runs against the prior revision, whose own
        # canonical manifest is still valid for the prior Gradle scripts.
        with patch.object(overlay.model, "CONFIG_SHA256", "f" * 64):
            self.assertEqual(overlay.load(self.project, os.environ, FIXTURE, base=True), self.capture)
            with self.assertRaises(ValueError):
                self.load()
            with self.assertRaises(ValueError):
                overlay.encode(self.project, os.environ, self.capture)
        with patch.object(overlay, "ENGINE_SHA", "0" * 40), self.assertRaises(ValueError):
            overlay.load(self.project, os.environ, FIXTURE, base=True)

    def test_upgrade_requires_matching_committed_job_pin_and_fresh_import(self):
        path = self.project / ".github/workflows/ci.yml"
        path.parent.mkdir(parents=True)
        prefix = "jobs:\n  startup-perf:\n    env:\n"
        pin = f"      ENGINE_SHA: {overlay.ENGINE_SHA}\n"
        fresh = Mock(return_value=self.capture)
        with patch.object(overlay, "ENGINE_SHA", "b" * 40):
            for text in (prefix + pin.replace("ENGINE_SHA", "ENGINE_OTHER"), prefix + pin * 2,
                         prefix + pin + pin.replace("ENGINE_SHA", "'ENGINE_SHA'"),
                         prefix + pin[:-3], prefix.replace("startup-perf", "other") + pin,
                         prefix + "      ENGINE_SHA: " + "c" * 40 + "\n"):
                path.write_text(text)
                self.commit(path)
                path.write_text(prefix + pin)
                with self.assertRaises(ValueError):
                    overlay.load(self.project, os.environ, FIXTURE, base=True, reimport=fresh)
            self.commit(path)
            with self.assertRaises(ValueError):
                overlay.load(self.project, os.environ, FIXTURE, base=True)
            with self.assertRaises(ValueError):
                overlay.load(self.project, os.environ, FIXTURE, reimport=fresh)
            fresh.assert_not_called()
            self.assertEqual(overlay.load(self.project, os.environ, FIXTURE, base=True, reimport=fresh),
                             self.capture)
            fresh.assert_called_once_with()
            manifest = self.root / "manifest.json"
            manifest.write_bytes(manifest.read_bytes() + b" ")
            self.commit(manifest)
            with self.assertRaises(ValueError):
                overlay.load(self.project, os.environ, FIXTURE, base=True, reimport=fresh)
            fresh.assert_called_once_with()

    def test_stale_configuration(self):
        (self.project / "settings.gradle.kts").write_text("// changed")
        self.commit("settings.gradle.kts")
        with self.assertRaises(ValueError):
            self.load()
        with self.assertRaises(ValueError):
            overlay.load(self.project, os.environ, FIXTURE, base=True)
        # Updating the reviewed constant alone cannot authorize a stale manifest.
        updated = overlay.model.configuration(self.project, os.environ, "HEAD")
        with patch.object(overlay.model, "CONFIG_SHA256", updated), self.assertRaises(ValueError):
            self.load()

    def test_unexpected_data_or_redirects(self):
        path = self.root / "androidApp/tandoor.xdl.snapshot"
        extra = path.with_name("extra")
        extra.touch()
        with self.assertRaises(ValueError):
            self.load()
        extra.unlink()
        path.chmod(0o755)
        with self.assertRaises(ValueError):
            self.load()
        path.chmod(0o644)
        outside = self.project / "outside"
        outside.hardlink_to(path)
        with self.assertRaises(ValueError):
            self.load()
        path.unlink()
        path.symlink_to(outside)
        with self.assertRaises(ValueError):
            self.load()
        self.commit(overlay.ROOT)
        with self.assertRaises(ValueError):
            self.load()
