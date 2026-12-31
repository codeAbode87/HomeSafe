"""Carry the compiled outputs of main's builds to pull request checks. See docs/ci-compiled-outputs.md.

    tandoor_outputs.py key --family debug --engine tandoor      prefix= and path= for .github/actions/tandoor-outputs
    tandoor_outputs.py place RESTORED STORE                     moves restored entries into an empty Tandoor store

Only the store's actions/ folder crosses runs. Tandoor checks each entry's own checksums and key before it uses it.
That finds damage, not a dishonest author, so only main may save (the action) and no release job may restore.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import sys

PREFIX = "homesafe-tandoor-outputs-v1"
# One per set of compiler options. Builds of another variant would find nothing. `lint` has the debug libraries and host tests
# compiled where the lint gate has its checkout, and lint's results, which hold only for that place.
FAMILIES = ("debug", "benchmarkRelease", "lint")
# Uncompressed. The repository's caches share 10 GB, and an entry this large would push others out.
LIMIT = 2 * 10**9


def digest(*paths):
    total = hashlib.sha256()
    for path in paths:
        with Path(path).open("rb") as stream:
            total.update(hashlib.file_digest(stream, "sha256").digest())
    return total.hexdigest()


def prefix(family, engine, java):
    """Tandoor puts its own program and the JDK's two files in every key, so nothing else could hit."""
    if family not in FAMILIES:
        raise ValueError(f"unknown output family {family}")
    program = digest(engine / "engine/target/release/tandoor")
    jdk = digest(java / "release", java / "lib/modules")
    return f"{PREFIX}-{family}-{platform.system()}-{platform.machine()}-{program[:16]}-{jdk[:16]}-"


def entries(actions):
    """The files of an action cache, relative to it: regular ones at the place their name says, and nothing else."""
    for kind in ("ac", "cas"):
        for path in sorted((actions / kind).glob("??/*")):
            if (re.fullmatch("[0-9a-f]{64}", path.name) and path.parent.name == path.name[:2]
                    and not any(p.is_symlink() for p in (path, path.parent, actions / kind, actions))
                    and path.is_file() and path.stat().st_nlink == 1):
                yield path.relative_to(actions)


def transfer(source, actions, *, move=False, limit=None, without=None):
    """Puts the entries of one actions folder into a new one, except those `without` has. Returns how many files and bytes."""
    if os.path.lexists(actions):
        raise ValueError("expected a store without an action cache")
    known = set() if without is None else set(entries(without))
    found = [name for name in entries(source) if name not in known]
    size = sum((source / name).stat().st_size for name in found)
    if limit is not None and size > limit:
        raise ValueError(f"{size / 1e6:.0f} MB of outputs is more than the {limit / 1e6:.0f} MB CI keeps")
    if found:
        actions.mkdir(mode=0o700, parents=True)
    for name in found:
        target = actions / name
        target.parent.mkdir(parents=True, exist_ok=True)
        (shutil.move if move else shutil.copyfile)(source / name, target)
    return len(found), size


def merge(source, actions, limit):
    """Adds the entries of one actions folder that another lacks to it. What is there stays."""
    known = set(entries(actions))
    found = [name for name in entries(source) if name not in known]
    size = sum((folder / name).stat().st_size for folder, names in ((actions, known), (source, found)) for name in names)
    if size > limit:
        raise ValueError(f"{size / 1e6:.0f} MB of outputs is more than the {limit / 1e6:.0f} MB CI keeps")
    for name in found:
        (actions / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / name, actions / name)


def results(actions):
    """What each key stands for: its kind, and the path, size and SHA-256 of every file."""
    found = {}
    for name in entries(actions):
        if name.parts[0] == "ac":
            # A checksum line, then "kind blob size", then the manifest (engine/CACHE.md). Warnings may differ in order.
            _, head, body = (actions / name).read_bytes().split(b"\n", 2)
            manifest = json.loads(body)
            kind, blob, _ = head.decode().split(" ")
            found[name.name] = kind, blob, manifest["files"], manifest.get("dirs", [])
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    key = commands.add_parser("key")
    key.add_argument("--family", required=True)
    key.add_argument("--engine", type=Path, required=True, help="the Tandoor checkout")
    place = commands.add_parser("place")
    place.add_argument("restored", type=Path)
    place.add_argument("store", type=Path)
    args = parser.parse_args(argv)
    if args.command == "key":
        print("prefix=" + prefix(args.family, args.engine, Path(os.environ["JAVA_HOME"])))
        print("path=" + str(Path(os.environ["RUNNER_TEMP"]) / "tandoor-outputs" / args.family))
        return
    count, size = transfer(args.restored, args.store.expanduser() / "actions", move=True)
    print(f"Placed {count} files of main's outputs ({size / 1e6:.0f} MB)")


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError) as error:
        sys.exit(f"Tandoor outputs: {error}")
