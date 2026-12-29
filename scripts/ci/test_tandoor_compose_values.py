"""Independent CVR byte checks. No Android build or installed APK required."""
from base64 import b64encode
from pathlib import Path
import unittest

if __package__:
    from .tandoor_compose_values import encode
else:
    from tandoor_compose_values import encode


class ComposeValues(unittest.TestCase):
    def test_complete_records_sorted_and_plural_items_keep_order(self):
        data = b"""<?xml version="1.0" encoding="utf-8"?>
        <resources>
          <string name="book">Book</string>
          <string name="book_more">More</string>
          <plurals name="count">
            <item quantity="other">Many</item>
            <item quantity="one">One</item>
          </plurals>
        </resources>"""
        self.assertEqual(encode(data), b"version:0\nplurals|count|OTHER:TWFueQ==,ONE:T25l\n"
                         b"string|book_more|TW9yZQ==\nstring|book|Qm9vaw==\n")

    def test_text_content_escapes_and_utf16_pairs(self):
        data = r"""<resources>
          <!-- Ignored -->
          <string name="hello"> é&amp;<![CDATA[<>]]>\n\t\uD83D\ude00\\n\u005cn\r</string>
          <string name="empty"/>
        </resources>"""
        content = b64encode(" é&<>\n\t😀\\n\\n\\r".encode())
        self.assertEqual(encode(data.encode()), b"version:0\nstring|empty|\nstring|hello|" + content + b"\n")

    def reject(self, xml):
        with self.assertRaisesRegex(ValueError, "^Invalid or unsupported Compose values XML$"):
            encode(xml)

    def test_refuses_unsupported_and_ambiguous_records(self):
        for fragment in (
                "", "private", '<string name="a">a</string>tail', '<string name="x"><b>text</b></string>',
                '<string name="a" translatable="false">x</string>', "<string/>", '<string name="bad|key"/>',
                '<string-array name="list"><item>one</item></string-array>',
                '<string name="x"/><string name="x"/>', '<string name="x-y"/><string name="x_y"/>',
                '<string name="1a"/><string name="_1a"/>', r'<string name="x">\u12G4</string>',
                r'<string name="x">\ud800</string>', r'<string name="x">\udc00</string>',
                '<plurals name="a"><item quantity="one"/></plurals>',
                '<plurals name="a"><item quantity="other"/><item quantity="OTHER"/></plurals>',
                '<plurals name="a"><item quantity="each"/><item quantity="other"/></plurals>',
                '<plurals name="a"><item quantity="other"><b>text</b></item></plurals>'):
            with self.subTest(fragment=fragment):
                self.reject(f"<resources>{fragment}</resources>".encode())

    def test_no_dtd_entities_processing_instructions_or_non_utf8(self):
        content = b'<resources><string name="x">private</string></resources>'
        for prefix in (b'<!DOCTYPE resources SYSTEM "file:///private">',
                       b'<!DOCTYPE resources [<!ENTITY secret SYSTEM "file:///private">]>',
                       b'<!DOCTYPE resources [<!ENTITY secret "private">]>',
                       b'<?instruction private?>', b'<?xml version="1.0" encoding="latin-1"?>'):
            self.reject(prefix + content)
        self.reject(content.decode().encode("utf-16"))
        self.reject(content.replace(b"private", b"\xff"))
        self.reject(content.replace(b"<resources>", b'<resources xmlns:r="urn:private">'))

    def test_checked_in_values_encode(self):
        root = Path(__file__).resolve().parents[2] / "resources/src/commonMain/composeResources"
        files = list(root.glob("values*/*.xml"))
        self.assertTrue(files)
        for path in files:
            self.assertTrue(encode(path.read_bytes()).startswith(b"version:0\n"))
