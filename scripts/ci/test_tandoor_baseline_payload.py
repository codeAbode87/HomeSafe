"""Offline profile APK fixtures with DEX class_defs and four native ABIs."""
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

if __package__:
    from . import tandoor_baseline_payload as payload
    from .test_tandoor_preview import make_dex
else:
    import tandoor_baseline_payload as payload
    from test_tandoor_preview import make_dex

PACKAGE = "com.meticulouscreations.homesafe."
MAIN = PACKAGE + "MainActivity"
WEATHER = PACKAGE + "weather.ui.WeatherAppKt"
GENERATOR = PACKAGE + "baselineprofile.BaselineProfileGenerator"
INNER = MAIN + "$Companion"
LIBS = [(f"lib/{abi}/libcamera.so", abi.encode()) for abi in ("arm64-v8a", "armeabi-v7a", "x86", "x86_64")]


def write(path, entries):
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as archive:
        for name, data in entries:
            archive.writestr(name, data)


class PayloadTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.apks = {"apk": root / "private-path.apk", "testApk": root / "test.apk"}
        write(self.apks["apk"], [("classes.dex", make_dex([MAIN, INNER])),
                                 ("classes2.dex", make_dex([WEATHER, "androidx.Dependency"])), *LIBS])
        write(self.apks["testApk"], [("classes.dex", make_dex([GENERATOR, "androidx.Runner"]))])

    def blocked(self, stage="app"):
        with self.assertRaises(ValueError) as error:
            payload.check(self.apks)
        self.assertEqual(str(error.exception), f"Invalid profile payload ({stage})")

    def test_each_apk_has_its_own_part(self):
        self.assertEqual(payload.check(self.apks), {"app_classes": 3, "producer_classes": 1, "native_libraries": 4})
        write(self.apks["testApk"], [("classes.dex", make_dex([GENERATOR, MAIN]))])
        self.blocked("producer")
        write(self.apks["apk"], [("classes.dex", make_dex([MAIN, WEATHER, GENERATOR])), *LIBS])
        self.blocked()

    def test_required_definitions_not_just_references(self):
        for key, classes, stage in (("testApk", [GENERATOR, "other.Runner"], "producer"),
                                    ("apk", [MAIN, WEATHER], "app"), ("apk", [WEATHER, MAIN], "app")):
            with self.subTest(missing=classes[0]):
                dex = bytearray(make_dex(classes))
                # Retain both type descriptors, but define only classes[1].
                offset = struct.unpack_from("<I", dex, 100)[0]
                struct.pack_into("<II", dex, 96, 1, offset + 32 * sorted(classes).index(classes[1]))
                original = self.apks[key].read_bytes()
                write(self.apks[key], [("classes.dex", dex), *(LIBS if key == "apk" else [])])
                self.blocked(stage)
                self.apks[key].write_bytes(original)

    def test_invalid_dex_entries(self):
        valid = make_dex([MAIN, WEATHER, INNER])
        for entries in ([], [("classes.dex", b"private raw error")],
                        [("classes.dex", make_dex([MAIN, MAIN, WEATHER, INNER]))],
                        [("classes.dex", valid), ("classes2.dex", make_dex([MAIN]))],
                        [("classes.dex", valid), ("classes3.dex", make_dex(["other.Dependency"]))],
                        [("classes.dex", valid), ("classes1.dex", valid)]):
            with self.subTest(names=[entry[0] for entry in entries]):
                write(self.apks["apk"], entries + LIBS)
                self.blocked()

    def test_duplicate_and_unsafe_entries(self):
        valid = [("classes.dex", make_dex([MAIN, WEATHER, INNER])), *LIBS]
        with self.assertWarns(UserWarning):
            write(self.apks["apk"], valid + [valid[0]])
        self.blocked()
        link = ZipInfo("assets/private")
        link.external_attr = 0o120777 << 16
        for name in (link, "/absolute", "../private", "assets//name", "assets/./name", "a\\b", "C:/private"):
            write(self.apks["apk"], valid + [(name, b"private")])
            self.blocked()

    def test_limits_before_parsing_and_symlink(self):
        for limit in ("MAX_DEX_BYTES", "MAX_TOTAL_DEX_BYTES", "MAX_BYTES"):
            with patch.object(payload, limit, 1), patch.object(payload, "parse_dex_bytes") as parse:
                self.blocked()
                parse.assert_not_called()
        self.apks["apk"].unlink()
        self.apks["apk"].symlink_to(self.apks["testApk"])
        self.blocked()

    def test_missing_unknown_empty_or_too_many_libraries(self):
        dex = ("classes.dex", make_dex([MAIN, WEATHER, INNER]))
        for libs in (LIBS[:-1], LIBS + [("lib/other/libx.so", b"elf")], [(LIBS[0][0], b""), *LIBS[1:]],
                     LIBS + [(f"lib/x86/extra{i}.so", b"elf") for i in range(1021)]):
            write(self.apks["apk"], [dex, *libs])
            self.blocked("native libraries")

    def test_invalid_archive_and_missing_path_are_redacted(self):
        self.apks["apk"].write_bytes(b"not a ZIP")
        self.blocked()
        del self.apks["apk"]
        self.blocked("pair")
