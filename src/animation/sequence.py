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

"""Animation data cleanup and playback settings."""

from typing import Optional

import bpy


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: set_playback_fps
# SOURCE: playback property writes listed in TASK 4.2
# PURPOSE: Set the existing Blender playback property render.fps.
# REASON: Move the approved animation responsibility to the unified animation package.
def set_playback_fps(scene: bpy.types.Scene, fps: int) -> None:
    scene.render.fps = fps


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: set_playback_start
# SOURCE: playback property writes listed in TASK 4.2
# PURPOSE: Set the existing Blender playback property frame_start.
# REASON: Move the approved animation responsibility to the unified animation package.
def set_playback_start(scene: bpy.types.Scene, frame_start: int) -> None:
    scene.frame_start = frame_start


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: set_playback_end
# SOURCE: playback property writes listed in TASK 4.2
# PURPOSE: Set the existing Blender playback property frame_end.
# REASON: Move the approved animation responsibility to the unified animation package.
def set_playback_end(scene: bpy.types.Scene, frame_end: int) -> None:
    scene.frame_end = frame_end


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: _clear_existing_animation_data
# SOURCE: src/motion/walk_cycle.py:79-124
# PURPOSE: Clear prior AnimationData from the resolved and admitted sequence resources.
# REASON: Move the approved animation responsibility to the unified animation package.
def _clear_existing_animation_data(
    arm_obj: bpy.types.Object,
    *,
    root_obj: Optional[bpy.types.Object] = None,
) -> None:
    """Clear old animation from the rig and its bound IK and pole controls."""
    # [UPDATED 2026-12-02T23:30:55+08:00]
    # TASK: 全身统一架构收敛 / 4-5
    # FUNCTION: _clear_existing_animation_data
    # PURPOSE: Resolve bound controllers and clear each rig object once.
    # REASON: Use current constraint bindings and preserve upper-limb ownership admission.
    from src.rig.arm_ik import _resolve_arm_controls
    from src.rig.ik import _resolve_leg_controls
    from src.rig.pose import _resolve_rig_root
    from src.scene_transaction_integrity import _require_existing_arm_ik_controller_ownership

    # [UPDATED 2026-12-03T15:38:02+08:00] TASK: 全身统一架构收敛 / 6-1
    # _clear_existing_animation_data selects only the assembly Root and verified controls.
    if root_obj is not None or arm_obj.parent is not None:
        root_obj = _resolve_rig_root(arm_obj, root_obj)
    targets = [arm_obj]
    if root_obj is not None:
        targets.append(root_obj)

    _require_existing_arm_ik_controller_ownership(
        arm_obj,
        scope="sequence_animation_cleanup",
    )

    # [UPDATED 2026-12-03T14:56:51+08:00] TASK: 全身统一架构收敛 / 6-1
    # _clear_existing_animation_data verifies lower-limb bindings before clearing any animation.
    targets.extend(
        _resolve_leg_controls(
            arm_obj, allow_missing=True
        ).values()
    )

    targets.extend(_resolve_arm_controls(arm_obj, allow_missing=True).values())

    seen_controller_ptrs = set()
    for obj in targets:
        obj_ptr = int(obj.as_pointer())
        if obj_ptr in seen_controller_ptrs:
            continue
        seen_controller_ptrs.add(obj_ptr)

        if obj.animation_data is not None:
            obj.animation_data_clear()
