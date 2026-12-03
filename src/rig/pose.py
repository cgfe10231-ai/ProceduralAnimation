"""Reusable programmatic pose control interface for CharacterArmature (Task 4B).

Provides deterministic functions to reset poses, rotate individual joints in degrees,
translate root/pelvis bones, and apply batch pose dictionaries for future motion modules.
"""

import math
from typing import Dict, Optional, Tuple

import bpy
from mathutils import Euler, Vector


def _resolve_armature(armature_obj: Optional[bpy.types.Object] = None) -> bpy.types.Object:
    if armature_obj is None:
        armature_obj = bpy.data.objects.get("CharacterArmature")
    if armature_obj is None or armature_obj.type != "ARMATURE":
        raise RuntimeError("Valid CharacterArmature object not found")
    return armature_obj


# [INTRODUCED 2026-12-03T15:38:02+08:00] TASK: 全身统一架构收敛 / 6-1
# _resolve_rig_root checks the live assembly parent so frame operations use the same Root.
def _resolve_rig_root(
    arm: bpy.types.Object,
    root: Optional[bpy.types.Object] = None,
    *,
    allow_unparented: bool = False,
) -> Optional[bpy.types.Object]:
    from src.scene_transaction_integrity.layer3 import _find_live_object_by_identity

    if arm.type != "ARMATURE" or _find_live_object_by_identity(arm, int(arm.as_pointer())) is None:
        raise RuntimeError("Armature identity is unverified")
    parent = arm.parent
    if parent is None and allow_unparented:
        parent = root if root is not None else bpy.data.objects.get("CharacterRoot")
        if parent is None:
            return None
    elif parent is None or arm.parent_type != "OBJECT":
        raise ValueError("Armature requires an object-parent Root")
    if root is None:
        root = parent
    root_ptr = int(root.as_pointer())
    if (
        root != parent
        or root_ptr != int(parent.as_pointer())
        or _find_live_object_by_identity(root, root_ptr) is None
    ):
        raise ValueError("Root does not belong to the current Armature assembly")
    return root


# [INTRODUCED 2026-12-03T15:38:02+08:00] TASK: 全身统一架构收敛 / 6-1
# _resolve_bound_body_part identifies the rig's mesh by its actual bone binding
# so foot measurements cannot read an unrelated same-named mesh.
def _resolve_bound_body_part(
    arm: bpy.types.Object,
    part_name: str,
    *,
    original: Optional[bpy.types.Object] = None,
) -> bpy.types.Object:
    from src.rig.builder import PART_TO_BONE_MAP
    from src.scene_transaction_integrity.layer3 import _find_live_object_by_identity

    bone_name = PART_TO_BONE_MAP[part_name]
    if original is None:
        parts = [
            obj for obj in arm.children
            if obj.type == "MESH" and obj.parent_type == "BONE" and obj.parent_bone == bone_name
        ]
        if len(parts) != 1:
            raise KeyError(f"Expected one bound mesh for character part {part_name!r}")
        original = parts[0]
    parent = original.parent
    if (
        original.type != "MESH"
        or parent is None
        or parent != arm
        or int(parent.as_pointer()) != int(arm.as_pointer())
        or original.parent_type != "BONE"
        or original.parent_bone != bone_name
        or arm.pose.bones.get(bone_name) is None
        or _find_live_object_by_identity(original, int(original.as_pointer())) is None
    ):
        raise KeyError(f"Binding for character part {part_name!r} is unverified")
    return original


def reset_pose(armature_obj: Optional[bpy.types.Object] = None) -> None:
    """Reset all pose bones of the armature back to rest pose."""
    arm = _resolve_armature(armature_obj)
    for pbone in arm.pose.bones:
        pbone.rotation_mode = "XYZ"
        pbone.location = Vector((0.0, 0.0, 0.0))
        pbone.rotation_euler = Euler((0.0, 0.0, 0.0), "XYZ")
        pbone.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
        pbone.scale = Vector((1.0, 1.0, 1.0))
    bpy.context.view_layer.update()


def set_bone_rotation(
    armature_obj: Optional[bpy.types.Object],
    bone_name: str,
    euler_deg: Tuple[float, float, float],
    update: bool = True,
) -> bpy.types.PoseBone:
    """Set a pose bone's local XYZ Euler rotation in degrees."""
    arm = _resolve_armature(armature_obj)
    pbone = arm.pose.bones.get(bone_name)
    if pbone is None:
        raise KeyError(f"Pose bone '{bone_name}' not found in '{arm.name}'")
    pbone.rotation_mode = "XYZ"
    rx, ry, rz = (math.radians(val) for val in euler_deg)
    pbone.rotation_euler = Euler((rx, ry, rz), "XYZ")
    if update:
        bpy.context.view_layer.update()
    return pbone


def set_bone_location(
    armature_obj: Optional[bpy.types.Object],
    bone_name: str,
    location_xyz: Tuple[float, float, float],
    update: bool = True,
) -> bpy.types.PoseBone:
    """Set a pose bone's local translation offset (in meters)."""
    arm = _resolve_armature(armature_obj)
    pbone = arm.pose.bones.get(bone_name)
    if pbone is None:
        raise KeyError(f"Pose bone '{bone_name}' not found in '{arm.name}'")
    pbone.location = Vector(location_xyz)
    if update:
        bpy.context.view_layer.update()
    return pbone


def apply_pose_dict(
    armature_obj: Optional[bpy.types.Object],
    rotations_deg: Optional[Dict[str, Tuple[float, float, float]]] = None,
    locations: Optional[Dict[str, Tuple[float, float, float]]] = None,
    reset_first: bool = False,
) -> None:
    """Apply a dictionary of bone rotations (in degrees) and optional translations."""
    arm = _resolve_armature(armature_obj)
    if reset_first:
        reset_pose(arm)
    if rotations_deg:
        for bone_name, deg_xyz in rotations_deg.items():
            set_bone_rotation(arm, bone_name, deg_xyz, update=False)
    if locations:
        for bone_name, loc_xyz in locations.items():
            set_bone_location(arm, bone_name, loc_xyz, update=False)
    bpy.context.view_layer.update()


def get_bone_world_head_tail(
    armature_obj: Optional[bpy.types.Object],
    bone_name: str,
) -> Tuple[Vector, Vector]:
    """Return the posed world-space (head, tail) coordinates of a bone."""
    arm = _resolve_armature(armature_obj)
    pbone = arm.pose.bones.get(bone_name)
    if pbone is None:
        raise KeyError(f"Pose bone '{bone_name}' not found in '{arm.name}'")
    world_head = arm.matrix_world @ pbone.head
    world_tail = arm.matrix_world @ pbone.tail
    return world_head, world_tail


def get_part_world_center(part_name: str) -> Vector:
    """Return the current world-space origin/center of a bound body part object."""
    obj = bpy.data.objects.get(part_name)
    if obj is None:
        raise KeyError(f"Character part '{part_name}' not found")
    return obj.matrix_world.translation.copy()
