"""Fingerprint the compiled classes of the modules the stability analyzer sees.

The debug APK comes from a build that runs the analyzer in these modules. Everything after their
compilation reads only what it leaves behind, so equal fingerprints with and without the analyzer
mean that it changed nothing in the APK. ci-green compares the two on every run that builds both.
"""
import hashlib
import os
from pathlib import Path
import sys

from scripts.ci import tandoor_stability as gate


def lines(folder, name):
    """One line for every file below a folder of compiled classes, with its name and contents."""
    for directory, dirs, files in os.walk(folder, onerror=gate._raise):
        for path in (Path(directory) / entry for entry in dirs + files):
            if path.is_symlink():
                raise ValueError(f"redirected classes for {name}")
        for path in (Path(directory) / file for file in files):
            yield f"{name}/{path.relative_to(folder).as_posix()}\0{hashlib.sha256(path.read_bytes()).hexdigest()}\n"


def digest(root):
    """Hash every file the Kotlin compiler wrote for each module, by name and contents."""
    found = []
    for module in gate.MODULES:
        name = Path(module).name
        folder = root / ".tandoor/debug" / name / "kotlin"
        if folder.resolve(strict=True) != folder or not folder.is_dir():
            raise ValueError(f"missing or redirected classes for {name}")
        if not any(path.suffix == ".class" and path.stat().st_size for path in folder.rglob("*")):
            raise ValueError(f"no classes for {name}")
        found += lines(folder, name)
    return hashlib.sha256("".join(sorted(found)).encode()).hexdigest()


def fingerprints(root):
    """For each module the build compiled, by name, one digest of all its classes, also Java's."""
    found = {}
    for output in sorted((root / ".tandoor/debug").iterdir()):
        mine = []
        for kind in ("kotlin", "javac"):
            folder = output / kind
            if folder.exists() or folder.is_symlink():
                if folder.resolve(strict=True) != folder:
                    raise ValueError(f"redirected classes for {output.name}")
                mine += lines(folder, f"{output.name}/{kind}")
        if mine:
            found[output.name] = hashlib.sha256("".join(sorted(mine)).encode()).hexdigest()
    return found


if __name__ == "__main__":
    print(digest(Path(sys.argv[1]).resolve(strict=True)))
