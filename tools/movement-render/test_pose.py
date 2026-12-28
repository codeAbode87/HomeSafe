"""Rig and packed target tests, plus skin tests when the sculpt is installed. Run with Blender --python-exit-code 1 -P tools/movement-render/test_pose.py."""

import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import figure
import lifts
import muscles
import pictures
import pose
import sculpted


class RigTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        figure.clear_scene()
        cls.rig = sculpted.skeleton()

    def setUp(self):
        pose.rest(self.rig)

    def test_degenerate_targets_keep_bone_lengths(self):
        root = Vector((0, 0, 0))
        for target in (root, (0, 0, -0.5), (0, 0, -2)):
            for pole in ((0, 0, -1), (0, 0, 0)):
                joint, end = pose.fold(root, target, 0.4, 0.35, pole)
                self.assertAlmostEqual((joint - root).length, 0.4, places=5)
                self.assertAlmostEqual((end - joint).length, 0.35, places=5)

    def test_plant_pivots_about_contact_without_moving_other_leg(self):
        rig = self.rig
        lifts.trunk(rig, (0, 0, pose.floor(rig) + 0.65), 10)
        contact = Vector((0.135, 0.345, rig.data.bones["ball_l"].head_local.z))
        other = rig.pose.bones["foot_r"].tail.copy()
        previous = pose.floor(rig)
        for heel in (0, 15, 30, 45, 60):
            actual = pose.plant(rig, "l", contact, (0, -1, 0), heel=heel)
            self.assertLess((actual - contact).length, 1e-5)
            self.assertEqual(rig.pose.bones["foot_r"].tail, other)
            self.assertGreater(rig.pose.bones["foot_l"].head.z, previous)
            previous = rig.pose.bones["foot_l"].head.z

    def test_lunge_contacts_hold_through_the_whole_rep(self):
        # The hanging weights need a mesh for collision checks. The legs need only the rig.
        with patch.object(lifts, "hang"):
            contacts = {}
            for frame in range(lifts.KEY_FRAMES):
                lifts.lunge(self.rig, frame / (lifts.KEY_FRAMES - 1), {})
                for bone in ("ball_l", "ball_r", "foot_r"):
                    at = self.rig.pose.bones[bone].head
                    self.assertLess((at - contacts.setdefault(bone, at.copy())).length, 1e-5, (frame, bone))

    def test_one_arm_can_raise_diagonally_without_moving_the_other(self):
        rig = self.rig
        other = rig.pose.bones["hand_r"].tail.copy()
        shoulder = rig.pose.bones["upperarm_l"].head.copy()
        lifts.raise_arm(rig, 1, "l", plane=45, degrees=90, reach=0.5)
        raised = rig.pose.bones["upperarm_l"].head
        line = rig.pose.bones["hand_l"].head - raised
        self.assertGreater(raised.z, shoulder.z)
        self.assertAlmostEqual(line.length, 0.5, places=5)
        self.assertAlmostEqual(line.x, -line.y, places=5)
        self.assertAlmostEqual(line.z, 0.0, places=5)
        self.assertEqual(rig.pose.bones["hand_r"].tail, other)

    def test_touching_surfaces_keep_their_own_weights_without_the_model(self):
        # Vertices 1 and 2 touch, but only 2 is connected to the elbow.
        points = np.array([(0.10, 0, 1.19), (0.18, 0, 1.19), (0.18, 0, 1.19), (0.26, 0, 1.19)])
        edges = np.array([(0, 1), (1, 0), (2, 3), (3, 2)])
        names = ["spine_03", "upperarm_l", "clavicle_l", "upperarm_r", "clavicle_r"]
        weights = np.tile([0.5, 0.5, 0.0, 0.0, 0.0], (4, 1))
        sculpted.shoulder_weights(weights, names, points, edges, np.ones(4))
        np.testing.assert_allclose(weights[:, 1], [0, 0, 1, 1])
        np.testing.assert_allclose(weights.sum(axis=1), 1)

    def test_label_stays_on_the_visible_shoulder(self):
        head = "DELTOID_ANTERIOR"
        left, right = (head, "l"), (head, "r")
        fields = {left: np.ones(1), right: np.ones(1)}
        points = {left: np.array([0]), right: np.array([0])}
        seen = (np.array([True]), np.array([0.5]), np.array([0.2]))
        hidden = (np.array([False]), *seen[1:])
        with patch.object(lifts, "SKIN") as skin:
            skin.positions = np.zeros((1, 3))
            frames = [{left: seen, right: seen}, {left: seen, right: hidden}]
            anchors = lifts.labelled(points, fields, frames, {head: muscles.PRIME})
        self.assertEqual(anchors, {left: [(0.5, 0.2), (0.5, 0.2)]})

    def test_both_sides_are_kept_when_they_take_turns_in_view(self):
        head = "BICEPS_LONG"
        left, right = (head, "l"), (head, "r")
        fields = {left: np.ones(1), right: np.ones(1)}
        points = {left: np.array([0]), right: np.array([0])}
        seen = (np.array([True]), np.array([0.4]), np.array([0.2]))
        hidden = (np.array([False]), *seen[1:])
        with patch.object(lifts, "SKIN") as skin:
            skin.positions = np.zeros((1, 3))
            frames = [{left: seen, right: hidden}, {left: hidden, right: seen}]
            anchors = lifts.labelled(points, fields, frames, {head: muscles.PRIME})
        self.assertEqual(anchors, {left: [(0.4, 0.2), None], right: [None, (0.4, 0.2)]})

    def test_flat_pad_hides_the_target_between_its_corners(self):
        sight = lifts.Sight.__new__(lifts.Sight)
        sight.through = np.eye(4)
        sight.eye = np.array([0, 0, 2])
        sight.positions = np.array([[0, 0, 0], [0.6, 0, 0], [0, 0, 1.1]])
        sight.normals = np.array([[0, 0, 1]] * 3)
        pad = [(-0.2, -0.2, 1), (0.2, -0.2, 1), (0.2, 0.2, 1), (-0.2, 0.2, 1)]
        sight.surface = BVHTree.FromPolygons(pad, [(0, 1, 2, 3)])
        seen, _, _ = sight.shows(np.arange(3))
        np.testing.assert_array_equal(seen, [False, True, True])

    def test_target_moves_to_exposed_skin_then_disappears_under_the_pad(self):
        key = ("ADDUCTOR_MAGNUS", "l")
        x = np.arange(1, 8) / 10
        exposed = np.ones(7, dtype=bool)
        frames = [{key: (mask, x, x)} for mask in (exposed, x > 0.4, ~exposed, exposed)]
        with patch.object(lifts, "SKIN") as skin:
            skin.positions = np.column_stack([x, x, x])
            track = lifts.labelled({key: np.arange(7)}, {key: np.ones(7)}, frames, {key[0]: muscles.PRIME})[key]
        self.assertGreater(track[1][0], 0.4)
        self.assertIsNone(track[2])
        self.assertIsNotNone(track[3])

    def test_targets_require_the_correct_paint_in_the_current_tile(self):
        key = ("BICEPS_LONG", "r")
        point = (np.array([True]), np.array([0.5]), np.array([0.5]))
        sheet = np.zeros((50, 50, 3))
        sheet[:10, :10, 1] = 1.0
        sheet[:10, 10:20, 0] = 1.0
        frames = lifts.painted_points([{key: point}] * 2, {key[0]: muscles.PRIME}, sheet, 0, 0, lifts.SIZE)
        self.assertFalse(frames[0][key][0][0])
        self.assertTrue(frames[1][key][0][0])

    def test_each_camera_set_has_a_muscle_map(self):
        self.assertEqual(set(lifts.LIFTS), set(muscles.WORK))
        for name, (_, _, views) in lifts.LIFTS.items():
            self.assertTrue(views, name)
            self.assertTrue(muscles.WORK[name].keys() <= muscles.HEADS.keys(), name)
        fields = {("VASTUS_LATERALIS", side): 1 for _, side in lifts.SIDES}
        self.assertEqual(muscles.working_fields(fields, "squat"), fields)
        self.assertEqual(muscles.working_fields(fields, "lunge"), {("VASTUS_LATERALIS", "r"): 1})


class PackedTargetsTest(unittest.TestCase):
    def test_every_callout_points_to_its_roles_highlight(self):
        root = Path(__file__).resolve().parents[2] / "resources/src/commonMain/composeResources/files/movement"
        clips = json.loads((Path(__file__).parent / "talktofit/lifts.json").read_text())
        paths = [root / kind / model / "anchors.json" for kind in clips for model in ("male", "female")]
        self.assertEqual(set(root.glob("*/*/anchors.json")), set(paths))
        for path in paths:
            sheet = pictures.load(str(path.with_name("muscle.webp")))
            size = len(sheet) // lifts.SHEET_COLUMNS
            for i, frame in enumerate(json.loads(path.read_text())):
                row, col = divmod(i, lifts.SHEET_COLUMNS)
                tile = sheet[row * size:(row + 1) * size, col * size:(col + 1) * size]
                for target in frame:
                    if target["role"] == muscles.STABILIZER:
                        continue  # No callout in the app.
                    channel = {muscles.PRIME: 0, muscles.SYNERGIST: 1}[target["role"]]
                    x, y = int(target["x"] * size), int(target["y"] * size)
                    # Allow one pixel for coordinate rounding and some loss from WebP compression.
                    patch = tile[max(0, y - 1):y + 2, max(0, x - 1):x + 2, channel]
                    self.assertGreaterEqual(patch.max(), 0.15, (path.relative_to(root), i, target))


@unittest.skipUnless(sculpted.available(), "Needs the Blender Studio sculpt")
class ShoulderSkinTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        figure.clear_scene()
        body, cls.rig = figure.build_figure()
        cls.skin = muscles.Skin(body, cls.rig)

    def setUp(self):
        pose.rest(self.rig)

    def test_raising_the_arms_does_not_widen_the_ribs(self):
        # A fixed trunk isolates the deformation from any deliberate body lean.
        x, _, z = self.skin.positions.T
        height = z + sculpted.RIG_Z
        ribs = (np.abs(x) > 0.08) & (np.abs(x) < 0.18) & (height > 1.0) & (height < 1.17)
        self.assertGreater(ribs.sum(), 1000)
        for plane in (11, 45, 87):
            for degrees in (4, 30, 60, 88):
                for sign, side in lifts.SIDES:
                    lifts.raise_arm(self.rig, sign, side, plane, degrees, reach=0.5)
                posed, _ = self.skin.posed(ribs)
                self.assertLess(np.max(np.abs(posed[:, 0] - x[ribs])), 0.003, (plane, degrees))

    def test_fold_follows_only_the_lifting_arm(self):
        keys = self.skin.body.data.shape_keys.key_blocks
        previous = 0.0
        for degrees in (35, 55, 75, 88):
            lifts.raise_arm(self.rig, 1, "l", plane=11, degrees=degrees, reach=0.5)
            self.skin.posed()
            self.assertGreater(keys["Raise.l"].value, previous)
            self.assertAlmostEqual(keys["Raise.r"].value, 0.0, places=5)
            previous = keys["Raise.l"].value
        self.assertGreater(previous, 0.85)

    def test_lean_and_arm_roll_do_not_trigger_a_raise(self):
        lifts.trunk(self.rig, self.rig.data.bones["pelvis"].head_local, 65)
        arm = self.rig.pose.bones["upperarm_l"]
        arm.rotation_mode = "XYZ"
        arm.rotation_euler.y = 1.2
        self.skin.posed()
        self.assertAlmostEqual(self.skin.body.data.shape_keys.key_blocks["Raise.l"].value, 0, places=5)


if __name__ == "__main__":
    result = unittest.main(argv=[__file__], exit=False).result
    if not result.wasSuccessful():
        raise RuntimeError("Rig tests failed")
