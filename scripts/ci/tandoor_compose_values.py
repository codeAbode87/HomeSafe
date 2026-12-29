"""Encode HomeSafe's string and plural XML for independent commonMain CVR checks."""

from base64 import b64encode
import re
from xml.etree import ElementTree as ET


class _ValuesTree(ET.TreeBuilder):
    def doctype(self, name, pubid, system):
        # Reject before processing an internal subset or any entity declarations.
        raise ValueError

    def pi(self, target, text=None):
        raise ValueError

    def start_ns(self, prefix, uri):
        raise ValueError


def _text(node):
    if len(node):
        raise ValueError
    text = node.text or ""
    if "\\" in text:
        def unescape(match):
            token = match[1]
            if token.startswith("u"):
                return chr(int(token[1:], 16))
            return {"n": "\n", "t": "\t", "\\": "\\"}[token]

        # Compose's Unicode escapes denote UTF-16 units, including surrogate
        # pairs. Leave other literal backslashes alone and never unescape twice.
        text = re.sub(r"\\(u[0-9A-Fa-f]{4}|u|[nt\\])", unescape, text)
        text = text.encode("utf-16le", "surrogatepass").decode("utf-16le")
    return b64encode(text.encode()).decode("ascii")


def _content(node):
    if node.tag == "string":
        return _text(node)
    if node.tag != "plurals" or (node.text or "").strip():
        raise ValueError
    items = {}
    for item in node:
        if item.tag != "item" or item.attrib.keys() != {"quantity"} or (item.tail or "").strip():
            raise ValueError
        if not item.attrib["quantity"].isascii():
            raise ValueError
        quantity = item.attrib["quantity"].upper()
        if quantity not in {"ZERO", "ONE", "TWO", "FEW", "MANY", "OTHER"} or quantity in items:
            raise ValueError
        items[quantity] = _text(item)
    if "OTHER" not in items:
        raise ValueError
    return ",".join(f"{key}:{value}" for key, value in items.items())


def encode(data: bytes) -> bytes:
    """Return a version 0 Compose values file, or fail without exposing source text."""
    try:
        if not isinstance(data, bytes) or not 0 < len(data) <= 4 * 1024 * 1024 or b"\x00" in data:
            raise ValueError
        xml = data.decode("utf-8-sig")
        if xml.startswith("<?xml") and not re.match(
                r"""<\?xml\s+version=["']1\.0["'](?:\s+encoding=["']utf-8["'])?\s*\?>""", xml, re.I):
            raise ValueError
        root = ET.fromstring(xml, parser=ET.XMLParser(target=_ValuesTree()))
        if root.tag != "resources" or root.attrib or (root.text or "").strip() or not len(root):
            raise ValueError
        records = []
        seen = set()
        for node in root:
            if node.attrib.keys() != {"name"} or (node.tail or "").strip():
                raise ValueError
            key = node.attrib["name"]
            if not re.fullmatch("[A-Za-z0-9_-]+", key) or not key.strip("_-"):
                raise ValueError
            # Distinct XML names can map to the same Kotlin accessor.
            name = ("_" if key[0].isdigit() else "") + key.replace("-", "_")
            identity = (node.tag, name)
            if identity in seen:
                raise ValueError
            seen.add(identity)
            records.append(f"{node.tag}|{key}|{_content(node)}\n")
        # Include the separators in the sort key (a_b sorts before a|).
        return ("version:0\n" + "".join(sorted(records))).encode("ascii")
    except (ValueError, ET.ParseError):
        raise ValueError("Invalid or unsupported Compose values XML") from None
