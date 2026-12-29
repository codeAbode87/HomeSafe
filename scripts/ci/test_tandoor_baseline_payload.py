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
PRIVATE = PACKAGE + "PrivateFixture"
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
        self.grad = {"apk": root / "grad.apk", "testApk": root / "grad-test.apk"}
        self.native = {"apk": root / "private-path.apk", "testApk": root / "native-test.apk"}
        write(self.grad["apk"], [("classes.dex", make_dex([MAIN, INNER, MAIN + "$$ExternalSyntheticLambda0"])),
                                 ("classes2.dex", make_dex([WEATHER, "androidx.Dependency"])), *LIBS])
        write(self.native["apk"], [("classes.dex", make_dex([WEATHER, MAIN, INNER,
                                                             MAIN + "$$ExternalSyntheticLambda3"])), *LIBS])
        for pair in (self.grad, self.native):
            write(pair["testApk"], [("classes.dex", make_dex([GENERATOR, "androidx.Runner"]))])

    def blocked(self, stage="app"):
        with self.assertRaises(ValueError) as error:
            payload.compare(self.grad, self.native)
        self.assertEqual(str(error.exception), f"Invalid or mismatched profile payload ({stage})")

    def test_owned_classes_match_despite_dex_placement_and_synthetic_numbers(self):
        self.assertEqual(payload.compare(self.grad, self.native),
                         {"app_classes": 3, "producer_classes": 1, "native_libraries": 4})

    def test_owned_inventory_is_exact_per_apk(self):
        for classes in ([MAIN, WEATHER], [MAIN, WEATHER, INNER, PRIVATE]):
            write(self.native["apk"], [("classes.dex", make_dex(classes)), *LIBS])
            self.blocked()
        write(self.native["apk"], [("classes.dex", make_dex([MAIN, WEATHER, INNER])), *LIBS])
        write(self.native["testApk"], [("classes.dex", make_dex([GENERATOR, PRIVATE]))])
        self.blocked("producer")

    def test_required_definitions_not_just_references_even_when_both_match(self):
        for key, classes, stage in (("testApk", [GENERATOR, "other.Runner"], "producer"),
                                    ("apk", [MAIN, WEATHER], "app"), ("apk", [WEATHER, MAIN], "app")):
            with self.subTest(missing=classes[0]):
                dex = bytearray(make_dex(classes))
                # Retain both type descriptors, but define only classes[1].
                offset = struct.unpack_from("<I", dex, 100)[0]
                struct.pack_into("<II", dex, 96, 1, offset + 32 * sorted(classes).index(classes[1]))
                for pair in (self.grad, self.native):
                    write(pair[key], [("classes.dex", dex), *(LIBS if key == "apk" else [])])
                self.blocked(stage)

    def test_invalid_dex_entries(self):
        valid = make_dex([MAIN, WEATHER, INNER])
        for entries in ([], [("classes.dex", b"private raw error")],
                        [("classes.dex", make_dex([MAIN, MAIN, WEATHER, INNER]))],
                        [("classes.dex", valid), ("classes2.dex", make_dex([MAIN]))],
                        [("classes.dex", valid), ("classes3.dex", make_dex(["other.Dependency"]))],
                        [("classes.dex", valid), ("classes1.dex", valid)]):
            with self.subTest(names=[entry[0] for entry in entries]):
                write(self.native["apk"], entries + LIBS)
                self.blocked()

    def test_duplicate_and_unsafe_entries(self):
        valid = [("classes.dex", make_dex([MAIN, WEATHER, INNER])), *LIBS]
        with self.assertWarns(UserWarning):
            write(self.native["apk"], valid + [valid[0]])
        self.blocked()
        link = ZipInfo("assets/private")
        link.external_attr = 0o120777 << 16
        for name in (link, "/absolute", "../private", "assets//name", "assets/./name", "a\\b", "C:/private"):
            write(self.native["apk"], valid + [(name, b"private")])
            self.blocked()

    def test_limits_before_parsing_and_symlink(self):
        for limit in ("MAX_DEX_BYTES", "MAX_TOTAL_DEX_BYTES", "MAX_BYTES"):
            with patch.object(payload, limit, 1), patch.object(payload, "parse_dex_bytes") as parse:
                self.blocked()
                parse.assert_not_called()
        self.native["apk"].unlink()
        self.native["apk"].symlink_to(self.grad["apk"])
        self.blocked()

    def test_missing_or_changed_libraries(self):
        for libs in (LIBS[:-1], [*LIBS[:-1], (LIBS[-1][0], b"modified")]):
            write(self.native["apk"], [("classes.dex", make_dex([MAIN, WEATHER, INNER])), *libs])
            self.blocked("native libraries")

    def test_invalid_archive_and_missing_path_are_redacted(self):
        self.native["apk"].write_bytes(b"not a ZIP")
        self.blocked()
        del self.native["apk"]
        self.blocked("pair")
