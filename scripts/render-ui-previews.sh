#!/usr/bin/env bash
# Draws the UI previews and gathers the PNGs in one place:
#
#   OUT_DIR/android/   every @Preview in :shared, the features and :app, as Android draws them:
#                      Google's screenshot renderer on Layoutlib, over the app Tandoor builds.
#
# Run from the root of a checkout (the "UI previews" workflow also runs it inside a worktree of
# the merge base, to have something to compare with). Needs `tandoor` on PATH, JAVA_HOME and
# ANDROID_HOME, and no Gradle. Exits non-zero if a preview couldn't be drawn, after drawing the
# others. The work is in scripts/ci/tandoor_previews.py; see docs/ui-previews.md.
#
# Usage: scripts/render-ui-previews.sh OUT_DIR [--only WORDS]
#        scripts/render-ui-previews.sh --list
#
#   --only WORDS  draw only the previews whose module, function or name contains one of the
#                 comma-separated WORDS (finance,HomeFeed). Much quicker than drawing them all.
#   --list        print every preview (module, function, name) and draw nothing.
set -uo pipefail

previews="$(dirname "$0")/ci/tandoor_previews.py"
if [ "${1:-}" = "--list" ]; then
  exec python3 "$previews" list
fi

out=${1:?usage: scripts/render-ui-previews.sh OUT_DIR [--only WORDS]}
shift
if ! command -v tandoor >/dev/null; then
  echo "tandoor isn't on PATH; docs/ui-previews.md says how to build it" >&2
  exit 1
fi
# This run's images only: a preview removed since the last run into OUT_DIR must not linger.
rm -rf "$out/android"
status=0
python3 "$previews" draw "$out/android" "$@" || status=$?
echo "Gathered $(find "$out/android" -name '*.png' 2>/dev/null | wc -l) Android previews in $out"
exit "$status"
