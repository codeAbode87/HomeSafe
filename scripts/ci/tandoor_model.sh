#!/usr/bin/env bash
# Compare the shared modules of the tracked Tandoor model with Gradle, which builds them for iOS
# and the desktop. The app itself is Tandoor's alone. KMP modules have no Android build types, so
# one variant of the app covers them.
# Usage: scripts/ci/tandoor_model.sh /path/to/tandoor COMMIT NEW_SCRATCH_FOLDER
# Runs in a disposable clone with a fresh Gradle home and no inherited credentials.
set -euo pipefail
tandoor=$1 sha=$2 scratch=$3
mkdir -m 700 "$scratch" "$scratch/home" "$scratch/tmp"
git clone --quiet --no-local --no-tags --depth=1 "$PWD" "$scratch/app"
cd "$scratch/app"
test "$(git rev-parse HEAD)" = "$sha"

# NEEDS AN ENGINE WITH `check --tandoor-only`. The revision in tandoor.version doesn't have it and
# fails here, so move the pin before merging this.
env -i PATH="$PATH" JAVA_HOME="$JAVA_HOME" ANDROID_HOME="$ANDROID_HOME" RUNNER_OS="${RUNNER_OS-}" \
  HOME="$scratch/home" TMPDIR="$scratch/tmp" \
  JAVA_TOOL_OPTIONS="-Duser.home=$scratch/home -Djava.io.tmpdir=$scratch/tmp" \
  GRADLE_USER_HOME="$scratch/gradle" GRADLE_OPTS=-Dorg.gradle.daemon=false TANDOOR_STRICT_IMPORT=1 \
  "$tandoor" check --gradle --android-only --variant debug \
  --tandoor-only :androidApp --tandoor-only :baselineprofile

git diff --quiet "$sha" -- tandoor.lock tandoor.xdl '**/tandoor.xdl'
