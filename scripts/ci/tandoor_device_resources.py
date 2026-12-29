"""Verify HomeSafe's staged Compose assets against the checked-out merge commit."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED

if __package__:
    from .tandoor_compose_values import encode
    from .tandoor_device_route import RESOURCE, RESOURCE_ROOT
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        from tandoor_compose_values import encode
        from tandoor_device_route import RESOURCE, RESOURCE_ROOT
    finally:
        sys.path.pop(0)


SOURCE = Path(RESOURCE_ROOT.decode("ascii"))
APK = Path("androidApp/build/outputs/apk/debug/androidApp-debug.apk")
PREFIX = "assets/composeResources/homesafe.shared.generated.resources/"
MAX_FILE = 16 * 1024 * 1024
MAX_TOTAL = 128 * 1024 * 1024


def require(condition):
    if not condition:
        raise ValueError


def git(root, *args):
    return subprocess.check_output(["git", "--no-replace-objects", *args], cwd=root, stderr=subprocess.DEVNULL)


def tracked(root, sha):
    require(re.fullmatch("[a-f0-9]{40}", sha) and git(root, "rev-parse", "HEAD").strip() == sha.encode())
    tree = git(root, "ls-tree", "-rz", sha, "--", SOURCE)
    require(tree.endswith(b"\0"))
    files = {}
    index = bytearray()
    for entry in tree.split(b"\0")[:-1]:
        meta, name = entry.split(b"\t", 1)
        mode, kind, oid = meta.split()
        require(mode == b"100644" and kind == b"blob")
        relative = Path(name.decode("ascii")).relative_to(SOURCE).as_posix()
        require(RESOURCE.fullmatch(name) and relative not in files and len(files) < 4096)
        files[relative] = oid.decode("ascii")
        index.extend(mode + b" " + oid + b" 0\t" + name + b"\0")
    require(files and index == git(root, "ls-files", "--stage", "-z", "--", SOURCE))
    return files


def check_tree(folder, files):
    require(folder.resolve(strict=True) == folder and folder.is_dir())

    def failed(error):
        raise error

    found = set()
    for directory, children, names in os.walk(folder, onerror=failed):
        for name in children:
            require(not (Path(directory) / name).is_symlink())
        for name in names:
            path = Path(directory) / name
            relative = path.relative_to(folder).as_posix()
            require(relative in files and not path.is_symlink() and path.is_file())
            found.add(relative)
    require(found == files.keys())


def verify(root, sha):
    files = tracked(root, sha)
    folder = root / SOURCE
    check_tree(folder, files)
    apk = root / APK
    require(apk.resolve(strict=True) == apk and apk.is_file() and apk.stat().st_size <= 512 * 1024 * 1024)
    names = set()
    expected = {}
    converted = 0
    total = 0
    for relative, oid in files.items():
        path = folder / relative
        size = path.stat().st_size
        total += size
        require(0 < size <= MAX_FILE and total <= MAX_TOTAL)
        with path.open("rb") as stream:
            data = stream.read(size + 1)
        # Check raw bytes, including worktree changes hidden by index flags.
        require(len(data) == size and hashlib.sha1(f"blob {size}\0".encode() + data).hexdigest() == oid)
        if relative.startswith(("values/", "values-es/")):
            relative = relative.removesuffix(".xml") + ".commonMain.cvr"
            data = encode(data)
            converted += 1
        require(0 < len(data) <= MAX_FILE)
        expected[PREFIX + relative] = (len(data), hashlib.sha256(data).digest())

    total = 0
    with ZipFile(apk) as archive:
        require(len(archive.infolist()) <= 65535)
        for entry in archive.infolist():
            name = entry.filename
            require(name == entry.orig_filename and name not in names and "\\" not in name
                    and all(part not in ("", ".", "..") for part in name.removesuffix("/").split("/")))
            names.add(name)
            if not name.startswith(PREFIX):
                continue
            require(entry.compress_type in (ZIP_STORED, ZIP_DEFLATED) and not entry.flag_bits & 1
                    and (entry.external_attr >> 16) & 0o170000 != 0o120000)
            if entry.is_dir():
                require(entry.file_size == 0)
                continue
            require(name in expected)
            size, digest = expected.pop(name)
            total += size
            require(size == entry.file_size and total <= MAX_TOTAL)
            with archive.open(entry) as stream:
                data = stream.read(size + 1)
            require(len(data) == size and hashlib.sha256(data).digest() == digest)
    require(not expected and git(root, "rev-parse", "HEAD").strip() == sha.encode())
    return {"resources": len(files), "converted": converted}


def main():
    try:
        counts = verify(Path.cwd(), os.environ["GITHUB_SHA"])
    except Exception:
        print("Invalid or mismatched HomeSafe Compose resources", file=sys.stderr)
        return 1
    print(json.dumps(counts, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
