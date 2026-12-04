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

"""Frame animation capture, output, rollback and verification."""

import math
from typing import Any, Dict, List, Optional, Tuple

import bpy


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: Bridge frame animation functions
# SOURCE: src/motion/kinematic_bridge.py:1721-2432
# PURPOSE: Keep original animation resources, keyframe writes, verification and recovery in one implementation.
# REASON: Move the approved animation responsibility to the unified animation package.
# ANIMATION_PRESENTATION migrated from KinematicBridgeExecutor.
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

# [INTRODUCED 2026-12-03T21:30:04+08:00] TASK6-6
# FUNCTION: _capture_frame_animation_state
# PURPOSE: Resolve the native destinations and snapshot the original write scope.
# REASON: Preserve existing assets and compensate only channels reached by this frame.
def _capture_frame_animation_state(targets: Tuple) -> Dict[str, Any]:
    root_channels, bones, controllers, influences = targets
    operations = []
    for entries, is_bone in (((root_channels,), False), (bones, True), (controllers, False)):
        for target, paths in entries:
            group = target.name if is_bone else "Object Transforms"
            operations.extend((target, path, group) for path in paths)
    operations.extend((constraint, "influence", None) for _, _, constraint, _ in influences)
    owners = {}
    writes = []
    original_actions = {}
    original_curves = {}
    for target, path, group in operations:
        owner = target.id_data
        owner_ptr = owner.as_pointer()
        full_path = target.path_from_id(path)
        value = getattr(target, path)
        channels = {(full_path, index) for index in range(1 if path == "influence" else len(value))}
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
            except BaseException as exc:
                evidence_errors.append(exc)
        if evidence_errors:
            animation["record_error"] = BaseExceptionGroup("Animation evidence capture failed", evidence_errors)
            failures = evidence_errors if write_error is None else [write_error, *evidence_errors]
            raise BaseExceptionGroup("Animation write has incomplete evidence", failures) from None
    _verify_frame_animation_state(animation, published_frame=frame)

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

# [INTRODUCED 2026-12-03T21:30:04+08:00] TASK6-6
# FUNCTION: _verify_frame_animation_state
# PURPOSE: Verify publication, restoration authority, or the final recovered animation state.
# REASON: Check same-resource evidence before deletion and exact recovery before ROLLED_BACK.
def _verify_frame_animation_state(
    state: Dict[str, Any], *, before_restore: bool = False, published_frame: Optional[int] = None,
) -> Dict:
    from struct import Struct

    during_write = before_restore or published_frame is not None
    native_float = Struct("f")
    key_time_threshold = native_float.unpack(native_float.pack(0.01))[0]
    if state["record_error"] is not None:
        raise ReferenceError("Incomplete evidence after animation write") from state["record_error"]
    actions = {}
    destinations = {}
    allowed_containers = set()
    observed_curves = set()
    for owner_ptr, entry in state["owners"].items():
        owner = entry["owner"]
        if owner.as_pointer() != owner_ptr or owner.session_uid != entry["uid"]:
            raise ReferenceError("Frame animation owner identity was lost")
        live = _record_frame_animation_changes(owner, actions)
        original = entry["before"]
        expected = entry["after"] if during_write else original
        for field in ("adt_ptr", "action_ptr", "slot_ptr", "handle", "identifier", "external", "nla_settings"):
            if live[field] != expected[field]:
                raise ReferenceError(f"Animation {field} evidence changed on {owner.name!r}")
        if not during_write:
            continue
        if original["external"] != live["external"] or (
            original["adt"] is not None and (
                live["adt_ptr"] != original["adt_ptr"] or live["nla_settings"] != original["nla_settings"]
            )
        ):
            raise ReferenceError(f"Original animation bindings were replaced on {owner.name!r}")
        if original["adt"] is None and live["adt"] is not None and (
            live["adt"].use_tweak_mode or live["adt"].action_tweak_storage is not None
        ):
            raise ReferenceError(f"New AnimationData for {owner.name!r} has an unproven tweak binding")
        if not entry["attempted"]:
            if any(live[field] != original[field] for field in ("adt_ptr", "action_ptr", "slot_ptr")):
                raise ReferenceError(f"Unattempted animation owner changed on {owner.name!r}")
            continue
        action, slot = live["action"], live["slot"]
        if original["action"] is not None and original["action_ptr"] != live["action_ptr"]:
            raise ReferenceError(f"Original Action was replaced on {owner.name!r}")
        if original["slot"] is not None and original["slot_ptr"] != live["slot_ptr"]:
            raise ReferenceError(f"Original Action Slot was replaced on {owner.name!r}")
        if action is None:
            if published_frame is not None:
                raise RuntimeError(f"Animation publish created no Action for {owner.name!r}")
            continue
        if original["action"] is None and (
            action.session_uid in state["prior_action_uids"] or action.users != 1 or action.use_fake_user
        ):
            raise ReferenceError(f"Cannot prove ownership of the observed Action for {owner.name!r}")
        if slot is not None:
            if slot.handle != live["handle"] or {user.as_pointer() for user in slot.users()} != {owner_ptr}:
                raise ReferenceError(f"Animation Slot is shared or unverified on {owner.name!r}")
            allowed_containers.add(("slot", live["action_ptr"], live["slot_ptr"]))
        layer = action.layers[0] if action.layers else None
        strip = layer.strips[0] if layer is not None and layer.strips else None
        if layer is not None:
            allowed_containers.add(("layer", live["action_ptr"], layer.as_pointer()))
        if strip is not None:
            allowed_containers.add(("strip", layer.as_pointer(), strip.as_pointer()))
        bag = strip.channelbag(slot) if strip is not None and slot is not None else None
        if bag is None:
            if published_frame is not None:
                raise RuntimeError(f"Animation publish created no Channelbag for {owner.name!r}")
            continue
        bag_ptr = bag.as_pointer()
        allowed_containers.add(("bag", strip.as_pointer(), bag_ptr))
        if bag_ptr in destinations:
            raise ReferenceError("Multiple frame owners share an animation Channelbag")
        destinations[bag_ptr] = entry
        unverified_channels = set(entry["channels"])
        adt = live["adt"]
        action_frame = adt.nla_tweak_strip_time_to_scene(state["frame"], invert=True)
        raw_values = not (adt.use_nla and adt.nla_tracks)
        for curve in bag.fcurves:
            channel = curve.data_path, curve.array_index
            if channel not in entry["attempted"]:
                continue
            identity = bag_ptr, curve.as_pointer()
            observed = state["after_curves"].get(identity)
            if observed is None or _capture_animation_curve_state(curve, observe_write=True) != observed:
                raise ReferenceError(f"Animation curve changed after recording {channel!r}")
            observed_curves.add(identity)
            original_points = state["curves"][identity][1]["points"] if identity in state["curves"] else ()
            original_times = [point["co"][0] for point in original_points]
            original_index = 0
            inserted_index = None
            points = observed["points"]
            for index, point in enumerate(points):
                time = point["co"][0]
                if original_index < len(original_times) and time == original_times[original_index]:
                    original_index += 1
                elif time == action_frame and inserted_index is None:
                    inserted_index = index
                else:
                    raise ReferenceError(f"An unproven key was added to {channel!r}")
            if original_index != len(original_times):
                raise ReferenceError(f"Original and observed key order differ on {channel!r}")
            if published_frame is None or not observed["finite"] or not points:
                continue

            # With no insertion, the original times are intact. Blender checks both
            # endpoints before its midpoint search, using BEZT_BINARYSEARCH_THRESH.
            key_index = inserted_index
            if key_index is None:
                last = len(original_times) - 1
                for index in (0, last):
                    distance = native_float.unpack(native_float.pack(abs(action_frame - original_times[index])))[0]
                    if distance <= key_time_threshold:
                        key_index = index
                        break
                if key_index is None and original_times[0] < action_frame < original_times[last]:
                    start, end = 0, len(original_times)
                    while start <= end:
                        index = (start + end) // 2
                        time = original_times[index]
                        distance = native_float.unpack(native_float.pack(abs(action_frame - time)))[0]
                        if distance <= key_time_threshold:
                            key_index = index
                            break
                        if action_frame > time:
                            start = index + 1
                        else:
                            end = index - 1
            if key_index is None:
                continue

            target = points[key_index]
            expected_value = entry["attempted"][channel]
            if raw_values and inserted_index is None:
                # replace_bezt_keyframe_ypos rounds both the subtraction and the addition.
                original_value = original_points[key_index]["co"][1]
                delta = native_float.unpack(native_float.pack(expected_value - original_value))[0]
                expected_value = native_float.unpack(native_float.pack(original_value + delta))[0]
            if (not raw_values or target["co"][1] == expected_value) and (
                channel[0] not in state["influences"] or target["interpolation"] == "CONSTANT"
            ):
                unverified_channels.discard(channel)
        if published_frame is not None and unverified_channels:
            raise RuntimeError(f"Missing published keys for {owner.name!r}: {sorted(unverified_channels)!r}")

    additions = {}
    baseline = state["after_actions"] if during_write else state["actions"]
    if actions.keys() != baseline.keys():
        raise ReferenceError("Frame Action identities do not match the recorded state")
    for action_ptr, (_, uid, resources) in actions.items():
        _, expected_uid, expected = baseline[action_ptr]
        if uid != expected_uid or tuple(resources) != tuple(expected) or any(
            value[2] != expected[key][2] for key, value in resources.items()
        ):
            raise ReferenceError("Animation resource identity, order or properties changed")
        if not during_write:
            continue
        _, _, original = state["actions"].get(action_ptr, (None, None, {}))
        if tuple(key for key in resources if key in original) != tuple(original) or any(
            resources[key][2] != value[2] for key, value in original.items()
        ):
            raise ReferenceError("Animation write changed original resource identity or properties")
        new = {}
        original_bags_with_curves = {parent for kind, parent, _ in original if kind == "curve"}
        originally_populated_groups = {
            value[2][2] for key, value in original.items() if key[0] == "curve"
        }
        for key, (resource, collection, metadata) in resources.items():
            if key in original:
                continue
            kind, parent, pointer = key
            destination = destinations.get(parent)
            if kind == "curve":
                owned = destination is not None and metadata[:2] in destination["attempted"]
                group_ptr = metadata[2]
                if (
                    parent in original_bags_with_curves and ("group", parent, group_ptr) in original
                    and group_ptr not in originally_populated_groups
                ):
                    raise ReferenceError("An added FCurve would destroy an original empty group on removal")
            elif kind == "group":
                owned = destination is not None and metadata[0] in {
                    destination["channels"][channel] for channel in destination["attempted"]
                }
            else:
                owned = key in allowed_containers
            if not owned:
                raise ReferenceError(f"Cannot prove frame ownership of added animation {kind}")
            new[key] = (resource, collection, metadata)
        additions[action_ptr] = new

    if during_write:
        if set(state["after_curves"]) != observed_curves:
            raise ReferenceError("Original write scope no longer contains all observed curves")
        for identity, (_, original) in state["curves"].items():
            if identity not in observed_curves:
                continue
            observed = state["after_curves"][identity]
            if any(observed[key] != original[key] for key in original if key not in ("points", "finite")):
                raise ReferenceError("Key insertion changed original curve properties")
        return additions

    for curve, original in state["curves"].values():
        if _capture_animation_curve_state(curve) != original:
            raise ReferenceError(f"Original points or curve attributes differ for {original['channel']!r}")
    added_uids = {uid for pointer, (_, uid, _) in state["after_actions"].items() if pointer not in actions}
    if added_uids and any(action.session_uid in added_uids for action in bpy.data.actions):
        raise ReferenceError("Frame-created Actions remain in the Blender database")
    return additions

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


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: has_incompatible_root_rotation_keys
# SOURCE: src/motion/kinematic_bridge.py:1574-1585
# PURPOSE: Read existing Root rotation keys before the Bridge admits the sequence encoding.
# REASON: Move the approved animation responsibility to the unified animation package.
def has_incompatible_root_rotation_keys(root: bpy.types.Object, quaternion_mode: bool, last_frame: int) -> bool:
    animation = root.animation_data
    if animation is not None and animation.action is not None and animation.action_slot is not None:
        incompatible_path = "rotation_euler" if quaternion_mode else "rotation_quaternion"
        for layer in animation.action.layers:
            for strip in layer.strips:
                channelbag = strip.channelbag(animation.action_slot)
                if channelbag is not None and any(
                    curve.data_path == incompatible_path
                    and any(point.co.x <= last_frame for point in curve.keyframe_points)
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
