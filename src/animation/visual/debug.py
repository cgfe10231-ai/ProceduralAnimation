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

"""Animate independent control-chain debug indicators."""

from __future__ import annotations

from typing import List

import bpy
from mathutils import Vector

from src.camera.controller import _setup_control_chain_debug_camera

from .hud import _setup_debug_hud


# [UPDATED 2026-12-04T16:04:26+08:00] TASK: 动画专项 / 3-8
# FUNCTION: setup_control_chain_debug_presentation
# SOURCE: src/animation/presentation.py:39-202
# PURPOSE: Build the debug collection and animate existing diagnostic indicators.
# REASON: Keep HUD text and replay callbacks in their own visual module.
# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: setup_control_chain_debug_presentation
# SOURCE: src/scene/playground_terrain_traversal.py:182-335
# PURPOSE: Build the debug-only collection, camera, keyframed indicators and embedded HUD.
# REASON: Move the approved animation responsibility to the unified animation package.
def setup_control_chain_debug_presentation(debug_scene: bpy.types.Scene, frame_records: List[dict]):
    # Create dedicated Debug Visualization collection
    debug_col = debug_scene.collection.children.get("Task7A2_Debug_Visualization")
    if debug_col is None:
        debug_col = bpy.data.collections.new("Task7A2_Debug_Visualization")
        debug_scene.collection.children.link(debug_col)

    debug_cam_obj = _setup_control_chain_debug_camera(debug_scene, debug_col)

    # 2. 3D Keyframed Visual Indicators
    def _get_or_create_empty(name: str, display_type: str = "SPHERE", size: float = 0.10) -> bpy.types.Object:
        # [UPDATED 2026-12-04T16:20:35+08:00] TASK: 动画专项 / 3-9 / 05
        # FUNCTION: _get_or_create_empty
        # PURPOSE: Resolve existing EMPTY indicators from the debug collection.
        # REASON: Keep marker animation away from same-name objects in other collections.
        obj = debug_col.objects.get(name)
        if obj is None or obj.type != "EMPTY" or obj.users_scene != (debug_scene,):
            obj = bpy.data.objects.new(name, None)
            obj.empty_display_type = display_type
            obj.empty_display_size = size
            debug_col.objects.link(obj)
        return obj

    empty_tgt_l = _get_or_create_empty("Debug_TargetFoot_L", "SPHERE", 0.08)
    empty_tgt_r = _get_or_create_empty("Debug_TargetFoot_R", "SPHERE", 0.08)
    empty_com = _get_or_create_empty("Debug_CoM_Tracker", "CIRCLE", 0.12)
    empty_lock_l = _get_or_create_empty("Debug_LockIndicator_L", "SINGLE_ARROW", 0.15)
    empty_lock_r = _get_or_create_empty("Debug_LockIndicator_R", "SINGLE_ARROW", 0.15)

    # Keyframe indicators across all frames
    for rec in frame_records:
        f = rec["frame"]
        mp = rec.get("motion_planning", {})
        act = rec.get("actual_armature", {})
        val = rec.get("validation", {})
        wbc = rec.get("whole_body_controller", {})

        # Planned foot targets
        fl_xyz = mp.get("planned_foot_L", [0, 0, 0])
        fr_xyz = mp.get("planned_foot_R", [0, 0, 0])
        empty_tgt_l.location = Vector(fl_xyz)
        empty_tgt_l.keyframe_insert("location", frame=f)
        empty_tgt_r.location = Vector(fr_xyz)
        empty_tgt_r.keyframe_insert("location", frame=f)

        # CoM Tracker
        com_xyz = act.get("com_world", [0, 0, 0])
        empty_com.location = Vector(com_xyz)
        empty_com.keyframe_insert("location", frame=f)

        # Lock Indicators: point upward when locked, shrink when unlocked
        l_locked = wbc.get("foot_L_locked", False)
        r_locked = wbc.get("foot_R_locked", False)
        empty_lock_l.location = Vector(fl_xyz)
        empty_lock_l.scale = Vector((1.0, 1.0, 1.0)) if l_locked else Vector((0.001, 0.001, 0.001))
        empty_lock_l.keyframe_insert("location", frame=f)
        empty_lock_l.keyframe_insert("scale", frame=f)

        empty_lock_r.location = Vector(fr_xyz)
        empty_lock_r.scale = Vector((1.0, 1.0, 1.0)) if r_locked else Vector((0.001, 0.001, 0.001))
        empty_lock_r.keyframe_insert("location", frame=f)
        empty_lock_r.keyframe_insert("scale", frame=f)

    _setup_debug_hud(debug_scene, debug_col, debug_cam_obj, frame_records)
