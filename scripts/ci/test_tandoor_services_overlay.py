import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.ci import tandoor_services_overlay as services


APP = "androidApp/tandoor.xdl"
LOCK = "tandoor.lock"
FEATURE = b"  googleServices {}\n"


class ServicesOverlayTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name) / "base"
        self.imported = Path(tmp.name) / "imported"
        for root, enabled in ((self.base, False), (self.imported, True)):
            (root / "androidApp").mkdir(parents=True)
            (root / "shared").mkdir()
            (root / "tandoor.xdl").write_bytes(b"project {}\n")
            (root / "shared/tandoor.xdl").write_bytes(b"library {}\n")
            (root / APP).write_bytes(b"androidApplication {\n  compose {}\n"
                                     + (FEATURE if enabled else b"") + b"  dependencies {}\n}\n")
            (root / LOCK).write_bytes(
                b"[import]\ndebug\n" + (b"a" if enabled else b"1") * 32
                + b"\n\n[import scope]\nandroid\n\n[jvmApplication :fake-frigate]\n"
                + (b"b" if enabled else b"2") * 32 + b"\n\n[made for]\n123\n"
            )

    def overlay(self):
        return json.loads(json.dumps(services.derive(self.base, self.imported)))

    def snapshot(self):
        return {p: p.read_bytes() for p in self.base.rglob("*") if p.is_file()}

    def test_round_trip_and_replay_rejected(self):
        overlay = self.overlay()
        self.assertEqual(overlay["line"], 2)
        self.assertEqual(overlay["import_stamp"], "a" * 32)
        self.assertEqual(overlay["jvm_stamp"], "b" * 32)
        services.apply(self.base, overlay)
        for path, data in self.snapshot().items():
            self.assertEqual(data, (self.imported / path.relative_to(self.base)).read_bytes())
        with self.assertRaises(ValueError):
            services.apply(self.base, overlay)

    def test_reject_unrelated_changes(self):
        for name in ("shared/tandoor.xdl", "extra.xdl", "tandoor.xdl", APP, LOCK):
            path = self.imported / name
            original = path.read_bytes() if path.exists() else None
            with self.subTest(name=name):
                path.write_bytes((original or b"") + b"\n")
                with self.assertRaises(ValueError):
                    self.overlay()
                path.unlink()
                if original is not None:
                    with self.assertRaises(ValueError):
                        self.overlay()
                    path.write_bytes(original)

    def test_noncanonical_or_ambiguous_delta(self):
        for name, old, new in (
            (APP, FEATURE, FEATURE * 2),
            (APP, FEATURE, b"  googleServices { extra }\n"),
            (APP, FEATURE, b""),
            (LOCK, b"debug", b"release"),
            (LOCK, b"[import]", b"[import]\n[import]"),
            (LOCK, b"a" * 32, b"1" * 32),
            (LOCK, b"b" * 32, b"X" * 32),
            (LOCK, b"123", b"456"),
        ):
            with self.subTest(name=name, replacement=new):
                path = self.imported / name
                original = path.read_bytes()
                path.write_bytes(original.replace(old, new))
                with self.assertRaises(ValueError):
                    self.overlay()
                path.write_bytes(original)

    def test_validate_before_writing(self):
        overlay = self.overlay()
        original = self.snapshot()
        for diff in ({"line": True}, {"line": -1}, {"line": 1}, {"version": True},
                     {"jvm_stamp": "f" * 32}, {"import_stamp": "x\n"}, {"extra": "ignored"},
                     {"imported_sha256": "0" * 64}, {"base_sha256": "0" * 64}):
            with self.subTest(diff=diff), self.assertRaises(ValueError):
                services.apply(self.base, {**overlay, **diff})
            self.assertEqual(self.snapshot(), original)
        (self.base / "shared/tandoor.xdl").write_bytes(b"changed")
        stale = self.snapshot()
        with self.assertRaises(ValueError):
            services.apply(self.base, overlay)
        self.assertEqual(self.snapshot(), stale)

    def test_no_source_or_link_writes(self):
        overlay = self.overlay()
        with patch.object(services, "ROOT", self.base.resolve()), self.assertRaises(ValueError):
            services.apply(self.base, overlay)
        target = self.base / LOCK
        saved = self.base / "saved"
        target.rename(saved)
        for link in (os.link, os.symlink):
            link(saved, target)
            with self.assertRaises(ValueError):
                services.apply(self.base, overlay)
            target.unlink()
        saved.rename(target)
        (self.base / "androidApp").rename(self.base / "saved")
        (self.base / "androidApp").symlink_to(self.base / "saved")
        with self.assertRaises(ValueError):
            services.apply(self.base, overlay)

    def test_failure_replacing_lock_restores_app(self):
        replace = os.replace

        def fail_lock(src, dest):
            if dest == self.base / LOCK:
                raise OSError("forced failure")
            replace(src, dest)

        original = self.snapshot()
        with patch.object(os, "replace", fail_lock), self.assertRaises(OSError):
            services.apply(self.base, self.overlay())
        self.assertEqual(self.snapshot(), original)
