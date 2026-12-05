# ============================================================
# PERMANENT ARCHITECTURAL RULE — ANIMATION AUTHORITY
#
# 动画模块只拥有动画数据及表现资源的管理权。
# 动画模块绝对不拥有人体控制权。
#
# 禁止直接或间接修改人体、人体姿态、Root、骨骼、
# IK/FK 控制状态、关节约束、人体接触及动力学状态。
#
# 禁止绕过人体执行链自行计算、修正或决定人体姿态。
# 禁止通过动画曲线、Driver、回调或其他间接方式
# 反向操控正在运行的人体系统。
#
# 动画业务只能消费人体执行链已经产生的实际结果，
# 不得反向决定人体运动。
#
# 动画数据持久化及独立回放不构成人体控制授权。
#
# 本规则属于永久架构禁令，不存在例外或备用模式。
# ============================================================

# 本文件目前混合承载多种业务。
# 上述禁令适用于本文件中的全部动画业务。
# 现有人体执行职责仍受原有统一人体控制合同约束。

"""Procedural continuous forward walking generator (Task 5B).

Extends the Task 5A 48-frame gait cycle to 3 continuous forward cycles (144 frames,
6.0s @ 24 FPS) synchronized with root translation along the scene's +Y corridor axis.

Key Properties:
- Uses the existing kinematic Bridge for support, swing IK, and upper-body FK.
- Synchronizes `CharacterRoot` forward speed (`v = stride_length / cycle_duration = 0.24 m/s`)
  with alternating 24-frame stance and swing phases (`step_length = 0.24 m` per half-cycle,
  `stride_length = 0.48 m` per 48-frame cycle).
- During each 24-frame stance phase, the support foot remains locked at a fixed world
  coordinate `Y_stance(k) = start_y + (k + 0.5) * step_length` while `CharacterRoot`
  advances smoothly over it.
- During each 24-frame swing phase, the swing foot unlocks from its previous stance point
  `Y_stance(k - 1)` and follows a C1-continuous arc to land at its new forward target
  `Y_stance(k + 1) = Y_stance(k - 1) + 2 * step_length`.
"""

from src.animation.sequence import (
    set_playback_end,
    set_playback_fps,
    set_playback_start,
)

import math
from typing import List, Optional, Tuple

import bpy

from src.character.builder import character_start_location
from src.config import PipelineConfig
from src.rig.foot_contact import get_foot_support_state
from src.human_model import ANKLE_REST_Z, HIP_X_OFFSET
from src.rig.ik import _resolve_armature
from src.rig.pose import _resolve_rig_root


def compute_forward_swing_point(
    y_start: float,
    y_end: float,
    swing_s: float,
    step_height: float,
) -> Tuple[float, float]:
    """Compute (world_y, z_lift) for a foot swinging forward from `y_start` to `y_end`
    over normalized half-step progress `swing_s` in [0, 1].
    """
    s = max(0.0, min(1.0, swing_s))
    alpha = 0.5 * (1.0 - math.cos(math.pi * s))
    world_y = y_start + alpha * (y_end - y_start)
    z_lift = step_height * (math.sin(math.pi * s) ** 2)
    return world_y, z_lift


def _apply_upper_body_and_pelvis_gait_pose(
    config: PipelineConfig,
    u: float,
) -> Tuple[dict, float, float]:
    """Compute the axial and arm targets for normalized full-cycle phase `u`."""
    theta = 2.0 * math.pi * u
    sin_t = math.sin(theta)
    cos_2t = math.cos(2.0 * theta)

    # Pelvis local axes: +X = World +X, +Y = World +Z (vertical), +Z = World -Y
    pelvis_dx = -config.walk_pelvis_sway_amp * sin_t
    pelvis_dz = config.forward_walk_pelvis_crouch - config.walk_pelvis_bob_amp * cos_2t

    pelvis_rx = -1.5 + 1.0 * cos_2t
    pelvis_ry = config.walk_pelvis_yaw_deg * sin_t
    pelvis_rz = config.walk_pelvis_roll_deg * sin_t

    spine_rx = -config.walk_torso_lean_deg - 0.8 * cos_2t
    spine_ry = -config.walk_torso_yaw_deg * sin_t
    spine_rz = -0.6 * pelvis_rz

    total_rx = pelvis_rx + spine_rx
    total_ry = pelvis_ry + spine_ry
    total_rz = pelvis_rz + spine_rz
    head_rotation = (-0.45 * total_rx, -0.45 * total_ry, -0.45 * total_rz)

    arm_l_rx = config.walk_arm_swing_deg * sin_t
    arm_r_rx = -config.walk_arm_swing_deg * sin_t
    elbow_l_rx = config.walk_elbow_base_deg + config.walk_elbow_swing_deg * max(0.0, sin_t)
    elbow_r_rx = config.walk_elbow_base_deg + config.walk_elbow_swing_deg * max(0.0, -sin_t)

    posture = {
        "pelvis_location": (pelvis_dx, pelvis_dz, 0.0),
        "pelvis_rotation_deg": (pelvis_rx, pelvis_ry, pelvis_rz),
        "spine_rotation_deg": (spine_rx, spine_ry, spine_rz),
        "neck_rotation_deg": head_rotation,
        "head_rotation_deg": head_rotation,
        "fk_joint_rotations_deg": {
            "upper_arm.L": (arm_l_rx, 0.0, -4.0),
            "forearm.L": (elbow_l_rx, 0.0, 0.0),
            "upper_arm.R": (arm_r_rx, 0.0, 4.0),
            "forearm.R": (elbow_r_rx, 0.0, 0.0),
        },
    }
    return posture, arm_l_rx, arm_r_rx


def generate_forward_walk(
    config: PipelineConfig,
    armature_obj: Optional[bpy.types.Object] = None,
) -> dict:
    """Generate and keyframe 3 continuous forward walk cycles (144 frames @ 24 FPS)."""
    from src.motion.framework import create_initial_motion_state
    from src.motion.kinematic_bridge import KinematicBridgeExecutor, KinematicPlannedPose, PlannedFootTarget

    arm = _resolve_armature(armature_obj)
    # [UPDATED 2026-12-03T15:38:02+08:00] TASK: 全身统一架构收敛 / 6-1
    # generate_forward_walk uses the Root of the rig passed to Bridge.
    root_obj = _resolve_rig_root(arm)

    scene = bpy.context.scene
    cycle_frames = config.walk_cycle_frames
    half_cycle = cycle_frames // 2
    total_frames = config.forward_walk_frames
    step_len = config.forward_walk_step_length
    step_height = config.forward_walk_step_height

    set_playback_fps(scene, config.fps)
    set_playback_start(scene, 1)
    set_playback_end(scene, total_frames)

    start_x, start_y, start_z = character_start_location(config)

    # [UPDATED 2026-12-02T22:36:16+08:00]
    # TASK: 全身统一架构收敛 / 4-3
    # FUNCTION: generate_forward_walk
    # PURPOSE: Use the shared sequence initialization.
    # REASON: Keep pose and native IK initialization in WBC.
    sequence_initial_state = create_initial_motion_state(
        config,
        start_frame=1,
        position=(start_x, start_y, start_z),
    ).clone_with(
        root_orientation_quat_world=(1.0, 0.0, 0.0, 0.0),
    )

    executor = KinematicBridgeExecutor(
        armature_obj=arm,
        root_obj=root_obj,
        default_fps=config.fps,
        sequence_initial_state=sequence_initial_state,
    )

    frame_records: List[dict] = []
    unreachable_events: List[dict] = []

    # [UPDATED 2026-12-03T18:46:03+08:00] TASK: 全身统一架构收敛 / 6-2
    # generate_forward_walk leaves target-frame evaluation to the shared Bridge dispatch.
    for frame in range(1, total_frames + 1):
        tau = frame - 1
        k = tau // half_cycle  # Half-step index: 0..5 across 144 frames
        s = (tau - k * half_cycle) / float(half_cycle)  # Progress [0, 23/24] within half-step k
        u = (tau % cycle_frames) / float(cycle_frames)  # Full-cycle phase [0, 47/48]

        # Synchronized continuous forward root position along +Y
        root_y = start_y + (tau / float(half_cycle)) * step_len
        root_world = (start_x, root_y, start_z)

        posture, arm_l_rx, arm_r_rx = _apply_upper_body_and_pelvis_gait_pose(config, u)

        # Stance target for half-step k and swing start/end targets
        y_stance_k = start_y + (k + 0.5) * step_len
        y_swing_start = start_y + (k - 0.5) * step_len
        y_swing_end = start_y + (k + 1.5) * step_len
        y_swing, z_lift = compute_forward_swing_point(
            y_swing_start, y_swing_end, s, step_height
        )

        if k % 2 == 0:
            phase_l, phase_r = "stance", "swing"
        else:
            phase_l, phase_r = "swing", "stance"

        foot_targets = {}
        for side, x, phase in (
            ("L", start_x - HIP_X_OFFSET, phase_l),
            ("R", start_x + HIP_X_OFFSET, phase_r),
        ):
            stance = phase == "stance"
            world_xyz = ((x, y_stance_k, ANKLE_REST_Z) if stance
                         else (x, y_swing, start_z + ANKLE_REST_Z + z_lift))
            foot_targets[side] = PlannedFootTarget(
                world_xyz, is_locked=stance, contact_intent=stance,
                contact_anchor_reference_world_xyz=(x, y_stance_k, 0.0) if stance else None,
            )

        planned = KinematicPlannedPose(
            frame=frame,
            time_seconds=tau / config.fps,
            root_position=root_world,
            root_orientation_quat_world=(1.0, 0.0, 0.0, 0.0),
            speed_mps=step_len * config.fps / half_cycle,
            foot_L=foot_targets["L"],
            foot_R=foot_targets["R"],
            active_step_index=k,
            gait_phase=u,
            **posture,
        )
        result = executor.execute_frame(planned)
        if not result.success:
            raise RuntimeError(f"Forward walk failed at frame {frame}: {result.unmet_constraints!r}")
        # [UPDATED 2026-12-02T22:36:16+08:00]
        # TASK: 全身统一架构收敛 / 4-3
        # FUNCTION: generate_forward_walk
        # PURPOSE: Use the executor's joint model for both foot support queries.
        # REASON: Match the anatomy used to execute the frame.
        state_l = get_foot_support_state(
            arm, "L", joint_model=executor.controller.joint_model,
        )
        state_r = get_foot_support_state(
            arm, "R", joint_model=executor.controller.joint_model,
        )

        if not state_l["is_reachable"] or not state_l["strictly_in_reach"]:
            unreachable_events.append({
                "frame": frame,
                "side": "L",
                "phase": phase_l,
                "dist": round(state_l["hip_to_target_dist"], 5),
            })
        if not state_r["is_reachable"] or not state_r["strictly_in_reach"]:
            unreachable_events.append({
                "frame": frame,
                "side": "R",
                "phase": phase_r,
                "dist": round(state_r["hip_to_target_dist"], 5),
            })

        frame_records.append({
            "frame": frame,
            "half_step_k": k,
            "u": round(u, 4),
            "root_y": round(root_y, 5),
            "phase_l": phase_l,
            "phase_r": phase_r,
            "state_l": state_l,
            "state_r": state_r,
            "arm_l_rx": round(arm_l_rx, 2),
            "arm_r_rx": round(arm_r_rx, 2),
        })

    if unreachable_events:
        raise RuntimeError(
            f"Encountered {len(unreachable_events)} IK reach violations during forward walk: "
            f"{unreachable_events[:5]}"
        )

    total_disp = frame_records[-1]["root_y"] - frame_records[0]["root_y"]
    elapsed_sec = (total_frames - 1) / float(config.fps)
    avg_speed = total_disp / elapsed_sec if elapsed_sec > 0 else 0.0

    print(
        f"[FORWARD_WALK] Keyframed {total_frames} frames ({config.forward_walk_cycles} cycles @ {config.fps} FPS): "
        f"root Y {frame_records[0]['root_y']:.3f}m -> {frame_records[-1]['root_y']:.3f}m "
        f"(disp={total_disp:.4f}m, speed={avg_speed:.4f}m/s), unreachable_events=0"
    )
    return {
        "total_frames": total_frames,
        "fps": config.fps,
        "total_root_displacement": total_disp,
        "average_speed_mps": avg_speed,
        "unreachable_count": len(unreachable_events),
        "frame_records": frame_records,
    }
