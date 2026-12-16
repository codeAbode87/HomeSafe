#!/usr/bin/env python3
"""Skip only pull requests whose complete diff cannot change either benchmark APK."""

import subprocess
import sys


def needs_benchmark(base):
    # Compare the actual merge tree. A rename out of production code must count as a deletion.
    diff = subprocess.run(
        ["git", "diff", "--no-renames", "--name-only", "-z", base, "HEAD", "--"],
        stdout=subprocess.PIPE,
    )
    if diff.returncode:
        return True
    paths = diff.stdout.rstrip(b"\0").split(b"\0")
    return any(
        path not in (b"README.md", b"AGENTS.md", b"CLAUDE.md")
        and not path.startswith((b"docs/", b"relay/"))
        for path in paths
    )


if __name__ == "__main__":
    print("true" if needs_benchmark(sys.argv[1]) else "false")
