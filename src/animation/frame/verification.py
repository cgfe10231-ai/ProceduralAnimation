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

"""Verify frame animation state, publication and recovery authority."""

from typing import Any, Dict, Optional

import bpy

from .snapshot import (
    _capture_animation_curve_state,
    _record_frame_animation_changes,
)


# [UPDATED 2026-12-04T15:25:45+08:00] TASK: 动画专项 / 3-5
# FUNCTION: _verify_frame_animation_state
# SOURCE: src/animation/frame_output.py:143-350
# PURPOSE: Relocate the original shared animation verification without splitting its modes.
# REASON: Separate frame animation recovery from read-only verification.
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
