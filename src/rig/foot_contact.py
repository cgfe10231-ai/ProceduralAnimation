"""Procedural support-foot locking and flat-ground (Z=0) contact control (Task 4D).

Builds on the Task 4C two-bone leg IK system (`FootIK.L/R`, `KneePole.L/R`):
- Manages independent left/right foot support states stored persistently on `FootIK.L/R`.
- Locks a support foot in fixed world coordinates (`parent = None` in world space) so
  moving `CharacterRoot` does not drag the locked foot controller along.
- Records ground contact position (`Z = 0.0`), locked ankle IK target (`Z = 0.07 m`),
  target foot orientation (degrees), lock status, and baseline bone/mesh world coordinates.
- Evaluates IK reachability when `CharacterRoot` moves:
  - Never secretly moves the locked target point when root displacement exceeds leg reach.
  - Explicitly reports `is_reachable = False` and `reach_status = "UNREACHABLE"` when
    root movement exceeds reachable leg bounds.
  - Measures actual world-space drift of the ankle bone (`foot.head`), toe bone (`foot.tail`),
    and bound foot mesh (`Foot_L/R`) alongside controller drift (`0.0 m`).
- Supports releasing the support lock (`unlock_foot_contact`) and handing control back
  to normal `set_foot_ik_target()` calls.
"""

import math
from typing import TYPE_CHECKING, Any, Dict, Optional, Tuple

import bpy
from mathutils import Euler, Matrix, Vector

from src.character.builder import world_min_z
from src.rig.ik import (
    FOOT_LOCK_METADATA_KEYS,
    IK_TARGET_NAMES,
    MAX_LEG_REACH,
    MIN_LEG_REACH,  # Historical module re-export; not used by support classification.
    POLE_TARGET_NAMES,
    _explicit_knee_pole,
    _resolve_armature,
    _resolve_leg_controls,
    _rollback_leg_rig_state,
    _snapshot_leg_rig_state,
    get_leg_ik_state,
)
from src.rig.pose import _resolve_bound_body_part
from src.rig.transform_utils import (
    compute_effective_parent_matrix,
    validate_effective_parent_transform,
)

if TYPE_CHECKING:
    from src.motion.joint_limits import JointModel

FLAT_GROUND_Z: float = 0.0
# Historical default-rig example: in neutral standing rest pose (Z_root = 0.0, Z_hip = 0.89 m, Z_ankle = 0.07 m),
# the vertical span is 0.89 - 0.07 = 0.82 m == MAX_LEG_REACH.
# For small pure-horizontal root shifts (e.g. d_xy <= 0.15 m at Z_root = 0.0),
# the 3D hip-to-ankle distance is sqrt(d_xy^2 + 0.82^2) <= 0.8336 m (<= 15 mm drift).
MAX_SUPPORT_DRIFT_TOLERANCE: float = 0.015  # 15 mm max allowable ankle drift near full extension
# Historical compatibility value. Production support uses the derived reach and the drift tolerance.
MAX_EFFECTIVE_SUPPORT_REACH: float = MAX_LEG_REACH + MAX_SUPPORT_DRIFT_TOLERANCE  # 0.835 m


# [UPDATED 2026-12-03T14:56:51+08:00] TASK: 全身统一架构收敛 / 6-1
# _ensure_ik_controls uses verified armature bindings for contact reads and writes.
def _ensure_ik_controls(
    arm: bpy.types.Object,
    side: str,
    *,
    frame_resources: Optional[Dict[str, Any]] = None,
) -> Tuple[bpy.types.Object, bpy.types.Object]:
    controls = _resolve_leg_controls(arm, side=side, frame_resources=frame_resources)
    return (
        controls[IK_TARGET_NAMES[side]],
        controls[POLE_TARGET_NAMES[side]],
    )


# [INTRODUCED 2026-12-02T16:24:17+08:00]
# TASK: 全身统一架构收敛 / 3-3
# FUNCTION: _classify_reach
# PURPOSE: Classify support against the limb's derived radial interval.
# REASON: Keep the existing boundary and tracking tolerances distinct from physical reach.
def _classify_reach(hip_to_target_dist: float, min_reach: float, max_reach: float) -> Tuple[bool, bool, str]:
    """Return (strictly_in_reach, is_reachable, reach_status)."""
    if hip_to_target_dist < min_reach:
        return False, False, "UNREACHABLE_TOO_CLOSE"
    if hip_to_target_dist <= max_reach + 1e-4:
        return True, True, "REACHABLE_STRICT"
    if hip_to_target_dist <= max_reach + MAX_SUPPORT_DRIFT_TOLERANCE + 1e-5:
        return False, True, "REACHABLE_NEAR_BOUNDARY"
    return False, False, "UNREACHABLE"


def lock_foot_contact(
    armature_obj: Optional[bpy.types.Object],
    side: str,
    contact_world_xyz: Optional[Tuple[float, float, float]] = None,
    target_rotation_deg: Optional[Tuple[float, float, float]] = None,
    *,
    pole_world_xyz: Optional[Tuple[float, float, float]] = None,
    # [INTRODUCED 2026-11-30T16:22:37+08:00]
    # TASK: 7D-5
    # FUNCTION: lock_foot_contact
    # PURPOSE: Accept the current ankle actuator command.
    # REASON: Keep the physical support anchor independent of the actuator.
    ankle_target_world_xyz: Optional[Tuple[float, float, float]] = None,
    joint_model: Optional["JointModel"] = None,
    frame_resources: Optional[Dict[str, Any]] = None,
) -> dict:
    """Record a physical contact anchor and apply the explicit ankle, rotation and Pole commands.

    The controllers use world-space commands while support is active. Subsequent
    commands can update the controllers while retaining the established anchor.

    The target_rotation_deg command is the absolute world XYZ Euler orientation
    of the foot bone, not a rest-relative anatomical rotation.
    """
    side = side.upper()
    if side not in ("L", "R"):
        raise ValueError(f"Invalid leg side '{side}', expected 'L' or 'R'")

    _explicit_knee_pole(pole_world_xyz)
    if not all(values is not None and len(values) == 3 and all(math.isfinite(v) for v in values)
               for values in (contact_world_xyz, ankle_target_world_xyz, target_rotation_deg)):
        raise ValueError("Lock requires an explicit contact anchor, ankle target and foot rotation")
    arm = _resolve_armature(armature_obj)
    # [UPDATED 2026-12-03T15:38:02+08:00] TASK: 全身统一架构收敛 / 6-1
    # lock_foot_contact selects the bound mesh before writing, then reads both geometry values from it.
    foot_mesh = _resolve_bound_body_part(
        arm, f"Foot_{side}", original=frame_resources["foot_meshes"][side] if frame_resources is not None else None,
    )
    bones = arm.pose.bones if frame_resources is None else frame_resources["bones"]
    ik_obj, pole_obj = _ensure_ik_controls(arm, side, frame_resources=frame_resources)
    bpy.context.view_layer.update()

    contact_world = Vector(contact_world_xyz)
    locked_ankle_world = Vector(ankle_target_world_xyz)
    hip_world = arm.matrix_world @ bones[f"thigh.{side}"].head
    explicit_pole = _explicit_knee_pole(pole_world_xyz, hip_world=hip_world, ankle_world=locked_ankle_world)
    for controller in (ik_obj, pole_obj):
        validate_effective_parent_transform(compute_effective_parent_matrix(controller), controller.name)

    # Unparent FootIK and KneePole so they remain fixed in World Space independent of CharacterRoot
    ik_obj.parent = None
    ik_obj.matrix_parent_inverse = Matrix.Identity(4)
    ik_obj.location = locked_ankle_world.copy()
    rx, ry, rz = (math.radians(v) for v in target_rotation_deg)
    ik_obj.rotation_euler = Euler((rx, ry, rz), "XYZ")

    pole_obj.parent = None
    pole_obj.matrix_parent_inverse = Matrix.Identity(4)
    pole_obj.location = explicit_pole
    bpy.context.view_layer.update()

    if math.dist(pole_obj.matrix_world.translation, explicit_pole) > 1e-5:
        raise ValueError("KneePole world target could not be placed during lock")

    # Record baseline bone and geometry world positions at the moment of locking
    p_foot = bones[f"foot.{side}"]
    foot_head_world = arm.matrix_world @ p_foot.head
    foot_tail_world = arm.matrix_world @ p_foot.tail
    foot_center_world = foot_mesh.matrix_world.translation.copy()
    foot_min_z = world_min_z(foot_mesh)

    # Persist lock metadata on the controller object so .blend reopen retains full state
    # [INTRODUCED 2026-11-27T17:09:00+08:00]
    # BLOCK: lock_foot_contact full metadata rebuild and final lock publication
    # PURPOSE: Overwrite all 7 FOOT_LOCK_METADATA_KEYS from freshly computed world lock geometry before publishing is_locked=True.
    # REASON: TASK 11-A (FIND-R3-03) — guarantee stale snapshot values never mix into relock state and is_locked=True is published only after complete 7-field reconstruction.
    lock_metadata_payload = {
        "contact_world_xyz": tuple(float(v) for v in contact_world),
        "locked_ankle_world_xyz": tuple(float(v) for v in locked_ankle_world),
        "target_rotation_deg": tuple(float(v) for v in target_rotation_deg),
        "locked_foot_head_xyz": tuple(float(v) for v in foot_head_world),
        "locked_foot_tail_xyz": tuple(float(v) for v in foot_tail_world),
        "locked_foot_center_xyz": tuple(float(v) for v in foot_center_world),
        "locked_foot_min_z": float(foot_min_z),
    }
    for meta_key in FOOT_LOCK_METADATA_KEYS:
        ik_obj[meta_key] = lock_metadata_payload[meta_key]
    ik_obj["is_locked"] = True

    # [INTRODUCED 2026-12-02T20:49:41+08:00]
    # TASK: 全身统一架构收敛 / 3-9
    # FUNCTION: lock_foot_contact
    # PURPOSE: Forward the current model to support feedback after locking.
    # REASON: Keep support reach on the model selected by the caller.
    return get_foot_support_state(arm, side, joint_model=joint_model, frame_resources=frame_resources)


def unlock_foot_contact(
    armature_obj: Optional[bpy.types.Object],
    side: str,
    reparent_to_root: bool = False,
    *,
    joint_model: Optional["JointModel"] = None,
    frame_resources: Optional[Dict[str, Any]] = None,
) -> dict:
    """Release the support lock on the specified foot ('L' or 'R') and return it to normal IK control.

    In accordance with Architecture Invariant (Rule 7: controllers must remain parentless in world space),
    FootIK and KneePole controllers remain parentless (`parent is None`).
    If `reparent_to_root=True` is explicitly passed, raises ValueError.
    """
    side = side.upper()
    if side not in ("L", "R"):
        raise ValueError(f"Invalid leg side '{side}', expected 'L' or 'R'")

    if reparent_to_root:
        raise ValueError(
            "reparent_to_root=True is forbidden: leg IK controllers must remain parentless in world space "
            "across their entire lifecycle (Rule 7 / FIND-R3-01)."
        )

    arm = _resolve_armature(armature_obj)
    ik_obj, pole_obj = _ensure_ik_controls(arm, side, frame_resources=frame_resources)
    bpy.context.view_layer.update()

    current_ik_world_mat = ik_obj.matrix_world.copy()
    current_pole_world_mat = pole_obj.matrix_world.copy()

    # Pre-validation: ensure all 16 elements are finite numbers
    for name, mat in [("ik_obj", current_ik_world_mat), ("pole_obj", current_pole_world_mat)]:
        for r in range(4):
            for c in range(4):
                val = mat[r][c]
                if math.isnan(val) or math.isinf(val):
                    raise ValueError(f"{name} matrix_world element ({r}, {c}) is not finite: {val}")

    # Validate TRS representability (check for non-orthogonal shear)
    ik_loc, ik_rot_quat, ik_scale = current_ik_world_mat.decompose()
    ik_reconstructed = Matrix.LocRotScale(ik_loc, ik_rot_quat, ik_scale)
    max_ik_shear = max(abs(current_ik_world_mat[r][c] - ik_reconstructed[r][c]) for r in range(4) for c in range(4))
    if max_ik_shear > 1e-4:
        raise RuntimeError(
            f"ik_obj world matrix contains non-TRS shear (diff={max_ik_shear:.6f}) which cannot be faithfully represented by a parentless Blender object"
        )

    pole_loc, pole_rot_quat, pole_scale = current_pole_world_mat.decompose()
    pole_reconstructed = Matrix.LocRotScale(pole_loc, pole_rot_quat, pole_scale)
    max_pole_shear = max(abs(current_pole_world_mat[r][c] - pole_reconstructed[r][c]) for r in range(4) for c in range(4))
    if max_pole_shear > 1e-4:
        raise RuntimeError(
            f"pole_obj world matrix contains non-TRS shear (diff={max_pole_shear:.6f}) which cannot be faithfully represented by a parentless Blender object"
        )

    # Phase B transaction: capture pre-commit state of controllers and bones for failure rollback
    ctrl_snap, bone_snap = _snapshot_leg_rig_state(arm, frame_resources=frame_resources)

    try:
        ik_obj["is_locked"] = False
        # [INTRODUCED 2026-11-27T17:09:00+08:00]
        # BLOCK: unlock_foot_contact lock metadata cleanup
        # PURPOSE: Delete any existing 7 FootLock snapshot custom properties on FootIK.<side> inside the Phase B rollback-protected transaction.
        # REASON: TASK 11-A (FIND-R3-03) — eliminate stale lock snapshots on unlock, repeat unlock, or legacy unlocked controllers while preserving opposite-side state and 09-B-4 failure rollback.
        for meta_key in FOOT_LOCK_METADATA_KEYS:
            if meta_key in ik_obj:
                del ik_obj[meta_key]

        # Ensure parentless in world space with identity parent inverse and full TRS restoration
        ik_obj.parent = None
        ik_obj.matrix_parent_inverse = Matrix.Identity(4)
        ik_obj.location = ik_loc
        ik_obj.rotation_euler = ik_rot_quat.to_euler("XYZ")
        ik_obj.scale = ik_scale

        pole_obj.parent = None
        pole_obj.matrix_parent_inverse = Matrix.Identity(4)
        pole_obj.location = pole_loc
        pole_obj.rotation_euler = pole_rot_quat.to_euler("XYZ")
        pole_obj.scale = pole_scale

        bpy.context.view_layer.update()

        # Post-validation: ensure restored matrix_world matches original within 1e-4
        post_ik_diff = max(abs(ik_obj.matrix_world[r][c] - current_ik_world_mat[r][c]) for r in range(4) for c in range(4))
        if post_ik_diff > 1e-4:
            raise RuntimeError(f"unlock_foot_contact failed post-validation: ik_obj matrix_world drifted by {post_ik_diff:.6f}")

        post_pole_diff = max(abs(pole_obj.matrix_world[r][c] - current_pole_world_mat[r][c]) for r in range(4) for c in range(4))
        if post_pole_diff > 1e-4:
            raise RuntimeError(f"unlock_foot_contact failed post-validation: pole_obj matrix_world drifted by {post_pole_diff:.6f}")

        bpy.context.view_layer.update()

        # [INTRODUCED 2026-12-02T20:49:41+08:00]
        # TASK: 全身统一架构收敛 / 3-9
        # FUNCTION: unlock_foot_contact
        # PURPOSE: Forward the current model to support feedback after unlocking.
        # REASON: Keep the existing rollback path while preserving anatomy in the query.
        return get_foot_support_state(arm, side, joint_model=joint_model, frame_resources=frame_resources)
    except Exception as exc:
        _rollback_leg_rig_state(arm, ctrl_snap, bone_snap, exc)


def evaluate_foot_support(
    armature_obj: Optional[bpy.types.Object],
    side: str,
    *,
    pole_world_xyz: Optional[Tuple[float, float, float]] = None,
    # [INTRODUCED 2026-11-30T16:22:37+08:00]
    # TASK: 7D-5
    # FUNCTION: evaluate_foot_support
    # PURPOSE: Accept the current ankle actuator command.
    # REASON: Keep the physical support anchor independent of the actuator.
    ankle_target_world_xyz: Optional[Tuple[float, float, float]] = None,
    target_rotation_deg: Optional[Tuple[float, float, float]] = None,
    joint_model: Optional["JointModel"] = None,
    frame_resources: Optional[Dict[str, Any]] = None,
) -> dict:
    """Read support or execute its full command while preserving the physical anchor.

    When supplied, target_rotation_deg is the absolute world XYZ Euler orientation
    of the foot bone.
    """
    side = side.upper()
    if side not in ("L", "R"):
        raise ValueError(f"Invalid leg side '{side}', expected 'L' or 'R'")

    # [INTRODUCED 2026-12-01T13:04:38+08:00] TASK 7D-4. evaluate_foot_support
    # Keep telemetry read-only and update controllers only for a complete upstream command.
    arm = _resolve_armature(armature_obj)
    # [INTRODUCED 2026-12-02T20:49:41+08:00]
    # TASK: 全身统一架构收敛 / 3-9
    # FUNCTION: evaluate_foot_support
    # PURPOSE: Use the current model in read-only and command feedback queries.
    # REASON: Keep the same anatomy before and after support updates.
    state = get_foot_support_state(arm, side, joint_model=joint_model, frame_resources=frame_resources)
    if ankle_target_world_xyz is None and target_rotation_deg is None and pole_world_xyz is None:
        return state
    if not state["is_locked"]:
        raise ValueError("Explicit support controls require an existing locked foot")
    if not all(values is not None and len(values) == 3 and all(math.isfinite(v) for v in values)
               for values in (ankle_target_world_xyz, target_rotation_deg)):
        raise ValueError("Support update requires explicit ankle and foot rotation")
    _explicit_knee_pole(pole_world_xyz)
    ik_obj, pole_obj = _ensure_ik_controls(arm, side, frame_resources=frame_resources)
    bones = arm.pose.bones if frame_resources is None else frame_resources["bones"]
    bpy.context.view_layer.update()
    ankle = Vector(ankle_target_world_xyz)
    ankle_parent = compute_effective_parent_matrix(ik_obj)
    pole_parent = compute_effective_parent_matrix(pole_obj)
    validate_effective_parent_transform(ankle_parent, ik_obj.name)
    validate_effective_parent_transform(pole_parent, pole_obj.name)
    world_rotation = Euler(tuple(math.radians(v) for v in target_rotation_deg), "XYZ").to_quaternion()
    pole = _explicit_knee_pole(
        pole_world_xyz, hip_world=arm.matrix_world @ bones[f"thigh.{side}"].head, ankle_world=ankle,
    )
    ctrl_snap, bone_snap = _snapshot_leg_rig_state(arm, frame_resources=frame_resources)
    try:
        ik_obj.location = ankle_parent.inverted() @ ankle
        ik_obj.rotation_euler = (ankle_parent.to_quaternion().inverted() @ world_rotation).to_euler("XYZ")
        pole_obj.location = pole_parent.inverted() @ pole
        ik_obj["locked_ankle_world_xyz"] = tuple(ankle)
        ik_obj["target_rotation_deg"] = tuple(target_rotation_deg)
        bpy.context.view_layer.update()
        if math.dist(pole_obj.matrix_world.translation, pole) > 1e-5:
            raise ValueError("KneePole world target could not be placed during support")
        return get_foot_support_state(arm, side, joint_model=joint_model, frame_resources=frame_resources)
    except Exception as exc:
        _rollback_leg_rig_state(arm, ctrl_snap, bone_snap, exc)


# [INTRODUCED 2026-11-27T17:20:00+08:00]
# FUNCTION: get_foot_support_state
# PURPOSE: Pure read-only foot support query reading current solved rig/mesh world transforms and computing reachability and drift metrics without initializing objects, mutating poses/controllers/parents/metadata, or refreshing the scene.
# REASON: TASK 11-B (FIND-R3-04) — separate side-effect-free telemetry queries from active support maintenance in evaluate_foot_support().
def get_foot_support_state(
    armature_obj: Optional[bpy.types.Object],
    side: str,
    *,
    joint_model: Optional["JointModel"] = None,
    frame_resources: Optional[Dict[str, Any]] = None,
) -> dict:
    """Read current solved support state, reachability, and drift metrics for foot ('L' or 'R')
    without modifying objects, bones, constraints, custom properties, or refreshing the scene.
    """
    side = side.upper()
    if side not in ("L", "R"):
        raise ValueError(f"Invalid leg side '{side}', expected 'L' or 'R'")

    arm = _resolve_armature(armature_obj)
    ik_name = IK_TARGET_NAMES[side]
    pole_name = POLE_TARGET_NAMES[side]
    ik_obj, pole_obj = _ensure_ik_controls(arm, side, frame_resources=frame_resources)
    is_locked = bool(ik_obj.get("is_locked", False))

    if is_locked:
        parsed_lock_meta: Dict[str, object] = {}
        for meta_key in FOOT_LOCK_METADATA_KEYS:
            if meta_key not in ik_obj:
                raise ValueError(
                    f"Locked foot controller '{ik_name}' is missing required lock metadata '{meta_key}'"
                )
            raw_val = ik_obj[meta_key]
            if meta_key == "locked_foot_min_z":
                if isinstance(raw_val, bool) or not isinstance(raw_val, (int, float)):
                    raise ValueError(
                        f"Locked foot controller '{ik_name}' has invalid lock metadata '{meta_key}': expected finite number, got {type(raw_val).__name__}"
                    )
                fval = float(raw_val)
                if not math.isfinite(fval):
                    raise ValueError(
                        f"Locked foot controller '{ik_name}' has non-finite lock metadata '{meta_key}': {fval}"
                    )
                parsed_lock_meta[meta_key] = fval
            else:
                if hasattr(raw_val, "to_list"):
                    seq = raw_val.to_list()
                elif isinstance(raw_val, (list, tuple, Vector, Euler)):
                    seq = list(raw_val)
                else:
                    raise ValueError(
                        f"Locked foot controller '{ik_name}' has invalid lock metadata '{meta_key}': expected 3-element sequence, got {type(raw_val).__name__}"
                    )
                if len(seq) != 3:
                    raise ValueError(
                        f"Locked foot controller '{ik_name}' has invalid lock metadata '{meta_key}': expected length 3, got {len(seq)}"
                    )
                vals = []
                for elem in seq:
                    if isinstance(elem, bool) or not isinstance(elem, (int, float)):
                        raise ValueError(
                            f"Locked foot controller '{ik_name}' has non-numeric element in '{meta_key}': {elem!r}"
                        )
                    felem = float(elem)
                    if not math.isfinite(felem):
                        raise ValueError(
                            f"Locked foot controller '{ik_name}' has non-finite element in '{meta_key}': {felem}"
                        )
                    vals.append(felem)
                parsed_lock_meta[meta_key] = (vals[0], vals[1], vals[2])

        contact_world = Vector(parsed_lock_meta["contact_world_xyz"])
        locked_ankle_world = Vector(parsed_lock_meta["locked_ankle_world_xyz"])
        target_rot_deg = parsed_lock_meta["target_rotation_deg"]  # type: ignore[assignment]
        ref_head = Vector(parsed_lock_meta["locked_foot_head_xyz"])
        ref_tail = Vector(parsed_lock_meta["locked_foot_tail_xyz"])
        ref_center = Vector(parsed_lock_meta["locked_foot_center_xyz"])
    else:
        locked_ankle_world = ik_obj.matrix_world.translation.copy()
        contact_world = None
        euler = ik_obj.matrix_world.to_euler("XYZ")
        target_rot_deg = (
            round(math.degrees(euler.x), 4),
            round(math.degrees(euler.y), 4),
            round(math.degrees(euler.z), 4),
        )

    ik_state = get_leg_ik_state(arm, side, update_scene=False, frame_resources=frame_resources)
    hip_world = ik_state["hip_world"]
    current_controller_world = ik_obj.matrix_world.translation.copy()
    current_foot_head_world = ik_state["foot_head_world"]
    current_foot_tail_world = ik_state["foot_tail_world"]
    current_foot_center_world = ik_state["foot_center_world"]
    current_foot_min_z = ik_state["foot_min_z"]

    hip_to_target_vec = locked_ankle_world - hip_world
    hip_to_target_dist = hip_to_target_vec.length
    horiz_offset = Vector((hip_to_target_vec.x, hip_to_target_vec.y, 0.0)).length

    # [INTRODUCED 2026-12-02T16:24:17+08:00]
    # TASK: 全身统一架构收敛 / 3-3
    # FUNCTION: get_foot_support_state
    # PURPOSE: Report reach against the current rest skeleton and knee limits.
    # REASON: Keep the effective support radius as a tracking diagnostic.
    # [INTRODUCED 2026-12-02T20:49:41+08:00]
    # TASK: 全身统一架构收敛 / 3-9
    # FUNCTION: get_foot_support_state
    # PURPOSE: Use the supplied knee specification in read-only support reach.
    # REASON: Retain the default model for independent support queries.
    from src.motion.joint_limits import compute_two_bone_reach_bounds

    if joint_model is None:
        from src.motion.joint_limits import DEFAULT_HUMANOID_ROM_MODEL

        joint_model = DEFAULT_HUMANOID_ROM_MODEL

    thigh_rest = arm.data.bones[f"thigh.{side}"]
    bones = arm.pose.bones if frame_resources is None else frame_resources["bones"]
    shin = bones[f"shin.{side}"]
    shin_rest = shin.bone
    world_basis = arm.matrix_world.to_3x3()
    native_x_limits = (shin.ik_min_x, shin.ik_max_x) if shin.use_ik_limit_x else None
    min_reach, max_reach = compute_two_bone_reach_bounds(
        (world_basis @ (thigh_rest.tail_local - thigh_rest.head_local)).length,
        (world_basis @ (shin_rest.tail_local - shin_rest.head_local)).length,
        joint_model.get_spec(shin.name),
        native_x_limits,
    )
    strictly_in_reach, is_reachable, reach_status = _classify_reach(hip_to_target_dist, min_reach, max_reach)
    ankle_target_error = (ik_state["ankle_world"] - locked_ankle_world).length

    # [INTRODUCED 2026-11-30T16:29:43+08:00]
    # TASK: 7D-5
    # FUNCTION: get_foot_support_state
    # PURPOSE: Keep actuator tracking and establishment-geometry drift as separate diagnostics.
    # REASON: Let ContactModel measure physical sole drift against the environment anchor.
    if is_locked:
        controller_drift = (current_controller_world - locked_ankle_world).length
        ankle_bone_drift = (current_foot_head_world - ref_head).length
        toe_bone_drift = (current_foot_tail_world - ref_tail).length
        mesh_center_drift = (current_foot_center_world - ref_center).length
        ankle_horiz_drift = Vector((
            current_foot_head_world.x - ref_head.x,
            current_foot_head_world.y - ref_head.y,
            0.0,
        )).length
    else:
        controller_drift = None
        ankle_bone_drift = None
        toe_bone_drift = None
        mesh_center_drift = None
        ankle_horiz_drift = None

    # [INTRODUCED 2026-12-01T13:04:38+08:00] TASK 7D-4. get_foot_support_state
    # Report the measured sole in the same local frame as the Bridge's physical contact.
    sole_world = ik_state["sole_world"]

    return {
        "side": side,
        "is_locked": is_locked,
        "contact_world": contact_world,
        "sole_world": sole_world,
        "actual_ankle_world": ik_state["ankle_world"],
        "ankle_target_world": locked_ankle_world,
        "pole_world": ik_state["pole_world"],
        "contact_error_m": (sole_world - contact_world).length if contact_world is not None else None,
        "locked_ankle_world": locked_ankle_world if is_locked else None,
        "target_rotation_deg": target_rot_deg,
        "hip_world": hip_world,
        "hip_to_target_dist": hip_to_target_dist,
        "horiz_offset_from_hip": horiz_offset,
        "max_leg_reach": max_reach,
        "max_effective_support_reach": max_reach + MAX_SUPPORT_DRIFT_TOLERANCE,
        "reach_margin_strict": max_reach - hip_to_target_dist,
        "strictly_in_reach": strictly_in_reach,
        "is_reachable": is_reachable and ankle_target_error <= MAX_SUPPORT_DRIFT_TOLERANCE,
        "reach_status": reach_status,
        "controller_world": current_controller_world,
        "foot_head_world": current_foot_head_world,
        "foot_tail_world": current_foot_tail_world,
        "foot_center_world": current_foot_center_world,
        "foot_min_z": current_foot_min_z,
        "controller_drift": controller_drift,
        "ankle_target_error": ankle_target_error,
        "ankle_bone_drift": ankle_bone_drift,
        "ankle_horiz_drift": ankle_horiz_drift,
        "toe_bone_drift": toe_bone_drift,
        "mesh_center_drift": mesh_center_drift,
        "knee_flexion_deg": ik_state["knee_flexion_deg"],
        "knee_forward_y": ik_state["knee_forward_y"],
    }
