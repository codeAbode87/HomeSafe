"""Keep a private packed Axiom golden and aggregate cross-run evidence only."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import NamedTemporaryFile

if __package__:
    from .tandoor_axiom_control import CONTROL_CLASS, EXPECTED
    from .tandoor_host_parity import require, unique_fields
else:
    if __name__ == "__main__":
        sys.path.insert(0, str(Path(__file__).resolve().parent))
    from tandoor_axiom_control import CONTROL_CLASS, EXPECTED
    from tandoor_host_parity import require, unique_fields


MAX_GOLDEN = 1024 * 1024 * 1024
AXIOM = "0.17.0"
PACKED = "golden.axb"
RECEIPT = "receipt.json"


def regular(path, limit):
    require(path.resolve(strict=True) == path and path.is_file())
    info = path.stat()
    require(info.st_nlink == 1 and 0 < info.st_size <= limit)
    return info.st_size


def fresh(path):
    require(path.parent.resolve(strict=True) == path.parent and path.parent.is_dir())
    require(not os.path.lexists(path))


def git(*args):
    return subprocess.check_output(["git", "--no-replace-objects", *args], stderr=subprocess.DEVNULL).strip()


def context():
    env = os.environ
    # Pull requests may read a golden, never write one.
    require(env["GITHUB_EVENT_NAME"] in ("push", "workflow_dispatch") and env["GITHUB_REF"] == "refs/heads/main"
            and env["GITHUB_REPOSITORY"] == "codeAbode87/HomeSafe")
    sha, rev, run = env["GITHUB_SHA"], env["TANDOOR_REV"], env["GITHUB_RUN_ID"]
    require(all(re.fullmatch("[0-9a-f]{40}", value) for value in (sha, rev)))
    require(re.fullmatch("[1-9][0-9]*", run) and git("rev-parse", "HEAD") == sha.encode())
    return run, dict(repository=env["GITHUB_REPOSITORY"], sha=sha, tandoor=rev, axiom=AXIOM, lock=lock_digest())


def lock_digest():
    lock = Path.cwd() / "tandoor.lock"
    regular(lock, 64 * 1024 * 1024)
    # Compare the unfiltered file, including changes Git's stat cache can miss.
    oid = git("rev-parse", "HEAD:tandoor.lock")
    require(git("hash-object", "--no-filters", "tandoor.lock") == oid)
    require(git("ls-files", "--stage", "--", "tandoor.lock") == b"100644 " + oid + b" 0\ttandoor.lock")
    with lock.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def canonical(data):
    return json.dumps(data, separators=(",", ":"), sort_keys=True, ensure_ascii=True).encode("ascii")


def selections(unchanged, edited):
    require(type(unchanged) is set and type(edited) is set and unchanged < edited and EXPECTED in edited)
    require(all(isinstance(key, str) and key.isprintable() and key.strip() == key and key for key in edited))
    require(all(CONTROL_CLASS not in key for key in unchanged))
    # Encode a sorted array, never concatenate IDs with an ambiguous delimiter.
    return {phase: dict(count=len(ids), sha256=hashlib.sha256(canonical(sorted(ids))).hexdigest())
            for phase, ids in (("unchanged", unchanged), ("edited", edited))}


def packed(source, destination=None, expected=None):
    size = regular(source, MAX_GOLDEN)
    total = 0
    digest = hashlib.sha256()
    with source.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            total += len(chunk)
            require(total <= size)
            digest.update(chunk)
            if destination is not None:
                destination.write(chunk)
    require(total == size)
    result = digest.hexdigest()
    require(expected is None or result == expected)
    return result


def publish(destination, write, published=None):
    # Publish only after validation and sync, without replacing a concurrently
    # created destination. The receipt is published last on the recording run.
    fresh(destination)
    with NamedTemporaryFile(dir=destination.parent) as tmp:
        result = write(tmp)
        tmp.flush()
        os.fsync(tmp.fileno())
        os.link(tmp.name, destination, follow_symlinks=False)
        if published is not None:
            published.append((destination, os.fstat(tmp.fileno())))
    return result


def save(cache: Path, golden: Path, unchanged: set[str], edited: set[str]):
    run, inputs = context()
    counts = selections(unchanged, edited)
    fresh(cache)
    cache.mkdir(mode=0o700)
    directory = cache.stat()
    published = []
    try:
        digest = publish(cache / PACKED, lambda tmp: packed(golden, tmp), published)
        receipt = dict(version=1, run=run, inputs=inputs, golden=digest, selections=counts)
        publish(cache / RECEIPT, lambda tmp: tmp.write(canonical(receipt)), published)
    except BaseException:
        # Leave any concurrent writer's files alone.
        if cache.resolve() == cache and cache.exists() and os.path.samestat(directory, cache.lstat()):
            for path, created in reversed(published):
                if os.path.lexists(path) and os.path.samestat(created, path.lstat()):
                    path.unlink()
            if not any(cache.iterdir()):
                cache.rmdir()
        raise


def validate_files(cache):
    """Check the same private envelope before upload, after readback and at replay."""
    require(cache.resolve(strict=True) == cache and cache.is_dir())
    require({p.name for p in cache.iterdir()} == {PACKED, RECEIPT})
    for path in (cache, cache / PACKED, cache / RECEIPT):
        require(not path.is_symlink() and path.stat().st_mode & 0o077 == 0)
    regular(cache / PACKED, MAX_GOLDEN)
    regular(cache / RECEIPT, 8192)


def read(cache):
    validate_files(cache)
    raw = (cache / RECEIPT).read_bytes()
    record = json.loads(raw, object_pairs_hook=unique_fields)
    require(type(record) is dict and set(record) == {"version", "run", "inputs", "golden", "selections"})
    require(raw == canonical(record) and type(record["version"]) is int and record["version"] == 1)
    require(re.fullmatch("[1-9][0-9]*", record["run"]))
    require(re.fullmatch("[0-9a-f]{64}", record["golden"]))
    counts = record["selections"]
    require(set(counts) == {"unchanged", "edited"})
    for row in counts.values():
        require(set(row) == {"count", "sha256"} and re.fullmatch("[0-9a-f]{64}", row["sha256"]))
        require(type(row["count"]) is int and row["count"] >= 0)
    require(counts["unchanged"]["count"] < counts["edited"]["count"])
    return record


def recorded(cache):
    run, inputs = context()
    record = read(cache)
    require(record["inputs"] == inputs and run != record["run"])
    return record


def restore_for_selection(cache: Path, golden: Path, repository: str, tandoor: str) -> str:
    """Copy main's golden for any commit with this engine, Axiomatic and lock. Return its commit."""
    record = read(cache)
    sha = record["inputs"]["sha"]
    require(re.fullmatch("[0-9a-f]{40}", sha) and re.fullmatch("[0-9a-f]{40}", tandoor))
    require(record["inputs"] == dict(repository=repository, sha=sha, tandoor=tandoor, axiom=AXIOM, lock=lock_digest()))
    publish(golden, lambda tmp: packed(cache / PACKED, tmp, record["golden"]))
    return sha


def restore(cache: Path, golden: Path):
    record = recorded(cache)
    require(golden.parent != cache)
    publish(golden, lambda tmp: packed(cache / PACKED, tmp, record["golden"]))


def compare(cache: Path, unchanged: set[str], edited: set[str]):
    record = recorded(cache)
    packed(cache / PACKED, expected=record["golden"])
    require(selections(unchanged, edited) == record["selections"])


if __name__ == "__main__":
    # Recording compares both files byte-for-byte to this run's originals.
    # Only independent replay may consume the receipt through recorded().
    try:
        directory, = sys.argv[1:]
        validate_files(Path(directory))
    except Exception:
        sys.exit("Invalid host cache files")
