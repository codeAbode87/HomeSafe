#!/bin/bash
# Each argument is lift:camera, lift:camera:frame or lift:camera:labels (reuse a render).
#   tools/movement-render/render.sh <output directory> squat:front incline_press:front:12
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
out="$1"; shift
mkdir -p "$out"
for spec in "$@"; do
  IFS=: read -r lift view frame <<< "$spec"
  log="$out/blender-$lift-$view.log"
  if ! /Applications/Blender.app/Contents/MacOS/Blender --background --python-exit-code 1 --python "$here/lifts.py" -- "$lift" "$view" "$out/$lift-$view" ${frame:+"$frame"} > "$log" 2>&1; then
    tail -30 "$log" >&2
    exit 1
  fi
done
