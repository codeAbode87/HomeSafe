"""Deliver only a validated live weekly profile pair to a clean checkout."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

if __package__:
    from . import tandoor_baseline as gate
else:
    import tandoor_baseline as gate


DEST = Path("androidApp/src/release/generated/baselineProfiles")


def require(condition):
    if not condition:
        raise ValueError("Invalid baseline delivery evidence")


def git(*args):
    return subprocess.check_output(["git", "--no-replace-objects", *args], stderr=subprocess.DEVNULL,
                                   stdin=subprocess.DEVNULL, timeout=60)


def checkout(sha):
    require(re.fullmatch("[0-9a-f]{40}", sha) and git("rev-parse", "HEAD").strip() == sha.encode())
    require(Path(os.fsdecode(git("rev-parse", "--show-toplevel").rstrip(b"\n"))) == Path.cwd())
    require(not git("status", "--porcelain", "-z", "--untracked-files=all"))


def read(path):
    require(path.resolve(strict=True) == path and path.is_file() and path.stat().st_nlink == 1
            and 0 < path.stat().st_size <= 64 * 1024 * 1024)
    return path.read_bytes()


def pair(directory):
    require(directory.resolve(strict=True) == directory and directory.is_dir()
            and {p.name for p in directory.iterdir()} == gate.PROFILES)
    data = read(directory / "baseline-prof.txt")
    require(read(directory / "startup-prof.txt") == data)
    gate.validate_rules(data)
    return data


def outside(path):
    require(path.is_absolute() and path.resolve() == path and not path.is_relative_to(Path.cwd()))


def export(session, destination, sha, mode):
    checkout(sha)
    outside(session)
    outside(destination)
    require(session.is_dir() and not destination.is_relative_to(session) and not os.path.lexists(destination))
    require(not any(os.path.lexists(session / p) for p in ("capture", "replay")))
    stamp = gate.digest(session / "qualified.json")
    proof = gate.verified_reference(session, gate.environment(session))
    require(proof["sha"] == sha and proof["weather"] is None)
    weather = gate.weather.WEATHER_API
    require(read(session / "app" / weather) == git("show", f"{sha}:{weather}"))
    require(mode in ("absent", "weekly") and (proof["services"] is not None) == (mode == "weekly"))
    if mode == "weekly":
        config = json.loads(read(session / "app/androidApp/google-services.json"))
        require(config["project_info"]["project_id"] != "synthetic" and all(
            client["client_info"].get("mobilesdk_app_id") not in
            ("1:123456789:android:abcdef01", "1:123456789:android:abcdef02") for client in config["client"]))
    data = pair(session / "profiles")
    checksum = hashlib.sha256(data).hexdigest()
    require(json.loads(read(session / "completed.json")) == dict(
        qualified=stamp, profiles={name: checksum for name in gate.PROFILES}))
    require(gate.digest(session / "qualified.json") == stamp)
    destination.mkdir(mode=0o700)
    try:
        for name in gate.PROFILES:
            with (destination / name).open("xb") as file:
                file.write(data)
        require(pair(destination) == data)
    except BaseException:
        shutil.rmtree(destination)
        raise
    return checksum


def install(directory, sha, checksum):
    checkout(sha)
    outside(directory)
    data = pair(directory)
    require(hashlib.sha256(data).hexdigest() == checksum)
    dest = Path.cwd() / DEST
    require(dest.resolve(strict=True) == dest and {p.name for p in dest.iterdir()} == gate.PROFILES)
    originals = {}
    for name in sorted(gate.PROFILES):
        path = DEST / name
        require(git("ls-tree", sha, "--", str(path)).startswith(b"100644 blob "))
        originals[name] = read(dest / name)
        require(originals[name] == git("show", f"{sha}:{path}"))
    # Stage both writes on the same filesystem. Restore the first if the second fails.
    with TemporaryDirectory(dir=dest.parent) as temp:
        staging = Path(temp)
        for name, old in originals.items():
            (staging / name).write_bytes(data)
            (staging / (name + ".old")).write_bytes(old)
        done = []
        try:
            for name, old in originals.items():
                require(read(dest / name) == old)
                os.replace(staging / name, dest / name)
                done.append(name)
            require(pair(dest) == data)
        except BaseException:
            for name in done:
                os.replace(staging / (name + ".old"), dest / name)
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="command")
    send = commands.add_parser("export")
    send.add_argument("session", type=Path)
    send.add_argument("directory", type=Path)
    send.add_argument("--sha", required=True)
    send.add_argument("--services-mode", choices=("weekly", "absent"), required=True)
    receive = commands.add_parser("install")
    receive.add_argument("directory", type=Path)
    receive.add_argument("--sha", required=True)
    receive.add_argument("--digest", required=True)
    args = parser.parse_args()
    try:
        if args.command == "export":
            print(export(args.session, args.directory, args.sha, args.services_mode))
        else:
            install(args.directory, args.sha, args.digest)
    except Exception:
        sys.exit("Baseline profile delivery failed")
