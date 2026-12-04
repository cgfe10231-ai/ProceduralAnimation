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

"""Set camera positions and keyframe camera and look-at target motion."""

from __future__ import annotations

import bpy
from mathutils import Vector


# [UPDATED 2026-12-04T16:20:35+08:00] TASK: 动画专项 / 3-9 / 05
# FUNCTION: _resolve_pipeline_camera_resources
# PURPOSE: Resolve the named camera and its bound Look-at Target in the caller's scene.
# REASON: Restrict camera animation writes to the typed pair confirmed by the Track-To relationship.
def _resolve_pipeline_camera_resources(scene: bpy.types.Scene):
    camera = scene.objects.get("PipelineCamera")
    target = scene.objects.get("CameraLookAtTarget")
    if camera is None or camera.type != "CAMERA" or target is None or target.type != "EMPTY":
        return None, None
    if not any(
        constraint.type == "TRACK_TO" and constraint.target == target
        for constraint in camera.constraints
    ):
        return None, None
    return camera, target


# [UPDATED 2026-12-04T15:37:04+08:00] TASK: 动画专项 / 3-6
# FUNCTION: keyframe_pipeline_follow_camera
# SOURCE: src/animation/presentation.py:1056-1080
# PURPOSE: Animate the camera from completed pipeline frame records.
# REASON: Keep camera behavior in its independent observation and presentation module.
# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: keyframe_pipeline_follow_camera
# SOURCE: run_unified_motion_pipeline.py:162-181
# PURPOSE: Animate the independent camera against completed frame records using existing playback samples.
# REASON: Move the approved animation responsibility to the unified animation package.
def keyframe_pipeline_follow_camera(scene: bpy.types.Scene, frame_records, total_frames: int):
    cam_obj, target_obj = _resolve_pipeline_camera_resources(scene)

    if cam_obj and target_obj:
        if cam_obj.animation_data:
            cam_obj.animation_data_clear()
        if target_obj.animation_data:
            target_obj.animation_data_clear()

        # Keyframe camera tracking smoothly following character
        for r in frame_records:
            f = r["frame"]
            if f == 1 or f == total_frames or f % 12 == 0:
                # [UPDATED 2026-12-04T16:20:35+08:00] TASK: 动画专项 / 3-9 / 02
                # FUNCTION: keyframe_pipeline_follow_camera
                # PURPOSE: Use the already recorded Root position and explicit keyframe index.
                # REASON: Camera follow keys do not require evaluating the human scene.
                ry = r["root_y"]
                target_obj.location = Vector((0.0, ry, 0.90))
                cam_obj.location = Vector((-3.60, ry - 3.20, 1.85))
                target_obj.keyframe_insert("location", frame=f)
                cam_obj.keyframe_insert("location", frame=f)


# [UPDATED 2026-12-04T15:37:04+08:00] TASK: 动画专项 / 3-6
# FUNCTION: frame_pipeline_corridor_camera
# SOURCE: src/animation/presentation.py:1153-1168
# PURPOSE: Set the existing corridor view and clear old camera animation.
# REASON: Keep camera behavior in its independent observation and presentation module.
# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: frame_pipeline_corridor_camera
# SOURCE: src/motion/walk_cycle_prototype.py:133-142, src/motion/forward_walk_prototype.py:138-147, src/motion/start_stop_walk_prototype.py:101-110, run_motion_framework_prototype.py:94-103, run_run_prototype.py:118-128, run_contact_walk_integration.py:285-295
# PURPOSE: Set the existing pipeline camera and target to each caller's established framing.
# REASON: Move the approved animation responsibility to the unified animation package.
def frame_pipeline_corridor_camera(camera_location, target_location):
    cam_obj, target_obj = _resolve_pipeline_camera_resources(bpy.context.scene)
    if cam_obj and target_obj:
        if cam_obj.animation_data:
            cam_obj.animation_data_clear()
        if target_obj.animation_data:
            target_obj.animation_data_clear()
        cam_obj.location = Vector(camera_location)
        target_obj.location = Vector(target_location)
        bpy.context.view_layer.update()


# [UPDATED 2026-12-04T15:37:04+08:00] TASK: 动画专项 / 3-6
# FUNCTION: keyframe_pipeline_preview_camera
# SOURCE: src/animation/presentation.py:1171-1184
# PURPOSE: Keyframe the existing preview camera and target positions.
# REASON: Keep camera behavior in its independent observation and presentation module.
# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: keyframe_pipeline_preview_camera
# SOURCE: src/character/prototype.py:112-119, src/rig/prototype.py:155-162, src/rig/ik_prototype.py:266-273, src/rig/foot_contact_prototype.py:375-382
# PURPOSE: Set the existing pipeline camera and target to each caller's established framing.
# REASON: Move the approved animation responsibility to the unified animation package.
def keyframe_pipeline_preview_camera(camera_location, target_location, frame: int):
    cam_obj, target_obj = _resolve_pipeline_camera_resources(bpy.context.scene)
    if cam_obj and target_obj:
        cam_obj.location = camera_location
        target_obj.location = target_location
        cam_obj.keyframe_insert(data_path="location", frame=frame)
        target_obj.keyframe_insert(data_path="location", frame=frame)
        bpy.context.view_layer.update()


# [UPDATED 2026-12-04T15:37:04+08:00] TASK: 动画专项 / 3-6
# FUNCTION: prepare_sprint_preview_camera
# SOURCE: src/animation/presentation.py:1187-1198
# PURPOSE: Resolve and clear the existing sprint preview camera and target.
# REASON: Keep camera behavior in its independent observation and presentation module.
# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: prepare_sprint_preview_camera
# SOURCE: run_sprint_prototype.py:71-75, run_sprint_brake_prototype.py:71-75
# PURPOSE: Resolve the existing preview camera and target and clear their old animation.
# REASON: Move the approved animation responsibility to the unified animation package.
def prepare_sprint_preview_camera():
    cam, tgt = _resolve_pipeline_camera_resources(bpy.context.scene)
    for obj in (cam, tgt):
        if obj and obj.animation_data:
            obj.animation_data_clear()
    return cam, tgt


# [UPDATED 2026-12-04T15:37:04+08:00] TASK: 动画专项 / 3-6
# FUNCTION: position_sprint_preview_camera
# SOURCE: src/animation/presentation.py:1201-1209
# PURPOSE: Position the sprint preview camera using its recorded Root position.
# REASON: Keep camera behavior in its independent observation and presentation module.
# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: position_sprint_preview_camera
# SOURCE: run_sprint_prototype.py:80-82, run_sprint_brake_prototype.py:81-83
# PURPOSE: Position the existing preview camera from the rendered frame's recorded Root position.
# REASON: Move the approved animation responsibility to the unified animation package.
def position_sprint_preview_camera(cam, tgt, start_x, ry):
    if cam and tgt:
        cam.location = Vector((start_x - 3.6, ry + 3.9, 1.5))
        tgt.location = Vector((start_x, ry + 0.3, 0.88))


# [UPDATED 2026-12-04T15:37:04+08:00] TASK: 动画专项 / 3-6
# FUNCTION: _keyframe_baseline_camera_trajectory
# SOURCE: src/animation/presentation.py:74-91
# PURPOSE: Set the three existing baseline camera trajectory keyframes.
# REASON: Keep camera behavior in its independent observation and presentation module.
def _keyframe_baseline_camera_trajectory(cam, target_obj, config):
    # 4. Keyframe motion: Wide overview at Frame 1 -> Tracking mid-path at Frame 180 -> Tracking exit at Frame 360
    # Frame 1: Establishing view of character start/stand area
    cam.location = (10.0, -14.0, 7.0)
    target_obj.location = (0.0, -8.0, 1.0)
    cam.keyframe_insert(data_path="location", frame=config.frame_start)
    target_obj.keyframe_insert(data_path="location", frame=config.frame_start)

    # Frame 180: Closer medium framing observing walking & turn area
    cam.location = (8.0, -3.0, 5.0)
    target_obj.location = (0.0, 0.0, 1.0)
    cam.keyframe_insert(data_path="location", frame=180)
    target_obj.keyframe_insert(data_path="location", frame=180)

    # Frame 360: Low tracking shot framing exit trajectory
    cam.location = (6.0, 5.0, 4.5)
    target_obj.location = (3.5, 7.0, 1.0)
    cam.keyframe_insert(data_path="location", frame=config.frame_end)
    target_obj.keyframe_insert(data_path="location", frame=config.frame_end)
