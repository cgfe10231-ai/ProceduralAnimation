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

"""Write frame keyframes and set interpolation on the recorded animation channels."""

import math
from typing import Any, Dict

import bpy

from ..frame_output import _verify_frame_animation_state
from .snapshot import _capture_observed_animation_state


# [UPDATED 2026-12-04T15:18:42+08:00] TASK: 动画专项 / 3-4
# FUNCTION: _write_frame_keyframes
# SOURCE: src/animation/frame_output.py:44-81
# PURPOSE: Move keyframe persistence with its existing evidence and publication checks.
# [INTRODUCED 2026-12-03T15:38:02+08:00] TASK: 全身统一架构收敛 / 6-1
# _write_frame_keyframes persists the preselected targets and retains the existing write order.
def _write_frame_keyframes(arm: bpy.types.Object, frame: int, animation: Dict[str, Any]) -> None:
    # [INTRODUCED 2026-11-27T21:05:30+08:00]
    # FUNCTION: KinematicBridgeExecutor.execute_frame.keyframe_return_checks
    # PURPOSE: Enforce strict return-value checks on every Root, PoseBone, Leg controller, and Upper-limb controller keyframe_insert() call so any False return aborts frame commit with frame, target identity, and data_path before updating Tracker or Bridge state.
    # REASON: TASK 12-B BUG-05
    write_error = None
    animation["frame"] = frame
    try:
        for target, data_path, owner_ptr, channels in animation["writes"]:
            value = getattr(target, data_path)
            values = (value,) if data_path == "influence" else tuple(value)
            if not all(math.isfinite(component) for component in values):
                raise ValueError(f"Non-finite animation value for {target.path_from_id(data_path)!r}")
            animation["owners"][owner_ptr]["attempted"].update(
                (channel, values[channel[1]]) for channel in channels
            )
            if not target.keyframe_insert(data_path, frame=frame):
                raise RuntimeError(
                    f"Failed to insert keyframe for {target.id_data.name!r}.{target.path_from_id(data_path)} "
                    f"at frame {frame}"
                )
        # TASK 10-d-4: retain CONSTANT interpolation on the managed constraint channels.
        _apply_constraint_keyframe_interpolation(arm, frame, animation["influences"])
    except BaseException as exc:
        write_error = exc
        raise
    finally:
        evidence_errors = []
        for entry in animation["owners"].values():
            try:
                _capture_observed_animation_state(animation, entry)
            except BaseException as exc:
                evidence_errors.append(exc)
        if evidence_errors:
            animation["record_error"] = BaseExceptionGroup("Animation evidence capture failed", evidence_errors)
            failures = evidence_errors if write_error is None else [write_error, *evidence_errors]
            raise BaseExceptionGroup("Animation write has incomplete evidence", failures) from None
    _verify_frame_animation_state(animation, published_frame=frame)


# [UPDATED 2026-12-04T15:18:42+08:00] TASK: 动画专项 / 3-4
# FUNCTION: _apply_constraint_keyframe_interpolation
# SOURCE: src/animation/frame_output.py:398-462
# PURPOSE: Move the original constraint keyframe interpolation with the writer.
# [INTRODUCED 2026-12-03T15:38:02+08:00] TASK: 全身统一架构收敛 / 6-1
# _apply_constraint_keyframe_interpolation retains the existing Action lookup
# so only the keyed managed influence curves receive CONSTANT interpolation.
def _apply_constraint_keyframe_interpolation(
    arm: bpy.types.Object, frame: int, expected_influence_paths: set,
) -> None:
    from struct import Struct

    adt = arm.animation_data
    action = adt.action if adt is not None else None
    if action is None:
        raise RuntimeError(
            f"Armature {arm.name!r} has no Action after Phase 6 constraint influence keyframing"
        )
    action_frame = adt.nla_tweak_strip_time_to_scene(frame, invert=True)
    native_float = Struct("f")
    key_time_threshold = native_float.unpack(native_float.pack(0.01))[0]
    fcurves = ()
    slot = getattr(adt, "action_slot", None)
    if hasattr(action, "layers"):
        if slot is None:
            raise RuntimeError(
                f"Armature {arm.name!r} Action {action.name!r} has no assigned action_slot"
            )
        if action.layers and action.layers[0].strips:
            bag = action.layers[0].strips[0].channelbag(slot)
            if bag is not None:
                fcurves = bag.fcurves
    elif hasattr(action, "fcurves"):
        fcurves = action.fcurves

    matched_paths = set()
    for curve in fcurves:
        path = curve.data_path
        points = curve.keyframe_points
        if path not in expected_influence_paths or path in matched_paths or curve.array_index != 0 or not points:
            continue
        # Insertion leaves only the new time within range if no existing key
        # matched. Overwrite preserves all times, so the native search still applies.
        key_index = None
        last = len(points) - 1
        for index in (0, last):
            distance = native_float.unpack(native_float.pack(abs(action_frame - points[index].co[0])))[0]
            if distance <= key_time_threshold:
                key_index = index
                break
        if key_index is None and points[0].co[0] < action_frame < points[last].co[0]:
            start, end = 0, len(points)
            while start <= end:
                index = (start + end) // 2
                time = points[index].co[0]
                distance = native_float.unpack(native_float.pack(abs(action_frame - time)))[0]
                if distance <= key_time_threshold:
                    key_index = index
                    break
                if action_frame > time:
                    start = index + 1
                else:
                    end = index - 1
        if key_index is not None:
            points[key_index].interpolation = "CONSTANT"
            matched_paths.add(path)

    if matched_paths != expected_influence_paths:
        missing_paths = sorted(expected_influence_paths - matched_paths)
        raise RuntimeError(
            f"Failed to locate Phase 6 influence FCurves/keyframes on {arm.name!r} at frame {frame}: {missing_paths}"
        )
