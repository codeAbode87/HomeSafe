#!/usr/bin/env python3
"""
Makes tandoor.lock again for a Dependabot pull request, and commits it to that pull request.

Dependabot changes a version in gradle/libs.versions.toml and knows nothing of tandoor.lock, which
has to change with it. The "Dependency updates" workflow runs the two halves of this in separate
jobs, both from main's copy of it:

    python3 scripts/ci/dependency_lock.py regenerate --catalog FILE --tandoor BINARY --output FILE
    python3 scripts/ci/dependency_lock.py commit --head COMMIT --branch NAME --lock FILE

`regenerate` runs `tandoor lock`, which reads what Maven repositories answer, in a job with no
secret and no token to write with. It runs in a throwaway checkout of main, which it changes: the
catalog is the only thing taken from the pull request, and only if it differs from main's in
nothing but versions.

`commit` runs in the job that can push. It takes only the lock, checks that it looks like one, and
puts it on top of the pull request's head with git's plumbing, so nothing of the pull request's is
ever checked out or run there. The push goes through only if the branch is still at that head.

Runs with nothing but the standard library (Python 3.11 or newer).
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from dependency_gate import CATALOG, LOCK, FileVerdict, check_catalog

MAX_BYTES = 10_000_000
LIBRARY = re.compile(r"library (?P<name>[^\s/]+) (?P<file>[^\s/]+) (?P<sum>[0-9a-f]{64}) (?P<repo>\w+)(?: (?P<at>[^\s/]+))?")
HEADER = re.compile(r"\[(?P<kind>[a-zA-Z]+)(?: [^\[\]]+)?\]")
ENTRY = re.compile(r"[!-Z\\^-~][ -~]*")

# [dependabot skip] lets Dependabot rebase the branch in spite of this commit, for instance when
# another update has merged and changed the lock. The new head then gets a lock of its own.
MESSAGE = """Dependency updates: refresh tandoor.lock

[dependabot skip]
"""


class LockError(Exception):
    """There is no lock to go on with, and this says why."""


def check(new: bytes, main: bytes) -> None:
    """Refuses anything that is not a lock like main's, whatever wrote it."""
    if len(new) > MAX_BYTES:
        raise LockError(f"the new lock is {len(new)} bytes")
    try:
        lines, main_lines = new.decode("ascii").split("\n"), main.decode("ascii").split("\n")
    except UnicodeDecodeError as error:
        raise LockError(f"not plain text: {error}") from None
    if lines[0] != main_lines[0] or lines[-1]:
        raise LockError("the new lock does not start or end like one")
    old_libraries = [match for match in map(LIBRARY.fullmatch, main_lines) if match]
    repos = {match["repo"] for match in old_libraries}
    sums = {(match["name"], match["file"]): match["sum"] for match in old_libraries}
    kinds = {match["kind"] for match in map(HEADER.fullmatch, main_lines) if match}
    in_list = False
    for number, line in enumerate(lines[1:], start=2):
        library, header = LIBRARY.fullmatch(line), HEADER.fullmatch(line)
        if header:
            in_list = True
            if header["kind"] not in kinds:
                raise LockError(f"line {number} starts a kind of list main's lock does not have: {line!r}")
        elif library and not in_list:
            if library["repo"] not in repos:
                raise LockError(f"line {number} names a repository main's lock does not use: {line!r}")
            if sums.get((library["name"], library["file"]), library["sum"]) != library["sum"]:
                raise LockError(f"line {number} has another checksum than main for the same file: {line!r}")
        elif line and not (in_list and ENTRY.fullmatch(line)):
            raise LockError(f"line {number} means nothing in a lock: {line!r}")


def tandoor_lock(tandoor: Path, root: Path, scratch: Path) -> bytes:
    """`tandoor lock`, with nothing from this machine in reach: no settings, no downloads, no tokens."""
    env = {"PATH": "/usr/bin:/bin", "HOME": str(scratch), "TANDOOR_STORE": str(scratch / "store")}
    if subprocess.run([str(tandoor), "lock"], cwd=root, env=env).returncode != 0:
        raise LockError("tandoor lock failed")
    return (root / LOCK).read_bytes()


def regenerate(root: Path, catalog: bytes, tandoor: Path) -> bytes:
    main = (root / LOCK).read_bytes()
    if b"\n[import]\n" in main:
        raise LockError(f"main's {LOCK} has an [import] record, so strict builds refuse any other catalog "
                        "until it is imported again")
    verdict = FileVerdict(CATALOG)
    check_catalog(verdict, (root / CATALOG).read_bytes(), catalog)
    if not verdict.ok:
        raise LockError(f"{CATALOG}: {'; '.join(verdict.problems)}")
    with tempfile.TemporaryDirectory() as scratch:
        # If main's own files give another lock here, what differs would ride along with the update.
        if tandoor_lock(tandoor, root, Path(scratch)) != main:
            raise LockError(f"tandoor lock changes main's {LOCK} with no update at all; refresh it on main first")
        (root / CATALOG).write_bytes(catalog)
        new = tandoor_lock(tandoor, root, Path(scratch))
    check(new, main)
    return new


def commit(root: Path, head: str, branch: str, new: bytes) -> str:
    """Pushes a commit with this lock on top of head, and returns it."""
    if not branch.startswith("dependabot/"):
        raise LockError(f"{branch} is not one of Dependabot's branches")
    check(new, (root / LOCK).read_bytes())

    def git(*args: str, **options) -> str:
        result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, **options)
        if result.returncode != 0:
            raise LockError(f"git {args[0]}: {result.stderr.decode(errors='replace').strip()}")
        return result.stdout.decode().strip()

    name, email = "github-actions[bot]", "41898282+github-actions[bot]@users.noreply.github.com"
    with tempfile.TemporaryDirectory() as scratch:
        env = {**os.environ, "GIT_INDEX_FILE": os.path.join(scratch, "index"),
               "GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email,
               "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email}
        git("read-tree", head, env=env)
        blob = git("hash-object", "-w", "--no-filters", "--stdin", input=new)
        git("update-index", "--cacheinfo", f"100644,{blob},{LOCK}", env=env)
        tree = git("write-tree", env=env)
        if tree == git("rev-parse", f"{head}^{{tree}}"):
            raise LockError("the pull request already has this lock")
        made = git("commit-tree", tree, "-p", head, "-m", MESSAGE, env=env)
    # The lease: GitHub moves the branch only if it is still at the head this was made for.
    git("push", "--quiet", f"--force-with-lease=refs/heads/{branch}:{head}", "origin", f"{made}:refs/heads/{branch}")
    return made


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path("."), help="a checkout of main")
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("regenerate")
    make.add_argument("--catalog", type=Path, required=True, help="the pull request's version catalog")
    make.add_argument("--tandoor", type=Path, required=True, help="the pinned engine")
    make.add_argument("--output", type=Path, required=True)
    push = commands.add_parser("commit")
    push.add_argument("--head", required=True, help="the pull request's head commit")
    push.add_argument("--branch", required=True)
    push.add_argument("--lock", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "regenerate":
            args.output.write_bytes(regenerate(args.root, args.catalog.read_bytes(), args.tandoor.resolve()))
        else:
            print(commit(args.root, args.head, args.branch, args.lock.read_bytes()))
    except (LockError, OSError) as error:
        print(f"dependency_lock: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
