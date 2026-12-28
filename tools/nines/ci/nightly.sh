#!/usr/bin/env bash
# The nightly tier of nines: run everything, sample depth with the seed the command chooses for the day, and audit
# the model against the code and a crawl. Calls nothing but `nines`; `nines` must be on PATH, and `apksim` too for
# the device run (https://github.com/aglose/apksim). Needs no token and no network.
#
#   NINES_MODEL         the model, e.g. journeys/nines.yaml                                         (required)
#   NINES_APK           the debug APK to run                                                        (required)
#   NINES_INVENTORY     the inventory to audit against, e.g. journeys/inventory.json           (required)
#   NINES_OUT           where the run, the reports and nightly.md go                  (default out/nightly)
#   NINES_BASELINE_DIR  where last night's coverage.json is kept     (default .nines-baseline); restore it
#                       between runs (a cache, an artifact, a folder on the machine)
#   NINES_SEED          override the nightly's own daily seed                         (default: not passed)
#   NINES_JOBS          walks in parallel                                             (default: not passed)
#
# The baseline moves forward only after a night that passed, so a regression is compared against the last good
# night every night until it is fixed. nightly.md is printed whether or not the run passed; the exit status is
# nines' own.
set -euo pipefail

need() { # name
  if [ -z "${!1:-}" ]; then
    echo "ci/nightly.sh: $1 is required (see the header of this script)" >&2
    exit 2
  fi
}
need NINES_MODEL
need NINES_APK
need NINES_INVENTORY

OUT="${NINES_OUT:-out/nightly}"
BASELINE_DIR="${NINES_BASELINE_DIR:-.nines-baseline}"
BASELINE="$BASELINE_DIR/coverage.json"

args=("$NINES_MODEL" --apk "$NINES_APK" --out "$OUT" --inventory "$NINES_INVENTORY")
if [ -f "$BASELINE" ]; then
  args+=(--baseline "$BASELINE")
else
  echo "ci/nightly.sh: no baseline at $BASELINE (the first night, or a lost cache): nothing to ratchet against" >&2
fi
[ -n "${NINES_SEED:-}" ] && args+=(--seed "$NINES_SEED")
[ -n "${NINES_JOBS:-}" ] && args+=(-j "$NINES_JOBS")

rc=0
nines nightly "${args[@]}" || rc=$?

if [ -f "$OUT/nightly.md" ]; then
  cat "$OUT/nightly.md"
else
  echo "ci/nightly.sh: nines wrote no $OUT/nightly.md" >&2
fi

if [ "$rc" -eq 0 ] && [ -f "$OUT/coverage.json" ]; then
  mkdir -p "$BASELINE_DIR"
  cp "$OUT/coverage.json" "$BASELINE"
  echo "ci/nightly.sh: baseline updated: $BASELINE" >&2
fi
exit "$rc"
