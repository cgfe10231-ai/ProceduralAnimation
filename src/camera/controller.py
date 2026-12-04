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

# ============================================================
# PERMANENT ARCHITECTURAL RULE — CAMERA AUTHORITY
#
# 摄像机仅拥有观察、记录及视觉表现职责。
# 摄像机绝对不拥有人体控制权。
#
# 摄像机位置、朝向、FOV、焦距、投影、
# 镜头跟踪、镜头震动及视角切换，
# 只允许作用于摄像机及其独立表现资源。
#
# 禁止通过摄像机参数直接或间接修改人体几何、
# 人体比例、人体构型、Root、骨骼、IK/FK、
# 人体约束、人体接触及动力学状态。
#
# 第一人称、第三人称及其他观察视角
# 均不得成为修改人体实际状态的理由。
#
# 禁止通过人体缩放、网格变形、骨骼变形、
# 关节修正或人体姿态补偿实现摄像机视觉效果。
#
# 摄像机可以读取人体实际运动结果，
# 但不得将摄像机表现参数反向输入人体执行链。
#
# 摄像机回放及视觉采样不拥有人体逻辑时间控制权。
#
# 本规则属于永久架构禁令，不存在例外或备用模式。
# ============================================================

"""Initialize camera resources and configure camera-only constraints."""

from __future__ import annotations

import math
from typing import Dict

import bpy
from mathutils import Vector

from src.config import PipelineConfig

from .motion import _keyframe_baseline_camera_trajectory


# [UPDATED 2026-12-04T15:37:04+08:00] TASK: 动画专项 / 3-6
# FUNCTION: setup_camera
# SOURCE: src/animation/presentation.py:38-93
# PURPOSE: Initialize the existing camera and Track-To target.
# REASON: Keep camera behavior in its independent observation and presentation module.
# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: setup_camera
# SOURCE: src/camera/controller.py:28-78
# PURPOSE: Build or evaluate the existing baseline camera animation.
# REASON: Move the approved animation responsibility to the unified animation package.
def setup_camera(config: PipelineConfig, scene: bpy.types.Scene = None) -> Dict[str, bpy.types.Object]:
    """Create reusable camera with Track-To target and baseline keyframe trajectory."""
    if scene is None:
        scene = bpy.context.scene

    # Camera collection
    cam_collection = bpy.data.collections.new("Camera")
    scene.collection.children.link(cam_collection)

    # 1. Create Look-At Target (Empty object)
    bpy.ops.object.empty_add(type='PLAIN_AXES', location=(0.0, -8.0, 1.0))
    target_obj = bpy.context.active_object
    target_obj.name = "CameraLookAtTarget"
    scene.collection.objects.unlink(target_obj)
    cam_collection.objects.link(target_obj)

    # 2. Create Camera
    bpy.ops.object.camera_add(location=(10.0, -14.0, 7.0))
    cam = bpy.context.active_object
    cam.name = "PipelineCamera"
    cam.data.lens = config.camera_focal_length
    scene.camera = cam
    scene.collection.objects.unlink(cam)
    cam_collection.objects.link(cam)

    # 3. Add Track-To constraint pointing at target_obj
    track_constraint = cam.constraints.new(type='TRACK_TO')
    track_constraint.target = target_obj
    track_constraint.track_axis = 'TRACK_NEGATIVE_Z'
    track_constraint.up_axis = 'UP_Y'

    _keyframe_baseline_camera_trajectory(cam, target_obj, config)

    return {"camera": cam, "target": target_obj}


# [UPDATED 2026-12-04T15:37:04+08:00] TASK: 动画专项 / 3-6
# FUNCTION: _setup_visual_camera
# SOURCE: src/animation/presentation.py:696-737
# PURPOSE: Create the original ArmIK inspection camera and target.
# REASON: Keep camera behavior in its independent observation and presentation module.
# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: _setup_visual_camera
# SOURCE: run_arm_ik_prototype.py:155-191
# PURPOSE: Retain the retired prototype's independent visual resources.
# REASON: Move the approved animation responsibility to the unified animation package.
# [UPDATED 2026-12-04T16:20:35+08:00] TASK: 动画专项 / 3-9 / 05
# FUNCTION: _setup_visual_camera
# PURPOSE: Reuse the Arm IK inspection camera and target within this scene's Camera collection.
# REASON: Restrict camera and constraint writes to the corresponding typed camera resources.
def _setup_visual_camera(config: PipelineConfig) -> bpy.types.Object:
    """Create dedicated camera framing character upper body and arms."""
    scene = bpy.context.scene
    cam_col = scene.collection.children.get("Camera")
    if cam_col is None:
        cam_col = bpy.data.collections.new("Camera")
        scene.collection.children.link(cam_col)

    cam_obj = cam_col.objects.get("ArmIKCamera")
    target_obj = cam_col.objects.get("ArmIKCameraTarget")
    if cam_obj is not None and cam_obj.type != "CAMERA":
        raise ValueError("ArmIKCamera in the Camera collection must be a camera")
    if target_obj is not None and target_obj.type != "EMPTY":
        raise ValueError("ArmIKCameraTarget in the Camera collection must be an empty")
    if cam_obj is None:
        cam_data = bpy.data.cameras.new("ArmIKCameraData")
        cam_obj = bpy.data.objects.new("ArmIKCamera", cam_data)
        cam_col.objects.link(cam_obj)

    cam_obj.data.lens = 45.0  # 45mm lens for clear perspective without barrel distortion
    scene.camera = cam_obj

    # Position camera front-right at chest height
    cam_obj.location = Vector((1.75, -5.50, 1.55))

    if target_obj is None:
        target_obj = bpy.data.objects.new("ArmIKCameraTarget", None)
        target_obj.empty_display_type = "PLAIN_AXES"
        target_obj.empty_display_size = 0.05
        cam_col.objects.link(target_obj)

    target_obj.location = Vector((0.0, -7.85, 1.25))

    for con in list(cam_obj.constraints):
        cam_obj.constraints.remove(con)
    track = cam_obj.constraints.new(type="TRACK_TO")
    track.target = target_obj
    track.track_axis = "TRACK_NEGATIVE_Z"
    track.up_axis = "UP_Y"

    return cam_obj


# [UPDATED 2026-12-04T15:37:04+08:00] TASK: 动画专项 / 3-6
# FUNCTION: setup_playground_static_cameras
# SOURCE: src/animation/presentation.py:1002-1024
# PURPOSE: Create the two existing playground camera viewpoints.
# REASON: Keep camera behavior in its independent observation and presentation module.
# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: setup_playground_static_cameras
# SOURCE: src/scene/builder.py:506-522
# PURPOSE: Configure the same overview and close-up cameras independently of the lighting setup.
# REASON: Move the approved animation responsibility to the unified animation package.
def setup_playground_static_cameras(scene: bpy.types.Scene, col_lighting: bpy.types.Collection):
    # Main Overview Camera (Sweeping corridor view from elevated front angle)
    cam_over_data = bpy.data.cameras.new("PlaygroundOverviewCam")
    cam_over_data.lens = 28
    cam_over_obj = bpy.data.objects.new("PlaygroundOverviewCam", cam_over_data)
    cam_over_obj.location = (16.0, -8.0, 14.0)
    # Look down corridor
    cam_over_obj.rotation_euler = (math.radians(60.0), 0.0, math.radians(65.0))
    col_lighting.objects.link(cam_over_obj)
    scene.camera = cam_over_obj

    # Closeup Camera for Ramp and Wall Interaction
    cam_close_data = bpy.data.cameras.new("PlaygroundCloseUpCam")
    cam_close_data.lens = 35
    cam_close_obj = bpy.data.objects.new("PlaygroundCloseUpCam", cam_close_data)
    cam_close_obj.location = (6.5, 20.0, 3.5)
    cam_close_obj.rotation_euler = (math.radians(75.0), 0.0, math.radians(70.0))
    col_lighting.objects.link(cam_close_obj)


# [UPDATED 2026-12-04T15:37:04+08:00] TASK: 动画专项 / 3-6
# FUNCTION: setup_pipeline_tracking_camera
# SOURCE: src/animation/presentation.py:1027-1053
# PURPOSE: Create the pipeline camera and configure its Track-To target.
# REASON: Keep camera behavior in its independent observation and presentation module.
# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: setup_pipeline_tracking_camera
# SOURCE: run_unified_motion_pipeline.py:71-89
# PURPOSE: Configure PipelineCamera and its Track-To target.
# REASON: Move the approved animation responsibility to the unified animation package.
def setup_pipeline_tracking_camera(scene: bpy.types.Scene, config: PipelineConfig):
    # 1. Look-at Target
    target_obj = bpy.data.objects.new("CameraLookAtTarget", None)
    target_obj.empty_display_type = "PLAIN_AXES"
    target_obj.location = Vector((0.0, -8.0, 0.90))
    scene.collection.objects.link(target_obj)

    # 2. Camera
    cam_data = bpy.data.cameras.new("PipelineCameraData")
    cam_data.lens = config.camera_focal_length
    cam_obj = bpy.data.objects.new("PipelineCamera", cam_data)
    cam_obj.location = Vector((-3.60, -11.20, 1.85))
    scene.collection.objects.link(cam_obj)
    scene.camera = cam_obj

    # 3. Track-To constraint pointing at target_obj
    track = cam_obj.constraints.new(type="TRACK_TO")
    track.target = target_obj
    track.track_axis = "TRACK_NEGATIVE_Z"
    track.up_axis = "UP_Y"

    return cam_obj, target_obj


# [UPDATED 2026-12-04T15:37:04+08:00] TASK: 动画专项 / 3-6
# FUNCTION: _setup_dynamics_inspection_camera
# SOURCE: src/animation/presentation.py:388-409
# PURPOSE: Configure the existing dynamics inspection camera.
# REASON: Keep camera behavior in its independent observation and presentation module.
# [UPDATED 2026-12-04T16:20:35+08:00] TASK: 动画专项 / 3-9 / 05
# FUNCTION: _setup_dynamics_inspection_camera
# PURPOSE: Reuse the inspection and overview cameras from their scene collections.
# REASON: Keep camera configuration and selection scoped to the matching resources.
def _setup_dynamics_inspection_camera(scene, viz_col):
    # 4. Create Dedicated Inspection Camera
    cam_name = "DynamicsInspectionCam"
    insp_cam = viz_col.objects.get(cam_name)
    if insp_cam is not None and insp_cam.type != "CAMERA":
        raise ValueError(f"{cam_name} in {viz_col.name!r} must be a camera")
    if insp_cam is None:
        cam_data = bpy.data.cameras.new(cam_name)
        cam_data.lens = 32.0  # Wide angle to frame all 5 stations
        cam_data.clip_start = 0.1
        cam_data.clip_end = 100.0
        insp_cam = bpy.data.objects.new(cam_name, cam_data)
        viz_col.objects.link(insp_cam)

    # Positioned at elevated isometric vantage point looking toward the flat stations
    insp_cam.location = (4.5, 0.0, 6.2)
    # Rotation pointing toward (-4.0, 0.0, 1.0): tilt ~ 55 deg
    insp_cam.rotation_euler = (math.radians(58.0), 0.0, math.radians(90.0))

    # Keep PlaygroundOverviewCam as primary scene camera for regression compatibility
    lighting_col = scene.collection.children.get("Playground_Lighting_Cameras")
    cam_over = lighting_col.objects.get("PlaygroundOverviewCam") if lighting_col is not None else None
    if cam_over is not None and cam_over.type == "CAMERA":
        scene.camera = cam_over
    else:
        scene.camera = insp_cam


# [UPDATED 2026-12-04T15:37:04+08:00] TASK: 动画专项 / 3-6
# FUNCTION: _setup_control_chain_debug_camera
# SOURCE: src/animation/presentation.py:833-844
# PURPOSE: Configure and return the existing debug camera.
# REASON: Keep camera behavior in its independent observation and presentation module.
# [UPDATED 2026-12-04T16:20:35+08:00] TASK: 动画专项 / 3-9 / 05
# FUNCTION: _setup_control_chain_debug_camera
# PURPOSE: Reuse only the camera in the designated debug collection.
# REASON: Avoid camera property writes to unrelated same-name objects.
def _setup_control_chain_debug_camera(debug_scene, debug_col):
    # 1. Dedicated Debug Camera
    cam_name = "Task7A2_DebugCam"
    debug_cam_obj = debug_col.objects.get(cam_name)
    if debug_cam_obj is not None and debug_cam_obj.type != "CAMERA":
        raise ValueError(f"{cam_name} in {debug_col.name!r} must be a camera")
    if debug_cam_obj is None:
        cam_data = bpy.data.cameras.new(cam_name)
        debug_cam_obj = bpy.data.objects.new(cam_name, cam_data)
        debug_col.objects.link(debug_cam_obj)
    debug_cam_obj.data.lens = 28.0
    debug_cam_obj.location = Vector((4.50, 15.00, 2.80))
    direction = (Vector((0.0, 16.50, 1.00)) - debug_cam_obj.location).normalized()
    debug_cam_obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler("XYZ")
    debug_scene.camera = debug_cam_obj
    return debug_cam_obj
