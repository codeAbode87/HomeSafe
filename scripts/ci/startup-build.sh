#!/usr/bin/env bash
# Builds a checkout's benchmark APK for the cold-launch gate (scripts/ci/startup-perf.py), with the
# fake Frigate's sign-in compiled into it: its address as an app on apksim reaches this machine.
#
#   scripts/ci/startup-build.sh <checkout> <out.apk> [more Gradle tasks ...]
#
# CI keys main's kept APKs by this file (ci.yml), so a change here builds the base afresh.
set -euo pipefail
checkout=${1:?checkout}
out=${2:?out.apk}
shift 2
printf 'test.serverUrl=http://localhost:8971\ntest.username=admin\ntest.password=correct-horse\n' > "$checkout/local.credentials.properties"
(cd "$checkout" && ./gradlew :androidApp:assembleBenchmarkRelease "$@" --stacktrace)
mkdir -p "$(dirname "$out")"
cp "$checkout/androidApp/build/outputs/apk/benchmarkRelease/androidApp-benchmarkRelease.apk" "$out"
