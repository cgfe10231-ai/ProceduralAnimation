"""Frozen Task 7C-3 data-contract checks. Run headless with -- --failfast."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import FrozenInstanceError, fields, replace
import math
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.motion import body_kinematics, closed_loop_dynamics, contact_force_solver, forward_dynamics, kinematic_bridge
from src.motion.closed_loop_dynamics import (
    ClosedLoopControllerConfig,
    ClosedLoopFrameTelemetry,
    ClosedLoopStepStatus,
    DesiredMotionReference,
    step_closed_loop_dynamics,
)
from src.motion.contact_force_solver import ContactSolverStatus
from src.motion.forward_dynamics import InertiaTensor3x3
from src.motion.kinematic_bridge import (
    DynamicsMotionTarget,
    KinematicBridgeExecutor,
    convert_body_motion_to_dynamics_state,
    convert_dynamics_result_to_motion_target,
)
from src.motion.whole_body_controller import WholeBodyController
from src.scene.environment_query import DynamicsEnvironmentQuery
from tests.verify_task7b3_environment_hand_integration import _sha256_file
from tests.verify_task7c1_dynamics_state_conversion import Q, R, _capture_sequence, _scene_values, _transform_vector


PLAYGROUND_BLEND = REPO_ROOT / "output" / "dynamics_playground.blend"
ZERO = (0.0, 0.0, 0.0)
IDENTITY = (1.0, 0.0, 0.0, 0.0)
DT = 0.05
GRAVITY = (0.0, 0.0, -9.81)


def _add(a, b):
    return tuple(x + y for x, y in zip(a, b, strict=True))


def _difference(a, b):
    return tuple(x - y for x, y in zip(a, b, strict=True))


def _scale(vector, scale):
    return tuple(scale * value for value in vector)


def _axis_rotation(axis, angle):
    """Independent axis-angle reference, using Rodrigues' formula for the matrix."""
    x, y, z = _scale(axis, 1.0 / math.hypot(*axis))
    c, s = math.cos(angle), math.sin(angle)
    skew = ((0.0, -z, y), (z, 0.0, -x), (-y, x, 0.0))
    unit = (x, y, z)
    matrix = tuple(tuple(c * (i == j) + (1.0 - c) * unit[i] * unit[j] + s * skew[i][j]
                         for j in range(3)) for i in range(3))
    return (math.cos(angle / 2), *_scale(unit, math.sin(angle / 2))), matrix


def _compose(a, b):
    """Hamilton product for the test's global-rotation fixture."""
    w, x, y, z = a
    p, q, r, s = b
    return (w*p-x*q-y*r-z*s, w*q+x*p+y*s-z*r,
            w*r-x*s+y*p+z*q, w*s+x*r-y*q+z*p)


def _synthetic_step(motion, source, *, dt=DT, position=None, orientation=None,
                    acceleration=ZERO, momentum_rate=ZERO,
                    step=ClosedLoopStepStatus.SUCCESS_EXACT,
                    solver=ContactSolverStatus.SOLVED):
    """Construct a labeled contract sample, independent of optimizer execution."""
    next_state = replace(
        source, timestamp=source.timestamp + dt,
        com_position_world=source.com_position_world if position is None else position,
        orientation_quat_world=source.orientation_quat_world if orientation is None else orientation,
        com_velocity_world=_add(source.com_velocity_world, _scale(acceleration, dt)),
        angular_momentum_about_com_world=_add(source.angular_momentum_about_com_world,
                                              _scale(momentum_rate, dt)),
    )
    return ClosedLoopFrameTelemetry(
        frame_index=motion.pose.frame, timestamp=source.timestamp, state_current=source, state_next=next_state,
        motion_reference=DesiredMotionReference(), commanded_linear_acceleration_world=ZERO,
        commanded_angular_momentum_rate_world=ZERO, target_contact_wrench_force_world=ZERO,
        target_contact_wrench_torque_world=ZERO, solver_status=solver, solver_is_physically_valid=True,
        solver_force_residual_n=0.0, solver_torque_residual_nm=0.0,
        actual_contact_forces={}, actual_net_force_world=_scale(acceleration, source.mass),
        actual_net_torque_about_com_world=momentum_rate, actual_linear_acceleration_world=acceleration,
        actual_angular_momentum_rate_world=momentum_rate, step_status=step, is_physically_valid=True,
        state_advanced=True, is_control_feasible=True, is_contact_solution_physically_valid=True,
        is_policy_admitted=True, is_target_satisfied=True, message="Synthetic conversion contract sample",
    )


def _convert(motion, source, result, *, dt=DT, target_frame=None, target_time_sec=None):
    return convert_dynamics_result_to_motion_target(
        motion, source, result, dt=dt,
        target_frame=motion.pose.frame + 1 if target_frame is None else target_frame,
        target_time_sec=source.timestamp + dt if target_time_sec is None else target_time_sec,
    )


class TestTask7C3DynamicsMotionTarget(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source_hash = _sha256_file(PLAYGROUND_BLEND)
        cls.addClassCleanup(cls._check_source_hash)
        standing, stationary = _capture_sequence(
            standing_shoulder_L=(-0.24, -8.0, 1.505),
            standing_shoulder_R=(0.24, -8.0, 1.505),
        )
        cls.standing_bones = len(standing["env_ctx"]["armature"].pose.bones)
        _, cls.stationary, inertia, _ = stationary[0]
        cls.source = convert_body_motion_to_dynamics_state(cls.stationary, inertia)
        shoulder = standing["frame_snapshots"][0]
        fps = standing["fps"]
        bridge_frames = []
        original_execute = KinematicBridgeExecutor.execute_frame

        def observe_bridge(bridge, *args, **kwargs):
            result = original_execute(bridge, *args, **kwargs)
            if result.success:
                bridge_frames.append((bridge, result.multi_contact))
            return result

        with patch.object(KinematicBridgeExecutor, "execute_frame", observe_bridge):
            moving, moving_frames = _capture_sequence(
                standing_shoulder_L=shoulder.shoulder_world_L,
                standing_shoulder_R=shoulder.shoulder_world_R,
                left_spec={
                    "ray_origin": (-0.24, -7.60, 1.85), "ray_direction": (0.0, 0.0, -1.0),
                    "max_distance": 1.0, "tangent_hint": (0.0, 1.0, 0.0), "start_pitch_deg": 10.0,
                    "start_time_sec": 2.0 / fps, "duration_sec": 9.0 / fps,
                },
            )
        cls.moving_bones = len(moving["env_ctx"]["armature"].pose.bones)
        cls.active_bridge, cls.live_contacts = bridge_frames[-1]
        cls.motion_goals = moving["acq_L"]["segments"]
        reach = moving["acq_L"]
        begin, end = reach["start_time_sec"], reach["start_time_sec"] + reach["duration_sec"]
        index = max((n for n, frame in enumerate(moving_frames) if begin < frame[1].pose.time_sec < end),
                    key=lambda n: moving_frames[n][2].angular_momentum_magnitude)
        _, cls.moving, moving_inertia, cls.moving_wbc = moving_frames[index]
        cls.moving_contacts = bridge_frames[index][1]
        cls.moving_source = convert_body_motion_to_dynamics_state(cls.moving, moving_inertia)

    @classmethod
    def _check_source_hash(cls):
        if _sha256_file(PLAYGROUND_BLEND) != cls.source_hash:
            raise AssertionError("Task 7C-3 source playground SHA-256 changed")

    def assert_vector_close(self, actual, expected, *, tolerance=1e-8):
        self.assertEqual(len(actual), len(expected))
        for a, b in zip(actual, expected):
            self.assertTrue(math.isclose(a, b, rel_tol=tolerance, abs_tol=tolerance), f"{a} != {b}")

    def assert_same_rotation(self, actual, expected):
        self.assertAlmostEqual(math.hypot(*actual), 1.0, delta=1e-9)
        self.assertLessEqual(min(math.dist(actual, expected), math.dist(actual, _scale(expected, -1.0))), 1e-8)

    def _spatial_fixture(self, *, q=IDENTITY, r0=(0.3, -0.5, 0.75), com=(1.2, 0.9, 2.1)):
        pose = replace(self.stationary.pose, root_position=r0, com_world=com, root_orientation_quat=q)
        return (replace(self.stationary, pose=pose),
                replace(self.source, com_position_world=com, orientation_quat_world=q))

    def _actual_step(self, motion, source, *, demand=GRAVITY, dt=DT):
        return step_closed_loop_dynamics(
            source, DesiredMotionReference(target_linear_acceleration_world=demand), (),
            ClosedLoopControllerConfig(dt=dt, gravity_acceleration_world=GRAVITY),
            frame_index=motion.pose.frame,
        )

    def test_t01_real_stationary_body_zero_change_mapping(self):
        self.assertEqual(self.standing_bones, 19)
        source = self.source
        self.assertEqual(source.com_velocity_world, ZERO)
        outcome = _convert(self.stationary, source, _synthetic_step(self.stationary, source))
        self.assertIsInstance(outcome, DynamicsMotionTarget)
        self.assert_vector_close(outcome.root_position_world, self.stationary.pose.root_position)
        self.assertGreater(math.dist(outcome.root_position_world, source.com_position_world), 1e-4)
        self.assert_same_rotation(outcome.root_orientation_quat_world, source.orientation_quat_world)
        self.assertEqual(outcome.predicted_com_position_world, source.com_position_world)

    def test_t02_real_body_with_existing_dynamics_single_step(self):
        result = self._actual_step(self.stationary, self.source)
        self.assertIs(result.state_current, self.source)
        self.assertIs(result.step_status, ClosedLoopStepStatus.SUCCESS_EXACT)
        self.assertTrue(result.state_advanced)
        outcome = _convert(self.stationary, self.source, result)
        self.assertEqual(outcome.source_frame, self.stationary.pose.frame)
        self.assertEqual(outcome.target_frame, self.stationary.pose.frame + 1)
        self.assertEqual(outcome.source_time_sec, self.source.timestamp)
        self.assertEqual(outcome.target_time_sec, result.state_next.timestamp)
        self.assertEqual(outcome.dt, DT)
        self.assertEqual(outcome.predicted_com_position_world, result.state_next.com_position_world)
        self.assertEqual(outcome.predicted_com_velocity_world, result.state_next.com_velocity_world)
        self.assertEqual(outcome.predicted_angular_momentum_about_com_world,
                         result.state_next.angular_momentum_about_com_world)
        self.assert_vector_close(outcome.actual_linear_acceleration_world, GRAVITY)
        self.assertLess(outcome.predicted_com_position_world[2], self.source.com_position_world[2])

    def test_t03_three_dimensional_pure_translation(self):
        motion, source = self._spatial_fixture(q=Q)
        for shift in ((2.0, 0.0, 0.0), (0.0, -3.0, 0.0), (0.0, 0.0, 4.0), (2.0, -3.0, 4.0)):
            with self.subTest(shift=shift):
                c1 = _add(source.com_position_world, shift)
                result = _synthetic_step(motion, source, position=c1)
                outcome = _convert(motion, source, result)
                self.assert_vector_close(outcome.root_position_world, _add(motion.pose.root_position, shift))
                self.assert_vector_close(_difference(c1, outcome.root_position_world),
                                         _difference(source.com_position_world, motion.pose.root_position))
                self.assertEqual(outcome.predicted_com_position_world, c1)
                self.assert_same_rotation(outcome.root_orientation_quat_world, Q)

    def test_t04_non_axis_aligned_full_rotation(self):
        motion, source = self._spatial_fixture(q=Q)
        q1, r1 = _axis_rotation((-2.0, 3.0, 1.0), 1.4)
        c1 = (4.0, -2.0, 3.1)
        offset = _transform_vector(tuple(zip(*R)), _difference(source.com_position_world, motion.pose.root_position))
        expected = _difference(c1, _transform_vector(r1, offset))
        outcome = _convert(motion, source, _synthetic_step(motion, source, position=c1, orientation=q1))
        self.assert_vector_close(outcome.root_position_world, expected)
        self.assert_same_rotation(outcome.root_orientation_quat_world, q1)

    def test_t05_preserves_independent_roll_pitch_and_yaw(self):
        motion, source = self._spatial_fixture()
        offset = _difference(source.com_position_world, motion.pose.root_position)
        for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
            with self.subTest(axis=axis):
                quat, matrix = _axis_rotation(axis, math.pi / 3)
                outcome = _convert(motion, source, _synthetic_step(motion, source, orientation=quat))
                self.assert_same_rotation(outcome.root_orientation_quat_world, quat)
                self.assert_vector_close(outcome.root_position_world,
                                         _difference(source.com_position_world, _transform_vector(matrix, offset)))

    def test_t06_large_angles_and_near_singular_pitch(self):
        motion, source = self._spatial_fixture()
        offset = _difference(source.com_position_world, motion.pose.root_position)
        for axis, angle in (((0, 1, 0), math.pi / 2 - 1e-7), ((0, 1, 0), math.pi / 2),
                            ((1, 0, 0), math.pi), ((1, -2, 3), 2.9)):
            with self.subTest(axis=axis, angle=angle):
                quat, matrix = _axis_rotation(axis, angle)
                outcome = _convert(motion, source, _synthetic_step(motion, source, orientation=quat))
                self.assertTrue(all(math.isfinite(x) for x in (*outcome.root_position_world, *outcome.root_orientation_quat_world)))
                self.assert_same_rotation(outcome.root_orientation_quat_world, quat)
                self.assert_vector_close(outcome.root_position_world,
                                         _difference(source.com_position_world, _transform_vector(matrix, offset)))

    def test_t07_quaternion_double_cover(self):
        motion, source = self._spatial_fixture(q=Q)
        q1, matrix = _axis_rotation((2, 1, 3), 1.8)
        offset = _transform_vector(tuple(zip(*R)), _difference(source.com_position_world, motion.pose.root_position))
        expected = _difference(source.com_position_world, _transform_vector(matrix, offset))
        for current_sign in (1.0, -1.0):
            for next_sign in (1.0, -1.0):
                with self.subTest(current_sign=current_sign, next_sign=next_sign):
                    signed_source = replace(source, orientation_quat_world=_scale(Q, current_sign))
                    result = _synthetic_step(motion, signed_source, orientation=_scale(q1, next_sign))
                    outcome = _convert(motion, signed_source, result)
                    self.assert_same_rotation(outcome.root_orientation_quat_world, q1)
                    self.assert_vector_close(outcome.root_position_world, expected)

    def test_t08_world_translation_covariance(self):
        motion, source = self._spatial_fixture(q=Q)
        q1, r1 = _axis_rotation((1, -1, 2), 2.0)
        c1, shift = (3.0, 4.0, 5.0), (-2.0, 1.0, 8.0)
        offset = _transform_vector(tuple(zip(*R)), _difference(source.com_position_world, motion.pose.root_position))
        root_expected = _difference(c1, _transform_vector(r1, offset))
        translated = replace(motion, pose=replace(motion.pose, root_position=_add(motion.pose.root_position, shift),
                                                 com_world=_add(motion.pose.com_world, shift)))
        shifted_source = replace(source, com_position_world=_add(source.com_position_world, shift))
        outcome = _convert(translated, shifted_source,
                           _synthetic_step(translated, shifted_source, position=_add(c1, shift), orientation=q1))
        self.assert_vector_close(outcome.root_position_world, _add(root_expected, shift))
        self.assert_same_rotation(outcome.root_orientation_quat_world, q1)

    def test_t09_world_rotation_covariance(self):
        motion, source = self._spatial_fixture(q=Q)
        v, h = (0.1, 0.3, -0.7), (0.5, -1.0, 1.5)
        acceleration, rate, c1 = (0.2, 1.0, -2.0), (-2.0, 0.5, 1.0), (3.0, 5.0, -1.0)
        q1, r1 = _axis_rotation((0, 2, 3), 1.2)
        q_global, transform = _axis_rotation((3, -1, 2), 1.9)

        def rotate(vector):
            return _transform_vector(transform, vector)

        offset = _transform_vector(tuple(zip(*R)), _difference(source.com_position_world, motion.pose.root_position))
        expected_root = _difference(c1, _transform_vector(r1, offset))
        rotated_pose = replace(motion.pose, root_position=rotate(motion.pose.root_position),
                               com_world=rotate(motion.pose.com_world), root_orientation_quat=_compose(q_global, Q))
        rotated_motion = replace(motion, pose=rotated_pose,
                                 velocity=replace(motion.velocity, com_linear_velocity=rotate(v)))
        rotated_source = replace(source, com_position_world=rotate(source.com_position_world),
                                 com_velocity_world=rotate(v), angular_momentum_about_com_world=rotate(h),
                                 orientation_quat_world=_compose(q_global, Q))
        result = _synthetic_step(rotated_motion, rotated_source, position=rotate(c1),
                                 orientation=_compose(q_global, q1), acceleration=rotate(acceleration),
                                 momentum_rate=rotate(rate))
        outcome = _convert(rotated_motion, rotated_source, result)
        self.assert_vector_close(outcome.root_position_world, rotate(expected_root))
        self.assert_same_rotation(outcome.root_orientation_quat_world, _compose(q_global, q1))
        self.assert_vector_close(outcome.predicted_com_position_world, rotate(c1))
        self.assert_vector_close(outcome.predicted_com_velocity_world, rotate(_add(v, _scale(acceleration, DT))))
        self.assert_vector_close(outcome.predicted_angular_momentum_about_com_world, rotate(_add(h, _scale(rate, DT))))
        self.assert_vector_close(outcome.actual_linear_acceleration_world, rotate(acceleration))
        self.assert_vector_close(outcome.actual_angular_momentum_rate_world, rotate(rate))

    def test_t10_root_com_reconstruction_invariant(self):
        motion, source = self._spatial_fixture(q=Q)
        q1, r1 = _axis_rotation((2, -1, 3), 2.6)
        c1 = (5.0, 2.0, -3.0)
        offset = _transform_vector(tuple(zip(*R)), _difference(source.com_position_world, motion.pose.root_position))
        self.assertGreater(math.hypot(*offset), 0.5)
        outcome = _convert(motion, source, _synthetic_step(motion, source, position=c1, orientation=q1))
        self.assert_vector_close(_add(outcome.root_position_world, _transform_vector(r1, offset)), c1)

    def test_t11_actual_acceleration_is_separate_from_command(self):
        motion, source = self._spatial_fixture()
        acceleration, rate = (0.8, -0.2, -3.0), (-1.2, 0.4, 2.4)
        result = replace(_synthetic_step(motion, source, acceleration=acceleration, momentum_rate=rate),
                         commanded_linear_acceleration_world=(1.0, 5.0, 4.0),
                         commanded_angular_momentum_rate_world=(9.0, 3.0, 7.0))
        outcome = _convert(motion, source, result)
        self.assertEqual(outcome.actual_linear_acceleration_world, acceleration)
        self.assertEqual(outcome.actual_angular_momentum_rate_world, rate)

    def test_t12_rejects_inconsistent_force_torque_velocity_and_momentum(self):
        motion, source = self._spatial_fixture()
        result = _synthetic_step(motion, source, acceleration=(1.0, -2.0, 3.0), momentum_rate=(2.0, 1.0, -1.0))
        self.assertEqual(_convert(motion, source, result).predicted_com_velocity_world,
                         result.state_next.com_velocity_world)
        bad_cases = (
            ("force / mass", replace(result, actual_net_force_world=ZERO)),
            ("torque", replace(result, actual_net_torque_about_com_world=ZERO)),
            ("next CoM velocity", replace(result, state_next=replace(result.state_next, com_velocity_world=ZERO))),
            ("next angular momentum", replace(result, state_next=replace(result.state_next,
                                             angular_momentum_about_com_world=ZERO))),
        )
        for reason, case in bad_cases:
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                _convert(motion, source, case)

    def test_t13_admits_matching_exact_and_approximate_statuses(self):
        motion, source = self._spatial_fixture()
        for step, solver in ((ClosedLoopStepStatus.SUCCESS_EXACT, ContactSolverStatus.SOLVED),
                             (ClosedLoopStepStatus.SUCCESS_APPROXIMATE, ContactSolverStatus.APPROXIMATE)):
            with self.subTest(step=step):
                result = _synthetic_step(motion, source, step=step, solver=solver)
                self.assertIn("Synthetic", result.message)
                outcome = _convert(motion, source, result)
                self.assertIs(outcome.step_status, step)
                self.assertIs(outcome.solver_status, solver)
                self.assertIs(outcome.is_control_feasible, True)
                self.assertIs(outcome.is_target_satisfied, True)

    def test_t14_infeasible_hover_retains_actual_free_fall_step(self):
        # Standalone solver and integrator fixture without contact forces.
        result = self._actual_step(self.stationary, self.source, demand=ZERO)
        self.assertIs(result.step_status, ClosedLoopStepStatus.CONTROL_INFEASIBLE_PHYSICS_ADVANCED)
        self.assertIs(result.solver_status, ContactSolverStatus.INFEASIBLE)
        self.assertTrue(result.state_advanced)
        self.assertFalse(result.is_control_feasible)
        self.assertFalse(result.is_target_satisfied)
        outcome = _convert(self.stationary, self.source, result)
        self.assertIs(outcome.step_status, result.step_status)
        self.assertIs(outcome.solver_status, result.solver_status)
        self.assertFalse(outcome.is_control_feasible)
        self.assertFalse(outcome.is_target_satisfied)
        self.assert_vector_close(outcome.actual_linear_acceleration_world, GRAVITY)
        self.assertEqual(outcome.predicted_com_position_world, result.state_next.com_position_world)
        self.assertEqual(outcome.predicted_com_velocity_world, result.state_next.com_velocity_world)
        self.assertLess(outcome.predicted_com_position_world[2], self.source.com_position_world[2])

    def test_t15_rejects_nonadvancement_and_status_contradictions(self):
        motion, source = self._spatial_fixture()
        valid = _synthetic_step(motion, source)
        for status in (ClosedLoopStepStatus.REJECTED_INFEASIBLE, ClosedLoopStepStatus.REJECTED_APPROXIMATE,
                       ClosedLoopStepStatus.SOLVER_INVALID_INPUT, ClosedLoopStepStatus.SOLVER_NUMERICAL_FAILURE,
                       ClosedLoopStepStatus.INTEGRATION_FAILURE):
            with self.subTest(status=status), self.assertRaisesRegex(ValueError, status.value):
                _convert(motion, source, replace(valid, step_status=status))
        for flag in ("state_advanced", "is_physically_valid", "solver_is_physically_valid",
                     "is_contact_solution_physically_valid", "is_policy_admitted",
                     "is_control_feasible", "is_target_satisfied"):
            with self.subTest(flag=flag), self.assertRaisesRegex(ValueError, "step_status"):
                _convert(motion, source, replace(valid, **{flag: False}))
            with self.subTest(non_bool=flag), self.assertRaisesRegex(TypeError, flag):
                _convert(motion, source, replace(valid, **{flag: 1}))
        with self.assertRaisesRegex(ValueError, "solver_status=approximate"):
            _convert(motion, source, replace(valid, solver_status=ContactSolverStatus.APPROXIMATE))
        for field, value in (("step_status", "SUCCESS_EXACT"), ("solver_status", "solved")):
            with self.subTest(field=field), self.assertRaisesRegex(TypeError, field):
                _convert(motion, source, replace(valid, **{field: value}))

    def test_t16_same_source_identity_pose_and_frame_gate(self):
        motion, source = self._spatial_fixture()
        result = _synthetic_step(motion, source)
        wrong_q = _axis_rotation((1, 0, 0), 0.5)[0]
        cases = (
            (motion, replace(result, state_current=replace(source)), {}, ValueError),
            (motion, replace(result, frame_index=motion.pose.frame + 1), {}, ValueError),
            (motion, replace(result, frame_index=True), {}, TypeError),
            (replace(motion, pose=replace(motion.pose, frame=None)), result, {"target_frame": 3}, TypeError),
            (motion, result, {"target_frame": 2.0}, TypeError),
            (motion, result, {"target_frame": motion.pose.frame}, ValueError),
            (replace(motion, pose=replace(motion.pose, com_world=ZERO)), result, {}, ValueError),
            (replace(motion, velocity=replace(motion.velocity, com_linear_velocity=(2.0, 3.0, 4.0))),
             result, {}, ValueError),
            (replace(motion, pose=replace(motion.pose, root_orientation_quat=wrong_q)), result, {}, ValueError),
        )
        for index, (body, telemetry, kwargs, expected) in enumerate(cases):
            with self.subTest(case=index), self.assertRaises(expected):
                _convert(body, source, telemetry, **kwargs)
        future = motion.pose.frame + 25
        self.assertEqual(_convert(motion, source, result, target_frame=future).target_frame, future)

    def test_t17_explicit_step_is_independent_of_historical_dt(self):
        motion, source = self._spatial_fixture()
        motion = replace(motion, velocity=replace(motion.velocity, dt=0.37))
        for dt in (0.007, 0.02, 0.3):
            with self.subTest(dt=dt):
                result = _synthetic_step(motion, source, dt=dt, acceleration=(1.0, 0.0, -3.0))
                outcome = _convert(motion, source, result, dt=dt)
                self.assertEqual(outcome.dt, dt)
                self.assertEqual(outcome.target_time_sec, result.state_next.timestamp)
        result = _synthetic_step(motion, source)
        for dt in (0.0, -DT, 1e-9, math.nan, math.inf):
            with self.subTest(illegal_dt=dt), self.assertRaises(ValueError):
                _convert(motion, source, result, dt=dt, target_time_sec=source.timestamp + DT)
        with self.assertRaises(ValueError):
            _convert(motion, source, result, target_time_sec=source.timestamp + DT + 2e-9)
        with self.assertRaises(ValueError):
            _convert(motion, source, replace(result, timestamp=source.timestamp + 2e-9))
        with self.assertRaises(ValueError):
            _convert(motion, source, replace(result, state_next=replace(result.state_next, timestamp=source.timestamp)))

    def test_t18_rejects_raw_bad_numeric_values_and_mass_inertia_changes(self):
        motion, source = self._spatial_fixture()
        cases = (
            ("body", "root_position", (0.0, 1.0), ValueError),
            ("body", "root_position", (True, 0.0, 0.0), TypeError),
            ("body", "root_position", ("1", 0.0, 0.0), TypeError),
            ("body", "com_world", (0.0, math.nan, 0.0), ValueError),
            ("body", "root_position", (10**400, 0.0, 0.0), ValueError),
            ("source", "mass", -1.0, ValueError),
            ("source", "mass", math.inf, ValueError),
            ("source", "orientation_quat_world", (0.0, 0.0, 0.0, 0.0), ValueError),
            ("next", "orientation_quat_world", (2.0, 0.0, 0.0, 0.0), ValueError),
            ("next", "com_position_world", (0.0, math.inf, 0.0), ValueError),
            ("next", "mass", source.mass + 1.0, ValueError),
            ("next", "inertia_tensor_body", InertiaTensor3x3(4.0, 5.0, 6.0), ValueError),
            ("next", "inertia_tensor_body", None, TypeError),
            ("telemetry", "actual_net_force_world", (0.0, 0.0, math.nan), ValueError),
            ("telemetry", "actual_net_torque_about_com_world", (True, 0.0, 0.0), TypeError),
        )
        for owner, field, value, error in cases:
            with self.subTest(owner=owner, field=field, value=value):
                raw_motion = replace(motion, pose=replace(motion.pose))
                raw_source = replace(source)
                result = _synthetic_step(raw_motion, raw_source)
                obj = {"body": raw_motion.pose, "source": raw_source, "next": result.state_next,
                       "telemetry": result}[owner]
                object.__setattr__(obj, field, value)
                self.assertIs(getattr(obj, field), value)
                with self.assertRaises(error):
                    _convert(raw_motion, raw_source, result)

    def test_t19_real_arm_motion_preserves_equivalent_prediction_boundary(self):
        self.assertEqual(self.moving_bones, 19)
        self.assertTrue(self.moving_wbc.success)
        self.assertFalse(self.moving_wbc.has_rom_violation)
        self.assertTrue(self.moving_wbc.end_effectors["hand_L"].enabled)
        before = deepcopy((self.moving, self.moving_contacts, self.motion_goals))
        result = self._actual_step(self.moving, self.moving_source)
        self.assertGreater(math.hypot(*self.moving_source.angular_momentum_about_com_world), 1e-8)
        self.assertGreater(math.dist(self.moving_source.angular_velocity_world, self.moving.velocity.root_angular_velocity), 1e-8)
        outcome = _convert(self.moving, self.moving_source, result)
        self.assertEqual(outcome.predicted_angular_momentum_about_com_world,
                         result.state_next.angular_momentum_about_com_world)
        self.assertEqual(outcome.predicted_com_velocity_world, result.state_next.com_velocity_world)
        self.assert_same_rotation(outcome.root_orientation_quat_world, result.state_next.orientation_quat_world)
        self.assertFalse(any("root" in field.name and "velocity" in field.name for field in fields(outcome)))
        self.assertEqual((self.moving, self.moving_contacts, self.motion_goals), before)

    def test_t20_immutable_repeatable_and_no_scene_side_effects(self):
        result = self._actual_step(self.moving, self.moving_source)
        before_inputs = deepcopy((self.moving, self.moving_source, self.live_contacts))
        before_result = repr(result)
        before_scene = _scene_values()
        self.assertTrue(any(curve[2] for _, curves in before_scene[-1] for curve in curves))
        forbidden = AssertionError("The converter attempted to access the production scene or recompute a step")
        with (
            patch.object(kinematic_bridge, "bpy", None),
            patch.object(kinematic_bridge, "convert_body_motion_to_dynamics_state", side_effect=forbidden),
            patch.object(kinematic_bridge, "compute_whole_body_inertia", side_effect=forbidden),
            patch.object(body_kinematics, "sample_body_pose_snapshot", side_effect=forbidden),
            patch.object(body_kinematics.BodyKinematicsTracker, "sample_and_update", side_effect=forbidden),
            patch.object(closed_loop_dynamics, "step_closed_loop_dynamics", side_effect=forbidden),
            patch.object(forward_dynamics, "integrate_forward_dynamics_single_step", side_effect=forbidden),
            patch.object(contact_force_solver, "solve_contact_forces", side_effect=forbidden),
            patch.object(WholeBodyController, "execute_frame", side_effect=forbidden),
            patch.object(KinematicBridgeExecutor, "execute_frame", side_effect=forbidden),
            patch.object(DynamicsEnvironmentQuery, "query_ground_support_at", side_effect=forbidden),
            patch.object(DynamicsEnvironmentQuery, "query_spatial_surface", side_effect=forbidden),
            patch.object(DynamicsEnvironmentQuery, "query_surface_at_point", side_effect=forbidden),
        ):
            outcomes = [_convert(self.moving, self.moving_source, result) for _ in range(100)]
        first = outcomes[0]
        self.assertTrue(all(outcome == first for outcome in outcomes))
        self.assertTrue(first.__dataclass_params__.frozen)
        vectors = tuple(getattr(first, field.name) for field in fields(first) if field.name.endswith("_world"))
        self.assertEqual(len(vectors), 7)
        self.assertTrue(all(type(vector) is tuple for vector in vectors))
        with self.assertRaises(FrozenInstanceError):
            first.target_frame = first.target_frame + 1
        self.assertEqual((self.moving, self.moving_source, self.live_contacts), before_inputs)
        self.assertEqual(repr(result), before_result)
        self.assertIs(self.active_bridge.last_multi_contact, self.live_contacts)
        self.assertEqual(_scene_values(), before_scene)
        self.assertEqual(_sha256_file(PLAYGROUND_BLEND), self.source_hash)


if __name__ == "__main__":
    argv = [sys.argv[0]]
    if "--" in sys.argv:
        argv.extend(sys.argv[sys.argv.index("--") + 1:])
    unittest.main(argv=argv, verbosity=2)
