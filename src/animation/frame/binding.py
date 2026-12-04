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

"""Read animation targets, RNA channels and existing curves."""

from typing import Any, Dict, Iterator, List, Tuple

import bpy


# [INTRODUCED 2026-12-03T15:38:02+08:00] TASK: 全身统一架构收敛 / 6-1
# _resolve_frame_animation_targets resolves channel paths on the original frame targets
# so missing or replaced resources are rejected before animation writes begin.
def _resolve_frame_animation_targets(
    frame_resources: Dict[str, Any], frame: int, quaternion_mode: bool,
) -> Tuple:
    from src.rig.arm_ik import (
        ARM_IK_CONSTRAINT_NAMES, ARM_IK_TARGET_NAMES,
        ARM_POLE_TARGET_NAMES, HAND_ROT_CONSTRAINT_NAMES,
    )
    from src.rig.ik import IK_TARGET_NAMES, POLE_TARGET_NAMES

    root = frame_resources["root"]
    root_channels = (root, ("location", "rotation_quaternion" if quaternion_mode else "rotation_euler"))

    # [UPDATED 2026-12-02T23:31:17+08:00]
    # TASK: 全身统一架构收敛 / 4-5
    # FUNCTION: KinematicBridgeExecutor.execute_frame
    # PURPOSE: Record the active rotation channel on bones and bound controllers.
    # REASON: Persist the successfully executed pose using its actual rig bindings.
    bones = []
    for bone in frame_resources["bones"].values():
        rotation_mode = str(bone.rotation_mode)
        if rotation_mode == "QUATERNION":
            rotation_path = "rotation_quaternion"
        elif rotation_mode == "AXIS_ANGLE":
            rotation_path = "rotation_axis_angle"
        else:
            rotation_path = "rotation_euler"
        bones.append((bone, ("location", rotation_path)))

    controllers = []
    seen = {frame_resources["root_ptr"], frame_resources["arm_ptr"]}
    for group, target_names, pole_names in (
        ("leg_controls", IK_TARGET_NAMES, POLE_TARGET_NAMES),
        ("arm_controls", ARM_IK_TARGET_NAMES, ARM_POLE_TARGET_NAMES),
    ):
        for role in (target_names, pole_names):
            for side in ("L", "R"):
                name = role[side]
                obj = frame_resources[group][name]
                ptr = frame_resources["pointers"][group][name]
                if ptr in seen:
                    continue
                seen.add(ptr)
                rotation_mode = str(obj.rotation_mode)
                if rotation_mode == "QUATERNION":
                    rotation_path = "rotation_quaternion"
                elif rotation_mode == "AXIS_ANGLE":
                    rotation_path = "rotation_axis_angle"
                elif rotation_mode in ("XYZ", "XZY", "YXZ", "YZX", "ZXY", "ZYX"):
                    rotation_path = "rotation_euler"
                else:
                    raise ValueError(
                        f"Unsupported rotation_mode {rotation_mode!r} on controller {obj.name!r} at frame {frame}"
                    )
                controllers.append((obj, ("location", rotation_path)))

    influences = []
    for side in ("L", "R"):
        for bone_name, constraint_name in (
            (f"forearm.{side}", ARM_IK_CONSTRAINT_NAMES[side]),
            (f"hand.{side}", HAND_ROT_CONSTRAINT_NAMES[side]),
        ):
            constraint = frame_resources["constraints"][bone_name, constraint_name]
            _ = float(constraint.influence)
            influences.append((bone_name, constraint_name, constraint, constraint.path_from_id("influence")))
    return root_channels, bones, controllers, influences


# [INTRODUCED 2026-12-04T15:05:33+08:00] TASK: 动画专项 / 3-2
# FUNCTION: _resolve_animation_operations
# SOURCE: src/animation/frame_output.py:110-126
# PURPOSE: Resolve each animation operation's owner and RNA channels in the original order.
# REASON: Preserve per-operation resolution before that owner's first capture while separating binding from capture.
def _resolve_animation_operations(targets: Tuple) -> Iterator[Tuple]:
    """Yield each operation with its owner identity and resolved channel set."""
    root_channels, bones, controllers, influences = targets
    operations = []
    for entries, is_bone in (((root_channels,), False), (bones, True), (controllers, False)):
        for target, paths in entries:
            group = target.name if is_bone else "Object Transforms"
            operations.extend((target, path, group) for path in paths)
    operations.extend((constraint, "influence", None) for _, _, constraint, _ in influences)
    for target, path, group in operations:
        owner = target.id_data
        owner_ptr = owner.as_pointer()
        full_path = target.path_from_id(path)
        value = getattr(target, path)
        channels = {(full_path, index) for index in range(1 if path == "influence" else len(value))}
        yield target, path, group, owner, owner_ptr, channels


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: has_incompatible_root_rotation_keys
# SOURCE: src/motion/kinematic_bridge.py:1574-1585
# PURPOSE: Read existing Root rotation keys before the Bridge admits the sequence encoding.
# REASON: Move the approved animation responsibility to the unified animation package.
# [UPDATED 2026-12-04T16:20:35+08:00] TASK: 动画专项 / 3-9 / 06
# FUNCTION: has_incompatible_root_rotation_keys
# PURPOSE: Compare keys with last_frame in Scene time.
# REASON: Action key times must be mapped through the existing NLA tweak mapping before comparison.
def has_incompatible_root_rotation_keys(root: bpy.types.Object, quaternion_mode: bool, last_frame: int) -> bool:
    animation = root.animation_data
    if animation is not None and animation.action is not None and animation.action_slot is not None:
        incompatible_path = "rotation_euler" if quaternion_mode else "rotation_quaternion"
        for layer in animation.action.layers:
            for strip in layer.strips:
                channelbag = strip.channelbag(animation.action_slot)
                if channelbag is not None and any(
                    curve.data_path == incompatible_path
                            and any(
                        animation.nla_tweak_strip_time_to_scene(point.co.x, invert=False) <= last_frame
                        for point in curve.keyframe_points
                    )
                    for curve in channelbag.fcurves
                ):
                    return True
    return False


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: get_action_fcurves
# SOURCE: src/scene/playground_asset_preservation.py:69-84
# PURPOSE: Read existing FCurves in legacy and layered Actions.
# REASON: Move the approved animation responsibility to the unified animation package.
def get_action_fcurves(action: bpy.types.Action) -> List[bpy.types.FCurve]:
    """Retrieve all F-Curves from a Blender Action, supporting both legacy and layered Action models."""
    if hasattr(action, "fcurves") and action.fcurves:
        return list(action.fcurves)
    fcs: List[bpy.types.FCurve] = []
    if hasattr(action, "layers"):
        for layer in action.layers:
            for strip in layer.strips:
                if hasattr(strip, "channelbags"):
                    for cb in strip.channelbags:
                        fcs.extend(list(cb.fcurves))
                elif hasattr(strip, "channelbag"):
                    cb = strip.channelbag
                    if cb and hasattr(cb, "fcurves"):
                        fcs.extend(list(cb.fcurves))
    return fcs
