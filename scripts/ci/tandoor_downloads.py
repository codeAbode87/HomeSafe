"""Seed a fresh Tandoor store from untrusted, cached dependency downloads."""
import hashlib
from pathlib import Path
import re
import shutil
import sys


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
    for line in lock.read_text().splitlines():
        if not line.startswith("library "):
            continue
        _, _, name, digest, *_ = line.split()
        if not re.fullmatch(r"[a-f0-9]{64}", digest) or not re.fullmatch(r"[A-Za-z0-9_+.-]+", name) or name in (".", ".."):
            raise ValueError("Invalid locked download path")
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
