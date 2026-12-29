"""Persist an exact-revision Axiom baseline for shadow replay alongside a full native run.

Use only a trusted cache. Checksums detect corruption, not a malicious publisher.
A failed replay never publishes a plan. Keep the full run authoritative.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

from scripts.ci import tandoor_device_snapshot as snapshot
from scripts.ci.tandoor_device_parity import inventory, runner
from scripts.ci.tandoor_device_stage import require, stage
from scripts.ci.tandoor_host_parity import read_json


VERSION = "axiom 0.14.0"


class Incompatible(Exception):
    """A valid base snapshot cannot describe this build, so retain full coverage."""


def digest(path):
    require(not path.is_symlink() and path.is_file() and path.stat().st_size)
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@contextmanager
def publish(path):
    path = path.absolute()
    require(path.parent.resolve(strict=True) == path.parent and not os.path.lexists(path))
    with TemporaryDirectory(dir=path.parent) as temp:
        folder = Path(temp) / "private"
        folder.mkdir(mode=0o700)
        yield folder
        for entry in folder.iterdir():
            require(entry.is_file() and not entry.is_symlink() and entry.stat().st_nlink == 1)
            entry.chmod(0o600)
        folder.rename(path)


def metadata(sha):
    require(re.fullmatch("[0-9a-f]{40}", sha))
    require(snapshot.invoke("axiom", "--version").strip() == VERSION)
    suites = inventory()
    require("e2e" in suites and all(re.fullmatch(r"[\w-]+", s) for s in suites))
    return dict(schema="native-device-v1", sha=sha, axiom=VERSION, suites=suites, lock=digest(Path("tandoor.lock")))


def classes(suites):
    # A new class has no recorded ID to select. A changed class may have new methods.
    current = runner.strict_compiled_classes(suites, native=True)
    return {cls: {name: digest(file) for name, file in owners.items()} for cls, owners in current.items()}


def index(owners, always, suites, compiled):
    require(set(owners.values()) == set(suites) and always <= owners.keys() and owners.keys() - always)
    rows = []
    for test, suite in sorted(owners.items()):
        cls, _, method = test.partition("#")
        require(test.isprintable() and cls.strip() and method.split("[")[0].strip())
        require(set(compiled[cls]) == {suite} and (suite != "e2e" or test in always))
        rows.append(f"{test}\t{suite}\t{'always' if test in always else 'witness'}\n")
    return "".join(rows)


def save(cache, sha, scratch, started):
    meta = metadata(sha)
    require(snapshot.invoke("git", "rev-parse", "HEAD").strip() == sha)
    names, owners, files, seen, always = snapshot.evidence(scratch, sha, started)
    require(sorted(names) == meta["suites"])
    compiled = classes(meta["suites"])
    with publish(cache) as folder:
        for suite in meta["suites"]:
            known = {test for test in owners if owners[test] == suite}
            floor, _ = snapshot.probe_suite("axiom", suite, files[suite], seen[suite], known,
                                            packed_out=folder / f"{suite}.axb")
            require(floor <= known)
            always.update(floor)
        (folder / "suites.tsv").write_text(index(owners, always, meta["suites"], compiled))
        checksums = {entry.name: digest(entry) for entry in folder.iterdir()}
        require(set(checksums) == {"suites.tsv", *(f"{name}.axb" for name in names)})
        manifest = folder / "manifest.json"
        manifest.write_text(json.dumps(dict(meta, files=checksums, classes=compiled), sort_keys=True))
        (folder / "manifest.sha256").write_text(digest(manifest))
    return dict(suites=len(names), tests=len(owners), always=len(always))


def replay(cache, sha, out):
    meta = metadata(sha)
    suites = meta["suites"]
    require(cache.resolve(strict=True) == cache.absolute() and cache.is_dir())
    require(cache.stat().st_uid == os.getuid() and cache.stat().st_mode & 0o777 == 0o700)
    entries = set(cache.iterdir())
    for path in entries:
        require(not path.is_symlink() and path.is_file() and path.stat().st_nlink == 1)
    manifest = cache / "manifest.json"
    require((cache / "manifest.sha256").read_text() == digest(manifest))
    saved = read_json(manifest)
    prior = saved["suites"]
    require(isinstance(prior, list) and prior == sorted(set(prior)) and "e2e" in prior)
    require(all(re.fullmatch(r"[\w-]+", name) for name in prior))
    payload = {"suites.tsv", *(f"{name}.axb" for name in prior)}
    require({p.name for p in entries} == payload | {"manifest.json", "manifest.sha256"})
    require(saved.pop("files") == {name: digest(cache / name) for name in payload})
    original = saved.pop("classes")
    require(re.fullmatch("[0-9a-f]{64}", saved["lock"]))
    require(saved == dict(meta, suites=prior, lock=saved["lock"]))
    require(isinstance(original, dict) and original)
    for cls, paths in original.items():
        require(cls and isinstance(paths, dict) and paths and paths.keys() <= set(prior))
        require(all(re.fullmatch("[0-9a-f]{64}", value) for value in paths.values()))
    require({name for paths in original.values() for name in paths} == set(prior))
    text = (cache / "suites.tsv").read_text()
    owners, always = {}, set()
    for line in text.splitlines():
        test, suite, kind = line.split("\t")
        require(test not in owners and kind in ("always", "witness"))
        owners[test] = suite
        if kind == "always":
            always.add(test)
    require(text == index(owners, always, prior, original))

    if saved != meta:
        raise Incompatible
    compiled = classes(suites)
    if original.keys() != compiled.keys():
        raise Incompatible
    covered = {test.partition("#")[0] for test in owners}
    changed = set()
    for cls, paths in compiled.items():
        if original[cls].keys() != paths.keys():
            raise Incompatible
        for suite, value in paths.items():
            if original[cls][suite] != value:
                # A former helper may now declare tests. No recorded method
                # can expand it into the runner's class selection.
                if cls not in covered:
                    raise Incompatible
                changed.add(suite)
    # Selecting every known method lets the native runner expand each
    # changed suite's test classes to include newly added methods.
    selected = set(always)
    for suite in suites:
        known = {test for test in owners if owners[test] == suite}
        with stage(suite) as repo:
            chosen = snapshot.select("axiom", repo, cache / f"{suite}.axb", known)
        require(chosen <= known)
        selected.update(known if suite in changed else chosen)
    with publish(out) as folder:
        (folder / "suites.tsv").write_text(text)
        (folder / "selected.txt").write_text("".join(test + "\n" for test in sorted(selected)))
    return dict(suites=len(suites), tests=len(owners), always=len(always), selected=len(selected))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    writer = commands.add_parser("save")
    writer.add_argument("--scratch", required=True, type=Path)
    writer.add_argument("--started-ns", required=True, type=int)
    reader = commands.add_parser("replay")
    reader.add_argument("--out", required=True, type=Path)
    for command in (writer, reader):
        command.add_argument("--cache", required=True, type=Path)
        command.add_argument("--sha", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "save":
            summary = save(args.cache, args.sha, args.scratch, args.started_ns)
        else:
            summary = replay(args.cache, args.sha, args.out)
    except Incompatible:
        print("Native device inventory changed. Keep the full run.", file=sys.stderr)
        return 2
    except (OSError, ValueError, TypeError, AttributeError, LookupError, RuntimeError,
            ET.ParseError, subprocess.SubprocessError):
        print("Native device baseline unavailable. Keep the full run.", file=sys.stderr)
        return 1
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
