"""Transfer a checked release import, never Gradle or compiler state, between fixture clones."""
import os
from pathlib import Path
import re
import stat
import subprocess


def require(ok):
    if not ok:
        raise ValueError("Invalid release fixture model")


def tracked(root):
    require(root.is_absolute() and root.resolve(strict=True) == root
            and (root / ".git").is_dir() and not (root / ".git").is_symlink())
    records = subprocess.check_output(
        ["git", "--no-replace-objects", "ls-files", "--stage", "-z", "--",
         "tandoor.lock", "tandoor.xdl", "*/tandoor.lock", "*/tandoor.xdl"],
        cwd=root, stderr=subprocess.DEVNULL,
        env={"PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull})
    names = set()
    for record in records.split(b"\0")[:-1]:
        meta, raw = record.split(b"\t", 1)
        require(meta.startswith(b"100644 ") and meta.endswith(b" 0") and (
            raw == b"tandoor.lock" or re.fullmatch(rb"(?:(?:features/)?[A-Za-z0-9_-]+/)?tandoor\.xdl", raw)))
        name = raw.decode("ascii")
        parent = (root / name).parent
        require(parent.resolve(strict=True) == parent and parent.is_dir() and name not in names)
        names.add(name)
    require({"tandoor.lock", "tandoor.xdl", "androidApp/tandoor.xdl"} <= names)
    return names


def inventory(root, *, clean=False):
    def failed(error):
        raise error

    found = set()
    for parent, dirs, files in os.walk(root, onerror=failed):
        if Path(parent) == root:
            dirs.remove(".git")
        for name in dirs + files:
            path = Path(parent) / name
            if clean:
                require(not path.is_symlink() and name not in {
                    ".gradle", ".tandoor", ".kotlin", "build", "local.properties"})
            if name in ("tandoor.xdl", "tandoor.lock"):
                found.add(path.relative_to(root).as_posix())
    return found


def regular(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= 8 << 20)


PORTABLE_STORE = b'storeFile { env "RELEASE_STORE_FILE" }'


def portable(target: Path) -> bool:
    """Recheck the staged application before moving its public fixture."""
    require(target.is_absolute() and (target / "androidApp").resolve(strict=True) == target / "androidApp")
    return PORTABLE_STORE in read(target, "androidApp/tandoor.xdl")


def read(root, name):
    path = root / name
    regular(path)
    data = path.read_bytes()
    require(data.strip() and b"\0" not in data)
    if name == "tandoor.xdl":
        require(data.startswith(b"project {") and data.count(b"defaultVariant") == 1
                and re.search(rb'\bdefaultVariant\s+"release"', data))
    checked = data
    if name == "androidApp/tandoor.xdl":
        require(data.startswith(b"androidApplication {"))
        # Only the exact release binding allows relocation. A legacy import
        # stays bound to the original public fixture in the sibling directory.
        store = root.parent / "fixture.ks"
        regular(store)
        literal = b'storeFile "' + bytes(store) + b'"'
        require(data.count(b"storeFile") == 1)
        field = PORTABLE_STORE if PORTABLE_STORE in data else literal
        require(re.search(rb"(?m)^ *release: \{\n +" + re.escape(field) + rb"$", data))
        checked = checked.replace(field, b"")
        for exclusion in (b"{AL2.0,LGPL2.1}", b"INDEX.LIST", b"io.netty.versions.properties"):
            checked = checked.replace(b'"/META-INF/' + exclusion + b'"', b'""')
    elif name.endswith(".xdl"):
        require(b"storeFile" not in data)
    if name == "shared/tandoor.xdl":
        checked = checked.replace(b'"../database/schemas"', b'""')
    require(not re.search(rb"""(?:^|[\s"'=,\[(])(?:/|[a-z]:[\\/]|\\\\|~/)|file:/|\.\.[/\\]""",
                          checked, re.I | re.M))
    return data


def stage(source: Path, target: Path, original: bytes) -> Path:
    """Caller verifies equal revisions and strict offline import before staging."""
    created = []
    try:
        require(source != target and source.parent == target.parent)
        names = tracked(source)
        require(tracked(target) == names and inventory(source) == names and not inventory(target, clean=True)
                and not (source / ".tandoor").is_symlink()
                and not os.path.lexists(source / ".tandoor/import-pending"))
        require(type(original) is bytes and original.count(b"[import]") == original.count(b"[import scope]") == 1
                and re.search(rb"^\[import\]\nrelease\n[0-9a-f]{32}\n(?:\n|\Z)", original, re.M)
                and re.search(rb"^\[import scope\]\nandroid\n(?:\n|\Z)", original, re.M)
                and b"[gaps]" not in original)
        snapshot = {name: read(source, name) for name in names}
        require(snapshot["tandoor.lock"] == original)
        for name in [*sorted(names - {"tandoor.lock"}), "tandoor.lock"]:
            path = target / name
            require(path.parent.resolve(strict=True) == path.parent)
            with path.open("xb") as out:
                created.append((path, os.fstat(out.fileno())))
                os.fchmod(out.fileno(), 0o600)
                require(out.write(snapshot[name]) == len(snapshot[name]))
        for root in (source, target):
            require(tracked(root) == inventory(root, clean=root == target) == names)
            require(all(read(root, name) == data for name, data in snapshot.items()))
        return target / "tandoor.lock"
    except BaseException:
        for path, info in reversed(created):
            if os.path.lexists(path) and os.path.samestat(path.lstat(), info):
                path.unlink()
        raise
