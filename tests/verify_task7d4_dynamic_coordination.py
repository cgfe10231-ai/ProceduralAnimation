"""Task 7D-4 articulated coordination checks for Blender Headless."""
from __future__ import annotations

from contextlib import ExitStack
from dataclasses import replace
import math
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import bpy
from mathutils import Euler, Matrix, Quaternion, Vector

from src.motion import kinematic_bridge as bridge_module
from src.motion import whole_body_controller as wbc_module
from src.motion.body_inertia import compute_whole_body_inertia
from src.motion.body_kinematics import sample_body_pose_snapshot
from src.motion.closed_loop_dynamics import ClosedLoopControllerConfig, ClosedLoopStepStatus
from src.motion.framework import MotionPlanner, create_initial_motion_state
from src.motion.kinematic_bridge import (
    DynamicsMotionTarget,
    KinematicBridgeExecutor,
    PlannedHandTarget,
    coordinate_articulated_planned_pose,
)
from src.motion.terrain_walk import TerrainWalkAction
from src.rig import foot_contact as foot_contact_module
from src.rig import ik as leg_ik_module
from src.rig.arm_ik import (
    ARM_IK_TARGET_NAMES, ARM_POLE_TARGET_NAMES, set_arm_ik_influence, set_hand_ik_target,
)
from src.rig.foot_contact import get_foot_support_state
from src.rig.ik import FOOT_LOCK_METADATA_KEYS, FOOT_ROT_CONSTRAINT_NAMES, IK_TARGET_NAMES, POLE_TARGET_NAMES
from tests import verify_task7c4_pipeline_confluence as pipeline_fixture
from tests import verify_task7d1_joint_space_contract as joint_fixture
from tests.verify_task7d1_joint_space_contract import (
    PLAYGROUND_BLEND,
    _prepare_controlled_playground_scene,
    _sha256_file,
)

ZERO = (0.0, 0.0, 0.0)
JOINT_FIELDS = (
    "bone_world_matrices", "bone_rest_parent_matrices", "bone_parent_names",
    "joint_allowed_dofs", "limb_constraint_influences", "joint_control_modes",
)


# [INTRODUCED 2026-11-29T16:39:03+08:00]
# TASK: 7D-4
# FUNCTION: TestTask7D4DynamicCoordination
# PURPOSE: Exercise coordination and its single production dispatch on the existing training rig.
# REASON: Prepare the twenty authorized tests without creating a separate production or scene path.
class TestTask7D4DynamicCoordination(unittest.TestCase):
    def setUp(self):
        self.source_hash = _sha256_file(PLAYGROUND_BLEND)
        self.addCleanup(self._check_source_asset)

    def _check_source_asset(self):
        self.assertEqual(_sha256_file(PLAYGROUND_BLEND), self.source_hash)

    def _scene(self):
        rig = _prepare_controlled_playground_scene()
        self.arm, self.root = rig["armature"], rig["root"]
        self.root.location = (0.0, -8.0, 0.0)
        bpy.context.view_layer.update()
        self.rig_config = rig["config"]
        return rig

    def _bootstrap(self, *, enabled=True, locked=True, **overrides):
        """Use the accepted 7C target geometry and crouch to obtain a real source frame."""
        rig = self._scene()
        bridge = KinematicBridgeExecutor(
            self.arm, self.root, environment=rig["query"], default_fps=self.rig_config.fps,
            dynamics_config=ClosedLoopControllerConfig(gravity_acceleration_world=ZERO),
            enable_articulated_coordination=enabled,
        )
        planned = pipeline_fixture.TestTask7C4PipelineConfluence._planned(
            self, rig, pelvis_location=(0.0, -0.03, 0.0), **overrides,
        )
        planned = replace(
            planned, foot_L=replace(planned.foot_L, is_locked=locked, contact_intent=locked),
            foot_R=replace(planned.foot_R, is_locked=locked, contact_intent=locked),
        )
        result = bridge.execute_frame(planned, keyframe=False)
        self.assertTrue(result.success, result.unmet_constraints)
        return bridge, planned, result

    def _next(self, plan, **changes):
        """Advance frame and time using the existing 7C one-frame fixture."""
        return pipeline_fixture.TestTask7C4PipelineConfluence._next_pose(self, plan, **changes)

    def _math_target(self, planned, body, *, displacement=ZERO, endpoint_v=ZERO, endpoint_h=ZERO, acceleration=ZERO):
        """Build a controlled prediction around a real measured source."""
        pose = body.pose
        return DynamicsMotionTarget(
            source_frame=pose.frame, target_frame=planned.frame, source_time_sec=pose.time_sec,
            target_time_sec=planned.time_seconds, dt=planned.time_seconds - pose.time_sec,
            root_position_world=pose.root_position, root_orientation_quat_world=pose.root_orientation_quat,
            predicted_com_position_world=tuple(x + d for x, d in zip(pose.com_world, displacement)),
            predicted_com_velocity_world=endpoint_v, predicted_angular_momentum_about_com_world=endpoint_h,
            actual_linear_acceleration_world=acceleration, actual_angular_momentum_rate_world=ZERO,
            step_status=ClosedLoopStepStatus.SUCCESS_EXACT, solver_status=bridge_module.ContactSolverStatus.SOLVED,
            is_control_feasible=True, is_target_satisfied=True,
        )

    def _coordinate(self, bridge, planned, **changes):
        """Call the pure coordination entry using the production owners' same-frame data."""
        body, endpoint, constraints, inertia, _ = bridge._last_dynamics_source
        inputs = dict(
            planned=planned, source_body=body, source_inertia=inertia, source_endpoint_state=endpoint,
            source_contacts=bridge.last_multi_contact, source_constraints=constraints,
            motion_target=self._math_target(planned, body),
            joint_model=bridge.controller.joint_model, mass_distribution=bridge.controller.mass_distribution,
        )
        inputs.update(changes)
        return coordinate_articulated_planned_pose(**inputs)

    def _local_angles(self, pose, bone):
        parent = pose.bone_parent_names[bone]
        return (Matrix(pose.bone_rest_parent_matrices[bone]).inverted()
                @ Matrix(pose.bone_world_matrices[parent]).inverted()
                @ Matrix(pose.bone_world_matrices[bone])).to_euler("XYZ")

    def _angular_derivative(self, base, direction):
        """Measure a local tangent using independent centered Euler-to-quaternion evaluation."""
        step = 1e-2
        minus = Euler(tuple(a - step * v for a, v in zip(base, direction)), "XYZ").to_quaternion()
        plus = Euler(tuple(a + step * v for a, v in zip(base, direction)), "XYZ").to_quaternion()
        increment = minus.inverted() @ plus
        if increment.w < 0.0:
            increment.negate()
        v = Vector((increment.x, increment.y, increment.z))
        return v * (math.atan2(v.length, increment.w) / (step * v.length)) if v.length else v

    def _rotation_rows(self, evidence, field, bone):
        row = evidence["columns"].index(("JOINT_ROTATION", bone, "X"))
        return evidence[field][row:row + 3]

    def _sample_arm_modes(self, bridge, left, right):
        """Measure an isolated real Rig state after setting allowed existing IK influences."""
        set_arm_ik_influence(self.arm, "L", left)
        set_arm_ik_influence(self.arm, "R", right)
        body = bridge._last_dynamics_source[0]
        pose = sample_body_pose_snapshot(
            self.arm, self.root, time_sec=body.pose.time_sec, frame=body.pose.frame, include_joint_space=True,
        )
        inertia = compute_whole_body_inertia(
            armature_obj=self.arm, update_scene=False, time_sec=pose.time_sec, frame=pose.frame,
        )
        return replace(body, pose=pose), inertia

    def _assert_residuals(self, evidence):
        for label, residual in evidence["constraint_residuals"].items():
            self.assertTrue(math.isfinite(residual))
            self.assertLessEqual(residual, 1e-6 if label == "com_displacement" else 1e-5, label)

    def _assert_vector(self, actual, expected, tolerance=1e-6):
        self.assertLessEqual(math.dist(actual, expected), tolerance, (actual, expected))

    # [INTRODUCED 2026-11-29T16:39:03+08:00]
    # TASK: 7D-4
    # FUNCTION: test_t01_default_off_preserves_7c_source_and_dispatch
    # PURPOSE: Verify unchanged default and 7C dynamics paths.
    # REASON: Cover T01 in the frozen articulated coordination suite.
    def test_t01_default_off_preserves_7c_source_and_dispatch(self):
        # [INTRODUCED 2026-11-30T00:35:35+08:00]
        # TASK: 7D-5 FIX-4
        # FUNCTION: test_t01_default_off_preserves_7c_source_and_dispatch
        # PURPOSE: Observe real legacy fixed prebend while coordination is disabled.
        # REASON: Verify the new seed path does not replace the historical bilateral defaults.
        with (
            patch.object(bridge_module, "coordinate_articulated_planned_pose") as coordinate,
            patch.object(foot_contact_module, "_apply_ik_prebend_hint",
                         wraps=foot_contact_module._apply_ik_prebend_hint) as prebend,
        ):
            bridge, plan, first = self._bootstrap(enabled=False)
            implicit = KinematicBridgeExecutor(self.arm, self.root)
            self.assertIs(implicit.enable_articulated_coordination, False)
            second = bridge.execute_frame(self._next(plan), keyframe=False)
            coordinate.assert_not_called()
            prebend.assert_called()
        for side in ("L", "R"):
            for bone, angle in (("thigh", 2.0), ("shin", -4.0), ("foot", 0.0)):
                self._assert_vector(self.arm.pose.bones[f"{bone}.{side}"].rotation_euler,
                                    (math.radians(angle), 0.0, 0.0))
        for result in (first, second):
            self.assertIsNone(result.articulated_coordination)
            self.assertIsNone(result.body_motion_state.pose.bone_world_matrices)
        self.assertEqual(len(bridge._last_dynamics_source), 3)
        self.assertIs(second.dynamics_telemetry.state_current, first.dynamics_feedback_state)

    # [INTRODUCED 2026-11-29T16:39:03+08:00]
    # TASK: 7D-4
    # FUNCTION: test_t02_option_validation_precedes_scene_writes
    # PURPOSE: Reject invalid opt-in arguments before Blender mutations.
    # REASON: Cover T02 in the frozen articulated coordination suite.
    def test_t02_option_validation_precedes_scene_writes(self):
        rig = self._scene()
        before = joint_fixture.TestTask7D1JointSpaceContract._scene_state(self)
        for flag, config in ((1, None), ("True", None), (True, None), (True, object())):
            with self.subTest(flag=flag, config=type(config).__name__):
                with self.assertRaises(ValueError):
                    MotionPlanner(self.rig_config, self.arm, rig["query"],
                                  dynamics_config=config, enable_articulated_coordination=flag)
                with self.assertRaises(ValueError):
                    KinematicBridgeExecutor(self.arm, self.root, environment=rig["query"],
                                            dynamics_config=config, enable_articulated_coordination=flag)
                self.assertEqual(joint_fixture.TestTask7D1JointSpaceContract._scene_state(self), before)

    # [INTRODUCED 2026-11-29T16:39:03+08:00]
    # TASK: 7D-4
    # FUNCTION: test_t03_planner_constructs_one_bridge_and_forwards_flag
    # PURPOSE: Observe one Bridge owner at the actual Planner dispatch boundary.
    # REASON: Cover T03 in the frozen articulated coordination suite.
    def test_t03_planner_constructs_one_bridge_and_forwards_flag(self):
        rig = self._scene()
        config = ClosedLoopControllerConfig(gravity_acceleration_world=ZERO)
        planner = MotionPlanner(self.rig_config, self.arm, rig["query"], dynamics_config=config,
                                enable_articulated_coordination=True)
        route = pipeline_fixture._make_standing_route(tuple(self.root.location), stand_start_frames=2, stand_stop_frames=2)
        planner.add_action(TerrainWalkAction(route=route, environment=rig["query"]))
        owners = []
        real_bridge = KinematicBridgeExecutor

        def observe(*args, **kwargs):
            executor = real_bridge(*args, **kwargs)
            owners.append(executor)
            return executor

        initial = create_initial_motion_state(self.rig_config, position=tuple(self.root.location))
        # Stop at action dispatch so this check isolates Planner construction.
        with (
            patch.object(bridge_module, "KinematicBridgeExecutor", side_effect=observe) as factory,
            patch.object(TerrainWalkAction, "execute", side_effect=RuntimeError("construction probe complete")) as dispatch,
        ):
            with self.assertRaisesRegex(RuntimeError, "construction probe complete"):
                planner.execute(initial)
        factory.assert_called_once()
        dispatch.assert_called_once()
        self.assertIs(factory.call_args.kwargs["dynamics_config"], config)
        self.assertIs(factory.call_args.kwargs["enable_articulated_coordination"], True)
        self.assertTrue(owners[0].enable_articulated_coordination)

    # [INTRODUCED 2026-11-29T16:39:03+08:00]
    # TASK: 7D-4
    # FUNCTION: test_t04_measured_joint_space_bootstrap_does_not_coordinate
    # PURPOSE: Verify the initial committed snapshot and measured inertia without a coordination call.
    # REASON: Cover T04 in the frozen articulated coordination suite.
    def test_t04_measured_joint_space_bootstrap_does_not_coordinate(self):
        # [INTRODUCED 2026-11-30T00:35:35+08:00]
        # TASK: 7D-5 FIX-4
        # FUNCTION: test_t04_measured_joint_space_bootstrap_does_not_coordinate
        # PURPOSE: Trace the first real WBC dispatch and legacy initialization.
        # REASON: Verify that bootstrap does not consume nonexistent coordination outputs.
        with (
            patch.object(bridge_module, "coordinate_articulated_planned_pose") as coordination,
            patch.object(wbc_module.WholeBodyController, "_execute_frame_dispatch", autospec=True,
                         side_effect=wbc_module.WholeBodyController._execute_frame_dispatch) as dispatch,
            patch.object(foot_contact_module, "_apply_ik_prebend_hint",
                         wraps=foot_contact_module._apply_ik_prebend_hint) as prebend,
        ):
            bridge, _, first = self._bootstrap()
            coordination.assert_not_called()
            dispatch.assert_called_once()
            self.assertIsNone(dispatch.call_args.args[1].leg_ik_seed_rotations_deg)
            prebend.assert_called()
        self.assertTrue(first.dynamics_bootstrap)
        self.assertIsNone(first.articulated_coordination)
        self.assertIsNone(first.dynamics_telemetry)
        for field in JOINT_FIELDS:
            self.assertIsNotNone(getattr(first.body_motion_state.pose, field))
        source_body, state, _, inertia, interval = bridge._last_dynamics_source
        self.assertIs(source_body, first.body_motion_state)
        self.assertIs(state, first.dynamics_feedback_state)
        self.assertIs(inertia, first.inertia_state)
        self.assertEqual(inertia.frame, first.frame)
        self.assertIsNone(interval)

    # [INTRODUCED 2026-11-29T16:39:03+08:00]
    # TASK: 7D-4
    # FUNCTION: test_t05_second_frame_reuses_actual_state_inertia_and_contacts
    # PURPOSE: Verify exact source object identity on the first coordinated frame.
    # REASON: Cover T05 in the frozen articulated coordination suite.
    def test_t05_second_frame_reuses_actual_state_inertia_and_contacts(self):
        bridge, plan, first = self._bootstrap()
        body, state, constraints, inertia, interval = bridge._last_dynamics_source
        self.assertIsNone(interval)
        with patch.object(bridge_module, "coordinate_articulated_planned_pose",
                          wraps=coordinate_articulated_planned_pose) as coordination:
            second = bridge.execute_frame(self._next(plan), keyframe=False)
        coordination.assert_called_once()
        _, supplied_body, supplied_inertia, supplied_contacts, supplied_constraints, *_ = coordination.call_args.args
        self.assertIs(supplied_body, body)
        self.assertIs(supplied_body.pose, first.body_motion_state.pose)
        self.assertIs(supplied_inertia, inertia)
        self.assertIs(supplied_contacts, first.multi_contact)
        self.assertIs(supplied_constraints, constraints)
        self.assertIs(coordination.call_args.kwargs["source_endpoint_state"], state)
        self.assertTrue(supplied_contacts.effective_contacts)
        self.assertIs(second.dynamics_telemetry.state_current, state)
        self.assertIs(state, first.dynamics_feedback_state)
        self.assertIsNot(bridge._last_dynamics_source[1], second.dynamics_telemetry.state_next)
        self.assertIs(bridge._last_dynamics_source[4], second.dynamics_telemetry)

    # [INTRODUCED 2026-11-29T16:39:03+08:00]
    # TASK: 7D-4
    # FUNCTION: test_t06_verlet_displacement_and_interval_momentum
    # PURPOSE: Distinguish integrated position and momentum from the interval endpoint values.
    # REASON: Cover T06 in the frozen articulated coordination suite.
    def test_t06_verlet_displacement_and_interval_momentum(self):
        bridge, plan, first = self._bootstrap()
        planned = self._next(plan)
        dt = planned.time_seconds - plan.time_seconds
        acceleration = (0.3, -0.2, 0.1)
        displacement = tuple(0.5 * a * dt**2 for a in acceleration)
        endpoint = tuple(a * dt for a in acceleration)
        endpoint_h = (0.03, 0.02, -0.01)
        motion = self._math_target(planned, first.body_motion_state, displacement=displacement,
                                   endpoint_v=endpoint, endpoint_h=endpoint_h, acceleration=acceleration)
        _, evidence = self._coordinate(bridge, planned, motion_target=motion)
        self._assert_vector(evidence["candidate_com_displacement"], displacement)
        self.assertGreater(math.dist(tuple(x / dt for x in evidence["target_com_displacement"]), endpoint), 1e-4)
        midpoint = tuple((a + b) / 2 for a, b in zip(first.inertia_state.angular_momentum_body_com, endpoint_h))
        self._assert_vector(evidence["candidate_average_angular_momentum"], midpoint)
        self.assertGreater(math.dist(evidence["target_average_angular_momentum"], endpoint_h), 1e-4)

    # [INTRODUCED 2026-11-29T16:39:03+08:00]
    # TASK: 7D-4
    # FUNCTION: test_t07_xyz_euler_tangent_matches_quaternion_centered_difference
    # PURPOSE: Compare the geometric reference to independent Euler perturbations.
    # REASON: Cover T07 in the frozen articulated coordination suite.
    def test_t07_xyz_euler_tangent_matches_quaternion_centered_difference(self):
        bridge, plan, first = self._bootstrap(spine_rotation_deg=(6.0, -4.0, 7.0))
        bone = "spine"
        source = self._local_angles(first.body_motion_state.pose, bone)
        delta = (0.0007, -0.0005, 0.0009)
        desired = tuple(math.degrees(a + d) for a, d in zip(source, delta))
        _, evidence = self._coordinate(bridge, self._next(plan, spine_rotation_deg=desired))
        tangent = self._rotation_rows(evidence, "reference_generalized_increment", bone)
        derivative = self._angular_derivative(source, delta)
        self._assert_vector(tangent, derivative, 6e-5)
        self.assertGreater(math.dist(tangent, delta), 4e-5)

    # [INTRODUCED 2026-11-29T16:39:03+08:00]
    # TASK: 7D-4
    # FUNCTION: test_t08_elbow_and_knee_follow_current_rom_axes_and_tangent
    # PURPOSE: Verify the frozen anatomical axes and dependent knee rate conversion.
    # REASON: Cover T08 in the frozen articulated coordination suite.
    def test_t08_elbow_and_knee_follow_current_rom_axes_and_tangent(self):
        bridge, plan, first = self._bootstrap(fk_joint_rotations_deg={"forearm.L": (15.0, 4.0, 0.0)})
        body = first.body_motion_state
        elbow = self._local_angles(body.pose, "forearm.L")
        knee = self._local_angles(body.pose, "shin.L")
        measured = dict(body.velocity.joint_angular_velocities)
        measured["shin.L"] = (0.03, -0.05, 0.07)
        body = replace(body, velocity=replace(body.velocity, joint_angular_velocities=measured))
        self.assertEqual(body.pose.joint_allowed_dofs["forearm.L"], ("X", "Y"))
        self.assertEqual(body.pose.joint_allowed_dofs["shin.L"], ("X",))
        delta = (0.001, 0.002, 0.0)
        desired = tuple(math.degrees(a + d) for a, d in zip(elbow, delta))
        next_pose = self._next(plan, fk_joint_rotations_deg={"forearm.L": desired})
        _, evidence = self._coordinate(bridge, next_pose, source_body=body)
        elbow_tangent = self._rotation_rows(evidence, "reference_generalized_increment", "forearm.L")
        self._assert_vector(elbow_tangent, self._angular_derivative(elbow, delta), 4e-5)
        self.assertGreater(abs(elbow_tangent[2]), 1e-4)
        knee_delta = (measured["shin.L"][0] * (next_pose.time_seconds - plan.time_seconds), 0.0, 0.0)
        knee_tangent = self._rotation_rows(evidence, "reference_generalized_increment", "shin.L")
        self.assertGreater(abs(knee[0]), 1e-3)
        self._assert_vector(knee_tangent, self._angular_derivative(knee, knee_delta), 5e-5)
        self.assertEqual(knee_tangent[1:], (0.0, 0.0))

    # [INTRODUCED 2026-11-29T16:39:03+08:00]
    # TASK: 7D-4
    # FUNCTION: test_t09_nonzero_targets_coordinate_multiple_body_regions
    # PURPOSE: Exercise the projection with nonzero CoM and angular momentum in multiple regions.
    # REASON: Cover T09 in the frozen articulated coordination suite.
    def test_t09_nonzero_targets_coordinate_multiple_body_regions(self):
        bridge, plan, first = self._bootstrap()
        planned = self._next(plan)
        motion = self._math_target(planned, first.body_motion_state,
                                   displacement=(0.0004, -0.0003, 0.0002), endpoint_h=(0.02, 0.01, -0.03))
        effective, evidence = self._coordinate(bridge, planned, motion_target=motion)
        self._assert_residuals(evidence)
        self.assertTrue(evidence["candidate_rom_valid"])
        changed = {
            region for region, bones in (
                ("torso", ("pelvis", "spine", "neck", "head")),
                ("arms", ("upper_arm.L", "upper_arm.R", "forearm.L", "forearm.R")),
                ("legs", ("thigh.L", "thigh.R", "shin.L", "shin.R")),
            )
            if any(math.dist(self._rotation_rows(evidence, "geometric_increment", bone),
                             self._rotation_rows(evidence, "reference_generalized_increment", bone)) > 1e-8
                   for bone in bones)
        }
        self.assertGreaterEqual(len(changed), 2)
        self.assertIsNot(effective, planned)

    # [INTRODUCED 2026-11-29T16:39:03+08:00]
    # TASK: 7D-4
    # FUNCTION: test_t10_redundant_and_repeated_constraints_are_finite
    # PURPOSE: Exercise repeated equalities and the Root and pelvis redundancy.
    # REASON: Cover T10 in the frozen articulated coordination suite.
    def test_t10_redundant_and_repeated_constraints_are_finite(self):
        import numpy as np

        bridge, plan, _ = self._bootstrap()
        planned = self._next(plan)
        _, reference = self._coordinate(bridge, planned)
        original_lstsq = np.linalg.lstsq
        repeated_ranks = []

        def repeat_constraint(matrix, rhs, *args, **kwargs):
            if matrix.shape[1] > 3:
                self.assertLess(np.linalg.matrix_rank(matrix), matrix.shape[1])
                matrix = np.vstack((matrix, matrix[0]))
                rhs = np.append(rhs, rhs[0])
                solution = original_lstsq(matrix, rhs, *args, **kwargs)
                repeated_ranks.append(solution[2])
                self.assertLess(solution[2], matrix.shape[0])
                return solution
            return original_lstsq(matrix, rhs, *args, **kwargs)

        with patch.object(np.linalg, "lstsq", side_effect=repeat_constraint):
            _, redundant = self._coordinate(bridge, planned)
        self.assertEqual(repeated_ranks, [redundant["constraint_rank"]])
        self.assertTrue(all(math.isfinite(v) for v in redundant["geometric_increment"]))
        self._assert_vector(redundant["geometric_increment"], reference["geometric_increment"])
        self._assert_residuals(redundant)

    # [INTRODUCED 2026-11-29T16:39:03+08:00]
    # TASK: 7D-4
    # FUNCTION: test_t11_locked_feet_keep_world_targets_and_separate_contact_evidence
    # PURPOSE: Verify fixed lock targets with separate physical compliance evidence.
    # REASON: Cover T11 in the frozen articulated coordination suite.
    def test_t11_locked_feet_keep_world_targets_and_separate_contact_evidence(self):
        bridge, plan, first = self._bootstrap()
        planned = self._next(plan)
        effective, math_evidence = self._coordinate(bridge, planned)
        # [INTRODUCED 2026-11-29T22:07:08+08:00]
        # TASK: 7D-5 FIX-2
        # FUNCTION: test_t11_locked_feet_keep_world_targets_and_separate_contact_evidence
        # PURPOSE: Check appended Pole values separately from the locked contact contract.
        # REASON: Controller geometry now adds only the Pole to these locked targets.
        for limb in ("foot_L", "foot_R"):
            target = getattr(effective, limb)
            original = getattr(planned, limb)
            self.assertIsNotNone(target.pole_hint_world_xyz)
            self.assertEqual(replace(target, pole_hint_world_xyz=original.pole_hint_world_xyz), original)
        self.assertNotIn("actual_tracking_satisfied", math_evidence)
        for limb in ("foot_L", "foot_R"):
            self.assertIn(f"{limb}_anchor", math_evidence["constraint_residuals"])
            self.assertNotIn(f"{limb}_endpoint", math_evidence["constraint_residuals"])
        # [INTRODUCED 2026-11-30T00:35:35+08:00]
        # TASK: 7D-5 FIX-4
        # FUNCTION: test_t11_locked_feet_keep_world_targets_and_separate_contact_evidence
        # PURPOSE: Compare all four WBC seeds with the actual production coordination result.
        # REASON: Verify retained native inputs together with unchanged world anchors.
        with (
            patch.object(bridge.controller, "_execute_frame_dispatch",
                         wraps=bridge.controller._execute_frame_dispatch) as dispatch,
            patch.object(wbc_module, "evaluate_foot_support",
                         wraps=wbc_module.evaluate_foot_support) as support,
        ):
            second = bridge.execute_frame(planned, keyframe=False)
        dispatch.assert_called_once()
        self.assertEqual([call.args[1] for call in support.call_args_list], ["L", "R"])
        seeds = dispatch.call_args.args[0].leg_ik_seed_rotations_deg
        self.assertEqual(set(seeds), {"thigh.L", "shin.L", "thigh.R", "shin.R"})
        for call in support.call_args_list:
            side = call.args[1]
            self.assertIs(call.kwargs["use_legacy_prebend"], False)
            command = second.articulated_coordination["ik_controller_targets"][f"foot_{side}"]
            for bone in (f"thigh.{side}", f"shin.{side}"):
                expected = command["candidate_joint_rotations_rad"][bone]
                self._assert_vector(seeds[bone], tuple(math.degrees(value) for value in expected))
                self._assert_vector(self.arm.pose.bones[bone].rotation_euler, expected)
        for limb in ("foot_L", "foot_R"):
            source = first.multi_contact.effective_contacts[limb]
            observed = second.multi_contact.effective_contacts[limb]
            self.assertEqual(observed.world_position, source.world_position)
            self.assertTrue(observed.last_compliance_result.is_valid)
            self.assertTrue(get_foot_support_state(self.arm, limb[-1])["is_locked"])
        self.assertTrue(second.articulated_coordination["actual_tracking_satisfied"])

        # [INTRODUCED 2026-11-29T18:16:00+08:00]
        # TASK: 7D-4 FIX-2 BUG-03
        # FUNCTION: test_t11_locked_feet_keep_world_targets_and_separate_contact_evidence
        # PURPOSE: Reject conflicting persistent foot lock targets before WBC dispatch without mutating committed Bridge or Tracker state.
        # REASON: Cover BUG-03 persistent foot anchor enforcement on both feet.
        for limb in ("foot_L", "foot_R"):
            with self.subTest(limb=limb):
                committed_source = bridge._last_dynamics_source
                committed_contacts = bridge.last_multi_contact
                committed_frame = bridge._last_frame
                history_size = len(
                    bridge.kinematics_tracker._history
                )

                original_foot = getattr(planned, limb)
                xyz = original_foot.world_xyz

                changed_foot = replace(
                    original_foot,
                    world_xyz=(
                        xyz[0], xyz[1] + 0.02, xyz[2]
                    ),
                )

                invalid = self._next(
                    planned,
                    **{limb: changed_foot},
                )

                with patch.object(
                    bridge.controller,
                    "execute_frame",
                    wraps=bridge.controller.execute_frame,
                ) as wbc:
                    with self.assertRaisesRegex(
                        ValueError,
                        "ARTICULATED_LOCK_CONFLICT",
                    ):
                        bridge.execute_frame(
                            invalid, keyframe=False
                        )

                    wbc.assert_not_called()

                self.assertIs(
                    bridge._last_dynamics_source,
                    committed_source,
                )
                self.assertIs(
                    bridge.last_multi_contact,
                    committed_contacts,
                )
                self.assertEqual(
                    bridge._last_frame,
                    committed_frame,
                )
                self.assertEqual(
                    len(bridge.kinematics_tracker._history),
                    history_size,
                )

                lock = get_foot_support_state(
                    self.arm, limb[-1]
                )

                self.assertTrue(lock["is_locked"])

                self._assert_vector(
                    tuple(lock["contact_world"]),
                    (
                        xyz[0],
                        xyz[1],
                        xyz[2] - bridge_module.ANKLE_REST_Z,
                    ),
                    tolerance=1e-5,
                )

    # [INTRODUCED 2026-11-29T16:39:03+08:00]
    # TASK: 7D-4
    # FUNCTION: test_t12_world_and_root_local_hands_use_final_root_once
    # PURPOSE: Verify the position mapping of both wrist coordinate spaces and the Root-local pole.
    # REASON: Cover T12 in the frozen articulated coordination suite.
    def test_t12_world_and_root_local_hands_use_final_root_once(self):
        bridge, plan, _ = self._bootstrap()
        # [INTRODUCED 2026-11-30T01:12:18+08:00]
        # TASK: 7D FIX-124 TEST CLEANUP
        # FUNCTION: test_t12_world_and_root_local_hands_use_final_root_once
        # PURPOSE: Construct the ROOT_LOCAL Pole from a measured native IK bend.
        # REASON: Keep the coordinate-conversion fixture on the existing elbow's bend side.
        upper = self.arm.pose.bones["upper_arm.L"]
        forearm = self.arm.pose.bones["forearm.L"]
        elbow_pole = bpy.data.objects[ARM_POLE_TARGET_NAMES["L"]]
        shoulder = self.arm.matrix_world @ upper.head
        wrist = self.arm.matrix_world @ forearm.tail
        set_hand_ik_target(self.arm, "L", tuple(wrist.lerp(shoulder, 0.06)),
                           pole_world_xyz=tuple(elbow_pole.matrix_world.translation), influence=1.0)
        body, inertia = self._sample_arm_modes(bridge, 1.0, 1.0)
        wrist_l = body.pose.end_effectors["hand_L"]
        wrist_r = body.pose.end_effectors["hand_R"]

        shoulder = self.arm.matrix_world @ upper.head
        elbow = self.arm.matrix_world @ forearm.head
        axis = Vector(wrist_l) - shoulder
        self.assertGreater(axis.length, 1e-6)
        axis.normalize()
        elbow_offset = elbow - shoulder
        bend = elbow_offset - axis * elbow_offset.dot(axis)
        self.assertGreater(bend.length, 1e-6)
        pole_offset = elbow_pole.matrix_world.translation - shoulder
        axial = axis * pole_offset.dot(axis)
        pole_radius = (pole_offset - axial).length
        self.assertGreater(pole_radius, 1e-6)
        pole = tuple(shoulder + axial + bend.normalized() * pole_radius)
        new_offset = Vector(pole) - shoulder
        self.assertGreater(bend.dot(new_offset - axis * new_offset.dot(axis)), 0.0)
        left = PlannedHandTarget(wrist_l, enabled=True, position_space="ROOT_LOCAL", pole_hint_world_xyz=pole)
        right = PlannedHandTarget(wrist_r, enabled=True, position_space="WORLD")
        planned = self._next(plan, hand_L=left, hand_R=right)
        motion = self._math_target(planned, body, displacement=(0.0004, 0.0001, 0.0), endpoint_h=(0.01, 0.0, 0.02))
        effective, evidence = self._coordinate(
            bridge, planned, source_body=body, source_inertia=inertia, motion_target=motion,
        )
        # [INTRODUCED 2026-11-29T22:07:08+08:00]
        # TASK: 7D-5 FIX-2
        # FUNCTION: test_t12_world_and_root_local_hands_use_final_root_once
        # PURPOSE: Preserve the WORLD endpoint and compare authored fields separately.
        # REASON: The new Pole and previously unspecified rotation are native controller commands.
        self.assertIsNotNone(effective.hand_R.pole_hint_world_xyz)
        self.assertIsNotNone(effective.hand_R.rotation_deg)
        self.assertEqual(replace(effective.hand_R, pole_hint_world_xyz=None, rotation_deg=None), right)
        self.assertIs(planned.hand_L, left)
        original = Quaternion((0.0, 0.0, 1.0), math.radians(planned.root_yaw_deg))
        rotation = Quaternion(effective.root_orientation_quat_world) @ original.conjugated()
        for actual, previous in ((effective.hand_L.world_xyz, wrist_l), (effective.hand_L.pole_hint_world_xyz, pole)):
            expected = Vector(effective.root_position) + rotation @ (Vector(previous) - Vector(planned.root_position))
            self._assert_vector(actual, expected)
        self._assert_residuals(evidence)

    # [INTRODUCED 2026-11-29T16:39:03+08:00]
    # TASK: 7D-4
    # FUNCTION: test_t13_fk_outputs_and_mixed_ik_reservation
    # PURPOSE: Check that only FK candidates receive new FK targets.
    # REASON: Cover T13 in the frozen articulated coordination suite.
    def test_t13_fk_outputs_and_mixed_ik_reservation(self):
        bridge, plan, _ = self._bootstrap()
        # [INTRODUCED 2026-11-29T22:22:36+08:00]
        # TASK: 7D-5 FIX-2
        # FUNCTION: test_t13_fk_outputs_and_mixed_ik_reservation
        # PURPOSE: Exercise modeled full IK alongside the existing FK ownership checks.
        # REASON: Keep explicit coverage for rejection of unmodeled partial influence.
        shoulder = self.arm.matrix_world @ self.arm.pose.bones["upper_arm.L"].head
        wrist = self.arm.matrix_world @ self.arm.pose.bones["forearm.L"].tail
        set_hand_ik_target(self.arm, "L", tuple(wrist.lerp(shoulder, 0.06)), influence=1.0)
        body, inertia = self._sample_arm_modes(bridge, 1.0, 0.0)
        left = PlannedHandTarget(body.pose.end_effectors["hand_L"], enabled=True, weight=1.0)
        planned = self._next(plan, hand_L=left, fk_joint_rotations_deg={"upper_arm.R": (0.3, 0.1, 0.0)})
        effective, evidence = self._coordinate(
            bridge, planned, source_body=body, source_inertia=inertia, motion_target=self._math_target(planned, body),
        )
        self.assertIn("upper_arm.R", evidence["direct_control_bones"])
        self.assertIn("upper_arm.L", evidence["ik_reserved_bones"])
        self.assertIn("shin.L", evidence["ik_reserved_bones"])
        self.assertIsNot(effective.fk_joint_rotations_deg, planned.fk_joint_rotations_deg)
        self.assertIn("forearm.R", effective.fk_joint_rotations_deg)
        self.assertFalse(any(name.endswith(".L") for name in effective.fk_joint_rotations_deg))
        self.assertEqual(effective.hand_L.world_xyz, left.world_xyz)
        self.assertEqual(effective.hand_L.weight, 1.0)
        self.assertIsNotNone(effective.hand_L.pole_hint_world_xyz)
        mapping = evidence["ik_controller_targets"]["hand_L"]
        self.assertEqual(mapping["pole_world_xyz"], effective.hand_L.pole_hint_world_xyz)
        self.assertEqual(set(mapping["candidate_joint_rotations_rad"]),
                         {"upper_arm.L", "forearm.L", "hand.L"})

        partial = replace(planned, hand_L=replace(left, weight=0.4))
        with self.assertRaisesRegex(ValueError, "ARTICULATED_PARTIAL_IK_UNMODELED: hand_L"):
            self._coordinate(bridge, partial, source_body=body, source_inertia=inertia,
                             motion_target=self._math_target(partial, body))

    # [INTRODUCED 2026-11-29T16:39:03+08:00]
    # TASK: 7D-4
    # FUNCTION: test_t14_unknown_and_switching_control_modes_rejected
    # PURPOSE: Reject ambiguous modes and switching only in the opt-in path.
    # REASON: Cover T14 in the frozen articulated coordination suite.
    def test_t14_unknown_and_switching_control_modes_rejected(self):
        bridge, plan, first = self._bootstrap()
        body = first.body_motion_state
        modes = {**body.pose.joint_control_modes, "spine": "UNRESOLVED"}
        neither = self._next(plan)
        with self.assertRaisesRegex(ValueError, "UNRESOLVED"):
            self._coordinate(bridge, neither, source_body=replace(body, pose=replace(body.pose, joint_control_modes=modes)))
        weights = {**body.pose.limb_constraint_influences, "hand_L": {"ik": None, "rotation": 0.0}}
        with self.assertRaisesRegex(ValueError, "constraints"):
            self._coordinate(bridge, neither, source_body=replace(body, pose=replace(body.pose, limb_constraint_influences=weights)))
        switch = PlannedHandTarget(body.pose.end_effectors["hand_L"], enabled=True, weight=1.0)
        with self.assertRaisesRegex(ValueError, "control mode transition"):
            self._coordinate(bridge, self._next(plan, hand_L=switch))
        # [INTRODUCED 2026-11-29T17:07:15+08:00]
        # TASK: 7D-4 FIX-1 BUG-01
        # FUNCTION: test_t14_unknown_and_switching_control_modes_rejected
        # PURPOSE: Reuse the validated 7C-4 T21 legacy hand IK fixture.
        # REASON: Supply the complete world rotation target and preserve the existing wrist ROM.
        legacy = pipeline_fixture.TestTask7C4PipelineConfluence()
        rig, old, plan, first = legacy._bootstrap()
        hand, _ = legacy._hand_contact(rig)
        switch = replace(
            hand,
            contact_intent=False,
            is_locked=False,
            surface_id=None,
            contact_type=bridge_module.ContactType.FREE,
        )
        fk_targets = {
            **plan.fk_joint_rotations_deg,
            "upper_arm.R": (3.0, 0.0, 0.0),
        }
        result = old.execute_frame(
            legacy._next_pose(
                plan,
                hand_L=switch,
                fk_joint_rotations_deg=fk_targets,
            ),
            keyframe=False,
        )
        self.assertTrue(result.success)
        self.assertFalse(old.enable_articulated_coordination)
        self.assertTrue(result.wbc_result.end_effectors["hand_L"].enabled)
        self.assertIsNone(result.articulated_coordination)

    # [INTRODUCED 2026-11-29T16:39:03+08:00]
    # TASK: 7D-4
    # FUNCTION: test_t15_infeasible_rom_uses_existing_joint_validation
    # PURPOSE: Verify that the candidate is rejected by the frozen ROM model.
    # REASON: Cover T15 in the frozen articulated coordination suite.
    def test_t15_infeasible_rom_uses_existing_joint_validation(self):
        bridge, plan, _ = self._bootstrap()
        model = bridge.controller.joint_model
        for bone, target in (("forearm.L", (160.0, 0.0, 0.0)), ("upper_arm.L", (150.0, 80.0, 100.0))):
            with self.subTest(bone=bone):
                self.assertFalse(model.validate_rotations({bone: target}, in_degrees=True).is_valid)
                planned = self._next(plan, fk_joint_rotations_deg={bone: target})
                with self.assertRaisesRegex(ValueError, "candidate ROM violations"):
                    self._coordinate(bridge, planned)
                self.assertEqual(planned.fk_joint_rotations_deg[bone], target)

    # [INTRODUCED 2026-11-29T16:39:03+08:00]
    # TASK: 7D-4
    # FUNCTION: test_t16_inconsistent_equalities_and_nonfinite_inputs_never_dispatch_wbc
    # PURPOSE: Reject a rank-deficient inconsistent constraint before WBC invocation.
    # REASON: Cover T16 in the frozen articulated coordination suite.
    def test_t16_inconsistent_equalities_and_nonfinite_inputs_never_dispatch_wbc(self):
        bridge, plan, _ = self._bootstrap(locked=False)
        original = bridge_module.compute_body_geometric_jacobians

        def unresponsive_ankle(*args, **kwargs):
            cols, jv, jw, jc = original(*args, **kwargs)
            zeros = (ZERO,) * len(cols)
            return cols, {**jv, "foot_L": zeros}, {**jw, "foot_L": zeros}, jc

        with patch.object(bridge.controller, "execute_frame", wraps=bridge.controller.execute_frame) as wbc:
            invalid = self._next(plan, pelvis_location=(math.inf, 0.0, 0.0))
            with self.assertRaisesRegex(ValueError, "ARTICULATED_INFEASIBLE"):
                bridge.execute_frame(invalid, keyframe=False)
            left = replace(plan.foot_L, world_xyz=(plan.foot_L.world_xyz[0] + 0.01, *plan.foot_L.world_xyz[1:]))
            with patch.object(bridge_module, "compute_body_geometric_jacobians", side_effect=unresponsive_ankle):
                with self.assertRaisesRegex(ValueError, "constraint residuals.*foot_L_endpoint"):
                    bridge.execute_frame(self._next(plan, foot_L=left), keyframe=False)
            wbc.assert_not_called()

    # [INTRODUCED 2026-11-29T16:39:03+08:00]
    # TASK: 7D-4
    # FUNCTION: test_t17_one_dynamics_wbc_com_and_inertia_per_frame
    # PURPOSE: Count existing dynamics, pose dispatch and measurements.
    # REASON: Cover T17 in the frozen articulated coordination suite.
    def test_t17_one_dynamics_wbc_com_and_inertia_per_frame(self):
        bridge, plan, first = self._bootstrap()
        with (
            patch.object(bridge_module, "step_closed_loop_dynamics", wraps=bridge_module.step_closed_loop_dynamics) as step,
            patch.object(bridge.controller, "execute_frame", wraps=bridge.controller.execute_frame) as wbc,
            patch.object(wbc_module, "compute_whole_body_com", wraps=wbc_module.compute_whole_body_com) as com,
            patch.object(bridge_module, "compute_whole_body_inertia", wraps=compute_whole_body_inertia) as inertia,
        ):
            second = bridge.execute_frame(self._next(plan), keyframe=False)
        for operation in (step, wbc, com, inertia):
            operation.assert_called_once()
        self.assertIs(step.call_args.kwargs["state_curr"], first.dynamics_feedback_state)
        self.assertIs(inertia.call_args.kwargs["com_result"], second.wbc_result.com_result)

    # [INTRODUCED 2026-11-29T16:39:03+08:00]
    # TASK: 7D-4
    # FUNCTION: test_t18_actual_feedback_uses_tracker_and_interval_not_predictions
    # PURPOSE: Trace each feedback field to actual measured data and its intended time semantics.
    # REASON: Cover T18 in the frozen articulated coordination suite.
    def test_t18_actual_feedback_uses_tracker_and_interval_not_predictions(self):
        bridge, plan, first = self._bootstrap()
        actual = bridge.execute_frame(self._next(plan, spine_rotation_deg=(0.04, 0.02, -0.02)), keyframe=False)
        evidence = actual.articulated_coordination
        measured = actual.body_motion_state
        target = actual.dynamics_motion_target
        displacement = tuple(a - b for a, b in zip(measured.pose.com_world, first.body_motion_state.pose.com_world))
        self.assertEqual(evidence["actual_com_displacement"], displacement)
        self.assertEqual(evidence["actual_com_velocity_world"], measured.velocity.com_linear_velocity)
        self.assertEqual(evidence["actual_root_angular_velocity_world"], measured.velocity.root_angular_velocity)
        self.assertEqual(evidence["actual_angular_momentum_world"], actual.inertia_state.angular_momentum_body_com)
        self.assertEqual(evidence["actual_joint_angular_velocities_local_rad_per_sec"], measured.velocity.joint_angular_velocities)
        self.assertIn("geometric_increment", evidence)
        self.assertEqual(len(evidence["geometric_increment"]), 63)
        average = tuple(d / target.dt for d in evidence["target_com_displacement"])
        velocity = evidence["actual_com_velocity_world"]
        momentum = evidence["actual_angular_momentum_world"]
        self.assertAlmostEqual(evidence["actual_com_displacement_error"],
                               math.dist(displacement, evidence["target_com_displacement"]))
        self.assertAlmostEqual(evidence["actual_average_velocity_error"], math.dist(velocity, average))
        # [INTRODUCED 2026-11-29T21:44:58+08:00]
        # TASK: 7D-5 FIX-1
        # FUNCTION: test_t18_actual_feedback_uses_tracker_and_interval_not_predictions
        # PURPOSE: Verify endpoint feedback independently from the admitted predicted interval.
        # REASON: Preserve all assertions on measured interval state and the corrected published source.
        telemetry = actual.dynamics_telemetry
        predicted_interval_v = tuple(
            (end - start) / target.dt for start, end in zip(
                telemetry.state_current.com_position_world, telemetry.state_next.com_position_world,
            )
        )
        dv = tuple(end - avg for end, avg in zip(telemetry.state_next.com_velocity_world, predicted_interval_v))
        dh = tuple(
            (end - start) * 0.5 for start, end in zip(
                telemetry.state_current.angular_momentum_about_com_world,
                telemetry.state_next.angular_momentum_about_com_world,
            )
        )
        expected_v = tuple(raw + correction for raw, correction in zip(measured.velocity.com_linear_velocity, dv))
        expected_h = tuple(raw + correction for raw, correction in zip(actual.inertia_state.angular_momentum_body_com, dh))
        estimated_v = evidence["estimated_endpoint_com_velocity_world"]
        estimated_h = evidence["estimated_endpoint_angular_momentum_world"]
        self._assert_vector(estimated_v, expected_v)
        self._assert_vector(estimated_h, expected_h)
        self._assert_vector(evidence["predicted_interval_com_velocity_world"], predicted_interval_v)
        self._assert_vector(evidence["endpoint_velocity_correction_world"], dv)
        self._assert_vector(evidence["endpoint_momentum_correction_world"], dh)
        self.assertEqual(evidence["feedback_time_semantics"], "MEASURED_INTERVAL_CORRECTED_ENDPOINT_ESTIMATE")
        feedback = actual.dynamics_feedback_state
        self.assertEqual(feedback.com_velocity_world, estimated_v)
        self.assertEqual(feedback.angular_momentum_about_com_world, estimated_h)
        self.assertIsNot(feedback, telemetry.state_next)
        self.assertIs(bridge._last_dynamics_source[4], telemetry)
        self.assertAlmostEqual(evidence["actual_endpoint_velocity_error"],
                               math.dist(estimated_v, target.predicted_com_velocity_world))
        self.assertAlmostEqual(evidence["actual_angular_momentum_interval_error"],
                               math.dist(momentum, evidence["target_average_angular_momentum"]))
        self.assertAlmostEqual(evidence["actual_endpoint_angular_momentum_error"],
                               math.dist(estimated_h, target.predicted_angular_momentum_about_com_world))
        self.assertTrue(evidence["actual_tracking_satisfied"])

    # [INTRODUCED 2026-11-29T16:39:03+08:00]
    # TASK: 7D-4
    # FUNCTION: test_t19_precommit_rollback_and_post_commit_lockout
    # PURPOSE: Exercise precommit reversal and downstream commit failure without state publication.
    # REASON: Cover T19 in the frozen articulated coordination suite.
    def test_t19_precommit_rollback_and_post_commit_lockout(self):
        for failure in ("tracking", "ROM", "contact", "keyframe", "Tracker"):
            with self.subTest(failure=failure):
                bridge, plan, first = self._bootstrap()
                source = bridge._last_dynamics_source
                baseline_scene = joint_fixture.TestTask7D1JointSpaceContract._scene_state(self)
                baseline_root = self.root.matrix_world.copy()
                real_dispatch = bridge.controller._execute_frame_dispatch
                real_update = bridge.kinematics_tracker.update
                root = self.root

                class FailedKeyframeRoot:
                    def __getattr__(self, name):
                        return getattr(root, name)

                    def keyframe_insert(self, data_path, **kwargs):
                        return False if data_path == "rotation_quaternion" else root.keyframe_insert(data_path, **kwargs)

                def reject_tracker_commit(*args, **kwargs):
                    if kwargs.get("commit", True):
                        raise RuntimeError("injected Tracker commit failure")
                    return real_update(*args, **kwargs)

                def excessive_measurement(*args, **kwargs):
                    state = compute_whole_body_inertia(*args, **kwargs)
                    return replace(state, angular_momentum_body_com=(5.0, 0.0, 0.0))

                def reject_actual_rom(*args, **kwargs):
                    result = real_dispatch(*args, **kwargs)
                    return replace(result, success=False, has_rom_violation=True)

                with ExitStack() as stack:
                    if failure == "tracking":
                        stack.enter_context(patch.object(bridge_module, "compute_whole_body_inertia", side_effect=excessive_measurement))
                        expected = "ARTICULATED_TRACKING_FAILURE"
                    elif failure == "ROM":
                        stack.enter_context(patch.object(bridge.controller, "_execute_frame_dispatch", side_effect=reject_actual_rom))
                        expected = "WBC frame"
                    elif failure == "contact":
                        stack.enter_context(patch.object(bridge.environment, "query_ground_support_at",
                                                         side_effect=RuntimeError("injected contact query failure")))
                        expected = "contact query failure"
                    elif failure == "keyframe":
                        bridge.root_obj = FailedKeyframeRoot()
                        expected = "keyframe"
                    else:
                        stack.enter_context(patch.object(bridge.kinematics_tracker, "update", side_effect=reject_tracker_commit))
                        expected = "Tracker commit failure"
                    with self.assertRaisesRegex((ValueError, RuntimeError), expected):
                        bridge.execute_frame(self._next(plan), keyframe=failure == "keyframe")

                self.assertIs(bridge._last_dynamics_source, source)
                self.assertEqual(bridge._last_frame, first.frame)
                self.assertIs(bridge.last_multi_contact, first.multi_contact)
                self.assertEqual(len(bridge.kinematics_tracker._history), 1)
                self.assertIs(bridge.kinematics_tracker._history[0], first.body_motion_state)
                if failure in ("keyframe", "Tracker"):
                    self.assertTrue(bridge._dynamics_requires_reinitialization)
                    with self.assertRaisesRegex(RuntimeError, "reinitialization"):
                        bridge.execute_frame(self._next(plan), keyframe=False)
                else:
                    for measured, previous in zip(self.root.matrix_world, baseline_root):
                        self._assert_vector(measured, previous)
                    after = joint_fixture.TestTask7D1JointSpaceContract._scene_state(self)
                    self.assertEqual(after[0:2], baseline_scene[0:2])
                    self.assertEqual(after[4], baseline_scene[4])
                    for name, attributes in baseline_scene[2].items():
                        self.assertEqual(after[2][name][2:], attributes[2:])
                        for row, previous in zip(after[2][name][1], attributes[1]):
                            self._assert_vector(row, previous)
                    for name, (_, matrix, basis, constraints) in baseline_scene[3].items():
                        _, actual_matrix, actual_basis, actual_constraints = after[3][name]
                        self.assertEqual(actual_constraints, constraints)
                        for actual_rows, expected_rows in ((actual_matrix, matrix), (actual_basis, basis)):
                            for row, previous in zip(actual_rows, expected_rows):
                                self._assert_vector(row, previous)

    # [INTRODUCED 2026-11-29T16:39:03+08:00]
    # TASK: 7D-4
    # FUNCTION: test_t20_three_continuous_real_coordinated_production_frames
    # PURPOSE: Verify three consecutive coordinated frames through the actual production path.
    # REASON: Cover T20 in the frozen articulated coordination suite.
    def test_t20_three_continuous_real_coordinated_production_frames(self):
        bridge, plan, previous = self._bootstrap()
        joint_motions = []
        last_candidate = []
        for index in range(1, 4):
            sign = 1.0 if index % 2 else -1.0
            plan = self._next(
                plan, spine_rotation_deg=(0.04 * sign, 0.025 * index, -0.025 * sign),
                fk_joint_rotations_deg={"upper_arm.R": (0.05 * index, -0.03 * sign, 0.025)},
                foot_L=replace(plan.foot_L, world_xyz=(
                    plan.foot_L.world_xyz[0], plan.foot_L.world_xyz[1] + 0.0004, plan.foot_L.world_xyz[2],
                ), is_locked=False, contact_intent=False),
            )
            result = bridge.execute_frame(plan, keyframe=False)
            evidence = result.articulated_coordination
            self.assertTrue(result.success, result.unmet_constraints)
            self.assertFalse(result.dynamics_bootstrap)
            self.assertIs(result.dynamics_telemetry.state_current, previous.dynamics_feedback_state)
            self.assertEqual(evidence["source_frame"], previous.frame)
            self.assertIs(bridge._last_dynamics_source[0], result.body_motion_state)
            self.assertIs(bridge._last_dynamics_source[3], result.inertia_state)
            self.assertTrue(evidence["actual_tracking_satisfied"])
            self.assertFalse(result.wbc_result.rom_validation.violations)
            self.assertTrue(result.multi_contact.effective_contacts["foot_R"].last_compliance_result.is_valid)
            for limb in ("foot_L", "foot_R"):
                self.assertTrue(result.wbc_result.end_effectors[limb].enabled)
                self.assertLessEqual(result.wbc_result.end_effectors[limb].position_error_m, 0.005)
            joint_motions.append(result.body_motion_state.velocity.joint_angular_velocities)
            last_candidate.append(evidence["geometric_increment"])
            previous = result
        self.assertTrue(any(any(abs(v) > 1e-6 for v in rates["shin.L"]) for rates in joint_motions))
        self.assertTrue(any(any(abs(v) > 1e-6 for v in rates["spine"]) for rates in joint_motions))
        self.assertTrue(any(any(abs(v) > 1e-6 for v in rates["upper_arm.R"]) for rates in joint_motions))
        self.assertTrue(any(any(abs(v) > 1e-6 for v in row[9:]) for row in last_candidate))


    # [INTRODUCED 2026-11-29T21:44:58+08:00]
    # TASK: 7D-5 FIX-1
    # FUNCTION: test_t21_corrected_endpoint_is_next_dynamics_source
    # PURPOSE: Exercise three real production frames with locked feet and default gravity.
    # REASON: Verify corrected feedback causality and the upstream endpoint consistency gate.
    def test_t21_corrected_endpoint_is_next_dynamics_source(self):
        rig = self._scene()
        config = ClosedLoopControllerConfig()
        bridge = KinematicBridgeExecutor(
            self.arm, self.root, environment=rig["query"], default_fps=self.rig_config.fps,
            dynamics_config=config, enable_articulated_coordination=True,
        )
        plan = pipeline_fixture.TestTask7C4PipelineConfluence._planned(
            self, rig, pelvis_location=(0.0, -0.03, 0.0),
        )
        plan = replace(
            plan,
            foot_L=replace(plan.foot_L, is_locked=True, contact_intent=True),
            foot_R=replace(plan.foot_R, is_locked=True, contact_intent=True),
        )
        first = bridge.execute_frame(plan, keyframe=False)
        self.assertTrue(first.success, first.unmet_constraints)
        self.assertTrue(first.dynamics_bootstrap)
        self.assertIsNone(first.articulated_coordination)
        self.assertIsNone(bridge._last_dynamics_source[4])
        self.assertEqual(first.dynamics_feedback_state.com_velocity_world,
                         first.body_motion_state.velocity.com_linear_velocity)
        self.assertEqual(first.dynamics_feedback_state.angular_momentum_about_com_world,
                         first.inertia_state.angular_momentum_body_com)

        results = []
        for _ in range(2):
            time_sec = plan.time_seconds + 1.0 / self.rig_config.fps
            u = time_sec / 4.0
            a = math.sin(math.pi * u) ** 2
            b = a * math.sin(2.0 * math.pi * u)
            plan = self._next(
                plan, root_position=(0.0, -8.0, -0.04 * a),
                pelvis_location=(0.0, -0.03 - 0.04 * a, 0.0),
                spine_rotation_deg=(4.0 * a, 3.0 * b, 2.0 * b),
                fk_joint_rotations_deg={
                    "upper_arm.L": (8.0 * a + 4.0 * b, 0.0, 0.0),
                    "upper_arm.R": (8.0 * a - 4.0 * b, 0.0, 0.0),
                },
            )
            result = bridge.execute_frame(plan, keyframe=False)
            self.assertTrue(result.success, result.unmet_constraints)
            self.assertEqual(set(result.multi_contact.effective_contacts), {"foot_L", "foot_R"})
            results.append(result)

        second, third = results
        previous = second.dynamics_telemetry
        self.assertIs(previous.state_current, first.dynamics_feedback_state)
        previous_dt = previous.state_next.timestamp - previous.state_current.timestamp
        raw_velocity = second.body_motion_state.velocity.com_linear_velocity
        raw_momentum = second.inertia_state.angular_momentum_body_com
        expected_velocity = tuple(
            measured + end_v - (end_c - start_c) / previous_dt
            for measured, end_v, start_c, end_c in zip(
                raw_velocity, previous.state_next.com_velocity_world,
                previous.state_current.com_position_world, previous.state_next.com_position_world,
            )
        )
        correction_h = tuple(
            (end - start) / 2.0 for start, end in zip(
                previous.state_current.angular_momentum_about_com_world,
                previous.state_next.angular_momentum_about_com_world,
            )
        )
        self.assertGreater(math.hypot(*correction_h), 1e-8)
        expected_momentum = tuple(measured + delta for measured, delta in zip(raw_momentum, correction_h))
        self._assert_vector(second.dynamics_feedback_state.com_velocity_world, expected_velocity)
        self._assert_vector(second.dynamics_feedback_state.angular_momentum_about_com_world, expected_momentum)
        self.assertIsNot(second.dynamics_feedback_state, previous.state_next)
        self.assertIs(third.dynamics_telemetry.state_current, second.dynamics_feedback_state)
        endpoint = third.dynamics_telemetry.state_next.angular_momentum_about_com_world
        expected_mid = tuple((a + b) / 2.0 for a, b in zip(expected_momentum, endpoint))
        raw_mid = tuple((a + b) / 2.0 for a, b in zip(raw_momentum, endpoint))
        observed_mid = third.articulated_coordination["target_average_angular_momentum"]
        self._assert_vector(observed_mid, expected_mid)
        self.assertGreater(math.dist(observed_mid, raw_mid), 1e-9)

        source = second.dynamics_feedback_state
        for field, mismatch in (
            ("com_velocity_world", "source_velocity"),
            ("angular_momentum_about_com_world", "source_momentum"),
        ):
            with self.subTest(field=field):
                value = getattr(source, field)
                rejected = replace(source, **{field: (value[0] + 0.25, *value[1:])})
                trial_telemetry = replace(third.dynamics_telemetry, state_current=rejected)
                with self.assertRaisesRegex(ValueError, f"expected_source_endpoint_.* must agree with {mismatch}"):
                    bridge_module.convert_dynamics_result_to_motion_target(
                        body_motion=second.body_motion_state, source_state=rejected,
                        dynamics_result=trial_telemetry, target_frame=third.frame,
                        target_time_sec=third.body_motion_state.pose.time_sec,
                        dt=third.dynamics_motion_target.dt, source_interval_telemetry=previous,
                        source_interval_inertia=second.inertia_state,
                    )


    # [INTRODUCED 2026-11-29T22:07:08+08:00]
    # TASK: 7D-5 FIX-2
    # FUNCTION: _knee_poles
    # PURPOSE: Build independent world points for the two bend planes.
    # REASON: Use measured knee position rather than a fixed scene coordinate.
    def _knee_poles(self, lateral=0.0):
        return {
            side: tuple(self.arm.matrix_world @ self.arm.pose.bones[f"shin.{side}"].head
                        + Vector((sign * lateral, 0.2, 0.0)))
            for side, sign in (("L", -1.0), ("R", 1.0))
        }


    # [INTRODUCED 2026-11-29T22:07:08+08:00]
    # TASK: 7D-5 FIX-2
    # FUNCTION: _locked_controller_snapshot
    # PURPOSE: Capture the existing rig controls and all lock metadata.
    # REASON: Assert physical lock identity before and after dispatch or rollback.
    def _locked_controller_snapshot(self, side):
        foot = bpy.data.objects[IK_TARGET_NAMES[side]]
        pole = bpy.data.objects[POLE_TARGET_NAMES[side]]
        # [INTRODUCED 2026-11-30T01:12:18+08:00]
        # TASK: 7D FIX-124 TEST CLEANUP
        # FUNCTION: _locked_controller_snapshot
        # PURPOSE: Copy present lock properties into detached numeric values.
        # REASON: Keep metadata comparisons exact without retaining Blender RNA array references.
        metadata = {}
        for key in FOOT_LOCK_METADATA_KEYS:
            if key not in foot:
                continue
            value = foot[key]
            if hasattr(value, "to_list"):
                metadata[key] = tuple(value.to_list())
            elif isinstance(value, (tuple, list)):
                metadata[key] = tuple(value)
            else:
                metadata[key] = value
        return (tuple(map(tuple, foot.matrix_world)), tuple(pole.matrix_world.translation),
                bool(foot.get("is_locked", False)), metadata)


    # [INTRODUCED 2026-11-29T22:07:08+08:00]
    # TASK: 7D-5 FIX-2
    # FUNCTION: test_t22_bilateral_world_pole_reaches_native_new_lock
    # PURPOSE: Check the new-lock path on the real rig.
    # REASON: Verify distinct PlannedFootTarget values survive conversion and native dispatch.
    def test_t22_bilateral_world_pole_reaches_native_new_lock(self):
        bridge, plan, _ = self._bootstrap(enabled=False, locked=False)
        poles = self._knee_poles(0.02)
        planned = self._next(plan, **{
            f"foot_{side}": replace(getattr(plan, f"foot_{side}"), is_locked=True,
                                    contact_intent=True, pole_hint_world_xyz=pole)
            for side, pole in poles.items()
        })
        targets = bridge_module.convert_planned_pose_to_wbc_targets(planned)
        # [INTRODUCED 2026-11-29T22:22:36+08:00]
        # TASK: 7D-5 FIX-2
        # FUNCTION: test_t22_bilateral_world_pole_reaches_native_new_lock
        # PURPOSE: Observe the actual Pole immediately after the full lock call returns.
        # REASON: Detect any overwrite during final support evaluation.
        original_lock = wbc_module.lock_foot_contact
        returned_poles = {}

        # [INTRODUCED 2026-11-29T22:22:36+08:00]
        # TASK: 7D-5 FIX-2
        # FUNCTION: test_t22_bilateral_world_pole_reaches_native_new_lock.observe_completed_lock
        # PURPOSE: Capture the evaluated controller after lock completion.
        # REASON: Include the final support evaluation in the observation.
        def observe_completed_lock(arm, side, **kwargs):
            support = original_lock(arm, side, **kwargs)
            returned_poles[side] = tuple(bpy.data.objects[POLE_TARGET_NAMES[side]].matrix_world.translation)
            return support

        with patch.object(wbc_module, "lock_foot_contact", side_effect=observe_completed_lock) as lock:
            result = bridge.execute_frame(planned, keyframe=False)
        self.assertTrue(result.success, result.unmet_constraints)
        self.assertEqual(lock.call_count, 2)
        for call in lock.call_args_list:
            side = call.args[1]
            self.assertEqual(getattr(targets, f"foot_{side}").pole_hint_world_xyz, poles[side])
            self.assertEqual(call.kwargs["pole_world_xyz"], poles[side])
            self._assert_vector(returned_poles[side], poles[side])
            self._assert_vector(bpy.data.objects[POLE_TARGET_NAMES[side]].matrix_world.translation, poles[side])

        # [INTRODUCED 2026-11-30T00:35:35+08:00]
        # TASK: 7D-5 FIX-4
        # FUNCTION: test_t22_bilateral_world_pole_reaches_native_new_lock
        # PURPOSE: Observe both nested support routes after WBC enters a first lock with seeds.
        # REASON: The final support call must preserve both chains for explicit and default Pole placement.
        for explicit_pole in (True, False):
            with self.subTest(explicit_pole=explicit_pole):
                bridge, plan, _ = self._bootstrap(locked=False)
                planned = self._next(plan, foot_L=replace(plan.foot_L, is_locked=True, contact_intent=True),
                                     foot_R=replace(plan.foot_R, is_locked=True, contact_intent=True))
                effective, evidence = self._coordinate(bridge, planned)
                with (
                    patch.object(wbc_module, "lock_foot_contact", wraps=wbc_module.lock_foot_contact) as lock,
                    patch.object(foot_contact_module, "evaluate_foot_support",
                                 wraps=foot_contact_module.evaluate_foot_support) as final_support,
                    patch.object(foot_contact_module, "_apply_ik_prebend_hint",
                                 wraps=foot_contact_module._apply_ik_prebend_hint) as prebend,
                ):
                    if explicit_pole:
                        result = bridge.execute_frame(planned, keyframe=False)
                        evidence = result.articulated_coordination
                    else:
                        targets = bridge_module.convert_planned_pose_to_wbc_targets(replace(
                            effective, foot_L=planned.foot_L, foot_R=planned.foot_R,
                        ))
                        targets.leg_ik_seed_rotations_deg = {
                            bone: tuple(math.degrees(value) for value in angles)
                            for limb in ("foot_L", "foot_R")
                            for bone, angles in evidence["ik_controller_targets"][limb]["candidate_joint_rotations_rad"].items()
                            if bone.startswith(("thigh.", "shin."))
                        }
                        result = bridge.controller.execute_frame(targets=targets)
                self.assertTrue(result.success, result.unmet_constraints)
                prebend.assert_not_called()
                for calls in (lock.call_args_list, final_support.call_args_list):
                    self.assertEqual([call.args[1] for call in calls], ["L", "R"])
                    for call in calls:
                        self.assertIs(call.kwargs["use_legacy_prebend"], False)
                        self.assertEqual("pole_world_xyz" in call.kwargs, explicit_pole)
                for side in ("L", "R"):
                    command = evidence["ik_controller_targets"][f"foot_{side}"]
                    for bone in (f"thigh.{side}", f"shin.{side}"):
                        self._assert_vector(self.arm.pose.bones[bone].rotation_euler,
                                            command["candidate_joint_rotations_rad"][bone])


    # [INTRODUCED 2026-11-29T22:07:08+08:00]
    # TASK: 7D-5 FIX-2
    # FUNCTION: test_t23_persistent_double_support_changes_bend_planes_without_relocking
    # PURPOSE: Check actual knee motion under a persistent double lock.
    # REASON: Both controller anchors and all seven metadata fields must survive the Pole update.
    def test_t23_persistent_double_support_changes_bend_planes_without_relocking(self):
        bridge, plan, _ = self._bootstrap(enabled=False)
        before = {side: self._locked_controller_snapshot(side) for side in ("L", "R")}
        knees = {side: (self.arm.matrix_world @ self.arm.pose.bones[f"shin.{side}"].head).copy()
                 for side in before}
        poles = self._knee_poles(0.012)
        planned = self._next(plan, **{
            f"foot_{side}": replace(getattr(plan, f"foot_{side}"), pole_hint_world_xyz=pole)
            for side, pole in poles.items()
        })
        with patch.object(wbc_module, "lock_foot_contact", wraps=wbc_module.lock_foot_contact) as relock:
            result = bridge.execute_frame(planned, keyframe=False)
        self.assertTrue(result.success, result.unmet_constraints)
        relock.assert_not_called()
        for side in before:
            current = self._locked_controller_snapshot(side)
            self.assertEqual((current[0], *current[2:]), (before[side][0], *before[side][2:]))
            self._assert_vector(current[1], poles[side])
            actual_knee = self.arm.matrix_world @ self.arm.pose.bones[f"shin.{side}"].head
            self.assertGreater(math.dist(actual_knee, knees[side]), 1e-5)

        # [INTRODUCED 2026-11-30T00:36:46+08:00]
        # TASK: 7D-5 FIX-4
        # FUNCTION: test_t23_persistent_double_support_changes_bend_planes_without_relocking
        # PURPOSE: Verify knee-plane motion through the opt-in production bridge.
        # REASON: Both locked anchors must remain valid while native IK consumes each upstream seed and Pole.
        bridge, plan, first = self._bootstrap()
        before = {side: self._locked_controller_snapshot(side) for side in ("L", "R")}
        poles = self._knee_poles(0.006)
        planned = self._next(plan, **{
            f"foot_{side}": replace(getattr(plan, f"foot_{side}"), pole_hint_world_xyz=pole)
            for side, pole in poles.items()
        })
        with (
            patch.object(wbc_module, "lock_foot_contact", wraps=wbc_module.lock_foot_contact) as relock,
            patch.object(wbc_module, "evaluate_foot_support", wraps=wbc_module.evaluate_foot_support) as support,
            patch.object(foot_contact_module, "_apply_ik_prebend_hint",
                         wraps=foot_contact_module._apply_ik_prebend_hint) as prebend,
        ):
            result = bridge.execute_frame(planned, keyframe=False)
        self.assertTrue(result.success, result.unmet_constraints)
        relock.assert_not_called()
        prebend.assert_not_called()
        self.assertEqual([call.args[1] for call in support.call_args_list], ["L", "R"])
        for call in support.call_args_list:
            side = call.args[1]
            limb = f"foot_{side}"
            hinge = f"shin.{side}"
            self.assertIs(call.kwargs["use_legacy_prebend"], False)
            self._assert_vector(call.kwargs["pole_world_xyz"], poles[side])
            current = self._locked_controller_snapshot(side)
            self.assertEqual((current[0], *current[2:]), (before[side][0], *before[side][2:]))
            self._assert_vector(current[1], poles[side])
            contact = result.multi_contact.effective_contacts[limb]
            self.assertEqual(contact.world_position, first.multi_contact.effective_contacts[limb].world_position)
            source_knee = Matrix(first.body_motion_state.pose.bone_world_matrices[hinge]).translation
            actual_knee = self.arm.matrix_world @ self.arm.pose.bones[hinge].head
            self.assertGreater(math.dist(actual_knee, source_knee), 1e-5)
            self._assert_vector(actual_knee, result.articulated_coordination["actual_ik_controls"][limb]["actual_hinge_world_xyz"])


    # [INTRODUCED 2026-11-29T22:07:08+08:00]
    # TASK: 7D-5 FIX-2
    # FUNCTION: test_t24_released_foot_consumes_current_ankle_rotation_and_pole
    # PURPOSE: Check the actual released-foot controls.
    # REASON: An unlocked frame must not consume its previously committed anchor.
    def test_t24_released_foot_consumes_current_ankle_rotation_and_pole(self):
        bridge, plan, first = self._bootstrap(enabled=False)
        original = first.body_motion_state.pose.end_effectors["foot_L"]
        world = tuple(Vector(original) + Vector((0.002, 0.001, 0.002)))
        pole = self._knee_poles(0.008)["L"]
        target = replace(plan.foot_L, world_xyz=world, rotation_deg=(0.5, -0.3, 0.2),
                         is_locked=False, contact_intent=False, clamp_reach=False,
                         clamp_ground=False, pole_hint_world_xyz=pole)
        with patch.object(wbc_module, "set_foot_ik_target", wraps=wbc_module.set_foot_ik_target) as set_foot:
            result = bridge.execute_frame(self._next(plan, foot_L=target), keyframe=False)
        self.assertTrue(result.success, result.unmet_constraints)
        set_foot.assert_called_once()
        kwargs = set_foot.call_args.kwargs
        self.assertEqual(kwargs["world_xyz"], world)
        self.assertEqual(kwargs["foot_rotation_deg"], target.rotation_deg)
        self.assertIs(kwargs["clamp_reach"], False)
        self.assertIs(kwargs["clamp_ground"], False)
        self.assertEqual(kwargs["pole_world_xyz"], pole)
        self.assertFalse(get_foot_support_state(self.arm, "L")["is_locked"])
        self.assertNotIn("foot_L", result.multi_contact.effective_contacts)
        self._assert_vector(bpy.data.objects[IK_TARGET_NAMES["L"]].matrix_world.translation, world)
        self._assert_vector(bpy.data.objects[POLE_TARGET_NAMES["L"]].matrix_world.translation, pole)
        self.assertGreater(math.dist(original, world), 1e-3)

        # [INTRODUCED 2026-11-30T00:36:46+08:00]
        # TASK: 7D-5 FIX-4
        # FUNCTION: test_t24_released_foot_consumes_current_ankle_rotation_and_pole
        # PURPOSE: Trace unlock and swing alongside persistent support in both side orders.
        # REASON: Neither leg's release or placement may reseed the other leg.
        for swing, stance in (("L", "R"), ("R", "L")):
            with self.subTest(swing=swing):
                bridge, plan, first = self._bootstrap()
                limb = f"foot_{swing}"
                original = getattr(plan, limb)
                world = tuple(Vector(original.world_xyz) + Vector((0.0, 0.0004, 0.0)))
                target = replace(original, world_xyz=world, is_locked=False, contact_intent=False,
                                 clamp_reach=False, clamp_ground=False)
                with (
                    patch.object(wbc_module, "unlock_foot_contact", wraps=wbc_module.unlock_foot_contact) as unlock,
                    patch.object(wbc_module, "set_foot_ik_target", wraps=wbc_module.set_foot_ik_target) as set_foot,
                    patch.object(wbc_module, "evaluate_foot_support", wraps=wbc_module.evaluate_foot_support) as support,
                    patch.object(foot_contact_module, "_apply_ik_prebend_hint",
                                 wraps=foot_contact_module._apply_ik_prebend_hint) as contact_prebend,
                    patch.object(leg_ik_module, "_apply_ik_prebend_hint",
                                 wraps=leg_ik_module._apply_ik_prebend_hint) as ik_prebend,
                ):
                    result = bridge.execute_frame(self._next(plan, **{limb: target}), keyframe=False)
                self.assertTrue(result.success, result.unmet_constraints)
                for native, side in ((unlock, swing), (set_foot, swing), (support, stance)):
                    native.assert_called_once()
                    self.assertEqual(native.call_args.args[1], side)
                    self.assertIs(native.call_args.kwargs["use_legacy_prebend"], False)
                contact_prebend.assert_not_called()
                ik_prebend.assert_not_called()
                self.assertEqual(set_foot.call_args.kwargs["world_xyz"], world)
                self.assertFalse(get_foot_support_state(self.arm, swing)["is_locked"])
                self.assertNotIn(limb, result.multi_contact.effective_contacts)
                stance_limb = f"foot_{stance}"
                self.assertEqual(result.multi_contact.effective_contacts[stance_limb].world_position,
                                 first.multi_contact.effective_contacts[stance_limb].world_position)
                self._assert_vector(bpy.data.objects[IK_TARGET_NAMES[swing]].matrix_world.translation, world)
                for side in (swing, stance):
                    command = result.articulated_coordination["ik_controller_targets"][f"foot_{side}"]
                    for bone in (f"thigh.{side}", f"shin.{side}"):
                        self._assert_vector(self.arm.pose.bones[bone].rotation_euler,
                                            command["candidate_joint_rotations_rad"][bone])


    # [INTRODUCED 2026-11-29T22:07:08+08:00]
    # TASK: 7D-5 FIX-2
    # FUNCTION: test_t25_nonzero_root_rotation_preserves_world_pole
    # PURPOSE: Verify absolute world coordinates under full Root rotation.
    # REASON: Avoid applying the Root transform twice or substituting +Y.
    def test_t25_nonzero_root_rotation_preserves_world_pole(self):
        rig = self._scene()
        angles = (0.012, -0.016, 0.018)
        q = Euler(angles, "XYZ").to_quaternion()
        poles = self._knee_poles(0.015)
        planned = pipeline_fixture.TestTask7C4PipelineConfluence._planned(
            self, rig, pelvis_location=(0.0, -0.05, 0.0), root_orientation_quat_world=tuple(q),
        )
        planned = replace(planned, **{
            f"foot_{side}": replace(getattr(planned, f"foot_{side}"), pole_hint_world_xyz=pole)
            for side, pole in poles.items()
        })
        bridge = KinematicBridgeExecutor(self.arm, self.root, environment=rig["query"])
        result = bridge.execute_frame(planned, keyframe=False)
        self.assertTrue(result.success, result.unmet_constraints)
        self.assertLess(abs(Quaternion(result.body_motion_state.pose.root_orientation_quat).dot(q) - 1), 1e-6)
        for side, pole in poles.items():
            self._assert_vector(bpy.data.objects[POLE_TARGET_NAMES[side]].matrix_world.translation, pole)


    # [INTRODUCED 2026-11-29T22:07:08+08:00]
    # TASK: 7D-5 FIX-2
    # FUNCTION: test_t26_native_hand_mapping_and_partial_influence
    # PURPOSE: Check full arm controls in both coordinate spaces and preserve partial native influence.
    # REASON: Separate implemented commands from unobservable blended joint candidates.
    def test_t26_native_hand_mapping_and_partial_influence(self):
        weight = 1.0
        for space in ("WORLD", "ROOT_LOCAL"):
            with self.subTest(weight=weight, space=space):
                bridge, plan, _ = self._bootstrap()
                upper = self.arm.pose.bones["upper_arm.L"]
                elbow = self.arm.pose.bones["forearm.L"]
                shoulder = self.arm.matrix_world @ upper.head
                wrist = self.arm.matrix_world @ elbow.tail
                initial_pole = tuple(bpy.data.objects[ARM_POLE_TARGET_NAMES["L"]].matrix_world.translation)
                set_hand_ik_target(self.arm, "L", tuple(wrist.lerp(shoulder, 0.06)),
                                   pole_world_xyz=initial_pole, influence=weight)
                body, inertia = self._sample_arm_modes(bridge, weight, 0.0)
                pose = body.pose
                wrist = pose.end_effectors["hand_L"]
                pole = tuple(bpy.data.objects[ARM_POLE_TARGET_NAMES["L"]].matrix_world.translation)
                orientation = tuple(math.degrees(v) for v in Matrix(pose.bone_world_matrices["hand.L"]).to_euler("XYZ"))
                target = PlannedHandTarget(wrist, rotation_deg=orientation, enabled=True, weight=weight,
                                           pole_hint_world_xyz=pole, position_space=space)
                next_pose = self._next(plan, hand_L=target)
                effective, evidence = self._coordinate(
                    bridge, next_pose, source_body=body, source_inertia=inertia,
                    motion_target=self._math_target(next_pose, body),
                )
                effective_hand = effective.hand_L
                self.assertEqual(effective_hand.weight, weight)
                self.assertEqual(effective_hand.rotation_deg, orientation)
                expected_wrist, expected_pole = wrist, pole
                if space == "ROOT_LOCAL":
                    prior = Quaternion((0.0, 0.0, 1.0), math.radians(next_pose.root_yaw_deg))
                    rotation = Quaternion(effective.root_orientation_quat_world) @ prior.conjugated()
                    expected_wrist, expected_pole = (
                        Vector(effective.root_position) + rotation @ (Vector(value) - Vector(next_pose.root_position))
                        for value in (wrist, pole)
                    )
                self._assert_vector(effective_hand.world_xyz, expected_wrist)
                self._assert_vector(effective_hand.pole_hint_world_xyz, expected_pole)
                controls = bridge_module.convert_planned_pose_to_wbc_targets(effective).hand_L
                set_hand_ik_target(
                    self.arm, "L", controls.target_world_xyz, hand_rotation_deg=controls.target_rotation_deg,
                    pole_world_xyz=controls.pole_hint_world_xyz, clamp_reach=controls.clamp_reach,
                    influence=controls.weight,
                )
                self._assert_vector(bpy.data.objects[ARM_POLE_TARGET_NAMES["L"]].matrix_world.translation, expected_pole)
                self._assert_vector(bpy.data.objects[ARM_IK_TARGET_NAMES["L"]].matrix_world.translation, expected_wrist)
                for bone, constraint in (("forearm.L", "ArmIK.L"), ("hand.L", "HandRotation.L")):
                    self.assertAlmostEqual(self.arm.pose.bones[bone].constraints[constraint].influence, weight)
                mapped = evidence["ik_controller_targets"]["hand_L"]["candidate_joint_rotations_rad"]
                self.assertEqual(set(mapped), {"upper_arm.L", "forearm.L", "hand.L"})

        # [INTRODUCED 2026-11-29T22:22:36+08:00]
        # TASK: 7D-5 FIX-2
        # FUNCTION: test_t26_native_hand_mapping_and_partial_influence
        # PURPOSE: Exercise bilateral rejection before dispatch and preserve native legacy partial IK.
        # REASON: Verify that articulated rejection has no side effects on scene or committed state.
        for side in ("L", "R"):
            limb = f"hand_{side}"
            bridge, plan, first = self._bootstrap()
            body, inertia = self._sample_arm_modes(
                bridge, 0.4 if side == "L" else 0.0, 0.4 if side == "R" else 0.0,
            )
            hand = PlannedHandTarget(body.pose.end_effectors[limb], enabled=True, weight=0.4)
            bootstrap = KinematicBridgeExecutor(
                self.arm, self.root, environment=bridge.environment, default_fps=bridge.default_fps,
                dynamics_config=bridge.dynamics_config, enable_articulated_coordination=True,
            )
            pending = self._next(plan, **{limb: hand})
            for phase, executor, planned in (
                ("pure", bridge, pending),
                ("bootstrap", bootstrap, replace(plan, **{limb: hand})),
                ("subsequent", bridge, pending),
            ):
                with self.subTest(side=side, phase=phase):
                    source = executor._last_dynamics_source
                    times = (executor._last_frame, executor._last_time_sec)
                    history = tuple(executor.kinematics_tracker._history)
                    contacts = executor.last_multi_contact
                    scene = joint_fixture.TestTask7D1JointSpaceContract._scene_state(self)
                    with (
                        patch.object(executor.controller, "execute_frame") as wbc,
                        patch.object(bridge_module, "step_closed_loop_dynamics") as advance,
                        patch.object(executor.kinematics_tracker, "update") as tracker,
                    ):
                        with self.assertRaisesRegex(ValueError, f"ARTICULATED_PARTIAL_IK_UNMODELED: {limb}"):
                            if phase == "pure":
                                self._coordinate(executor, planned, source_body=body, source_inertia=inertia,
                                                 motion_target=self._math_target(planned, body))
                            else:
                                executor.execute_frame(planned, keyframe=False)
                        wbc.assert_not_called()
                        advance.assert_not_called()
                        tracker.assert_not_called()
                    self.assertIs(executor._last_dynamics_source, source)
                    self.assertIs(executor.last_multi_contact, contacts)
                    self.assertEqual((executor._last_frame, executor._last_time_sec), times)
                    self.assertEqual(tuple(executor.kinematics_tracker._history), history)
                    self.assertEqual(joint_fixture.TestTask7D1JointSpaceContract._scene_state(self), scene)
            self.assertIs(bridge._last_dynamics_source[0], first.body_motion_state)

            with self.subTest(side=side, phase="legacy"):
                legacy, plan, first = self._bootstrap(enabled=False)
                shoulder = self.arm.matrix_world @ self.arm.pose.bones[f"upper_arm.{side}"].head
                wrist = Vector(first.body_motion_state.pose.end_effectors[limb])
                hand = PlannedHandTarget(tuple(wrist.lerp(shoulder, 0.001)), enabled=True, weight=0.4)
                with patch.object(wbc_module, "set_hand_ik_target", wraps=wbc_module.set_hand_ik_target) as native:
                    result = legacy.execute_frame(self._next(plan, **{limb: hand}), keyframe=False)
                self.assertTrue(result.success, result.unmet_constraints)
                native.assert_called_once()
                self.assertEqual(native.call_args.args[1], side)
                self.assertEqual(native.call_args.kwargs["influence"], 0.4)
                for bone, name in (("forearm", "ArmIK"), ("hand", "HandRotation")):
                    self.assertAlmostEqual(self.arm.pose.bones[f"{bone}.{side}"].constraints[f"{name}.{side}"].influence, 0.4)


    # [INTRODUCED 2026-11-29T22:07:08+08:00]
    # TASK: 7D-5 FIX-2
    # FUNCTION: test_t27_invalid_and_degenerate_world_poles_are_rejected
    # PURPOSE: Exercise strict validation on persistent and released feet.
    # REASON: Reject boolean, malformed, non-finite and collinear input without publishing a frame.
    def test_t27_invalid_and_degenerate_world_poles_are_rejected(self):
        # [INTRODUCED 2026-11-29T22:22:36+08:00]
        # TASK: 7D-5 FIX-2
        # FUNCTION: test_t27_invalid_and_degenerate_world_poles_are_rejected
        # PURPOSE: Validate malformed Pole input in all three leg dispatch routes.
        # REASON: A first lock must enforce the same validation as swing and persistent support.
        for path, was_locked, lock_requested in (
            ("persistent", True, True), ("swing", False, False), ("new_lock", False, True),
        ):
            with self.subTest(path=path):
                bridge, plan, first = self._bootstrap(enabled=False, locked=was_locked)
                before = self._locked_controller_snapshot("L")
                hip = self.arm.matrix_world @ self.arm.pose.bones["thigh.L"].head
                ankle = Vector(plan.foot_L.world_xyz)
                for pole in ((1.0, 2.0), (True, 0.0, 0.0), (math.nan, 0.0, 0.0),
                             (0.0, math.inf, 0.0), tuple(hip + 0.5 * (ankle - hip))):
                    with self.subTest(pole=pole):
                        planned = self._next(plan, foot_L=replace(
                            plan.foot_L, pole_hint_world_xyz=pole, clamp_ground=False, clamp_reach=False,
                            is_locked=lock_requested, contact_intent=lock_requested,
                        ))
                        with self.assertRaisesRegex(ValueError, "KneePole"):
                            bridge.execute_frame(planned, keyframe=False)
                        self.assertEqual(self._locked_controller_snapshot("L"), before)
                        self.assertEqual(bridge._last_frame, first.frame)


    # [INTRODUCED 2026-11-29T22:07:08+08:00]
    # TASK: 7D-5 FIX-2
    # FUNCTION: test_t28_pole_write_fault_restores_wbc_and_bridge_source
    # PURPOSE: Inject a failure after native Pole placement.
    # REASON: Confirm the existing transaction rolls back both the rig and cross-frame owners.
    def test_t28_pole_write_fault_restores_wbc_and_bridge_source(self):
        # [INTRODUCED 2026-11-29T22:23:51+08:00]
        # TASK: 7D-5 FIX-2
        # FUNCTION: test_t28_pole_write_fault_restores_wbc_and_bridge_source
        # PURPOSE: Inject faults after both persistent support and new lock placement.
        # REASON: Verify complete leg compensation and preserve the five-element articulated source.
        for path, was_locked in (("evaluate_foot_support", True), ("lock_foot_contact", False)):
            with self.subTest(path=path):
                bridge, plan, first = self._bootstrap(locked=was_locked)
                before = {side: self._locked_controller_snapshot(side) for side in ("L", "R")}
                source = bridge._last_dynamics_source
                self.assertEqual(len(source), 5)
                self.assertIs(source[1], first.dynamics_feedback_state)
                frame_time = (bridge._last_frame, bridge._last_time_sec)
                history = tuple(bridge.kinematics_tracker._history)
                contact_state = bridge.last_multi_contact
                active_targets = bridge.last_active_limb_targets
                leg_bones = tuple(f"{bone}.{side}" for side in ("L", "R") for bone in ("thigh", "shin", "foot"))
                scene_before = joint_fixture.TestTask7D1JointSpaceContract._scene_state(self)
                controls_before = {}
                for names in (IK_TARGET_NAMES, POLE_TARGET_NAMES):
                    for name in names.values():
                        controller = bpy.data.objects[name]
                        controls_before[name] = (
                            controller.parent, controller.matrix_parent_inverse.copy(), controller.matrix_basis.copy(),
                        )
                # [INTRODUCED 2026-11-30T01:12:18+08:00]
                # TASK: 7D FIX-124 TEST CLEANUP
                # FUNCTION: test_t28_pole_write_fault_restores_wbc_and_bridge_source
                # PURPOSE: Capture authored channels alongside the existing scene snapshots.
                # REASON: Check restored channels at the WBC's existing 1e-5 tolerance separately from matrices.
                authored_before = []
                for owner in (
                    *(bpy.data.objects[name] for name in controls_before),
                    *(self.arm.pose.bones[name] for name in leg_bones),
                ):
                    channels = {
                        field: tuple(getattr(owner, field))
                        for field in ("location", "rotation_euler", "rotation_quaternion", "rotation_axis_angle", "scale")
                    }
                    authored_before.append((owner, owner.rotation_mode, channels))
                native = getattr(wbc_module, path)
                observed = []

                # [INTRODUCED 2026-11-29T22:23:51+08:00]
                # TASK: 7D-5 FIX-2
                # FUNCTION: test_t28_pole_write_fault_restores_wbc_and_bridge_source.fail_after_pole
                # PURPOSE: Inject after observing a real world Pole write.
                # REASON: Exercise both native dispatch paths using their original implementation.
                def fail_after_pole(arm, side, **kwargs):
                    support = native(arm, side, **kwargs)
                    if side == "L":
                        self.assertIsNotNone(kwargs.get("pole_world_xyz"))
                        observed.append((tuple(bpy.data.objects[POLE_TARGET_NAMES[side]].matrix_world.translation),
                                         kwargs["pole_world_xyz"]))
                        self.assertTrue(support["is_locked"])
                        # [INTRODUCED 2026-11-30T00:36:46+08:00]
                        # TASK: 7D-5 FIX-4
                        # FUNCTION: test_t28_pole_write_fault_restores_wbc_and_bridge_source.fail_after_pole
                        # PURPOSE: Observe all four seed writes before the existing injected fault.
                        # REASON: Prove compensation restores a scene whose leg seeds actually changed.
                        self.assertIs(kwargs["use_legacy_prebend"], False)
                        seeds = dispatch.call_args.args[0].leg_ik_seed_rotations_deg
                        self.assertEqual(set(seeds), {"thigh.L", "shin.L", "thigh.R", "shin.R"})
                        self.assertTrue(any(
                            self.arm.pose.bones[bone].matrix_basis != Matrix(scene_before[3][bone][2])
                            for bone in seeds
                        ))
                        for bone, degrees in seeds.items():
                            self._assert_vector(self.arm.pose.bones[bone].rotation_euler,
                                                tuple(math.radians(value) for value in degrees))
                        raise RuntimeError("T28 injected after KneePole write")
                    return support

                proposed = self._next(plan, foot_L=replace(plan.foot_L, is_locked=True, contact_intent=True))
                with (
                    patch.object(wbc_module, path, side_effect=fail_after_pole),
                    patch.object(bridge.controller, "_execute_frame_dispatch",
                                 wraps=bridge.controller._execute_frame_dispatch) as dispatch,
                    patch.object(foot_contact_module, "_apply_ik_prebend_hint",
                                 wraps=foot_contact_module._apply_ik_prebend_hint) as prebend,
                ):
                    with self.assertRaisesRegex(RuntimeError, "T28 injected after KneePole write"):
                        bridge.execute_frame(proposed, keyframe=False)
                dispatch.assert_called_once()
                prebend.assert_not_called()
                self.assertEqual(len(observed), 1)
                self._assert_vector(*observed[0])
                scene_after = joint_fixture.TestTask7D1JointSpaceContract._scene_state(self)
                # [INTRODUCED 2026-11-30T01:12:18+08:00]
                # TASK: 7D FIX-124 TEST CLEANUP
                # FUNCTION: test_t28_pole_write_fault_restores_wbc_and_bridge_source
                # PURPOSE: Compare recovery matrices under the existing production precision contract.
                # REASON: Preserve exact checks for identities, metadata, configuration, resources and committed state.
                self.assertEqual(scene_after[:2], scene_before[:2])
                self.assertEqual(scene_after[4], scene_before[4])
                matrices = []
                for side in before:
                    foot_world, pole_position, locked, metadata = self._locked_controller_snapshot(side)
                    old_world, old_pole, old_locked, old_metadata = before[side]
                    self.assertEqual((pole_position, locked, metadata), (old_pole, old_locked, old_metadata))
                    matrices.append((IK_TARGET_NAMES[side], "matrix_world (lock snapshot)", foot_world, old_world))
                    for name in (IK_TARGET_NAMES[side], POLE_TARGET_NAMES[side]):
                        pointer, world, action, curves = scene_after[2][name]
                        old_pointer, old_world, old_action, old_curves = scene_before[2][name]
                        self.assertEqual((pointer, action, curves), (old_pointer, old_action, old_curves), name)
                        matrices.append((name, "matrix_world", world, old_world))
                        controller = bpy.data.objects[name]
                        parent, old_inverse, old_basis = controls_before[name]
                        self.assertEqual(controller.parent, parent, name)
                        matrices.extend((
                            (name, "matrix_parent_inverse", controller.matrix_parent_inverse, old_inverse),
                            (name, "matrix_basis", controller.matrix_basis, old_basis),
                        ))
                for name in leg_bones:
                    pointer, matrix, basis, constraints = scene_after[3][name]
                    old_pointer, old_matrix, old_basis, old_constraints = scene_before[3][name]
                    self.assertEqual((pointer, constraints), (old_pointer, old_constraints), name)
                    matrices.extend(((name, "matrix", matrix, old_matrix), (name, "matrix_basis", basis, old_basis)))
                for name, field, actual, expected in matrices:
                    with self.subTest(owner=name, matrix=field):
                        for rows in (actual, expected):
                            self.assertEqual(len(rows), 4)
                            for row in rows:
                                self.assertEqual(len(row), 4)
                                self.assertTrue(all(math.isfinite(value) for value in row))
                        joint_fixture.TestTask7D1JointSpaceContract._assert_matrix(self, actual, expected, tolerance=1e-4)
                for owner, mode, channels in authored_before:
                    self.assertEqual(owner.rotation_mode, mode, owner.name)
                    for field, expected in channels.items():
                        actual = tuple(getattr(owner, field))
                        self.assertEqual(len(actual), len(expected), f"{owner.name}.{field}")
                        for value, old_value in zip(actual, expected):
                            self.assertTrue(math.isfinite(value) and math.isfinite(old_value), f"{owner.name}.{field}")
                            self.assertAlmostEqual(value, old_value, delta=1e-5, msg=f"{owner.name}.{field}")
                self.assertIs(bridge._last_dynamics_source, source)
                self.assertIs(bridge.last_multi_contact, contact_state)
                self.assertIs(bridge.last_active_limb_targets, active_targets)
                self.assertEqual((bridge._last_frame, bridge._last_time_sec), frame_time)
                self.assertEqual(tuple(bridge.kinematics_tracker._history), history)


    # [INTRODUCED 2026-11-29T22:07:08+08:00]
    # TASK: 7D-5 FIX-2
    # FUNCTION: test_t29_candidate_command_and_measured_joints_are_distinct
    # PURPOSE: Independently verify evaluated joint and control evidence.
    # REASON: The committed feedback must come from Blender and the actual Tracker state.
    def test_t29_candidate_command_and_measured_joints_are_distinct(self):
        # [INTRODUCED 2026-11-29T22:23:51+08:00]
        # TASK: 7D-5 FIX-2
        # FUNCTION: test_t29_candidate_command_and_measured_joints_are_distinct
        # PURPOSE: Check measured FootRotation with a three-axis Root and bent knees.
        # REASON: Confirm that admitted joint and hinge evidence corresponds to evaluated geometry.
        root_q = Euler((0.004, -0.006, 0.008), "XYZ").to_quaternion()
        bridge, plan, _ = self._bootstrap(root_orientation_quat_world=tuple(root_q))
        planned = self._next(plan, spine_rotation_deg=(0.03, 0.01, -0.02))
        result = bridge.execute_frame(planned, keyframe=False)
        self.assertTrue(result.success, result.unmet_constraints)
        evidence = result.articulated_coordination
        for side in ("L", "R"):
            limb = f"foot_{side}"
            candidate = evidence["ik_controller_targets"][limb]
            actual = evidence["actual_ik_controls"][limb]
            self._assert_vector(actual["controller_pole_world_xyz"], candidate["pole_world_xyz"])
            self._assert_vector(actual["controller_endpoint_world_xyz"], getattr(plan, limb).world_xyz)
            self._assert_vector(actual["actual_endpoint_world_xyz"], result.body_motion_state.pose.end_effectors[limb])
            pose = result.body_motion_state.pose
            foot = self.arm.pose.bones[f"foot.{side}"]
            constraint = foot.constraints[FOOT_ROT_CONSTRAINT_NAMES[side]]
            self.assertFalse(foot.bone.use_inherit_rotation)
            self.assertEqual((constraint.type, constraint.target_space, constraint.owner_space, constraint.mix_mode),
                             ("COPY_ROTATION", "WORLD", "LOCAL", "REPLACE"))
            self.assertEqual(constraint.target, bpy.data.objects[IK_TARGET_NAMES[side]])
            self.assertTrue(all(abs(angle) > 1e-4 for angle in Quaternion(pose.root_orientation_quat).to_euler("XYZ")))
            hinge = f"shin.{side}"
            self.assertGreater(abs(self._local_angles(pose, hinge).x), 1e-3)
            self.assertGreater(abs(self._local_angles(pose, f"thigh.{side}").x), 1e-3)
            world_foot = (self.arm.matrix_world @ foot.matrix).to_quaternion()
            controller_rotation = constraint.target.matrix_world.to_quaternion()
            expected_world = (self.arm.matrix_world.to_quaternion() @ foot.bone.matrix_local.to_quaternion()
                              @ controller_rotation).normalized()
            # Reconstruct the candidate relative rotation in the measured parent frame.
            candidate_local = Euler(candidate["candidate_joint_rotations_rad"][foot.name], "XYZ").to_quaternion()
            candidate_in_parent = (Matrix(pose.bone_world_matrices[hinge])
                                   @ Matrix(pose.bone_rest_parent_matrices[foot.name])).to_quaternion() @ candidate_local
            for rotation in (expected_world, candidate_in_parent):
                dot = min(1.0, abs(world_foot.dot(rotation.normalized())))
                self.assertLessEqual(2.0 * math.acos(dot), math.radians(1.0))
            actual_hinge = tuple((self.arm.matrix_world @ self.arm.pose.bones[hinge].matrix).translation)
            self._assert_vector(actual["actual_hinge_world_xyz"], actual_hinge)
            self.assertAlmostEqual(actual["candidate_hinge_error_m"],
                                   math.dist(actual_hinge, candidate["candidate_hinge_world_xyz"]))
            self.assertLessEqual(actual["candidate_hinge_error_m"], 0.005)
            for bone, angles in candidate["candidate_joint_rotations_rad"].items():
                expected = self._local_angles(result.body_motion_state.pose, bone).to_quaternion()
                measured = Quaternion(actual["actual_joint_quaternions"][bone])
                self.assertAlmostEqual(abs(expected.dot(measured)), 1.0, places=5)
                predicted = Euler(angles, "XYZ").to_quaternion()
                dot = min(1.0, abs(predicted.dot(measured)))
                self.assertAlmostEqual(actual["candidate_joint_rotation_error_rad"][bone],
                                       2.0 * math.acos(dot), delta=0.001)

        # [INTRODUCED 2026-11-29T22:23:51+08:00]
        # TASK: 7D-5 FIX-2
        # FUNCTION: test_t29_candidate_command_and_measured_joints_are_distinct
        # PURPOSE: Perturb only candidate evidence or its comparison result in precommit.
        # REASON: Record unchanged Blender measurements and verify rollback for each rejected frame.
        proposed = self._next(planned)
        committed = (bridge._last_frame, bridge._last_time_sec)
        source = bridge._last_dynamics_source
        contacts = bridge.last_multi_contact
        active_targets = bridge.last_active_limb_targets
        history = tuple(bridge.kinematics_tracker._history)
        before = joint_fixture.TestTask7D1JointSpaceContract._scene_state(self)
        real_prepare = bridge._prepare_frame_result
        measured_poses = []

        # [INTRODUCED 2026-11-29T22:23:51+08:00]
        # TASK: 7D-5 FIX-2
        # FUNCTION: test_t29_candidate_command_and_measured_joints_are_distinct.perturb_precommit
        # PURPOSE: Inject synthetic candidate errors after WBC has evaluated the pose.
        # REASON: Keep all Blender measurements and production state owners intact.
        def perturb_precommit(*args, **kwargs):
            measured_poses.append({
                name: tuple(map(tuple, self.arm.matrix_world @ self.arm.pose.bones[name].matrix))
                for name in ("thigh.L", "shin.L", "foot.L")
            })
            evidence = kwargs["coordination_evidence"]
            command = evidence["ik_controller_targets"]["foot_L"]
            if failure == "rotation":
                angles = command["candidate_joint_rotations_rad"]["thigh.L"]
                command["candidate_joint_rotations_rad"]["thigh.L"] = (angles[0] + math.radians(5.0), *angles[1:])
            elif failure == "hinge":
                x, y, z = command["candidate_hinge_world_xyz"]
                command["candidate_hinge_world_xyz"] = (x + 0.02, y, z)
            elif failure == "nonfinite":
                with patch.object(bridge_module, "relative_angular_velocity",
                                  return_value=SimpleNamespace(length=math.nan)) as comparison:
                    try:
                        return real_prepare(*args, **kwargs)
                    finally:
                        self.assertEqual(comparison.call_count, len(command["candidate_joint_rotations_rad"]))
            return real_prepare(*args, **kwargs)

        for failure, error in (
            ("rotation", "foot_L/thigh.L candidate joint error"),
            ("hinge", "foot_L hinge tracking error"),
            ("nonfinite", "foot_L/thigh.L candidate joint error nan"),
        ):
            with self.subTest(failure=failure):
                with (
                    patch.object(bridge, "_prepare_frame_result", side_effect=perturb_precommit),
                    patch.object(bridge.controller, "_execute_frame_dispatch",
                                 wraps=bridge.controller._execute_frame_dispatch) as dispatch,
                    patch.object(bridge_module, "step_closed_loop_dynamics",
                                 wraps=bridge_module.step_closed_loop_dynamics) as advance,
                ):
                    with self.assertRaisesRegex(ValueError, f"ARTICULATED_TRACKING_FAILURE: {error}"):
                        bridge.execute_frame(proposed, keyframe=False)
                    dispatch.assert_called_once()
                    advance.assert_called_once()
                self.assertIs(bridge._last_dynamics_source, source)
                self.assertIs(bridge.last_multi_contact, contacts)
                self.assertIs(bridge.last_active_limb_targets, active_targets)
                self.assertEqual((bridge._last_frame, bridge._last_time_sec), committed)
                self.assertEqual(tuple(bridge.kinematics_tracker._history), history)
                # [INTRODUCED 2026-11-30T01:12:18+08:00]
                # TASK: 7D FIX-124 TEST CLEANUP
                # FUNCTION: test_t29_candidate_command_and_measured_joints_are_distinct
                # PURPOSE: Separate exact scene restoration checks from evaluated matrix comparisons.
                # REASON: Use the existing 1e-4 matrix contract for both rollback and the clean retry.
                after = joint_fixture.TestTask7D1JointSpaceContract._scene_state(self)
                self.assertEqual(after[:2], before[:2])
                self.assertEqual(after[4], before[4])
                self.assertEqual(after[2].keys(), before[2].keys())
                self.assertEqual(after[3].keys(), before[3].keys())
                matrices = []
                for name, (pointer, world, action, curves) in after[2].items():
                    old_pointer, old_world, old_action, old_curves = before[2][name]
                    self.assertEqual((pointer, action, curves), (old_pointer, old_action, old_curves), name)
                    matrices.append((name, "matrix_world", world, old_world))
                for name, (pointer, matrix, basis, constraints) in after[3].items():
                    old_pointer, old_matrix, old_basis, old_constraints = before[3][name]
                    self.assertEqual((pointer, constraints), (old_pointer, old_constraints), name)
                    matrices.extend(((name, "matrix", matrix, old_matrix), (name, "matrix_basis", basis, old_basis)))
                for name, field, actual, expected in matrices:
                    with self.subTest(owner=name, matrix=field):
                        for rows in (actual, expected):
                            self.assertEqual(len(rows), 4)
                            for row in rows:
                                self.assertEqual(len(row), 4)
                                self.assertTrue(all(math.isfinite(value) for value in row))
                        joint_fixture.TestTask7D1JointSpaceContract._assert_matrix(self, actual, expected, tolerance=1e-4)
        accepted = bridge.execute_frame(proposed, keyframe=False)
        self.assertTrue(accepted.success, accepted.unmet_constraints)
        self.assertEqual(len(measured_poses), 3)
        for index, measurement in enumerate(measured_poses):
            for bone, expected in measurement.items():
                actual = accepted.body_motion_state.pose.bone_world_matrices[bone]
                with self.subTest(owner=bone, matrix="matrix_world across solves", attempt=index):
                    for rows in (actual, expected):
                        self.assertEqual(len(rows), 4)
                        for row in rows:
                            self.assertEqual(len(row), 4)
                            self.assertTrue(all(math.isfinite(value) for value in row))
                    joint_fixture.TestTask7D1JointSpaceContract._assert_matrix(self, actual, expected, tolerance=1e-4)




    # [INTRODUCED 2026-11-29T22:07:08+08:00]
    # TASK: 7D-5 FIX-2
    # FUNCTION: test_t30_three_production_frames_feed_measured_articulation_forward
    # PURPOSE: Verify native control execution and corrected endpoints over three production intervals.
    # REASON: Each interval has one WBC dispatch and uses actual measured CoM and CMM feedback.
    def test_t30_three_production_frames_feed_measured_articulation_forward(self):
        bridge, plan, previous = self._bootstrap()
        motion = []
        # [INTRODUCED 2026-11-30T00:36:46+08:00]
        # TASK: 7D-5 FIX-4
        # FUNCTION: test_t30_three_production_frames_feed_measured_articulation_forward
        # PURPOSE: Track the same native IK constraints across every coordinated frame.
        # REASON: Verify actual movement and continued ownership after the seed write.
        native_constraints = {
            side: self.arm.pose.bones[f"shin.{side}"].constraints[leg_ik_module.IK_CONSTRAINT_NAMES[side]].as_pointer()
            for side in ("L", "R")
        }
        for index in range(1, 4):
            foot = replace(plan.foot_L, is_locked=False, contact_intent=False,
                           world_xyz=tuple(Vector(plan.foot_L.world_xyz) + Vector((0.0, 0.0004, 0.0))))
            plan = self._next(plan, foot_L=foot, spine_rotation_deg=(0.03 * index, -0.01, 0.02))
            with (
                patch.object(bridge.controller, "_execute_frame_dispatch",
                             wraps=bridge.controller._execute_frame_dispatch) as dispatch,
                patch.object(foot_contact_module, "_apply_ik_prebend_hint",
                             wraps=foot_contact_module._apply_ik_prebend_hint) as contact_prebend,
                patch.object(leg_ik_module, "_apply_ik_prebend_hint",
                             wraps=leg_ik_module._apply_ik_prebend_hint) as ik_prebend,
            ):
                result = bridge.execute_frame(plan, keyframe=False)
            self.assertTrue(result.success, result.unmet_constraints)
            dispatch.assert_called_once()
            contact_prebend.assert_not_called()
            ik_prebend.assert_not_called()
            incoming = dispatch.call_args.args[0]
            self.assertEqual(set(incoming.leg_ik_seed_rotations_deg), {"thigh.L", "shin.L", "thigh.R", "shin.R"})
            self.assertFalse(incoming.leg_ik_seed_rotations_deg.keys() & incoming.fk_joint_rotations_deg.keys())
            for side, pointer in native_constraints.items():
                constraint = self.arm.pose.bones[f"shin.{side}"].constraints[leg_ik_module.IK_CONSTRAINT_NAMES[side]]
                self.assertEqual(constraint.as_pointer(), pointer)
                self.assertEqual((constraint.type, constraint.chain_count, constraint.mute, constraint.influence),
                                 ("IK", 2, False, 1.0))
                self.assertEqual(constraint.target, bpy.data.objects[IK_TARGET_NAMES[side]])
                self.assertEqual(constraint.pole_target, bpy.data.objects[POLE_TARGET_NAMES[side]])
                command = result.articulated_coordination["ik_controller_targets"][f"foot_{side}"]
                for bone in (f"thigh.{side}", f"shin.{side}"):
                    expected = command["candidate_joint_rotations_rad"][bone]
                    self._assert_vector(incoming.leg_ik_seed_rotations_deg[bone],
                                        tuple(math.degrees(value) for value in expected))
                    self._assert_vector(self.arm.pose.bones[bone].rotation_euler, expected)
            self.assertIs(result.dynamics_telemetry.state_current, previous.dynamics_feedback_state)
            self.assertIs(bridge._last_dynamics_source[1], result.dynamics_feedback_state)
            evidence = result.articulated_coordination
            self.assertEqual(evidence["feedback_time_semantics"], "MEASURED_INTERVAL_CORRECTED_ENDPOINT_ESTIMATE")
            self._assert_vector(evidence["actual_com_displacement"], tuple(
                Vector(result.body_motion_state.pose.com_world) - Vector(previous.body_motion_state.pose.com_world)
            ))
            self._assert_vector(evidence["actual_angular_momentum_world"], result.inertia_state.angular_momentum_body_com)
            self._assert_vector(evidence["estimated_endpoint_angular_momentum_world"],
                                result.dynamics_feedback_state.angular_momentum_about_com_world)
            measured = result.body_motion_state.velocity.joint_angular_velocities["shin.L"]
            self._assert_vector(evidence["actual_joint_angular_velocities_local_rad_per_sec"]["shin.L"], measured)
            motion.append(math.hypot(*measured))
            self.assertIn("shin.L", evidence["actual_ik_controls"]["foot_L"]["actual_joint_quaternions"])
            # [INTRODUCED 2026-11-29T22:23:51+08:00]
            # TASK: 7D-5 FIX-2
            # FUNCTION: test_t30_three_production_frames_feed_measured_articulation_forward
            # PURPOSE: Assert actual joint, hinge and centroidal admission each interval.
            # REASON: Keep continuity, single WBC dispatch and FIX-1 endpoint feedback in the same check.
            for actual in evidence["actual_ik_controls"].values():
                for bone, rotation in actual["actual_joint_quaternions"].items():
                    pose = result.body_motion_state.pose
                    parent = self.arm.pose.bones[pose.bone_parent_names[bone]]
                    measured_rotation = (
                        Matrix(pose.bone_rest_parent_matrices[bone]).inverted()
                        @ parent.matrix.inverted() @ self.arm.pose.bones[bone].matrix
                    ).to_quaternion()
                    self.assertAlmostEqual(abs(measured_rotation.dot(Quaternion(rotation))), 1.0, places=5)
                for error in actual["candidate_joint_rotation_error_rad"].values():
                    self.assertTrue(math.isfinite(error))
                    self.assertLessEqual(error, math.radians(1.0))
                self.assertTrue(math.isfinite(actual["candidate_hinge_error_m"]))
                self.assertLessEqual(actual["candidate_hinge_error_m"], 0.005)
            displacement_error = evidence["actual_com_displacement_error"]
            momentum_error = evidence["actual_angular_momentum_interval_error"]
            self.assertTrue(math.isfinite(displacement_error) and math.isfinite(momentum_error))
            self.assertLessEqual(displacement_error, 0.005)
            self.assertLessEqual(momentum_error,
                                 max(0.1, 0.1 * math.hypot(*evidence["target_average_angular_momentum"])))
            previous = result
        self.assertGreater(max(motion), 1e-6)


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    unittest.main(argv=[sys.argv[0], *argv], verbosity=2)
