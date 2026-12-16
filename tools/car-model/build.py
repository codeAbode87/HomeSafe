# Construct the original Model Y body and wheels in metres, facing -Y, with the ground at Z=0.
# blender -b --factory-startup --python tools/car-model/build.py -- <out.blend> <blue|red>
import math
import os
import sys
from dataclasses import replace

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import materials as M  # noqa: E402
import wheels  # noqa: E402
import body  # noqa: E402

TRACK = {"front": 1.646, "rear": 1.630}
FRONT_AXLE, REAR_AXLE = body.AXLES
HANDED = {"blue": 1.0, "red": -1.0}

PAINTS = {
    "blue": dict(color=(0.004, 0.014, 0.115), flake_color=(0.035, 0.11, 0.52), flake_amount=0.3),
    "red": dict(color=(0.30, 0.004, 0.009), flake_color=(0.75, 0.05, 0.04), flake_amount=0.28),
}


def add_wheels(car, detail=1.0):
    mats = [
        M.simple("rim", (0.075, 0.075, 0.08), roughness=0.42, metallic=0.5) if car == "blue" else M.simple("rim", (0.012, 0.012, 0.013), roughness=0.46, metallic=0.2),
        M.simple("rubber", (0.016, 0.016, 0.017), roughness=0.72),
        M.simple("disc", (0.3, 0.3, 0.31), roughness=0.45, metallic=1.0),
        M.simple("caliper", (0.55, 0.012, 0.018), roughness=0.3, coat=1.0) if car == "blue" else M.simple("caliper", (0.03, 0.03, 0.032), roughness=0.4),
        M.simple("hub", (0.05, 0.05, 0.053) if car == "blue" else (0.012, 0.012, 0.013), roughness=0.4, metallic=0.5),
        M.simple("rim_lip", (0.012, 0.012, 0.013), roughness=0.25, coat=0.5),
        M.simple("tyre_lettering", (0.03, 0.03, 0.03), roughness=0.42),
        M.simple("rim_recess", (0.016, 0.017, 0.019), roughness=0.34, metallic=0.6),
    ]
    spec = wheels.UBERTURBINE if car == "blue" else wheels.INDUCTION
    objs = []
    for side in (-1, 1):  # the car's right (-X) and left
        for axle, y in (("front", FRONT_AXLE), ("rear", REAR_AXLE)):
            # 275/35R21 at the rear has 7 mm more sidewall than 255/35R21 at the front.
            rear = car == "blue" and axle == "rear"
            wheel = replace(spec, tyre_width=0.275, tyre_radius=0.363) if rear else spec
            track = TRACK[axle] if car == "blue" else 1.636
            # The same part on both sides, so a right wheel is turned round, not mirrored: its blades
            # sweep the same way as the left's when each is seen from outside.
            handed = HANDED[car]
            obj = wheels.build(wheel, f"wheel_{axle}_{'right' if side < 0 else 'left'}", mats, detail=detail, handed=handed, brake_angle=math.pi if rear else 0.0)
            obj.location = (side * (track / 2), y, wheel.tyre_radius)
            if side < 0:
                obj.rotation_euler = (0.0, math.pi, 0.0)
            objs.append(obj)
    return objs


def build_scene(car, mobile=False):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    # The shared body includes both trims. CarScene hides the parts each car lacks.
    body.build(M.paint("paint", **PAINTS[car]), performance=car == "blue", detail=.66 if mobile else 1)
    add_wheels(car, detail=.3 if mobile else 1)


def main():
    out, car = sys.argv[sys.argv.index("--") + 1:]
    build_scene(car)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(out))


if __name__ == "__main__":
    main()
