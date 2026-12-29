"""Reuse only the strict benchmark import in the second disposable checkout."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from typing import NamedTuple


METRO = b"metro { version :libs.versions.metro"


class Snapshot(NamedTuple):
    files: tuple[tuple[str, bytes], ...]
    lock: bytes
    fixture_digest: bytes


def _require(ok):
    if not ok:
        raise ValueError("invalid startup import snapshot")


def _fixture(fields):
    _require(isinstance(fields, dict) and fields and all(
        isinstance(k, str) and re.fullmatch(r"[A-Za-z0-9_.]+", k)
        and isinstance(v, str) and v.isprintable() for k, v in fields.items()))
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).digest()


def _locations(project):
    _require(project.is_absolute() and project.resolve(strict=True) == project
             and not (project / ".git").is_symlink() and (project / ".git").is_dir())
    tree = subprocess.check_output(
        ["git", "--no-replace-objects", "ls-tree", "-rz", "HEAD"], cwd=project,
        stderr=subprocess.DEVNULL)
    files = set()
    for entry in tree.split(b"\0")[:-1]:
        meta, path = entry.split(b"\t", 1)
        if path.split(b"/")[-1] not in (b"tandoor.xdl", b"tandoor.lock"):
            continue
        _require(meta.startswith(b"100644 blob ") and (
            path == b"tandoor.lock" or re.fullmatch(rb"(?:(?:features/)?[a-zA-Z0-9_-]+/)?tandoor\.xdl", path)))
        name = path.decode("ascii")
        parent = (project / name).parent
        _require(parent.is_dir() and parent.resolve(strict=True) == parent)
        files.add(name)
    _require({"tandoor.lock", "tandoor.xdl", "androidApp/tandoor.xdl"} <= files)
    return tuple(sorted(files - {"tandoor.lock"}))


def _existing(project):
    def failed(error):
        raise error

    names = set()
    for base, dirs, files in os.walk(project, onerror=failed):
        if ".git" in dirs:
            dirs.remove(".git")
        for name in ("tandoor.xdl", "tandoor.lock"):
            if name in files or name in dirs:
                names.add((Path(base) / name).relative_to(project).as_posix())
    return names


def _read(path):
    info = path.lstat()
    _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= 8 << 20)
    data = path.read_bytes()
    # These exact archive exclusions start with / but are not filesystem paths.
    checked = data
    if path.name == "tandoor.xdl" and path.parent.name == "androidApp":
        for exclusion in (b"{AL2.0,LGPL2.1}", b"INDEX.LIST", b"io.netty.versions.properties"):
            checked = checked.replace(b'"/META-INF/' + exclusion + b'"', b'""')
    _require(data.strip() and b"\0" not in data and not re.search(
        rb"""(?:^|[\s"'=,\[(])(?:/|[a-z]:[\\/]|\\\\|~/)|file:/""", checked, re.I | re.M))
    return data


def capture(project: Path, lock: bytes, fixture: dict) -> Snapshot:
    names = _locations(project)
    _require(_existing(project) == {*names, "tandoor.lock"}
             and not (project / ".tandoor").is_symlink()
             and not os.path.lexists(project / ".tandoor/import-pending"))
    _require(type(lock) is bytes and _read(project / "tandoor.lock") == lock
             and lock.count(b"[import]") == lock.count(b"[import scope]") == 1
             and re.search(rb"^\[import\]\nbenchmarkRelease\n[0-9a-f]{32}\n(?:\n|\Z)", lock, re.M)
             and re.search(rb"^\[import scope\]\nandroid\n(?:\n|\Z)", lock, re.M)
             and b"[gaps]" not in lock)
    return Snapshot(tuple((name, _read(project / name)) for name in names), lock, _fixture(fixture))


def imported(project: Path, lock: bytes, fixture: dict) -> Snapshot:
    """Capture an import after restoring the tracked references to Metro's catalog version.

    The importer writes libraries as catalog references, but always writes
    Metro's own version as a literal. A version other than the catalog's
    stays literal, so it can't match the tracked model.
    """
    for name in _locations(project):
        tracked = subprocess.check_output(
            ["git", "--no-replace-objects", "cat-file", "blob", "HEAD:" + name], cwd=project,
            stderr=subprocess.DEVNULL)
        if METRO not in tracked:
            continue
        version = re.search(rb'^metro = ("[^"\n]+")$', (project / "gradle/libs.versions.toml").read_bytes(), re.M)
        _require(version)
        path = project / name
        path.write_bytes(_read(path).replace(b"metro { version " + version[1], METRO))
    return capture(project, lock, fixture)


def restore(project: Path, snapshot: Snapshot, fixture: dict, driver) -> bytes:
    _require(_locations(project) == tuple(name for name, _ in snapshot.files)
             and _fixture(fixture) == snapshot.fixture_digest and not _existing(project)
             and not any(os.path.lexists(project / name) for name in (".tandoor", "local.properties")))
    created = []

    def write(name, data):
        path = project / name
        _require(path.parent.resolve(strict=True) == path.parent)
        with path.open("xb") as out:
            created.append((path, os.fstat(out.fileno())))
            os.fchmod(out.fileno(), 0o600)
            _require(out.write(data) == len(data))

    try:
        for name, data in snapshot.files:
            write(name, data)
        write("tandoor.lock", snapshot.lock)
        fields = driver.local_fields(project, fixture)
        _require(_fixture(fields) == snapshot.fixture_digest)
        write("local.properties", "".join(f"{k}={v}\n" for k, v in fields.items()).encode())
        _require(capture(project, snapshot.lock, fixture) == snapshot)
        return snapshot.lock
    except BaseException:
        for path, original in reversed(created):
            if os.path.lexists(path) and os.path.samestat(path.lstat(), original):
                path.unlink()
        raise
