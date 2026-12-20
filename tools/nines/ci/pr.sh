#!/usr/bin/env bash
# The pull-request tier of nines: run only what the change can reach, and enforce that new screens come with
# verified coverage. Calls nothing but `nines` (and `git`); `nines` must be on PATH, and `apksim` too for the
# device run (https://github.com/aglose/apksim). Needs no token and no network.
#
#   NINES_MODEL             the model, e.g. journeys/nines.yaml                                    (required)
#   NINES_INVENTORY_CONFIG  the inventory config, e.g. journeys/inventory.yaml                    (required)
#   NINES_APK               the debug APK to run                                                   (required)
#   NINES_INVENTORY         the committed inventory the config regenerates     (default inventory.json)
#   NINES_BASE_REF          what the pull request is against                (default origin/main)
#   NINES_OUT               where reports and the run go                       (default out/pr)
#   NINES_JOBS              walks in parallel                                  (default 1)
#
# Steps: 1. the committed inventory is current; 2. `nines test --levels core` on what the diff reaches, writing
# coverage.json; 3. `nines gate`: a new inventory item needs a node with verified coverage. The test run's failure
# does not skip the gate: both verdicts are shown, then the script exits 1 if either failed.
# The checkout needs history back to the base ref (GitHub: fetch-depth: 0).
set -euo pipefail

need() { # name
  if [ -z "${!1:-}" ]; then
    echo "ci/pr.sh: $1 is required (see the header of this script)" >&2
    exit 2
  fi
}
need NINES_MODEL
need NINES_INVENTORY_CONFIG
need NINES_APK

INVENTORY="${NINES_INVENTORY:-inventory.json}"
BASE_REF="${NINES_BASE_REF:-origin/main}"
OUT="${NINES_OUT:-out/pr}"
JOBS="${NINES_JOBS:-1}"

mkdir -p "$OUT"

# 1. The inventory on disk is what the sources declare now (exits 1 and lists added/removed ids when not).
nines inventory --config "$NINES_INVENTORY_CONFIG" --out "$INVENTORY" --check

# The files this pull request changes, against where it branched off the base.
if merge_base=$(git merge-base "$BASE_REF" HEAD 2>/dev/null); then
  :
else
  echo "ci/pr.sh: no merge base with $BASE_REF (a shallow clone?); diffing against it directly" >&2
  merge_base="$BASE_REF"
fi
changed=()
while IFS= read -r f; do
  [ -n "$f" ] && changed+=("$f")
done < <(git diff --name-only "$merge_base" HEAD)
: > "$OUT/changed.txt"
for f in ${changed[@]+"${changed[@]}"}; do echo "$f" >> "$OUT/changed.txt"; done
echo "ci/pr.sh: ${#changed[@]} changed file(s) against $BASE_REF"

# 2. Only what the change can reach, at the levels the pull request tier owns.
test_rc=0
nines test "$NINES_MODEL" --apk "$NINES_APK" --levels core -j "$JOBS" --out "$OUT" \
  --changed ${changed[@]+"${changed[@]}"} || test_rc=$?

# 3. The inventory the base ref had, to tell what this pull request adds.
gate_args=()
if git cat-file -e "$BASE_REF:$INVENTORY" 2>/dev/null; then
  git show "$BASE_REF:$INVENTORY" > "$OUT/base-inventory.json"
  gate_args+=(--base-inventory "$OUT/base-inventory.json")
else
  echo "ci/pr.sh: $BASE_REF has no $INVENTORY: gating without a base inventory" >&2
fi

gate_rc=0
nines gate "$NINES_MODEL" --inventory "$INVENTORY" ${gate_args[@]+"${gate_args[@]}"} \
  --coverage "$OUT/coverage.json" --changed ${changed[@]+"${changed[@]}"} | tee "$OUT/gate.txt" || gate_rc=$?

if [ "$test_rc" -ne 0 ] || [ "$gate_rc" -ne 0 ]; then
  echo "ci/pr.sh: failed (nines test exit $test_rc, nines gate exit $gate_rc)" >&2
  exit 1
fi
