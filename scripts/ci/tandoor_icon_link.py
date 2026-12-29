"""Relink the effective debug icons with SDK AAPT2 and check the packaged binary XML."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
from zipfile import ZipFile


PACKAGE = "com.meticulouscreations.homesafe.debug"
SOURCE = re.compile(r"(drawable|mipmap-anydpi)/([a-z][a-z0-9_]*)\.xml")
MAX_XML = 2 * 1024 * 1024


def _require(ok):
    if not ok:
        raise ValueError


def _table(dump, sources):
    """Keep selected file entries plus any AAPT-generated inline XML resources."""
    lines = dump.splitlines()
    _require(lines and lines[0] == "Binary APK")
    _require([line for line in lines if line.startswith("Package ")] == [f"Package name={PACKAGE} id=7f"])
    rows = {}
    ids = set()
    current = None
    for line in lines:
        if line.startswith("    resource "):
            match = re.fullmatch(r"    resource (0x7f[0-9a-f]{6}) (\S+)(?: .*)?", line)
            _require(match)
            number, name = match.groups()
            _require(number not in ids)
            ids.add(number)
            inline = re.fullmatch(r"(drawable|mipmap)/\$([a-z][a-z0-9_]*)__[0-9]+", name)
            current = None
            if name in sources or (inline and inline[2] in sources.values()):
                _require(name not in rows)
                rows[name] = (number, [])
                current = name
        elif line.startswith("  type "):
            current = None
        elif current is not None:
            rows[current][1].append(line)
    _require(sources.keys() <= rows.keys())
    result = {}
    for name, (number, entries) in rows.items():
        kind, stem = name.split("/")
        qualifier, directory = ("anydpi", "mipmap-anydpi-v21") if kind == "mipmap" else ("", "drawable")
        path = f"res/{directory}/{stem}.xml"
        _require(entries == [f"      ({qualifier}) (file) {path} type=XML"])
        result[name] = (number, path)
    return result


def _link(work, apk, files):
    sdk = Path(os.environ["ANDROID_HOME"])
    _require(sdk.is_absolute())
    aapt = sdk / "build-tools/36.0.0/aapt2"
    android = sdk / "platforms/android-37.0/android.jar"

    def run(*args):
        return subprocess.run([aapt, *args], cwd=work, env={"HOME": str(work), "TMPDIR": str(work)},
                              check=True, timeout=60, stderr=subprocess.DEVNULL,
                              stdout=subprocess.PIPE).stdout

    sources = {}
    for path, data in files.items():
        match = SOURCE.fullmatch(path)
        _require(match and isinstance(data, bytes) and 0 < len(data) <= MAX_XML)
        kind, stem = match.groups()
        sources[f"{kind.split('-')[0]}/{stem}"] = stem
        file = work / "res" / path
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_bytes(data)
    actual = _table(run("dump", "resources", apk).decode(), sources)
    (work / "ids.txt").write_text("".join(f"{PACKAGE}:{name} = {number}\n"
                                          for name, (number, _) in sorted(actual.items())))
    (work / "AndroidManifest.xml").write_text(
        f'<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="{PACKAGE}">'
        '<uses-sdk android:minSdkVersion="33" android:targetSdkVersion="37"/></manifest>')
    run("compile", "--dir", "res", "-o", "icons.zip")
    linked = work / "linked.apk"
    run("link", "-I", android, "--manifest", "AndroidManifest.xml", "--no-version-vectors",
        "--stable-ids", "ids.txt", "-o", linked, "icons.zip")
    expected = _table(run("dump", "resources", linked).decode(), sources)
    _require(expected == actual)
    with ZipFile(apk) as packaged, ZipFile(linked) as reference:
        paths = {path for _, path in expected.values()}
        _require({name for name in reference.namelist() if name.startswith("res/")} == paths)
        for archive in (packaged, reference):
            names = archive.namelist()
            _require(len(names) == len(set(names)))
            for name in names:
                inline = re.fullmatch(r"res/[^/]+/\$([a-z][a-z0-9_]*)__[0-9]+\.xml", name)
                if inline and inline[1] in sources.values():
                    _require(name in paths)
            for path in paths:
                _require(0 < archive.getinfo(path).file_size <= MAX_XML)
        for path in paths:
            _require(packaged.read(path) == reference.read(path))
    return len(paths)


def verify(apk: Path, files: dict[str, bytes]) -> int:
    """Return the number of verified binary XML files, including inline drawables."""
    try:
        before = apk.stat()
        _require(apk.is_file() and not apk.is_symlink() and 0 < before.st_size <= 1024 ** 3)
        _require(0 < len(files) <= 512)
        with tempfile.TemporaryDirectory() as temp:
            count = _link(Path(temp), apk.resolve(strict=True), files)
        after = apk.stat()
        _require(os.path.samestat(before, after) and before.st_size == after.st_size
                 and before.st_ctime_ns == after.st_ctime_ns and before.st_mtime_ns == after.st_mtime_ns)
        return count
    except Exception:
        raise ValueError("Invalid or mismatched Android icon payload") from None
