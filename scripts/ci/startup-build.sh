#!/usr/bin/env bash
# Builds a checkout's benchmark APK for the cold-launch gate (scripts/ci/startup-perf.py), with the
# fake Frigate's sign-in compiled into it: its address as an app on apksim reaches this machine.
#
#   scripts/ci/startup-build.sh <checkout> <out.apk>
#
# This is only for running by hand. In CI, Tandoor's harness builds both APKs. It reads the sign-in
# below and checks its hash.
set -euo pipefail
checkout=${1:?checkout}
out=${2:?out.apk}
tandoor=$(cd "$(dirname "$0")/.." && pwd)/tandoor
printf 'test.serverUrl=http://localhost:8971\ntest.username=admin\ntest.password=correct-horse\n' > "$checkout/local.credentials.properties"
# androidApp/tandoor.xdl takes the sign-in from local.properties. Keep the rest of that file.
local=$checkout/local.properties
touch "$local"
{
  grep -v '^TEST_' "$local" || true
  sed 's/^test.serverUrl/TEST_SERVER_URL/; s/^test.username/TEST_USERNAME/; s/^test.password/TEST_PASSWORD/' \
    "$checkout/local.credentials.properties"
} > "$local.new"
mv "$local.new" "$local"
(cd "$checkout" && "$tandoor" build :androidApp --variant benchmarkRelease --locked --once)
mkdir -p "$(dirname "$out")"
cp "$checkout/.tandoor/benchmarkRelease/androidApp/androidApp-benchmarkRelease.apk" "$out"
