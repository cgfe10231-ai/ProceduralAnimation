"""Task 7D-3 centroidal momentum checks for Blender Headless."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import math
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import bpy
from mathutils import Euler, Quaternion, Vector

from src.motion import body_inertia as inertia_module
from src.motion import body_kinematics as kinematics
from src.motion.body_inertia import (
    DEFAULT_15_SEGMENT_INERTIA_MODEL,
    InertiaTensor,
    compute_body_centroidal_momentum_matrix,
    compute_whole_body_inertia,
    resolve_root_velocity_for_centroidal_momentum,
)
from src.motion.body_kinematics import (
    compute_body_geometric_jacobians,
    compute_differential_velocity,
    create_zero_velocity_state,
    sample_body_pose_snapshot,
)
from src.motion.forward_dynamics import InertiaTensor3x3
from src.rig.arm_ik import set_arm_ik_influence
from tests import verify_task7d1_joint_space_contract as joint_fixture
from tests.verify_task7d2_geometric_jacobians import (
    PLAYGROUND_BLEND,
    _prepare_controlled_playground_scene,
    _sha256_file,
)


AXES = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
ZERO = (0.0, 0.0, 0.0)
ZERO_INTERNAL = (0.0,) * 57
STEP = 0.001
REL_TOL = 1e-5
ABS_TOL = 1e-4


# [INTRODUCED 2026-11-29T16:07:34+08:00]
# TASK: 7D-3
# FUNCTION: TestTask7D3CentroidalMomentum
# PURPOSE: Reuse the training fixture and evaluated inertia across the twelve checks.
# REASON: Prepare the frozen centroidal momentum verification without a second scene or inertia model.
class TestTask7D3CentroidalMomentum(unittest.TestCase):
    def setUp(self):
        self.source_hash = _sha256_file(PLAYGROUND_BLEND)
        rig = _prepare_controlled_playground_scene()
        self.arm = rig["armature"]
        self.root = rig["root"]
        self.snapshot = self._sample()
        self.inertia = self._evaluate(self.snapshot)

    def _sample(self, time_sec=0.25):
        """Read same-frame evaluated joint geometry from the existing training rig."""
        return sample_body_pose_snapshot(
            self.arm,
            self.root,
            time_sec=time_sec,
            frame=bpy.context.scene.frame_current,
            include_joint_space=True,
        )

    def _evaluate(self, snapshot, velocity_state=None, inertia_model=None):
        """Use the existing live evaluator at the snapshot's frame and time."""
        return compute_whole_body_inertia(
            armature_obj=self.arm,
            velocity_state=velocity_state,
            inertia_model=inertia_model,
            update_scene=False,
            time_sec=snapshot.time_sec,
            frame=snapshot.frame,
        )

    def _assert_vector(self, actual, expected, *, abs_tol=ABS_TOL, rel_tol=REL_TOL):
        """Check component-wise agreement at the specified momentum tolerance."""
        self.assertEqual(len(actual), len(expected))
        for i, (a, b) in enumerate(zip(actual, expected)):
            self.assertTrue(math.isclose(a, b, abs_tol=abs_tol, rel_tol=rel_tol), (i, a, b))

    def _apply_columns(self, columns, rates):
        """Multiply column-major three-vector data by a generalized velocity."""
        self.assertEqual(len(columns), len(rates))
        return tuple(math.fsum(col[i] * rate for col, rate in zip(columns, rates)) for i in range(3))

    # [INTRODUCED 2026-11-29T16:07:34+08:00]
    # TASK: 7D-3
    # FUNCTION: test_t01_matrix_layout
    # PURPOSE: Verify the momentum matrix preserves all 63 geometric coordinates.
    # REASON: Cover T01 in the frozen centroidal momentum plan.
    def test_t01_matrix_layout(self):
        columns, linear, angular = compute_body_centroidal_momentum_matrix(self.snapshot, self.inertia)
        self.assertEqual(columns, compute_body_geometric_jacobians(self.snapshot)[0])
        self.assertEqual(len(columns), 63)
        self.assertEqual(len(set(columns)), 63)
        self.assertFalse(any(bone == "root" for _, bone, _ in columns))
        for matrix in (linear, angular):
            self.assertEqual(len(matrix), 63)
            for column in matrix:
                self.assertEqual(len(column), 3)
                self.assertTrue(all(math.isfinite(v) for v in column))

    # [INTRODUCED 2026-11-29T16:07:34+08:00]
    # TASK: 7D-3
    # FUNCTION: test_t02_locked_body_base_block
    # PURPOSE: Check all six floating-base columns against the measured locked inertia.
    # REASON: Cover T02 in the frozen centroidal momentum plan.
    def test_t02_locked_body_base_block(self):
        for full_rotation in (False, True):
            with self.subTest(full_rotation=full_rotation):
                if full_rotation:
                    self.root.rotation_mode = "QUATERNION"
                    self.root.rotation_quaternion = Euler((0.06, -0.04, 0.11), "XYZ").to_quaternion()
                    bpy.context.view_layer.update()
                    snapshot = self._sample()
                    self.assertGreater(min(map(abs, snapshot.root_orientation_euler_deg)), 1.0)
                    inertia = self._evaluate(snapshot)
                else:
                    snapshot, inertia = self.snapshot, self.inertia

                _, linear, angular = compute_body_centroidal_momentum_matrix(snapshot, inertia)
                offset = Vector(snapshot.com_world) - Vector(snapshot.root_position)
                mass = inertia.total_mass_kg
                for i, axis in enumerate(AXES):
                    direction = Vector(axis)
                    self._assert_vector(linear[i], mass * direction)
                    self._assert_vector(angular[i], ZERO)
                    self._assert_vector(linear[i + 3], mass * direction.cross(offset))
                    self._assert_vector(angular[i + 3], inertia.inertia_tensor_body_com.multiply(direction))

    # [INTRODUCED 2026-11-29T16:07:34+08:00]
    # TASK: 7D-3
    # FUNCTION: test_t03_against_existing_inertia_evaluator
    # PURPOSE: Compare unit and mixed rates to the existing live inertia evaluator.
    # REASON: Cover T03 in the frozen centroidal momentum plan.
    def test_t03_against_existing_inertia_evaluator(self):
        snapshot = self.snapshot
        columns, linear, angular = compute_body_centroidal_momentum_matrix(snapshot, self.inertia)
        _, jv, jw, jc = compute_body_geometric_jacobians(snapshot)
        stationary = create_zero_velocity_state(snapshot)
        mass = self.inertia.total_mass_kg

        for j, column in enumerate(columns):
            with self.subTest(column=column):
                velocity = replace(
                    stationary,
                    segment_linear_velocities={sid: vectors[j] for sid, vectors in jv.items()},
                    segment_angular_velocities={sid: vectors[j] for sid, vectors in jw.items()},
                    com_linear_velocity=jc[j],
                )
                evaluated = self._evaluate(snapshot, velocity)
                self._assert_vector(linear[j], tuple(mass * x for x in evaluated.com_linear_velocity))
                self._assert_vector(angular[j], evaluated.angular_momentum_body_com)

        rates = tuple(0.15 * math.sin(j + 1) for j in range(63))
        self.assertTrue(all(rates))
        velocity = replace(
            stationary,
            segment_linear_velocities={sid: self._apply_columns(vectors, rates) for sid, vectors in jv.items()},
            segment_angular_velocities={sid: self._apply_columns(vectors, rates) for sid, vectors in jw.items()},
            com_linear_velocity=self._apply_columns(jc, rates),
        )
        evaluated = self._evaluate(snapshot, velocity)
        self._assert_vector(self._apply_columns(linear, rates), tuple(mass * x for x in evaluated.com_linear_velocity))
        self._assert_vector(self._apply_columns(angular, rates), evaluated.angular_momentum_body_com)

    # [INTRODUCED 2026-11-29T16:07:34+08:00]
    # TASK: 7D-3
    # FUNCTION: test_t04_actual_fk_motion_difference
    # PURPOSE: Compare a real left-arm FK perturbation to the corresponding CMM column.
    # REASON: Cover T04 in the frozen centroidal momentum plan.
    def test_t04_actual_fk_motion_difference(self):
        set_arm_ik_influence(self.arm, "BOTH", 0.0)
        limb = self.arm.pose.bones["upper_arm.L"]
        limb.rotation_mode = "QUATERNION"
        base = Euler((0.12, -0.08, 0.16), "XYZ").to_quaternion()
        limb.rotation_quaternion = base
        bpy.context.view_layer.update()
        center = self._sample()
        self.assertEqual(center.joint_control_modes[limb.name], "ARM_FK_CANDIDATE")
        inertia = self._evaluate(center)
        columns, linear, angular = compute_body_centroidal_momentum_matrix(center, inertia)
        column = columns.index(("JOINT_ROTATION", limb.name, "X"))

        try:
            limb.rotation_quaternion = base @ Quaternion((1, 0, 0), -STEP)
            bpy.context.view_layer.update()
            minus = self._sample(center.time_sec - STEP)
            limb.rotation_quaternion = base @ Quaternion((1, 0, 0), STEP)
            bpy.context.view_layer.update()
            plus = self._sample(center.time_sec + STEP)
        finally:
            limb.rotation_quaternion = base
            bpy.context.view_layer.update()

        velocity = compute_differential_velocity(curr=plus, prev=minus, dt=0.002)
        measured = self._evaluate(center, replace(velocity, time_sec=center.time_sec))
        measured_p = tuple(measured.total_mass_kg * x for x in measured.com_linear_velocity)
        measured_h = measured.angular_momentum_body_com
        self.assertGreater(math.dist(measured_p, ZERO), ABS_TOL)
        self.assertGreater(math.dist(measured_h, ZERO), ABS_TOL)
        self.assertLessEqual(math.dist(linear[column], measured_p), 0.03)
        self.assertLessEqual(math.dist(angular[column], measured_h), 0.02)

    # [INTRODUCED 2026-11-29T16:07:34+08:00]
    # TASK: 7D-3
    # FUNCTION: test_t05_zero_internal_rates
    # PURPOSE: Check the zero-internal-rate solve and the CoM offset correction.
    # REASON: Cover T05 in the frozen centroidal momentum plan.
    def test_t05_zero_internal_rates(self):
        target_v = (0.2, -0.1, 0.3)
        target_h = (0.1, 0.2, -0.3)
        result = resolve_root_velocity_for_centroidal_momentum(
            self.snapshot, self.inertia, ZERO_INTERNAL, target_v, target_h,
        )
        locked = InertiaTensor3x3.from_matrix(self.inertia.inertia_tensor_body_com.to_tuple())
        omega = locked.solve_angular_velocity(target_h)
        offset = Vector(self.snapshot.com_world) - Vector(self.snapshot.root_position)
        expected_root_v = Vector(target_v) - Vector(omega).cross(offset)
        combined = result["generalized_velocity"]
        self.assertEqual(len(combined), 63)
        self.assertEqual(combined[6:], ZERO_INTERNAL)
        self.assertEqual(result["internal_linear_momentum"], ZERO)
        self.assertEqual(result["internal_angular_momentum"], ZERO)
        self._assert_vector(combined[:3], expected_root_v)
        self._assert_vector(combined[3:6], omega)
        self._assert_vector(result["equivalent_angular_velocity_world"], omega)
        self._assert_vector(result["achieved_linear_momentum"], tuple(self.inertia.total_mass_kg * v for v in target_v))
        self._assert_vector(result["achieved_angular_momentum"], target_h)

    # [INTRODUCED 2026-11-29T16:07:34+08:00]
    # TASK: 7D-3
    # FUNCTION: test_t06_mixed_rate_roundtrip
    # PURPOSE: Reconstruct all 63 prescribed rates from the mixed-rate momentum target.
    # REASON: Cover T06 in the frozen centroidal momentum plan.
    def test_t06_mixed_rate_roundtrip(self):
        _, linear, angular = compute_body_centroidal_momentum_matrix(self.snapshot, self.inertia)
        rates = tuple(0.15 * math.sin(j + 1) for j in range(63))
        target_p = self._apply_columns(linear, rates)
        target_h = self._apply_columns(angular, rates)
        result = resolve_root_velocity_for_centroidal_momentum(
            self.snapshot, self.inertia, rates[6:],
            tuple(x / self.inertia.total_mass_kg for x in target_p), target_h,
        )
        self._assert_vector(result["generalized_velocity"], rates, rel_tol=0.0)
        self._assert_vector(result["achieved_linear_momentum"], target_p)
        self._assert_vector(result["achieved_angular_momentum"], target_h)

    # [INTRODUCED 2026-11-29T16:07:34+08:00]
    # TASK: 7D-3
    # FUNCTION: test_t07_internal_momentum_cancellation
    # PURPOSE: Verify that the candidate Root rotation cancels nonzero internal angular momentum.
    # REASON: Cover T07 in the frozen centroidal momentum plan.
    def test_t07_internal_momentum_cancellation(self):
        columns, _, _ = compute_body_centroidal_momentum_matrix(self.snapshot, self.inertia)
        rates = list(ZERO_INTERNAL)
        rates[columns.index(("JOINT_ROTATION", "upper_arm.L", "X")) - 6] = 0.15
        rates[columns.index(("JOINT_ROTATION", "spine", "Y")) - 6] = 0.2
        result = resolve_root_velocity_for_centroidal_momentum(
            self.snapshot, self.inertia, rates, ZERO, ZERO,
        )
        omega = result["generalized_velocity"][3:6]
        internal_h = result["internal_angular_momentum"]
        self.assertGreater(math.dist(internal_h, ZERO), ABS_TOL)
        self.assertGreater(math.dist(omega, ZERO), ABS_TOL)
        self._assert_vector(result["equivalent_angular_velocity_world"], ZERO)
        base_h = self.inertia.inertia_tensor_body_com.multiply(Vector(omega))
        self._assert_vector(tuple(-v for v in internal_h), base_h)
        self._assert_vector(result["achieved_linear_momentum"], ZERO)
        self._assert_vector(result["achieved_angular_momentum"], ZERO)

    # [INTRODUCED 2026-11-29T16:07:34+08:00]
    # TASK: 7D-3
    # FUNCTION: test_t08_pelvis_translation_redundancy
    # PURPOSE: Verify the opposite Root translation for an internal pelvis translation.
    # REASON: Cover T08 in the frozen centroidal momentum plan.
    def test_t08_pelvis_translation_redundancy(self):
        columns, _, _ = compute_body_centroidal_momentum_matrix(self.snapshot, self.inertia)
        _, _, _, jc = compute_body_geometric_jacobians(self.snapshot)
        index = columns.index(("PELVIS_TRANSLATION", "pelvis", "X"))
        rates = list(ZERO_INTERNAL)
        rates[index - 6] = 0.2
        result = resolve_root_velocity_for_centroidal_momentum(
            self.snapshot, self.inertia, rates, ZERO, ZERO,
        )
        self.assertGreater(math.dist(result["internal_linear_momentum"], ZERO), ABS_TOL)
        self._assert_vector(result["internal_angular_momentum"], ZERO)
        self._assert_vector(result["generalized_velocity"][:3], tuple(-0.2 * x for x in jc[index]))
        self._assert_vector(result["generalized_velocity"][3:6], ZERO)
        self._assert_vector(result["achieved_linear_momentum"], ZERO)
        self._assert_vector(result["achieved_angular_momentum"], ZERO)

    # [INTRODUCED 2026-11-29T16:07:34+08:00]
    # TASK: 7D-3
    # FUNCTION: test_t09_invalid_inertia_source
    # PURPOSE: Reject inconsistent snapshots and inertia metadata, geometry, and tensors.
    # REASON: Cover T09 in the frozen centroidal momentum plan.
    def test_t09_invalid_inertia_source(self):
        snapshot, inertia = self.snapshot, self.inertia
        sid, segment = next(iter(inertia.segments.items()))
        whole_cases = (
            ("frame", {"frame": inertia.frame + 1}),
            ("Boolean frame", {"frame": True}),
            ("timestamp", {"time_sec": inertia.time_sec + 0.01}),
            ("NaN timestamp", {"time_sec": math.nan}),
            ("reference frame", {"reference_frame": "LOCAL"}),
            ("reference point", {"reference_point": "ROOT"}),
            ("total mass", {"total_mass_kg": inertia.total_mass_kg + 1.0}),
            ("missing segment", {"segments": {k: v for k, v in inertia.segments.items() if k != sid}}),
            ("locked aggregate", {"inertia_tensor_body_com": replace(
                inertia.inertia_tensor_body_com, ixx=inertia.inertia_tensor_body_com.ixx + 0.2,
            )}),
        )
        for case, fields in whole_cases:
            with self.subTest(case=case), self.assertRaises(ValueError):
                compute_body_centroidal_momentum_matrix(snapshot, replace(inertia, **fields))

        segment_cases = (
            ("bone name", {"bone_name": "root"}),
            ("segment ID", {"segment_id": f"{sid}_wrong"}),
            ("segment mass", {"mass_kg": segment.mass_kg + 0.1}),
            ("segment world CoM", {"world_com": (segment.world_com[0] + 0.1, *segment.world_com[1:])}),
            ("segment displacement", {"displacement_from_body_com": (
                segment.displacement_from_body_com[0] + 0.1, *segment.displacement_from_body_com[1:],
            )}),
            ("invalid local tensor", {"local_inertia": InertiaTensor.zero()}),
            ("world tensor orientation", {"world_inertia_com": replace(
                segment.world_inertia_com, ixx=segment.world_inertia_com.ixx + 0.2,
            )}),
            ("parallel axis", {"world_inertia_body_com": replace(
                segment.world_inertia_body_com, ixx=segment.world_inertia_body_com.ixx + 0.2,
            )}),
            ("nonfinite tensor", {"local_inertia": replace(segment.local_inertia, ixx=math.inf)}),
        )
        for case, fields in segment_cases:
            segments = dict(inertia.segments)
            segments[sid] = replace(segment, **fields)
            with self.subTest(case=case), self.assertRaises(ValueError):
                compute_body_centroidal_momentum_matrix(snapshot, replace(inertia, segments=segments))

        original_orientation = Quaternion(snapshot.segment_orientations[sid])
        mismatched = Quaternion((1, 0, 0), 0.2) @ original_orientation
        for case, quaternion in (
            ("non-unit orientation", (2.0, 0.0, 0.0, 0.0)),
            ("different valid orientation", tuple(mismatched)),
        ):
            orientations = {**snapshot.segment_orientations, sid: quaternion}
            with self.subTest(case=case), self.assertRaises(ValueError):
                compute_body_centroidal_momentum_matrix(replace(snapshot, segment_orientations=orientations), inertia)
        orientations = {key: value for key, value in snapshot.segment_orientations.items() if key != sid}
        with self.subTest(case="missing orientation"), self.assertRaises(ValueError):
            compute_body_centroidal_momentum_matrix(replace(snapshot, segment_orientations=orientations), inertia)

    # [INTRODUCED 2026-11-29T16:07:34+08:00]
    # TASK: 7D-3
    # FUNCTION: test_t10_invalid_momentum_requests
    # PURPOSE: Reject invalid generalized rates, target vectors, and locked inertia.
    # REASON: Cover T10 in the frozen centroidal momentum plan.
    def test_t10_invalid_momentum_requests(self):
        for length in (56, 58):
            with self.subTest(length=length), self.assertRaises(ValueError):
                resolve_root_velocity_for_centroidal_momentum(
                    self.snapshot, self.inertia, (0.0,) * length, ZERO, ZERO,
                )
        for value in (math.nan, math.inf, True, "1"):
            rates = (value,) + ZERO_INTERNAL[1:]
            with self.subTest(internal_value=value), self.assertRaises(ValueError):
                resolve_root_velocity_for_centroidal_momentum(self.snapshot, self.inertia, rates, ZERO, ZERO)

        for arg in ("CoM velocity", "angular momentum"):
            for value in ((0.0, 1.0), (math.nan, 0.0, 0.0), (0.0, math.inf, 0.0), (0.0, True, 0.0)):
                targets = (value, ZERO) if arg == "CoM velocity" else (ZERO, value)
                with self.subTest(target=arg, value=value), self.assertRaises(ValueError):
                    resolve_root_velocity_for_centroidal_momentum(
                        self.snapshot, self.inertia, ZERO_INTERNAL, *targets,
                    )

        for locked in (InertiaTensor.zero(), InertiaTensor.from_diagonal(0.0, 1.0, 1.0)):
            invalid = replace(self.inertia, inertia_tensor_body_com=locked)
            with self.subTest(locked=locked), self.assertRaises(ValueError):
                resolve_root_velocity_for_centroidal_momentum(self.snapshot, invalid, ZERO_INTERNAL, ZERO, ZERO)

    # [INTRODUCED 2026-11-29T16:07:34+08:00]
    # TASK: 7D-3
    # FUNCTION: test_t11_reuse_and_read_only
    # PURPOSE: Check data reuse and preserve the input and training scene identities.
    # REASON: Cover T11 in the frozen centroidal momentum plan.
    def test_t11_reuse_and_read_only(self):
        snapshot_before = deepcopy(self.snapshot)
        inertia_before = deepcopy(self.inertia)
        scene_before = joint_fixture.TestTask7D1JointSpaceContract._scene_state(self)

        blocked = AssertionError("Centroidal math must not resample the rig or inertia")
        with (
            patch.object(inertia_module, "compute_body_geometric_jacobians",
                         wraps=compute_body_geometric_jacobians) as jacobians,
            patch.object(inertia_module, "compute_whole_body_inertia", side_effect=blocked) as live_inertia,
            patch.object(inertia_module, "compute_whole_body_inertia_from_snapshots", side_effect=blocked) as snapshots,
            patch.object(inertia_module, "compute_whole_body_com", side_effect=blocked) as live_com,
            patch.object(kinematics, "compute_whole_body_com", side_effect=blocked) as snapshot_com,
        ):
            compute_body_centroidal_momentum_matrix(self.snapshot, self.inertia)
            jacobians.assert_called_once()
            jacobians.reset_mock()
            resolve_root_velocity_for_centroidal_momentum(self.snapshot, self.inertia, ZERO_INTERNAL, ZERO, ZERO)
            jacobians.assert_called_once()
            for forbidden in (live_inertia, snapshots, live_com, snapshot_com):
                forbidden.assert_not_called()

        self.assertEqual(self.snapshot, snapshot_before)
        self.assertEqual(self.inertia, inertia_before)
        self.assertEqual(joint_fixture.TestTask7D1JointSpaceContract._scene_state(self), scene_before)
        self.assertEqual(_sha256_file(PLAYGROUND_BLEND), self.source_hash)

    # [INTRODUCED 2026-11-29T16:07:34+08:00]
    # TASK: 7D-3
    # FUNCTION: test_t12_mass_scaling
    # PURPOSE: Check linear scaling of momentum and invariance of the resolved velocity.
    # REASON: Cover T12 in the frozen centroidal momentum plan.
    def test_t12_mass_scaling(self):
        original_model = DEFAULT_15_SEGMENT_INERTIA_MODEL
        unchanged_model = deepcopy(original_model)
        dist = original_model.mass_distribution
        factor = 2.5
        scaled_dist = replace(dist, total_mass_kg=dist.total_mass_kg * factor)
        scaled_model = replace(original_model, mass_distribution=scaled_dist)
        scaled_inertia = self._evaluate(self.snapshot, inertia_model=scaled_model)

        columns, linear, angular = compute_body_centroidal_momentum_matrix(
            self.snapshot, self.inertia, dist,
        )
        scaled_columns, scaled_linear, scaled_angular = compute_body_centroidal_momentum_matrix(
            self.snapshot, scaled_inertia, scaled_dist,
        )
        self.assertEqual(columns, scaled_columns)
        for j, label in enumerate(columns):
            with self.subTest(column=label):
                self._assert_vector(scaled_linear[j], tuple(factor * v for v in linear[j]))
                self._assert_vector(scaled_angular[j], tuple(factor * v for v in angular[j]))

        internal_rates = tuple(0.12 * math.sin(j + 1) for j in range(57))
        target_v, target_h = (0.2, -0.1, 0.3), (0.1, 0.2, -0.3)
        unscaled = resolve_root_velocity_for_centroidal_momentum(
            self.snapshot, self.inertia, internal_rates, target_v, target_h, dist,
        )
        scaled = resolve_root_velocity_for_centroidal_momentum(
            self.snapshot, scaled_inertia, internal_rates, target_v,
            tuple(factor * v for v in target_h), scaled_dist,
        )
        self._assert_vector(scaled["generalized_velocity"], unscaled["generalized_velocity"])
        self.assertEqual(DEFAULT_15_SEGMENT_INERTIA_MODEL, unchanged_model)


if __name__ == "__main__":
    argv = [sys.argv[0]]
    if "--" in sys.argv:
        argv.extend(sys.argv[sys.argv.index("--") + 1:])
    unittest.main(argv=argv, verbosity=2)
