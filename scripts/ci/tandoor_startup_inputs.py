"""Identify the tracked files a benchmarkRelease APK is built from.

Two commits with the same fingerprint build the same app, so the cold-launch job
(startup-perf in ci.yml) can use one APK for both. tandoor_startup.py deletes the
ignored paths from its private checkout before it builds, so a build that needs
one of them fails instead of using an APK made from other contents. A build that
quietly does without one gives the APK the key stands for, but not the real app's:
every night tandoor_outputs_check.py compares with a build of the whole checkout.

Anything this can't judge has no fingerprint, and is built.

tandoor_startup_key.py makes the key of a saved APK from this and the tools. Only
fingerprint() and prune() know HomeSafe: an engine command can take their place.
"""
import hashlib
import os
import re
import shutil
import subprocess


# Folders and top-level files that the app isn't built from. Every other path,
# also one nobody has thought of yet, is an input.
IGNORED_FOLDERS = (".claude", ".github", "design", "desktopApp", "docs", "iosApp", "journeys", "relay", "scripts",
                   "server", "tools",
                   # The app that drives this one to record profiles. The app ships androidApp's recorded ones.
                   "baselineprofile/src")
# Both sides build with the head's engine, which has its own place in the key.
IGNORED_FILES = ("AGENTS.md", "CLAUDE.md", "README.md", "tandoor.version")
# The fake sign-in compiled into the APK is read from here, before anything is deleted.
FIXTURE = "scripts/ci/startup-build.sh"


def ignored(path):
    return path in IGNORED_FILES or path != FIXTURE and path.startswith(tuple(name + "/" for name in IGNORED_FOLDERS))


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
