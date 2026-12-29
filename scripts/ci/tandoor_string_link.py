"""Independently relink HomeSafe's debug strings and compare packaged values."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile
from xml.etree import ElementTree as ET
from zipfile import ZipFile


PACKAGE = "com.meticulouscreations.homesafe.debug"
SHARED = "shared/src/androidMain/res"
MAIN = "androidApp/src/main/res"
DEBUG = "androidApp/src/debug/res"
PATHS = frozenset(f"{base}/{folder}/strings.xml" for base in (SHARED, MAIN, DEBUG)
                  for folder in ("values", "values-es") if base != DEBUG or folder == "values")

# This route covers value edits only. Pin each reviewed inventory so that
# added or removed names cannot silently fall outside the APK comparison.
INVENTORY = {
    f"{SHARED}/values/strings.xml": "486b97a06d03c3e515bafdd7d641ae74de25419baa488e112e38d3f1b6dc4993",
    f"{SHARED}/values-es/strings.xml": "753c039e0414bb68dee061fe4cfffe8fb55c42bd36e45cc83c98293657f4f95c",
    f"{MAIN}/values/strings.xml": "c4649e3e8d42c3e0559f3dd3c52bdabfd1467e3829c02c8f0af57fde3b493b09",
    f"{MAIN}/values-es/strings.xml": "ccd37623696a30750644370fce9d3b180110457b1a4d2b9fdd674e3894d13349",
    f"{DEBUG}/values/strings.xml": "f6bd7788613c087d3bcc6d41b0b35aab07cd9ea26243b7208e28eac25dd5ffb8",
}
# These library strings are shadowed by the app. APK evidence alone cannot verify them.
SHADOWED = {
    "values": {
        "shortcut_atlas": 'Atlas',
        "shortcut_charging": 'Charging',
        "shortcut_finance": 'Finance',
        "shortcut_fitness": 'Fitness',
        "shortcut_packages": 'Packages',
        "shortcut_weather": 'Weather',
    },
    "values-es": {
        "shortcut_atlas": 'Atlas',
        "shortcut_charging": 'Carga',
        "shortcut_finance": 'Finanzas',
        "shortcut_fitness": 'Fitness',
        "shortcut_packages": 'Paquetes',
        "shortcut_weather": 'Clima',
    },
}


def _require(condition):
    if not condition:
        raise ValueError


def _literal(item):
    text = item.text
    _require(not len(item) and text and text.isprintable() and text == text.strip()
             and not text.startswith(("@", "?")) and '"' not in text
             and "\\" not in text.replace("\\'", "") and not (item.tail or "").strip())
    return text


def _parse(path, data):
    _require(type(data) is bytes and 0 < len(data) <= 256 * 1024 and b"\0" not in data
             and b"<!DOCTYPE" not in data and b"<!ENTITY" not in data and b"<![CDATA[" not in data)
    root = ET.fromstring(data.decode("utf-8"))
    _require(root.tag == "resources" and not root.attrib and not (root.text or "").strip())
    entries = {}
    for node in root:
        name = node.get("name")
        _require(name and re.fullmatch("[a-z][a-z0-9_]*", name) and not (node.tail or "").strip())
        key = f"{node.tag}/{name}"
        _require(key not in entries)
        if name == "app_name":
            _require(node.attrib == {"name": name, "translatable": "false"})
        else:
            _require(node.attrib == {"name": name})
        if node.tag == "string":
            entries[key] = _literal(node)
        else:
            _require(node.tag == "plurals" and not (node.text or "").strip() and len(node) == 2)
            _require(all(child.tag == "item" and set(child.attrib) == {"quantity"} for child in node))
            entries[key] = {child.get("quantity"): _literal(child) for child in node}
            _require(set(entries[key]) == {"one", "other"})
    _require(hashlib.sha256("\n".join(sorted(entries)).encode()).hexdigest() == INVENTORY[path])
    return entries


def validate(files: dict[str, bytes]) -> set[str]:
    """Validate the five Git blobs without requiring a checkout or Android SDK."""
    try:
        _require(files.keys() == PATHS)
        sources = {name: _parse(name, data) for name, data in files.items()}
        _require(sources[f"{MAIN}/values/strings.xml"]["string/app_name"] == "HomeSafe")
        for folder, hidden in SHADOWED.items():
            shared = sources[f"{SHARED}/{folder}/strings.xml"]
            main = sources[f"{MAIN}/{folder}/strings.xml"]
            _require({key: shared[key] for key in shared.keys() & main.keys()}
                     == {f"string/{k}": v for k, v in hidden.items()})
        return set().union(*sources.values())
    except (AttributeError, KeyError, TypeError, ValueError, ET.ParseError):
        raise ValueError("Unsupported Android string source") from None


def _table(dump, names):
    lines = dump.split("\n")
    _require(lines[0] == "Binary APK")
    _require([line for line in lines if line.startswith("Package ")] == [f"Package name={PACKAGE} id=7f"])
    ids, rows = set(), {}
    current = None
    for line in lines:
        if line.startswith("    resource "):
            match = re.fullmatch(r"    resource (0x7f[0-9a-f]{6}) (\S+)(.*)", line)
            _require(match and match[1] not in ids)
            ids.add(match[1])
            current = match[2] if match[2] in names else None
            if current:
                _require(current not in rows and not match[3])
                rows[current] = []
        elif line.startswith("  type "):
            current = None
        elif current and line:
            rows[current].append(line)
    _require(rows.keys() == names and all(rows.values()))
    return rows


def _link(work, files):
    sdk = Path(os.environ["ANDROID_HOME"])
    _require(sdk.is_absolute())
    aapt = sdk / "build-tools/36.0.0/aapt2"
    android = sdk / "platforms/android-37.0/android.jar"

    def run(*args):
        return subprocess.run([aapt, *args], cwd=work, env={"HOME": str(work), "TMPDIR": str(work)},
                              check=True, timeout=60, stderr=subprocess.DEVNULL, stdout=subprocess.PIPE).stdout

    for name, data in files.items():
        path = work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    for folder, archive in ((SHARED, "shared.zip"), (MAIN, "main.zip"), (DEBUG, "debug.zip")):
        run("compile", "--dir", folder, "-o", archive)
    (work / "AndroidManifest.xml").write_text(f'<manifest package="{PACKAGE}"/>')
    run("link", "-I", android, "--manifest", "AndroidManifest.xml", "--min-sdk-version", "33",
        "--target-sdk-version", "37", "--auto-add-overlay", "-o", "linked.apk",
        "shared.zip", "-R", "main.zip", "-R", "debug.zip")
    return run


def verify(apk: Path, files: dict[str, bytes]) -> int:
    """Require every effective string and plural configuration to match the linked reference."""
    try:
        names = validate(files)
        before = apk.stat()
        _require(apk.is_file() and not apk.is_symlink() and 0 < before.st_size <= 1024 ** 3)
        with ZipFile(apk) as archive:
            _require(archive.namelist().count("resources.arsc") == 1)
        with tempfile.TemporaryDirectory() as temp:
            run = _link(Path(temp), files)
            expected = _table(run("dump", "resources", "linked.apk").decode(), names)
            actual = _table(run("dump", "resources", apk.resolve(strict=True)).decode(), names)
            _require(expected == actual)
        after = apk.stat()
        _require(os.path.samestat(before, after) and before.st_size == after.st_size
                 and before.st_ctime_ns == after.st_ctime_ns and before.st_mtime_ns == after.st_mtime_ns)
        return len(names)
    except Exception:
        raise ValueError("Invalid or mismatched Android string payload") from None
