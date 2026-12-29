#!/usr/bin/env python3
"""What the cold-launch gate (startup-perf in ci.yml) can leave out for a commit.

    startup-inputs.py <base>       false if the complete diff from <base> cannot change either
                                   benchmark APK, so there is nothing to compare; otherwise true
    startup-inputs.py --smoke <base>  whether the optimized sign-in journey or its harness changed
    startup-inputs.py --apk <rev>  a hash of every file of <rev> that can reach its benchmark APK:
                                   commits with the same hash build the same APK, given the same
                                   startup-build.sh (ci.yml builds both with the head's, so its
                                   hash is a separate part of the kept APKs' keys)
"""

import hashlib
import re
import subprocess
import sys


# Only match source roots, never arbitrary directories called "test" in production resources.
# Unrecognized source sets and every build script still trigger the benchmark.
NON_BENCHMARK_SOURCE = re.compile(
    rb"(?:(?:app|shared|core-data|core-model|features/[^/]+|database|icons|kit|resources)/src/"
    rb"(?:commonTest|uiTest|integrationTest|androidDeviceTest|androidHostTest|iosTest|desktopTest|iosMain|desktopMain)"
    rb"|androidApp/src/(?:androidTest|journeysTest|screenshotTest)"
    rb"|fake-frigate/src/test|desktopApp/src|iosApp/iosApp)/"
)

# These can change how the launches are compared, never the APK. Everything else counts as part of it,
# and so does the workflow that builds it, for its JDK and Gradle flags.
NOT_IN_APK = (b".claude/", b".github/", b"fake-frigate/src/", b"journeys/", b"scripts/", b"tools/")
WORKFLOW = b".github/workflows/ci.yml"


def reaches_benchmark(path):
    return (
        path not in (b"README.md", b"AGENTS.md", b"CLAUDE.md")
        and not path.startswith((b"docs/", b"relay/"))
        and not NON_BENCHMARK_SOURCE.match(path)
    )


def reaches_smoke(path):
    if path in (b"scripts/ci/startup-ffmpeg.sh", b"scripts/ci/test_tandoor_startup_ffmpeg.py"):
        return True
    return (
        path.startswith(b"journeys/") and path.endswith(b".yaml")
        or path.startswith((b"tools/nines/src/", b"scripts/ci/nines-bin/", b"fake-frigate/src/main/"))
        or path in (b"scripts/journeys.sh", b"scripts/ci/apksim", b"scripts/ci/startup-build.sh",
                    b"scripts/ci/startup-inputs.py", WORKFLOW, b"scripts/ci/tandoor_startup.py",
                    b"scripts/ci/tandoor_startup_server.py", b"scripts/ci/tandoor_benchmark_server.py",
                    b"scripts/ci/test_tandoor_startup_server.py",
                    b"scripts/ci/tandoor_startup_model.py", b"scripts/ci/tandoor_startup_snapshot.py",
                    b"scripts/ci/test_tandoor_startup_model.py", b"scripts/ci/test_tandoor_startup_snapshot.py",
                    b"scripts/ci/qualify_startup_model.py", b"scripts/ci/test_tandoor_startup_qualification.py",
                    b"scripts/ci/test_tandoor_startup.py", b"scripts/ci/test_tandoor_startup_workflow.py")
    )


def needs_benchmark(base, matches=reaches_benchmark):
    # Compare the actual merge tree. A rename out of production code must count as a deletion.
    diff = subprocess.run(
        ["git", "diff", "--no-renames", "--name-only", "-z", base, "HEAD", "--"],
        stdout=subprocess.PIPE,
    )
    if diff.returncode:
        return True
    paths = diff.stdout.rstrip(b"\0").split(b"\0")
    return any(matches(path) for path in paths)


def apk_inputs(rev):
    # Each entry is a file's mode, the hash of its content and its path. A revision that can't be read raises.
    tree = subprocess.run(["git", "ls-tree", "-r", "-z", "--full-tree", rev], stdout=subprocess.PIPE, check=True).stdout
    digest = hashlib.sha256()
    for entry in tree.rstrip(b"\0").split(b"\0"):
        path = entry.partition(b"\t")[2]
        if path == WORKFLOW or reaches_benchmark(path) and not path.startswith(NOT_IN_APK):
            digest.update(entry + b"\0")
    return digest.hexdigest()


if __name__ == "__main__":
    if sys.argv[1] == "--apk":
        print(apk_inputs(sys.argv[2]))
    elif sys.argv[1] == "--smoke":
        print("true" if needs_benchmark(sys.argv[2], reaches_smoke) else "false")
    else:
        print("true" if needs_benchmark(sys.argv[1]) else "false")
