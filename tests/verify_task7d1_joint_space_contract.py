"""Frozen 7D-1 joint-space contract checks for Blender Headless."""
from __future__ import annotations

from dataclasses import fields, replace
import math
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import bpy
from mathutils import Euler, Matrix, Quaternion, Vector

from src.rig.ik import KNEE_REST_Z, POLE_FORWARD_OFFSET
from src.motion import body_kinematics as kinematics
from src.motion.body_kinematics import (
    BodyKinematicsTracker,
    BodyPoseSnapshot,
    sample_body_pose_from_controller_result,
    sample_body_pose_snapshot,
)
from src.motion.joint_limits import DEFAULT_HUMANOID_ROM_MODEL
from src.motion.kinematic_bridge import KinematicBridgeExecutor, KinematicPlannedPose, PlannedFootTarget
from src.motion.rigid_link import DEMPSTER_WINTER_15_SEGMENT_MODEL
from src.rig.arm_ik import ARM_IK_CONSTRAINT_NAMES, HAND_ROT_CONSTRAINT_NAMES, set_arm_ik_influence
from src.rig.builder import BONE_HIERARCHY
from src.rig.foot_contact import lock_foot_contact, unlock_foot_contact
from src.rig.ik import ANKLE_REST_Z, FOOT_ROT_CONSTRAINT_NAMES, HIP_X_OFFSET, IK_CONSTRAINT_NAMES
from tests.verify_task7b3_environment_hand_integration import (
    PLAYGROUND_BLEND, _prepare_controlled_playground_scene, _sha256_file,
)


JOINT_FIELDS = (
    "bone_world_matrices", "bone_rest_parent_matrices", "bone_parent_names",
    "joint_allowed_dofs", "limb_constraint_influences", "joint_control_modes",
)


# [INTRODUCED 2026-11-29T15:21:32+08:00]
# TASK: 7D-1
# FUNCTION: _ReadOverride
# PURPOSE: Inject bad read-only inputs without writing an invalid RNA matrix to Blender.
# REASON: Exercise admission errors on real fixture data with one explicit fault at a time.
class _ReadOverride:
    def __init__(self, target, **overrides):
        self._target = target
        self._overrides = overrides

    def __getattr__(self, name):
        if name in self._overrides:
            return self._overrides[name]
        return getattr(self._target, name)


# [INTRODUCED 2026-11-29T15:21:32+08:00]
# TASK: 7D-1
# FUNCTION: TestTask7D1JointSpaceContract
# PURPOSE: Verify the opt-in contract against evaluated Blender geometry and existing control interfaces.
# REASON: Cover T01–T18 without introducing a parallel rig, solver, or acceptance scene.
class TestTask7D1JointSpaceContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source_hash = _sha256_file(PLAYGROUND_BLEND)
        cls.addClassCleanup(cls.assert_source_unchanged)

    @classmethod
    def assert_source_unchanged(cls):
        if _sha256_file(PLAYGROUND_BLEND) != cls.source_hash:
            raise AssertionError("The source training playground changed")

    def setUp(self):
        self.rig = _prepare_controlled_playground_scene()
        self.arm = self.rig["armature"]
        self.root = self.rig["root"]
        self.root.location = (0.0, -8.0, 0.0)
        bpy.context.view_layer.update()

    def _sample(self, **overrides):
        """Use the public sampler on the already evaluated fixture or one injected read."""
        options = dict(
            armature_obj=self.arm, root_obj=self.root, time_sec=0.25,
            frame=bpy.context.scene.frame_current, include_joint_space=True,
        )
        options.update(overrides)
        return sample_body_pose_snapshot(**options)

    def _solve(self, **overrides):
        """Use the accepted 7C quaternion fixture geometry through the production Bridge."""
        bridge = KinematicBridgeExecutor(
            self.arm, self.root, environment=self.rig["query"], default_fps=self.rig["config"].fps,
        )
        targets = dict(pelvis_location=(0.0, -0.03, 0.0))
        targets.update(overrides)
        result = bridge.execute_frame(KinematicPlannedPose(
            frame=1, time_seconds=0.0,
            root_position=tuple(self.root.location),
            foot_L=PlannedFootTarget((-HIP_X_OFFSET, -8.0, ANKLE_REST_Z)),
            foot_R=PlannedFootTarget((HIP_X_OFFSET, -8.0, ANKLE_REST_Z)),
            **targets,
        ))
        self.assertTrue(result.success, result.unmet_constraints)
        return result.wbc_result

    def _assert_matrix(self, actual, expected, tolerance=1e-6):
        """Compare every element to a Blender reference matrix."""
        self.assertEqual(len(actual), 4)
        for row in range(4):
            self.assertEqual(len(actual[row]), 4)
            for col in range(4):
                self.assertAlmostEqual(actual[row][col], expected[row][col], delta=tolerance)

    def _scene_state(self):
        """Capture authored scene state and evaluated transforms before and after sampling."""
        objects = {}
        for obj in bpy.data.objects:
            animation = obj.animation_data
            curves = []
            action = animation.action if animation is not None else None
            if action is not None and animation.action_slot is not None:
                for layer in action.layers:
                    for strip in layer.strips:
                        channelbag = strip.channelbag(animation.action_slot)
                        if channelbag is not None:
                            curves.extend((curve.data_path, curve.array_index,
                                           tuple(tuple(key.co) for key in curve.keyframe_points))
                                          for curve in channelbag.fcurves)
            objects[obj.name] = (obj.as_pointer(), tuple(map(tuple, obj.matrix_world)),
                                 action.as_pointer() if action else None, tuple(curves))
        bones = {
            bone.name: (bone.as_pointer(), tuple(map(tuple, bone.matrix)), tuple(map(tuple, bone.matrix_basis)),
                        tuple((c.as_pointer(), c.name, c.type, c.influence, c.mute) for c in bone.constraints))
            for bone in self.arm.pose.bones
        }
        resources = tuple(tuple((x.name, x.as_pointer()) for x in collection)
                          for collection in (bpy.data.actions, bpy.data.armatures, bpy.data.collections,
                                             bpy.data.meshes, bpy.data.materials))
        scene = bpy.context.scene
        return scene.frame_current, scene.frame_subframe, objects, bones, resources

    # [INTRODUCED 2026-11-29T15:25:53+08:00]
    # TASK: 7D-1
    # FUNCTION: test_t01_historical_snapshot_and_positional_construction
    # PURPOSE: Check that legacy fields and positional snapshot construction keep their existing behavior.
    # REASON: Cover T01 in the frozen 7D-1 acceptance plan.
    def test_t01_historical_snapshot_and_positional_construction(self):
        implicit = sample_body_pose_snapshot(self.arm, self.root, 0.25, 1)
        explicit = self._sample(frame=1, include_joint_space=False)
        self.assertEqual(implicit, explicit)
        old_names = [f.name for f in fields(BodyPoseSnapshot) if f.name not in JOINT_FIELDS]
        self.assertEqual(BodyPoseSnapshot(*(getattr(implicit, n) for n in old_names)), implicit)
        self.assertTrue(all(getattr(implicit, name) is None for name in JOINT_FIELDS))
        extended = self._sample(frame=1)
        self.assertEqual(tuple(getattr(implicit, n) for n in old_names),
                         tuple(getattr(extended, n) for n in old_names))

    # [INTRODUCED 2026-11-29T15:25:53+08:00]
    # TASK: 7D-1
    # FUNCTION: test_t02_ordered_canonical_rig_and_actual_parents
    # PURPOSE: Check canonical order and actual rig parents for all nineteen bones.
    # REASON: Cover T02 in the frozen 7D-1 acceptance plan.
    def test_t02_ordered_canonical_rig_and_actual_parents(self):
        snapshot = self._sample()
        self.assertEqual(len(snapshot.bone_parent_names), 19)
        for mapping in (snapshot.bone_parent_names, snapshot.bone_world_matrices,
                        snapshot.bone_rest_parent_matrices, snapshot.joint_allowed_dofs,
                        snapshot.joint_control_modes):
            self.assertEqual(tuple(mapping), tuple(BONE_HIERARCHY))
        for name, parent in snapshot.bone_parent_names.items():
            actual_parent = self.arm.pose.bones[name].parent
            self.assertEqual(parent, actual_parent.name if actual_parent is not None else None)
            self.assertEqual(parent, BONE_HIERARCHY[name])

    # [INTRODUCED 2026-11-29T15:25:53+08:00]
    # TASK: 7D-1
    # FUNCTION: test_t03_world_matrices_match_the_evaluated_rig
    # PURPOSE: Compare every stored world matrix against the evaluated Blender rig.
    # REASON: Cover T03 in the frozen 7D-1 acceptance plan.
    def test_t03_world_matrices_match_the_evaluated_rig(self):
        snapshot = self._sample()
        for bone in self.arm.pose.bones:
            self._assert_matrix(snapshot.bone_world_matrices[bone.name], self.arm.matrix_world @ bone.matrix)

    # [INTRODUCED 2026-11-29T15:25:53+08:00]
    # TASK: 7D-1
    # FUNCTION: test_t04_nonzero_root_roll_pitch_and_yaw_through_wbc
    # PURPOSE: Exercise roll, pitch and yaw through the existing production Bridge and WBC.
    # REASON: Cover T04 in the frozen 7D-1 acceptance plan.
    def test_t04_nonzero_root_roll_pitch_and_yaw_through_wbc(self):
        angles = (0.02, -0.03, 0.04)
        q = Euler(angles, "XYZ").to_quaternion()
        self._solve(root_orientation_quat_world=tuple(q))
        snapshot = self._sample()
        self.assertLess(1.0 - abs(Quaternion(snapshot.root_orientation_quat).dot(q)), 1e-6)
        self.assertGreater(min(abs(v) for v in snapshot.root_orientation_euler_deg), 0.5)
        for bone in self.arm.pose.bones:
            self._assert_matrix(snapshot.bone_world_matrices[bone.name], self.arm.matrix_world @ bone.matrix)
        yaw_only = Euler((0, 0, angles[2]), "XYZ").to_matrix().to_4x4()
        observed = Matrix(snapshot.bone_world_matrices["root"]).to_3x3()
        alternative = (yaw_only @ self.root.matrix_world.inverted() @ self.arm.matrix_world
                       @ self.arm.pose.bones["root"].matrix).to_3x3()
        self.assertGreater(max(abs(observed[i][j] - alternative[i][j])
                               for i in range(3) for j in range(3)), 1e-3)

    # [INTRODUCED 2026-11-29T15:25:53+08:00]
    # TASK: 7D-1
    # FUNCTION: test_t05_rest_parent_matrices_restore_the_rest_hierarchy
    # PURPOSE: Reconstruct the rest hierarchy from actual parent-relative transforms.
    # REASON: Cover T05 in the frozen 7D-1 acceptance plan.
    def test_t05_rest_parent_matrices_restore_the_rest_hierarchy(self):
        snapshot = self._sample()
        restored = {}
        for name, parent in snapshot.bone_parent_names.items():
            local = Matrix(snapshot.bone_rest_parent_matrices[name])
            rest = self.arm.data.bones[name].matrix_local
            if parent is None:
                self._assert_matrix(local, rest)
                restored[name] = local
            else:
                self._assert_matrix(local, self.arm.data.bones[parent].matrix_local.inverted() @ rest)
                restored[name] = restored[parent] @ local
            self._assert_matrix(restored[name], rest)

    # [INTRODUCED 2026-11-29T15:25:53+08:00]
    # TASK: 7D-1
    # FUNCTION: test_t06_joint_origin_and_right_handed_world_basis
    # PURPOSE: Check world-space joint origins and right-handed local rotation bases.
    # REASON: Cover T06 in the frozen 7D-1 acceptance plan.
    def test_t06_joint_origin_and_right_handed_world_basis(self):
        world = self._sample().bone_world_matrices
        for bone in self.arm.pose.bones:
            matrix = Matrix(world[bone.name])
            self.assertLess((matrix.translation - self.arm.matrix_world @ bone.head).length, 1e-6)
            basis = matrix.to_3x3()
            actual = (self.arm.matrix_world @ bone.matrix).to_3x3()
            for i in range(3):
                self.assertLess((basis.col[i] - actual.col[i]).length, 1e-6)
                self.assertAlmostEqual(basis.col[i].length, 1.0, delta=1e-6)
                self.assertAlmostEqual(basis.col[i].dot(basis.col[(i + 1) % 3]), 0.0, delta=1e-6)
            self.assertLess((basis.col[0].cross(basis.col[1]) - basis.col[2]).length, 1e-6)

    # [INTRODUCED 2026-11-29T15:25:53+08:00]
    # TASK: 7D-1
    # FUNCTION: test_t07_pelvis_location_and_self_rotated_axes_are_distinct
    # PURPOSE: Verify that pelvis translation uses its parent and rest axes.
    # REASON: Cover T07 in the frozen 7D-1 acceptance plan.
    def test_t07_pelvis_location_and_self_rotated_axes_are_distinct(self):
        pelvis = self.arm.pose.bones["pelvis"]
        pelvis.rotation_mode = "XYZ"
        pelvis.rotation_euler = Euler((0.09, -0.04, 0.12), "XYZ")
        bpy.context.view_layer.update()
        first = self._sample()
        parent_frame = Matrix(first.bone_world_matrices[first.bone_parent_names["pelvis"]])
        rest_frame = Matrix(first.bone_rest_parent_matrices["pelvis"])
        translation_basis = (parent_frame @ rest_frame).to_3x3()
        pelvis_basis = Matrix(first.bone_world_matrices["pelvis"]).to_3x3()
        self.assertGreater((translation_basis.col[0] - pelvis_basis.col[0]).length, 0.01)
        delta = Vector((0.01, 0.0, 0.0))
        pelvis.location += delta
        bpy.context.view_layer.update()
        actual = (Matrix(self._sample().bone_world_matrices["pelvis"]).translation
                  - Matrix(first.bone_world_matrices["pelvis"]).translation)
        self.assertLess((actual - translation_basis @ delta).length, 1e-6)
        self.assertGreater((actual - pelvis_basis @ delta).length, 1e-4)

    # [INTRODUCED 2026-11-29T15:25:53+08:00]
    # TASK: 7D-1
    # FUNCTION: test_t08_current_rom_specs_cover_anatomical_joints
    # PURPOSE: Compare anatomical DoFs directly with the current ROM model.
    # REASON: Cover T08 in the frozen 7D-1 acceptance plan.
    def test_t08_current_rom_specs_cover_anatomical_joints(self):
        model = DEFAULT_HUMANOID_ROM_MODEL
        dofs = self._sample(joint_model=model).joint_allowed_dofs
        self.assertEqual(len(model.joints), 17)
        self.assertEqual(dofs["root"], ())
        self.assertEqual(dofs["pelvis"], ())
        for name, spec in model.joints.items():
            self.assertEqual(dofs[name], spec.allowed_dofs)
        for side in ("L", "R"):
            for role in ("shin", "forearm", "shoulder", "thigh"):
                name = f"{role}.{side}"
                self.assertEqual(dofs[name], model.get_spec(name).allowed_dofs)

    # [INTRODUCED 2026-11-29T15:25:53+08:00]
    # TASK: 7D-1
    # FUNCTION: test_t09_bilateral_arm_candidates_follow_real_influences
    # PURPOSE: Measure bilateral arm constraint weights and candidate modes.
    # REASON: Cover T09 in the frozen 7D-1 acceptance plan.
    def test_t09_bilateral_arm_candidates_follow_real_influences(self):
        for left, right in ((0.0, 0.0), (1.0, 0.0), (0.0, 1.0), (1.0, 1.0), (0.35, 0.6)):
            with self.subTest(left=left, right=right):
                for side, weight in (("L", left), ("R", right)):
                    set_arm_ik_influence(self.arm, side, weight)
                bpy.context.view_layer.update()
                snapshot = self._sample()
                for side, weight in (("L", left), ("R", right)):
                    self.assertEqual(set(snapshot.limb_constraint_influences[f"hand_{side}"]), {"ik", "rotation"})
                    for measured in snapshot.limb_constraint_influences[f"hand_{side}"].values():
                        self.assertAlmostEqual(measured, weight, delta=1e-6)
                    wanted = "ARM_IK_RESERVED" if weight else "ARM_FK_CANDIDATE"
                    for role in ("shoulder", "upper_arm", "forearm", "hand"):
                        self.assertEqual(snapshot.joint_control_modes[f"{role}.{side}"], wanted)
        set_arm_ik_influence(self.arm, "BOTH", 0.0)
        for side in ("L", "R"):
            rotation = self.arm.pose.bones[f"hand.{side}"].constraints[HAND_ROT_CONSTRAINT_NAMES[side]]
            rotation.influence = 0.25
            bpy.context.view_layer.update()
            snapshot = self._sample()
            self.assertEqual(snapshot.limb_constraint_influences[f"hand_{side}"], {"ik": 0.0, "rotation": 0.25})
            self.assertEqual(snapshot.joint_control_modes[f"shoulder.{side}"], "ARM_IK_RESERVED")
            rotation.mute = True
            bpy.context.view_layer.update()
            snapshot = self._sample()
            self.assertEqual(snapshot.limb_constraint_influences[f"hand_{side}"]["rotation"], 0.0)
            self.assertEqual(snapshot.joint_control_modes[f"shoulder.{side}"], "ARM_FK_CANDIDATE")

    # [INTRODUCED 2026-11-29T15:25:53+08:00]
    # TASK: 7D-1
    # FUNCTION: test_t10_legs_reserved_in_stance_and_swing
    # PURPOSE: Verify leg reservation in both locked stance and unlocked swing.
    # REASON: Cover T10 in the frozen 7D-1 acceptance plan.
    def test_t10_legs_reserved_in_stance_and_swing(self):
        for side, x in (("L", -HIP_X_OFFSET), ("R", HIP_X_OFFSET)):
            lock_foot_contact(
                self.arm, side, (x, -8.0, 0.0),
                target_rotation_deg=(0.0, 0.0, 0.0),
                pole_world_xyz=tuple(bpy.data.objects['CharacterRoot'].matrix_world @ Vector(
                    ((-1.0 if side == 'L' else 1.0) * HIP_X_OFFSET, POLE_FORWARD_OFFSET, KNEE_REST_Z),
                )),
                ankle_target_world_xyz=tuple(Vector((x, -8.0, 0.0)) + Vector((0.0, 0.0, ANKLE_REST_Z))),
            )
            bpy.context.view_layer.update()
            stance = self._sample()
            self.assertTrue(stance.contacts[f"foot_{side}"])
            unlock_foot_contact(self.arm, side)
            bpy.context.view_layer.update()
            swing = self._sample()
            self.assertFalse(swing.contacts[f"foot_{side}"])
            for snapshot in (stance, swing):
                self.assertEqual(set(snapshot.limb_constraint_influences),
                                 {"foot_L", "foot_R", "hand_L", "hand_R"})
                for role in ("thigh", "shin", "foot"):
                    self.assertEqual(snapshot.joint_control_modes[f"{role}.{side}"], "LEG_IK_RESERVED")
            ik = self.arm.pose.bones[f"shin.{side}"].constraints[IK_CONSTRAINT_NAMES[side]]
            rotation = self.arm.pose.bones[f"foot.{side}"].constraints[FOOT_ROT_CONSTRAINT_NAMES[side]]
            self.assertEqual(swing.limb_constraint_influences[f"foot_{side}"], {
                "ik": 0.0 if ik.mute else ik.influence,
                "rotation": 0.0 if rotation.mute else rotation.influence,
            })

    # [INTRODUCED 2026-11-29T15:25:53+08:00]
    # TASK: 7D-1
    # FUNCTION: test_t11_missing_unknown_and_wrong_type_constraints
    # PURPOSE: Reject wrong constraint types and report missing or unknown control channels.
    # REASON: Cover T11 in the frozen 7D-1 acceptance plan.
    def test_t11_missing_unknown_and_wrong_type_constraints(self):
        for requested in ("missing_ik", "missing_rotation", "unknown_active", "wrong_type"):
            with self.subTest(requested=requested):
                self.setUp()
                set_arm_ik_influence(self.arm, "BOTH", 0.0)
                if requested in ("missing_ik", "wrong_type"):
                    constraints = self.arm.pose.bones["forearm.L"].constraints
                    name = ARM_IK_CONSTRAINT_NAMES["L"]
                else:
                    constraints = self.arm.pose.bones["hand.L"].constraints
                    name = HAND_ROT_CONSTRAINT_NAMES["L"]
                if requested != "unknown_active":
                    constraints.remove(constraints[name])
                if requested == "wrong_type":
                    constraints.new("LIMIT_ROTATION").name = name
                elif requested == "unknown_active":
                    constraints.new("LIMIT_ROTATION").use_limit_x = True
                bpy.context.view_layer.update()
                original = tuple((c.name, c.type) for c in constraints)
                if requested == "wrong_type":
                    with self.assertRaisesRegex(ValueError, "constraint type"):
                        self._sample()
                else:
                    snapshot = self._sample()
                    self.assertEqual(snapshot.joint_control_modes["hand.L"], "UNRESOLVED")
                    if requested.startswith("missing_"):
                        self.assertIsNone(snapshot.limb_constraint_influences["hand_L"][requested.removeprefix("missing_")])
                self.assertEqual(tuple((c.name, c.type) for c in constraints), original)

    # [INTRODUCED 2026-11-29T15:25:53+08:00]
    # TASK: 7D-1
    # FUNCTION: test_t12_reject_bad_topology_geometry_root_and_rom
    # PURPOSE: Reject invalid topology, root identity, transforms and ROM coverage.
    # REASON: Cover T12 in the frozen 7D-1 acceptance plan.
    def test_t12_reject_bad_topology_geometry_root_and_rom(self):
        actual = self.arm.pose.bones
        bones = {bone.name: bone for bone in actual}
        for names, override in (
            ({k: v for k, v in bones.items() if k != "hand.L"}, "BONE_HIERARCHY"),
            ({**bones, "extra": _ReadOverride(bones["head"], name="extra")}, "BONE_HIERARCHY"),
            ({**bones, "head": _ReadOverride(bones["head"], parent=bones["root"])}, "Unexpected parent"),
        ):
            class BoneView(dict):
                def __iter__(self):
                    return iter(self.values())
            arm = _ReadOverride(self.arm, pose=_ReadOverride(self.arm.pose, bones=BoneView(names)))
            with self.assertRaisesRegex(ValueError, override):
                self._sample(armature_obj=arm)
        with self.assertRaisesRegex(ValueError, "CharacterRoot"):
            self._sample(root_obj=self.arm)
        for key, value in (
            ((0, 0), math.nan), ((0, 3), math.inf), ((1, 1), 1.2),
            ((0, 0), -1.0), ((0, 1), 0.15), ((1, 1), 0.0), ((3, 0), 0.01),
        ):
            with self.subTest(matrix_entry=key, value=value):
                matrix = Matrix.Identity(4)
                matrix[key[0]][key[1]] = value
                with self.assertRaisesRegex(ValueError, "finite|orthonormal|homogeneous"):
                    self._sample(armature_obj=_ReadOverride(self.arm, matrix_world=matrix))
        with self.assertRaisesRegex(ValueError, "4x4"):
            self._sample(armature_obj=_ReadOverride(self.arm, matrix_world=Matrix.Identity(3)))
        model = DEFAULT_HUMANOID_ROM_MODEL
        reduced = replace(model, joints={name: joint for name, joint in model.joints.items() if name != "shin.L"})
        with self.assertRaisesRegex(ValueError, "ROM specification"):
            self._sample(joint_model=reduced)

    # [INTRODUCED 2026-11-29T15:25:53+08:00]
    # TASK: 7D-1
    # FUNCTION: test_t13_reuse_authoritative_wbc_com_and_contacts
    # PURPOSE: Check that joint-space sampling reuses the existing WBC measurements.
    # REASON: Cover T13 in the frozen 7D-1 acceptance plan.
    def test_t13_reuse_authoritative_wbc_com_and_contacts(self):
        solved = self._solve()
        assigned = {"hand_L": True, "hand_R": False, "foot_L": True, "foot_R": False}
        with patch.object(kinematics, "compute_whole_body_com", wraps=kinematics.compute_whole_body_com) as compute:
            baseline = self._sample(com_result=solved.com_result, contacts_override=assigned, include_joint_space=False)
            snapshot = self._sample(com_result=solved.com_result, contacts_override=assigned)
            wrapped = sample_body_pose_from_controller_result(
                solved, 0.25, bpy.context.scene.frame_current, self.arm, self.root, include_joint_space=True,
            )
            compute.assert_not_called()
        self.assertEqual(snapshot.contacts, assigned)
        self.assertEqual(snapshot.com_world, tuple(solved.com_result.com_world))
        self.assertEqual(wrapped.com_world, snapshot.com_world)
        self.assertEqual(wrapped.bone_world_matrices, snapshot.bone_world_matrices)
        for key in ("com_world", "segment_positions", "segment_orientations", "contacts", "joint_rotations_rad", "joint_quats"):
            self.assertEqual(getattr(snapshot, key), getattr(baseline, key))

        # [INTRODUCED 2026-11-29T15:36:22+08:00]
        # TASK: 7D-1 FIX-1 BUG-01
        # FUNCTION: test_t13_reuse_authoritative_wbc_com_and_contacts
        # PURPOSE: Exercise rejection of invalid or stale supplied CoM.
        # REASON: Verify opt-in validation, legacy compatibility, and reuse without recomputation.
        original = solved.com_result
        sid = next(iter(original.segments))
        segment = original.segments[sid]

        for changes in (
            {"world_com": segment.world_com + Vector((0.1, 0, 0))},
            {"local_com": segment.local_com + Vector((0.1, 0, 0))},
            {"mass_kg": segment.mass_kg + 1.0},
            {"world_com": Vector((math.nan, 0, 0))},
            {"world_com": Vector((math.inf, 0, 0))},
        ):
            with self.subTest(changes=changes):
                invalid = replace(
                    original,
                    segments={
                        **original.segments,
                        sid: replace(segment, **changes),
                    },
                )
                with patch.object(
                    kinematics, "compute_whole_body_com",
                    wraps=kinematics.compute_whole_body_com,
                ) as compute:
                    with self.assertRaises(ValueError):
                        self._sample(com_result=invalid)
                    compute.assert_not_called()

        invalid_total = replace(
            original,
            com_world=original.com_world + Vector((0.1, 0, 0)),
        )
        with self.assertRaises(ValueError):
            self._sample(com_result=invalid_total)

        self._solve(
            root_orientation_quat_world=tuple(
                Euler((0.02, -0.03, 0.04), "XYZ").to_quaternion()
            )
        )

        with patch.object(
            kinematics, "compute_whole_body_com",
            wraps=kinematics.compute_whole_body_com,
        ) as compute:
            with self.assertRaises(ValueError):
                self._sample(com_result=original)

            legacy = self._sample(
                com_result=original,
                include_joint_space=False,
            )
            self.assertEqual(
                legacy.com_world, tuple(original.com_world)
            )
            compute.assert_not_called()

    # [INTRODUCED 2026-11-29T15:25:53+08:00]
    # TASK: 7D-1
    # FUNCTION: test_t14_read_only_scene_and_resource_identity
    # PURPOSE: Compare scene and resource state before and after read-only sampling.
    # REASON: Cover T14 in the frozen 7D-1 acceptance plan.
    def test_t14_read_only_scene_and_resource_identity(self):
        self._solve()
        before = self._scene_state()
        self._sample()
        self.assertEqual(self._scene_state(), before)

    # [INTRODUCED 2026-11-29T15:25:53+08:00]
    # TASK: 7D-1
    # FUNCTION: test_t15_snapshot_matrices_are_detached_from_later_pose
    # PURPOSE: Verify that later pose changes leave previously sampled matrices intact.
    # REASON: Cover T15 in the frozen 7D-1 acceptance plan.
    def test_t15_snapshot_matrices_are_detached_from_later_pose(self):
        older = self._sample()
        saved = dict(older.bone_world_matrices)
        for rows in saved.values():
            self.assertIs(type(rows), tuple)
            for row in rows:
                self.assertIs(type(row), tuple)
                for value in row:
                    self.assertIs(type(value), float)
        self._solve(root_orientation_quat_world=tuple(Euler((0.02, -0.03, 0.04), "XYZ").to_quaternion()))
        current = self._sample()
        self.assertEqual(older.bone_world_matrices, saved)
        self.assertNotEqual(current.bone_world_matrices["root"], saved["root"])
        self._assert_matrix(current.bone_world_matrices["root"], self.arm.matrix_world @ self.arm.pose.bones["root"].matrix)

    # [INTRODUCED 2026-11-29T15:25:53+08:00]
    # TASK: 7D-1
    # FUNCTION: test_t16_tracker_candidate_failure_and_precomputed_commit
    # PURPOSE: Check candidate, commit and failure behavior on the existing tracker history.
    # REASON: Cover T16 in the frozen 7D-1 acceptance plan.
    def test_t16_tracker_candidate_failure_and_precomputed_commit(self):
        tracker = BodyKinematicsTracker(self.arm, self.root)
        history = tracker._history
        candidate = tracker.sample_and_update(0.25, frame=1, include_joint_space=True, commit=False)
        self.assertTrue(all(getattr(candidate.pose, name) is not None for name in JOINT_FIELDS))
        self.assertEqual(history, [])
        self.assertIsNone(tracker._prev_snapshot)
        self.assertIsNone(tracker._prev_velocity)
        committed = tracker.update(candidate.pose, precomputed_state=candidate)
        self.assertIs(committed, candidate)
        self.assertIs(history[0], candidate)
        self.assertIs(tracker._history, history)
        with self.assertRaises(ValueError):
            tracker.sample_and_update(math.inf, frame=2, include_joint_space=True)
        self.assertEqual(history, [candidate])
        self.assertIs(tracker._prev_snapshot, candidate.pose)
        self.assertIs(tracker._prev_velocity, candidate.velocity)

    # [INTRODUCED 2026-11-29T15:25:53+08:00]
    # TASK: 7D-1
    # FUNCTION: test_t17_invalid_time_frame_and_opt_in_flag
    # PURPOSE: Exercise invalid time, frame and opt-in inputs alongside the legacy path.
    # REASON: Cover T17 in the frozen 7D-1 acceptance plan.
    def test_t17_invalid_time_frame_and_opt_in_flag(self):
        for invalid in (math.nan, math.inf, -1.0):
            with self.subTest(time_sec=invalid), self.assertRaises(ValueError):
                self._sample(time_sec=invalid)
        for invalid in (True, 1.25, "1"):
            with self.subTest(frame=invalid), self.assertRaises(TypeError):
                self._sample(frame=invalid)
        for invalid in (0, 1, None, "True"):
            with self.subTest(flag=invalid), self.assertRaises(TypeError):
                self._sample(include_joint_space=invalid)
        self.assertIsNone(self._sample(frame=None).frame)
        compatible = self._sample(time_sec=-1.0, frame=True, include_joint_space=False)
        self.assertEqual(compatible.time_sec, -1.0)
        self.assertIs(compatible.frame, True)

    # [INTRODUCED 2026-11-29T15:25:53+08:00]
    # TASK: 7D-1
    # FUNCTION: test_t18_source_asset_and_authoritative_models_are_unchanged
    # PURPOSE: Check that the source playground and authoritative models are preserved.
    # REASON: Cover T18 in the frozen 7D-1 acceptance plan.
    def test_t18_source_asset_and_authoritative_models_are_unchanged(self):
        mass = DEMPSTER_WINTER_15_SEGMENT_MODEL
        rom = DEFAULT_HUMANOID_ROM_MODEL
        mass_state = repr(mass)
        rom_state = repr(rom)
        hierarchy = tuple(BONE_HIERARCHY.items())
        self._sample(mass_distribution=mass, joint_model=rom)
        self.assertEqual(repr(mass), mass_state)
        self.assertEqual(repr(rom), rom_state)
        self.assertEqual(tuple(BONE_HIERARCHY.items()), hierarchy)
        self.assert_source_unchanged()
        legacy = sample_body_pose_snapshot(self.arm, self.root)
        self.assertIsNone(legacy.bone_world_matrices)
        self.assertEqual(len(legacy.segment_positions), 15)


if __name__ == "__main__":
    argv = [sys.argv[0]]
    if "--" in sys.argv:
        argv.extend(sys.argv[sys.argv.index("--") + 1:])
    unittest.main(argv=argv, verbosity=2)
