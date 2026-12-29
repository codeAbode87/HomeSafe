#!/usr/bin/env python3
"""What the cold-launch gate (startup-perf in ci.yml) can leave out for a commit.

    startup-inputs.py <base>       false if the complete diff from <base> cannot change either
                                   benchmark APK, so there is nothing to compare; otherwise true
    startup-inputs.py --model <base> <head>  whether to qualify the tracked benchmark model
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
    return reaches_model(path) or (
        path not in (b"README.md", b"AGENTS.md", b"CLAUDE.md")
        and not path.startswith((b"docs/", b"relay/"))
        and not NON_BENCHMARK_SOURCE.match(path)
    )


def reaches_model(path):
    # Include every configuration input reviewed in tandoor_startup_model.configuration,
    # the debug model the overlay extends, and the workflow pin and fixture.
    parts = path.split(b"/")
    return (
        path == WORKFLOW or path.startswith(b"ci/benchmarkRelease/")
        or parts[-1] in (b"gradlew", b"gradlew.bat", b"gradle.properties", b".gitattributes",
                         b"compose_stability_config.conf", b"tandoor.lock", b"tandoor.xdl",
                         b"AndroidManifest.xml", b"debug-signing.ks", b"google-services.json")
        or path.endswith((b".gradle", b".kts", b".versions.toml"))
        or any(part in (b"gradle", b"buildSrc", b"build-logic") for part in parts)
        or path.startswith((b"scripts/ci/tandoor_startup", b"scripts/ci/test_tandoor_startup"))
        or path in (b"scripts/ci/qualify_startup_model.py", b"scripts/ci/regenerate_startup_model.py",
                    b"scripts/ci/startup-inputs.py",
                    b"scripts/ci/startup-build.sh", b"scripts/ci/test_startup_inputs.py")
    )


def reaches_smoke(path):
    return (
        reaches_model(path)
        or path.startswith(b"journeys/") and path.endswith(b".yaml")
        or path.startswith((b"tools/nines/src/", b"scripts/ci/nines-bin/", b"fake-frigate/src/main/"))
        or path in (b"scripts/journeys.sh", b"scripts/ci/apksim", b"scripts/ci/startup-ffmpeg.sh",
                    b"scripts/ci/tandoor_benchmark_server.py")
    )


def needs_benchmark(base, matches=reaches_benchmark, head="HEAD", *, strict=False):
    # Compare the actual merge tree. A rename out of production code must count as a deletion.
    diff = subprocess.run(
        ["git", "diff", "--no-renames", "--name-only", "-z", base, head, "--"],
        stdout=subprocess.PIPE, check=strict,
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
    elif sys.argv[1] == "--model":
        print("true" if needs_benchmark(sys.argv[2], reaches_model, sys.argv[3], strict=True) else "false")
    elif sys.argv[1] == "--smoke":
        print("true" if needs_benchmark(sys.argv[2], reaches_smoke) else "false")
    else:
        print("true" if needs_benchmark(sys.argv[1]) else "false")
