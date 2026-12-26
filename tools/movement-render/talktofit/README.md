# Exercise figures

The app ships renders of [TalktoFit 3D Exercises](https://github.com/cihataykas/talktofit-3d-exercises/tree/f28f0b3bc43bdb826dd366a48aceba1b00261d20).
The two MIT notices in the movement resource directory cover the models and motions by Mustafa Cihat Aykaş and gym3d equipment by devteamdrew. The renderer copies both notices into the output directory.
The older Blender scripts in the parent folder produce a different mask format. Use this renderer for the app.

## Rebuild on a Mac

Run from the repository root with Node 22.13 or later, Python 3.11 and OpenGL 3.3. The renderer uses a standalone context with no window. Gradle needs none of these tools.

```bash
tools=tools/movement-render/talktofit
work=$(mktemp -d)
out=resources/src/commonMain/composeResources/files/movement
git clone https://github.com/cihataykas/talktofit-3d-exercises "$work/source"
git -C "$work/source" checkout --detach f28f0b3bc43bdb826dd366a48aceba1b00261d20
npm ci --prefix "$work/source" --ignore-scripts --omit=dev
python3 -m venv "$work/env"
"$work/env/bin/pip" install -r "$tools/requirements.txt"
"$work/env/bin/python" "$tools/render.py" "$work/source" "$work/review" lunge bench_press --draft
"$work/env/bin/python" "$tools/render.py" "$work/source" "$out"
./gradlew :fitness:testAndroidHostTest --tests '*MovementPicturesTest' --tests '*MuscleLeaderTest'
scripts/preview FitnessLungeFigures,FitnessExerciseEquipment,FitnessMuscle
```

Pass movement names after the output folder to rebuild only those movements. Each clip is rendered for both models. Draft mode writes three PNGs per model with the badge colours. Use the app previews for labels and finishes. Rendered pixels can vary slightly by graphics driver.

When changing the directory layout, run `./gradlew :resources:clean` before assembling Android. An incremental build can retain the previous files in its generated assets. The APK should contain four files for each movement and model, plus the two licences.

## How a rep is packed

- `lifts.json` pairs each HomeSafe movement with one clip. The renderer creates both `<kind>/male/` and `<kind>/female/`. Use a single, symmetric rep whose outward stroke ends halfway through the clip. Check the poses at both ends before adding a clip. Alternating exercises and multi-step sequences need different sampling.
- `pose.mjs` runs the pinned player's `Skin` on the good-form path. It spaces poses by mesh travel and moves the weights, pads and cables along with the lifter. The app eases and reverses these 25 frames. The two seated hip exercises omit the freestanding tower to keep the pads visible.
- `anatomy.py` uses the upstream rig and surface regions. It subdivides those approximate regions into HomeSafe heads in the rest pose, then smooths weights on connected skin. The labels and colours illustrate the lift. They are not measurements.
- `render.py` frames the whole rep with a fixed orthographic camera. `studio.vert` and `studio.frag` draw the textured mesh and equipment at 1536 pixels square with soft shadows. A second attachment holds muscle weights, marble veins and a depth-tested head ID. An anchor must be on a visible patch that survives downsampling.
- The body is packed at 512 pixels per frame, the losslessly encoded mask at 256. The red and green channels hold prime movers and helpers. Blue distinguishes skin from equipment and encodes marble veining. The ID is used only for placing labels. Each badge is a transparent 192-pixel still.
