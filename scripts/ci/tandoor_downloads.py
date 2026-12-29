"""Seed a fresh Tandoor store from untrusted, cached dependency downloads."""
import errno
import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import sys
from tempfile import TemporaryDirectory


def _locked(lock):
    for line in lock.read_text().splitlines():
        if not line.startswith("library "):
            continue
        _, _, name, digest, *_ = line.split()
        if not re.fullmatch(r"[a-f0-9]{64}", digest) or not re.fullmatch(r"[A-Za-z0-9_+.-]+", name) or name in (".", ".."):
            raise ValueError("Invalid locked download path")
        yield digest, name


def _copy(cached_fd, digest, name, stage):
    # Open relative to pinned directories, never through a cache symlink.
    try:
        directory = os.open(digest, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=cached_fd)
        try:
            info = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                return False
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        finally:
            os.close(directory)
    except OSError as exc:
        if exc.errno in (errno.ENOENT, errno.ELOOP, errno.ENOTDIR, errno.EACCES):
            return False
        raise
    dest = stage / digest / name
    with os.fdopen(fd, "rb") as src:
        current = os.fstat(fd)
        if not os.path.samestat(info, current) or current.st_nlink != 1:
            return False
        dest.parent.mkdir(mode=0o700, exist_ok=True)
        with dest.open("xb") as out:
            shutil.copyfileobj(src, out, length=1024 * 1024)
    # Check the staged bytes, not the source before copying it.
    with dest.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() == digest:
            return True
    dest.unlink()
    return False


def seed(lock: Path, cached: Path, destination: Path) -> int:
    """Populate a new private files directory without modifying the cache."""
    if (destination.parent.resolve(strict=True) != destination.parent
            or destination.parent.stat().st_mode & 0o077 or os.path.lexists(destination)
            or cached.resolve() != cached or destination.is_relative_to(cached)
            or cached.is_relative_to(destination)):
        raise ValueError("Invalid download cache layout")
    if not cached.exists():
        return 0
    if not cached.is_dir():
        raise ValueError("Unexpected download cache root")
    count = 0
    with TemporaryDirectory(dir=destination.parent) as tmp:
        stage = Path(tmp)
        root = os.open(cached, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            for digest, name in dict.fromkeys(_locked(lock)):
                count += _copy(root, digest, name, stage)
        finally:
            os.close(root)
        if count:
            stage.rename(destination)
    return count


def restore(lock, files):
    if not files.exists() and not files.is_symlink():
        return 0
    # Quarantine everything first. Only regular files matching the current
    # lock may enter the empty store, even on an exact Actions cache hit.
    cached = files.with_name("restored-downloads")
    files.rename(cached)
    if cached.is_symlink() or not cached.is_dir():
        raise ValueError("Unexpected download cache root")
    count = 0
    for digest, name in _locked(lock):
        src = cached / digest / name
        dest = files / digest / name
        if src.parent.is_symlink() or src.is_symlink() or not src.is_file() or dest.exists():
            continue
        with src.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dest)
        count += 1
    shutil.rmtree(cached)
    return count


if __name__ == "__main__":
    print("Verified cached downloads:", restore(Path("tandoor.lock"), Path(sys.argv[1])))
