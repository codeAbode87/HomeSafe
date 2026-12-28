"""Original parametric body for the pre-refresh Model Y. No source mesh, scans or image textures.

Coordinates are metres, +Z up. The longitudinal stations run along the side of the car.
Each transverse section sweeps farther out at the centre of the nose, cowl and tail.
"""
from collections import defaultdict
from functools import lru_cache
from math import cos, exp, pi, sin, sqrt

import bpy
from mathutils import Vector

import details
import materials as M

AXLES = (-1.5005, 1.3895)  # 4.751 m long, .875 front and .986 rear overhang
ENDS = (-2.025, 2.025)
COWL, HATCH = -1.02, 1.68
ARCH = 0.446
BLACK = "gloss_black"
TRIM = "plastic"


def mix(a, b, t):
    return a + (b - a) * t


def ramp(a, b, x):
    t = max(0, min(1, (x - a) / (b - a)))
    return t * t * (3 - 2 * t)


def curve(*points, level_ends=False):
    """Piecewise cubic Hermite, with one tangent through each station."""
    slopes = []
    for i, (x, y) in enumerate(points):
        a, b = points[max(0, i - 1)], points[min(len(points) - 1, i + 1)]
        slopes.append((b[1] - a[1]) / (b[0] - a[0]) if (y - a[1]) * (b[1] - y) >= 0 else 0)

    if level_ends:
        slopes[0] = slopes[-1] = 0

    @lru_cache(maxsize=4096)
    def sample(x):
        for i in range(1, len(points)):
            a, b = points[i - 1], points[i]
            if x <= b[0]:
                span = b[0] - a[0]
                t = max(0, (x - a[0]) / span)
                return mix(a[1], b[1], t * t * (3 - 2 * t)) + t * (1 - t) * span * ((1 - t) * slopes[i - 1] - t * slopes[i])
        return points[-1][1]
    return sample


class Shell:
    """Accumulate independent surface patches, preserving sharp boundaries between panels."""

    def __init__(self, detail):
        self.detail = detail
        self.light_output = []
        self.patches = defaultdict(lambda: ([], []))

    def steps(self, a, b, n):
        # Keep boundaries and extrema at the same points on phones, including the four
        # cardinal points on round parts. Never thin the cross-section of a tiny trim strip.
        if self.detail < 1 and n >= 12:
            multiple = 4 if n % 4 == 0 else 2
            n = multiple * round(n * self.detail / multiple)
        return [mix(a, b, i / n) for i in range(n + 1)]

    def grid(self, material, rows, mirror=True, flip=False):
        verts, faces = self.patches[material]
        n = len(rows[0])
        for side in (1, -1) if mirror else (1,):
            start = len(verts)
            for row in rows:
                verts.extend((side * x, y, z) for x, y, z in row)
            for j in range(len(rows) - 1):
                for k in range(n - 1):
                    a = start + j * n + k
                    face = (a, a + n, a + n + 1, a + 1)
                    faces.append(face[::-1] if flip != (side < 0) else face)

    def patch(self, material, fn, nu, nv, **kwargs):
        self.grid(material, [[fn(u, v) for v in self.steps(0, 1, nv)] for u in self.steps(0, 1, nu)], **kwargs)

    def tube(self, material, points, radius, mirror=True, sides=6):
        line = [Vector(p) for p in points]
        rows = []
        up = Vector((0, 0, 1))
        for i, p in enumerate(line):
            axis = (line[min(i + 1, len(line) - 1)] - line[max(i - 1, 0)]).normalized()
            if abs(up.dot(axis)) > 0.98:
                up = Vector((1, 0, 0))
            right = axis.cross(up).normalized()
            up = right.cross(axis)
            rows.append([p + radius * (up * cos(t) + right * sin(t)) for t in self.steps(0, 2 * pi, sides)])
        self.grid(material, rows, mirror, flip=True)

    def oval(self, material, origin, radii, exponent=1, mirror=True, tilt=0):
        def point(u, v):
            a, b = u * 2 * pi, (v - 0.5) * pi
            def rounded(s):
                return (1 if s >= 0 else -1) * abs(s) ** exponent
            x, y, z = [r * rounded(s) for r, s in zip(radii, (cos(a) * cos(b), sin(a) * cos(b), sin(b)))]
            return origin[0] + x, origin[1] + y + tilt * z, origin[2] + z
        self.patch(material, point, 32, 16, mirror=mirror)

    def finish(self, paint):
        mats = {
            "paint": paint,
            "windshield": M.glass("windshield", (0.58, 0.68, 0.72)),
            "front_door_glass": M.glass("front_door_glass", (0.32, 0.39, 0.42)),
            "rear_door_glass": M.glass("rear_door_glass", (0.1, 0.11, 0.11)),
            "rear_side_glass": M.glass("rear_side_glass", (0.1, 0.11, 0.11)),
            "rear_glass": M.glass("rear_glass", (0.07, 0.075, 0.075)),
        }
        for name, (vertices, faces) in self.patches.items():
            if name not in mats:
                color = (0.55, 0.008, 0.012) if name in ("tail_red", "reflector") else (0.02, 0.022, 0.026)
                bright = name in ("chrome", "lamp_silver", "lamp_chrome", "mirror", "drl")
                mats[name] = M.simple(name, (0.75, 0.75, 0.76) if bright else color,
                                      roughness=0.12 if name in (BLACK, "gloss_black_trim") else 0.38,
                                      metallic=0.85 if bright else 0)
            obj = details.new_part(name, vertices, faces, mats[name])
            obj.data.shade_smooth()
            if name == "drl":
                output = obj.data.attributes.new("light_output", "FLOAT", "POINT")
                output.data.foreach_set("value", self.light_output)


# Belt at the base of the window, maximum section width, centreline and outer edge of the glass roof.
belt = curve((-2.025, .716), (-1.82, .897), (-1.52, 1.004), (-1.02, 1.065),
             (-.4, 1.088), (.4, 1.127), (1.05, 1.18), (1.42, 1.235), (1.68, 1.238), (2.025, 1.153))
# The bumper wraps into each flank tangent to the side of the car.
width = curve((-2.025, .914), (-1.78, .946), (-1.50, .954), (-1.04, .923), (-.4, .912),
              (.45, .921), (1.05, .948), (1.39, .9605), (1.72, .95), (2.025, .914), level_ends=True)
crown = curve((-2.025, .695), (-1.94, .776), (-1.70, .925), (-1.36, 1.015), (-1.02, 1.086),
              (-.68, 1.335), (-.32, 1.525), (.02, 1.604), (.31, 1.624), (.68, 1.604),
              (1.06, 1.552), (1.45, 1.46), (1.68, 1.378), (1.86, 1.281), (1.968, 1.243), (2.025, 1.25))
rail = curve((-1.02, 1.065), (-.8, 1.225), (-.52, 1.393), (-.24, 1.495), (.12, 1.551),
             (.44, 1.554), (.81, 1.522), (1.15, 1.458), (1.48, 1.365), (1.68, 1.295))
sill = curve((-2.025, .24), (-1.5, .243), (-1.0, .271), (0, .284), (1.38, .296), (1.85, .316), (2.025, .353))


# The two door creases have unequal radii above and below the break. Follow their
# rise independently so the lower return fades out before reaching each wheel.
rocker = curve((-.33, -.068), (-.176, -.058), (-.11, -.053), (-.025, -.052),
               (-.006, -.051), (.008, -.043), (.092, -.020), (.205, -.007), (.36, 0))
shoulder_roll = curve((-.56, -.011), (-.30, .001), (-.205, .004), (-.193, .0045),
                      (-.184, .002), (-.096, -.025), (-.042, -.047), (0, -.074))


def flank(y, z, lift=0):
    """Tucked rocker, rising door scallop, shoulder roll and rounded front and rear wings."""
    h = belt(y)
    door = ramp(-1.30, -.84, y) * ramp(1.21, .65, y)
    shoulder = ramp(-1.75, -1.02, y) * ramp(1.84, 1.12, y)
    x = width(y)
    x += mix(-.018 * ramp(.63, .23, z), rocker(z - .464 - .07 * y), door)
    wing = mix(.003, .052, ramp(-2.025, -1.65, y))
    x += mix(-wing * ramp(h - .172, h + .025, z), shoulder_roll(z - h), shoulder)
    x -= .047 * ramp(1.68, 2.025, y) * ramp(.835, 1.16, z)
    x -= .046 * ramp(1.80, 2.025, y) * ramp(.62, .26, z)
    # Rounded raised edge outside the wheel trim.
    d = min(sqrt((y - a) ** 2 + max(0, z - .356) ** 2) for a in AXLES)
    x += .013 * ramp(.557, .484, d) - .009 * ramp(.481, .444, d)
    # Roll the foremost quarter under the blade of the bumper.
    x -= .018 * ramp(-1.85, -2.025, y) * ramp(.46, .25, z)
    return x + lift, y, z


roof_width = curve((-1.02, flank(COWL, belt(COWL))[0]), (-.75, .759), (-.38, .692), (0, .667),
                   (.65, .663), (1.14, .678), (1.46, .70), (1.68, .734))

def flanks(shell):
    steps = shell.steps
    def strip(ys, under):
        def section(y):
            low, high = under(y), belt(y)
            # Run edge loops directly along both stamped lines. Uniform steps
            # alias the creases into a zigzag, especially on the mobile mesh.
            lower = .464 + .07 * y
            start = mix(low, high, .245)
            end = mix(low, high, .713)
            lower = mix(start, lower, ramp(.04, .13, lower - low))
            shoulder = mix(end, high - .193, ramp(.24, .36, high - low))
            heights = (steps(low, lower - .013, 10) + [lower] +
                       steps(lower + .013, shoulder - .016, 24) + [shoulder] +
                       steps(shoulder + .013, high, 14))
            return [flank(y, z) for z in heights]
        shell.grid("paint", [section(y) for y in ys])
    start = ENDS[0]
    for axle in (*AXLES, ENDS[1] + ARCH):
        end = axle - ARCH
        ys = steps(start, end, max(10, round((end - start) * 65)))
        strip(ys, sill)
        shell.grid(TRIM, [[flank(y, sill(y) + dz, dx) for dz, dx in
                           ((-.081, -.15), (-.077, -.038), (-.061, -.006), (-.015, .006), (.004, .002))] for y in ys])
        if axle > ENDS[1]:
            break
        angles = steps(pi, 0, 96)
        strip([axle + ARCH * cos(t) for t in angles], lambda y: .356 + sqrt(max(0, ARCH ** 2 - (y - axle) ** 2)))
        # Roll over the lip into a deep wheel well. Continue vertically below the axle.
        sections = []
        for angle, extension in [(pi, 1), (pi, .5)] + [(a, 0) for a in angles] + [(0, .5), (0, 1)]:
            row = []
            for radius, lift in ((.45, -.002), (.446, .003), (.44, .006), (.41, .006), (.401, 0), (.401, -.225)):
                y = axle + radius * cos(angle)
                z = mix(.356 + radius * sin(angle), sill(y) - .062, extension)
                row.append(flank(y, z, lift))
            sections.append(row)
        shell.grid("valance", sections)
        shell.oval("rubber", (.67, axle, .446), (.019, .43, .34))
        start = axle + ARCH
    for y, low in zip(ENDS, (.197, .275)):
        shell.grid("valance", [[flank(y, z, -x) for x in steps(0, .18, 8)] for z in steps(min(low, sill(y) - .079), sill(y), 8)], flip=y > 0)
    shell.oval(TRIM, (0, 0, .215), (.81, 1.73, .043), .2, mirror=False)


def bonnet_height(y, t):
    # One unbroken curve from the rounded leading edge to the base of the screen.
    # Its slope eases back towards the cowl. Each wing rises outside the shut line.
    v = (COWL - y) / (COWL - ENDS[0])
    center = 1.086 - .136 * v - .157 * v ** 2 - .042 * v ** 5 + .015 * sin(pi * v) ** 2
    edge = belt(y)
    z = mix(center, edge, t ** 2) - .014 * (t ** 2 - t ** 8) * ramp(0, .72, v)
    ridge = .50 + .369 * (1 - v) ** .78
    shoulder = ramp(ridge - .032, ridge + .109, t) * (1 - t ** 10)
    z += (.009 * shoulder - .003 * exp(-((t - ridge + .03) / .098) ** 2)) * sin(pi * v)
    # Round down into the arch, leaving a short shelf below the lamp.
    z += (.019 + .033 * sin(pi * v)) * (t ** 5 - t ** 18) * ramp(0, .37, v)
    z -= .025 * ramp(.28, .69, t) * ramp(.995, .79, t) * ramp(.64, 1, v)
    z += .014 * ramp(.52, .77, t) * ramp(1, .85, t) * ramp(.964, .77, v) * ramp(.3, .74, v)
    z += .005 * exp(-((t - .829) / .072) ** 2) * ramp(.26, .63, v) * ramp(1, .85, v)
    # The crown rolls forward across the leading edge before dropping into the lamps.
    z += .024 * ramp(.37, .93, v) * ramp(.684, .36, t)
    z += .0075 * ramp(.7, .98, v) * exp(-((t - .455) / .16) ** 2)
    # Blend the short rollover into the front lip without a hard highlight at the joint.
    z += .003 * ramp(.87, 1, v) * ramp(.83, .29, t)
    # The hood creases run just inboard of the lenses and fade before the badge.
    z += .006 * exp(-((t - ridge + .079) / .149) ** 2) * sin(pi * v)
    return z


def bonnet_depth(t):
    return .336 - .013 * ramp(.29, .56, t)


def upper(y, t, lift=0):
    """t runs from the roof centre to the cantrail or the wing's outer edge."""
    if y < COWL:
        v = (COWL - y) / (COWL - ENDS[0])
        edge = flank(y, belt(y))[0]
        z = bonnet_height(y, t)
        sweep = .235 * (1 - t * t) + (bonnet_depth(t) * sqrt(max(0, 1 - t ** 2.38)) - .235 * (1 - t * t)) * v ** 2
        return edge * t, y - sweep, z + lift
    if y > HATCH:
        v = (y - HATCH) / (ENDS[1] - HATCH)
        edge = mix(roof_width(HATCH), flank(y, belt(y))[0], v * (.88 + .12 * v))
        sweep = .095 * (1 - t * t) + (.306 * sqrt(max(0, 1 - t ** 3.4)) - .095 * (1 - t * t)) * v ** 1.85
        return edge * t, y + sweep, mix(crown(y), belt(y) + (rail(HATCH) - belt(HATCH)) * (1 - v), t * t + .38 * (t ** 6 - t * t) * (1 - v)) + lift
    bend = mix(-.235, .095, ramp(COWL, HATCH, y))
    return roof_width(y) * t, y + bend * (1 - t * t), mix(crown(y), rail(y), .62 * t * t + .38 * t ** 6) + lift


def window(y, v, lift=0):
    x = mix(flank(y, belt(y))[0], roof_width(y), v)
    return x + .016 * sin(pi * v) * ramp(.02, .22, rail(y) - belt(y)) + lift, y, mix(belt(y), rail(y), v)


def canopy(shell):
    steps = shell.steps
    for a, b, material, n in [(COWL, -.26, "windshield", 46),
                              (-.26, 1.18, "gloss_black_trim", 70), (1.18, HATCH, "rear_glass", 38),
                              (HATCH, 1.851, "rear_glass", 22), (1.851, ENDS[1], "paint", 22)]:
        if material == "paint":
            shell.grid(material, [[upper(y, sin(t)) for t in steps(0, pi / 2, 80)] for y in steps(a, b, n)], flip=True)
        else:
            for start, end, part, count in [(0, .90, material, 44), (.90, .925, BLACK, 4), (.925, 1, "paint", 8)]:
                def pane(y, t):
                    # The hatch glass pinches in and rounds off at the bottom corners.
                    narrow = .086 * ramp(1.68, 1.85, y) + .048 * ramp(1.813, 1.851, y)
                    return upper(y, t - narrow * (t / .925 if t < .925 else (1 - t) / .075))
                shell.grid(part, [[pane(y, t) for t in steps(start, end, count)] for y in steps(a, b, n)], flip=True)
    # The quarter panels run up into the tapering hatch.
    shell.patch("paint", lambda u, v: blend_point(flank(mix(HATCH, ENDS[1], u), belt(mix(HATCH, ENDS[1], u))),
                                                 upper(mix(HATCH, ENDS[1], u), 1), v), 40, 16)
    shell.tube(BLACK, [upper(1.851, t, .002) for t in steps(0, .799, 58)], .006)
    for y in (COWL, -.26, 1.18):
        shell.tube(BLACK, [upper(y, t, .002) for t in steps(0, .93, 70)], .006)
    # Pillars lean aft. The rear quarter glass sweeps upwards to a point.
    edges = [(-1.02, -1.02), (-.93, -.91), (.16, .265), (.281, .379), (1.027, 1.131),
             (1.094, 1.190), (1.55, 1.55), (1.68, 1.68)]
    for index, part in enumerate(("paint", "front_door_glass", BLACK, "rear_door_glass", BLACK, "rear_side_glass", "paint")):
        def point(u, v):
            lo, hi = edges[index], edges[index + 1]
            y = mix(mix(lo[0], lo[1], v), mix(hi[0], hi[1], v), u)
            return window(y, v)
        shell.patch(part, point, 52 if "glass" in part else 8, 22)
    for v in (0, 1):
        shell.tube(BLACK, [window(y, v, .001) for y in steps(-.95, 1.55 if v else 1.10, 140)], .011)
    shell.patch("paint", lambda u, v: window(1.10 + u * .45, v * u ** 3.1, .004), 36, 12)
    shell.tube(BLACK, [window(1.10 + u * .45, u ** 3.1, .006) for u in steps(0, 1, 44)], .009)
    # Dark inner door cards also keep the body colour from shining through the far window.
    shell.oval("cabin", (.781, .19, .891), (.037, 1.16, .198), .32, tilt=.13)
    shell.oval("cabin", (.697, 1.4, 1.107), (.06, .28, .168), .62, tilt=.20)
    # Dashboard, low interior tub, two rows of seats, wheel and mirror.
    shell.oval("cabin", (0, .26, .77), (.79, 1.51, .24), .35, mirror=False)
    shell.oval("cabin", (0, -.88, 1.022), (.75, .30, .055), .36, mirror=False)
    for y in (.13, .94):
        shell.oval("seat", (.39, y, 1.067), (.215, .09, .228), .46, tilt=.19)
        shell.oval("seat", (.39, y + .047, 1.31), (.105, .069, .112), .74, tilt=.12)
    shell.tube("cabin", [(.395 + .166 * cos(t), -.63 - .045 * sin(t), 1.087 + .156 * sin(t)) for t in steps(0, 2 * pi, 48)], .021, mirror=False)
    shell.tube(BLACK, [(0, -.56 + .011 * u, 1.333 + .15 * u) for u in steps(0, 1, 4)], .016, mirror=False)
    shell.oval(BLACK, (0, -.56, 1.333), (.115, .029, .041), .48, mirror=False)
    shell.oval("cabin", (0, -.635, 1.112), (.18, .018, .102), .27, mirror=False)


def blend_point(a, b, t):
    return tuple(mix(x, y, t) for x, y in zip(a, b))


# The lower lip, the concave band above the intake, and the convex blank nose.
nose = curve((.197, -2.31), (.227, -2.354), (.246, -2.3755), (.268, -2.355), (.30, -2.341),
             (.348, -2.335), (.381, -2.352), (.46, -2.359), (.511, -2.371),
             (.549, -2.375), (.59, -2.374), (.637, -2.371), (.695, -2.364))
tail = curve((.253, 2.248), (.375, 2.324), (.50, 2.354), (.595, 2.3755), (.69, 2.36),
             (.74, 2.317), (.939, 2.289), (.966, 2.336), (1.11, 2.301), (1.206, 2.306), (1.25, 2.331))


def bumper_crest(t):
    # The front face ends in a shallow arch, disappearing under each lamp.
    return .626 - .02 * t * t - .103 * ramp(.21, .76, t) ** 1.52


def endcap(z, t, rear=False, lift=0):
    y = ENDS[int(rear)]
    if rear:
        h = z - .097 * t * t * ramp(1.077, 1.25, z)
        depth = mix(tail(z) - y, .306 + .044 * ramp(.89, .54, z), ramp(.56, .92, t))
    else:
        # The apex of the bumper falls away to either side. Roll the blank
        # centre into the bonnet over a wider span towards the wheel arches.
        top = bonnet_height(y, t) - .695
        brow = bumper_crest(t)
        h = z + top * ramp(.52, .695, z)
        h += .030 * ramp(.37, .95, t) * ramp(.24, .416, z) * ramp(.56, .46, z) * (1 - t ** 24)
        depth = nose(z) - y
        corner = ramp(.50, .90, t)
        depth += .005 * corner * ramp(.38, .515, z)
        # Recess the side intakes between a curved lower lip and the
        # horizontal blade that continues inwards from the fog lamps.
        depth += .042 * ramp(.612, .945, t) * ramp(.261, .328, z) * ramp(.45, .405, z)
        depth -= .014 * ramp(.352, .407, z) * ramp(.478, .417, z) * ramp(.94, .54, t)
        # Sweep the bumper below the lamps back into the rounded quarters.
        a = sqrt(max(0, 1 - t ** 3.4))
        b = sqrt(max(0, 1 - t ** 2.38))
        # A tight radius at the crest, relaxing as it approaches the wing.
        span = .695 - brow
        u = max(0, (z - brow) / span)
        roll = u * (.48 + .52 * u ** 3)
        side = max(0, (z - .574) / .121) ** 2.6
        roll = mix(roll, side, ramp(.605, .878, t))
        depth = mix(depth, -bonnet_depth(t), roll)
        # A small convex return below the panel gap catches the studio strip.
        depth -= .0047 * sin(pi * u ** .75) ** 2 * ramp(.68, .27, t)
        sweep = mix(a, b, roll)
        return t * (flank(y, h)[0] + lift), y + (depth - lift) * sweep, h
    sweep = sqrt(max(0, 1 - t ** 3.4))
    return t * (flank(y, h)[0] + lift), y + (depth + lift) * sweep, h


def emblem(shell, point, rear=False):
    # Swept upper strokes and the tapering central stroke, fitted to each panel.
    for low, high in ((.008, .019), (.023, .027)):
        shell.patch("chrome", lambda u, v: point(.043 * u, mix(low, high, v) - .011 * u * u), 14, 2, flip=rear)
    shell.patch("chrome", lambda u, v: point((.0006 + .014 * v ** 2) * u, mix(-.042, .013, v)), 4, 10, flip=rear)


def fascias(shell):
    steps = shell.steps
    for rear, low, high in ((False, .24, .695), (True, .353, 1.25)):
        columns = [sin(a) for a in steps(0, pi / 2, 96)]
        if rear:
            rows = [[endcap(z, t, rear) for t in columns] for z in steps(low, high, 96)]
        else:
            def section(t):
                h = bumper_crest(t)
                return steps(low, h - .007, 66) + [h] + steps(h + .007, high, 24)
            rows = [[endcap(z, t) for z, t in zip(heights, columns)]
                    for heights in zip(*(section(t) for t in columns))]
            # A shared row keeps the normals continuous below the lights and
            # around the front corners, where the wings roll into the bumper.
            rows.pop()
            rows.extend([[upper(y, t) for t in columns] for y in steps(ENDS[0], COWL, 76)])
        shell.grid("paint", rows, flip=not rear)
        shell.grid("valance", [[endcap(z, sin(a), rear, .002) for a in steps(0, pi / 2, 76)]
                               for z in steps(.275 if rear else .197, low + .004, 12)], flip=not rear)
    # Sweep back from the lower fascia to the undertray between the wheels.
    shell.patch("valance", lambda u, v: blend_point(endcap(.275, u, True),
                (.818 * u, 1.66, .18), v), 52, 5)
    # Set the grille behind the projecting lip, with a painted surround and vertical dividers.
    def intake(u, v, lift):
        edge = .636 - .087 * v - .047 * v ** 6
        return endcap(.269 + .091 * v, u * edge, lift=lift)
    shell.patch(TRIM, lambda u, v: intake(u, v, .005), 60, 14)
    shell.patch("intake", lambda u, v: intake(.804 * u, v, .007), 42, 12)
    for v in steps(.105, .89, 4):
        shell.tube("grille", [intake(.831 * u, v, .009) for u in steps(0, 1, 36)], .002)
    for t in steps(.037, .797, 6):
        shell.tube("grille", [intake(t, v, .009) for v in steps(.01, .99, 8)], .003)
    shell.tube("paint", [intake(u, 1, .006) for u in steps(0, 1, 40)] +
               [intake(1, v, .006) for v in steps(.96, 0, 16)], .006)
    # The fog lamp wraps just around the corner. Recess the black return into the outer end.
    def fog(u, v, lift=.006):
        z = .426 - .025 * (1 - (1 - u) ** 6) + .018 * u + .052 * v * (1 - (1 - u) ** 6)
        return endcap(z, .633 + .337 * u, lift=lift)
    shell.patch(BLACK, fog, 54, 8)
    # Side blade tapers into the lip below the fog light.
    def duct(u, v):
        t = .90 + .07 * u ** .36 + .007 * v * (1 - u ** .36)
        return endcap(.28 + .155 * u, t - .017 * v * u, lift=.007)
    shell.patch(TRIM, duct, 22, 6)
    shell.patch("lamp_chrome", lambda u, v: fog(.13 + .834 * u, .22 + .516 * v, .009), 36, 4)
    shell.patch("amber", lambda u, v: fog(.029 + .104 * u, .075 + .841 * v, .011), 8, 4)
    shell.patch("lamp_silver", lambda u, v: fog(.143 + .398 * u, .462 + .082 * v, .011), 26, 3)
    for c in (.77, .855):
        shell.patch("projector", lambda u, v: fog(c + u * .065, .216 + .537 * v, .012), 6, 4)
    # The valance rolls under the bumper at the sides with a stepped central diffuser.
    def diffuser(u, v, lift):
        return endcap(.273 + .223 * v - .008 * u ** 5, u * (.823 - .052 * v - .162 * v ** 6), True, lift)
    shell.patch("valance", lambda u, v: diffuser(u, v, .005), 58, 24, flip=True)
    shell.tube(TRIM, [diffuser(u, 1, .007) for u in steps(0, 1, 40)] +
               [diffuser(1, v, .007) for v in steps(.98, .03, 28)], .007)
    shell.patch("black_metal", lambda u, v: endcap(.282 + .044 * v + .041 * ramp(.26, .47, u), u * .794, True, .012), 60, 8, flip=True)
    shell.patch("reflector", lambda u, v: endcap(.454 + .025 * v - .012 * u ** 4, .357 + .29 * u + .034 * v, True, .013), 24, 3, flip=True)
    shell.tube(TRIM, [endcap(.582 + .018 * u ** 8, .579 * u, True, .002) for u in steps(0, 1, 44)] +
               [endcap(.6 + .38 * u, .579 + .153 * sqrt(u), True, .002) for u in steps(0, 1, 45)], .003)
    emblem(shell, lambda x, z: endcap(1.087 + z, x / .90, True, .006), rear=True)
    emblem(shell, lambda x, z: upper(-1.965 + z * .89, x / .95, .004))
    # The front shut line rounds into the two long edges below the cowl.
    shell.tube(TRIM, [upper(-2.013 + .048 * u ** 4, .477 * u, .0007) for u in steps(0, 1, 48)] +
               [upper(-1.965 + .945 * u, .477 + .395 * u ** .87, .0007) for u in steps(0, 1, 72)], .00112)
    shell.tube(TRIM, [upper(2.022, t, .001) for t in steps(0, .81, 48)], .0017)


def lamps(shell):
    # Two rails swept over the wing, ending in a rounded outboard corner.
    # Cross-sections run from the lower chrome return to the upper eyebrow.
    bottom = ((0, .497, .067), (.03, .514, .053), (.19, .663, .037),
              (.44, .816, .048), (.58, .885, .052), (.67, .924, .067), (.88, .959, .183),
              (.96, .962, .251), (.99, .954, .285), (1, .949, .289))
    top = ((0, .497, .067), (.03, .510, .085), (.19, .607, .143),
           (.46, .743, .203), (.66, .834, .248), (.88, .902, .288),
           (.96, .931, .299), (.99, .942, .299), (1, .949, .289))

    def guide(points, axis):
        return curve(*((p[0], p[axis]) for p in points))
    lower_t, lower_y, upper_t, upper_y = (guide(points, axis) for points in (bottom, top) for axis in (1, 2))

    def head(u, v, depth=.002):
        t = mix(lower_t(u), upper_t(u), v)
        y = ENDS[0] + mix(lower_y(u), upper_y(u), v)
        x, y, z = upper(y, t)
        return x + .32 * depth, y - .55 * depth, z + .78 * depth

    shell.patch(BLACK, head, 64, 18)
    shell.patch("lamp_housing", lambda u, v: head(.025 + .953 * u, .097 + .819 * v, .0035), 64, 18)
    # The reflector bank sits in shadow under the brow. Each scallop
    # rolls back into the housing, leaving only its lower rim in the light.
    for k in range(5):
        def cup(u, v):
            t = .217 + .066 * k + .061 * u + .019 * v
            arc = sin(pi * u)
            return head(t, .333 - .038 * arc + .143 * v, .0056 - .0018 * arc * sin(pi * v))
        shell.patch("smoked_chrome", cup, 10, 6)

    def optic(u, v, radius, depth):
        a = u * 2 * pi
        return head(.675 + radius * v * cos(a), .365 + 1.65 * radius * v * sin(a), depth)
    shell.patch("smoked_chrome", lambda u, v: optic(u, v, .109, .006), 32, 4, flip=True)
    shell.patch("projector", lambda u, v: optic(u, v, .096, .0065 + .005 * (1 - v * v)), 32, 8, flip=True)

    # The two upper guides overlap in length but stay separated by a dark bevel.
    def light_pipe(path, samples, intensity):
        # A milky core with radiused, translucent-looking edges in a satin
        # channel. The outboard end narrows to meet the tip of the lens.
        def point(u, v, depth):
            t, base, width = path(u)
            return head(t, base + width * v, depth + .0015 * sin(pi * v))
        shell.patch("light_trim", lambda u, v: point(u, 1.17 * v - .085, .0065), samples, 8)
        # Diffusion falls off across the pipe and along its length. Sample it
        # on the same grid as the lens, including both mirrored sides.
        rows, values = [], []
        for u in shell.steps(0, 1, samples):
            row = []
            for v in shell.steps(0, 1, 10):
                row.append(point(u, v, .0075))
                values.append(intensity(u, v))
            rows.append(row)
        shell.grid("drl", rows)
        shell.light_output.extend(values * 2)

    def eyebrow(u):
        lower = .758 - .126 * sin(pi * u) - .322 * u ** 3
        return .432 + .538 * u, lower, .284 * sin(pi * u) ** .3

    def eyebrow_output(u, v):
        # A bright core inside a wider frosted guide.
        diffuse = exp(-((u - .49) / .55) ** 2 - ((v - .48) / .44) ** 2)
        core = exp(-((u - .393) / .256) ** 2 - ((v - .548) / .174) ** 2)
        return .053 + .098 * diffuse + .846 * core

    light_pipe(eyebrow, 52, eyebrow_output)

    def blade(u):
        lower = .505 + .305 * (1 - u) ** 2 - .089 * u ** 2
        return .233 + .53 * u, lower, .141 * sin(pi * u) ** .33
    light_pipe(blade, 44, lambda u, v: .037 + .228 * exp(-((u - .451) / .49) ** 2 - ((v - .5) / .35) ** 2))

    def lower_guide(u):
        lower = .183 + .17 * (1 - u) ** 4 - .131 * u ** 3
        thickness = (.16 * exp(-((u - .127) / .225) ** 2) + .064) * ramp(0, .073, u) ** .41 * ramp(1, .81, u) ** .52
        return .096 + .63 * u, lower, thickness

    def lower_output(u, v):
        # The narrow lower return is fed at its inboard end.
        feed = .159 + .442 * exp(-((u - .181) / .127) ** 2)
        return .034 + feed * exp(-((v - .31) / .316) ** 2) * (1 - .22 * u)

    light_pipe(lower_guide, 48, lower_output)
    shell.patch("head_lens", lambda u, v: head(u, v, .01 + .004 * sin(pi * v) * sin(pi * u)), 64, 20)
    # The outer lamp continues onto the quarter panel. A dark seam separates the hatch segment.
    def tail_light(u, v, lift=.008):
        upper_edge = .96 + .116 * (1 - (1 - u) ** 12) + .033 * u
        lower_edge = .956 - .036 * ramp(.223, .428, u) + .038 * u ** 10
        return endcap(mix(lower_edge, upper_edge, v), .45 + .55 * u, True, lift)
    shell.patch("tail_dark", tail_light, 90, 16, flip=True)
    shell.patch(BLACK, lambda u, v: tail_light(.088 + .744 * u, .207 + .509 * v, .011), 60, 8, flip=True)
    for row in (.336, .439, .542):
        shell.patch("lamp_silver", lambda u, v: tail_light(.103 + .649 * u, row + .047 * v, .013), 46, 3, flip=True)
    # One uninterrupted light guide. Sweep both edges through the bends
    # together to avoid overlapping pieces at the return.
    inner = ((0, .016, .144), (.12, .123, .737), (.54, .701, .738),
             (.619, .741, .679), (.756, .781, .274), (.808, .732, .232), (1, .425, .201))
    outer = ((0, .008, .154), (.12, .118, .866), (.54, .737, .866),
             (.619, .800, .739), (.756, .852, .215), (.808, .802, .106), (1, .425, .089))

    iu, iv, ou, ov = (guide(points, axis) for points in (inner, outer) for axis in (1, 2))
    shell.patch("tail_red", lambda u, v: tail_light(mix(iu(u), ou(u), v), mix(iv(u), ov(u), v), .016), 108, 5, flip=True)
    shell.patch(TRIM, lambda u, v: tail_light(.446 + .014 * u + .024 * v, v, .02), 3, 12, flip=True)
    shell.patch("tail_outer_lens", lambda u, v: tail_light(u, v, .026), 90, 16, flip=True)
    def quarter_lens(u, v, lift):
        return flank(1.758 + .267 * u, 1.106 - .148 * u + v * .142 * u, lift)
    shell.patch("tail_dark", lambda u, v: quarter_lens(u, v, .008), 32, 12)
    shell.patch("tail_red_2", lambda u, v: quarter_lens(.086 + .914 * u, .613 + .18 * v, .011), 28, 5)
    shell.patch("tail_outer_lens", lambda u, v: quarter_lens(u, v, .014 + .012 * u ** 3), 32, 12)


def trim(shell, performance):
    steps = shell.steps
    for divider in (-.948, .24, 1.113):
        def seam(t):
            y = divider + (.19 * (1 - t) if divider > 1 else -.044 * sin(pi * t))
            if divider > 1:
                y -= .34 * ramp(.62, .29, t)
            return flank(y, mix(sill(y), belt(y), t), .0015)
        seam_points = [seam(t) for t in steps(0, 1, 96)]
        shell.tube(TRIM, [p for p in seam_points if min((p[1] - a) ** 2 + max(0, p[2] - .356) ** 2 for a in AXLES) > ARCH ** 2], .0026)
    for y in (.038, 1.012):
        def handle(u, v):
            at = y + .21 * (u - .5)
            return flank(at, belt(at) - .126 + .011 * u + .019 * v + .016 * v * ramp(.64, .87, u), .004)
        shell.patch("black_metal", handle, 24, 4)
        shell.tube(BLACK, [handle(u, 0) for u in steps(0, 1, 22)], .003)
    # Short bumper split under the lens, wrapping into the wheel opening.
    shell.tube(TRIM, [upper(-1.948 + .014 * t, .923 + .077 * t, .0016) for t in steps(0, 1, 16)] +
               [flank(-1.934 + .192 * t, belt(-1.934) - .066 * t ** 1.55, .0014) for t in steps(0, 1, 18)], .0012)
    shell.patch(BLACK, lambda u, v: flank(-1.151 + .152 * u, .876 - .052 * sin(pi * u) * v, .007), 24, 5)
    shell.oval("projector", (.931, -1.093, .851), (.012, .029, .015))
    # A stalk that grows out of the sail panel. Sweep an asymmetric cap out
    # towards the tip and recess the mirror in a black surround on the rear.
    shell.patch(BLACK, lambda u, v: window(-.962 + .25 * u, .018 + .89 * (1 - u) ** 1.7 * v, .006), 22, 6)
    shell.tube(TRIM, [(.804 + .175 * u, -.786 + .079 * u, 1.087 + .02 * u) for u in steps(0, 1, 14)], .019)
    def mirror(u, v, layer):
        x = .869 + .1955 * u
        span = (1 - (2 * u - 1) ** 4) ** .38
        y = -.702 + .087 * u
        base = 1.115 + .012 * u
        high = (.125 - .056 * u ** 1.65) * span
        if layer == "face":
            return x, y + .047 * span, base + high * v
        if layer == "base":
            return x, y + span * (.047 - .138 * v), base - span * (.017 + .017 * sin(pi * v))
        angle = pi * .5 * v
        return x, y + span * (.047 - .138 * cos(angle) ** .6), base + high * sin(angle) ** .78
    shell.patch("paint", lambda u, v: mirror(u, v, "cap"), 40, 18)
    shell.patch(BLACK, lambda u, v: mirror(u, v, "face"), 40, 8, flip=True)
    shell.patch(BLACK, lambda u, v: mirror(u, v, "base"), 40, 10, flip=True)
    shell.patch(BLACK, lambda u, v: blend_point(mirror(u, 0, "cap"), mirror(u, 1, "base"), v), 40, 3)
    shell.patch(BLACK, lambda u, v: blend_point(mirror(u, 0, "face"), mirror(u, 0, "base"), v), 40, 3, flip=True)
    def silver(u, v):
        x, y, z = mirror(.046 + .903 * u, .064 + .854 * v, "face")
        return x, y + .002, z
    shell.patch("mirror", silver, 32, 8, flip=True)
    if performance:
        shell.patch("spoiler", lambda u, v: upper(1.968 + .057 * v + .037 * (1 - v) * u ** 9, u * .811, .002 + (.002 + .017 * v) * (1 - u ** 8)), 66, 10)
        shell.tube("spoiler", [upper(2.024, t, .003 + .009 * (1 - (t / .811) ** 8)) for t in steps(0, .811, 62)], .008)


def build(paint, performance, detail=1.0):
    shell = Shell(detail)
    flanks(shell)
    canopy(shell)
    fascias(shell)
    lamps(shell)
    trim(shell, performance)
    shell.finish(paint)
    surface = details.Surface([bpy.data.objects["paint"]])
    location, normal = surface.hit(Vector((-.465, 3, .757)), Vector((0, -1, 0)))
    details.badge(surface, location, normal, bpy.data.materials["chrome"],
                  M.simple("badge_underline", (.65, .012, .018)) if performance else None)
    details.rear_plate(bpy.data.materials[TRIM], M.simple("plate", (.34, .38, .42)), bpy.data.materials["black_metal"])
    ring = M.simple("sensor_ring", (.01, .01, .011))
    # Both bumper sets share the paint. The renderer hides these rings on the Performance.
    for side in (-1, 1):
        details.sensors(surface, [(x, .56) for x in (-.69, -.28, .28, .69)], Vector((0, side, 0)), ring)
