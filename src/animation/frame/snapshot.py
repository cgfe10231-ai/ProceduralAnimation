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

"""Capture original and observed frame animation state."""

import math
from typing import Any, Dict, Tuple

import bpy

from .binding import _resolve_animation_operations


# [INTRODUCED 2026-12-03T21:30:04+08:00] TASK6-6
# FUNCTION: _capture_frame_animation_state
# PURPOSE: Resolve the native destinations and snapshot the original write scope.
# REASON: Preserve existing assets and compensate only channels reached by this frame.
def _capture_frame_animation_state(targets: Tuple) -> Dict[str, Any]:
    influences = targets[3]
    owners = {}
    writes = []
    original_actions = {}
    original_curves = {}
    for target, path, group, owner, owner_ptr, channels in _resolve_animation_operations(targets):
        if owner_ptr not in owners:
            binding = _record_frame_animation_changes(owner, original_actions)
            owners[owner_ptr] = {
                "owner": owner, "uid": owner.session_uid, "before": binding,
                "channels": {}, "attempted": {},
            }
        entry = owners[owner_ptr]
        for channel in channels:
            entry["channels"][channel] = group
        writes.append((target, path, owner_ptr, channels))

    for owner_ptr, entry in owners.items():
        owner = entry["owner"]
        binding = entry["before"]
        action, slot = binding["action"], binding["slot"]
        if action is None:
            if binding["adt"] is not None and binding["handle"] != 0:
                raise RuntimeError(f"Cannot restore a nonzero Slot handle without an Action on {owner.name!r}")
            continue
        if len(action.layers) > 1 or any(
            len(layer.strips) > 1 or any(strip.type != "KEYFRAME" for strip in layer.strips)
            for layer in action.layers
        ):
            raise RuntimeError(f"Cannot prove Blender's animated strip for {owner.name!r}")
        # Blender 5.1.1 uses the bound handle or falls back to a sole untyped slot,
        # which slot_setup_for_id would irreversibly type. Other untyped slots are inert.
        if slot is None:
            if binding["handle"] != 0:
                raise RuntimeError(f"Original Action Slot handle for {owner.name!r} cannot be restored")
            if len(action.slots) == 1 and action.slots[0].target_id_type == "UNSPECIFIED":
                raise RuntimeError(f"Keying {owner.name!r} would irreversibly type an original Action Slot")
            continue
        if slot.target_id_type != "OBJECT":
            raise RuntimeError(f"Cannot safely key or restore the original Slot type for {owner.name!r}")
        if slot.handle != binding["handle"] or any(
            user.as_pointer() != owner_ptr for user in slot.users()
        ):
            raise RuntimeError(f"Cannot prove exclusive write ownership of the Slot for {owner.name!r}")
        strip = action.layers[0].strips[0] if action.layers and action.layers[0].strips else None
        bag = strip.channelbag(slot) if strip is not None else None
        if bag is None:
            continue
        curves = {}
        for curve in bag.fcurves:
            channel = (curve.data_path, curve.array_index)
            if channel not in entry["channels"]:
                continue
            if channel in curves:
                raise RuntimeError(f"Ambiguous FCurve {channel!r} in the Slot for {owner.name!r}")
            curves[channel] = curve
            original_curves[bag.as_pointer(), curve.as_pointer()] = (
                curve, _capture_animation_curve_state(curve),
            )
        for channel, group_name in entry["channels"].items():
            if channel in curves or group_name is None or not bag.fcurves:
                continue
            group = next((group for group in bag.groups if group.name == group_name), None)
            if group is not None and not group.channels:
                raise RuntimeError(
                    f"Keying {channel!r} on {owner.name!r} would populate an original empty "
                    f"ActionGroup {group_name!r} that cannot be emptied without destroying it"
                )

    return {
        "owners": owners, "writes": writes,
        "influences": {full_path for _, _, _, full_path in influences},
        "actions": original_actions, "curves": original_curves,
        "prior_action_uids": {action.session_uid for action in bpy.data.actions}
        if any(entry["before"]["action"] is None for entry in owners.values()) else set(),
        "after_actions": {}, "after_curves": {}, "record_error": None,
    }

# [INTRODUCED 2026-12-03T21:30:04+08:00] TASK6-6
# FUNCTION: _capture_animation_curve_state
# PURPOSE: Save selected FCurve identity and exact point data in independent values.
# REASON: Native key insertion can reallocate the points and change neighboring handles.
def _capture_animation_curve_state(
    curve: bpy.types.FCurve, *, observe_write: bool = False,
) -> Dict[str, Any]:
    properties = (
        "handle_left_type", "handle_right_type", "interpolation", "easing",
        "amplitude", "back", "period", "type",
        "select_control_point", "select_left_handle", "select_right_handle",
    )
    points = []
    finite = True
    for point in curve.keyframe_points:
        values = {name: getattr(point, name) for name in properties}
        for name in ("co", "handle_left", "handle_right"):
            vector = tuple(getattr(point, name))
            finite &= all(math.isfinite(component) for component in vector)
            values[name] = tuple(component if math.isfinite(component) else repr(component) for component in vector)
        for name in ("amplitude", "back", "period"):
            if not math.isfinite(values[name]):
                finite = False
                values[name] = repr(values[name])
        points.append(values)
    if not finite and not observe_write:
        raise ValueError(f"Non-finite keyframe evidence on {curve.data_path!r}[{curve.array_index}]")
    return {
        "points": points, "finite": finite, "pointer": curve.as_pointer(),
        "channel": (curve.data_path, curve.array_index), "smoothing": curve.auto_smoothing,
        "group": curve.group.as_pointer() if curve.group is not None else None,
        "modifiers": tuple(modifier.as_pointer() for modifier in curve.modifiers),
        "flags": (curve.lock, curve.mute, curve.hide, curve.select, curve.extrapolation),
    }

# [INTRODUCED 2026-12-03T21:30:04+08:00] TASK6-6
# FUNCTION: _record_frame_animation_changes
# PURPOSE: Record the owner's binding and the original or observed resource identities.
# REASON: Establish provenance even when native key insertion exits after a partial write.
def _record_frame_animation_changes(owner: bpy.types.Object, actions: Dict) -> Dict[str, Any]:
    adt = owner.animation_data
    action = adt.action if adt is not None else None
    slot = adt.action_slot if adt is not None else None
    resources = {}
    if action is not None:
        action_ptr = action.as_pointer()
        if action_ptr not in actions:
            for action_slot in action.slots:
                resources["slot", action_ptr, action_slot.as_pointer()] = (
                    action_slot, action.slots,
                    (action_slot.handle, action_slot.identifier, action_slot.target_id_type,
                     action_slot.select, action_slot.show_expanded,
                     tuple(sorted(user.as_pointer() for user in action_slot.users()))),
                )
            for layer in action.layers:
                layer_ptr = layer.as_pointer()
                resources["layer", action_ptr, layer_ptr] = (layer, action.layers, (layer.name,))
                for strip in layer.strips:
                    strip_ptr = strip.as_pointer()
                    resources["strip", layer_ptr, strip_ptr] = (strip, layer.strips, (strip.type,))
                    if strip.type != "KEYFRAME":
                        continue
                    for bag in strip.channelbags:
                        bag_ptr = bag.as_pointer()
                        resources["bag", strip_ptr, bag_ptr] = (bag, strip.channelbags, (bag.slot_handle,))
                        for group in bag.groups:
                            resources["group", bag_ptr, group.as_pointer()] = (
                                group, bag.groups,
                                (group.name, group.lock, group.mute, group.select, group.show_expanded,
                                 group.show_expanded_graph, group.use_pin, group.color_set),
                            )
                        for curve in bag.fcurves:
                            resources["curve", bag_ptr, curve.as_pointer()] = (
                                curve, bag.fcurves,
                                (curve.data_path, curve.array_index,
                                 curve.group.as_pointer() if curve.group is not None else None),
                            )
            actions[action_ptr] = (action, action.session_uid, resources)
        else:
            resources = actions[action_ptr][2]

    nla = []
    drivers = ()
    nla_settings = None
    if adt is not None:
        drivers = tuple((fc.as_pointer(), fc.data_path, fc.array_index) for fc in adt.drivers)
        tweak_action = adt.action_tweak_storage
        nla_settings = (
            adt.use_nla, adt.use_tweak_mode, adt.action_slot_handle_tweak_storage,
            tweak_action.as_pointer() if tweak_action is not None else None,
            adt.action_blend_type, adt.action_extrapolation, adt.action_influence,
        )
        for track in adt.nla_tracks:
            nla.append((track.as_pointer(), track.name, track.mute, track.is_solo))
            strips = list(track.strips)
            while strips:
                strip = strips.pop()
                nla.append((
                    strip.as_pointer(), strip.type, strip.frame_start, strip.frame_end,
                    strip.action.as_pointer() if strip.action is not None else None,
                    strip.action_slot_handle, strip.last_slot_identifier,
                    tuple(fc.as_pointer() for fc in strip.fcurves),
                    tuple(child.as_pointer() for child in strip.strips),
                ))
                strips.extend(strip.strips)

    return {
        "adt": adt, "adt_ptr": adt.as_pointer() if adt is not None else None,
        "action": action, "action_ptr": action.as_pointer() if action is not None else None,
        "slot": slot, "slot_ptr": slot.as_pointer() if slot is not None else None,
        "handle": adt.action_slot_handle if adt is not None else None,
        "identifier": adt.last_slot_identifier if adt is not None else None,
        "external": (tuple(nla), drivers), "nla_settings": nla_settings, "resources": resources,
    }


# [INTRODUCED 2026-12-04T15:12:42+08:00] TASK: 动画专项 / 3-3
# FUNCTION: _capture_observed_animation_state
# SOURCE: src/animation/frame_output.py:267-277
# PURPOSE: Record the owner's observed animation binding and affected curves after an attempted write.
# REASON: Isolate evidence capture while leaving the per-owner failure handling in the writer.
def _capture_observed_animation_state(animation: Dict[str, Any], entry: Dict[str, Any]) -> None:
    entry["after"] = _record_frame_animation_changes(entry["owner"], animation["after_actions"])
    binding = entry["after"]
    bags = {
        pointer for (kind, _, pointer), (_, _, metadata) in binding["resources"].items()
        if kind == "bag" and metadata[0] == binding["handle"]
    }
    for (kind, parent, pointer), (curve, _, metadata) in binding["resources"].items():
        if kind == "curve" and parent in bags and metadata[:2] in entry["attempted"]:
            animation["after_curves"][parent, pointer] = _capture_animation_curve_state(
                curve, observe_write=True,
            )
