#!/usr/bin/env python3
"""What the cold-launch gate (startup-perf in ci.yml) can leave out for a commit.

    startup-inputs.py <base>       whether a pull request with this diff compares cold launches:
                                   when it changes how the app is built or started, or the
                                   comparison itself. main compares them on every push, before it
                                   publishes to Play, so any other change is checked there
    startup-inputs.py --smoke <base>  whether the optimized sign-in journey or its harness changed
"""

import re
import subprocess
import sys


# Only match source roots, never arbitrary directories called "test" in production resources.
# Unrecognized source sets and every build script still trigger the benchmark.
NON_BENCHMARK_SOURCE = re.compile(
    rb"(?:(?:app|shared|core-data|core-model|features/[^/]+|database|icons|kit|resources)/src/"
    rb"(?:commonTest|uiTest|integrationTest|androidDeviceTest|androidHostTest|iosTest|desktopTest|iosMain|desktopMain)"
    rb"|androidApp/src/(?:androidTest|journeysTest)"
    rb"|fake-frigate/src/test|desktopApp/src|iosApp/iosApp(?:UITests)?)/"
)

WORKFLOW = b".github/workflows/ci.yml"

# What runs before the first frame whatever screen is shown, and what times it.
STARTUP = re.compile(
    rb"androidApp/src/(?:main|release)/"
    rb"|(?:.+/)?di/[^/]+\.kt$"
    rb"|app/src/commonMain/kotlin/.+/homesafe/App\.kt$"
    rb"|fake-frigate/src/main/"
    rb"|scripts/ci/(?:startup-|go2rtc-testsrc\.sh$|apksim$)"
    rb"|scripts/bench-first-live-pixel\.py$"
)


def reaches_startup(path):
    return reaches_model(path) or (
        STARTUP.match(path) is not None and not NON_BENCHMARK_SOURCE.match(path))


def reaches_model(path):
    # Everything that configures the benchmark build, and the engine and fixture it uses.
    parts = path.split(b"/")
    return (
        path in (WORKFLOW, b"tandoor.version")
        or parts[-1] in (b"gradlew", b"gradlew.bat", b"gradle.properties", b".gitattributes",
                         b"compose_stability_config.conf", b"tandoor.lock", b"tandoor.xdl",
                         b"AndroidManifest.xml", b"debug-signing.ks", b"google-services.json")
        or path.endswith((b".gradle", b".kts", b".versions.toml"))
        or any(part in (b"gradle", b"buildSrc", b"build-logic") for part in parts)
        or path.startswith((b"scripts/ci/tandoor_startup", b"scripts/ci/test_tandoor_startup"))
        or path in (b"scripts/ci/startup-inputs.py", b"scripts/ci/startup-build.sh",
                    b"scripts/ci/test_startup_inputs.py")
    )


def reaches_smoke(path):
    return (
        reaches_model(path)
        or path.startswith(b"journeys/") and path.endswith(b".yaml")
        or path.startswith((b"tools/nines/src/", b"scripts/ci/nines-bin/", b"fake-frigate/src/main/"))
        or path in (b"scripts/journeys.sh", b"scripts/ci/apksim", b"scripts/ci/startup-ffmpeg.sh",
                    b"scripts/ci/tandoor_benchmark_server.py")
    )


def reaches_benchmark(path):
    # An empty diff has no path to judge, so it is compared.
    return not path or reaches_startup(path) or reaches_smoke(path)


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


if __name__ == "__main__":
    if sys.argv[1] == "--smoke":
        print("true" if needs_benchmark(sys.argv[2], reaches_smoke) else "false")
    else:
        print("true" if needs_benchmark(sys.argv[1]) else "false")
