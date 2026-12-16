# The cars in 3D

The household's two Teslas as real 3D models, drawn live: the 2023 Model Y Performance in Deep Blue
(Überturbines, red calipers, carbon lip) and the 2022 Model Y Long Range in Red Multi-Coat (black
Induction wheels), both with black cabins. The Cars page shows each one on the map, turned the way it faces, and a tap on
its picture opens a full-page view. Street shows the car at the curb or from behind on a drive.
3D studio opens the turntable to turn and zoom. The page starts on Street for a watched curb or a
live drive and keeps the camera the person chooses as telemetry changes.

`:car3d` (`features/car3d`) is the app's half: a small renderer over OpenGL and Metal. The rest is
in `tools/car-model`, which makes the files it draws.

## Where the model comes from

The body, wheels and studio are generated locally. The build needs no downloaded mesh,
scan, photograph or environment texture. The previous viewer, [exterior photographs](https://www.carsdirect.com/tesla/model-y/2023/pictures/exterior)
the [mobile delivery screen](https://www.notateslaapp.com/news/609/tesla-updates-app-again-with-quick-actions-and-improved-visuals/)
and the [parked view in Tesla software 2024.14](https://www.notateslaapp.com/images/tesla-car-updates/2024.14/2024.14-visual-updates.png)
served as visual references. The curves approximate the pre-refresh cars. Tesla owns its names and marks.

`body.py` builds the shell in metres. Cubic curves set the waist, roof, rocker and fender
profiles along the car. Cross-sections sweep around the nose and hatch. The arches are cut
around the two axle stations and rolled inward to form the wheel wells. Separate patches form
the glass, pillars, doors, handles, mirrors, projector lenses, reflector cups, light guides, interior and trim.
Extra sections follow the creases in the doors and the shoulders of the bonnet.
The front bumper and bonnet share a row of vertices so the reflections flow across the wings.
The centre of the leading edge bows forward, then rolls down into the bumper. The panel gap
tracks that arc before turning up beside each headlamp.
Three rows trace the curved crest below the lights. Each headlamp follows two rails on the wing.
The split upper light guide and the lower return sit in curved channels over five reflector cups
and a projector. Keep the grille behind the lower lip and the guides, channels and reflectors
within the lens bounds when changing those profiles (`CarGeometryTest`).
`details.py` projects the lettering and sensors onto those surfaces. `wheels.py` constructs
the swept spokes, recessed rims, tyres, discs and calipers. The two trims share a shell. The renderer enables the
spoiler and badge underline for the Performance and the parking sensor rings for the Long Range.

## Making the files

```bash
tools/car-model/pack.sh
```

That needs Blender and a Python with `numpy` and `pillow` (`PYTHON=…` names one). It writes
`resources/src/commonMain/composeResources/files/car/` (the phones' meshes, lighting, posters, chase views and map frames)
and `features/car3d/src/desktopMain/resources/car/` (the Mac's meshes and lighting).

| Step | File | What it does |
| --- | --- | --- |
| Build | `build.py`, `body.py`, `materials.py`, `wheels.py`, `details.py` | One `.blend` per car: body sections, materials by part, wheels and badges |
| Export | `export.py` | Bakes occlusion into the vertices, makes the tier's level of detail, writes `.car` files |
| Studio | `envmap.py` | Authors the studio, prefilters its reflection cube and works out the diffuse light: `.env` files |
| Pictures | `CarPictureDump`, `pack_pictures.py` | Each car's poster, chase view and 72 map frames, from the renderer itself |

| | The Mac (`high`) | The phones (`mobile`) |
| --- | --- | --- |
| Triangles | about 635,000 | about 270,000 |
| Reflection cube | 256 a side | 128 a side |
| Antialiasing | 4× multisampling at twice the pixels | 4× multisampling |
| Longest edge shown | 2800 px | 1800 px |

For the phone mesh, `Shell.steps` samples the same body curves at two-thirds of the resolution
in each direction. This keeps panel boundaries intact and avoids transferring normals across
creases. Its wheels are built with fewer steps too. Clear lamp covers and
trim that can be hidden are excluded from the shared occlusion bake so the lamps stay bright
and the Long Range has a clean tailgate.

The [track widths](https://www.tesla.com/ownersmanual/2020_2024_modely/en_us/GUID-E47C4A6D-528E-419C-8C57-FD3864644C34.html)
and [tyre sizes](https://www.tesla.com/ownersmanual/2020_2024_modely/en_us/GUID-FDDB10EF-FFA9-46EB-B8CC-03614AE92B6B.html)
are for the original Model Y. The Performance has a 1646 mm front track and a 1630 mm rear track.
Its 275/35R21 rear tyres have 7 mm more sidewall than the fronts. Both axles of the Long Range
have a 1636 mm track. Keep wheel placement in `build.py` and `CarLook` together so the contact
shadows line up. The 2022 car keeps the bumper sensors. The 2023 car has smooth bumpers. The
rear plate is deliberately blank.

The wheels are measured off photographs: the Induction from a head-on picture of the part, with ten
spokes of nearly even width, a crest down one side, and wedge-shaped windows. Each wheel is the same
part on both sides. A half turn around the vertical keeps the centre caps upright on the opposite
side. The calipers stay in their mounting positions on each axle.

## Comparing against the photographs

`fit_camera.py` recovers where each reference photograph was taken from, out of a few hand-matched
points (`cameras.json`). `look.py` renders from those cameras in Cycles, and `compare.py` puts the
render beside the photo and over it. The camera fits are approximate.

The app's own renderer can do the same, without Blender:

```bash
CAR_DUMP_DIR=/tmp/cars CAR_PACK_DIR=<work dir>/pack CAR_TIER=high ./gradlew :car3d:desktopTest --tests '*CarRenderDump*'
```

The dump includes both cars in the opening view (`*_parked.png`), orbit views and close-ups
of the wheel, headlamp and tail light. Use `*_view_front.png` to check the bumper arch and
`*_view_hood.png` to check the bonnet and headlamp openings from above.
The mobile delivery and in-car camera fits produce
`*_app.png` and `*_tesladisplay.png`. Repeat with `CAR_TIER=mobile` to check the phone geometry.
The photographs themselves aren't in the repository. The optional Cycles comparison uses local skies. The app uses the procedural studio in `envmap.py`.

## How it draws

`CarScene` is the same code on every platform, over the small `Gl` interface: GL ES 3 on Android, GL
4.1 on the Mac, and Metal on iOS. The first two share `CarShaders`; iOS has the same shaders in Metal's
language (`CAR_SHADERS_METAL`), and they have to be changed together. Vertices are 12 bytes, every
attribute on a 4-byte boundary, which Apple's GPUs require.

- **Android:** a `TextureView` with its own GL thread, so Compose can draw over and clip it.
- **iOS:** an `MTKView`, drawn on demand. Not OpenGL ES: Apple has deprecated it, and the simulator's
  software renderer crashes on it. Compose cuts a hole for a UIKit view, so the view clears to the page's
  colour itself (`CarBackdrop`).
- **Mac:** no window of its own. An offscreen CGL context (LWJGL) is drawn into and read back as a
  picture for Compose, because a heavyweight panel would sit over the whole UI. Measured in a real
  window, the newest draw can stay off the screen until later ones push it out, so it keeps drawing
  for a moment after each settled frame (`SETTLE_REDRAW_MILLIS`). The cause wasn't found. Other
  desktops show the poster.

A car that has settled costs nothing: each surface draws when the camera changes and then stops.

Windows are drawn twice, with no sorting of triangles: faces seen from inside first, so a far pane always shows through, then those seen from outside, nearest pane first and writing depth, so the edge of a further pane can't paint over a near pane's reflection.

Besides dragging, the viewer takes the arrow keys and plus and minus, and offers a screen reader the same moves as actions (`CarOrbitState.onKey`, `customActions` in `CarViewer`).

The shading is image-based. Paint is a coloured metal base with flakes under a clear coat, each with
its own reflection (softer on phones, whose cube is smaller). Only the outer face of tinted glass
reflects the studio. Baked occlusion darkens the clear coat only under a real overhang, so small
variations in the bake leave the reflections smooth.

On the three daytime running light strips (`drl`), the fourth 16-bit value in each vertex stores
light output in place of occlusion. In `body.py`, each strip has its own brightness profile along
and across the guide. The GL and Metal shaders interpolate that value, multiply it by the lamp
colour and tone-map the result before drawing the clear cover. Both tiers use the same 12-byte
vertex layout. `CarGeometryTest` checks that the packed profiles retain their range and mirror
each other across the car.

A reflected ray meets a studio sphere of radius 3.5 m centred at belt height. Sampling the cube
at that intersection gives the highlights parallax as they travel along the doors. The export
also shades the area below each mirror, where the housing blocks the overhead softbox.
The tone curve is Khronos PBR Neutral, the same one the Cycles renders use. The lighting turns with
the viewer (`uSkyTurn`), as if the car were on a turntable under fixed lights, so its near side is
never in shadow. The studio in `envmap.py` has a warm softbox on the left, a cooler
bank on the right and an overhead strip to pick out the roof and glass. A curved strip on the
back wall reflects along the far shoulder of the bonnet. Its reflection rises on the left
as the car turns towards the viewer. The brightest reflections take their colour from the
light source as it reflects off the clear coat. The same turntable rotation sets
the floor lighting and offsets two samples of the baked footprint for the soft cast shadow.
The unshifted sample keeps the tyres in contact with the road.

The studio opens 51.8° around the nose and 3.25° above the horizon, approximately the viewpoint
of the mobile delivery screen. Resizing changes the field of view while keeping the perspective.
The orbit radius increases towards the overhead map view. At low angles
the renderer mirrors the lower panels, tyres and rims across the floor before it draws the car.
The reflection fades with height above the floor and viewing angle. The floor light and the
contact shadow composite over it. Street and map renders keep only the contact and cast shadows
so the road surface shows through. The chase picture uses lit rear running lights for dusk.
Subtracting an unlit frame isolates their glow so it can be softened without blurring the car.

## On the map

A map can have several cars on it and shouldn't hold a GL context for each, so `CarMapMarker` draws a
frame from a sheet of 72 headings, drawn ahead of time by the same renderer. It takes the heading
Tesla reports (`CarFix.headingDegrees`), on the north-up maps the app has. Which model a car is comes
from its name (`carModelFor`), as the relay doesn't say.

A focused moving car is followed on new fixes. The chevrons turn with the reported heading, along
the shorter arc through north. There is no extrapolation of positions or reconstruction of a
route. The street view is illustrative. It projects repeating lights and lane markings in Compose
under a rear view from the renderer. The animation is independent of speed and stops when the car
parks, sleeps, stops streaming or its position is over five minutes old. The dashboard uses the
reported destination, ETA and charge when available.
