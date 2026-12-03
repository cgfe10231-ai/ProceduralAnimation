"""Procedural two-bone leg IK and independent foot orientation control (Task 4C).

Builds on the existing 19-bone CharacterArmature and 13 rigidly-bound body parts from Task 4B:
- Creates dedicated Empty control objects for left/right foot IK targets (`FootIK.L`, `FootIK.R`)
  and knee pole targets (`KneePole.L`, `KneePole.R`) parented to `CharacterRoot`.
- Configures Blender native `IK` constraints (`chain_count = 2`) on `shin.L` and `shin.R`
  so `thigh` + `shin` form a deterministic two-bone IK chain per leg.
- Configures knee flexion limits, pre-bend solver hints, and forward (+Y) pole targets
  with matched `pole_angle` to prevent backward knee bending or twisting/flipping.
- Decouples `foot.L` and `foot.R` rotation from shin IK rotation via `use_inherit_rotation = False`
  and full native world-to-world `COPY_ROTATION` constraints targeting `FootIK.L` / `FootIK.R`.
  The controls consume absolute world foot-bone orientations, including the neutral rest orientation.
- Provides a world-coordinate programmatic API (`set_foot_ik_target`, `reset_leg_ik`, `get_leg_ik_state`)
  with explicit orientation and knee Pole plus reach and ground diagnostics.
"""

import copy
import math
from numbers import Real
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Sequence, Tuple

import bpy
from mathutils import Euler, Matrix, Vector

from src.character.builder import world_min_z
from src.rig.pose import _resolve_bound_body_part, _resolve_rig_root
from src.rig.transform_utils import (
    compute_effective_parent_matrix,
    validate_effective_parent_transform,
    world_to_local_position,
    world_to_local_rotation,
)

if TYPE_CHECKING:
    from src.motion.joint_limits import JointModel

IK_TARGET_NAMES: Dict[str, str] = {"L": "FootIK.L", "R": "FootIK.R"}
POLE_TARGET_NAMES: Dict[str, str] = {"L": "KneePole.L", "R": "KneePole.R"}
IK_CONSTRAINT_NAMES: Dict[str, str] = {"L": "LegIK.L", "R": "LegIK.R"}
FOOT_ROT_CONSTRAINT_NAMES: Dict[str, str] = {"L": "FootRotation.L", "R": "FootRotation.R"}
# [INTRODUCED 2026-11-27T17:09:00+08:00]
# CONSTANT: FOOT_LOCK_METADATA_KEYS
# PURPOSE: Immutable tuple defining the seven FootIK runtime lock snapshot custom property keys (excluding is_locked) shared between ik.py and foot_contact.py.
# REASON: TASK 11-A (FIND-R3-03) — unify snapshot, rollback, setup, reset, unlock, and relock metadata schema without duplicating key lists or adding state.
FOOT_LOCK_METADATA_KEYS: Tuple[str, ...] = (
    "contact_world_xyz",
    "locked_ankle_world_xyz",
    "target_rotation_deg",
    "locked_foot_head_xyz",
    "locked_foot_tail_xyz",
    "locked_foot_center_xyz",
    "locked_foot_min_z",
)

# Exact segment geometry from Task 4A/4B (meters)
HIP_X_OFFSET: float = 0.11
HIP_REST_Z: float = 0.89
KNEE_REST_Z: float = 0.47
ANKLE_REST_Z: float = 0.07
THIGH_LENGTH: float = 0.42
SHIN_LENGTH: float = 0.40
# Historical compatibility values. Production reach is derived from the current rig and JointModel.
MAX_LEG_REACH: float = THIGH_LENGTH + SHIN_LENGTH  # 0.82 m
MIN_LEG_REACH: float = 0.16  # Safe minimum distance from hip to ankle avoiding self-folding
POLE_FORWARD_OFFSET: float = 0.65  # Meters forward (+Y) of the leg plane


def _resolve_armature(armature_obj: Optional[bpy.types.Object] = None) -> bpy.types.Object:
    if armature_obj is None:
        armature_obj = bpy.data.objects.get("CharacterArmature")
    if armature_obj is None or armature_obj.type != "ARMATURE":
        raise RuntimeError("Valid CharacterArmature object not found")
    return armature_obj


# [INTRODUCED 2026-12-03T15:38:02+08:00] TASK: 全身统一架构收敛 / 6-1
# _resolve_bound_leg_controller checks a single controller role and its bound object
# so setup cannot reuse an unowned object or a control borrowed by another rig.
def _resolve_bound_leg_controller(
    arm: bpy.types.Object,
    side: str,
    name: str,
    field: str,
    bound: Optional[bpy.types.Object],
    *,
    allow_missing: bool,
    original: Optional[bpy.types.Object] = None,
    original_ptr: Optional[int] = None,
) -> Optional[bpy.types.Object]:
    from src.scene_transaction_integrity.layer3 import (
        _controller_is_borrowed_by_other_armature,
        _find_live_object_by_identity,
    )

    registered = bpy.data.objects.get(name) if original is None else original
    if registered is None and bound is None:
        if allow_missing:
            return None
        raise RuntimeError(f"Required leg controller is missing: {name}")

    if (
        registered is None
        or bound is None
        or registered.type != "EMPTY"
        or registered.name != name
        or bound != registered
        or int(bound.as_pointer()) != int(registered.as_pointer())
        or (original_ptr is not None and int(bound.as_pointer()) != original_ptr)
    ):
        raise RuntimeError(f"Leg controller binding is unverified: {name}")

    ptr = int(bound.as_pointer())
    if (
        ptr <= 0
        or _find_live_object_by_identity(bound, ptr) is None
        or _controller_is_borrowed_by_other_armature(arm, bound, (side, field))
    ):
        raise RuntimeError(f"Leg controller ownership is unverified: {name}")
    return bound


# [INTRODUCED 2026-12-03T15:38:02+08:00] TASK: 全身统一架构收敛 / 6-1
# _resolve_leg_side_controls checks the managed IK and rotation constraints together
# so a foot rotation target must belong to the same native chain.
def _resolve_leg_side_controls(
    arm: bpy.types.Object,
    side: str,
    *,
    allow_missing: bool,
    frame_resources: Optional[Dict[str, Any]] = None,
) -> Dict[str, bpy.types.Object]:
    shin_name, foot_name = f"shin.{side}", f"foot.{side}"
    shin = arm.pose.bones.get(shin_name)
    foot = arm.pose.bones.get(foot_name)
    ik_name, rot_name = IK_CONSTRAINT_NAMES[side], FOOT_ROT_CONSTRAINT_NAMES[side]
    ik_con = shin.constraints.get(ik_name) if shin is not None else None
    rot_con = foot.constraints.get(rot_name) if foot is not None else None
    if ik_con is not None and ik_con.type != "IK":
        raise RuntimeError(f"Unexpected leg IK constraint type: {side}")
    if rot_con is not None and rot_con.type != "COPY_ROTATION":
        raise RuntimeError(f"Unexpected foot rotation constraint type: {side}")
    if not allow_missing and (ik_con is None or rot_con is None):
        raise RuntimeError(f"Leg constraints are not initialized: {side}")
    if frame_resources is not None:
        for key, con in (((shin_name, ik_name), ik_con), ((foot_name, rot_name), rot_con)):
            if (
                con is None
                or con != frame_resources["constraints"][key]
                or int(con.as_pointer()) != frame_resources["pointers"]["constraints"][key]
            ):
                raise RuntimeError(f"Leg constraint identity changed: {key}")

    controls = {}
    for name, field in (
        (IK_TARGET_NAMES[side], "target"),
        (POLE_TARGET_NAMES[side], "pole_target"),
    ):
        bound = getattr(ik_con, field) if ik_con is not None else None
        original = frame_resources["leg_controls"][name] if frame_resources is not None else None
        original_ptr = frame_resources["pointers"]["leg_controls"][name] if frame_resources is not None else None
        if frame_resources is not None and (original is None or original_ptr is None):
            raise RuntimeError(f"Original frame control is missing: {name}")
        obj = _resolve_bound_leg_controller(
            arm, side, name, field, bound, allow_missing=allow_missing,
            original=original, original_ptr=original_ptr,
        )
        if obj is not None:
            controls[name] = original if original is not None else obj

    foot_target = controls.get(IK_TARGET_NAMES[side])
    rot_target = rot_con.target if rot_con is not None else None
    if rot_target is not None:
        if (
            foot_target is None
            or rot_target != foot_target
            or int(rot_target.as_pointer()) != int(foot_target.as_pointer())
        ):
            raise RuntimeError(f"Foot rotation binding is unverified: {side}")
    elif not allow_missing:
        raise RuntimeError(f"Foot rotation target is missing: {side}")
    return controls


# [INTRODUCED 2026-12-03T14:56:51+08:00] TASK: 全身统一架构收敛 / 6-1 | _resolve_leg_controls verifies live constraint bindings and ownership before callers use leg controllers.
# [UPDATED 2026-12-03T15:38:02+08:00] TASK: 全身统一架构收敛 / 6-1
# _resolve_leg_controls verifies the armature and assembles each requested side.
def _resolve_leg_controls(
    arm: bpy.types.Object,
    *,
    allow_missing: bool = False,
    side: Optional[str] = None,
    frame_resources: Optional[Dict[str, Any]] = None,
) -> Dict[str, bpy.types.Object]:
    """Read the armature's verified leg controller bindings."""
    from src.scene_transaction_integrity.layer3 import _find_live_object_by_identity

    if side is not None and side not in ("L", "R"):
        raise ValueError(f"Invalid leg side: {side!r}")
    arm_ptr = int(arm.as_pointer())
    if (
        arm.type != "ARMATURE"
        or arm_ptr <= 0
        or _find_live_object_by_identity(arm, arm_ptr) is None
    ):
        raise RuntimeError("Leg controller Armature identity is unverified")
    if frame_resources is not None and (
        arm != frame_resources["arm"] or arm_ptr != frame_resources["arm_ptr"]
    ):
        raise RuntimeError("Leg controller Armature differs from selected frame resources")

    controls = {}
    for current_side in (side,) if side is not None else ("L", "R"):
        controls.update(_resolve_leg_side_controls(
            arm, current_side, allow_missing=allow_missing, frame_resources=frame_resources,
        ))
    return controls


def _ensure_character_collection() -> bpy.types.Collection:
    scene = bpy.context.scene
    col = bpy.data.collections.get("Character")
    if col is None:
        col = bpy.data.collections.new("Character")
        scene.collection.children.link(col)
    return col


def _get_or_create_empty(
    name: str,
    display_type: str,
    display_size: float,
    parent: Optional[bpy.types.Object],
    collection: bpy.types.Collection,
    *,
    existing_obj: Optional[bpy.types.Object],
) -> bpy.types.Object:
    # [UPDATED 2026-12-03T14:56:51+08:00] TASK: 全身统一架构收敛 / 6-1
    # _get_or_create_empty rechecks the selected identity before editing the object.
    obj = existing_obj
    registered = bpy.data.objects.get(name)

    if obj is None:
        if registered is not None:
            raise RuntimeError(
                f"Unverified existing leg controller: {name}"
            )
    elif (
        registered is None
        or obj.type != "EMPTY"
        or registered != obj
        or int(registered.as_pointer()) != int(obj.as_pointer())
    ):
        raise RuntimeError(
            f"Leg controller identity changed before setup: {name}"
        )

    if obj is None:
        obj = bpy.data.objects.new(name, None)
        collection.objects.link(obj)
    elif obj.name not in collection.objects:
        collection.objects.link(obj)

    obj.empty_display_type = display_type
    obj.empty_display_size = display_size
    obj.rotation_mode = "XYZ"

    if parent is not None:
        obj.parent = parent
        obj.matrix_parent_inverse = Matrix.Identity(4)
    else:
        if obj.parent is not None:
            obj.parent = None
            obj.matrix_parent_inverse = Matrix.Identity(4)

    return obj


def setup_leg_ik(
    armature_obj: Optional[bpy.types.Object] = None,
    *,
    joint_model: Optional["JointModel"] = None,
) -> Dict[str, bpy.types.Object]:
    """Configure native Blender two-bone IK chains, knee pole targets, and foot orientation controls."""
    # [INTRODUCED 2026-12-02T16:12:12+08:00]
    # TASK: 全身统一架构收敛 / 3-2
    # FUNCTION: setup_leg_ik
    # PURPOSE: Load the default JointModel at leg setup time.
    # REASON: Read the anatomical knee bounds without introducing a module-level import cycle.
    # [INTRODUCED 2026-12-02T20:49:12+08:00]
    # TASK: 全身统一架构收敛 / 3-9
    # FUNCTION: setup_leg_ik
    # PURPOSE: Resolve the native knee limits from the supplied joint model.
    # REASON: Retain lazy default resolution for independent setup calls.
    if joint_model is None:
        from src.motion.joint_limits import DEFAULT_HUMANOID_ROM_MODEL

        joint_model = DEFAULT_HUMANOID_ROM_MODEL

    arm = _resolve_armature(armature_obj)
    # [UPDATED 2026-12-03T14:56:51+08:00] TASK: 全身统一架构收敛 / 6-1
    # setup_leg_ik checks both sides before changing any controller or constraint.
    existing_controls = _resolve_leg_controls(
        arm, allow_missing=True
    )
    root_obj = _resolve_rig_root(arm, allow_unparented=True)
    collection = _ensure_character_collection()

    # Synchronize scene graph to evaluate CharacterRoot world matrix
    bpy.context.view_layer.update()
    root_mat = root_obj.matrix_world.copy() if root_obj is not None else Matrix.Identity(4)
    root_rot = root_mat.to_euler("XYZ")

    controls: Dict[str, bpy.types.Object] = {}

    for side, sign in (("L", -1.0), ("R", 1.0)):
        ik_name = IK_TARGET_NAMES[side]
        pole_name = POLE_TARGET_NAMES[side]
        ik_obj = _get_or_create_empty(
            name=ik_name,
            display_type="CUBE",
            display_size=0.05,
            parent=None,
            collection=collection,
            existing_obj=existing_controls.get(ik_name),
        )
        pole_obj = _get_or_create_empty(
            name=pole_name,
            display_type="SPHERE",
            display_size=0.04,
            parent=None,
            collection=collection,
            existing_obj=existing_controls.get(pole_name),
        )

        # Explicitly ensure existing parented objects are unparented
        if ik_obj.parent is not None:
            ik_obj.parent = None
            ik_obj.matrix_parent_inverse = Matrix.Identity(4)
        if pole_obj.parent is not None:
            pole_obj.parent = None
            pole_obj.matrix_parent_inverse = Matrix.Identity(4)

        # Set neutral rest positions transformed to World space
        ik_local = Vector((sign * HIP_X_OFFSET, 0.0, ANKLE_REST_Z))
        pole_local = Vector((sign * HIP_X_OFFSET, POLE_FORWARD_OFFSET, KNEE_REST_Z))

        ik_obj.location = root_mat @ ik_local
        # [MODIFIED 2026-12-03T00:42:00+08:00] TASK：全身统一架构收敛 / 5-3
        # setup_leg_ik initializes the absolute FootIK command from the neutral world foot bone.
        ik_obj.rotation_euler = (
            arm.matrix_world
            @ arm.data.bones[f"foot.{side}"].matrix_local
        ).to_euler("XYZ")
        ik_obj["is_locked"] = False
        # [INTRODUCED 2026-11-27T17:09:00+08:00]
        # BLOCK: setup_leg_ik lock metadata cleanup
        # PURPOSE: Delete any pre-existing FootLock snapshot metadata keys on FootIK.<side> when setup_leg_ik resets lock state to False.
        # REASON: TASK 11-A (FIND-R3-03) — prevent stale lock snapshot properties from surviving controller re-initialization.
        for meta_key in FOOT_LOCK_METADATA_KEYS:
            if meta_key in ik_obj:
                del ik_obj[meta_key]

        pole_obj.location = root_mat @ pole_local
        pole_obj.rotation_euler = root_rot

        controls[ik_name] = ik_obj
        controls[pole_name] = pole_obj

        # Configure IK joint properties on thigh and shin
        p_thigh = arm.pose.bones[f"thigh.{side}"]
        p_shin = arm.pose.bones[f"shin.{side}"]
        p_foot = arm.pose.bones[f"foot.{side}"]

        # Lock non-sagittal knee axes and restrict knee to anatomical flexion only (local -X)
        p_shin.lock_ik_x = False
        p_shin.lock_ik_y = True
        p_shin.lock_ik_z = True
        p_shin.use_ik_limit_x = True
        # [INTRODUCED 2026-12-02T16:12:12+08:00]
        # TASK: 全身统一架构收敛 / 3-2
        # FUNCTION: setup_leg_ik
        # PURPOSE: Configure native X limits from the corresponding knee specification.
        # REASON: Retire independent knee angle constants.
        shin_spec = joint_model.get_spec(p_shin.name)
        p_shin.ik_min_x = shin_spec.min_rad[0]
        p_shin.ik_max_x = shin_spec.max_rad[0]

        p_thigh.lock_ik_x = False
        p_thigh.lock_ik_y = False
        p_thigh.lock_ik_z = False

        # [UPDATED 2026-12-03T14:56:51+08:00] TASK: 全身统一架构收敛 / 6-1
        # setup_leg_ik replaces only the managed constraint to preserve unrelated constraints.
        existing_ik = p_shin.constraints.get(
            IK_CONSTRAINT_NAMES[side]
        )
        if existing_ik is not None:
            p_shin.constraints.remove(existing_ik)

        ik_con = p_shin.constraints.new(type="IK")
        ik_con.name = IK_CONSTRAINT_NAMES[side]
        ik_con.target = ik_obj
        ik_con.pole_target = pole_obj
        ik_con.chain_count = 2
        ik_con.use_tail = True
        ik_con.use_stretch = False
        # Bone +X points to World +X, Bone +Y points down (0,0,-1), Bone +Z points to World +Y (Forward).
        # Rotating +X by +90 deg around Bone +Y (0,0,-1) aligns with World +Y (Pole Target direction).
        ik_con.pole_angle = math.radians(90.0)

        # Decouple foot orientation from shin IK rotation so foot stays level by default
        arm.data.bones[f"foot.{side}"].use_inherit_rotation = False
        existing_rotation = p_foot.constraints.get(
            FOOT_ROT_CONSTRAINT_NAMES[side]
        )
        if existing_rotation is not None:
            p_foot.constraints.remove(existing_rotation)

        rot_con = p_foot.constraints.new(type="COPY_ROTATION")
        rot_con.name = FOOT_ROT_CONSTRAINT_NAMES[side]
        rot_con.target = ik_obj
        rot_con.target_space = "WORLD"
        # [MODIFIED 2026-12-03T00:42:00+08:00] TASK：全身统一架构收敛 / 5-3
        # setup_leg_ik applies the absolute FootIK command directly in world space.
        rot_con.owner_space = "WORLD"
        rot_con.mix_mode = "REPLACE"

    bpy.context.view_layer.update()

    # Auto-verify whether pole_angle = +90 deg or -90 deg aligns bone +X with World +X
    p_thigh_l = arm.pose.bones["thigh.L"]
    thigh_world_x = (arm.matrix_world.to_3x3() @ p_thigh_l.matrix.to_3x3() @ Vector((1.0, 0.0, 0.0))).normalized()
    if thigh_world_x.x < 0.5:
        for side in ("L", "R"):
            p_shin = arm.pose.bones[f"shin.{side}"]
            ik_con = p_shin.constraints[IK_CONSTRAINT_NAMES[side]]
            ik_con.pole_angle = math.radians(-90.0)
        bpy.context.view_layer.update()

    print("[IK] Configured two-bone leg IK constraints, knee poles, and foot rotation controls for L/R")
    return controls


def reset_leg_ik(armature_obj: Optional[bpy.types.Object] = None) -> None:
    """Reset both legs and IK/Pole targets to the neutral grounded standing pose."""
    arm = _resolve_armature(armature_obj)
    # [UPDATED 2026-12-03T14:56:51+08:00] TASK: 全身统一架构收敛 / 6-1
    # reset_leg_ik uses verified bound controls and permits genuinely absent controls.
    controls = _resolve_leg_controls(
        arm, allow_missing=True
    )
    root_obj = _resolve_rig_root(arm, allow_unparented=True)
    bpy.context.view_layer.update()
    root_mat = root_obj.matrix_world.copy() if root_obj is not None else Matrix.Identity(4)
    root_rot = root_mat.to_euler("XYZ")

    for side, sign in (("L", -1.0), ("R", 1.0)):
        ik_obj = controls.get(IK_TARGET_NAMES[side])
        pole_obj = controls.get(POLE_TARGET_NAMES[side])
        if ik_obj is not None:
            ik_obj["is_locked"] = False
            # [INTRODUCED 2026-11-27T17:09:00+08:00]
            # BLOCK: reset_leg_ik lock metadata cleanup
            # PURPOSE: Delete the seven FootLock snapshot metadata keys on FootIK.<side> when resetting leg IK to neutral unlocked state.
            # REASON: TASK 11-A (FIND-R3-03) — close stale lock snapshot retention after leg IK reset while preserving reset signature and behavior.
            for meta_key in FOOT_LOCK_METADATA_KEYS:
                if meta_key in ik_obj:
                    del ik_obj[meta_key]
            if ik_obj.parent is not None:
                ik_obj.parent = None
                ik_obj.matrix_parent_inverse = Matrix.Identity(4)
            ik_local = Vector((sign * HIP_X_OFFSET, 0.0, ANKLE_REST_Z))
            ik_obj.location = root_mat @ ik_local
            # [MODIFIED 2026-12-03T00:42:00+08:00] TASK：全身统一架构收敛 / 5-3
            # reset_leg_ik restores the same neutral world foot orientation used by setup_leg_ik.
            ik_obj.rotation_euler = (
                arm.matrix_world
                @ arm.data.bones[f"foot.{side}"].matrix_local
            ).to_euler("XYZ")
        if pole_obj is not None:
            if pole_obj.parent is not None:
                pole_obj.parent = None
                pole_obj.matrix_parent_inverse = Matrix.Identity(4)
            pole_local = Vector((sign * HIP_X_OFFSET, POLE_FORWARD_OFFSET, KNEE_REST_Z))
            pole_obj.location = root_mat @ pole_local
            pole_obj.rotation_euler = root_rot

    bpy.context.view_layer.update()


# [INTRODUCED 2026-11-27T17:20:00+08:00]
# FUNCTION: get_leg_ik_state
# PURPOSE: Add keyword-only update_scene: bool = True gate so callers performing pure read-only queries can read already-evaluated scene state without forcing view_layer.update().
# REASON: TASK 11-B (FIND-R3-04) — eliminate hidden scene dependency-graph refresh side effects during pure foot support queries while preserving historical default behavior.
def get_leg_ik_state(
    armature_obj: Optional[bpy.types.Object],
    side: str,
    *,
    update_scene: bool = True,
    frame_resources: Optional[Dict[str, Any]] = None,
) -> dict:
    """Inspect current world-space IK positions, target error, knee bend, and foot grounding."""
    side = side.upper()
    if side not in ("L", "R"):
        raise ValueError(f"Invalid leg side '{side}', expected 'L' or 'R'")

    arm = _resolve_armature(armature_obj)
    # [UPDATED 2026-12-03T14:56:51+08:00] TASK: 全身统一架构收敛 / 6-1
    # get_leg_ik_state reads the verified controls driving this armature.
    controls = _resolve_leg_controls(arm, side=side, frame_resources=frame_resources)
    foot_mesh = _resolve_bound_body_part(
        arm, f"Foot_{side}", original=frame_resources["foot_meshes"][side] if frame_resources is not None else None,
    )
    if update_scene:
        bpy.context.view_layer.update()

    bones = arm.pose.bones if frame_resources is None else frame_resources["bones"]
    p_thigh = bones[f"thigh.{side}"]
    p_shin = bones[f"shin.{side}"]
    p_foot = bones[f"foot.{side}"]
    ik_obj = controls[IK_TARGET_NAMES[side]]
    pole_obj = controls[POLE_TARGET_NAMES[side]]

    hip_world = arm.matrix_world @ p_thigh.head
    knee_world = arm.matrix_world @ p_shin.head
    ankle_world = arm.matrix_world @ p_shin.tail
    foot_head_world = arm.matrix_world @ p_foot.head
    foot_tail_world = arm.matrix_world @ p_foot.tail
    target_world = ik_obj.matrix_world.translation.copy()
    pole_world = pole_obj.matrix_world.translation.copy()

    # Compute knee forward (+Y) offset relative to the hip -> ankle line segment
    hip_to_ankle = ankle_world - hip_world
    if hip_to_ankle.length > 1e-6:
        t = max(0.0, min(1.0, (knee_world - hip_world).dot(hip_to_ankle) / hip_to_ankle.length_squared))
        line_pt = hip_world + t * hip_to_ankle
        knee_forward_y = knee_world.y - line_pt.y
    else:
        knee_forward_y = knee_world.y - hip_world.y

    # Compute interior angle at the knee (180 deg = straight, < 180 deg = flexed)
    v_thigh = (hip_world - knee_world).normalized()
    v_shin = (ankle_world - knee_world).normalized()
    cos_angle = max(-1.0, min(1.0, v_thigh.dot(v_shin)))
    knee_interior_deg = math.degrees(math.acos(cos_angle))
    knee_flexion_deg = 180.0 - knee_interior_deg

    # [INTRODUCED 2026-12-01T17:23:35+08:00] TASK 7D-4. get_leg_ik_state
    # Measure the anatomical sole separately from the native IK ankle endpoint.
    from src.motion.contact_model import DEFAULT_LIMB_LOCAL_ANCHORS

    sole_world = arm.matrix_world @ p_foot.matrix @ Vector(DEFAULT_LIMB_LOCAL_ANCHORS[f"foot_{side}"])
    target_error = (ankle_world - target_world).length
    foot_min_z = world_min_z(foot_mesh)

    return {
        "side": side,
        "hip_world": hip_world,
        "knee_world": knee_world,
        "ankle_world": ankle_world,
        "sole_world": sole_world,
        "foot_head_world": foot_head_world,
        "foot_tail_world": foot_tail_world,
        "target_world": target_world,
        "pole_world": pole_world,
        "target_error": target_error,
        "knee_forward_y": knee_forward_y,
        "knee_flexion_deg": knee_flexion_deg,
        "foot_min_z": foot_min_z,
        "foot_center_world": foot_mesh.matrix_world.translation.copy(),
    }


_LEG_BONES_6: Tuple[str, ...] = (
    "thigh.L", "thigh.R",
    "shin.L", "shin.R",
    "foot.L", "foot.R",
)
_LEG_CTRLS_4: Tuple[str, ...] = (
    "FootIK.L", "FootIK.R",
    "KneePole.L", "KneePole.R",
)


# Backward-compatible alias for shared transform validation (Task 10-A / 09-B)
_validate_effective_parent_transform = validate_effective_parent_transform


def _snapshot_leg_rig_state(
    arm: bpy.types.Object, *, frame_resources: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, dict], Dict[str, dict]]:
    """Capture full pre-commit state of the 4 leg controllers and 6 leg pose bones."""
    # [UPDATED 2026-12-03T14:56:51+08:00] TASK: 全身统一架构收敛 / 6-1
    # _snapshot_leg_rig_state records original identities so rollback cannot target replacements.
    controls = _resolve_leg_controls(arm, frame_resources=frame_resources)
    bones = arm.pose.bones if frame_resources is None else frame_resources["bones"]
    ctrl_snap: Dict[str, dict] = {}
    for name in _LEG_CTRLS_4:
        obj = controls[name]
        if obj is not None:
            ctrl_snap[name] = {
                "ref": obj,
                "ptr": int(obj.as_pointer()),
                "parent": obj.parent,
                "parent_ptr": (
                    int(obj.parent.as_pointer())
                    if obj.parent is not None
                    else None
                ),
                "matrix_parent_inverse": obj.matrix_parent_inverse.copy(),
                "location": obj.location.copy(),
                "rotation_mode": obj.rotation_mode,
                "rotation_euler": obj.rotation_euler.copy(),
                "rotation_quaternion": obj.rotation_quaternion.copy(),
                "rotation_axis_angle": tuple(obj.rotation_axis_angle),
                "scale": obj.scale.copy(),
                "delta_location": obj.delta_location.copy(),
                "delta_rotation_euler": obj.delta_rotation_euler.copy(),
                "delta_rotation_quaternion": obj.delta_rotation_quaternion.copy(),
                "delta_scale": obj.delta_scale.copy(),
                "has_is_locked": "is_locked" in obj,
                "is_locked": obj.get("is_locked"),
                "matrix_world": obj.matrix_world.copy(),
            }
            # [INTRODUCED 2026-11-27T17:09:00+08:00]
            # BLOCK: _snapshot_leg_rig_state FootIK 7-key metadata capture
            # PURPOSE: Capture per-key existence flags and detached Python values for FOOT_LOCK_METADATA_KEYS on FootIK.L/R without holding Blender IDPropertyArray aliases or unrelated custom properties.
            # REASON: TASK 11-A (FIND-R3-03) — preserve 09-B-4 unlock failure rollback contract when unlock_foot_contact deletes lock metadata inside Phase B.
            if name in (IK_TARGET_NAMES["L"], IK_TARGET_NAMES["R"]):
                meta_presence: Dict[str, bool] = {}
                meta_values: Dict[str, Any] = {}
                for meta_key in FOOT_LOCK_METADATA_KEYS:
                    present = meta_key in obj
                    meta_presence[meta_key] = present
                    if present:
                        raw_val = obj[meta_key]
                        if hasattr(raw_val, "to_list"):
                            meta_values[meta_key] = tuple(raw_val.to_list())
                        elif isinstance(raw_val, (list, tuple)):
                            meta_values[meta_key] = tuple(raw_val)
                        elif isinstance(raw_val, (bool, int, float, str, type(None))):
                            meta_values[meta_key] = raw_val
                        else:
                            meta_values[meta_key] = copy.deepcopy(raw_val)
                ctrl_snap[name]["lock_metadata_presence"] = meta_presence
                ctrl_snap[name]["lock_metadata_values"] = meta_values

    bone_snap: Dict[str, dict] = {}
    for name in _LEG_BONES_6:
        p_bone = bones[name]
        bone_snap[name] = {
            "ref": p_bone,
            "ptr": int(p_bone.as_pointer()),
            "rotation_mode": p_bone.rotation_mode,
            "location": p_bone.location.copy(),
            "rotation_euler": p_bone.rotation_euler.copy(),
            "rotation_quaternion": p_bone.rotation_quaternion.copy(),
            "rotation_axis_angle": tuple(p_bone.rotation_axis_angle),
            "scale": p_bone.scale.copy(),
            "matrix_basis": p_bone.matrix_basis.copy(),
            "matrix": p_bone.matrix.copy(),
        }

    return ctrl_snap, bone_snap


def _rollback_leg_rig_state(
    arm: bpy.types.Object,
    ctrl_snap: Dict[str, dict],
    bone_snap: Dict[str, dict],
    primary_exc: Exception,
) -> None:
    """Restore rig state from snapshot and verify atomicity. Re-raises or raises RuntimeError."""
    try:
        # [UPDATED 2026-12-03T14:56:51+08:00] TASK: 全身统一架构收敛 / 6-1
        # _rollback_leg_rig_state verifies all original resources before the first restore write.
        from src.scene_transaction_integrity.layer3 import _find_live_object_by_identity

        controls = _resolve_leg_controls(arm)
        if controls.keys() != ctrl_snap.keys():
            raise RuntimeError("Leg controller identities changed before rollback")
        for name, snap in ctrl_snap.items():
            obj = controls[name]
            if obj != snap["ref"] or int(obj.as_pointer()) != snap["ptr"]:
                raise RuntimeError(f"Controller '{name}' identity changed before rollback")
            parent = snap["parent"]
            if parent is not None and (
                int(parent.as_pointer()) != snap["parent_ptr"]
                or _find_live_object_by_identity(parent, snap["parent_ptr"]) is None
            ):
                raise RuntimeError(f"Controller '{name}' original parent identity changed before rollback")
        for name, snap in bone_snap.items():
            p_bone = arm.pose.bones.get(name)
            if p_bone is None or p_bone != snap["ref"] or int(p_bone.as_pointer()) != snap["ptr"]:
                raise RuntimeError(f"Pose bone '{name}' identity changed before rollback")

        # Restore pose bones
        for name, snap in bone_snap.items():
            p_bone = snap["ref"]
            if p_bone is not None:
                p_bone.rotation_mode = snap["rotation_mode"]
                p_bone.location = snap["location"].copy()
                p_bone.rotation_euler = snap["rotation_euler"].copy()
                p_bone.rotation_quaternion = snap["rotation_quaternion"].copy()
                p_bone.rotation_axis_angle = snap["rotation_axis_angle"]
                p_bone.scale = snap["scale"].copy()
                p_bone.matrix_basis = snap["matrix_basis"].copy()

        # Restore controllers
        for name, snap in ctrl_snap.items():
            obj = snap["ref"]
            if obj is not None:
                obj.parent = snap["parent"]
                obj.matrix_parent_inverse = snap["matrix_parent_inverse"].copy()
                obj.rotation_mode = snap["rotation_mode"]
                obj.location = snap["location"].copy()
                obj.rotation_euler = snap["rotation_euler"].copy()
                obj.rotation_quaternion = snap["rotation_quaternion"].copy()
                obj.rotation_axis_angle = snap["rotation_axis_angle"]
                obj.scale = snap["scale"].copy()
                obj.delta_location = snap["delta_location"].copy()
                obj.delta_rotation_euler = snap["delta_rotation_euler"].copy()
                obj.delta_rotation_quaternion = snap["delta_rotation_quaternion"].copy()
                obj.delta_scale = snap["delta_scale"].copy()
                if snap["has_is_locked"]:
                    obj["is_locked"] = snap["is_locked"]
                elif "is_locked" in obj:
                    del obj["is_locked"]
                # [INTRODUCED 2026-11-27T17:09:00+08:00]
                # BLOCK: _rollback_leg_rig_state FootIK 7-key metadata restore
                # PURPOSE: Restore exact pre-transaction existence and values of FOOT_LOCK_METADATA_KEYS on FootIK.L/R without fabricating defaults for originally missing keys or altering unrelated custom properties.
                # REASON: TASK 11-A (FIND-R3-03) — guarantee atomic rollback after Phase B metadata deletion failures.
                if "lock_metadata_presence" in snap:
                    meta_presence = snap["lock_metadata_presence"]
                    meta_values = snap["lock_metadata_values"]
                    for meta_key in FOOT_LOCK_METADATA_KEYS:
                        if meta_presence[meta_key]:
                            saved_val = meta_values[meta_key]
                            if isinstance(saved_val, tuple):
                                obj[meta_key] = saved_val
                            elif isinstance(saved_val, list):
                                obj[meta_key] = tuple(saved_val)
                            elif isinstance(saved_val, (bool, int, float, str, type(None))):
                                obj[meta_key] = saved_val
                            else:
                                obj[meta_key] = copy.deepcopy(saved_val)
                        elif meta_key in obj:
                            del obj[meta_key]

        bpy.context.view_layer.update()

        # Verify restored state for all controllers (all fields from snapshot)
        controls = _resolve_leg_controls(arm)
        if controls.keys() != ctrl_snap.keys():
            raise RuntimeError("Leg controller identities changed after rollback")
        for name, snap in ctrl_snap.items():
            obj = snap["ref"]
            if controls[name] != obj or int(controls[name].as_pointer()) != snap["ptr"]:
                raise RuntimeError(f"Controller '{name}' identity changed after rollback")

            diff = max(abs(obj.matrix_world[r][c] - snap["matrix_world"][r][c]) for r in range(4) for c in range(4))
            if diff > 1e-4:
                raise RuntimeError(f"Controller '{name}' rollback verification failed with matrix_world diff {diff:.6e} > 1e-4")

            loc_diff = (obj.location - snap["location"]).length
            if loc_diff > 1e-6:
                raise RuntimeError(f"Controller '{name}' rollback verification failed: location modified (diff={loc_diff:.6e})")

            if obj.rotation_mode != snap["rotation_mode"]:
                raise RuntimeError(f"Controller '{name}' rollback verification failed: rotation_mode modified")

            euler_diff = max(abs(obj.rotation_euler[i] - snap["rotation_euler"][i]) for i in range(3))
            if euler_diff > 1e-6:
                raise RuntimeError(f"Controller '{name}' rollback verification failed: rotation_euler modified (diff={euler_diff:.6e})")

            quat_diff = max(abs(obj.rotation_quaternion[i] - snap["rotation_quaternion"][i]) for i in range(4))
            if quat_diff > 1e-6:
                raise RuntimeError(f"Controller '{name}' rollback verification failed: rotation_quaternion modified (diff={quat_diff:.6e})")

            axis_angle_diff = max(abs(obj.rotation_axis_angle[i] - snap["rotation_axis_angle"][i]) for i in range(4))
            if axis_angle_diff > 1e-6:
                raise RuntimeError(f"Controller '{name}' rollback verification failed: rotation_axis_angle modified (diff={axis_angle_diff:.6e})")

            scale_diff = (obj.scale - snap["scale"]).length
            if scale_diff > 1e-6:
                raise RuntimeError(f"Controller '{name}' rollback verification failed: scale modified (diff={scale_diff:.6e})")

            parent = obj.parent
            if parent != snap["parent"] or (
                parent is not None
                and (
                    int(parent.as_pointer()) != snap["parent_ptr"]
                    or _find_live_object_by_identity(snap["parent"], snap["parent_ptr"]) is None
                )
            ):
                raise RuntimeError(f"Controller '{name}' rollback verification failed: parent modified")

            mpi_diff = max(abs(obj.matrix_parent_inverse[r][c] - snap["matrix_parent_inverse"][r][c]) for r in range(4) for c in range(4))
            if mpi_diff > 1e-4:
                raise RuntimeError(f"Controller '{name}' rollback verification failed with matrix_parent_inverse diff {mpi_diff:.6e} > 1e-4")

            if ("is_locked" in obj) != snap["has_is_locked"]:
                raise RuntimeError(f"Controller '{name}' rollback verification failed: has_is_locked modified")

            if obj.get("is_locked") != snap["is_locked"]:
                raise RuntimeError(f"Controller '{name}' rollback verification failed: is_locked value modified")

            # [INTRODUCED 2026-11-27T17:09:00+08:00]
            # BLOCK: _rollback_leg_rig_state FootIK 7-key metadata verification
            # PURPOSE: Verify both exact existence and detached value equality for all 7 FOOT_LOCK_METADATA_KEYS on FootIK.L/R after rollback.
            # REASON: TASK 11-A (FIND-R3-03) — prove atomic presence and value restoration across full and partial pre-failure metadata states.
            if "lock_metadata_presence" in snap:
                meta_presence = snap["lock_metadata_presence"]
                meta_values = snap["lock_metadata_values"]
                for meta_key in FOOT_LOCK_METADATA_KEYS:
                    expected_present = meta_presence[meta_key]
                    actual_present = meta_key in obj
                    if actual_present != expected_present:
                        raise RuntimeError(
                            f"Controller '{name}' rollback verification failed: lock metadata '{meta_key}' "
                            f"presence={actual_present}, expected={expected_present}"
                        )
                    if expected_present:
                        raw_now = obj[meta_key]
                        if hasattr(raw_now, "to_list"):
                            now_val = tuple(raw_now.to_list())
                        elif isinstance(raw_now, (list, tuple)):
                            now_val = tuple(raw_now)
                        else:
                            now_val = raw_now
                        exp_val = meta_values[meta_key]
                        if (isinstance(now_val, bool) != isinstance(exp_val, bool)) or (now_val != exp_val):
                            raise RuntimeError(
                                f"Controller '{name}' rollback verification failed: lock metadata '{meta_key}' "
                                f"value mismatch ({now_val!r} != {exp_val!r})"
                            )

            dloc_diff = (obj.delta_location - snap["delta_location"]).length
            if dloc_diff > 1e-6:
                raise RuntimeError(f"Controller '{name}' rollback verification failed: delta_location modified (diff={dloc_diff:.6e})")

            deuler_diff = max(abs(obj.delta_rotation_euler[i] - snap["delta_rotation_euler"][i]) for i in range(3))
            if deuler_diff > 1e-6:
                raise RuntimeError(f"Controller '{name}' rollback verification failed: delta_rotation_euler modified (diff={deuler_diff:.6e})")

            dquat_diff = max(abs(obj.delta_rotation_quaternion[i] - snap["delta_rotation_quaternion"][i]) for i in range(4))
            if dquat_diff > 1e-6:
                raise RuntimeError(f"Controller '{name}' rollback verification failed: delta_rotation_quaternion modified (diff={dquat_diff:.6e})")

            dscale_diff = (obj.delta_scale - snap["delta_scale"]).length
            if dscale_diff > 1e-6:
                raise RuntimeError(f"Controller '{name}' rollback verification failed: delta_scale modified (diff={dscale_diff:.6e})")

        # Verify restored state for all pose bones (all fields from snapshot)
        for name, snap in bone_snap.items():
            p_bone = snap["ref"]
            current_bone = arm.pose.bones.get(name)
            if current_bone is None or current_bone != p_bone or int(current_bone.as_pointer()) != snap["ptr"]:
                raise RuntimeError(f"Pose bone '{name}' identity changed after rollback")

            diff = max(abs(p_bone.matrix[r][c] - snap["matrix"][r][c]) for r in range(4) for c in range(4))
            if diff > 1e-4:
                raise RuntimeError(f"Pose bone '{name}' rollback verification failed with matrix diff {diff:.6e} > 1e-4")

            basis_diff = max(abs(p_bone.matrix_basis[r][c] - snap["matrix_basis"][r][c]) for r in range(4) for c in range(4))
            if basis_diff > 1e-4:
                raise RuntimeError(f"Pose bone '{name}' rollback verification failed with matrix_basis diff {basis_diff:.6e} > 1e-4")

            loc_diff = (p_bone.location - snap["location"]).length
            if loc_diff > 1e-6:
                raise RuntimeError(f"Pose bone '{name}' rollback verification failed: location modified (diff={loc_diff:.6e})")

            if p_bone.rotation_mode != snap["rotation_mode"]:
                raise RuntimeError(f"Pose bone '{name}' rollback verification failed: rotation_mode modified")

            euler_diff = max(abs(p_bone.rotation_euler[i] - snap["rotation_euler"][i]) for i in range(3))
            if euler_diff > 1e-6:
                raise RuntimeError(f"Pose bone '{name}' rollback verification failed: rotation_euler modified (diff={euler_diff:.6e})")

            quat_diff = max(abs(p_bone.rotation_quaternion[i] - snap["rotation_quaternion"][i]) for i in range(4))
            if quat_diff > 1e-6:
                raise RuntimeError(f"Pose bone '{name}' rollback verification failed: rotation_quaternion modified (diff={quat_diff:.6e})")

            axis_angle_diff = max(abs(p_bone.rotation_axis_angle[i] - snap["rotation_axis_angle"][i]) for i in range(4))
            if axis_angle_diff > 1e-6:
                raise RuntimeError(f"Pose bone '{name}' rollback verification failed: rotation_axis_angle modified (diff={axis_angle_diff:.6e})")

            scale_diff = (p_bone.scale - snap["scale"]).length
            if scale_diff > 1e-6:
                raise RuntimeError(f"Pose bone '{name}' rollback verification failed: scale modified (diff={scale_diff:.6e})")

    except Exception as rollback_exc:
        raise RuntimeError(
            f"ROLLBACK FAILURE: failed to restore rig state after Phase B error: {primary_exc}; "
            f"rollback exception: {rollback_exc}"
        ) from primary_exc

    raise primary_exc


# [INTRODUCED 2026-11-29T22:03:07+08:00]
# TASK: 7D-5 FIX-2
# FUNCTION: _explicit_knee_pole
# PURPOSE: Validate a world-space Pole before writing controllers.
# REASON: Reject malformed or degenerate user input without falling back to the historical Pole.
def _explicit_knee_pole(pole_world_xyz, *, hip_world=None, ankle_world=None) -> Vector:
    if (not isinstance(pole_world_xyz, Sequence) or len(pole_world_xyz) != 3
            or any(isinstance(v, bool) or not isinstance(v, Real)
                   or not math.isfinite(v) for v in pole_world_xyz)):
        raise ValueError("KneePole must contain three finite real world coordinates")
    try:
        pole = Vector(pole_world_xyz)
    except OverflowError as exc:
        raise ValueError("KneePole is outside the representable world coordinate range") from exc
    if not all(math.isfinite(v) for v in pole):
        raise ValueError("KneePole is outside the representable world coordinate range")
    if hip_world is not None and ankle_world is not None:
        axis = ankle_world - hip_world
        lever = pole - hip_world
        if (not all(math.isfinite(v) for v in (*axis, *lever))
                or axis.length <= 1e-6 or lever.length <= 1e-6
                or axis.normalized().cross(lever).length <= 1e-6):
            raise ValueError("KneePole does not define a usable hip-ankle bend plane")
    return pole


def set_foot_ik_target(
    armature_obj: Optional[bpy.types.Object],
    side: str,
    world_xyz: Tuple[float, float, float],
    foot_rotation_deg: Optional[Tuple[float, float, float]] = None,
    clamp_reach: bool = True,
    clamp_ground: bool = True,
    ground_z: Optional[float] = None,
    *,
    pole_world_xyz: Optional[Tuple[float, float, float]] = None,
    joint_model: Optional["JointModel"] = None,
    frame_resources: Optional[Dict[str, Any]] = None,
) -> dict:
    """Execute an explicit world-space ankle, absolute world foot-bone rotation and knee Pole.

    Clamp flags are retained for compatibility. Ground height is diagnostic only.
    """
    # =========================================================================
    # Phase A: Read / Resolve / Validate
    # =========================================================================
    side = side.upper()
    if side not in ("L", "R"):
        raise ValueError(f"Invalid leg side '{side}', expected 'L' or 'R'")

    _explicit_knee_pole(pole_world_xyz)

    try:
        req_coords = (float(world_xyz[0]), float(world_xyz[1]), float(world_xyz[2]))
    except (TypeError, ValueError, IndexError) as exc:
        raise TypeError(f"world_xyz must be a sequence of 3 floats, got {world_xyz}") from exc

    if not (math.isfinite(req_coords[0]) and math.isfinite(req_coords[1]) and math.isfinite(req_coords[2])):
        raise ValueError(f"world_xyz coordinates must be finite numbers, got {world_xyz}")

    if ground_z is not None:
        try:
            effective_ground_z = float(ground_z)
        except (TypeError, ValueError) as exc:
            raise TypeError(f"ground_z must be a float or None, got {type(ground_z).__name__}") from exc
        if not math.isfinite(effective_ground_z):
            raise ValueError(f"ground_z must be finite, got {ground_z}")
    else:
        effective_ground_z = 0.0

    try:
        rot_coords = (float(foot_rotation_deg[0]), float(foot_rotation_deg[1]), float(foot_rotation_deg[2]))
    except (TypeError, ValueError, IndexError) as exc:
        raise TypeError("foot_rotation_deg must supply three finite coordinates") from exc
    if not all(math.isfinite(v) for v in rot_coords):
        raise ValueError(f"foot_rotation_deg coordinates must be finite, got {foot_rotation_deg}")

    arm = _resolve_armature(armature_obj)
    # [UPDATED 2026-12-03T14:56:51+08:00] TASK: 全身统一架构收敛 / 6-1
    # set_foot_ik_target writes the verified controls for this armature and side.
    controls = _resolve_leg_controls(arm, side=side, frame_resources=frame_resources)
    ik_obj = controls[IK_TARGET_NAMES[side]]
    pole_obj = controls[POLE_TARGET_NAMES[side]]
    bones = arm.pose.bones if frame_resources is None else frame_resources["bones"]

    if bool(ik_obj.get("is_locked", False)):
        raise RuntimeError(
            f"Foot '{side}' is currently locked in ground support state; "
            f"call unlock_foot_contact(arm, '{side}') before setting a new IK target."
        )

    # Phase A: Validate effective parent transform domains before any scene mutation
    if ik_obj.parent is not None:
        eff_parent_mat = ik_obj.parent.matrix_world @ ik_obj.matrix_parent_inverse
        _validate_effective_parent_transform(eff_parent_mat, ik_obj.name)
    if pole_obj.parent is not None:
        eff_pole_parent = pole_obj.parent.matrix_world @ pole_obj.matrix_parent_inverse
        _validate_effective_parent_transform(eff_pole_parent, pole_obj.name)

    # Synchronize scene graph to evaluate CharacterRoot and armature pose bone transforms
    bpy.context.view_layer.update()

    p_thigh = bones[f"thigh.{side}"]
    hip_world = arm.matrix_world @ p_thigh.head
    if not (math.isfinite(hip_world.x) and math.isfinite(hip_world.y) and math.isfinite(hip_world.z)):
        raise RuntimeError(f"hip_world has non-finite coordinates: {hip_world}")

    # [INTRODUCED 2026-12-01T13:04:38+08:00] TASK 7D-4. set_foot_ik_target
    # Preserve the upstream command while reporting its reach and ground clearance.
    requested = Vector(req_coords)
    applied = requested.copy()
    hip_to_target_dist_m = (applied - hip_world).length
    ground_clearance_m = applied.z - (effective_ground_z + ANKLE_REST_Z)
    # [INTRODUCED 2026-12-02T16:24:17+08:00]
    # TASK: 全身统一架构收敛 / 3-3
    # FUNCTION: set_foot_ik_target
    # PURPOSE: Derive ankle reach in world metres from the rest thigh and shin.
    # REASON: Use the default anatomy and the live native knee interval while keeping the command unchanged.
    # [INTRODUCED 2026-12-02T20:49:12+08:00]
    # TASK: 全身统一架构收敛 / 3-9
    # FUNCTION: set_foot_ik_target
    # PURPOSE: Use the supplied knee specification for ankle reach bounds.
    # REASON: Keep reach diagnostics consistent with the anatomical model used by native setup.
    from src.motion.joint_limits import compute_two_bone_reach_bounds

    if joint_model is None:
        from src.motion.joint_limits import DEFAULT_HUMANOID_ROM_MODEL

        joint_model = DEFAULT_HUMANOID_ROM_MODEL

    shin = bones[f"shin.{side}"]
    thigh_rest = p_thigh.bone
    shin_rest = shin.bone
    world_basis = arm.matrix_world.to_3x3()
    native_x_limits = (shin.ik_min_x, shin.ik_max_x) if shin.use_ik_limit_x else None
    min_reach, max_reach = compute_two_bone_reach_bounds(
        (world_basis @ (thigh_rest.tail_local - thigh_rest.head_local)).length,
        (world_basis @ (shin_rest.tail_local - shin_rest.head_local)).length,
        joint_model.get_spec(shin.name),
        native_x_limits,
    )
    constraints_satisfied = (
        min_reach - 1e-6 <= hip_to_target_dist_m <= max_reach + 1e-6
        and ground_clearance_m >= -1e-6
    )
    pole_world = _explicit_knee_pole(pole_world_xyz, hip_world=hip_world, ankle_world=applied)
    world_rot_euler = Euler(tuple(math.radians(v) for v in rot_coords), "XYZ")

    world_rot_mat = world_rot_euler.to_matrix()

    if ik_obj.parent is not None:
        # Parent exists: convert world orientation to parent-relative local orientation.
        # Account for parent world transform and matrix_parent_inverse:
        # M_world = M_parent @ M_parent_inverse @ M_basis.
        eff_parent_mat = ik_obj.parent.matrix_world @ ik_obj.matrix_parent_inverse
        parent_rot_mat = eff_parent_mat.to_quaternion().to_matrix()
        local_rot_mat = parent_rot_mat.inverted() @ world_rot_mat
        target_local_euler = local_rot_mat.to_euler("XYZ")
    else:
        target_local_euler = world_rot_euler

    if not (math.isfinite(target_local_euler.x) and math.isfinite(target_local_euler.y) and math.isfinite(target_local_euler.z)):
        raise RuntimeError(f"target_local_euler has non-finite coordinates: {target_local_euler}")

    # =========================================================================
    # Phase B: Commit
    # =========================================================================
    # Snapshot complete rig state across all 4 controllers and 6 leg pose bones
    ctrl_snap, bone_snap = _snapshot_leg_rig_state(arm, frame_resources=frame_resources)

    try:
        # Convert applied world position to ik_obj parent space
        if ik_obj.parent is not None:
            eff_parent_mat = ik_obj.parent.matrix_world @ ik_obj.matrix_parent_inverse
            ik_obj.location = eff_parent_mat.inverted() @ applied
        else:
            ik_obj.location = applied

        ik_obj.rotation_euler = target_local_euler

        if pole_obj.parent is not None:
            eff_pole_parent = pole_obj.parent.matrix_world @ pole_obj.matrix_parent_inverse
            pole_obj.location = eff_pole_parent.inverted() @ pole_world
        else:
            pole_obj.location = pole_world

        bpy.context.view_layer.update()

        if math.dist(pole_obj.matrix_world.translation, pole_world) > 1e-5:
            raise ValueError("KneePole world target could not be placed")
        # [UPDATED 2026-12-03T17:47:29+08:00] TASK: 全身统一架构收敛 / 6-1
        # set_foot_ik_target passes the selected frame resources to the post-write measurement.
        state = get_leg_ik_state(
            arm,
            side,
            frame_resources=frame_resources,
        )
    except Exception as primary_exc:
        _rollback_leg_rig_state(arm, ctrl_snap, bone_snap, primary_exc)
    state["requested_world"] = requested
    state["applied_world"] = applied
    state["clamped_reach"] = False
    state["clamped_ground"] = False
    state["ground_z"] = effective_ground_z
    state["constraints_satisfied"] = constraints_satisfied
    state["ground_clearance_m"] = ground_clearance_m
    state["hip_to_target_dist_m"] = hip_to_target_dist_m
    return state
