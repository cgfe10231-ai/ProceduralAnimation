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

"""Debug animation presentation and HUD resources."""

from __future__ import annotations

from typing import List

import bpy
from mathutils import Vector

from src.camera.controller import _setup_control_chain_debug_camera


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: setup_control_chain_debug_presentation
# SOURCE: src/scene/playground_terrain_traversal.py:182-335
# PURPOSE: Build the debug-only collection, camera, keyframed indicators and embedded HUD.
# REASON: Move the approved animation responsibility to the unified animation package.
def setup_control_chain_debug_presentation(debug_scene: bpy.types.Scene, frame_records: List[dict]):
    # Create dedicated Debug Visualization collection
    debug_col = bpy.data.collections.get("Task7A2_Debug_Visualization")
    if debug_col is None:
        debug_col = bpy.data.collections.new("Task7A2_Debug_Visualization")
    if debug_col.name not in debug_scene.collection.children:
        debug_scene.collection.children.link(debug_col)

    debug_cam_obj = _setup_control_chain_debug_camera(debug_scene, debug_col)

    # 2. 3D Keyframed Visual Indicators
    def _get_or_create_empty(name: str, display_type: str = "SPHERE", size: float = 0.10) -> bpy.types.Object:
        obj = bpy.data.objects.get(name)
        if obj is None:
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

    # 3. 6 Structured HUD Diagnostic Text Boards
    hud_stages = [
        ("HUD_Stage_01_Environment", (2.8, 13.8, 3.2), "[ENVIRONMENT] Surface: ramp_up | Height: 0.0m | Pitch: 15.0 deg"),
        ("HUD_Stage_02_MotionPlanning", (2.8, 14.1, 3.0), "[MOTION PLANNING] Action: TerrainWalk | Step: steady | Phase: L=stance R=swing"),
        ("HUD_Stage_03_KinematicBridge", (2.8, 14.4, 2.8), "[KINEMATIC BRIDGE] Root Target: (0, 12, 0.3) | Pelvis Offset: (0, 0, -0.063)"),
        ("HUD_Stage_04_WholeBodyController", (2.8, 14.7, 2.6), "[WHOLE BODY CONTROLLER] Reachable: True | Foot Lock: L=True R=False | Unmet: 0"),
        ("HUD_Stage_05_ActualArmature", (2.8, 15.0, 2.4), "[ACTUAL ARMATURE] CoM: (0, 12, 1.1) | Mass: 70.0kg | ROM: 0 violations"),
        ("HUD_Stage_06_Validation", (2.8, 15.3, 2.2), "[VALIDATION METRICS] Stance Drift: 0.000000m | Stretch: 0.000001m | STATUS: PASS"),
    ]

    for txt_name, loc, initial_body in hud_stages:
        txt_obj = bpy.data.objects.get(txt_name)
        if txt_obj is None:
            curve_data = bpy.data.curves.new(txt_name, "FONT")
            txt_obj = bpy.data.objects.new(txt_name, curve_data)
            debug_col.objects.link(txt_obj)
        txt_obj.data.body = initial_body
        txt_obj.data.size = 0.08
        txt_obj.location = Vector(loc)
        # Face the debug camera
        dir_to_cam = (debug_cam_obj.location - txt_obj.location).normalized()
        txt_obj.rotation_euler = dir_to_cam.to_track_quat("Z", "Y").to_euler("XYZ")

    # 4. Embed Interactive Frame-Change Driver Script
    driver_script_name = "task7a2_debug_hud_driver.py"
    driver_text = bpy.data.texts.get(driver_script_name)
    if driver_text is None:
        driver_text = bpy.data.texts.new(driver_script_name)
    driver_text.from_string('''# ============================================================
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

import bpy
import json

def update_debug_hud(scene):
    if scene.name != "Task7A2_ControlChain_Debug":
        return
    records_str = scene.get("task7a2_control_chain_diagnostics", "")
    if not records_str:
        return
    try:
        records = json.loads(records_str)
    except Exception:
        return
    frame = scene.frame_current
    rec = next((r for r in records if r["frame"] == frame), None)
    if rec is None:
        return

    # Update HUD text objects
    env_txt = bpy.data.objects.get("HUD_Stage_01_Environment")
    if env_txt:
        e = rec.get("environment", {})
        env_txt.data.body = f"[1. ENVIRONMENT]\\nQuery: {e.get('query_pos')}\\nTerrain Z: {e.get('terrain_height')}m | Pitch: {e.get('slope_pitch_deg')} deg"

    mp_txt = bpy.data.objects.get("HUD_Stage_02_MotionPlanning")
    if mp_txt:
        m = rec.get("motion_planning", {})
        mp_txt.data.body = f"[2. MOTION PLANNING]\\nAction: {m.get('action_name')} | Step: {m.get('active_step_k')}\\nPhase: L={m.get('phase_L')} R={m.get('phase_R')}"

    kb_txt = bpy.data.objects.get("HUD_Stage_03_KinematicBridge")
    if kb_txt:
        k = rec.get("kinematic_bridge", {})
        kb_txt.data.body = f"[3. KINEMATIC BRIDGE]\\nRoot: {k.get('root_target')}\\nPelvis dz: {k.get('pelvis_offset')}"

    wbc_txt = bpy.data.objects.get("HUD_Stage_04_WholeBodyController")
    if wbc_txt:
        w = rec.get("whole_body_controller", {})
        wbc_txt.data.body = f"[4. WHOLE BODY CONTROLLER]\\nReachable: {w.get('is_all_reachable')} | Lock L/R: {w.get('foot_L_locked')}/{w.get('foot_R_locked')}"

    arm_txt = bpy.data.objects.get("HUD_Stage_05_ActualArmature")
    if arm_txt:
        a = rec.get("actual_armature", {})
        arm_txt.data.body = f"[5. ACTUAL ARMATURE]\\nCoM: {a.get('com_world')} | Mass: {a.get('mass_kg')} kg"

    val_txt = bpy.data.objects.get("HUD_Stage_06_Validation")
    if val_txt:
        v = rec.get("validation", {})
        tracking_l = v.get("ik_tracking_error_L_m")
        tracking_text = f"{tracking_l:.6f}m" if tracking_l is not None else "unmeasured"
        val_txt.data.body = f"[6. VALIDATION METRICS]\\nIK error L: {tracking_text} | Reach: L={v.get('reach_L')} R={v.get('reach_R')}\\nSTATUS: {'PASS' if v.get('pass') else 'FAIL'}"

if update_debug_hud not in bpy.app.handlers.frame_change_post:
    bpy.app.handlers.frame_change_post.append(update_debug_hud)
''')
    driver_text.use_module = True
