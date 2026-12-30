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


def digest(root):
    """Hash every file the Kotlin compiler wrote for each module, by name and contents."""
    lines = []
    for module in gate.MODULES:
        name = Path(module).name
        folder = root / ".tandoor/debug" / name / "kotlin"
        if folder.resolve(strict=True) != folder or not folder.is_dir():
            raise ValueError(f"missing or redirected classes for {name}")
        classes = 0
        for directory, dirs, files in os.walk(folder, onerror=gate._raise):
            for path in (Path(directory) / entry for entry in dirs + files):
                if path.is_symlink():
                    raise ValueError(f"redirected classes for {name}")
            for path in (Path(directory) / file for file in files):
                data = path.read_bytes()
                classes += path.suffix == ".class" and bool(data)
                lines.append(f"{name}/{path.relative_to(folder).as_posix()}\0{hashlib.sha256(data).hexdigest()}\n")
        if not classes:
            raise ValueError(f"no classes for {name}")
    return hashlib.sha256("".join(sorted(lines)).encode()).hexdigest()


if __name__ == "__main__":
    print(digest(Path(sys.argv[1]).resolve(strict=True)))
