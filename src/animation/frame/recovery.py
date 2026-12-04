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

"""Restore original frame animation data and remove proven additions."""

from typing import Any, Dict

import bpy

from .verification import _verify_frame_animation_state


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: Bridge frame animation functions
# SOURCE: src/motion/kinematic_bridge.py:1721-2432
# PURPOSE: Keep original animation resources, keyframe writes, verification and recovery in one implementation.
# REASON: Move the approved animation responsibility to the unified animation package.
# ANIMATION_PRESENTATION migrated from KinematicBridgeExecutor.
# [UPDATED 2026-12-04T15:25:45+08:00] TASK: 动画专项 / 3-5
# FUNCTION: _restore_animation_curve_state
# SOURCE: src/animation/frame_output.py:44-68
# PURPOSE: Relocate the original in-place FCurve recovery.
# REASON: Separate frame animation recovery from read-only verification.
# [INTRODUCED 2026-12-03T21:30:04+08:00] TASK6-6
# FUNCTION: _restore_animation_curve_state
# PURPOSE: Restore affected points inside the original FCurve.
# REASON: Undo key insertion and handle recomputation without replacing the original curve.
def _restore_animation_curve_state(curve: bpy.types.FCurve, state: Dict[str, Any]) -> None:
    original = state["points"]
    points = curve.keyframe_points
    original_times = [point["co"][0] for point in original]
    original_index = 0
    added = []
    for index, point in enumerate(points):
        if original_index < len(original_times) and point.co[0] == original_times[original_index]:
            original_index += 1
        else:
            added.append(index)
    if original_index != len(original_times):
        raise ReferenceError(f"Original key order cannot be recovered for {state['channel']!r}")
    for index in reversed(added):
        points.remove(points[index], fast=True)
    # Native insertion maintains chronological order. Recompute the automatic handle
    # state before restoring the exact handle coordinates. FCurve.update() also deduplicates.
    for point, saved in zip(points, original):
        for name, value in saved.items():
            if name not in ("handle_left", "handle_right"):
                setattr(point, name, value)
    points.handles_recalc()
    for point, saved in zip(points, original):
        point.handle_left = saved["handle_left"]
        point.handle_right = saved["handle_right"]


# [UPDATED 2026-12-04T15:25:45+08:00] TASK: 动画专项 / 3-5
# FUNCTION: _restore_frame_animation_state
# SOURCE: src/animation/frame_output.py:74-137
# PURPOSE: Relocate frame animation restoration with its existing authority check.
# REASON: Separate frame animation recovery from read-only verification.
# [INTRODUCED 2026-12-03T21:30:04+08:00] TASK6-6
# FUNCTION: _restore_frame_animation_state
# PURPOSE: Restore the original animation binding and remove proven frame-owned additions.
# REASON: Keep original resources in place and remove additions before scene time recovery.
def _restore_frame_animation_state(state: Dict[str, Any]) -> None:
    additions = _verify_frame_animation_state(state, before_restore=True)
    for identity, (curve, original) in state["curves"].items():
        observed = state["after_curves"].get(identity)
        if observed is not None and observed != original:
            _restore_animation_curve_state(curve, original)

    for action_ptr, resources in additions.items():
        _, _, original = state["actions"].get(action_ptr, (None, None, {}))
        original_bags_with_curves = {parent for kind, parent, _ in original if kind == "curve"}
        original_group_bags = {parent for kind, parent, _ in original if kind == "group"}
        cleared = set()
        for (kind, parent, pointer), (resource, collection, _) in reversed(tuple(resources.items())):
            if kind == "curve":
                if parent in cleared:
                    continue
                if parent in original_group_bags and parent not in original_bags_with_curves:
                    # The read-only provenance check proved every curve in this bag is new.
                    collection.clear()
                    cleared.add(parent)
                else:
                    collection.remove(resource)
            elif kind == "group":
                # Blender may already have dropped the group with its last new FCurve.
                current = next((group for group in collection if group.as_pointer() == pointer), None)
                if current is not None:
                    if current.channels:
                        raise ReferenceError("A frame-created animation group still owns curves")
                    collection.remove(current)
            elif kind in ("bag", "strip", "layer"):
                collection.remove(resource)

    for entry in state["owners"].values():
        owner, before, after = entry["owner"], entry["before"], entry["after"]
        adt = owner.animation_data
        if adt is None:
            continue
        if before["action_ptr"] != after["action_ptr"]:
            adt.action = before["action"]
        if before["adt"] is not None:
            if adt.action_slot_handle != before["handle"]:
                adt.action_slot = before["slot"]
            if adt.last_slot_identifier != before["identifier"]:
                adt.last_slot_identifier = before["identifier"]

    for resources in additions.values():
        for (kind, _, _), (resource, collection, _) in reversed(tuple(resources.items())):
            if kind == "slot":
                if resource.users():
                    raise ReferenceError("A frame-created Action Slot still has users")
                collection.remove(resource)
    for action_ptr in additions:
        if action_ptr not in state["actions"]:
            action, _, _ = state["after_actions"][action_ptr]
            if action.users != 0:
                raise ReferenceError("A frame-created Action still has users")
            bpy.data.actions.remove(action, do_unlink=False)
    for entry in state["owners"].values():
        if entry["before"]["adt"] is None and entry["after"]["adt"] is not None:
            owner = entry["owner"]
            adt = owner.animation_data
            if adt.action is not None or adt.nla_tracks or adt.drivers or adt.action_tweak_storage is not None:
                raise ReferenceError("Frame-created AnimationData acquired external contents")
            owner.animation_data_clear()
