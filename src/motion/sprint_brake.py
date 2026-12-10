"""Active braking and sudden stop (`SprintBrakeAction`) in the unified motion framework (Task 6D).

Sequence: steady sprint handoff -> active deceleration reaction -> continuous braking steps
-> final settling -> stationary standing.

Design:
- Fully integrated with the Task 6A unified motion framework (`MotionState`, `MotionAction`, `MotionPlanner`),
  reusing the kinematic Bridge, two-bone leg IK, and Task 6B swing trajectory.
- Seamlessly inherits terminal momentum from Task 6C (`SprintStartAction`):
  root position, forward velocity (2.0 m/s), torso lean, pelvis cushion, and foot contacts.
- Root kinematics:
  Cos-tapered monotonic deceleration profile v(x) = (v0 / 2) * (1 + cos(pi * x)), x in [0, 1].
  Zero initial jerk, strictly monotonic speed decline, exact zero final velocity and zero acceleration.
  Total braking displacement D_brake = (v0 * T_brake) / (2 * fps).
- Adaptive braking footwork:
  - Step 0 (Continuation): Right foot holds locked world position from handoff while Left foot completes swing.
  - Step 1 (Primary Brake Plant): Left foot plants ahead at y_l1 = sy + (4/9)*D_brake; absorbs primary inertia.
  - Step 2 (Secondary Brake Plant): Right foot swings and plants at y_r1 = sy + (7/9)*D_brake.
  - Step 3 (Final Settle Step): Left foot swings and plants symmetrically at y_l2 = sy + D_brake.
  - Step 4 (Closing Step): Right foot closes up to y_r2 = sy + D_brake.
  - Dual-stance hold: Both feet firmly planted at y_final with zero drift and zero jitter.
- Biomechanical braking posture:
  - Deep knee cushioning (pelvis drops to -0.115 m) during peak deceleration, then recovers to neutral rest (-0.01 m).
  - Torso smoothly pitches from forward sprint lean (+15.09°) back to slight backward lean (-6.0°) to counter
    forward momentum, then gently recovers to upright (0.0°).
  - Contralateral arm swing damps down with velocity, settling into relaxed standing posture.
"""

import math
from typing import Any, Dict, List, Optional, Tuple

import bpy
from mathutils import Vector

from src.config import PipelineConfig
from src.motion.framework import (
    ActionExecutionResult,
    ContactPointState,
    MotionAction,
    MotionMode,
    MotionPlanner,
    MotionRuntimeContext,
    MotionState,
    build_upper_limb_feedback_metadata,
    forward_unit_vector_from_yaw,
)
from src.motion.kinematic_bridge import (
    KinematicPlannedPose,
    PlannedFootTarget,
    PlannedHandTarget,
)
from src.motion.run_cycle import compute_run_swing_point
from src.rig.ik import ANKLE_REST_Z, HIP_X_OFFSET, IK_TARGET_NAMES


def _smoothstep01(x: float) -> float:
    t = max(0.0, min(1.0, x))
    return 0.5 * (1.0 - math.cos(math.pi * t))


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def evaluate_brake_root_kinematics(
    step_idx: int,
    v0: float,
    t_brake: int,
    fps: float,
) -> Tuple[float, float, float]:
    """Return `(root_disp_m, speed_mps, accel_mps2)` at discrete frame index `step_idx`.

    - `step_idx = 0` corresponds to the handoff instant (v = v0, disp = 0).
    - `step_idx = 1` corresponds to the first timeline frame of the action (frame 115).
    - `step_idx >= t_brake` yields exactly zero velocity and zero acceleration.
    """
    if step_idx <= 0:
        return 0.0, v0, 0.0
    if step_idx <= t_brake:
        x = step_idx / float(t_brake)
        speed = 0.5 * v0 * (1.0 + math.cos(math.pi * x))
        accel = -0.5 * v0 * (math.pi / (t_brake / fps)) * math.sin(math.pi * x)
        disp = (0.5 * v0 / fps) * (step_idx + (t_brake / math.pi) * math.sin(math.pi * x))
    else:
        speed = 0.0
        accel = 0.0
        disp = (0.5 * v0 / fps) * t_brake
    return disp, speed, accel


class SprintBrakeAction(MotionAction):
    """Active braking and sudden stop action following a high-speed sprint.

    Decelerates root from sprint speed (2.0 m/s) to 0.0 m/s via parametric braking steps,
    settling the character into a stable bilateral standing pose.
    """

    @property
    def name(self) -> str:
        return "sprint_brake"

    def can_start_from(self, state: MotionState) -> bool:
        return state.mode == MotionMode.SPRINT and state.velocity[1] > 0.5

    def estimate_duration_frames(self, initial_state: MotionState, config: PipelineConfig) -> int:
        _ = initial_state
        return config.sprint_brake_total_frames

    def execute(self, initial_state: MotionState, context: MotionRuntimeContext) -> ActionExecutionResult:
        if not self.can_start_from(initial_state):
            raise ValueError(
                f"SprintBrakeAction requires SPRINT mode with forward velocity > 0.5 m/s, "
                f"got mode={initial_state.mode}, velocity={initial_state.velocity}"
            )

        from src.motion.run_cycle import _invert_run_swing_y

        config = context.config

        # [UPDATED 2026-12-02T21:29:52+08:00]
        # TASK: 全身统一架构收敛 / 4-1
        # FUNCTION: SprintBrakeAction.execute
        # PURPOSE: Use the executor supplied by the runtime context.
        # REASON: Keep executor creation with the planner.
        execute_frame = context.bridge_executor.execute_frame

        env = context.environment
        fps = float(config.fps)

        t_brake = config.sprint_brake_frames
        t_total = config.sprint_brake_total_frames
        v0 = initial_state.velocity[1]

        start_frame = initial_state.frame
        sx, sy, _ = initial_state.position
        yaw = initial_state.yaw_deg
        fx, fy, _ = forward_unit_vector_from_yaw(yaw)
        x_of = {"L": sx - HIP_X_OFFSET, "R": sx + HIP_X_OFFSET}

        total_disp = (0.5 * v0 / fps) * t_brake
        final_y = sy + total_disp

        initial_right = initial_state.contacts.get("foot_R")
        initial_left = initial_state.contacts.get("foot_L")
        right_support = initial_right is not None and initial_right.lifecycle == "established"
        right_anchor = initial_right.contact_world_xyz if right_support else None
        init_r_pos = right_anchor if right_support else (
            initial_right.current_world_xyz if initial_right is not None else None
        )
        init_l_pos = initial_left.current_world_xyz if initial_left is not None else None
        if init_r_pos is None or init_l_pos is None:
            raise ValueError("Sprint brake requires a committed right support anchor or a measured right foot, and a measured left foot")

        y_r0 = init_r_pos[1]
        y_l1 = sy + (4.0 / 9.0) * total_disp
        y_r1 = sy + (7.0 / 9.0) * total_disp
        y_l2 = final_y
        y_r2 = final_y

        clamp_events: List[dict] = []
        unreachable: List[dict] = []
        states: List[MotionState] = []
        records: List[dict] = []

        # [UPDATED 2026-12-10T16:11:05+08:00]
        # TASK: FB-F03-6
        # FUNCTION: SprintBrakeAction.execute reference scheduling
        # PURPOSE: Separate physical frames, braking steps, swing references and posture recovery requests.
        # REASON: Braking step 0 is the handoff; the first physical request must use step 1.
        experimental_budget_frames = t_total
        next_brake_step = 1
        next_gait_tau = 0
        next_posture_tau = 0
        confirmed_support_stage = None
        last_valid_brake_observation = None
        last_valid_swing_observation = None
        last_valid_posture_observation = None
        double_support = {"foot_L", "foot_R"}
        for frame_offset in range(experimental_budget_frames):
            frame = start_frame + frame_offset
            tau = next_gait_tau
            posture_tau = next_posture_tau
            step_idx = next_brake_step
            disp, speed, accel = evaluate_brake_root_kinematics(step_idx, v0, t_brake, fps)
            root_y = sy + disp
            root_world = (sx, root_y, env.ground_height_at(sx, root_y))

            x_total = min(1.0, posture_tau / float(t_total))
            posture_recovery_progress = 0.0
            if posture_tau <= 14:
                crouch = _lerp(-0.08038, -0.115, _smoothstep01(posture_tau / 14.0))
                torso_pitch = _lerp(15.091, -6.0, _smoothstep01(posture_tau / 14.0))
            else:
                posture_recovery_progress = _smoothstep01((posture_tau - 14.0) / (t_total - 14.0))
                crouch = _lerp(-0.115, -0.010, posture_recovery_progress)
                if posture_tau <= t_brake:
                    torso_pitch = _lerp(-6.0, 0.0, _smoothstep01((posture_tau - 14.0) / (t_brake - 14.0)))
                else:
                    torso_pitch = 0.0

            speed_factor = max(0.0, speed / v0) if v0 > 1e-4 else 0.0

            pelvis_dz = crouch
            pelvis_loc = (0.0, pelvis_dz, 0.0)
            pelvis_rx = -0.3 * torso_pitch
            spine_rx = -0.7 * torso_pitch
            neck_rot = (0.5 * torso_pitch, 0.0, 0.0)
            head_rot = (0.5 * torso_pitch, 0.0, 0.0)

            arm_swing = 18.0 * speed_factor * math.cos(math.pi * posture_tau / 10.0)
            arm_l = arm_swing
            arm_r = -arm_swing
            elbow = _lerp(config.run_elbow_base_deg, 10.0, _smoothstep01(x_total))

            fk_rotations = {
                "upper_arm.L": (arm_l, 0.0, -5.0),
                "forearm.L": (elbow, 0.0, 0.0),
                "upper_arm.R": (arm_r, 0.0, 5.0),
                "forearm.R": (elbow, 0.0, 0.0),
            }

            # [UPDATED 2026-12-10T16:11:05+08:00]
            # TASK: FB-F03-6
            # FUNCTION: SprintBrakeAction.execute swing intervals
            # PURPOSE: Share each authored swing endpoint and time interval with feedback inversion.
            # REASON: The continuation swing begins before the handoff; later swings start at their authored frame.
            if tau < 3:
                requested_support_stage, swing_side = 0, "L"
                swing_origin, swing_end = -8, 3
                swing_start_y, swing_end_y = init_l_pos[1] - 0.77, y_l1
                zg_r = env.ground_height_at(x_of["R"], y_r0)
                foot_tgt_r = PlannedFootTarget(
                    world_xyz=(x_of["R"], y_r0, zg_r + ANKLE_REST_Z),
                    is_locked=True,
                    rotation_deg=(0.0, 0.0, yaw),
                    contact_intent=True,
                    contact_anchor_world_xyz=right_anchor,
                    contact_anchor_reference_world_xyz=(x_of["R"], y_r0, zg_r),
                )
                s_l = (tau - swing_origin) / float(swing_end - swing_origin)
                y_l, lift_l = compute_run_swing_point(swing_start_y, swing_end_y, s_l, 0.10)
                pitch_l = -12.0 * math.sin(math.pi * max(0.0, min(1.0, s_l)))
                zg_l = env.ground_height_at(x_of["L"], y_l)
                foot_tgt_l = PlannedFootTarget(
                    world_xyz=(x_of["L"], y_l, zg_l + ANKLE_REST_Z + lift_l),
                    is_locked=False,
                    rotation_deg=(pitch_l, 0.0, yaw),
                    contact_intent=False,
                )
                ph_r, ph_l = "stance", "swing"
            elif tau < 12:
                requested_support_stage, swing_side = 1, "R"
                swing_origin, swing_end = 3, 12
                swing_start_y, swing_end_y = y_r0, y_r1
                zg_l = env.ground_height_at(x_of["L"], y_l1)
                foot_tgt_l = PlannedFootTarget(
                    world_xyz=(x_of["L"], y_l1, zg_l + ANKLE_REST_Z),
                    is_locked=True,
                    rotation_deg=(0.0, 0.0, yaw),
                    contact_intent=True,
                    contact_anchor_reference_world_xyz=(x_of['L'], y_l1, zg_l),
                )
                s_r = (tau - swing_origin) / float(swing_end - swing_origin)
                y_r, lift_r = compute_run_swing_point(swing_start_y, swing_end_y, s_r, 0.08)
                pitch_r = -12.0 * math.sin(math.pi * max(0.0, min(1.0, s_r)))
                zg_r = env.ground_height_at(x_of["R"], y_r)
                foot_tgt_r = PlannedFootTarget(
                    world_xyz=(x_of["R"], y_r, zg_r + ANKLE_REST_Z + lift_r),
                    is_locked=False,
                    rotation_deg=(pitch_r, 0.0, yaw),
                    contact_intent=False,
                )
                ph_l, ph_r = "stance", "swing"
            elif tau < 24:
                requested_support_stage, swing_side = 2, "L"
                swing_origin, swing_end = 12, 24
                swing_start_y, swing_end_y = y_l1, y_l2
                zg_r = env.ground_height_at(x_of["R"], y_r1)
                foot_tgt_r = PlannedFootTarget(
                    world_xyz=(x_of["R"], y_r1, zg_r + ANKLE_REST_Z),
                    is_locked=True,
                    rotation_deg=(0.0, 0.0, yaw),
                    contact_intent=True,
                    contact_anchor_reference_world_xyz=(x_of['R'], y_r1, zg_r),
                )
                s_l = (tau - swing_origin) / float(swing_end - swing_origin)
                y_l, lift_l = compute_run_swing_point(swing_start_y, swing_end_y, s_l, 0.06)
                pitch_l = -12.0 * math.sin(math.pi * max(0.0, min(1.0, s_l)))
                zg_l = env.ground_height_at(x_of["L"], y_l)
                foot_tgt_l = PlannedFootTarget(
                    world_xyz=(x_of["L"], y_l, zg_l + ANKLE_REST_Z + lift_l),
                    is_locked=False,
                    rotation_deg=(pitch_l, 0.0, yaw),
                    contact_intent=False,
                )
                ph_r, ph_l = "stance", "swing"
            elif tau < 34:
                requested_support_stage, swing_side = 3, "R"
                swing_origin, swing_end = 24, 34
                swing_start_y, swing_end_y = y_r1, y_r2
                zg_l = env.ground_height_at(x_of["L"], y_l2)
                foot_tgt_l = PlannedFootTarget(
                    world_xyz=(x_of["L"], y_l2, zg_l + ANKLE_REST_Z),
                    is_locked=True,
                    rotation_deg=(0.0, 0.0, yaw),
                    contact_intent=True,
                    contact_anchor_reference_world_xyz=(x_of['L'], y_l2, zg_l),
                )
                s_r = (tau - swing_origin) / float(swing_end - swing_origin)
                y_r, lift_r = compute_run_swing_point(swing_start_y, swing_end_y, s_r, 0.04)
                pitch_r = -12.0 * math.sin(math.pi * max(0.0, min(1.0, s_r)))
                zg_r = env.ground_height_at(x_of["R"], y_r)
                foot_tgt_r = PlannedFootTarget(
                    world_xyz=(x_of["R"], y_r, zg_r + ANKLE_REST_Z + lift_r),
                    is_locked=False,
                    rotation_deg=(pitch_r, 0.0, yaw),
                    contact_intent=False,
                )
                ph_l, ph_r = "stance", "swing"
            else:
                requested_support_stage, swing_side = 4, None
                zg_r = env.ground_height_at(x_of["R"], y_r2)
                zg_l = env.ground_height_at(x_of["L"], y_l2)
                foot_tgt_r = PlannedFootTarget(
                    world_xyz=(x_of["R"], y_r2, zg_r + ANKLE_REST_Z),
                    is_locked=True,
                    rotation_deg=(0.0, 0.0, yaw),
                    contact_intent=True,
                    contact_anchor_reference_world_xyz=(x_of['R'], y_r2, zg_r),
                )
                foot_tgt_l = PlannedFootTarget(
                    world_xyz=(x_of["L"], y_l2, zg_l + ANKLE_REST_Z),
                    is_locked=True,
                    rotation_deg=(0.0, 0.0, yaw),
                    contact_intent=True,
                    contact_anchor_reference_world_xyz=(x_of['L'], y_l2, zg_l),
                )
                ph_l = ph_r = "stance"

            stage = "brake" if step_idx <= t_brake else "stop"
            mode = MotionMode.DECELERATE if stage == "brake" else MotionMode.STOP
            gait_phase = ((tau / float(t_brake)) % 1.0) if tau < t_brake else 0.0

            planned_pose = KinematicPlannedPose(
                frame=frame,
                time_seconds=(frame - 1) / fps,
                root_position=root_world,
                root_yaw_deg=yaw,
                speed_mps=speed,
                accel_mps2=accel,
                motion_mode=mode,
                dt=1.0 / fps,
                pelvis_location=pelvis_loc,
                pelvis_rotation_deg=(pelvis_rx, 0.0, 0.0),
                spine_rotation_deg=(spine_rx, 0.0, 0.0),
                neck_rotation_deg=neck_rot,
                head_rotation_deg=head_rot,
                foot_L=foot_tgt_l,
                foot_R=foot_tgt_r,
                hand_L=PlannedHandTarget(world_xyz=None, enabled=False, contact_intent=False),
                hand_R=PlannedHandTarget(world_xyz=None, enabled=False, contact_intent=False),
                fk_joint_rotations_deg=fk_rotations,
                active_step_index=0,
                gait_phase=gait_phase,
                is_flight=False,
            )

            planned_pose, upper_diag = context.compose_planned_pose(planned_pose)
            bridge_res = execute_frame(planned_pose, keyframe=True, dt=1.0 / fps)

            # [INTRODUCED 2026-11-27T20:57:10+08:00]
            # FUNCTION: SprintBrakeAction.execute.bridge_failure_gate
            # PURPOSE: Immediately reject failed Bridge frames or missing MotionState across both central upper-limb and historical execution paths so no action continues past a failed frame.
            # REASON: TASK 12-B BUG-03
            if not bridge_res.success:
                unmet_desc = "; ".join(
                    f"{uc.target_name} ({uc.category}): {uc.description} (err={uc.error_amount:.4f})"
                    for uc in bridge_res.unmet_constraints
                ) if bridge_res.unmet_constraints else "unspecified constraint failure"
                raise RuntimeError(
                    f"SprintBrakeAction failed at Frame {frame}: "
                    f"KinematicBridge execution failed (unmet={len(bridge_res.unmet_constraints)}): {unmet_desc}"
                )
            if bridge_res.motion_state is None:
                raise RuntimeError(
                    f"SprintBrakeAction failed at Frame {frame}: KinematicBridge returned motion_state=None"
                )

            has_central_upper = upper_diag["L"]["is_independent"] or upper_diag["R"]["is_independent"]
            eff_l = bridge_res.wbc_result.end_effectors.get("foot_L")
            eff_r = bridge_res.wbc_result.end_effectors.get("foot_R")
            eff_hand_l = bridge_res.wbc_result.end_effectors.get("hand_L")
            eff_hand_r = bridge_res.wbc_result.end_effectors.get("hand_R")

            if eff_l and (not eff_l.is_reachable or not eff_l.strictly_in_reach):
                unreachable.append({
                    "frame": frame,
                    "side": "L",
                    "phase": ph_l,
                    "dist": round(eff_l.reach_distance_m, 5),
                })
            if eff_r and (not eff_r.is_reachable or not eff_r.strictly_in_reach):
                unreachable.append({
                    "frame": frame,
                    "side": "R",
                    "phase": ph_r,
                    "dist": round(eff_r.reach_distance_m, 5),
                })

            if has_central_upper:
                if eff_hand_l and eff_hand_l.enabled and (not eff_hand_l.is_reachable or not eff_hand_l.strictly_in_reach):
                    unreachable.append({
                        "frame": frame,
                        "side": "L",
                        "phase": "hand_ik",
                        "dist": round(eff_hand_l.reach_distance_m, 5),
                    })
                if eff_hand_r and eff_hand_r.enabled and (not eff_hand_r.is_reachable or not eff_hand_r.strictly_in_reach):
                    unreachable.append({
                        "frame": frame,
                        "side": "R",
                        "phase": "hand_ik",
                        "dist": round(eff_hand_r.reach_distance_m, 5),
                    })

            raw_l = {
                "target_world": eff_l.requested_world_xyz if eff_l is not None else None,
                "actual_world": eff_l.actual_world_xyz if eff_l is not None else None,
                "is_reachable": eff_l.is_reachable if eff_l is not None else None,
                "strictly_in_reach": eff_l.strictly_in_reach if eff_l is not None else None,
                "hip_to_target_dist": eff_l.requested_reach_distance_m if eff_l is not None else None,
                "position_error_m": eff_l.position_error_m if eff_l is not None else None,
            }
            raw_r = {
                "target_world": eff_r.requested_world_xyz if eff_r is not None else None,
                "actual_world": eff_r.actual_world_xyz if eff_r is not None else None,
                "is_reachable": eff_r.is_reachable if eff_r is not None else None,
                "strictly_in_reach": eff_r.strictly_in_reach if eff_r is not None else None,
                "hip_to_target_dist": eff_r.requested_reach_distance_m if eff_r is not None else None,
                "position_error_m": eff_r.position_error_m if eff_r is not None else None,
            }

            # [INTRODUCED 2026-12-10T16:11:05+08:00]
            # TASK: FB-F03-6
            # FUNCTION: SprintBrakeAction.execute committed support and swing feedback
            # PURPOSE: Confirm ordered support requests and invert only the corresponding swing interval.
            # REASON: Effective contacts and ankle measurements come from the successful physical frame.
            ms = bridge_res.motion_state
            body = bridge_res.body_motion_state
            contacts = bridge_res.multi_contact
            actual_support = set(contacts.effective_contacts) if contacts is not None else None
            requested_support = {
                limb for limb, target in (("foot_L", foot_tgt_l), ("foot_R", foot_tgt_r))
                if target.is_locked
            }
            expected_stage = 0 if confirmed_support_stage is None else confirmed_support_stage + 1
            if requested_support_stage == expected_stage and actual_support == requested_support:
                confirmed_support_stage = requested_support_stage
            support_confirmed = (
                requested_support_stage == confirmed_support_stage and actual_support == requested_support
            )

            observed_swing_y = None
            observed_swing_ratio = None
            observed_swing_phase = None
            observed_gait_tau = None
            swing_observation_status = "support_unconfirmed"
            gait_request_source = "pending_support_confirmation"
            if support_confirmed:
                swing_observation_status = "no_swing" if swing_side is None else "missing_ankle_measurement"
                phase_end = t_total - 1 if swing_side is None else swing_end
                if swing_side is not None:
                    swing_limb = f"foot_{swing_side}"
                    effector = eff_l if swing_side == "L" else eff_r
                    ankle = effector.actual_world_xyz if effector is not None else None
                    if ankle is None and body is not None:
                        ankle = body.pose.end_effectors.get(swing_limb)
                    if ankle is not None and len(ankle) == 3:
                        observed_swing_y = ankle[1]
                        observed_swing_phase, observed_swing_ratio = _invert_run_swing_y(
                            observed_swing_y, swing_start_y, swing_end_y
                        )
                        swing_observation_status = "invalid_swing_observation"
                        if observed_swing_phase is not None:
                            observed_gait_tau = swing_origin + observed_swing_phase * (swing_end - swing_origin)
                            swing_observation_status = "observed"
                            last_valid_swing_observation = {
                                "frame": frame,
                                "support_stage": confirmed_support_stage,
                                "swing_limb": swing_limb,
                                "swing_y": observed_swing_y,
                                "swing_ratio": observed_swing_ratio,
                                "swing_phase": observed_swing_phase,
                                "reference_frame": observed_gait_tau,
                            }
                if observed_gait_tau is None:
                    next_gait_tau = min(t_total - 1, phase_end, tau + 1)
                    gait_request_source = "reference_only"
                else:
                    observed_sample = max(0, swing_origin, round(observed_gait_tau))
                    next_gait_tau = min(t_total - 1, phase_end, observed_sample + 1)
                    gait_request_source = "observed_phase"

            # [INTRODUCED 2026-12-10T16:11:05+08:00]
            # TASK: FB-F03-6
            # FUNCTION: SprintBrakeAction.execute speed and posture feedback
            # PURPOSE: Recover the brake step from signed actual velocity and retain measured posture separately.
            # REASON: The inverse applies during braking; neither zero reference speed nor pose evidence certifies settling.
            actual_forward_speed = fx * ms.velocity[0] + fy * ms.velocity[1]
            observed_speed_ratio = None
            observed_brake_phase = None
            observed_brake_step = None
            brake_observation_status = "outside_braking_reference"
            if step_idx <= t_brake:
                brake_observation_status = "invalid_speed_observation"
                if math.isfinite(v0) and v0 > 0.0:
                    ratio = actual_forward_speed / v0
                    if math.isfinite(ratio):
                        observed_speed_ratio = ratio
                        projection = min(1.0, max(0.0, ratio))
                        observed_brake_phase = math.acos(2.0 * projection - 1.0) / math.pi
                        observed_brake_step = observed_brake_phase * t_brake
                        brake_observation_status = "observed"
                        last_valid_brake_observation = {
                            "frame": frame,
                            "forward_speed_mps": actual_forward_speed,
                            "speed_ratio": ratio,
                            "brake_phase": observed_brake_phase,
                            "brake_step": observed_brake_step,
                        }

            posture_observation = None
            if body is not None:
                posture_observation = {
                    "frame": frame,
                    "root_orientation_deg": ms.orientation_deg,
                    "pelvis_position": body.pose.pelvis_position,
                    "pelvis_orientation_quat": body.pose.pelvis_orientation_quat,
                    "spine_rotation_rad": body.pose.joint_rotations_rad.get("spine"),
                }
                last_valid_posture_observation = posture_observation

            brake_request_source = "pending_support_confirmation"
            if support_confirmed:
                next_posture_tau = min(t_total - 1, posture_tau + 1)
                if observed_brake_step is None:
                    next_brake_step = min(t_total, step_idx + 1)
                    brake_request_source = "reference_only"
                else:
                    # The observation is already in step_idx coordinates (tau + 1).
                    next_brake_step = min(t_total, t_brake + 1, round(observed_brake_step) + 1)
                    brake_request_source = "observed_braking"

            upper_fb = build_upper_limb_feedback_metadata(
                bridge_res, upper_diag, hist_arm_l_rx=arm_l, hist_arm_r_rx=arm_r
            )
            ms_params = dict(ms.params)
            ms_params.update({
                "tau": tau,
                "stage": stage,
                "speed": round(speed, 5),
                "pelvis_dz": round(pelvis_dz, 5),
                "torso_pitch_deg": round(torso_pitch, 3),
                "arm_l_rx": upper_fb["arm_l_rx_effective"],
                "arm_r_rx": upper_fb["arm_r_rx_effective"],
                "upper_limb_source_L": upper_fb["upper_limb_source_L"],
                "upper_limb_source_R": upper_fb["upper_limb_source_R"],
                "planned_upper_limb": upper_fb["planned_upper_limb"],
                "historical_arm_swing_ref_deg": upper_fb["historical_arm_swing_ref_deg"],
                "actual_upper_limb": upper_fb["actual_upper_limb"],
            })
            ms = ms.clone_with(params=ms_params)
            states.append(ms)

            records.append({
                "frame": frame,
                "tau": tau,
                "stage": stage,
                "mode": mode.value,
                "requested_support_stage": requested_support_stage,
                "requested_support": tuple(sorted(requested_support)),
                "confirmed_support_stage": confirmed_support_stage,
                "actual_support": tuple(sorted(actual_support)) if actual_support is not None else None,
                "brake_reference_step": step_idx,
                "actual_forward_speed_mps": actual_forward_speed,
                "observed_speed_ratio": observed_speed_ratio,
                "observed_brake_phase": observed_brake_phase,
                "observed_brake_step": observed_brake_step,
                "brake_observation_status": brake_observation_status,
                "last_valid_brake_observation": last_valid_brake_observation,
                "next_brake_request_step": next_brake_step,
                "next_brake_request_source": brake_request_source,
                "observed_swing_y": observed_swing_y,
                "observed_swing_ratio": observed_swing_ratio,
                "observed_swing_phase": observed_swing_phase,
                "observed_gait_reference_frame": observed_gait_tau,
                "swing_observation_status": swing_observation_status,
                "last_valid_swing_observation": last_valid_swing_observation,
                "next_gait_request_frame": next_gait_tau,
                "next_gait_request_source": gait_request_source,
                "posture_reference_frame": posture_tau,
                "posture_recovery_reference_progress": posture_recovery_progress,
                "posture_observation": posture_observation,
                "last_valid_posture_observation": last_valid_posture_observation,
                "next_posture_request_frame": next_posture_tau,
                "root_y": round(root_y, 5),
                "speed_mps": round(speed, 5),
                "accel_mps2": round(accel, 5),
                "pelvis_dz": round(pelvis_dz, 5),
                "torso_pitch_deg": round(torso_pitch, 3),
                "arm_l_rx": upper_fb["arm_l_rx_effective"],
                "arm_r_rx": upper_fb["arm_r_rx_effective"],
                "upper_limb_source_L": upper_fb["upper_limb_source_L"],
                "upper_limb_source_R": upper_fb["upper_limb_source_R"],
                "planned_upper_limb": upper_fb["planned_upper_limb"],
                "historical_arm_swing_ref_deg": upper_fb["historical_arm_swing_ref_deg"],
                "actual_upper_limb": upper_fb["actual_upper_limb"],
                "phase_l": ph_l,
                "phase_r": ph_r,
                "state_l": raw_l,
                "state_r": raw_r,
            })
            # [INTRODUCED 2026-11-28T21:59:56+08:00]
            # TASK: 7C-4
            # FUNCTION: SprintBrakeAction.execute().actual_root_record
            # PURPOSE: Record measured Root position, speed and acceleration from the successful Bridge MotionState.
            # REASON: Keep planned commands, predicted Root and measured motion separate in existing frame records.
            if getattr(bridge_res, "dynamics_feedback_state", None) is not None:
                predicted = bridge_res.dynamics_motion_target
                records[-1].update({
                    "root_x": round(ms.position[0], 5),
                    "root_y": round(ms.position[1], 5),
                    "root_z": round(ms.position[2], 5),
                    "speed_mps": round(ms.horizontal_speed_mps, 5),
                    "accel_mps2": round(ms.local_acceleration()[1], 5),
                    "root_velocity_world": ms.velocity,
                    "root_acceleration_world": ms.acceleration,
                    "planned_root_position_world": planned_pose.root_position,
                    "planned_root_y": round(planned_pose.root_position[1], 5),
                    "planned_speed_mps": round(planned_pose.speed_mps, 5),
                    "planned_accel_mps2": round(planned_pose.accel_mps2, 5),
                    "predicted_root_position_world": (
                        predicted.root_position_world if predicted is not None else None
                    ),
                })

        if clamp_events:
            raise RuntimeError(f"IK target was clamped {len(clamp_events)} times during braking: {clamp_events[:5]}")
        if unreachable:
            raise RuntimeError(f"{len(unreachable)} IK reach violations during SprintBrakeAction: {unreachable[:5]}")

        # [UPDATED 2026-12-10T16:11:05+08:00]
        # TASK: FB-F03-6
        # FUNCTION: SprintBrakeAction.execute completion
        # PURPOSE: Keep measured endpoint and recovery evidence separate from temporary resource exhaustion.
        # REASON: A measured endpoint and effective bilateral support do not establish dynamic stability.
        final_state = states[-1]
        return ActionExecutionResult(
            action_name=self.name,
            initial_state=initial_state,
            final_state=final_state,
            states=states,
            frame_records=records,
            unreachable_count=0,
            metrics={
                "total_frames": len(states),
                "execution_budget_frames": experimental_budget_frames,
                "experimental_budget_exhausted": len(states) == experimental_budget_frames,
                "action_completed": False,
                "confirmed_support_stage": confirmed_support_stage,
                "final_effective_double_support": actual_support == double_support,
                "stop_target_y": final_y,
                "actual_stop_offset_y": final_state.position[1] - final_y,
                "final_actual_forward_speed_mps": actual_forward_speed,
                "final_actual_velocity_world": final_state.velocity,
                "final_posture_observation": posture_observation,
                "last_valid_posture_observation": last_valid_posture_observation,
                "brake_frames": t_brake,
                "settle_frames": config.sprint_settle_frames,
                "fps": config.fps,
                "initial_speed_mps": records[0]["speed_mps"] if "planned_speed_mps" in records[0] else round(v0, 5),
                **({"planned_initial_speed_mps": round(v0, 5)} if "planned_speed_mps" in records[0] else {}),
                "final_speed_mps": round(records[-1]["speed_mps"], 5),
                "total_brake_displacement": round(
                    records[-1]["root_y"] - (records[0]["root_y"] if "planned_root_y" in records[0] else sy), 5
                ),
                "max_deceleration_mps2": round(min(r["accel_mps2"] for r in records), 5),
                "clamp_events": 0,
                "unreachable_count": 0,
            },
            success=False,
            unmet_constraints=[],
            failure_reason=(
                "Brake incomplete at the end of the experimental budget; actual endpoint and stable stop "
                "remain unverified"
            ),
            failure_frame=None,
        )


def run_task6d_via_motion_framework(
    config: PipelineConfig,
    armature_obj: Optional[bpy.types.Object] = None,
    include_sprint_start: bool = True,
) -> Dict[str, Any]:
    """Execute the chained sprint start and active braking prototype via `MotionPlanner`."""
    planner = MotionPlanner(config, armature_obj=armature_obj)
    if include_sprint_start:
        from src.motion.sprint_start import SprintStartAction
        planner.add_action(SprintStartAction())
    planner.add_action(SprintBrakeAction())
    return planner.execute()
