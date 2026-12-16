#!/bin/bash
# Render every registered camera. Re-run to fill in any unfinished views.
#   tools/movement-render/all.sh <output directory>
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
out="${1:?supply an output directory}"
views=$(/Applications/Blender.app/Contents/MacOS/Blender --background --python-exit-code 1 --python "$here/lifts.py" -- --list | sed -n 's/^VIEW //p')
while IFS=: read -r lift view; do
  [ -f "$out/$lift-$view/preview.webp" ] || "$here/render.sh" "$out" "$lift:$view"
done <<< "$views"
