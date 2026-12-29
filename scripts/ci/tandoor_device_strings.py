"""Verify the five Android string inputs and their linked debug values."""
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from xml.etree import ElementTree

if __package__:
    from . import tandoor_device_icons as icons
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import tandoor_device_icons as icons
    finally:
        sys.path.pop(0)

FILES = frozenset(f"{base}/{group}/strings.xml" for base in icons.ROOTS
                  for group in ("values", "values-es") if base != icons.DEBUG or group == "values")
STRING = re.compile(b"|".join(re.escape(name.encode()) for name in sorted(FILES)))
OTHER = {icons.MAIN + "/values/colors.xml": "color", icons.MAIN + "/values/themes.xml": "style"}
require = icons.require


def inventory(root):
    # Preview is an explicitly release-only overlay. No other source set in
    # either module may introduce an unexamined values directory.
    for module in ("androidApp", "shared"):
        source = root / module / "src"
        require(source.resolve(strict=True) == source)
        for variant in source.iterdir():
            require(not variant.is_symlink())
            folder = variant / "res"
            if not os.path.lexists(folder) or folder == root / "androidApp/src/preview/res":
                continue
            require(folder.resolve(strict=True) == folder and folder.is_dir())
            for group in folder.iterdir():
                if not group.name.lower().startswith("values"):
                    continue
                require(not group.is_symlink() and group.is_dir())
                directory = group.relative_to(root).as_posix()
                require(directory + "/strings.xml" in FILES)
                yield from group.iterdir()


def sources(root, sha):
    require(re.fullmatch("[0-9a-f]{40}", sha) and icons.git(root, "rev-parse", "HEAD").strip() == sha.encode())
    tree = icons.git(root, "ls-tree", "-rz", sha, "--", *icons.ROOTS)
    index = bytearray()
    expected = {}
    for entry in tree.split(b"\0")[:-1]:
        meta, name = entry.split(b"\t", 1)
        mode, kind, oid = meta.split()
        index.extend(b"H " + mode + b" " + oid + b" 0\t" + name + b"\0")
        if name.split(b"/", 4)[-1].lower().startswith(b"values"):
            key = name.decode("ascii")
            require(mode == b"100644" and kind == b"blob" and (key in FILES or key in OTHER))
            expected[key] = oid.decode("ascii")
    require(index == icons.git(root, "ls-files", "-v", "--stage", "-z", "--", *icons.ROOTS))
    files = {}
    for path in inventory(root):
        key = path.relative_to(root).as_posix()
        require(key in expected and path.resolve(strict=True) == path and path.is_file())
        info = path.stat()
        require(info.st_nlink == 1 and 0 < info.st_size <= icons.MAX_FILE)
        with path.open("rb") as stream:
            data = stream.read(info.st_size + 1)
        require(len(data) == info.st_size)
        require(hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest() == expected.pop(key))
        if key in OTHER:
            # A string or <item type="string"> can also live in colors.xml.
            text = data.decode("utf-8")
            require("<!DOCTYPE" not in text)
            doc = ElementTree.fromstring(text)
            require(doc.tag == "resources" and all(child.tag == OTHER[key] for child in doc))
        else:
            files[key] = data
    require(not expected and files.keys() == FILES)
    return files


def verify(root, sha):
    if __package__:
        from . import tandoor_string_link
    else:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        try:
            import tandoor_string_link
        finally:
            sys.path.pop(0)
    files = sources(root, sha)
    apk = root / icons.APK
    require(apk.resolve(strict=True) == apk and apk.is_file() and apk.stat().st_nlink == 1
            and 0 < apk.stat().st_size <= icons.MAX_APK)
    linked = tandoor_string_link.verify(apk, files)
    require(type(linked) is int and linked >= len(files))
    require(icons.git(root, "rev-parse", "HEAD").strip() == sha.encode())
    return {"files": len(files), "linked": linked}


def main():
    try:
        counts = verify(Path.cwd(), os.environ["GITHUB_SHA"])
    except Exception:
        print("Invalid or mismatched HomeSafe debug strings", file=sys.stderr)
        return 1
    print(json.dumps(counts, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
