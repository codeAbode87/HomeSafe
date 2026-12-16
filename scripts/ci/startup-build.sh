#!/usr/bin/env bash
# Start before the AVD setup step and join afterwards. Actions runs each step in a separate
# shell, so a shell 'wait' in the second step cannot collect the Gradle process's exit code.
set -euo pipefail
dir=${RUNNER_TEMP:?}/startup-build
case ${1:-} in
  start)
    mkdir -p "$dir"
    rm -f "$dir/status"
    # The emulator reaches this job's fake Frigate on the host loopback alias.
    printf 'test.serverUrl=http://10.0.2.2:8971\ntest.username=admin\ntest.password=correct-horse\n' > local.credentials.properties
    # The child expands $1 and captures Gradle's exit code.
    # shellcheck disable=SC2016
    nohup bash -c '
      ./gradlew :androidApp:assembleBenchmarkRelease :fake-frigate:installDist --stacktrace
      echo "$?" > "$1/status.tmp"
      mv "$1/status.tmp" "$1/status"
    ' _ "$dir" > "$dir/gradle.log" 2>&1 </dev/null &
    echo "$!" > "$dir/pid"
    ;;
  finish)
    pid=$(cat "$dir/pid")
    while [ ! -f "$dir/status" ] && kill -0 "$pid" 2>/dev/null; do
      sleep 1
    done
    cat "$dir/gradle.log"
    if [ ! -f "$dir/status" ]; then
      echo "::error::Benchmark build exited without a status"
      exit 1
    fi
    status=$(cat "$dir/status")
    if [ "$status" != 0 ]; then exit "$status"; fi
    mkdir -p build/startup-perf
    cp androidApp/build/outputs/apk/benchmarkRelease/androidApp-benchmarkRelease.apk build/startup-perf/head.apk
    ;;
  *) echo "Usage: $0 start|finish" >&2; exit 2 ;;
esac
