#!/usr/bin/env bash
# The journey tests (journeys/README.md), as CI and a developer run them. No language model is involved: a run
# replays planned walks on apksim against the fake Frigate.
#
#   scripts/journeys.sh pr        optional local gate for inventory, affected walks and changed screens
#   scripts/journeys.sh nightly   everything: the core plan, a depth sample that changes each night, the audit
#   scripts/journeys.sh build     the debug APK and the fake Frigate, with Tandoor (scripts/tandoor)
#   scripts/journeys.sh audit     check the inventory and models without launching a device
#   scripts/journeys.sh session   keyboard, process death and account change
#   scripts/journeys.sh smoke     four checkpoints on NINES_APK
#
# The pinned Nines source needs Python 3.10+ and PyYAML; build needs Python 3.11+. A local checkout can override it.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ -n "${NINES_HOME:-}" ]; then
  PATH="$NINES_HOME/.venv/bin:$PATH"
else
  NINES_HOME="$PWD/tools/nines"
  PATH="$PWD/scripts/ci/nines-bin:$PATH"
fi
if [ -n "${APKSIM_IMAGE:-}" ]; then
  export TMPDIR="$PWD/build/nines/tmp"
  mkdir -p "$TMPDIR"
  PATH="$PWD/scripts/ci:$PATH"
fi

export NINES_MODEL=journeys/nines.yaml
export NINES_INVENTORY_CONFIG=journeys/inventory.yaml
export NINES_INVENTORY=journeys/inventory.json
export NINES_APK="${NINES_APK:-$PWD/.tandoor/debug/androidApp/androidApp-debug.apk}"
export NINES_JOBS="${NINES_JOBS:-3}"

case "${1:-}" in
  audit)
    python3 -m unittest scripts.ci.test_journey_sign_in
    nines check journeys/session.yaml
    nines inventory --config "$NINES_INVENTORY_CONFIG" --out "$NINES_INVENTORY" --check
    nines audit "$NINES_MODEL" --inventory "$NINES_INVENTORY" --strict
    ;;
  session)
    nines test journeys/session.yaml --apk "$NINES_APK" --levels J1,J3 --fail-under J3=100 --out build/nines/session
    ;;
  smoke)
    checkpoints=home,moments,settings,quick_switcher
    nines test "$NINES_MODEL" --apk "$NINES_APK" --levels J1 --only-nodes "$checkpoints" \
      --out build/nines/smoke --fail-fast
    # A node marked pending could silently shrink the plan.
    python3 - "$checkpoints" <<'PYTHON'
import json
import sys

missing = set(sys.argv[1].split(","))
with open("build/nines/smoke/trace.jsonl") as trace:
    for event in map(json.loads, trace):
        if event["kind"] == "arrive" and event.get("ok"):
            missing.discard(event["node"])
if missing:
    sys.exit(f"Missing optimized APK checkpoints: {sorted(missing)}")
PYTHON
    ;;
  build)
    scripts/tandoor --with python3 -B -m scripts.ci.tandoor_journeys --local
    ;;
  pr)
    export NINES_OUT="${NINES_OUT:-build/nines/pr}"
    exec "$NINES_HOME/ci/pr.sh"
    ;;
  nightly)
    export NINES_OUT="${NINES_OUT:-build/nines/nightly}"
    export NINES_BASELINE_DIR="${NINES_BASELINE_DIR:-build/nines/baseline}"
    exec "$NINES_HOME/ci/nightly.sh"
    ;;
  *)
    sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
    exit 2
    ;;
esac
