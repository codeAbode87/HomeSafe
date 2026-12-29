"""Prove the effective debug icons against a clean HomeSafe merge checkout."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

MAIN = "androidApp/src/main/res"
DEBUG = "androidApp/src/debug/res"
SHARED = "shared/src/androidMain/res"
ROOTS = (MAIN, DEBUG, SHARED)
BACKGROUND = "drawable/ic_launcher_background.xml"
# Only debug's background can be proved by running the debug app.
ICON = re.compile(
    rb"(?:androidApp/src/main/res/(?:drawable/ic_launcher_(?:(?:[a-z0-9_]+_)?(?:foreground|monochrome)"
    rb"|[a-z0-9_]+_background)|mipmap-anydpi/ic_launcher(?:_[a-z0-9_]+)?)"
    rb"|androidApp/src/debug/res/drawable/ic_launcher_background"
    rb"|shared/src/androidMain/res/drawable/ic_(?:notification|shortcut)_[a-z0-9_]+)\.xml"
)
APK = Path("androidApp/build/outputs/apk/debug/androidApp-debug.apk")
MAX_FILE = 256 * 1024
MAX_TOTAL = 8 * 1024 * 1024
MAX_APK = 1024 * 1024 * 1024


def require(condition):
    if not condition:
        raise ValueError


def git(root, *args):
    return subprocess.check_output(["git", "--no-replace-objects", *args], cwd=root, stderr=subprocess.DEVNULL)


def tracked(root, sha):
    require(re.fullmatch("[a-f0-9]{40}", sha) and git(root, "rev-parse", "HEAD").strip() == sha.encode())
    tree = git(root, "ls-tree", "-rz", sha, "--", *ROOTS)
    require(tree.endswith(b"\0"))
    files = {}
    index = bytearray()
    for entry in tree.split(b"\0")[:-1]:
        meta, name = entry.split(b"\t", 1)
        mode, kind, oid = meta.split()
        # Include the entire three res roots in the index check so staged
        # redirects or alternate configurations cannot hide the icon tree.
        index.extend(b"H " + mode + b" " + oid + b" 0\t" + name + b"\0")
        if not name.split(b"/", 4)[-1].startswith((b"drawable", b"mipmap")):
            continue
        require(kind == b"blob" and mode == b"100644")
        path = name.decode("ascii")
        require(ICON.fullmatch(name) or path == MAIN + "/" + BACKGROUND)
        require(path not in files and len(files) < 1024)
        files[path] = oid.decode("ascii")
    # -v also rejects assume-unchanged and skip-worktree entries.
    require(index == git(root, "ls-files", "-v", "--stage", "-z", "--", *ROOTS))
    return files


def sources(root, sha):
    files = tracked(root, sha)
    require(MAIN + "/" + BACKGROUND in files and DEBUG + "/" + BACKGROUND in files)
    effective = {}
    total = 0
    for base in ROOTS:
        folder = root / base
        require(folder.resolve(strict=True) == folder and folder.is_dir())
        for group in folder.iterdir():
            if not group.name.startswith(("drawable", "mipmap")):
                continue
            require(group.is_dir() and not group.is_symlink())
            require(group.name == "drawable" or (base == MAIN and group.name == "mipmap-anydpi"))
            for path in group.iterdir():
                key = path.relative_to(root).as_posix()
                require(key in files and not path.is_symlink() and path.is_file())
                size = path.stat().st_size
                total += size
                require(0 < size <= MAX_FILE and total <= MAX_TOTAL)
                with path.open("rb") as stream:
                    data = stream.read(size + 1)
                oid = hashlib.sha1(f"blob {size}\0".encode() + data).hexdigest()
                require(len(data) == size and oid == files.pop(key))
                relative = path.relative_to(folder).as_posix()
                if base == DEBUG:
                    require(relative == BACKGROUND and relative in effective)
                else:
                    require(relative not in effective)
                effective[relative] = data
    require(not files)
    require("mipmap-anydpi/ic_launcher.xml" in effective)
    require(any(key.startswith("drawable/ic_notification_") for key in effective))
    return effective


def verify(root, sha):
    # Routing needs only ICON. Load the Android SDK adapter for proof runs.
    if __package__:
        from . import tandoor_icon_link
    else:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        try:
            import tandoor_icon_link
        finally:
            sys.path.pop(0)
    files = sources(root, sha)
    apk = root / APK
    require(apk.resolve(strict=True) == apk and apk.is_file() and 0 < apk.stat().st_size <= MAX_APK)
    linked = tandoor_icon_link.verify(apk, files)
    require(type(linked) is int and linked >= len(files))
    require(git(root, "rev-parse", "HEAD").strip() == sha.encode())
    return {"icons": len(files), "linked": linked}


def main():
    try:
        counts = verify(Path.cwd(), os.environ["GITHUB_SHA"])
    except Exception:
        print("Invalid or mismatched HomeSafe debug icons", file=sys.stderr)
        return 1
    print(json.dumps(counts, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
