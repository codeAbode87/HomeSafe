#!/usr/bin/env bash
# Builds a checkout's benchmark APK for the cold-launch gate (scripts/ci/startup-perf.py), with the
# fake Frigate's sign-in compiled into it: its address as an app on apksim reaches this machine.
#
#   scripts/ci/startup-build.sh <checkout> <out.apk> [more Gradle tasks ...]
#
# This build is only for running by hand: CI builds both APKs with Tandoor. Tandoor's harness, which
# ci.yml's cold launch job and tandoor-benchmark.yml use, reads the sign-in below and checks its hash.
set -euo pipefail
checkout=${1:?checkout}
out=${2:?out.apk}
shift 2
printf 'test.serverUrl=http://localhost:8971\ntest.username=admin\ntest.password=correct-horse\n' > "$checkout/local.credentials.properties"
# R8 is most of this build, and about a tenth faster under the parallel collector than under the
# default G1: 21 to 38 s of 249 to 343 s on four hosted runners, with the same APK to the byte. More
# than gradle.properties' 4 GB made no difference.
(cd "$checkout" && ./gradlew "-Dorg.gradle.jvmargs=-Xmx4096M -XX:+UseParallelGC -Dfile.encoding=UTF-8" \
    :androidApp:assembleBenchmarkRelease "$@" --stacktrace)
mkdir -p "$(dirname "$out")"
cp "$checkout/androidApp/build/outputs/apk/benchmarkRelease/androidApp-benchmarkRelease.apk" "$out"
