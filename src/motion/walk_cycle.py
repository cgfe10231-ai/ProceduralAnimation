"""Procedural in-place humanoid walk cycle generator (Task 5A).

Generates a 48-frame (2.0s @ 24 FPS) seamless in-place walk cycle through the
existing kinematic Bridge, whole-body control, and native leg IK.

Coordinate & Gait Conventions:
- World: Z-up, ground top at Z=0.0m, CharacterRoot fixed at (0.0, -8.0, 0.0), forward = +Y.
- Half-cycle 1 (frames 1..25, u in [0.0, 0.5]):
  - Left foot (`L`) is in Stance Phase (locked on ground at (-0.11, -8.0, 0.0)).
  - Right foot (`R`) is in Swing Phase (frames 2..24), lifting in +Z and stepping forward in +Y.
- Half-cycle 2 (frames 25..48, u in [0.5, 1.0)):
  - Right foot (`R`) is in Stance Phase (locked on ground at (+0.11, -8.0, 0.0)).
  - Left foot (`L`) is in Swing Phase (frames 26..48), lifting in +Z and stepping forward in +Y.
- Arms (`upper_arm.L/R`, `forearm.L/R`) swing contra-laterally to the legs.
- Pelvis exhibits realistic vertical bobbing (2x frequency), lateral weight shift toward the
  active stance leg, and subtle axial twist counter-balanced by the spine and stabilized head.
"""

import math
from typing import List, Optional, Tuple

import bpy

from src.character.builder import character_start_location
from src.config import PipelineConfig
from src.rig.foot_contact import get_foot_support_state
from src.rig.ik import (
    ANKLE_REST_Z,
    HIP_X_OFFSET,
    _resolve_armature,
    _resolve_leg_controls,
)


def compute_swing_trajectory(
    swing_s: float,
    step_length: float,
    step_height: float,
) -> Tuple[float, float]:
    """Return (y_forward_offset, z_vertical_lift) for normalized swing phase s in [0, 1].

    Uses C1-continuous sin^2(pi * s) profiles so both position and velocity are zero
    at lift-off (s=0) and touch-down (s=1), ensuring seamless stance-swing transitions.
    """
    s = max(0.0, min(1.0, swing_s))
    envelope = math.sin(math.pi * s) ** 2
    z_lift = step_height * envelope
    # Asymmetric forward reach peaking slightly past mid-swing before landing smoothly
    y_offset = step_length * envelope * (0.75 + 0.25 * s)
    return y_offset, z_lift


def _clear_existing_animation_data(
    arm_obj: bpy.types.Object,
    *,
    root_obj: Optional[bpy.types.Object] = None,
) -> None:
    """Clear old animation from the rig and its bound IK and pole controls."""
    # [UPDATED 2026-12-02T23:30:55+08:00]
    # TASK: 全身统一架构收敛 / 4-5
    # FUNCTION: _clear_existing_animation_data
    # PURPOSE: Resolve bound controllers and clear each rig object once.
    # REASON: Use current constraint bindings and preserve upper-limb ownership admission.
    from src.rig.arm_ik import ARM_IK_CONSTRAINT_NAMES, ARM_IK_TARGET_NAMES, ARM_POLE_TARGET_NAMES
    from src.scene_transaction_integrity import _require_existing_arm_ik_controller_ownership

    if root_obj is None:
        root_obj = arm_obj.parent or bpy.data.objects.get("CharacterRoot")
    targets = [arm_obj]
    if root_obj is not None:
        targets.append(root_obj)

    _require_existing_arm_ik_controller_ownership(
        arm_obj,
        scope="sequence_animation_cleanup",
    )

    # [UPDATED 2026-12-03T14:56:51+08:00] TASK: 全身统一架构收敛 / 6-1
    # _clear_existing_animation_data verifies lower-limb bindings before clearing any animation.
    targets.extend(
        _resolve_leg_controls(
            arm_obj, allow_missing=True
        ).values()
    )

    for side in ("L", "R"):
        for bone_name, constraint_name, target_name, pole_name in (
            (
                f"forearm.{side}",
                ARM_IK_CONSTRAINT_NAMES[side],
                ARM_IK_TARGET_NAMES[side],
                ARM_POLE_TARGET_NAMES[side],
            ),
        ):
            pbone = arm_obj.pose.bones.get(bone_name)
            con = pbone.constraints.get(constraint_name) if pbone is not None else None
            if con is None or con.type != "IK":
                continue

            for obj, expected_name in ((con.target, target_name), (con.pole_target, pole_name)):
                live_obj = bpy.data.objects.get(expected_name)
                if (
                    obj is not None
                    and obj.type == "EMPTY"
                    and obj.name == expected_name
                    and live_obj is not None
                    and obj == live_obj
                    and int(obj.as_pointer()) == int(live_obj.as_pointer())
                ):
                    targets.append(obj)

    seen_controller_ptrs = set()
    for obj in targets:
        obj_ptr = int(obj.as_pointer())
        if obj_ptr in seen_controller_ptrs:
            continue
        seen_controller_ptrs.add(obj_ptr)

        if obj.animation_data is not None:
            obj.animation_data_clear()


def generate_walk_cycle(
    config: PipelineConfig,
    armature_obj: Optional[bpy.types.Object] = None,
) -> dict:
    """Generate and keyframe a 48-frame in-place procedural walk cycle."""
    from src.motion.framework import create_initial_motion_state
    from src.motion.kinematic_bridge import KinematicBridgeExecutor, KinematicPlannedPose, PlannedFootTarget

    arm = _resolve_armature(armature_obj)
    root_obj = arm.parent or bpy.data.objects.get("CharacterRoot")
    if root_obj is None:
        raise RuntimeError("CharacterRoot object not found")

    scene = bpy.context.scene
    cycle_frames = config.walk_cycle_frames
    scene.render.fps = config.fps
    scene.frame_start = 1
    scene.frame_end = cycle_frames

    start_x, start_y, start_z = character_start_location(config)

    # [UPDATED 2026-12-02T22:36:16+08:00]
    # TASK: 全身统一架构收敛 / 4-3
    # FUNCTION: generate_walk_cycle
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

    # Generate frames 1 .. cycle_frames + 1 (frame 49 closes the loop identically to frame 1)
    for frame in range(1, cycle_frames + 2):
        scene.frame_set(frame)
        u = ((frame - 1) % cycle_frames) / float(cycle_frames)
        theta = 2.0 * math.pi * u
        sin_t = math.sin(theta)
        cos_2t = math.cos(2.0 * theta)

        # 1. Pelvis translation & rotation
        # Remember: for vertical axial bones (`pelvis`), local +X = World +X, local +Y = World +Z, local +Z = World -Y
        pelvis_dx = -config.walk_pelvis_sway_amp * sin_t
        pelvis_dz = config.walk_pelvis_crouch - config.walk_pelvis_bob_amp * cos_2t

        pelvis_rx = -1.5 + 1.0 * cos_2t  # Subtle forward pitch oscillation
        pelvis_ry = config.walk_pelvis_yaw_deg * sin_t
        pelvis_rz = config.walk_pelvis_roll_deg * sin_t

        # 2. Spine counter-rotation & subtle forward lean
        spine_rx = -config.walk_torso_lean_deg - 0.8 * cos_2t
        spine_ry = -config.walk_torso_yaw_deg * sin_t
        spine_rz = -0.6 * pelvis_rz

        # 3. Neck & Head stabilization (counter-rotating to keep head level and steady)
        total_body_rx = pelvis_rx + spine_rx
        total_body_ry = pelvis_ry + spine_ry
        total_body_rz = pelvis_rz + spine_rz
        head_rotation = (-0.45 * total_body_rx, -0.45 * total_body_ry, -0.45 * total_body_rz)

        # 4. Contra-lateral Arm Swing:
        # u in (0.0, 0.5) => sin_t > 0 => Right leg swings forward (+Y), so Left arm swings forward (+X rot)
        # u in (0.5, 1.0) => sin_t < 0 => Left leg swings forward (+Y), so Right arm swings forward (+X rot)
        arm_l_rx = config.walk_arm_swing_deg * sin_t
        arm_r_rx = -config.walk_arm_swing_deg * sin_t
        elbow_l_rx = config.walk_elbow_base_deg + config.walk_elbow_swing_deg * max(0.0, sin_t)
        elbow_r_rx = config.walk_elbow_base_deg + config.walk_elbow_swing_deg * max(0.0, -sin_t)

        phase_l = "stance" if u <= 0.5 else "swing"
        phase_r = "swing" if 0.0 < u < 0.5 and abs(u - 0.5) >= 1e-6 else "stance"
        y_off_l, z_lift_l = (0.0, 0.0)
        y_off_r, z_lift_r = (0.0, 0.0)
        if phase_l == "swing":
            y_off_l, z_lift_l = compute_swing_trajectory(
                (u - 0.5) / 0.5, config.walk_step_length, config.walk_step_height,
            )
        if phase_r == "swing":
            y_off_r, z_lift_r = compute_swing_trajectory(
                u / 0.5, config.walk_step_length, config.walk_step_height,
            )

        foot_targets = {}
        for side, x, phase, y_offset, lift in (
            ("L", start_x - HIP_X_OFFSET, phase_l, y_off_l, z_lift_l),
            ("R", start_x + HIP_X_OFFSET, phase_r, y_off_r, z_lift_r),
        ):
            stance = phase == "stance"
            foot_targets[side] = PlannedFootTarget(
                (x, start_y + y_offset, ANKLE_REST_Z if stance else start_z + ANKLE_REST_Z + lift),
                is_locked=stance,
                contact_intent=stance,
                contact_anchor_reference_world_xyz=(x, start_y + y_offset, 0.0) if stance else None,
            )

        planned = KinematicPlannedPose(
            frame=frame,
            time_seconds=(frame - 1) / config.fps,
            root_position=(start_x, start_y, start_z),
            root_orientation_quat_world=(1.0, 0.0, 0.0, 0.0),
            pelvis_location=(pelvis_dx, pelvis_dz, 0.0),
            pelvis_rotation_deg=(pelvis_rx, pelvis_ry, pelvis_rz),
            spine_rotation_deg=(spine_rx, spine_ry, spine_rz),
            neck_rotation_deg=head_rotation,
            head_rotation_deg=head_rotation,
            foot_L=foot_targets["L"],
            foot_R=foot_targets["R"],
            fk_joint_rotations_deg={
                "upper_arm.L": (arm_l_rx, 0.0, -4.0),
                "forearm.L": (elbow_l_rx, 0.0, 0.0),
                "upper_arm.R": (arm_r_rx, 0.0, 4.0),
                "forearm.R": (elbow_r_rx, 0.0, 0.0),
            },
            gait_phase=u,
        )
        result = executor.execute_frame(planned)
        if not result.success:
            raise RuntimeError(f"Walk cycle failed at frame {frame}: {result.unmet_constraints!r}")
        # [UPDATED 2026-12-02T22:36:16+08:00]
        # TASK: 全身统一架构收敛 / 4-3
        # FUNCTION: generate_walk_cycle
        # PURPOSE: Use the executor's joint model for both foot support queries.
        # REASON: Match the anatomy used to execute the frame.
        state_l = get_foot_support_state(
            arm, "L", joint_model=executor.controller.joint_model,
        )
        state_r = get_foot_support_state(
            arm, "R", joint_model=executor.controller.joint_model,
        )

        if not state_l["is_reachable"]:
            unreachable_events.append({"frame": frame, "side": "L", "dist": state_l["hip_to_target_dist"]})
        if not state_r["is_reachable"]:
            unreachable_events.append({"frame": frame, "side": "R", "dist": state_r["hip_to_target_dist"]})

        if frame <= cycle_frames:
            frame_records.append({
                "frame": frame,
                "u": round(u, 4),
                "phase_l": phase_l,
                "phase_r": phase_r,
                "state_l": state_l,
                "state_r": state_r,
                "arm_l_rx": round(arm_l_rx, 2),
                "arm_r_rx": round(arm_r_rx, 2),
            })

    if unreachable_events:
        raise RuntimeError(f"Encountered unreachable IK states during walk cycle: {unreachable_events}")

    print(f"[WALK_CYCLE] Keyframed {cycle_frames}-frame procedural walk cycle (@ {config.fps} FPS)")
    return {
        "cycle_frames": cycle_frames,
        "fps": config.fps,
        "frame_records": frame_records,
        "unreachable_count": len(unreachable_events),
    }
