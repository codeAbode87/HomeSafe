"""Test resource mapping and independent icon linking without an app build."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import warnings
from zipfile import ZipFile

from scripts.ci import tandoor_icon_link as link


DUMP = f"""Binary APK
Package name={link.PACKAGE} id=7f
  type drawable id=08 entryCount=2
    resource 0x7f080000 drawable/$item__0
      () (file) res/drawable/$item__0.xml type=XML
    resource 0x7f080001 drawable/item
      () (file) res/drawable/item.xml type=XML
  type mipmap id=0d entryCount=1
    resource 0x7f0d0000 mipmap/logo
      (anydpi) (file) res/mipmap-anydpi-v21/logo.xml type=XML
"""
SOURCES = {"drawable/item": "item", "mipmap/logo": "logo"}


class IconTable(unittest.TestCase):
    def test_ids_include_inlines_and_sdk_qualifiers(self):
        self.assertEqual(link._table(DUMP, SOURCES), {
            "drawable/$item__0": ("0x7f080000", "res/drawable/$item__0.xml"),
            "drawable/item": ("0x7f080001", "res/drawable/item.xml"),
            "mipmap/logo": ("0x7f0d0000", "res/mipmap-anydpi-v21/logo.xml"),
        })

    def test_rejects_ambiguous_or_redirected_mappings(self):
        for old, new in ((link.PACKAGE, link.PACKAGE + ".other"), ("0x7f080001", "0x7f080000"),
                         ("mipmap/logo", "mipmap/missing"), ("anydpi-v21", "anydpi"),
                         ("(anydpi)", "(hdpi)"), ("$item__0.xml", "item.xml"),
                         ("item.xml", "other.xml"), ("type=XML", "type=XML\n      (night) alias")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                link._table(DUMP.replace(old, new), SOURCES)

    def test_invalid_sources_fail_before_launch(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, ANDROID_HOME=temp):
            apk = Path(temp) / "app.apk"
            apk.write_bytes(b"fixture")
            with patch.object(subprocess, "run") as run:
                for path in ("../private.xml", "drawable/../x.xml", "drawable-xhdpi/x.xml", "/mipmap-anydpi/x.xml"):
                    with self.assertRaisesRegex(ValueError, "^Invalid or mismatched Android icon payload$"):
                        link.verify(apk, {path: b"private"})
                run.assert_not_called()


class IconSDK(unittest.TestCase):
    def setUp(self):
        sdk = Path(os.environ.get("ANDROID_HOME", ""))
        aapt = sdk / "build-tools/36.0.0/aapt2"
        android = sdk / "platforms/android-37.0/android.jar"
        if not sdk.is_absolute() or not aapt.is_file() or not android.is_file():
            self.skipTest("Android SDK 37.0 and build tools 36.0.0 required")
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.apk = root / "original.apk"
        self.files = {
            "drawable/item.xml": b"""<vector xmlns:android="http://schemas.android.com/apk/res/android"
                xmlns:aapt="http://schemas.android.com/aapt"
                android:width="24dp" android:height="24dp" android:viewportWidth="24" android:viewportHeight="24">
                <path android:pathData="M0,0h24v24h-24z">
                    <aapt:attr name="android:fillColor">
                        <gradient android:startColor="#ff0000" android:endColor="#0000ff"/>
                    </aapt:attr>
                </path>
            </vector>""",
            "mipmap-anydpi/logo.xml": b"""<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">
                <background android:drawable="@drawable/item"/>
                <foreground android:drawable="@drawable/item"/>
            </adaptive-icon>""",
        }
        for name, data in self.files.items():
            path = root / "res" / name
            path.parent.mkdir(parents=True)
            path.write_bytes(data)
        # Additional unrelated resources shift IDs from the standalone link.
        (root / "res/drawable/before.xml").write_bytes(b"<shape/>")
        (root / "res/values").mkdir()
        (root / "res/values/extra.xml").write_bytes(b'<resources><color name="other">#123456</color></resources>')
        (root / "AndroidManifest.xml").write_text(f'<manifest package="{link.PACKAGE}"/>')
        for args in (["compile", "--dir", "res", "-o", "assets.zip"],
                     ["link", "--manifest", "AndroidManifest.xml", "--min-sdk-version", "33",
                      "--target-sdk-version", "37", "-I", android, "-o", self.apk, "assets.zip"]):
            subprocess.run([aapt, *args], cwd=root, env={"HOME": str(root), "TMPDIR": str(root)},
                           check=True, timeout=60, capture_output=True)

    def test_uses_packaged_ids_and_compares_inline_bytes(self):
        self.assertEqual(link.verify(self.apk, self.files), 3)
        self.files["drawable/item.xml"] = self.files["drawable/item.xml"].replace(b"ff0000", b"00ff00")
        with self.assertRaises(ValueError):
            link.verify(self.apk, self.files)

    def test_rejects_duplicate_and_changed_packaged_xml(self):
        for duplicate in (False, True):
            changed = self.apk.with_name("modified.apk")
            target = "res/mipmap-anydpi-v21/logo.xml"
            with ZipFile(self.apk) as original, ZipFile(changed, "w") as result:
                for name in original.namelist():
                    if name != target or duplicate:
                        result.writestr(name, original.read(name))
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", UserWarning)
                    result.writestr(target, original.read(target) if duplicate else b"wrong")
            with self.subTest(duplicate=duplicate), self.assertRaises(ValueError):
                link.verify(changed, self.files)
