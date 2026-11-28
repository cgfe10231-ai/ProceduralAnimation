"""Task 7C-4 integration checks for Blender Headless.

The 7C-5 verification phase owns execution of this suite.
Usage: blender --background --python-exit-code 1 --python <this file> -- --failfast
"""
from __future__ import annotations

from contextlib import ExitStack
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

from src.motion import kinematic_bridge as bridge_module
from src.motion.contact_force_solver import ContactWrenchTarget, solve_contact_forces
from src.motion.contact_model import (
    ContactLifecycle, ContactType, DEFAULT_LIMB_LOCAL_ANCHORS, MultiContactState, compute_hand_target_from_surface,
)
from src.motion.closed_loop_dynamics import ClosedLoopAdmissibilityPolicy, ClosedLoopControllerConfig
from src.motion.framework import (
    MotionMode,
    MotionPlanner,
    MotionState,
    StartStopWalkAction,
    create_initial_motion_state,
    validate_root_orientation_quat_world,
)
from src.motion.kinematic_bridge import (
    KinematicBridgeExecutor,
    KinematicPlannedPose,
    PlannedFootTarget,
    PlannedHandTarget,
    convert_planned_pose_to_wbc_targets,
)
from src.motion.run_cycle import RunAction
from src.motion.sprint_brake import SprintBrakeAction
from src.motion.sprint_start import SprintStartAction
from src.motion.terrain_walk import TerrainWalkAction
from src.motion.upper_limb_trajectory import UpperLimbSegment, evaluate_upper_limb_sequence_at_time
from src.motion.walk_cycle import _clear_existing_animation_data
from src.motion.whole_body_controller import WholeBodyControlTargets, WholeBodyController
from src.rig.foot_contact import get_foot_support_state
from src.rig.ik import ANKLE_REST_Z, HIP_X_OFFSET
from tests.verify_task7b3_environment_hand_integration import (
    PLAYGROUND_BLEND,
    _compute_ready_start_pose_from_shoulder,
    _make_standing_route,
    _prepare_controlled_playground_scene,
    _sha256_file,
)


IDENTITY = (1.0, 0.0, 0.0, 0.0)


class TestTask7C4PipelineConfluence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source_hash = _sha256_file(PLAYGROUND_BLEND)
        cls.addClassCleanup(cls._assert_source_unchanged, source_hash)

    @staticmethod
    def _assert_source_unchanged(source_hash):
        if _sha256_file(PLAYGROUND_BLEND) != source_hash:
            raise AssertionError("Training playground source SHA-256 changed")

    def _scene(self, dynamics_config=None):
        rig = _prepare_controlled_playground_scene()
        rig["root"].location = (0.0, -8.0, 0.0)
        bpy.context.view_layer.update()
        bridge = KinematicBridgeExecutor(
            armature_obj=rig["armature"],
            root_obj=rig["root"],
            environment=rig["query"],
            default_fps=rig["config"].fps,
            dynamics_config=dynamics_config,
        )
        return rig, bridge

    def _assert_rotation(self, actual, expected):
        q_actual = Quaternion(actual).normalized()
        q_expected = Quaternion(expected).normalized()
        self.assertAlmostEqual(abs(q_actual.dot(q_expected)), 1.0, delta=1e-6)

    def _planned(self, rig, frame=1, **overrides):
        return KinematicPlannedPose(
            frame=frame,
            time_seconds=(frame - 1) / rig["config"].fps,
            root_position=tuple(rig["root"].location),
            foot_L=PlannedFootTarget((-HIP_X_OFFSET, -8.0, ANKLE_REST_Z)),
            foot_R=PlannedFootTarget((HIP_X_OFFSET, -8.0, ANKLE_REST_Z)),
            **overrides,
        )

    def test_t01_legacy_yaw_uses_existing_rotation_path(self):
        rig, bridge = self._scene()
        pose = self._planned(rig, root_yaw_deg=4.0)
        targets = convert_planned_pose_to_wbc_targets(pose)
        self.assertEqual(targets.root_yaw_deg, 4.0)
        self.assertIsNone(targets.root_orientation_quat_world)
        result = bridge.controller.execute_frame(targets)
        self.assertIsNotNone(result.com_result)
        self.assertEqual(rig["root"].rotation_mode, "XYZ")
        self.assertAlmostEqual(rig["root"].rotation_euler.z, math.radians(4.0), delta=1e-6)

    def test_t02_full_quaternion_admission(self):
        self.assertEqual(validate_root_orientation_quat_world([1.0, 0, 0, 0]), IDENTITY)
        self.assertEqual(validate_root_orientation_quat_world([1.0 + 5e-7, 0, 0, 0]), IDENTITY)
        for invalid in ((0, 0, 0, 0), (1.00001, 0, 0, 0), (1, 0, 0), (1, 0, 0, math.inf),
                        (1, 0, 0, math.nan), (True, 0, 0, 0), ("1", 0, 0, 0), "1000",
                        {0, 1, 2, 3}, bytearray((1, 0, 0, 0))):
            with self.subTest(value=invalid), self.assertRaises((TypeError, ValueError)):
                validate_root_orientation_quat_world(invalid)

    def test_t03_wbc_rejects_double_orientation_before_placement(self):
        rig, bridge = self._scene()
        root = rig["root"]
        previous = (tuple(root.location), root.rotation_mode, root.matrix_basis.copy())
        targets = WholeBodyControlTargets().set_root(
            (3.0, 2.0, 1.0), 15.0, root_orientation_quat_world=IDENTITY,
        )
        with self.assertRaisesRegex(ValueError, "orientation"):
            bridge.controller.execute_frame(targets)
        self.assertEqual(tuple(root.location), previous[0])
        self.assertEqual(root.rotation_mode, previous[1])
        self.assertEqual(root.matrix_basis, previous[2])

    def test_t04_wbc_writes_each_axis_and_composed_rotation(self):
        rig, bridge = self._scene()
        root = rig["root"]
        for angles in ((0.08, 0.0, 0.0), (0.0, -0.06, 0.0), (0.0, 0.0, 0.09), (0.08, -0.06, 0.09)):
            with self.subTest(angles=angles):
                q = Euler(angles, "XYZ").to_quaternion()
                targets = WholeBodyControlTargets().set_root(root_orientation_quat_world=tuple(q))
                bridge.controller.execute_frame(targets)
                self.assertEqual(root.rotation_mode, "QUATERNION")
                self._assert_rotation(root.matrix_world.to_quaternion(), q)
                previous = root.rotation_quaternion.copy()
                negative_quat = tuple(-component for component in q)
                bridge.controller.execute_frame(WholeBodyControlTargets().set_root(
                    root_orientation_quat_world=negative_quat,
                ))
                self.assertGreater(root.rotation_quaternion.dot(previous), 0.0)

    def test_t05_quaternion_fcurves_evaluate_all_four_components(self):
        rig, bridge = self._scene()
        root = rig["root"]
        q = Euler((0.02, -0.03, 0.04), "XYZ").to_quaternion()
        # [UPDATED 2026-11-28T23:43:26+08:00]
        # TASK: 7C-5 FIX-1 / BUG-01
        # FUNCTION: test_t05_quaternion_fcurves_evaluate_all_four_components()
        # PURPOSE: Give the three-axis Root rotation a reachable leg starting pose.
        # REASON: Preserve reach margin so the fixture can reach the quaternion keyframe assertions.
        result = bridge.execute_frame(
            self._planned(
                rig,
                root_orientation_quat_world=tuple(q),
                pelvis_location=(0.0, -0.03, 0.0),
            )
        )
        self.assertTrue(result.success, result.unmet_constraints)
        animation = root.animation_data
        channelbag = animation.action.layers[0].strips[0].channelbag(animation.action_slot)
        curves = [curve for curve in channelbag.fcurves if curve.data_path == "rotation_quaternion"]
        self.assertEqual({curve.array_index for curve in curves}, {0, 1, 2, 3})
        self.assertFalse(any(curve.data_path == "rotation_euler" for curve in channelbag.fcurves))
        bpy.context.scene.frame_set(result.frame)
        self._assert_rotation(root.matrix_world.to_quaternion(), q)

    def test_t06_mixing_rotation_encodings_is_rejected(self):
        rig, bridge = self._scene()
        first = bridge.execute_frame(self._planned(rig))
        self.assertTrue(first.success, first.unmet_constraints)
        following = self._planned(rig, frame=2, root_orientation_quat_world=IDENTITY)
        with self.assertRaisesRegex(ValueError, "encoding|sequence"):
            bridge.execute_frame(following)
        self.assertEqual(bridge._last_frame, first.frame)
        rig["root"].rotation_mode = "QUATERNION"
        with self.assertRaisesRegex(ValueError, "encoding|sequence"):
            bridge.execute_frame(following)
        self.assertEqual(bridge._last_frame, first.frame)

        # [INTRODUCED 2026-11-28T22:19:49+08:00]
        # TASK: 7C-4 FIX-1 / BUG-02
        # PURPOSE: Exercise an unkeyed sequence after an external rotation-mode edit.
        # REASON: The committed encoding must remain authoritative without an Action or F-Curve.
        rig, bridge = self._scene()
        root = rig["root"]
        _clear_existing_animation_data(rig["armature"])
        first = bridge.execute_frame(self._planned(rig), keyframe=False)
        self.assertTrue(first.success, first.unmet_constraints)
        self.assertIsNone(root.animation_data)
        self.assertEqual(bridge._committed_root_rotation_encoding, "EULER")
        root.rotation_mode = "QUATERNION"
        with self.assertRaisesRegex(ValueError, "rotation encoding"):
            bridge.execute_frame(self._planned(rig, frame=2, root_orientation_quat_world=IDENTITY), keyframe=False)
        self.assertEqual(bridge._last_frame, first.frame)
        self.assertEqual(bridge._committed_root_rotation_encoding, "EULER")

    def test_t07_reject_unsupported_root_transforms(self):
        for unsupported in ("parent", "constraint", "delta", "scale"):
            with self.subTest(unsupported=unsupported):
                rig, bridge = self._scene()
                root = rig["root"]
                if unsupported == "parent":
                    root.parent = bpy.data.objects.new("Task7C4UnsupportedParent", None)
                    bpy.context.collection.objects.link(root.parent)
                elif unsupported == "constraint":
                    constraint = root.constraints.new("LIMIT_LOCATION")
                    constraint.use_min_x, constraint.min_x = True, 2.0
                elif unsupported == "delta":
                    root.delta_location.x = 0.25
                else:
                    root.scale.z = 2.0
                bpy.context.view_layer.update()
                original = root.location.copy()
                target = WholeBodyControlTargets().set_root(
                    (3.0, 2.0, 1.0), root_orientation_quat_world=IDENTITY,
                )
                with self.assertRaisesRegex(ValueError, "CharacterRoot"):
                    bridge.controller.execute_frame(target)
                self.assertEqual(root.location, original)

    def test_t08_motion_state_uses_full_body_frame(self):
        rig, _ = self._scene()
        rotation = Euler((0.35, 0.47, -0.21), "XYZ").to_matrix()
        state: MotionState = create_initial_motion_state(rig["config"])
        state = state.clone_with(
            orientation_deg=(0.0, 0.0, 95.0),
            root_orientation_quat_world=tuple(rotation.to_quaternion()),
            velocity=(0.5, -0.9, 1.6),
            acceleration=(2.0, 0.4, -0.3),
        )
        self.assertLess(math.dist(state.forward_direction_world(), rotation @ Vector((0, 1, 0))), 1e-6)
        self.assertLess(math.dist(state.local_velocity(), rotation.transposed() @ Vector(state.velocity)), 1e-6)
        self.assertLess(math.dist(state.local_acceleration(), rotation.transposed() @ Vector(state.acceleration)), 1e-6)
        self.assertEqual(state.to_dict()["root_orientation_quat_world"], state.root_orientation_quat_world)

    def test_t09_root_local_wrist_and_pole_follow_all_axes(self):
        wrist = (0.24, 0.33, 0.71)
        pole = (0.35, -0.55, 1.06)
        root = (1.0, -2.0, 3.0)
        rotation = Euler((0.25, -0.43, 0.17), "XYZ").to_matrix()
        segment = UpperLimbSegment(
            mode="IK", start_time_sec=0.0, duration_sec=1.0, position_space="ROOT_LOCAL",
            wrist_start_xyz=wrist, wrist_end_xyz=wrist, pole_start_xyz=pole, pole_end_xyz=pole,
        )
        _, _, target, _ = evaluate_upper_limb_sequence_at_time(
            (segment,), "L", 0.5, root, 90.0, tuple(rotation.to_quaternion()),
        )
        self.assertEqual(target.position_space, "ROOT_LOCAL")
        self.assertLess(math.dist(target.world_xyz, Vector(root) + rotation @ Vector(wrist)), 1e-6)
        self.assertLess(math.dist(target.pole_hint_world_xyz, Vector(root) + rotation @ Vector(pole)), 1e-6)

    def _standing_planner(self, rig, dynamics_config):
        start = (0.0, -8.0, 0.0)
        planner = MotionPlanner(
            rig["config"], rig["armature"], rig["query"], dynamics_config=dynamics_config,
        )
        planner.add_action(TerrainWalkAction(
            route=_make_standing_route(start, stand_start_frames=2, stand_stop_frames=2),
            environment=rig["query"],
        ))
        return planner, create_initial_motion_state(rig["config"], position=start)

    def _observe_standing(self, rig, dynamics_config):
        planner, initial = self._standing_planner(rig, dynamics_config)
        calls = []
        frames = []
        original_bridge = KinematicBridgeExecutor.execute_frame
        original_wbc = WholeBodyController.execute_frame

        def observe_bridge(bridge, planned, *args, **kwargs):
            calls.append(("bridge", planned.frame))
            result = original_bridge(bridge, planned, *args, **kwargs)
            frames.append((bridge, planned, result))
            return result

        def observe_wbc(controller, *args, **kwargs):
            calls.append(("WBC", controller))
            return original_wbc(controller, *args, **kwargs)

        dispatch_count = 0
        original_dispatch = WholeBodyController._execute_frame_dispatch

        def observe_dispatch(controller, *args, **kwargs):
            nonlocal dispatch_count
            dispatch_count += 1
            return original_dispatch(controller, *args, **kwargs)

        with ExitStack() as stack:
            stack.enter_context(patch.object(KinematicBridgeExecutor, "execute_frame", observe_bridge))
            stack.enter_context(patch.object(WholeBodyController, "execute_frame", observe_wbc))
            stack.enter_context(patch.object(WholeBodyController, "_execute_frame_dispatch", observe_dispatch))
            for name, label in (
                ("convert_body_motion_to_dynamics_state", "7C-1"),
                ("convert_effective_contacts_to_force_constraints", "7C-2"),
                ("step_closed_loop_dynamics", "step"),
                ("convert_dynamics_result_to_motion_target", "7C-3"),
            ):
                original = getattr(bridge_module, name)

                def observe(*args, actual=original, event=label, **kwargs):
                    calls.append((event, kwargs.get("state_curr")))
                    return actual(*args, **kwargs)

                stack.enter_context(patch.object(bridge_module, name, observe))
            output = planner.execute(initial_state=initial)
        self.assertTrue(output["success"])
        self.assertEqual(dispatch_count, len(frames))
        return output, frames, calls


    def _next_pose(self, pose, **updates):
        dt = 1.0 / self.rig_config.fps
        return replace(pose, frame=pose.frame + 1, time_seconds=pose.time_seconds + dt, **updates)

    def _bootstrap(self, config=None, *, flight=False):
        rig, _ = self._scene()
        self.rig_config = rig["config"]
        _, frames, _ = self._observe_standing(rig, None)
        _, pose, _ = frames[-1]
        _clear_existing_animation_data(rig["armature"])
        bridge = KinematicBridgeExecutor(
            rig["armature"], rig["root"], environment=rig["query"], default_fps=self.rig_config.fps,
            dynamics_config=ClosedLoopControllerConfig() if config is None else config,
        )
        if flight:
            pose = replace(pose, foot_L=replace(pose.foot_L, is_locked=False, contact_intent=False),
                           foot_R=replace(pose.foot_R, is_locked=False, contact_intent=False))
        result = bridge.execute_frame(pose, keyframe=False)
        self.assertTrue(result.success, result.unmet_constraints)
        return rig, bridge, pose, result

    def _hand_contact(self, rig, contact_type=ContactType.UNILATERAL):
        query = rig["query"]
        surface = query.query_spatial_surface((-0.24, -7.60, 1.85), (0.0, 0.0, -1.0), max_distance=1.0)
        self.assertTrue(surface.success, surface.error_reason)
        nearest = query.query_surface_at_point(surface.contact_point_world, max_distance=0.015)
        self.assertTrue(nearest.success, nearest.error_reason)
        wrist, orientation = compute_hand_target_from_surface("L", nearest, (0.0, 1.0, 0.0))
        return PlannedHandTarget(
            wrist, orientation, enabled=True, weight=1.0, contact_intent=True, is_locked=True,
            surface_id=nearest.surface_id, contact_type=contact_type, clamp_reach=False,
        ), nearest

    def test_t10_predicted_root_remaps_local_wrist_and_pole_only(self):
        _, bridge, previous, _ = self._bootstrap()
        root = Vector(previous.root_position)
        local = PlannedHandTarget(tuple(root + Vector((0.2, 0.3, 0.9))),
                                  enabled=False, position_space="ROOT_LOCAL",
                                  pole_hint_world_xyz=tuple(root + Vector((0.4, -0.3, 1.2))))
        world = replace(local, position_space="WORLD")
        pose = self._next_pose(previous, root_yaw_deg=5.0, hand_L=local, hand_R=world)
        with patch.object(bridge_module, "convert_planned_pose_to_wbc_targets",
                          wraps=bridge_module.convert_planned_pose_to_wbc_targets) as observed:
            result = bridge.execute_frame(pose, keyframe=False)
        effective = observed.call_args.args[0]
        self.assertIs(effective.hand_R, world)
        self.assertIs(pose.hand_L, local)
        self.assertEqual(effective.hand_L.rotation_deg, local.rotation_deg)
        rotation = Quaternion(result.dynamics_motion_target.root_orientation_quat_world)
        to_old_local = Quaternion((0.0, 0.0, 1.0), math.radians(5.0)).conjugated()
        expected_root = Vector(result.dynamics_motion_target.root_position_world)
        for field in ("world_xyz", "pole_hint_world_xyz"):
            want = expected_root + rotation @ (to_old_local @ (Vector(getattr(local, field)) - root))
            self.assertLess(math.dist(getattr(effective.hand_L, field), want), 1e-6)

    def test_t11_contact_lock_cannot_be_reanchored_to_root(self):
        rig, bridge, previous, accepted = self._bootstrap()
        world, _ = self._hand_contact(rig)
        local = replace(world, position_space="ROOT_LOCAL")
        with patch.object(bridge.controller, "execute_frame", wraps=bridge.controller.execute_frame) as wbc:
            with self.assertRaisesRegex(ValueError, "ROOT_LOCAL"):
                bridge.execute_frame(self._next_pose(previous, hand_L=local), keyframe=False)
        wbc.assert_not_called()
        self.assertEqual(bridge._last_frame, accepted.frame)
        self.assertEqual(world.position_space, "WORLD")

    def test_t12_first_frame_bootstraps_without_advancing_dynamics(self):
        rig, _ = self._scene()
        _, frames, calls = self._observe_standing(rig, ClosedLoopControllerConfig())
        _, _, first = frames[0]
        self.assertTrue(first.success, first.unmet_constraints)
        self.assertTrue(first.dynamics_bootstrap)
        self.assertIsNone(first.dynamics_telemetry)
        self.assertIsNone(first.dynamics_motion_target)
        self.assertIsNotNone(first.body_motion_state)
        self.assertIsNotNone(first.inertia_state)
        self.assertIsNotNone(first.dynamics_feedback_state)
        self.assertEqual([event for event, _ in calls[:4]], ["bridge", "WBC", "7C-1", "7C-2"])

        # [INTRODUCED 2026-11-28T22:19:49+08:00]
        # TASK: 7C-4 FIX-1 / BUG-01
        # PURPOSE: Observe first-frame targets and solved Root from the real planner, Bridge and WBC.
        # REASON: Cover explicit spatial initialization and Euler compatibility before ROOT_LOCAL evaluation.
        angles = (0.3, -0.4, 0.5)
        rotation = Euler(tuple(math.radians(angle) for angle in angles), "XYZ").to_quaternion()
        for spatial_input in (True, False):
            with self.subTest(spatial_input=spatial_input):
                rig, _ = self._scene()
                arm = rig["armature"]
                start = (0.0, -8.0, 0.0)
                scene_rotation = rig["root"].matrix_world.to_quaternion()
                shoulder = arm.matrix_world @ arm.pose.bones["upper_arm.L"].head
                wrist, hand_rotation, pole = _compute_ready_start_pose_from_shoulder(
                    "L", tuple(shoulder), start_pitch_deg=10.0,
                )
                local_wrist = tuple(scene_rotation.conjugated() @ (Vector(wrist) - Vector(start)))
                local_pole = tuple(scene_rotation.conjugated() @ (Vector(pole) - Vector(start)))
                duration = 3.0 / rig["config"].fps
                segment = UpperLimbSegment(
                    mode="IK", start_time_sec=0.0, duration_sec=duration, position_space="ROOT_LOCAL",
                    wrist_start_xyz=local_wrist, wrist_end_xyz=local_wrist,
                    rotation_start_deg=hand_rotation, rotation_end_deg=hand_rotation,
                    pole_start_xyz=local_pole, pole_end_xyz=local_pole,
                )
                planner, initial = self._standing_planner(rig, ClosedLoopControllerConfig())
                planner.upper_limb_L = (segment,)  # Supply the same validated central track used by production.
                planner.sequence_duration_sec = duration
                initial = initial.clone_with(
                    orientation_deg=(9.0, 8.0, 7.0) if spatial_input else angles,
                    root_orientation_quat_world=tuple(rotation) if spatial_input else None,
                )
                frames = []
                goals = []
                run_bridge = KinematicBridgeExecutor.execute_frame
                run_wbc = WholeBodyController.execute_frame

                class FirstFrameObserved(Exception):
                    pass

                def observe_bridge(bridge, planned, *args, **kwargs):
                    if frames:
                        raise FirstFrameObserved
                    result = run_bridge(bridge, planned, *args, **kwargs)
                    frames.append(result)
                    return result

                def observe_wbc(controller, targets, *args, **kwargs):
                    goals.append(targets)
                    return run_wbc(controller, targets, *args, **kwargs)

                with patch.object(KinematicBridgeExecutor, "execute_frame", observe_bridge), \
                        patch.object(WholeBodyController, "execute_frame", observe_wbc), \
                        self.assertRaises(FirstFrameObserved):
                    planner.execute(initial_state=initial)

                self.assertEqual(len(goals), 1)
                goal = goals[0]
                first = frames[0]
                self.assertTrue(first.dynamics_bootstrap)
                self.assertIsNone(first.dynamics_telemetry)
                self.assertIsNone(first.dynamics_motion_target)
                self.assertIsNone(goal.root_yaw_deg)
                self._assert_rotation(goal.root_orientation_quat_world, rotation)
                self._assert_rotation(first.body_motion_state.pose.root_orientation_quat, rotation)
                self.assertLess(math.dist(goal.hand_L.target_world_xyz, Vector(start) + rotation @ Vector(local_wrist)), 1e-5)
                self.assertLess(math.dist(goal.hand_L.pole_hint_world_xyz, Vector(start) + rotation @ Vector(local_pole)), 1e-5)

    def test_t13_planner_passes_config_to_one_production_bridge(self):
        rig, _ = self._scene()
        config = ClosedLoopControllerConfig(dt=0.1)
        result, frames, _ = self._observe_standing(rig, config)
        self.assertEqual(len(frames), result["total_frames"])
        self.assertEqual(len({id(bridge) for bridge, _, _ in frames}), 1)
        self.assertIs(frames[0][0].dynamics_config, config)
        self.assertEqual(config.dt, 0.1)

    def test_t14_second_frame_runs_dynamics_then_wbc_then_measured_feedback(self):
        rig, _ = self._scene()
        _, frames, calls = self._observe_standing(rig, ClosedLoopControllerConfig())
        self.assertEqual(
            [event for event, _ in calls[:11]],
            ["bridge", "WBC", "7C-1", "7C-2", "bridge", "step", "7C-3", "WBC", "7C-1", "7C-2", "bridge"],
        )
        self.assertIs(calls[5][1], frames[0][2].dynamics_feedback_state)
        self.assertIs(frames[1][2].dynamics_telemetry.state_current, frames[0][2].dynamics_feedback_state)

    def test_t15_one_wbc_solve_per_frame(self):
        rig, _ = self._scene()
        result, frames, calls = self._observe_standing(rig, ClosedLoopControllerConfig())
        controllers = [owner for event, owner in calls if event == "WBC"]
        self.assertEqual(len(controllers), result["total_frames"])
        self.assertTrue(all(controller is frames[0][0].controller for controller in controllers))

    def test_t16_time_step_and_source_identity_admission(self):
        rig, _ = self._scene()
        _, frames, _ = self._observe_standing(rig, ClosedLoopControllerConfig(dt=0.15))
        for (_, _, previous), (_, pose, current) in zip(frames, frames[1:]):
            expected_dt = pose.time_seconds - previous.body_motion_state.pose.time_sec
            self.assertAlmostEqual(current.dynamics_motion_target.dt, expected_dt, delta=1e-9)
        bridge, last_plan, last = frames[-1]
        dt = 1.0 / rig["config"].fps
        following = replace(last_plan, frame=last.frame + 1, time_seconds=last.motion_state.time_sec + dt)
        with patch.object(bridge_module, "step_closed_loop_dynamics", wraps=bridge_module.step_closed_loop_dynamics) as step:
            with self.assertRaisesRegex(ValueError, "dt|time"):
                bridge.execute_frame(following, dt=2.0 * dt)
            bridge.last_multi_contact.frame = -1
            with self.assertRaisesRegex(ValueError, "source|frame"):
                bridge.execute_frame(following, dt=dt)
            step.assert_not_called()

    def test_t17_compliance_retains_frame_and_time_identity(self):
        rig, _ = self._scene()
        _, frames, _ = self._observe_standing(rig, ClosedLoopControllerConfig())
        for _, _, result in frames:
            contacts = result.multi_contact
            self.assertEqual(contacts.frame, result.frame)
            self.assertEqual(contacts.time_sec, result.body_motion_state.pose.time_sec)
            for limb in ("foot_L", "foot_R"):
                record = contacts.effective_contacts[limb]
                self.assertTrue(record.last_compliance_result.is_valid)
                self.assertEqual(record.lifecycle, ContactLifecycle.ESTABLISHED)

    def test_t18_foot_uses_measured_sole_and_distinct_lock_anchor(self):
        rig, _ = self._scene()
        query = rig["query"]
        with patch.object(query, "query_ground_support_at", wraps=query.query_ground_support_at) as observed:
            _, frames, _ = self._observe_standing(rig, ClosedLoopControllerConfig())
        arm = rig["armature"]
        for side in ("L", "R"):
            lock = get_foot_support_state(arm, side)["contact_world"]
            self.assertTrue(any(math.dist(call.args[:2], tuple(lock)[:2]) <= 1e-6
                                for call in observed.call_args_list))
            limb = f"foot_{side}"
            sole = arm.matrix_world @ arm.pose.bones[f"foot.{side}"].matrix @ Vector(DEFAULT_LIMB_LOCAL_ANCHORS[limb])
            record = frames[-1][2].multi_contact.contacts[limb]
            actual = record.last_compliance_result
            displacement = sole - Vector(record.world_position)
            normal = Vector(record.world_normal)
            normal_error = displacement.dot(normal)
            self.assertAlmostEqual(actual.distance_normal_m, normal_error, delta=1e-6)
            self.assertAlmostEqual(actual.tangential_slip_m, (displacement - normal * normal_error).length, delta=1e-6)

        bridge, previous, result = frames[-1]
        self.rig_config = rig["config"]
        check_real = MultiContactState.check_all_contacts
        measured = {}

        def inject_sole_drift(contacts, points):
            measured.update(points)
            shifted = dict(points)
            actual = Vector(shifted["foot_L"])
            normal = Vector(contacts.contacts["foot_L"].world_normal)
            tangent = normal.orthogonal().normalized()
            limit = contacts.contacts["foot_L"].max_allowable_slip_m
            shifted["foot_L"] = tuple(actual + tangent * (limit + 0.10))
            return check_real(contacts, shifted)

        with patch.object(MultiContactState, "check_all_contacts", inject_sole_drift):
            with self.assertRaisesRegex(RuntimeError, "EXCESSIVE_SLIP"):
                bridge.execute_frame(self._next_pose(previous), keyframe=False)
        self.assertIn("foot_L", measured)
        self.assertEqual(bridge._last_frame, result.frame)

    def test_t19_hand_uses_surface_palm_and_actual_bone_anchor(self):
        rig, bridge, previous, _ = self._bootstrap()
        target, surface = self._hand_contact(rig)
        result = bridge.execute_frame(self._next_pose(previous, hand_L=target), keyframe=False)
        self.assertTrue(result.success, result.unmet_constraints)
        record = result.multi_contact.effective_contacts["hand_L"]
        arm = rig["armature"]
        palm = arm.matrix_world @ arm.pose.bones["hand.L"].matrix @ Vector(DEFAULT_LIMB_LOCAL_ANCHORS["hand_L"])
        self.assertEqual(record.surface_id, surface.surface_id)
        self.assertLess(math.dist(record.world_position, surface.contact_point_world), 1e-5)
        self.assertGreater(math.dist(record.world_position, target.world_xyz), 0.02)
        expected_gap = (palm - Vector(record.world_position)).dot(Vector(record.world_normal))
        self.assertAlmostEqual(record.last_compliance_result.distance_normal_m, expected_gap, delta=1e-6)

    def test_t20_true_surfaces_use_explicit_whitebox_zero_friction(self):
        rig, bridge, previous, _ = self._bootstrap()
        target, surface = self._hand_contact(rig)
        queried_object = bpy.data.objects[surface.surface_id.split(":")[1]]
        if "friction_coeff" in queried_object:
            del queried_object["friction_coeff"]
        for material in queried_object.data.materials:
            if material is not None and "friction_coeff" in material:
                del material["friction_coeff"]
        bpy.context.view_layer.update()
        rig["query"].mesh_adapter.refresh(force=True)
        target, surface = self._hand_contact(rig)
        self.assertGreater(surface.friction_coeff, 0.0)

        with patch.object(
            bridge_module, "evaluate_limb_contacts_from_armature",
            wraps=bridge_module.evaluate_limb_contacts_from_armature,
        ) as observe_records:
            result = bridge.execute_frame(self._next_pose(previous, hand_L=target), keyframe=False)
        surfaced = {item.surface_id: item for item in observe_records.call_args.kwargs["surfaces"]}
        contacts = result.multi_contact.effective_contacts
        self.assertTrue({"foot_L", "foot_R", "hand_L"}.issubset(contacts))
        for limb, contact in contacts.items():
            with self.subTest(limb=limb):
                self.assertEqual(contact.friction_coeff_static, 0.0)
                self.assertEqual(contact.friction_coeff_dynamic, 0.0)
                self.assertEqual(contact.metadata["allows_regular_support"],
                                 surface.allows_regular_support if limb == "hand_L" else True)
                self.assertTrue(contact.last_compliance_result.is_valid)
                self.assertEqual(surfaced[contact.surface_id].friction_static, 0.0)
                self.assertEqual(surfaced[contact.surface_id].friction_dynamic, 0.0)
        hand = contacts["hand_L"]
        self.assertEqual(hand.surface_id, surface.surface_id)
        self.assertLess(math.dist(hand.world_normal, surface.surface_normal_world), 1e-6)

        constraints = bridge_module.convert_effective_contacts_to_force_constraints(result.multi_contact)
        self.assertTrue(all(constraint.friction_coeff == 0.0 for constraint in constraints))
        solver_config = bridge.dynamics_config.solver_config
        foot = next(constraint for constraint in constraints if constraint.allows_regular_support)
        com = result.dynamics_feedback_state.com_position_world
        arm = Vector(foot.contact_point_world) - Vector(com)
        normal = Vector(foot.surface_normal_world)
        normal_force = normal * 150.0
        torque = arm.cross(normal_force)
        self.assertGreater(torque.length, solver_config.torque_tolerance_nm)
        feasible = solve_contact_forces(ContactWrenchTarget(tuple(normal_force), tuple(torque), com),
                                        (foot,), config=solver_config)
        self.assertTrue(feasible.is_physically_valid)
        self.assertLess(math.dist(feasible.total_contact_force, normal_force), solver_config.force_tolerance_n)
        self.assertLess(math.dist(feasible.total_contact_torque_about_com, torque), solver_config.torque_tolerance_nm)
        tangent = normal.orthogonal()
        tangent.normalize()
        demanding = ContactWrenchTarget(tuple(normal_force + 25.0 * tangent), tuple(torque), com)
        solution = solve_contact_forces(demanding, (foot,), config=solver_config)
        force = Vector(solution.contact_forces[foot.contact_id])
        self.assertLessEqual((force - normal * force.dot(normal)).length, solver_config.constraint_tolerance)

        invalid = replace(target, surface_id="missing_surface")
        next_pose = self._next_pose(self._next_pose(previous), hand_L=invalid)
        with self.assertRaisesRegex((RuntimeError, ValueError), "surface|CONTACT_GEOMETRY"):
            bridge.execute_frame(next_pose, keyframe=False)
        self.assertEqual(bridge._last_frame, result.frame)

        validate_geometry = MultiContactState.check_all_contacts

        def inject_palm_gap(contacts, actual_positions):
            record = contacts.contacts["hand_L"]
            self.assertEqual(record.friction_coeff_static, 0.0)
            actual_positions = dict(actual_positions)
            actual_positions["hand_L"] = tuple(
                Vector(record.world_position) + Vector(record.world_normal) * (record.max_allowable_gap_m + 0.10)
            )
            return validate_geometry(contacts, actual_positions)

        with patch.object(MultiContactState, "check_all_contacts", inject_palm_gap):
            next_pose = replace(next_pose, hand_L=target)
            with self.assertRaisesRegex(RuntimeError, "EXCESSIVE_GAP"):
                bridge.execute_frame(next_pose, keyframe=False)
        self.assertEqual(bridge._last_frame, result.frame)

        # [INTRODUCED 2026-11-28T22:19:49+08:00]
        # TASK: 7C-4 FIX-1 / BUG-03
        # PURPOSE: Inject malformed successful queries on both support paths using the real frame pipeline.
        # REASON: Verify rejection before the frozen 7C-2 conversion or any publication of the rejected frame.
        committed = bridge._last_dynamics_source
        history_count = len(bridge.kinematics_tracker._history)
        invalid_cases = (
            ("surface_normal_world", (0.0, 0.0, 0.0)),
            ("surface_normal_world", (1e-9, 0.0, 0.0)),
            ("surface_normal_world", (0.0, 0.0, 2.0)),
            ("surface_normal_world", (math.nan, 0.0, 1.0)),
            ("surface_normal_world", (math.inf, 0.0, 1.0)),
            ("surface_normal_world", (0.0, 1.0)),
            ("contact_point_world", (True, 0.0, 1.0)),
            ("contact_point_world", ("0", 0.0, 1.0)),
            ("contact_point_world", (0.0, math.inf, 1.0)),
            ("contact_point_world", (0.0, 1.0)),
            ("signed_distance", math.nan),
            ("surface_id", " "),
            ("allows_regular_support", 1),
        )
        for query_name in ("query_ground_support_at", "query_surface_at_point"):
            for field, value in invalid_cases:
                with self.subTest(query=query_name, field=field, value=value):
                    query = rig["query"]
                    real_query = getattr(query, query_name)

                    def inject_query(*args, **kwargs):
                        queried = real_query(*args, **kwargs)
                        self.assertTrue(queried.success, queried.error_reason)
                        return replace(queried, **{field: value})

                    with patch.object(query, query_name, side_effect=inject_query), \
                            patch.object(bridge_module, "convert_effective_contacts_to_force_constraints",
                                         wraps=bridge_module.convert_effective_contacts_to_force_constraints) as converter:
                        with self.assertRaisesRegex(ValueError, field):
                            bridge.execute_frame(next_pose, keyframe=False)
                        converter.assert_not_called()
                    self.assertEqual(bridge._last_frame, result.frame)
                    self.assertIs(bridge.last_multi_contact, result.multi_contact)
                    self.assertIs(bridge._last_dynamics_source, committed)
                    self.assertEqual(len(bridge.kinematics_tracker._history), history_count)

    def test_t21_free_ik_preserves_hand_ownership_without_contact_force(self):
        rig, bridge, previous, _ = self._bootstrap()
        hand, _ = self._hand_contact(rig)
        hand = replace(hand, contact_intent=False, is_locked=False, surface_id=None, contact_type=ContactType.FREE)
        right_fk = (3.0, 0.0, 0.0)
        fk_targets = {**previous.fk_joint_rotations_deg, "upper_arm.R": right_fk}
        pose = self._next_pose(previous, hand_L=hand, fk_joint_rotations_deg=fk_targets)
        result = bridge.execute_frame(pose, keyframe=False)
        self.assertTrue(result.wbc_result.end_effectors["hand_L"].enabled)
        right_rotation = rig["armature"].pose.bones["upper_arm.R"].rotation_euler.to_quaternion()
        self._assert_rotation(right_rotation, Euler((math.radians(3.0), 0.0, 0.0), "XYZ").to_quaternion())
        self.assertFalse(result.wbc_result.end_effectors["hand_R"].enabled)
        self.assertNotIn("hand_L", result.multi_contact.effective_contacts)
        self.assertEqual(result.multi_contact.contacts["hand_L"].lifecycle, ContactLifecycle.RELEASED)
        self.assertFalse(any("hand_L" in c.contact_id for c in bridge._last_dynamics_source[2]))

    def test_t22_effective_grasp_is_explicitly_rejected(self):
        rig, bridge, previous, accepted = self._bootstrap()
        target, _ = self._hand_contact(rig, ContactType.GRASP)
        with self.assertRaisesRegex((ValueError, RuntimeError), "GRASP|grasp"):
            bridge.execute_frame(self._next_pose(previous, hand_L=target), keyframe=False)
        self.assertIs(bridge._last_dynamics_source[0], accepted.body_motion_state)

    def test_t23_infeasible_control_preserves_admitted_physics(self):
        _, bridge, previous, _ = self._bootstrap(flight=True)
        pose = self._next_pose(previous, root_position=tuple(Vector(previous.root_position) + Vector((0.3, 0, 0))))
        result = bridge.execute_frame(pose, keyframe=False)
        self.assertTrue(result.dynamics_telemetry.state_advanced)
        self.assertFalse(result.dynamics_telemetry.is_control_feasible)
        self.assertFalse(result.dynamics_motion_target.is_control_feasible)
        self.assertEqual(result.dynamics_motion_target.step_status, result.dynamics_telemetry.step_status)

    def test_t24_rejected_physics_does_not_call_wbc_or_commit(self):
        config = ClosedLoopControllerConfig(
            admissibility_policy=ClosedLoopAdmissibilityPolicy(strict_freeze_on_infeasible=True),
        )
        rig, bridge, previous, accepted = self._bootstrap(config, flight=True)
        pose = self._next_pose(previous, root_position=tuple(Vector(previous.root_position) + Vector((0.3, 0, 0))))
        original_animation = rig["root"].animation_data
        with patch.object(bridge.controller, "execute_frame", wraps=bridge.controller.execute_frame) as wbc:
            with self.assertRaises((ValueError, RuntimeError)):
                bridge.execute_frame(pose, keyframe=True)
        wbc.assert_not_called()
        self.assertEqual(rig["root"].animation_data, original_animation)
        self.assertIs(bridge._last_dynamics_source[0], accepted.body_motion_state)
        self.assertIs(bridge.kinematics_tracker._history[-1], accepted.body_motion_state)

    def test_t25_wbc_fault_compensates_and_does_not_publish(self):
        rig, bridge, previous, accepted = self._bootstrap()
        root = rig["root"]
        before = root.matrix_world.copy()
        original = bridge.controller._execute_frame_dispatch

        def after_solve(*args, **kwargs):
            original(*args, **kwargs)
            raise RuntimeError("injected WBC failure")

        with patch.object(bridge.controller, "_execute_frame_dispatch", side_effect=after_solve):
            with self.assertRaisesRegex(RuntimeError, "injected WBC failure"):
                bridge.execute_frame(self._next_pose(previous))
        self.assertIs(bridge._last_dynamics_source[0], accepted.body_motion_state)
        self.assertEqual(bridge._last_frame, accepted.frame)
        self.assertEqual(root.matrix_world, before)

    def test_t26_contact_or_measured_conversion_fault_prevents_commit(self):
        for failure in ("check_all_contacts", "convert_body_motion_to_dynamics_state"):
            with self.subTest(failure=failure):
                rig, bridge, previous, accepted = self._bootstrap()
                owner = MultiContactState if failure == "check_all_contacts" else bridge_module
                before = rig["root"].matrix_world.copy()
                with patch.object(owner, failure, side_effect=RuntimeError("injected preparation failure")):
                    with self.assertRaisesRegex(RuntimeError, "injected preparation failure"):
                        bridge.execute_frame(self._next_pose(previous))
                self.assertIs(bridge._last_dynamics_source[0], accepted.body_motion_state)
                self.assertIs(bridge.kinematics_tracker._history[-1], accepted.body_motion_state)
                self.assertEqual(rig["root"].matrix_world, before)

    def test_t27_keyframe_failure_retains_committed_source_and_blocks_sequence(self):
        for exception in (None, RuntimeError("injected keyframe exception")):
            with self.subTest(exception=exception):
                rig, bridge, previous, accepted = self._bootstrap()
                root = rig["root"]

                class FaultedRoot:
                    def __getattr__(self, name):
                        return getattr(root, name)

                    def keyframe_insert(self, data_path, **kwargs):
                        if data_path == "rotation_quaternion":
                            if exception is not None:
                                raise exception
                            return False
                        return root.keyframe_insert(data_path, **kwargs)

                bridge.root_obj = FaultedRoot()
                pose = self._next_pose(previous)
                prior = (bridge._last_frame, bridge._last_time_sec, bridge.last_multi_contact,
                         bridge.last_active_limb_targets, bridge._last_dynamics_source)
                with self.assertRaisesRegex(RuntimeError, "keyframe"):
                    bridge.execute_frame(pose)
                self.assertEqual(prior, (bridge._last_frame, bridge._last_time_sec, bridge.last_multi_contact,
                                         bridge.last_active_limb_targets, bridge._last_dynamics_source))
                self.assertIs(bridge.kinematics_tracker._history[-1], accepted.body_motion_state)
                self.assertTrue(bridge._dynamics_requires_reinitialization)
                bridge.reset()
                with self.assertRaisesRegex(RuntimeError, "reinitialization"):
                    bridge.execute_frame(pose, keyframe=False)

    def test_t28_each_step_consumes_previous_actual_feedback(self):
        rig, _ = self._scene()
        _, frames, _ = self._observe_standing(rig, ClosedLoopControllerConfig())
        self.assertGreaterEqual(len(frames), 3)
        for (bridge, _, previous), (_, _, current) in zip(frames, frames[1:]):
            self.assertIs(current.dynamics_telemetry.state_current, previous.dynamics_feedback_state)
            self.assertIsNot(current.dynamics_telemetry.state_current, previous.dynamics_telemetry.state_next
                             if previous.dynamics_telemetry is not None else None)
            self.assertEqual(previous.dynamics_feedback_state.com_position_world, previous.body_motion_state.pose.com_world)
            self.assertIs(bridge.kinematics_tracker._history[-1], frames[-1][2].body_motion_state)

    def test_t29_action_telemetry_separates_actual_and_planned_values(self):
        # [INTRODUCED 2026-11-28T22:19:49+08:00]
        # TASK: 7C-4 FIX-1 / BUG-01 and BUG-03 / T29
        # PURPOSE: Exercise successful measured telemetry on short native action profiles.
        # REASON: A stationary or low-travel whitebox fixture can validate reporting without demanding unsupported traction.
        profiles = (
            (StartStopWalkAction, dict(
                start_stop_stand_start_frames=3, start_stop_accel_frames=0, start_stop_steady_frames=0,
                start_stop_decel_frames=0, start_stop_stand_end_frames=0,
            )),
            (RunAction, dict(
                run_cycles=1, run_cycle_frames=4, run_stance_frames=2, run_step_length=0.02,
                run_pelvis_sway_amp=0.001, run_pelvis_yaw_deg=1.0, run_pelvis_roll_deg=1.0,
                run_torso_yaw_deg=1.0, run_arm_swing_deg=2.0, run_elbow_swing_deg=2.0,
            )),
            (SprintStartAction, dict(
                sprint_prep_frames=3, sprint_accel_frames=1, sprint_steady_frames=0,
                sprint_target_speed=0.04, sprint_crouch_start=-0.015, sprint_lean_start_deg=1.0,
            )),
            (SprintBrakeAction, dict(sprint_brake_frames=2, sprint_settle_frames=0)),
            (TerrainWalkAction, {}),
        )
        for action_type, profile in profiles:
            with self.subTest(action=action_type.__name__, scenario="short telemetry"):
                rig, _ = self._scene()
                start = (0.0, -8.0, 0.0)
                pipeline_config = replace(rig["config"], fps=120, **profile)
                planner = MotionPlanner(
                    pipeline_config, rig["armature"], rig["query"],
                    dynamics_config=ClosedLoopControllerConfig(),
                )
                initial = create_initial_motion_state(pipeline_config, position=start)
                if action_type is TerrainWalkAction:
                    action = action_type(
                        route=_make_standing_route(start, stand_start_frames=2, stand_stop_frames=2),
                        environment=rig["query"],
                    )
                elif action_type is SprintBrakeAction:
                    initial = initial.clone_with(mode=MotionMode.SPRINT, velocity=(0.0, 0.51, 0.0))
                    action = action_type()
                else:
                    action = action_type()
                planner.add_action(action)
                outputs = []
                original_execute = KinematicBridgeExecutor.execute_frame

                def observe(bridge, planned, *args, **kwargs):
                    result = original_execute(bridge, planned, *args, **kwargs)
                    outputs.append((planned, result))
                    return result

                with patch.object(KinematicBridgeExecutor, "execute_frame", observe):
                    aggregate = planner.execute(initial_state=initial)

                self.assertTrue(aggregate["success"])
                self.assertGreaterEqual(len(outputs), 2)
                self.assertTrue(outputs[0][1].dynamics_bootstrap)
                self.assertTrue(all(result.dynamics_motion_target is not None for _, result in outputs[1:]))
                self.assertEqual(len(outputs), len(aggregate["frame_records"]))
                for row, (planned, result) in zip(aggregate["frame_records"], outputs, strict=True):
                    self.assertAlmostEqual(row["root_y"], result.motion_state.position[1], delta=1e-4)
                    self.assertAlmostEqual(row["planned_root_y"], planned.root_position[1], delta=1e-4)
                    self.assertAlmostEqual(row["planned_speed_mps"], planned.speed_mps, delta=1e-4)
                    self.assertAlmostEqual(row["planned_accel_mps2"], planned.accel_mps2, delta=1e-4)
                    self.assertAlmostEqual(row["root_x"], result.motion_state.position[0], delta=1e-4)
                    self.assertAlmostEqual(row["root_z"], result.motion_state.position[2], delta=1e-4)
                    self.assertAlmostEqual(row["speed_mps"], result.motion_state.horizontal_speed_mps, delta=1e-4)
                    self.assertAlmostEqual(row["accel_mps2"], result.motion_state.local_acceleration()[1], delta=1e-4)
                    self.assertEqual(row["root_velocity_world"], result.motion_state.velocity)
                    self.assertEqual(row["root_acceleration_world"], result.motion_state.acceleration)
                    self.assertEqual(result.motion_state.velocity, result.body_motion_state.velocity.root_linear_velocity)
                    self.assertEqual(result.motion_state.acceleration, result.body_motion_state.velocity.root_linear_acceleration)
                    self.assertEqual(result.motion_state.position, result.body_motion_state.pose.root_position)
                    self.assertEqual(result.dynamics_feedback_state.com_position_world, result.body_motion_state.pose.com_world)
                    if result.dynamics_motion_target is not None:
                        predicted = result.dynamics_motion_target
                        self.assertEqual(row["predicted_root_position_world"], predicted.root_position_world)
                        actual = result.dynamics_feedback_state
                        errors = result.motion_state.params["dynamics_feedback_error"]
                        for key, current, target in (
                            ("root_position", result.body_motion_state.pose.root_position, predicted.root_position_world),
                            ("com_position", actual.com_position_world, predicted.predicted_com_position_world),
                            ("com_velocity", actual.com_velocity_world, predicted.predicted_com_velocity_world),
                            ("angular_momentum", actual.angular_momentum_about_com_world,
                             predicted.predicted_angular_momentum_about_com_world),
                        ):
                            expected = tuple(a - b for a, b in zip(current, target, strict=True))
                            self.assertLess(math.dist(errors[key]["vector"], expected), 1e-8)
                            self.assertAlmostEqual(errors[key]["norm"], math.hypot(*expected), delta=1e-8)
                        dot = sum(a * b for a, b in zip(actual.orientation_quat_world,
                                                       predicted.root_orientation_quat_world, strict=True))
                        self.assertAlmostEqual(errors["orientation_rad"], 2.0 * math.acos(min(1.0, abs(dot))), delta=1e-6)

                rows = aggregate["frame_records"]
                self.assertAlmostEqual(aggregate["peak_speed_mps"], max(row["speed_mps"] for row in rows), delta=1e-5)
                self.assertAlmostEqual(aggregate["total_root_displacement"], rows[-1]["root_y"] - rows[0]["root_y"], delta=1e-5)

        # [INTRODUCED 2026-11-28T22:19:49+08:00]
        # TASK: 7C-4 FIX-1 / BUG-01 and BUG-03 / T29
        # PURPOSE: Observe a stock run's real zero-friction wrench rejection under strict admission.
        # REASON: Failed controls must stop at the last successful frame without publishing a new pose source.
        with self.subTest(action="RunAction", scenario="default plan and strict zero-friction admission"):
            rig, _ = self._scene()
            config = ClosedLoopControllerConfig(admissibility_policy=ClosedLoopAdmissibilityPolicy(
                strict_freeze_on_infeasible=True, strict_solved_only=True,
            ))
            planner = MotionPlanner(rig["config"], rig["armature"], rig["query"], dynamics_config=config)
            planner.add_action(RunAction())
            initial = create_initial_motion_state(rig["config"], position=(0.0, -8.0, 0.0))
            accepted = []
            attempted = []
            steps = []
            wbc_calls = []
            execute_bridge = KinematicBridgeExecutor.execute_frame
            execute_wbc = WholeBodyController.execute_frame
            advance = bridge_module.step_closed_loop_dynamics

            def observe_attempt(bridge, planned, *args, **kwargs):
                attempted.append((bridge, planned.frame))
                result = execute_bridge(bridge, planned, *args, **kwargs)
                self.assertTrue(result.success, result.unmet_constraints)
                accepted.append(result)
                return result

            def observe_step(*args, **kwargs):
                result = advance(*args, **kwargs)
                steps.append((result, kwargs["contacts"]))
                return result

            def observe_solve(controller, targets, *args, **kwargs):
                wbc_calls.append(targets)
                return execute_wbc(controller, targets, *args, **kwargs)

            with patch.object(KinematicBridgeExecutor, "execute_frame", observe_attempt), \
                    patch.object(WholeBodyController, "execute_frame", observe_solve), \
                    patch.object(bridge_module, "step_closed_loop_dynamics", observe_step):
                with self.assertRaisesRegex(ValueError, "step did not admit physical advancement"):
                    planner.execute(initial_state=initial)
            self.assertTrue(accepted)
            self.assertEqual(len(attempted), len(accepted) + 1)
            self.assertEqual(len(wbc_calls), len(accepted))
            bridge, rejected_frame = attempted[-1]
            last_good = accepted[-1]
            rejected_step, contacts = steps[-1]
            self.assertFalse(rejected_step.state_advanced)
            self.assertFalse(rejected_step.is_control_feasible)
            self.assertTrue(all(constraint.friction_coeff == 0.0 for constraint in contacts))
            solver = config.solver_config
            self.assertTrue(rejected_step.solver_force_residual_n > solver.force_tolerance_n
                            or rejected_step.solver_torque_residual_nm > solver.torque_tolerance_nm)
            self.assertEqual(rejected_frame, last_good.frame + 1)
            self.assertEqual(bridge._last_frame, last_good.frame)
            self.assertIs(bridge.last_multi_contact, last_good.multi_contact)
            self.assertIs(bridge._last_dynamics_source[0], last_good.body_motion_state)
            self.assertIs(bridge.kinematics_tracker._history[-1], last_good.body_motion_state)

    def test_t30_reset_and_new_sequences_drop_actual_source(self):
        rig, bridge, previous, accepted = self._bootstrap()
        bridge.reset()
        self.assertIsNone(bridge._last_dynamics_source)
        self.assertIsNone(bridge._last_frame)
        self.assertIsNone(bridge._committed_root_rotation_encoding)
        self.assertEqual(bridge.kinematics_tracker._history, [])
        initialized = bridge.execute_frame(previous, keyframe=False)
        self.assertTrue(initialized.dynamics_bootstrap)
        self.assertIsNot(initialized.body_motion_state, accepted.body_motion_state)
        # [INTRODUCED 2026-11-28T22:19:49+08:00]
        # TASK: 7C-4 FIX-1 / BUG-02
        # PURPOSE: Observe reset after rejection of a frame beyond WBC commit.
        # REASON: Dropping sequence history must retain the recovery requirement.
        update = bridge.kinematics_tracker.update

        def reject_commit(*args, **kwargs):
            if kwargs.get("commit", True):
                raise RuntimeError("injected Tracker publication failure")
            return update(*args, **kwargs)

        with patch.object(bridge.kinematics_tracker, "update", side_effect=reject_commit):
            with self.assertRaisesRegex(RuntimeError, "injected Tracker publication failure"):
                bridge.execute_frame(self._next_pose(previous), keyframe=False)
        self.assertEqual(bridge._committed_root_rotation_encoding, "QUATERNION")
        bridge.reset()
        self.assertIsNone(bridge._committed_root_rotation_encoding)
        self.assertTrue(bridge._dynamics_requires_reinitialization)
        with self.assertRaisesRegex(RuntimeError, "reinitialization"):
            bridge.execute_frame(previous, keyframe=False)

        for config, mode in ((None, "XYZ"), (ClosedLoopControllerConfig(), "QUATERNION")):
            _, frames, _ = self._observe_standing(rig, config)
            self.assertIs(frames[0][2].dynamics_bootstrap, config is not None)
            self.assertEqual(rig["root"].rotation_mode, mode)

if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    unittest.main(argv=[sys.argv[0], *argv], verbosity=2)
