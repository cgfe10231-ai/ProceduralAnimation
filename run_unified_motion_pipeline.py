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

# 本文件目前混合承载多种业务。
# 上述禁令适用于本文件中的全部动画业务。
# 现有人体执行职责仍受原有统一人体控制合同约束。

"""Unified Motion Pipeline Integration (Task 6G-C-R3B-2).

Chains all 4 procedural locomotion actions through the unified MotionPlanner,
KinematicBridgeExecutor, and WholeBodyController architecture:
1. StartStopWalkAction (204 frames: Idle -> Accelerate -> Steady Walk -> Decelerate -> Stop)
2. RunAction (96 frames: 4 cycles of running gait with alternating single stance and dual-foot flight)
3. SprintStartAction (114 frames: Static set crouch -> push-off burst -> sprint acceleration)
4. SprintBrakeAction (38 frames: High-speed handoff -> active brake footwork -> stable bilateral stop)

Saves directly playable Blender file: output/unified_motion_integration.blend (452 frames).
"""

import math
import os
import sys
from typing import Any, Dict

import bpy
from mathutils import Vector

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.animation.sequence import (
    set_playback_end,
    set_playback_fps,
    set_playback_start,
)
from src.camera.motion import keyframe_pipeline_follow_camera
from src.camera.controller import setup_pipeline_tracking_camera
from src.character.builder import build_character
from src.config import PipelineConfig
from src.human_model import initialize_human_model
from src.motion.framework import (
    MotionPlanner,
    StartStopWalkAction,
    create_initial_motion_state,
)
from src.motion.run_cycle import RunAction
from src.motion.sprint_start import SprintStartAction
from src.motion.sprint_brake import SprintBrakeAction
from src.render.engine import configure_render
from src.rig.arm_ik import setup_arm_ik
from src.rig.builder import bind_character_to_rig, build_rig
from src.rig.ik import setup_leg_ik
from src.rig.pose import reset_pose


def setup_camera_and_lighting(config: PipelineConfig):
    """Cleanly create PipelineCamera with Track-To target and sun illumination."""
    scene = bpy.context.scene

    cam_obj, target_obj = setup_pipeline_tracking_camera(scene, config)

    # 4. Sun light for viewport clarity
    light_data = bpy.data.lights.new(name="PipelineSunLight", type="SUN")
    light_data.energy = 2.5
    light_obj = bpy.data.objects.new("PipelineSunLight", light_data)
    light_obj.location = Vector((5.0, -10.0, 10.0))
    light_obj.rotation_euler = (math.radians(45.0), math.radians(15.0), math.radians(30.0))
    scene.collection.objects.link(light_obj)

    return cam_obj, target_obj


def build_unified_scene(config: PipelineConfig, *, include_human_model: bool = False):
    """Set up character, armature, leg IK, arm IK, ground plane, lighting, and camera."""
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    for mesh in list(bpy.data.meshes):
        bpy.data.meshes.remove(mesh, do_unlink=True)
    for arm in list(bpy.data.armatures):
        bpy.data.armatures.remove(arm, do_unlink=True)

    # 1. Ground plane at Z=0.0
    bpy.ops.mesh.primitive_plane_add(size=40.0, location=(0.0, 0.0, 0.0))
    ground_obj = bpy.context.active_object
    ground_obj.name = "GroundPlane"

    # 2. Character & Rig
    build_character(config)
    arm_obj = build_rig(config)
    bind_character_to_rig(arm_obj)
    reset_pose(arm_obj)
    root_obj = arm_obj.parent or bpy.data.objects.get("CharacterRoot")
    setup_leg_ik(arm_obj)
    setup_arm_ik(arm_obj)

    # 3. Camera & Lighting
    setup_camera_and_lighting(config)

    bpy.context.view_layer.update()
    # [UPDATED 2026-12-05T19:40:44+08:00] TASK 1-2
    # FUNCTION: build_unified_scene
    # SOURCE: existing unified character and rig assembly
    # PURPOSE: Return the initialized model to the formal pipeline when requested.
    # REASON: Retain the historical two-object unpacking contract for other callers.
    if include_human_model:
        return arm_obj, root_obj, initialize_human_model(arm_obj, root_obj)
    return arm_obj, root_obj


def run_unified_motion_pipeline(config: PipelineConfig = None) -> Dict[str, Any]:
    if config is None:
        config = PipelineConfig()

    print("=" * 80)
    print("PROCEDURAL ANIMATION PIPELINE: TASK 6G-C-R3B-2 UNIFIED MOTION INTEGRATION")
    print("=" * 80)

    arm_obj, root_obj, human_model = build_unified_scene(config, include_human_model=True)

    planner = MotionPlanner(config, armature_obj=arm_obj, human_model=human_model)
    planner.add_action(StartStopWalkAction())
    planner.add_action(SprintStartAction())
    planner.add_action(SprintBrakeAction())
    planner.add_action(RunAction(cycles=4))

    print("\n[PLANNER] Executing unified 4-action sequence via KinematicBridgeExecutor...")
    plan_result = planner.execute()

    total_frames = plan_result["total_frames"]
    unreachable = plan_result["unreachable_count"]
    print(f"\n[PLANNER] Completed: {total_frames} frames, {unreachable} unreachable events.")

    scene = bpy.context.scene
    set_playback_start(scene, 1)
    set_playback_end(scene, total_frames)
    set_playback_fps(scene, config.fps)

    # Configure camera and smooth tracking target across 452 frames
    configure_render(config)
    keyframe_pipeline_follow_camera(scene, plan_result["frame_records"], total_frames)

    scene.frame_set(1)
    bpy.context.view_layer.update()

    out_dir = os.path.join(PROJECT_ROOT, "output")
    os.makedirs(out_dir, exist_ok=True)
    blend_path = os.path.join(out_dir, "unified_motion_integration.blend")

    bpy.ops.wm.save_as_mainfile(filepath=blend_path)
    print(f"\n[OUTPUT] Unified motion integration blend saved: {blend_path}")
    print(f"[OUTPUT] File size: {os.path.getsize(blend_path)} bytes")
    print("=" * 80)
    print("R3B-2 UNIFIED MOTION INTEGRATION PIPELINE COMPLETED SUCCESSFULLY!")
    print("=" * 80)

    return {
        "total_frames": total_frames,
        "unreachable_count": unreachable,
        "blend_path": blend_path,
        "action_names": [res.action_name for res in plan_result["action_results"]],
        "total_displacement": plan_result["total_root_displacement"],
    }


if __name__ == "__main__":
    run_unified_motion_pipeline()
