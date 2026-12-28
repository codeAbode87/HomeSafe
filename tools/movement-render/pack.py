"""
Legacy Blender packer for the original figures. For the app use talktofit/render.py.
The old blue mask channel stores stabilizers instead of the current marble texture.

    blender --background --python tools/movement-render/pack.py -- <rendered lifts directory> <composeResources/files/movement>

- body.webp: the lit figure, 25 frames from the easy end of the rep to the hard one, five to a row, each 512 px, on a clear ground.
- muscle.webp: the same frames at 256 px, the working muscles only: red the prime movers, green the synergists, blue
  the stabilizers, each already filled out to its belly's edge and with a soft light spilling past it, so that the app
  only has to tint a channel and lay it over.
- badge.webp: a small still of the hard end of the rep, for a row in a list.
- anchors.json: visible targets in each frame, as shares of the frame from its top left.
"""

import os
import shutil
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lifts  # noqa: E402
import pictures  # noqa: E402

source, target = sys.argv[sys.argv.index("--") + 1:][:2]
COLUMNS = lifts.SHEET_COLUMNS
done = []
for lift, (_, _, cameras) in lifts.LIFTS.items():
    folder = os.path.join(source, lift + "-" + next(iter(cameras)))
    if not os.path.isfile(os.path.join(folder, "body.webp")):
        continue
    done.append(lift)
    out = os.path.join(target, lift)
    os.makedirs(out, exist_ok=True)
    shutil.copy(os.path.join(folder, "body.webp"), os.path.join(out, "body.webp"))
    shutil.copy(os.path.join(folder, "badge.webp"), os.path.join(out, "badge.webp"))
    sheet = pictures.load(os.path.join(folder, "muscle.webp"))[..., :3]
    tile = sheet.shape[0] // COLUMNS
    baked = np.zeros_like(sheet)
    for row in range(COLUMNS):
        for column in range(COLUMNS):
            frame = sheet[row * tile:(row + 1) * tile, column * tile:(column + 1) * tile]
            for channel in range(3):
                filled = pictures.muscle_fill(frame[..., channel])
                spill = np.clip(pictures.blur(filled, tile * 0.022), 0.0, 1.0)
                baked[row * tile:(row + 1) * tile, column * tile:(column + 1) * tile, channel] = np.maximum(filled, spill * 0.55)
    pictures.save(baked, os.path.join(out, "muscle.webp"), quality=80)
    shutil.copy(os.path.join(folder, "anchors.json"), os.path.join(out, "anchors.json"))
print("PACKED", len(done), done)
