"""Arm IK hand target operation migrated from `src/rig/arm_ik.py` (Task 10-B Layer 4 L4-06)."""

import math
from typing import TYPE_CHECKING, Any, Callable, Dict, Optional, Tuple

import bpy
from mathutils import Euler, Matrix, Quaternion, Vector

from src.scene_transaction_integrity.layer4.armature_ops import _resolve_armature
from src.scene_transaction_integrity.layer4.validation import (
    _validate_bool,
    _validate_influence,
    _validate_side,
    _validate_vec3,
)


if TYPE_CHECKING:
    from src.motion.joint_limits import JointModel


def set_hand_ik_target(
    armature_obj: Optional[bpy.types.Object],
    side: str,
    world_xyz: Tuple[float, float, float],
    hand_rotation_deg: Optional[Tuple[float, float, float]] = None,
    pole_world_xyz: Optional[Tuple[float, float, float]] = None,
    clamp_reach: bool = True,
    influence: float = 1.0,
    *,
    preflight_arm_ik_parent_transforms: Callable[..., Tuple[bool, Matrix, Matrix]],
    setup_arm_ik: Callable[..., Dict[str, bpy.types.Object]],
    get_arm_ik_state: Callable[..., dict],
    arm_rig_transaction: Callable[..., Any],
    require_existing_arm_ik_controller_ownership: Callable[..., None],
    trigger_fault_injection: Callable[..., None],
    depsgraph_update: Callable[[], None],
    update_arm_ik_depsgraph: Callable[[], None],
    world_to_local_position: Callable[[Vector, Matrix], Vector],
    world_to_local_rotation_quaternion: Callable[[Quaternion, Matrix], Quaternion],
    apply_target_rotation: Callable[[bpy.types.Object, Quaternion, Matrix], None],
    arm_ik_target_names: Dict[str, str],
    arm_pole_target_names: Dict[str, str],
    arm_ik_constraint_names: Dict[str, str],
    hand_rot_constraint_names: Dict[str, str],
    compute_two_bone_reach_bounds: Callable[..., Tuple[float, float]],
    joint_model: "JointModel",
) -> dict:
    """Apply the supplied world-space wrist, orientation, Pole and IK influence.

    Follows the 10-A, 10-B-1, and 10-B-2 Pre-validation and Zero-Side-Effect Contracts:
    - Phase A: Validates all user inputs strictly before any scene access or mutation.
    - Phase B: Preflights dependency graph (view_layer.update()) and validates effective
      parent transforms of existing and anticipated controllers before auto-initialization.
    - Phase C: Invokes setup_arm_ik() only after Phase B validation succeeds with zero mutation.
    - Phase D: Converts supplied targets to controller space and commits transforms/influences.
    - HandIK and ElbowPole transforms are resolved independently using their respective M_eff.
    - Preserves controller active rotation_mode (Euler modes, QUATERNION, AXIS_ANGLE).
    - Rejects non-conformal transforms (shears, non-uniform scaling, reflections, singularities).

    Args:
        armature_obj: Optional CharacterArmature object.
        side: Arm side, 'L' or 'R'.
        world_xyz: Desired wrist position in world coordinates (meters).
        hand_rotation_deg: Required hand Euler orientation in world coordinates (degrees, 'XYZ').
        pole_world_xyz: Required elbow pole target in world coordinates.
        clamp_reach: Legacy Boolean argument validated for compatibility. It has no effect on the command.
        influence: Constraint influence to set on ArmIK and HandRotation in [0.0, 1.0]. Defaults to 1.0.

    Returns:
        dict containing state information including requested/applied positions, target error,
        rotation error, reachability flag, and clamping status.
    """
    # Phase A: User input pre-validation (all inputs validated before scene mutation or auto-init)
    valid_side = _validate_side(side, allow_both=False, param_name="side")
    valid_world_xyz = _validate_vec3(world_xyz, param_name="world_xyz", allow_none=False)
    valid_hand_rot = _validate_vec3(hand_rotation_deg, param_name="hand_rotation_deg")
    valid_pole_world = _validate_vec3(pole_world_xyz, param_name="pole_world_xyz")
    _validate_bool(clamp_reach, param_name="clamp_reach")
    valid_influence = _validate_influence(influence, param_name="influence")

    # Phase B: Zero-mutation controller and environment preflight
    arm = _resolve_armature(armature_obj)
    require_existing_arm_ik_controller_ownership(arm, scope='set_hand_ik_target')
    depsgraph_update()
    root_obj = arm.parent or bpy.data.objects.get("CharacterRoot")

    needs_auto_init, eff_ik_mat, eff_pole_mat = preflight_arm_ik_parent_transforms(
        arm, valid_side, root_obj
    )

    # Phase B2: Zero-mutation derived spatial coordinate and orientation preflight
    p_up = arm.pose.bones[f"upper_arm.{valid_side}"]
    p_fore = arm.pose.bones[f"forearm.{valid_side}"]
    p_hand = arm.pose.bones[f"hand.{valid_side}"]

    shoulder_world = arm.matrix_world @ p_up.head

    requested = Vector(valid_world_xyz)
    applied = requested.copy()
    dist = (requested - shoulder_world).length
    # [INTRODUCED 2026-12-02T16:24:41+08:00]
    # TASK: 全身统一架构收敛 / 3-3
    # FUNCTION: set_hand_ik_target
    # PURPOSE: Derive wrist reach in world metres during the existing preflight.
    # REASON: Use the live elbow limits when present or the model limits for first setup without creating constraints.
    upper_rest = p_up.bone
    forearm_rest = p_fore.bone
    forearm_spec = joint_model.get_spec(p_fore.name)
    world_basis = arm.matrix_world.to_3x3()
    native_x_limits = None
    if not needs_auto_init and p_fore.use_ik_limit_x:
        native_x_limits = (p_fore.ik_min_x, p_fore.ik_max_x)
    min_arm_reach, max_arm_reach = compute_two_bone_reach_bounds(
        (world_basis @ (upper_rest.tail_local - upper_rest.head_local)).length,
        (world_basis @ (forearm_rest.tail_local - forearm_rest.head_local)).length,
        forearm_spec,
        native_x_limits,
    )
    is_reachable = min_arm_reach <= dist <= max_arm_reach

    pole_world = Vector(valid_pole_world)
    target_world_rot_quat = Euler((math.radians(v) for v in valid_hand_rot), "XYZ").to_quaternion()

    ik_local_pos = world_to_local_position(applied, eff_ik_mat)
    pole_local_pos = world_to_local_position(pole_world, eff_pole_mat)
    ik_local_rot_quat = world_to_local_rotation_quaternion(target_world_rot_quat, eff_ik_mat)

    # Phase B3: Verify all derived spatial coordinates and orientations are strictly finite
    for v in (applied, pole_world, ik_local_pos, pole_local_pos):
        for coord in v:
            if not math.isfinite(coord):
                raise ValueError(f"Derived coordinate {coord!r} in target computation is not finite")
    for q_comp in target_world_rot_quat:
        if not math.isfinite(q_comp):
            raise ValueError(f"Derived orientation component {q_comp!r} is not finite")
    for q_comp in ik_local_rot_quat:
        if not math.isfinite(q_comp):
            raise ValueError(f"Derived local orientation component {q_comp!r} is not finite")

    # Phase C & Phase D: Transaction snapshot & atomic commit
    with arm_rig_transaction(arm):
        if needs_auto_init:
            # New constraints stay inactive until both explicit controller targets are applied.
            # [INTRODUCED 2026-12-02T20:49:41+08:00]
            # TASK: 全身统一架构收敛 / 3-9
            # FUNCTION: set_hand_ik_target
            # PURPOSE: Supply the current anatomical model to native auto-setup.
            # REASON: Use the same elbow specification for reach and initialization within the existing transaction.
            setup_arm_ik(arm, initial_influence=0.0, joint_model=joint_model)

        ik_obj = bpy.data.objects[arm_ik_target_names[valid_side]]
        pole_obj = bpy.data.objects[arm_pole_target_names[valid_side]]

        # Convert applied world targets to controller local spaces preserving rotation_mode
        ik_obj.location = ik_local_pos
        trigger_fault_injection("set_hand_ik_target_after_hand_location", {"ik_obj": ik_obj})

        apply_target_rotation(ik_obj, target_world_rot_quat, eff_ik_mat)
        trigger_fault_injection("set_hand_ik_target_after_hand_rotation", {"ik_obj": ik_obj})

        pole_obj.location = pole_local_pos
        trigger_fault_injection("set_hand_ik_target_after_pole_location", {"pole_obj": pole_obj})

        # Update constraint influence
        ik_con = p_fore.constraints.get(arm_ik_constraint_names[valid_side])
        if ik_con:
            ik_con.influence = valid_influence
        trigger_fault_injection("set_hand_ik_target_between_influences", {"ik_con": ik_con})

        rot_con = p_hand.constraints.get(hand_rot_constraint_names[valid_side])
        if rot_con:
            rot_con.influence = valid_influence
        trigger_fault_injection("set_hand_ik_target_after_rot_influence", {"rot_con": rot_con})

        update_arm_ik_depsgraph()

        trigger_fault_injection("set_hand_ik_target_during_state_read", {"arm": arm})
        state = get_arm_ik_state(arm, valid_side)
        state["requested_world"] = requested
        state["applied_world"] = applied
        state["is_reachable"] = is_reachable
        state["clamped_reach"] = False

    return state
