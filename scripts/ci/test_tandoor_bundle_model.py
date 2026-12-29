"""Offline fixture tests for strict release model handoff."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_bundle_model as model


def application(field):
    return b'androidApplication {\n  signing [\n    release: {\n      ' + field + b'\n    },\n  ]\n}\n'


class BundleModel(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.source, self.target = self.work / "source", self.work / "target"
        self.lock = b"[import]\nrelease\n" + b"c" * 32 + b"\n\n[import scope]\nandroid\n"
        store = self.work / "fixture.ks"
        store.write_bytes(b"public fixture")
        self.files = {
            "tandoor.lock": self.lock,
            "tandoor.xdl": b'project { defaultVariant "release" }',
            "androidApp/tandoor.xdl": application(b'storeFile "' + bytes(store) + b'"'),
            "features/example/tandoor.xdl": b'androidLibrary {}',
            "shared/tandoor.xdl": b'kmpLibrary { resources ["../database/schemas"] }',
        }
        for root in (self.source, self.target):
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            for name, data in self.files.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            subprocess.run(["git", "add", "--force", *self.files], cwd=root, check=True)
        for name in self.files:
            (self.target / name).unlink()
        for folder in (".tandoor", ".gradle", "androidApp/build"):
            path = self.source / folder
            path.mkdir()
            (path / "state").write_bytes(b"excluded")

    def stage(self):
        return model.stage(self.source, self.target, self.lock)

    def test_transfers_only_tracked_model_and_lock(self):
        self.assertEqual(self.stage(), self.target / "tandoor.lock")
        self.assertEqual(model.inventory(self.target, clean=True), set(self.files))
        for name, data in self.files.items():
            output = self.target / name
            self.assertEqual(output.read_bytes(), data)
            self.assertEqual(output.stat().st_mode & 0o777, 0o600)
            self.assertFalse(output.samefile(self.source / name))
        self.assertFalse((self.target / "fixture.ks").exists())
        self.assertFalse(model.portable(self.target))
        with self.assertRaises(ValueError):
            self.stage()

    def test_exact_environment_binding_and_recheck_before_move(self):
        name = "androidApp/tandoor.xdl"
        data = application(b'storeFile { env "RELEASE_STORE_FILE" }')
        (self.source / name).write_bytes(data)
        self.stage()
        self.assertEqual((self.target / name).read_bytes(), data)
        self.assertTrue(model.portable(self.target))
        (self.target / name).write_bytes(data.replace(b"RELEASE_", b"OTHER_"))
        with self.assertRaises(ValueError):
            model.portable(self.target)

    def test_missing_ambiguous_or_unexpected_binding(self):
        name = "androidApp/tandoor.xdl"
        env = b'storeFile { env "RELEASE_STORE_FILE" }'
        literal = b'storeFile "' + bytes(self.work / "fixture.ks") + b'"'
        for field in (b"", env + b"\n" + env, literal + b"\n" + env, literal + b"\n" + literal,
                      env.replace(b"RELEASE_", b"DEBUG_"), env.replace(b"env", b"property"),
                      env + b" otherwise", b"// " + env, b"other" + literal, literal + b"extra"):
            with self.subTest(field=field):
                (self.source / name).write_bytes(application(field))
                with self.assertRaises(ValueError):
                    self.stage()
                self.assertFalse(model.inventory(self.target))

    def test_extra_binding_outside_application(self):
        (self.source / "features/example/tandoor.xdl").write_bytes(application(model.PORTABLE_STORE))
        with self.assertRaises(ValueError):
            self.stage()

    def test_both_bindings_require_regular_public_fixture(self):
        name = "androidApp/tandoor.xdl"
        store = self.work / "fixture.ks"
        original = store.rename(self.work / "original")
        for data in (self.files[name], application(b'storeFile { env "RELEASE_STORE_FILE" }')):
            (self.source / name).write_bytes(data)
            for link in (store.symlink_to, store.hardlink_to):
                link(original)
                with self.assertRaises(ValueError):
                    self.stage()
                store.unlink()
            with self.assertRaises(OSError):
                self.stage()

    def test_wrong_headers_gaps_pending_and_lock_drift(self):
        original = self.lock
        for lock in (original.replace(b"release", b"debug"), original.replace(b"android", b"all"),
                     original + original, original + b"\n[gaps]\nunsupported\n",
                     original.replace(b"c" * 32, b"x")):
            self.lock = lock
            (self.source / "tandoor.lock").write_bytes(lock)
            with self.assertRaises(ValueError):
                self.stage()
        self.lock = original
        with self.assertRaises(ValueError):
            self.stage()
        (self.source / "tandoor.lock").write_bytes(original)
        (self.source / ".tandoor/import-pending").touch()
        with self.assertRaises(ValueError):
            self.stage()

    def test_missing_or_untracked_models_and_wrong_variant(self):
        root = self.source / "tandoor.xdl"
        for value in (b'project { defaultVariant "debug" }', b"", b'project { defaultVariant "release" }\0'):
            root.write_bytes(value)
            with self.assertRaises(ValueError):
                self.stage()
        root.write_bytes(self.files[root.name])
        extra = self.source / "features/tandoor.xdl"
        extra.write_bytes(b"androidLibrary {}")
        with self.assertRaises(ValueError):
            self.stage()
        extra.unlink()
        (self.source / "features/example/tandoor.xdl").unlink()
        with self.assertRaises(ValueError):
            self.stage()

    def test_no_stale_target_or_redirected_directory(self):
        for name in ("build", ".gradle", ".tandoor", "local.properties", "androidApp/tandoor.xdl"):
            path = self.target / name
            path.write_bytes(b"already present")
            with self.assertRaises(ValueError):
                self.stage()
            self.assertEqual(path.read_bytes(), b"already present")
            path.unlink()
        path = self.target / "androidApp"
        path.rmdir()
        path.symlink_to(self.source / "androidApp")
        with self.assertRaises(ValueError):
            self.stage()

    def test_external_store_path_escape_and_links(self):
        path = self.source / "androidApp/tandoor.xdl"
        for store in (b"/external", b"unverified.ks", b"../../fixture.ks", b"file:/other"):
            path.write_bytes(b'androidApplication { storeFile "' + store + b'" }')
            with self.assertRaises(ValueError):
                self.stage()
        path.unlink()
        for link in (path.symlink_to, path.hardlink_to):
            link(self.source / "tandoor.xdl")
            with self.assertRaises(ValueError):
                self.stage()
            path.unlink()

    def test_readback_detects_corruption_and_removes_partial_files(self):
        read = model.read

        def changed(root, name):
            return read(root, name) + (b"drift" if root == self.target else b"")

        with patch.object(model, "read", side_effect=changed), self.assertRaises(ValueError):
            self.stage()
        self.assertFalse(model.inventory(self.target))
        with patch.object(model.os, "fchmod", side_effect=[None, KeyboardInterrupt]), self.assertRaises(KeyboardInterrupt):
            self.stage()
        self.assertFalse(model.inventory(self.target))
