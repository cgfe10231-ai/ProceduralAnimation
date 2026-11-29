"""Task 7D-2 geometric Jacobian contracts for Blender Headless."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import math
from pathlib import Path
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import bpy
from mathutils import Euler, Matrix, Quaternion, Vector

from src.motion.body_kinematics import (
    BodyKinematicsTracker,
    compute_body_geometric_jacobians,
    sample_body_pose_snapshot,
)
from src.motion.rigid_link import DEMPSTER_WINTER_15_SEGMENT_MODEL
from src.rig.arm_ik import set_arm_ik_influence
from src.rig.builder import BONE_HIERARCHY
from tests import verify_task7d1_joint_space_contract as joint_space_fixture
from tests.verify_task7d1_joint_space_contract import (
    PLAYGROUND_BLEND,
    _prepare_controlled_playground_scene,
    _sha256_file,
)


AXES = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
AXIS_NAMES = ("X", "Y", "Z")
ZERO = (0.0, 0.0, 0.0)
STEP = 1e-3
FD_TOLERANCE = 2e-3
GEOMETRY_TOLERANCE = 1e-6


# [INTRODUCED 2026-11-29T15:43:55+08:00]
# TASK: 7D-2
# FUNCTION: TestTask7D2GeometricJacobians
# PURPOSE: Compare the geometric Jacobians to analytical and finite-difference references.
# REASON: Prepare the twelve frozen Task 7D-2 checks on the existing training rig.
class TestTask7D2GeometricJacobians(unittest.TestCase):
    def setUp(self):
        rig = _prepare_controlled_playground_scene()
        self.arm = rig["armature"]
        self.root = rig["root"]
        self.mass = DEMPSTER_WINTER_15_SEGMENT_MODEL
        self.sample = self._sample()

    def _sample(self, *, include_joint_space=True):
        """Sample the fixture's evaluated geometry without changing the scene."""
        return sample_body_pose_snapshot(
            self.arm,
            self.root,
            frame=bpy.context.scene.frame_current,
            include_joint_space=include_joint_space,
        )

    def _pose_root_and_pelvis(self):
        """Set nonzero three-axis Root and pelvis poses through the fixture's transforms."""
        self.root.rotation_mode = "QUATERNION"
        self.root.rotation_quaternion = Euler((0.06, -0.04, 0.11), "XYZ").to_quaternion()
        pelvis = self.arm.pose.bones["pelvis"]
        pelvis.rotation_mode = "QUATERNION"
        pelvis.rotation_quaternion = Euler((0.10, 0.06, -0.13), "XYZ").to_quaternion()
        bpy.context.view_layer.update()
        return self._sample()

    def _assert_vector(self, actual, expected, tolerance=GEOMETRY_TOLERANCE):
        """Compare vectors using Euclidean distance in world coordinates."""
        self.assertEqual(len(actual), 3)
        self.assertEqual(len(expected), 3)
        self.assertLessEqual(math.dist(actual, expected), tolerance, (actual, expected))

    def _angular_difference(self, minus, plus):
        """Convert the relative spatial orientation over a centered interval to angular velocity."""
        increment = (plus @ minus.inverted()).normalized()
        if increment.w < 0:
            increment.negate()
        imaginary = Vector((increment.x, increment.y, increment.z))
        sin_half = imaginary.length
        if sin_half == 0.0:
            return Vector(ZERO)
        return imaginary * (math.atan2(sin_half, increment.w) / (STEP * sin_half))

    def _assert_rotation_branch(self, bone_name, included_bones, *, require_linear=False):
        """Compare branch response against explicit anatomical membership."""
        columns, jv, jw, _ = compute_body_geometric_jacobians(self.sample)
        bone_world = Matrix(self.sample.bone_world_matrices[bone_name])
        segments_in_branch = {
            segment.segment_id for segment in self.mass.segments if segment.bone_name in included_bones
        }
        if require_linear:
            self.assertTrue(segments_in_branch)
        for segment in self.mass.segments:
            sid = segment.segment_id
            for index, axis_name in enumerate(AXIS_NAMES):
                column = columns.index(("JOINT_ROTATION", bone_name, axis_name))
                with self.subTest(bone=bone_name, segment=sid, axis=axis_name):
                    if sid in segments_in_branch:
                        axis = bone_world.to_3x3().col[index]
                        offset = Vector(self.sample.segment_positions[sid]) - bone_world.translation
                        self._assert_vector(jv[sid][column], axis.cross(offset))
                        self._assert_vector(jw[sid][column], axis)
                    else:
                        self.assertEqual(jv[sid][column], ZERO)
                        self.assertEqual(jw[sid][column], ZERO)
        if require_linear:
            for sid in segments_in_branch:
                self.assertTrue(any(
                    math.dist(jv[sid][columns.index(("JOINT_ROTATION", bone_name, axis))], ZERO)
                    > GEOMETRY_TOLERANCE for axis in AXIS_NAMES
                ), (bone_name, sid))

    # [INTRODUCED 2026-11-29T15:43:55+08:00]
    # TASK: 7D-2
    # FUNCTION: test_t01_column_order_and_segment_layout
    # PURPOSE: Verify all column labels and the dimensions of every Jacobian.
    # REASON: Freeze the geometric coordinate order for subsequent momentum mapping.
    def test_t01_column_order_and_segment_layout(self):
        columns, jv, jw, jc = compute_body_geometric_jacobians(self.sample)
        expected = tuple(
            (kind, node, axis)
            for kind, node in (
                ("ROOT_TRANSLATION", "CharacterRoot"),
                ("ROOT_ROTATION", "CharacterRoot"),
                ("PELVIS_TRANSLATION", "pelvis"),
                *(("JOINT_ROTATION", bone) for bone in BONE_HIERARCHY if bone != "root"),
            )
            for axis in AXIS_NAMES
        )
        self.assertEqual(columns, expected)
        self.assertEqual(len(columns), 63)
        self.assertEqual(len(set(columns)), 63)
        self.assertFalse(any(node == "root" for _, node, _ in columns))
        segment_ids = {segment.segment_id for segment in self.mass.segments}
        self.assertEqual(len(segment_ids), 15)
        self.assertEqual(set(jv), segment_ids)
        self.assertEqual(set(jw), segment_ids)
        for jacobian in (*jv.values(), *jw.values(), jc):
            self.assertIsInstance(jacobian, tuple)
            self.assertEqual(len(jacobian), 63)
            self.assertTrue(all(isinstance(column, tuple) and len(column) == 3 for column in jacobian))

    # [INTRODUCED 2026-11-29T15:43:55+08:00]
    # TASK: 7D-2
    # FUNCTION: test_t02_root_translation_is_world_basis
    # PURPOSE: Check that floating-base translations act identically on all segment positions.
    # REASON: Cover T02 in the frozen verification plan.
    def test_t02_root_translation_is_world_basis(self):
        _, jv, jw, jc = compute_body_geometric_jacobians(self.sample)
        for sid in jv:
            self.assertEqual(jv[sid][:3], AXES)
            self.assertEqual(jw[sid][:3], (ZERO,) * 3)
        for actual, axis in zip(jc[:3], AXES):
            self._assert_vector(actual, axis)

    # [INTRODUCED 2026-11-29T15:43:55+08:00]
    # TASK: 7D-2
    # FUNCTION: test_t03_root_rotation_with_full_spatial_pose
    # PURPOSE: Check the spatial rotation convention independently of the current Root orientation.
    # REASON: Cover T03 in the frozen verification plan.
    def test_t03_root_rotation_with_full_spatial_pose(self):
        snapshot = self._pose_root_and_pelvis()
        self.assertGreater(min(map(abs, snapshot.root_orientation_euler_deg)), 1.0)
        _, jv, jw, jc = compute_body_geometric_jacobians(snapshot)
        pivot = Vector(snapshot.root_position)
        for index, axis in enumerate(AXES, start=3):
            direction = Vector(axis)
            for sid, point in snapshot.segment_positions.items():
                self._assert_vector(jv[sid][index], direction.cross(Vector(point) - pivot))
                self.assertEqual(jw[sid][index], axis)
            self._assert_vector(jc[index], direction.cross(Vector(snapshot.com_world) - pivot))

    # [INTRODUCED 2026-11-29T15:43:55+08:00]
    # TASK: 7D-2
    # FUNCTION: test_t04_pelvis_translation_uses_parent_rest_axes
    # PURPOSE: Distinguish the pelvis parent-rest translation frame from its rotated frame.
    # REASON: Cover T04 in the frozen verification plan.
    def test_t04_pelvis_translation_uses_parent_rest_axes(self):
        snapshot = self._pose_root_and_pelvis()
        _, jv, jw, _ = compute_body_geometric_jacobians(snapshot)
        pelvis = self.arm.pose.bones["pelvis"]
        parent_rest_world = self.arm.matrix_world @ pelvis.parent.matrix @ (
            pelvis.parent.bone.matrix_local.inverted() @ pelvis.bone.matrix_local
        )
        rest_axes = parent_rest_world.to_3x3()
        rotated_axes = (self.arm.matrix_world @ pelvis.matrix).to_3x3()
        for index in range(3):
            self.assertGreater(math.dist(rest_axes.col[index], rotated_axes.col[index]), 0.01)
            for sid in jv:
                self._assert_vector(jv[sid][6 + index], rest_axes.col[index])
                self.assertEqual(jw[sid][6 + index], ZERO)

    # [INTRODUCED 2026-11-29T15:43:55+08:00]
    # TASK: 7D-2
    # FUNCTION: test_t05_arm_rotation_stays_in_its_branch
    # PURPOSE: Check the isolation of the left and right anatomical arm chains.
    # REASON: Cover T05 in the frozen verification plan.
    def test_t05_arm_rotation_stays_in_its_branch(self):
        for side in ("L", "R"):
            for joint, branch in (
                ("shoulder", ("shoulder", "upper_arm", "forearm", "hand")),
                ("forearm", ("forearm", "hand")),
                ("hand", ("hand",)),
            ):
                self._assert_rotation_branch(
                    f"{joint}.{side}", {f"{bone}.{side}" for bone in branch}, require_linear=True,
                )

    # [INTRODUCED 2026-11-29T15:43:55+08:00]
    # TASK: 7D-2
    # FUNCTION: test_t06_spine_rotation_affects_upper_body_only
    # PURPOSE: Check that trunk rotation propagates to its upper-body descendants.
    # REASON: Cover T06 in the frozen verification plan.
    def test_t06_spine_rotation_affects_upper_body_only(self):
        self._assert_rotation_branch(
            "spine",
            {"spine", "neck", "head"}
            | {f"{bone}.{side}" for side in ("L", "R") for bone in ("shoulder", "upper_arm", "forearm", "hand")},
        )

    # [INTRODUCED 2026-11-29T15:43:55+08:00]
    # TASK: 7D-2
    # FUNCTION: test_t07_leg_rotations_include_own_segment_and_descendants
    # PURPOSE: Check that leg joints affect both the attached mass and downstream segments.
    # REASON: Cover T07 in the frozen verification plan.
    def test_t07_leg_rotations_include_own_segment_and_descendants(self):
        bone_names = {segment.bone_name for segment in self.mass.segments}
        for side in ("L", "R"):
            for joint, branch in (
                ("thigh", ("thigh", "shin", "foot")),
                ("shin", ("shin", "foot")),
                ("foot", ("foot",)),
            ):
                name = f"{joint}.{side}"
                self.assertIn(name, bone_names)
                self._assert_rotation_branch(
                    name, {f"{bone}.{side}" for bone in branch}, require_linear=True,
                )

    # [INTRODUCED 2026-11-29T15:43:55+08:00]
    # TASK: 7D-2
    # FUNCTION: test_t08_centered_differences_for_all_63_columns
    # PURPOSE: Check every column against recomposed poses that use only the measured geometry.
    # REASON: Cover T08 in the frozen verification plan.
    def test_t08_centered_differences_for_all_63_columns(self):
        snapshot = self._pose_root_and_pelvis()
        columns, jv, jw, jc = compute_body_geometric_jacobians(snapshot)
        parents = {
            bone.name: bone.parent.name if bone.parent else None for bone in self.arm.pose.bones
        }
        world = {name: Matrix(rows) for name, rows in snapshot.bone_world_matrices.items()}
        local = {
            name: world[parent].inverted() @ world[name] if parent else world[name].copy()
            for name, parent in parents.items()
        }
        points = {
            s.segment_id: world[s.bone_name].inverted() @ Vector(snapshot.segment_positions[s.segment_id])
            for s in self.mass.segments
        }
        pivot = Vector(snapshot.root_position)
        pelvis_rest = Matrix(snapshot.bone_rest_parent_matrices["pelvis"]).to_3x3()
        expected_columns = [
            (kind, node, axis)
            for kind, node in (
                ("ROOT_TRANSLATION", "CharacterRoot"),
                ("ROOT_ROTATION", "CharacterRoot"),
                ("PELVIS_TRANSLATION", "pelvis"),
                *(("JOINT_ROTATION", bone) for bone in BONE_HIERARCHY if bone != "root"),
            )
            for axis in AXIS_NAMES
        ]
        self.assertEqual(tuple(expected_columns), columns)
        def weighted_center(positions):
            return Vector(tuple(
                math.fsum(s.mass_ratio * positions[s.segment_id][i] for s in self.mass.segments)
                for i in range(3)
            ))

        for column, (kind, node, axis_name) in enumerate(expected_columns):
            axis = Vector(AXES[AXIS_NAMES.index(axis_name)])
            evaluations = []
            for delta in (-STEP, STEP):
                increments = dict(local)
                if kind == "ROOT_TRANSLATION":
                    increments["root"] = Matrix.Translation(axis * delta) @ local["root"]
                elif kind == "ROOT_ROTATION":
                    increments["root"] = (
                        Matrix.Translation(pivot) @ Matrix.Rotation(delta, 4, axis)
                        @ Matrix.Translation(-pivot) @ local["root"]
                    )
                elif kind == "PELVIS_TRANSLATION":
                    increments["pelvis"] = Matrix.Translation((pelvis_rest @ axis) * delta) @ local["pelvis"]
                else:
                    increments[node] = local[node] @ Matrix.Rotation(delta, 4, axis)

                moved = {}
                for name in BONE_HIERARCHY:
                    parent = parents[name]
                    moved[name] = moved[parent] @ increments[name] if parent else increments[name]
                positions = {s.segment_id: moved[s.bone_name] @ points[s.segment_id] for s in self.mass.segments}
                evaluations.append((moved, positions))

            (minus, pos_minus), (plus, pos_plus) = evaluations
            for segment in self.mass.segments:
                sid = segment.segment_id
                bone = segment.bone_name
                with self.subTest(column=columns[column], segment=sid):
                    self._assert_vector(jv[sid][column], (pos_plus[sid] - pos_minus[sid]) / (2 * STEP), FD_TOLERANCE)
                    self._assert_vector(
                        jw[sid][column],
                        self._angular_difference(minus[bone].to_quaternion(), plus[bone].to_quaternion()),
                        FD_TOLERANCE,
                    )

            with self.subTest(column=columns[column], measurement="CoM"):
                self._assert_vector(
                    jc[column], (weighted_center(pos_plus) - weighted_center(pos_minus)) / (2 * STEP), FD_TOLERANCE,
                )

    # [INTRODUCED 2026-11-29T15:43:55+08:00]
    # TASK: 7D-2
    # FUNCTION: test_t09_centered_differences_on_real_fk_arm
    # PURPOSE: Compare local quaternion perturbations against the evaluated fixture instead of a detached model.
    # REASON: Cover T09 in the frozen verification plan.
    def test_t09_centered_differences_on_real_fk_arm(self):
        set_arm_ik_influence(self.arm, "BOTH", 0.0)
        arm = self.arm.pose.bones["upper_arm.L"]
        arm.rotation_mode = "QUATERNION"
        base = Euler((0.12, -0.08, 0.16), "XYZ").to_quaternion()
        arm.rotation_quaternion = base
        bpy.context.view_layer.update()
        snapshot = self._sample()
        self.assertEqual(snapshot.joint_control_modes[arm.name], "ARM_FK_CANDIDATE")
        columns, jv, jw, _ = compute_body_geometric_jacobians(snapshot)

        for axis, axis_name in zip(AXES, AXIS_NAMES):
            column = columns.index(("JOINT_ROTATION", arm.name, axis_name))
            try:
                arm.rotation_quaternion = base @ Quaternion(axis, -STEP)
                bpy.context.view_layer.update()
                minus = self._sample()
                arm.rotation_quaternion = base @ Quaternion(axis, STEP)
                bpy.context.view_layer.update()
                plus = self._sample()
            finally:
                arm.rotation_quaternion = base
                bpy.context.view_layer.update()

            for sid in snapshot.segment_positions:
                with self.subTest(axis=axis_name, segment=sid):
                    displacement = Vector(plus.segment_positions[sid]) - Vector(minus.segment_positions[sid])
                    self._assert_vector(jv[sid][column], displacement / (2 * STEP), FD_TOLERANCE)
                    observed = self._angular_difference(
                        Quaternion(minus.segment_orientations[sid]), Quaternion(plus.segment_orientations[sid]),
                    )
                    self._assert_vector(jw[sid][column], observed, FD_TOLERANCE)

    # [INTRODUCED 2026-11-29T15:43:55+08:00]
    # TASK: 7D-2
    # FUNCTION: test_t10_com_mass_weighting_and_total_mass_invariance
    # PURPOSE: Check that mass fractions determine the center-of-mass mapping.
    # REASON: Cover T10 in the frozen verification plan.
    def test_t10_com_mass_weighting_and_total_mass_invariance(self):
        columns, jv, _, jc = compute_body_geometric_jacobians(self.sample, self.mass)
        for column, label in enumerate(columns):
            expected = tuple(
                math.fsum(s.mass_ratio * jv[s.segment_id][column][i] for s in self.mass.segments)
                for i in range(3)
            )
            with self.subTest(column=label):
                self._assert_vector(jc[column], expected)
        scaled = replace(self.mass, total_mass_kg=self.mass.total_mass_kg * 2.5)
        self.assertEqual(compute_body_geometric_jacobians(self.sample, scaled)[3], jc)

    # [INTRODUCED 2026-11-29T15:43:55+08:00]
    # TASK: 7D-2
    # FUNCTION: test_t11_invalid_snapshot_contracts_are_rejected
    # PURPOSE: Check the rejection paths for absent, incompatible, and inconsistent geometry.
    # REASON: Cover T11 in the frozen verification plan.
    def test_t11_invalid_snapshot_contracts_are_rejected(self):
        snapshot = self.sample
        sid = next(iter(snapshot.segment_positions))
        matrices = dict(snapshot.bone_world_matrices)
        matrices.pop("head")
        wrong_rest = {**snapshot.bone_rest_parent_matrices, "head": ((1.0, 0.0),)}
        invalid = (
            ("legacy", self._sample(include_joint_space=False), "Joint-space snapshot"),
            ("missing matrix", replace(snapshot, bone_world_matrices=matrices), "joint geometry"),
            ("wrong parent", replace(snapshot, bone_parent_names={**snapshot.bone_parent_names, "head": "pelvis"}),
             "joint geometry"),
            ("invalid matrix", replace(snapshot, bone_rest_parent_matrices=wrong_rest), "joint transform"),
            ("non-finite segment", replace(snapshot, segment_positions={
                **snapshot.segment_positions, sid: (0.0, math.nan, 0.0),
            }), "segment position"),
            ("non-finite root", replace(snapshot, root_position=(math.inf, 0.0, 0.0)), "Root or CoM"),
            ("segment identity", replace(snapshot, segment_positions={
                key: value for key, value in snapshot.segment_positions.items() if key != sid
            }), "Segment position identity"),
            ("inconsistent CoM", replace(snapshot, com_world=(
                snapshot.com_world[0] + 0.1, *snapshot.com_world[1:],
            )), "whole-body CoM"),
        )
        for label, candidate, message in invalid:
            with self.subTest(case=label), self.assertRaisesRegex(ValueError, message):
                compute_body_geometric_jacobians(candidate)

        # [INTRODUCED 2026-11-29T15:47:47+08:00]
        # TASK: 7D-2 FIX-1 BUG-01
        # FUNCTION: test_t11_invalid_snapshot_contracts_are_rejected
        # PURPOSE: Exercise non-rigid input rejection for both transform maps.
        # REASON: Cover scaling, reflection, shear, and invalid homogeneous rows.
        for field_name in (
            "bone_world_matrices",
            "bone_rest_parent_matrices",
        ):
            for row, col, value in (
                (0, 0, 1.2),
                (0, 0, -1.0),
                (0, 1, 0.2),
                (3, 0, 0.1),
            ):
                with self.subTest(
                    field=field_name,
                    entry=(row, col, value),
                ):
                    matrix = Matrix.Identity(4)
                    matrix[row][col] = value
                    candidate = replace(
                        snapshot,
                        **{
                            field_name: {
                                **getattr(snapshot, field_name),
                                "head": tuple(map(tuple, matrix)),
                            }
                        },
                    )
                    with self.assertRaisesRegex(
                        ValueError, "Non-rigid joint transform"
                    ):
                        compute_body_geometric_jacobians(candidate)

    # [INTRODUCED 2026-11-29T15:43:55+08:00]
    # TASK: 7D-2
    # FUNCTION: test_t12_read_only_geometry_with_reserved_ik
    # PURPOSE: Check read-only behavior and preserve the distinction between geometry and control authority.
    # REASON: Cover T12 in the frozen verification plan.
    def test_t12_read_only_geometry_with_reserved_ik(self):
        source_hash = _sha256_file(PLAYGROUND_BLEND)
        set_arm_ik_influence(self.arm, "L", 1.0)
        tracker = BodyKinematicsTracker(self.arm, self.root)
        committed = tracker.sample_and_update(0.0, frame=bpy.context.scene.frame_current, include_joint_space=True)
        snapshot = committed.pose
        before = deepcopy(snapshot)
        scene_before = joint_space_fixture.TestTask7D1JointSpaceContract._scene_state(self)
        tracker_before = deepcopy(tracker._history)
        modes_before = (
            snapshot.joint_control_modes["shoulder.L"],
            snapshot.joint_control_modes["upper_arm.L"],
            snapshot.joint_control_modes["forearm.L"],
            snapshot.joint_control_modes["hand.L"],
        )
        self.assertEqual(modes_before, ("ARM_IK_RESERVED",) * 4)
        self.assertGreater(snapshot.limb_constraint_influences["hand_L"]["ik"], 0.0)

        columns, _, jw, _ = compute_body_geometric_jacobians(snapshot)

        for name in ("shoulder.L", "upper_arm.L", "forearm.L", "hand.L"):
            for axis in AXIS_NAMES:
                self.assertIn(("JOINT_ROTATION", name, axis), columns)
        hand = next(s.segment_id for s in self.mass.segments if s.bone_name == "hand.L")
        self.assertAlmostEqual(math.dist(jw[hand][columns.index(("JOINT_ROTATION", "hand.L", "X"))], ZERO), 1.0, delta=1e-6)
        self.assertEqual(snapshot, before)
        self.assertEqual(joint_space_fixture.TestTask7D1JointSpaceContract._scene_state(self), scene_before)
        self.assertEqual(tracker._history, tracker_before)
        self.assertIs(tracker._history[0], committed)
        self.assertIs(tracker._prev_snapshot, snapshot)
        self.assertIs(tracker._prev_velocity, committed.velocity)
        self.assertEqual(_sha256_file(PLAYGROUND_BLEND), source_hash)


if __name__ == "__main__":
    argv = [sys.argv[0]]
    if "--" in sys.argv:
        argv.extend(sys.argv[sys.argv.index("--") + 1:])
    unittest.main(argv=argv, verbosity=2)
