"""Identify the tracked files a benchmarkRelease APK is built from.

Two commits with the same fingerprint build the same app, so the cold-launch job
(startup-perf in ci.yml) can use one APK for both. tandoor_startup.py deletes the
ignored paths from its private checkout before it builds, so a build that needs
one of them fails instead of using an APK made from other contents.

    tandoor_startup_inputs.py --base SHA --head SHA    base-key= and head-key= for the Actions cache

Anything this can't judge has no fingerprint and an empty key, and is built.
"""
import argparse
import hashlib
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys


# Top-level folders and files that no Android module reads. Every other path,
# also one nobody has thought of yet, is an input.
IGNORED_FOLDERS = (".claude", ".github", "design", "desktopApp", "docs", "iosApp", "journeys", "relay", "scripts",
                   "server", "tools")
# Both sides build with the head's engine, which has its own place in the key.
IGNORED_FILES = ("AGENTS.md", "CLAUDE.md", "README.md", "tandoor.version")
# The fake sign-in compiled into the APK is read from here, before anything is deleted.
FIXTURE = "scripts/ci/startup-build.sh"
# What else decides how an APK is built and checked.
BUILDER = ("tandoor_startup.py", "tandoor_startup_inputs.py", "tandoor_benchmark_native.py")


def ignored(path):
    return path in IGNORED_FILES or path != FIXTURE and path.partition("/")[0] in IGNORED_FOLDERS and "/" in path


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, check=True, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout


def fingerprint(root, commit):
    """A digest of every build input of this commit, or None when it can't be told."""
    try:
        if not re.fullmatch("[0-9a-f]{40}", commit):
            return None
        inputs = []
        for entry in git(root, "ls-tree", "-r", "-z", "--full-tree", commit).decode().split("\0")[:-1]:
            details, path = entry.split("\t", 1)
            mode, kind, blob = details.split(" ")
            model = path.rpartition("/")[2].startswith("tandoor.xdl")
            # A link or a submodule can lead to files that aren't listed here.
            if kind != "blob" or mode not in ("100644", "100755"):
                return None
            # A file in place of an ignored directory (or vice versa) cannot
            # be pruned safely using the expected layout.
            if path in IGNORED_FOLDERS or path.partition("/")[0] in IGNORED_FILES and "/" in path:
                return None
            if ignored(path):
                # A module in an ignored folder: the folder is an input after all.
                if model:
                    return None
                continue
            # A build constant can hold the commit or the branch.
            if model and re.search(rb"\bgit\b", git(root, "cat-file", "blob", blob)):
                return None
            inputs.append(entry)
        if not any(entry.endswith("\tandroidApp/tandoor.xdl") for entry in inputs):
            return None
        return hashlib.sha256("\0".join(sorted(inputs)).encode()).hexdigest()
    except (OSError, ValueError, subprocess.CalledProcessError):
        return None


def prune(project):
    """Delete what the fingerprint leaves out, so that no build can depend on it."""
    for name in IGNORED_FOLDERS:
        if os.path.lexists(project / name):
            shutil.rmtree(project / name)
    for name in IGNORED_FILES:
        (project / name).unlink(missing_ok=True)


def toolchain(env):
    """The builder, engine, JDK, SDK packages and runner image an APK was made with."""
    parts = [platform.system(), platform.machine(), env["IMAGE"], env["ENGINE_SHA"], env["SDK_PACKAGES"]]
    if not all(parts) or not re.fullmatch("[0-9a-f]{40}", env["ENGINE_SHA"]):
        raise ValueError
    files = [Path(env["JAVA_HOME"]) / "release", *(Path(__file__).resolve().with_name(name) for name in BUILDER)]
    parts += [hashlib.sha256(path.read_bytes()).hexdigest() for path in files]
    return "\0".join(parts)


def key(root, commit, env):
    inputs = fingerprint(root, commit)
    if inputs is None:
        return ""
    try:
        tools = toolchain(env)
    except (KeyError, OSError, ValueError):
        return ""
    return "startup-apk-v2-" + hashlib.sha256(f"{tools}\0{inputs}".encode()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    args = parser.parse_args()
    for side in ("base", "head"):
        print(f"{side}-key={key(Path.cwd(), getattr(args, side), os.environ)}")


if __name__ == "__main__":
    main()
