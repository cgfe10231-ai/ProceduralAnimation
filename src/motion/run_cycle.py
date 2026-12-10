"""Procedural Running (`RunAction`) implementation in the unified motion framework (Task 6B).

Implements a true running gait mechanism distinct from walking:
- Executed as a `MotionAction` (`RunAction`) via `MotionPlanner` from `src/motion/framework.py`.
- Each 24-frame (1.0s @ 24 FPS) running cycle consists of 4 explicit biomechanical phases:
  1. `stance_L` (frames 0..6 of half-step 0, 7 frames): Left foot locked on ground in world space,
     Right foot swinging forward; pelvis compresses to absorb impact at mid-stance (`local_f = 3`).
  2. `flight_1` (frames 7..11 of half-step 0, 5 frames): Both feet unlocked and airborne above `Z = 0.0 m`;
     pelvis rises to airborne apex (`local_f = 9`) while Right leg reaches forward for touch-down and
     Left leg lifts into early recovery.
  3. `stance_R` (frames 0..6 of half-step 1, 7 frames): Right foot locked on ground in world space,
     Left foot swinging forward; pelvis compresses at mid-stance.
  4. `flight_2` (frames 7..11 of half-step 1, 5 frames): Both feet unlocked and airborne above `Z = 0.0 m`;
     pelvis rises to airborne apex while Left leg reaches forward for touch-down and Right leg lifts.
- Coordinates forward speed (`0.90 m/s`, 3.75x faster than walking `0.24 m/s`), half-step length
  (`0.45 m`, full stride `0.90 m`), cadence (`2.0 steps/s`), and stance center placement so the
  stance foot stays strictly within the `0.82 m` leg IK reach (`max hip-to-target <= 0.785 m`)
  with zero contact point cheating and sub-millimeter bone/mesh drift.
"""

import math
from typing import Any, Dict, List, Optional, Tuple

import bpy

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
from src.rig.ik import ANKLE_REST_Z, HIP_X_OFFSET


def compute_run_swing_point(
    y_start: float,
    y_end: float,
    swing_s: float,
    step_height: float,
) -> Tuple[float, float]:
    """Compute `(world_y, z_lift)` for a running swing foot over normalized progress `swing_s` in `[0, 1]`.

    - Uses a smooth blend of linear and cosine progression for `world_y` so the horizontal
      offset between the swinging ankle and moving hip stays bounded within `<= 0.1125 m`
      throughout the entire 17-frame swing + flight interval.
    - Uses `sin(pi * s)^1.35` for vertical lift so both feet maintain clear positive ground
      clearance (`>= +0.020 m`) across every frame of the dual-foot airborne flight window.
    """
    s = max(0.0, min(1.0, swing_s))
    alpha = 0.65 * s + 0.35 * 0.5 * (1.0 - math.cos(math.pi * s))
    world_y = y_start + alpha * (y_end - y_start)
    z_lift = step_height * (math.sin(math.pi * s) ** 1.35)
    return world_y, z_lift


# [INTRODUCED 2026-12-10T15:46:20+08:00]
# TASK: FB-F03-2
# FUNCTION: _invert_run_swing_y
# PURPOSE: Invert the existing normalized forward swing curve and preserve the raw ratio.
# BASIS: f'(s) = 0.65 + 0.175*pi*sin(pi*s) > 0 on [0, 1].
# REASON: Recover a unique reference phase without a feedback gain or a new curve.
def _invert_run_swing_y(
    y_actual: float, y_start: float, y_end: float
) -> Tuple[Optional[float], Optional[float]]:
    if not all(
        isinstance(y, (int, float)) and not isinstance(y, bool) and math.isfinite(y)
        for y in (y_actual, y_start, y_end)
    ):
        return None, None
    span = y_end - y_start
    if span == 0.0 or not math.isfinite(span):
        return None, None
    ratio = (y_actual - y_start) / span
    if not math.isfinite(ratio):
        return None, None
    if ratio <= 0.0:
        return 0.0, ratio
    if ratio >= 1.0:
        return 1.0, ratio

    low, high = 0.0, 1.0
    for _ in range(53):
        mid = (low + high) / 2.0
        projected_y, _ = compute_run_swing_point(0.0, 1.0, mid, 0.0)
        if projected_y < ratio:
            low = mid
        else:
            high = mid
    return (low + high) / 2.0, ratio


class RunAction(MotionAction):
    """Parameterized forward running `MotionAction` with explicit single-leg stance and
    dual-foot airborne flight phases.
    """

    def __init__(self, cycles: Optional[int] = None) -> None:
        self._cycles = cycles

    @property
    def name(self) -> str:
        return "run"

    def can_start_from(self, state: MotionState) -> bool:
        return state.mode in (
            MotionMode.IDLE,
            MotionMode.WALK,
            MotionMode.RUN,
            MotionMode.ACCELERATE,
            MotionMode.STOP,
        )

    def estimate_duration_frames(self, initial_state: MotionState, config: PipelineConfig) -> int:
        _ = initial_state
        cycles = self._cycles if self._cycles is not None else config.run_cycles
        return config.run_cycle_frames * cycles

    def execute(
        self,
        initial_state: MotionState,
        context: MotionRuntimeContext,
    ) -> ActionExecutionResult:
        if not self.can_start_from(initial_state):
            raise ValueError(f"RunAction cannot start from mode={initial_state.mode}")

        config = context.config

        # [UPDATED 2026-12-02T21:29:52+08:00]
        # TASK: 全身统一架构收敛 / 4-1
        # FUNCTION: RunAction.execute
        # PURPOSE: Use the executor supplied by the runtime context.
        # REASON: Keep executor creation with the planner.
        execute_frame = context.bridge_executor.execute_frame

        cycles = self._cycles if self._cycles is not None else config.run_cycles
        cycle_frames = config.run_cycle_frames          # 24
        half_step = config.run_half_step_frames         # 12
        stance_frames = config.run_stance_frames        # 7
        flight_frames = config.run_flight_frames        # 5
        reference_frames = cycle_frames * cycles
        step_len = config.run_step_length               # 0.45 m
        step_height = config.run_step_height            # 0.22 m
        fps = float(config.fps)
        speed_mps = config.run_speed_mps                # 0.90 m/s

        # Number of frame intervals between last stance frame (local_f = stance_frames - 1 = 6)
        # and next touch-down of the same foot (local_f = 24): 24 - 6 = 18 intervals
        swing_intervals = float(cycle_frames - (stance_frames - 1))  # 18.0
        lead_swing_offset = half_step - (stance_frames - 1)
        # Place stance foot at the midpoint of the 7-frame stance root travel (local_f = 3 -> 3/12 = 0.25)
        stance_center_offset = 0.5 * (stance_frames - 1) / float(half_step)  # 0.25

        start_frame = initial_state.frame
        start_x, start_y, _ = initial_state.position
        yaw_deg = initial_state.yaw_deg
        fx, fy, _ = forward_unit_vector_from_yaw(yaw_deg)

        def _stance_y_for_step(step_k: int) -> float:
            return start_y + (step_k + stance_center_offset) * step_len

        step_schedule: List[dict] = []
        for k in range(2 * cycles):
            st_side = "L" if k % 2 == 0 else "R"
            sw_side = "R" if st_side == "L" else "L"
            step_schedule.append({
                "k": k,
                "tau_start": k * half_step,
                "tau_stance_end": k * half_step + stance_frames - 1,
                "tau_end": (k + 1) * half_step,
                "stance_frames": stance_frames,
                "flight_frames": flight_frames,
                "stance_side": st_side,
                "swing_side": sw_side,
                "stance_y": round(_stance_y_for_step(k), 5),
                "step_length": step_len,
            })

        states: List[MotionState] = []
        frame_records: List[dict] = []
        unreachable_events: List[dict] = []

        # [UPDATED 2026-12-10T15:52:52+08:00]
        # TASK: FB-F03-3
        # FUNCTION: RunAction.execute reference scheduling
        # PURPOSE: Keep the requested reference, last actual observation and confirmed events separate.
        # REASON: The temporary experiment budget includes the closing touchdown sample.
        closing_reference = 2 * cycles * half_step
        experimental_budget_frames = reference_frames + 1
        next_request_tau = 0.0
        last_valid_observation = None
        confirmed_stage = -1
        cycle_order_valid = False
        completed_cycles = 0
        for frame_offset in range(experimental_budget_frames):
            frame = start_frame + frame_offset
            tau = next_request_tau
            k = int(tau // half_step)
            local_f = tau - k * half_step
            u = (tau % cycle_frames) / float(cycle_frames)
            requested_release = local_f >= stance_frames
            requested_stage = 2 * k + int(requested_release)
            stance_limb = "foot_L" if k % 2 == 0 else "foot_R"
            swing_limb = "foot_R" if k % 2 == 0 else "foot_L"
            requested_support = set() if requested_release else {stance_limb}
            swing_start_y = _stance_y_for_step(k - 1)
            swing_end_y = _stance_y_for_step(k + 1)

            disp_y = (tau / float(half_step)) * step_len
            root_y = start_y + disp_y
            ground_z = context.environment.ground_height_at(start_x, root_y)
            root_world = (start_x, root_y, ground_z)

            theta = 2.0 * math.pi * u
            sin_t = math.sin(theta)
            sin_2t = math.sin(2.0 * theta)
            cos_2t = math.cos(2.0 * theta)

            pelvis_dx = -config.run_pelvis_sway_amp * sin_t
            pelvis_dz = config.run_pelvis_base_z - config.run_pelvis_bounce_amp * sin_2t
            pelvis_rx = -2.5 - 1.2 * cos_2t
            pelvis_ry = config.run_pelvis_yaw_deg * sin_t
            pelvis_rz = config.run_pelvis_roll_deg * sin_t

            spine_rx = -config.run_torso_lean_deg + 1.0 * cos_2t
            spine_ry = -config.run_torso_yaw_deg * sin_t
            spine_rz = -0.6 * pelvis_rz

            total_rx = pelvis_rx + spine_rx
            total_ry = pelvis_ry + spine_ry
            total_rz = pelvis_rz + spine_rz
            neck_rot = (-0.45 * total_rx, -0.45 * total_ry, -0.45 * total_rz)
            head_rot = (-0.45 * total_rx, -0.45 * total_ry, -0.45 * total_rz)

            arm_l_rx = config.run_arm_swing_deg * sin_t
            arm_r_rx = -config.run_arm_swing_deg * sin_t
            elbow_l_rx = config.run_elbow_base_deg + config.run_elbow_swing_deg * max(0.0, sin_t)
            elbow_r_rx = config.run_elbow_base_deg + config.run_elbow_swing_deg * max(0.0, -sin_t)

            fk_rotations = {
                "upper_arm.L": (arm_l_rx, 0.0, -5.0),
                "forearm.L": (elbow_l_rx, 0.0, 0.0),
                "upper_arm.R": (arm_r_rx, 0.0, 5.0),
                "forearm.R": (elbow_r_rx, 0.0, 0.0),
            }

            if k % 2 == 0:
                # Even half-step: Left Stance (local_f = 0..6) -> Flight 1 (local_f = 7..11)
                if local_f < stance_frames:
                    cycle_phase_name = "stance_L"
                    st_y_l = _stance_y_for_step(k)
                    z_l = context.environment.ground_height_at(start_x - HIP_X_OFFSET, st_y_l)
                    foot_tgt_l = PlannedFootTarget(
                        world_xyz=(start_x - HIP_X_OFFSET, st_y_l, z_l + ANKLE_REST_Z),
                        is_locked=True,
                        rotation_deg=(0.0, 0.0, yaw_deg),
                        contact_intent=True,
                        contact_anchor_reference_world_xyz=(start_x - HIP_X_OFFSET, st_y_l, z_l),
                    )
                    phase_l = "stance"
                    phase_r = "swing"
                    is_flight = False
                else:
                    cycle_phase_name = "flight_1"
                    # Left foot unlocked in early swing (j_l = 1..5 of 18)
                    j_l = local_f - (stance_frames - 1)
                    s_l = j_l / swing_intervals
                    y_sw_l, z_lift_l = compute_run_swing_point(
                        _stance_y_for_step(k),
                        _stance_y_for_step(k + 2),
                        s_l,
                        step_height,
                    )
                    pitch_l = -38.0 * math.sin(math.pi * s_l)
                    z_g_l = context.environment.ground_height_at(start_x - HIP_X_OFFSET, y_sw_l)
                    foot_tgt_l = PlannedFootTarget(
                        world_xyz=(start_x - HIP_X_OFFSET, y_sw_l, z_g_l + ANKLE_REST_Z + z_lift_l),
                        is_locked=False,
                        rotation_deg=(pitch_l, 0.0, yaw_deg),
                        contact_intent=False,
                    )
                    phase_l = "flight"
                    phase_r = "flight"
                    is_flight = True

                # Right foot is in mid-to-late swing across all local_f = 0..11 (j_r = 6..17 of 18)
                j_r = lead_swing_offset + local_f
                s_r = j_r / swing_intervals
                y_sw_r, z_lift_r = compute_run_swing_point(
                    swing_start_y,
                    swing_end_y,
                    s_r,
                    step_height,
                )
                pitch_r = -38.0 * math.sin(math.pi * s_r)
                z_g_r = context.environment.ground_height_at(start_x + HIP_X_OFFSET, y_sw_r)
                foot_tgt_r = PlannedFootTarget(
                    world_xyz=(start_x + HIP_X_OFFSET, y_sw_r, z_g_r + ANKLE_REST_Z + z_lift_r),
                    is_locked=False,
                    rotation_deg=(pitch_r, 0.0, yaw_deg),
                    contact_intent=False,
                )

            else:
                # Odd half-step: Right Stance (local_f = 0..6) -> Flight 2 (local_f = 7..11)
                if local_f < stance_frames:
                    cycle_phase_name = "stance_R"
                    st_y_r = _stance_y_for_step(k)
                    z_r = context.environment.ground_height_at(start_x + HIP_X_OFFSET, st_y_r)
                    foot_tgt_r = PlannedFootTarget(
                        world_xyz=(start_x + HIP_X_OFFSET, st_y_r, z_r + ANKLE_REST_Z),
                        is_locked=True,
                        rotation_deg=(0.0, 0.0, yaw_deg),
                        contact_intent=True,
                        contact_anchor_reference_world_xyz=(start_x + HIP_X_OFFSET, st_y_r, z_r),
                    )
                    phase_r = "stance"
                    phase_l = "swing"
                    is_flight = False
                else:
                    cycle_phase_name = "flight_2"
                    # Right foot unlocked in early swing (j_r = 1..5 of 18)
                    j_r = local_f - (stance_frames - 1)
                    s_r = j_r / swing_intervals
                    y_sw_r, z_lift_r = compute_run_swing_point(
                        _stance_y_for_step(k),
                        _stance_y_for_step(k + 2),
                        s_r,
                        step_height,
                    )
                    pitch_r = -38.0 * math.sin(math.pi * s_r)
                    z_g_r = context.environment.ground_height_at(start_x + HIP_X_OFFSET, y_sw_r)
                    foot_tgt_r = PlannedFootTarget(
                        world_xyz=(start_x + HIP_X_OFFSET, y_sw_r, z_g_r + ANKLE_REST_Z + z_lift_r),
                        is_locked=False,
                        rotation_deg=(pitch_r, 0.0, yaw_deg),
                        contact_intent=False,
                    )
                    phase_r = "flight"
                    phase_l = "flight"
                    is_flight = True

                # Left foot is in mid-to-late swing across all local_f = 0..11 (j_l = 6..17 of 18)
                j_l = lead_swing_offset + local_f
                s_l = j_l / swing_intervals
                y_sw_l, z_lift_l = compute_run_swing_point(
                    swing_start_y,
                    swing_end_y,
                    s_l,
                    step_height,
                )
                pitch_l = -38.0 * math.sin(math.pi * s_l)
                z_g_l = context.environment.ground_height_at(start_x - HIP_X_OFFSET, y_sw_l)
                foot_tgt_l = PlannedFootTarget(
                    world_xyz=(start_x - HIP_X_OFFSET, y_sw_l, z_g_l + ANKLE_REST_Z + z_lift_l),
                    is_locked=False,
                    rotation_deg=(pitch_l, 0.0, yaw_deg),
                    contact_intent=False,
                )

            planned_pose = KinematicPlannedPose(
                frame=frame,
                time_seconds=(frame - 1) / fps,
                root_position=root_world,
                root_yaw_deg=yaw_deg,
                speed_mps=speed_mps,
                accel_mps2=0.0,
                motion_mode=MotionMode.RUN,
                dt=1.0 / fps,
                pelvis_location=(pelvis_dx, pelvis_dz, 0.0),
                pelvis_rotation_deg=(pelvis_rx, pelvis_ry, pelvis_rz),
                spine_rotation_deg=(spine_rx, spine_ry, spine_rz),
                neck_rotation_deg=neck_rot,
                head_rotation_deg=head_rot,
                foot_L=foot_tgt_l,
                foot_R=foot_tgt_r,
                hand_L=PlannedHandTarget(world_xyz=None, enabled=False, contact_intent=False),
                hand_R=PlannedHandTarget(world_xyz=None, enabled=False, contact_intent=False),
                fk_joint_rotations_deg=fk_rotations,
                active_step_index=k,
                gait_phase=u,
                is_flight=is_flight,
            )

            planned_pose, upper_diag = context.compose_planned_pose(planned_pose)
            bridge_res = execute_frame(planned_pose, keyframe=True, dt=1.0 / fps)

            # [INTRODUCED 2026-11-27T20:57:10+08:00]
            # FUNCTION: RunAction.execute.bridge_failure_gate
            # PURPOSE: Immediately reject failed Bridge frames or missing MotionState across both central upper-limb and historical execution paths so no action continues past a failed frame.
            # REASON: TASK 12-B BUG-03
            if not bridge_res.success:
                unmet_desc = "; ".join(
                    f"{uc.target_name} ({uc.category}): {uc.description} (err={uc.error_amount:.4f})"
                    for uc in bridge_res.unmet_constraints
                ) if bridge_res.unmet_constraints else "unspecified constraint failure"
                raise RuntimeError(
                    f"RunAction failed at Frame {frame}: "
                    f"KinematicBridge execution failed (unmet={len(bridge_res.unmet_constraints)}): {unmet_desc}"
                )
            if bridge_res.motion_state is None:
                raise RuntimeError(
                    f"RunAction failed at Frame {frame}: KinematicBridge returned motion_state=None"
                )

            has_central_upper = upper_diag["L"]["is_independent"] or upper_diag["R"]["is_independent"]
            eff_l = bridge_res.wbc_result.end_effectors.get("foot_L")
            eff_r = bridge_res.wbc_result.end_effectors.get("foot_R")
            eff_hand_l = bridge_res.wbc_result.end_effectors.get("hand_L")
            eff_hand_r = bridge_res.wbc_result.end_effectors.get("hand_R")

            if eff_l and (not eff_l.is_reachable or not eff_l.strictly_in_reach):
                unreachable_events.append({
                    "frame": frame,
                    "side": "L",
                    "phase": phase_l,
                    "dist": round(eff_l.reach_distance_m, 5),
                })
            if eff_r and (not eff_r.is_reachable or not eff_r.strictly_in_reach):
                unreachable_events.append({
                    "frame": frame,
                    "side": "R",
                    "phase": phase_r,
                    "dist": round(eff_r.reach_distance_m, 5),
                })

            if has_central_upper:
                if eff_hand_l and eff_hand_l.enabled and (not eff_hand_l.is_reachable or not eff_hand_l.strictly_in_reach):
                    unreachable_events.append({
                        "frame": frame,
                        "side": "L",
                        "phase": "hand_ik",
                        "dist": round(eff_hand_l.reach_distance_m, 5),
                    })
                if eff_hand_r and eff_hand_r.enabled and (not eff_hand_r.is_reachable or not eff_hand_r.strictly_in_reach):
                    unreachable_events.append({
                        "frame": frame,
                        "side": "R",
                        "phase": "hand_ik",
                        "dist": round(eff_hand_r.reach_distance_m, 5),
                    })

            state_l = {
                **bridge_res.motion_state.contacts["foot_L"].to_dict(),
                "target_world": eff_l.requested_world_xyz if eff_l is not None else None,
                "actual_world": eff_l.actual_world_xyz if eff_l is not None else None,
                "is_reachable": eff_l.is_reachable if eff_l is not None else None,
                "strictly_in_reach": eff_l.strictly_in_reach if eff_l is not None else None,
                "hip_to_target_dist": eff_l.requested_reach_distance_m if eff_l is not None else None,
                "position_error_m": eff_l.position_error_m if eff_l is not None else None,
            }
            state_r = {
                **bridge_res.motion_state.contacts["foot_R"].to_dict(),
                "target_world": eff_r.requested_world_xyz if eff_r is not None else None,
                "actual_world": eff_r.actual_world_xyz if eff_r is not None else None,
                "is_reachable": eff_r.is_reachable if eff_r is not None else None,
                "strictly_in_reach": eff_r.strictly_in_reach if eff_r is not None else None,
                "hip_to_target_dist": eff_r.requested_reach_distance_m if eff_r is not None else None,
                "position_error_m": eff_r.position_error_m if eff_r is not None else None,
            }

            # [INTRODUCED 2026-12-10T15:46:20+08:00]
            # TASK: FB-F03-2
            # FUNCTION: RunAction.execute committed feedback
            # PURPOSE: Confirm ordered support changes and invert the matching swing ankle.
            # REASON: Planned stance and flight request a transition; committed contacts confirm it.
            contacts = bridge_res.multi_contact
            actual_support = set(contacts.effective_contacts) if contacts is not None else None
            confirmed_support = None
            if confirmed_stage >= 0:
                confirmed_support = (
                    set() if confirmed_stage % 2 else
                    {"foot_L" if confirmed_stage % 4 == 0 else "foot_R"}
                )

            if requested_stage == confirmed_stage + 1 and actual_support == requested_support:
                confirmed_stage = requested_stage
                if confirmed_stage % 4 == 0:
                    if confirmed_stage > 0 and cycle_order_valid:
                        completed_cycles += 1
                    cycle_order_valid = True
            elif confirmed_stage >= 0 and actual_support != confirmed_support:
                # A missing or out-of-order support sample cannot complete this cycle.
                cycle_order_valid = False

            observed_s = None
            observed_ratio = None
            observed_y = None
            observed_tau = None
            # [UPDATED 2026-12-10T15:52:52+08:00]
            # TASK: FB-F03-3
            # FUNCTION: RunAction.execute observation and request update
            # PURPOSE: Record missing observations and advance only the request when using the reference alone.
            # REASON: A generated target is not an observation or a confirmed support event.
            observation_status = "support_unconfirmed"
            next_request_source = "pending_support_confirmation"
            if requested_stage == confirmed_stage and actual_support == requested_support:
                observation_status = "missing_ankle_measurement"
                effector = eff_r if swing_limb == "foot_R" else eff_l
                ankle = effector.actual_world_xyz if effector is not None else None
                body = bridge_res.body_motion_state
                if ankle is None and body is not None:
                    ankle = body.pose.end_effectors.get(swing_limb)
                if ankle is not None and len(ankle) == 3:
                    observed_y = ankle[1]
                    observed_s, observed_ratio = _invert_run_swing_y(observed_y, swing_start_y, swing_end_y)
                    observation_status = "observed" if observed_s is not None else "invalid_swing_observation"

                phase_end = k * half_step + (half_step if requested_release else stance_frames)
                if observed_s is None:
                    # Request the next authored sample without updating actual progress.
                    next_request_tau = min(closing_reference, phase_end, tau + 1.0)
                    next_request_source = "reference_only"
                else:
                    # Invert j = half_step - (stance_frames - 1) + local_f.
                    observed_tau = k * half_step + observed_s * swing_intervals - lead_swing_offset
                    last_valid_observation = {
                        "frame": frame,
                        "support_stage": confirmed_stage,
                        "swing_limb": swing_limb,
                        "swing_y": observed_y,
                        "swing_ratio": observed_ratio,
                        "swing_phase": observed_s,
                        "reference_frame": observed_tau,
                    }
                    phase_start = k * half_step + (stance_frames if requested_release else 0)
                    observed_sample = min(phase_end - 1, max(phase_start, round(observed_tau)))
                    next_request_tau = min(closing_reference, observed_sample + 1.0)
                    next_request_source = "observed_phase"
            # An unconfirmed transition keeps requesting its target at the phase boundary.

            upper_fb = build_upper_limb_feedback_metadata(
                bridge_res, upper_diag, hist_arm_l_rx=arm_l_rx, hist_arm_r_rx=arm_r_rx
            )
            ms = bridge_res.motion_state
            ms_params = dict(ms.params)
            ms_params.update({
                "tau": tau,
                "cycle_idx": k // 2,
                "step_k": k,
                "local_f": local_f,
                "cycle_phase": cycle_phase_name,
                "pelvis_dz": round(pelvis_dz, 5),
                "torso_lean_deg": round(-(pelvis_rx + spine_rx), 3),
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

            frame_records.append({
                "frame": frame,
                "tau": tau,
                "cycle_idx": k // 2,
                "step_k": k,
                "local_f": local_f,
                "u": round(u, 4),
                "cycle_phase": cycle_phase_name,
                "requested_support_stage": requested_stage,
                "confirmed_support_stage": confirmed_stage if confirmed_stage >= 0 else None,
                "actual_support": tuple(sorted(actual_support)) if actual_support is not None else None,
                "completed_cycles": completed_cycles,
                "observed_swing_limb": swing_limb if observed_y is not None else None,
                "observed_swing_y": observed_y,
                "observed_swing_ratio": observed_ratio,
                "observed_swing_phase": observed_s,
                "observed_reference_frame": observed_tau,
                "observation_status": observation_status,
                "last_valid_phase_observation": last_valid_observation,
                "next_request_reference_frame": next_request_tau,
                "next_request_source": next_request_source,
                "mode": MotionMode.RUN.value,
                "planned_is_flight": is_flight,
                "is_airborne": ms.is_airborne,
                "root_y": round(root_y, 5),
                "speed_mps": round(speed_mps, 5),
                "pelvis_dz": round(pelvis_dz, 5),
                "torso_lean_deg": round(-(pelvis_rx + spine_rx), 3),
                "phase_l": phase_l,
                "phase_r": phase_r,
                "state_l": state_l,
                "state_r": state_r,
                "arm_l_rx": upper_fb["arm_l_rx_effective"],
                "arm_r_rx": upper_fb["arm_r_rx_effective"],
                "upper_limb_source_L": upper_fb["upper_limb_source_L"],
                "upper_limb_source_R": upper_fb["upper_limb_source_R"],
                "planned_upper_limb": upper_fb["planned_upper_limb"],
                "historical_arm_swing_ref_deg": upper_fb["historical_arm_swing_ref_deg"],
                "actual_upper_limb": upper_fb["actual_upper_limb"],
            })
            # [INTRODUCED 2026-11-28T21:59:56+08:00]
            # TASK: 7C-4
            # FUNCTION: RunAction.execute().actual_root_record
            # PURPOSE: Record measured Root position, speed and acceleration from the successful Bridge MotionState.
            # REASON: Keep planned commands, predicted Root and measured motion separate in existing frame records.
            if getattr(bridge_res, "dynamics_feedback_state", None) is not None:
                predicted = bridge_res.dynamics_motion_target
                frame_records[-1].update({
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

            if confirmed_stage >= 0 and completed_cycles == cycles:
                break

        if unreachable_events:
            raise RuntimeError(
                f"Encountered {len(unreachable_events)} IK reach violations during RunAction: "
                f"{unreachable_events[:5]}"
            )

        total_disp = frame_records[-1]["root_y"] - frame_records[0]["root_y"]
        airborne_frames = sum(1 for r in frame_records if r["is_airborne"])

        # [UPDATED 2026-12-10T15:52:52+08:00]
        # TASK: FB-F03-3
        # FUNCTION: RunAction.execute completion
        # PURPOSE: Report actual completion and temporary experiment resource exhaustion independently.
        # REASON: Exhausting experiment resources provides no action feasibility verdict.
        remaining_cycles = cycles - completed_cycles
        action_completed = remaining_cycles == 0
        experimental_budget_exhausted = len(states) == experimental_budget_frames
        return ActionExecutionResult(
            action_name=self.name,
            initial_state=initial_state,
            final_state=states[-1],
            states=states,
            frame_records=frame_records,
            step_schedule=step_schedule,
            unreachable_count=len(unreachable_events),
            metrics={
                "total_frames": len(states),
                "execution_budget_frames": experimental_budget_frames,
                "experimental_budget_exhausted": experimental_budget_exhausted,
                "action_completed": action_completed,
                "completed_cycles": completed_cycles,
                "remaining_cycles": remaining_cycles,
                "fps": config.fps,
                "cycles": cycles,
                "cycle_frames": cycle_frames,
                "stance_frames_per_step": stance_frames,
                "flight_frames_per_step": flight_frames,
                "airborne_frames_total": airborne_frames,
                "step_length": step_len,
                "stride_length": config.run_stride_length,
                "speed_mps": (
                    round(sum(row["speed_mps"] for row in frame_records) / len(frame_records), 5)
                    if "planned_speed_mps" in frame_records[0] else round(speed_mps, 5)
                ),
                **({"planned_speed_mps": round(speed_mps, 5)} if "planned_speed_mps" in frame_records[0] else {}),
                "total_root_displacement": round(total_disp, 5),
                "unreachable_count": len(unreachable_events),
            },
            success=action_completed,
            unmet_constraints=[],
            failure_reason=(
                None if action_completed else
                f"Run incomplete with {remaining_cycles} actual cycle(s) remaining at the end of the experimental budget"
            ),
            failure_frame=None,
        )


def run_task6b_via_motion_framework(
    config: PipelineConfig,
    armature_obj: Optional[bpy.types.Object] = None,
) -> Dict[str, Any]:
    """Execute the Task 6B procedural running prototype through `MotionPlanner` + `RunAction`."""
    planner = MotionPlanner(config, armature_obj=armature_obj)
    planner.add_action(RunAction(cycles=config.run_cycles))
    return planner.execute()
