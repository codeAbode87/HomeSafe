#!/usr/bin/env bash
# Compare the tracked Tandoor model with Gradle for every Android build type it holds.
# Usage: scripts/ci/tandoor_model.sh /path/to/tandoor COMMIT NEW_SCRATCH_FOLDER
# Runs in a disposable clone with a fresh Gradle home and no inherited credentials.
set -euo pipefail
tandoor=$1 sha=$2 scratch=$3
mkdir -m 700 "$scratch" "$scratch/home" "$scratch/tmp"
git clone --quiet --no-local --no-tags --depth=1 "$PWD" "$scratch/app"
cd "$scratch/app"
test "$(git rev-parse HEAD)" = "$sha"

clean=(env -i PATH="$PATH" JAVA_HOME="$JAVA_HOME" ANDROID_HOME="$ANDROID_HOME" RUNNER_OS="${RUNNER_OS-}"
  HOME="$scratch/home" TMPDIR="$scratch/tmp"
  JAVA_TOOL_OPTIONS="-Duser.home=$scratch/home -Djava.io.tmpdir=$scratch/tmp"
  GRADLE_USER_HOME="$scratch/gradle" GRADLE_OPTS=-Dorg.gradle.daemon=false
  TANDOOR_STRICT_IMPORT=1 ORG_GRADLE_PROJECT_previewType=true)
failed=
check() {
  "${clean[@]}" "${@:2}" "$tandoor" check --gradle --android-only --variant "$1" || failed="$failed $1"
}
for variant in debug preview benchmarkRelease nonMinifiedRelease; do check "$variant"; done

# Release requires an upload key and a Google Services file. Comparing models signs nothing,
# so a public keystore path, made-up passwords and a made-up client are enough.
cat > androidApp/google-services.json <<'JSON'
{"project_info": {"project_number": "1", "project_id": "synthetic"},
 "client": [{"client_info": {"mobilesdk_app_id": "1:1:android:1",
   "android_client_info": {"package_name": "com.meticulouscreations.homesafe"}},
   "api_key": [{"current_key": "synthetic"}]}]}
JSON
check release ANDROID_KEYSTORE_FILE="$PWD/androidApp/debug-signing.ks" ANDROID_KEYSTORE_PASSWORD=synthetic \
  ANDROID_KEY_ALIAS=upload ANDROID_KEY_PASSWORD=synthetic

git diff --quiet "$sha" -- tandoor.lock tandoor.xdl '**/tandoor.xdl'
test -z "$failed" || { echo "The tracked model differs from Gradle for:$failed" >&2; exit 1; }
