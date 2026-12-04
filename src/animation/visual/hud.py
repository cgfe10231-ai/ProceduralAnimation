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

"""Display recorded control-chain diagnostics in the debug scene HUD."""

import bpy
from mathutils import Vector


_HUD_STAGES = (
    (
        "HUD_Stage_01_Environment", (2.8, 13.8, 3.2), "environment",
        "[1. ENVIRONMENT]\nQuery: {}\nTerrain Z: {} | Pitch: {}",
        (("query_pos", "{}"), ("terrain_height", "{}m"), ("slope_pitch_deg", "{} deg")),
    ),
    (
        "HUD_Stage_02_MotionPlanning", (2.8, 14.1, 3.0), "motion_planning",
        "[2. MOTION PLANNING]\nAction: {} | Step: {}\nPhase: L={} R={}",
        (("action_name", "{}"), ("active_step_k", "{}"), ("phase_L", "{}"), ("phase_R", "{}")),
    ),
    (
        "HUD_Stage_03_KinematicBridge", (2.8, 14.4, 2.8), "kinematic_bridge",
        "[3. KINEMATIC BRIDGE]\nRoot Target: {}\nPelvis Offset: {}",
        (("root_target", "{}"), ("pelvis_offset", "{}")),
    ),
    (
        "HUD_Stage_04_WholeBodyController", (2.8, 14.7, 2.6), "whole_body_controller",
        "[4. WHOLE BODY CONTROLLER]\nReachable: {} | Lock L={} R={}",
        (("is_all_reachable", "{}"), ("foot_L_locked", "{}"), ("foot_R_locked", "{}")),
    ),
    (
        "HUD_Stage_05_ActualArmature", (2.8, 15.0, 2.4), "actual_armature",
        "[5. ACTUAL ARMATURE]\nCoM: {} | Mass: {}",
        (("com_world", "{}"), ("mass_kg", "{} kg")),
    ),
    (
        "HUD_Stage_06_Validation", (2.8, 15.3, 2.2), "validation",
        "[6. VALIDATION METRICS]\nIK error L: {} | Reach: L={} R={}\nSTATUS: {}",
        (("ik_tracking_error_L_m", "{:.6f}m"), ("reach_L", "{}"), ("reach_R", "{}"), ("pass", "{}")),
    ),
)


# [UPDATED 2026-12-04T16:04:26+08:00] TASK: 动画专项 / 3-8
# FUNCTION: _setup_debug_hud
# SOURCE: src/animation/presentation.py:99-120
# PURPOSE: Build and initialize the six HUD text resources from the current diagnostic record.
# REASON: Display existing diagnostic data without preset measurements or verdicts.
def _setup_debug_hud(debug_scene, debug_col, debug_cam_obj, frame_records):
    # 3. 6 Structured HUD Diagnostic Text Boards
    frame = debug_scene.frame_current
    record = next((rec for rec in frame_records if rec.get("frame") == frame), {})

    for txt_name, loc, section, template, fields in _HUD_STAGES:
        txt_obj = debug_col.objects.get(txt_name)
        if txt_obj is None:
            curve_data = bpy.data.curves.new(txt_name, "FONT")
            txt_obj = bpy.data.objects.new(txt_name, curve_data)
            debug_col.objects.link(txt_obj)
        if txt_obj.type != "FONT":
            continue
        diagnostics = record.get(section) or {}
        values = []
        for field, display_format in fields:
            value = diagnostics.get(field)
            if field == "pass":
                display = "PASS" if value is True else "FAIL" if value is False else "UNMEASURED"
            else:
                display = "unmeasured" if value is None else display_format.format(value)
            values.append(display)
        txt_obj.data.body = template.format(*values)
        txt_obj.data.size = 0.08
        txt_obj.location = Vector(loc)
        # Face the debug camera
        dir_to_cam = (debug_cam_obj.location - txt_obj.location).normalized()
        txt_obj.rotation_euler = dir_to_cam.to_track_quat("Z", "Y").to_euler("XYZ")

    _embed_debug_hud_driver()


# [UPDATED 2026-12-04T16:04:26+08:00] TASK: 动画专项 / 3-8
# FUNCTION: _embed_debug_hud_driver
# SOURCE: src/animation/presentation.py:122-202
# PURPOSE: Write the self-contained HUD playback callback into the existing Blender Text resource.
# REASON: Keep frame-change display limited to FONT objects in the debug scene's presentation collection.
def _embed_debug_hud_driver():
    # 4. Embed Interactive Frame-Change Driver Script
    driver_script_name = "task7a2_debug_hud_driver.py"
    driver_text = bpy.data.texts.get(driver_script_name)
    if driver_text is None:
        driver_text = bpy.data.texts.new(driver_script_name)
    driver_text.from_string(
        '''# ============================================================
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

'''
        + f"_HUD_STAGES = {_HUD_STAGES!r}\n"
        + '''

def update_debug_hud(scene):
    if scene.name != "Task7A2_ControlChain_Debug":
        return
    debug_col = scene.collection.children.get("Task7A2_Debug_Visualization")
    if debug_col is None:
        return

    records_str = scene.get("task7a2_control_chain_diagnostics", "")
    try:
        records = json.loads(records_str) if records_str else []
    except (TypeError, ValueError):
        records = []
    if not isinstance(records, list):
        records = []

    frame = scene.frame_current
    record = next((rec for rec in records if isinstance(rec, dict) and rec.get("frame") == frame), {})

    # Update HUD text objects
    for txt_name, _, section, template, fields in _HUD_STAGES:
        txt_obj = debug_col.objects.get(txt_name)
        if txt_obj is None or txt_obj.type != "FONT":
            continue
        diagnostics = record.get(section) or {}
        values = []
        for field, display_format in fields:
            value = diagnostics.get(field)
            if field == "pass":
                display = "PASS" if value is True else "FAIL" if value is False else "UNMEASURED"
            else:
                display = "unmeasured" if value is None else display_format.format(value)
            values.append(display)
        txt_obj.data.body = template.format(*values)


if update_debug_hud not in bpy.app.handlers.frame_change_post:
    bpy.app.handlers.frame_change_post.append(update_debug_hud)
'''
    )
    driver_text.use_module = True
