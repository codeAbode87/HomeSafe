"""Exercise compiled string table parity without the full app or real APKs."""
import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from scripts.ci import tandoor_string_link as link


def fixture():
    """A small inventory independent of whether a future app edit is supported."""
    files = {}
    inventory = {}
    for path in link.PATHS:
        root = ET.Element("resources")
        locale = Path(path).parent.name
        if path.startswith((link.MAIN, link.DEBUG)) and locale == "values":
            node = ET.SubElement(root, "string", name="app_name", translatable="false")
            node.text = "HomeSafe Debug" if path.startswith(link.DEBUG) else "HomeSafe"
        if not path.startswith(link.DEBUG):
            for name, text in link.SHADOWED[locale].items():
                ET.SubElement(root, "string", name=name).text = text if path.startswith(link.SHARED) else "Override"
        if path.startswith(link.SHARED):
            ET.SubElement(root, "string", name="example").text = "Hola" if locale == "values-es" else "Hello"
            node = ET.SubElement(root, "plurals", name="items")
            for quantity in ("one", "other"):
                ET.SubElement(node, "item", quantity=quantity).text = quantity
        files[path] = ET.tostring(root, encoding="utf-8")
        names = sorted(f"{node.tag}/{node.get('name')}" for node in root)
        inventory[path] = hashlib.sha256("\n".join(names).encode()).hexdigest()
    return files, inventory


SHARED = f"{link.SHARED}/values/strings.xml"
SPANISH = f"{link.SHARED}/values-es/strings.xml"
MAIN = f"{link.MAIN}/values/strings.xml"
DEBUG = f"{link.DEBUG}/values/strings.xml"


class StringSources(unittest.TestCase):
    def setUp(self):
        self.files, inventory = fixture()
        self.enterContext(patch.object(link, "INVENTORY", inventory))

    def test_exact_inputs_and_shadowed_overrides(self):
        names = link.validate(self.files)
        self.assertEqual(len(names), 9)
        self.assertIn("plurals/items", names)
        for path in link.PATHS:
            with self.assertRaises(ValueError):
                link.validate({key: val for key, val in self.files.items() if key != path})
        with self.assertRaises(ValueError):
            link.validate({**self.files, "../private": b"private"})
        for path in (SHARED, SPANISH, MAIN):
            root = ET.fromstring(self.files[path])
            root[0].text = "Invisible edit"
            with self.assertRaises(ValueError):
                link.validate({**self.files, path: ET.tostring(root)})

    def test_duplicates_bad_shapes_aliases_and_missing_resources(self):
        original = self.files[SHARED]
        for old, new in (
            (b"Hello", b"@string/app_name"), (b"Hello", b"?attr/hidden"),
            (b"Hello", b"<b>Styled</b>"), (b"Hello", b""),
            (b'name="example"', b'name="other"'), (b'name="example"', b'name="example" formatted="false"'),
            (b'quantity="one"', b'quantity="other"'), (b'quantity="one"', b'quantity="few"'),
            (b"</resources>", b'<string name="example">Extra</string></resources>'),
            (b"<resources>", b'<!DOCTYPE resources [<!ENTITY e "private">]><resources>'),
        ):
            self.assertIn(old, original)
            with self.subTest(new=new), self.assertRaises(ValueError):
                link.validate({**self.files, SHARED: original.replace(old, new)})

    def test_missing_or_duplicate_dump_rows(self):
        dump = f"""Binary APK
Package name={link.PACKAGE} id=7f
  type string id=01 entryCount=1
    resource 0x7f010001 string/test
      () "Hello"
"""
        row = link._table(dump, {"string/test"})
        self.assertEqual(row, link._table(dump.replace("7f010001", "7f010002"), {"string/test"}))
        for invalid in (dump.replace(link.PACKAGE, "wrong"), dump.replace("string/test", "string/alias"),
                        dump + '    resource 0x7f010002 string/test\n      () "Hello"\n',
                        dump + '    resource 0x7f010001 string/alias\n      () "Hello"\n'):
            with self.assertRaises(ValueError):
                link._table(invalid, {"string/test"})

    def test_linked_debug_overlay_locales_and_plurals(self):
        sdk = Path(os.environ.get("ANDROID_HOME", ""))
        if not (sdk.is_absolute() and (sdk / "build-tools/36.0.0/aapt2").is_file()
                and (sdk / "platforms/android-37.0/android.jar").is_file()):
            self.skipTest("Android 37.0 SDK with build tools 36.0.0 required")
        root = Path(self.enterContext(TemporaryDirectory()))
        apk = root / "linked.apk"
        link._link(root, self.files)
        self.assertEqual(link.verify(apk, self.files), 9)
        for path, old in ((DEBUG, b"HomeSafe Debug"), (MAIN, b"Override"), (SPANISH, b"Hola"),
                          (SHARED, b"Hello"), (SHARED, b">one<"), (SPANISH, b">other<")):
            new = old.replace(b"<", b" changed<") if b"<" in old else b"Changed"
            changed = {**self.files, path: self.files[path].replace(old, new)}
            self.assertNotEqual(changed, self.files)
            link.validate(changed)
            with self.subTest(path=path, old=old), self.assertRaisesRegex(
                    ValueError, "^Invalid or mismatched Android string payload$"):
                link.verify(apk, changed)
