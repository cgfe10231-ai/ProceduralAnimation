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

"""Build cameras from static viewpoints and station presets."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Tuple

import bpy
from mathutils import Vector


# [UPDATED 2026-12-04T15:37:04+08:00] TASK: 动画专项 / 3-6
# FUNCTION: setup_task7a2_cameras_and_markers
# SOURCE: src/animation/presentation.py:414-476
# PURPOSE: Keep the terrain inspection viewpoints and timeline marker bindings.
# REASON: Keep camera behavior in its independent observation and presentation module.
# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: setup_task7a2_cameras_and_markers
# SOURCE: src/scene/playground_terrain_traversal.py:100-157
# PURPOSE: Configure terrain inspection cameras and timeline marker bindings.
# REASON: Move the approved animation responsibility to the unified animation package.
# [UPDATED 2026-12-04T16:20:35+08:00] TASK: 动画专项 / 3-9 / 05
# FUNCTION: setup_task7a2_cameras_and_markers
# PURPOSE: Reuse preset cameras only in the supplied character collection.
# REASON: Keep preset camera writes scoped to existing camera resources.
def setup_task7a2_cameras_and_markers(
    scene: bpy.types.Scene,
    char_col: bpy.types.Collection,
) -> Dict[str, bpy.types.Object]:
    """Create dedicated inspection cameras and timeline markers for Course B (Ramp)."""
    cam_specs = {
        "Task7A2_RampCam": {
            "location": (5.20, 15.00, 2.50),
            "look_at": (0.0, 16.50, 1.10),
            "lens": 32.0,
        },
        "Task7A2_OverviewCam": {
            "location": (7.50, 11.00, 4.20),
            "look_at": (0.0, 14.00, 0.80),
            "lens": 28.0,
        },
    }

    cameras: Dict[str, bpy.types.Object] = {}
    for cam_name, spec in cam_specs.items():
        cam_obj = char_col.objects.get(cam_name)
        if cam_obj is not None and cam_obj.type != "CAMERA":
            raise ValueError(f"{cam_name} in {char_col.name!r} must be a camera")
        if cam_obj is None:
            cam_data = bpy.data.cameras.new(cam_name)
            cam_obj = bpy.data.objects.new(cam_name, cam_data)
            char_col.objects.link(cam_obj)
        else:
            cam_data = cam_obj.data

        cam_data.lens = spec["lens"]
        cam_data.clip_start = 0.05
        cam_data.clip_end = 200.0
        loc = Vector(spec["location"])
        target = Vector(spec["look_at"])
        direction = (target - loc).normalized()
        rot_quat = direction.to_track_quat("-Z", "Y")
        cam_obj.location = loc
        cam_obj.rotation_mode = "XYZ"
        cam_obj.rotation_euler = rot_quat.to_euler("XYZ")
        cameras[cam_name] = cam_obj

    # Configure timeline markers
    scene.timeline_markers.clear()
    markers = [
        ("Ramp_Start", 1, "Task7A2_RampCam"),
        ("Ramp_UphillAscent", 49, "Task7A2_RampCam"),
        ("Ramp_BridgePlatform", 305, "Task7A2_RampCam"),
        ("Ramp_DownhillDescent", 401, "Task7A2_RampCam"),
        ("Ramp_FlatLanding", 609, "Task7A2_RampCam"),
        ("Ramp_Stop", 685, "Task7A2_RampCam"),
    ]
    for name, frame, cam_key in markers:
        m = scene.timeline_markers.new(name, frame=frame)
        if cam_key in cameras:
            m.camera = cameras[cam_key]

    scene.camera = cameras["Task7A2_RampCam"]
    bpy.context.view_layer.update()
    return cameras


# [UPDATED 2026-12-04T15:37:04+08:00] TASK: 动画专项 / 3-6
# FUNCTION: _setup_character_inspection_cameras
# SOURCE: src/animation/presentation.py:479-529
# PURPOSE: Keep the original character inspection camera configurations.
# REASON: Keep camera behavior in its independent observation and presentation module.
# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: _setup_character_inspection_cameras
# SOURCE: src/scene/playground_character_assembly.py:136-181
# PURPOSE: Create the existing character inspection cameras.
# REASON: Move the approved animation responsibility to the unified animation package.
# [UPDATED 2026-12-04T16:20:35+08:00] TASK: 动画专项 / 3-9 / 05
# FUNCTION: _setup_character_inspection_cameras
# PURPOSE: Reuse preset cameras only in the supplied character collection.
# REASON: Keep preset camera writes scoped to existing camera resources.
def _setup_character_inspection_cameras(char_col: bpy.types.Collection) -> Dict[str, bpy.types.Object]:
    """Create dedicated front, side, and isometric cameras inside the 'Character' collection
    aimed at the character corridor on Surface_FlatGround (Y in [-8.0, -6.74], Z in [0.0, 1.82]).
    """
    specs = {
        "Task7A1_CharFrontCam": {
            "location": (0.0, -4.60, 1.15),
            "look_at": (0.0, -7.40, 0.92),
            "lens": 38.0,
        },
        "Task7A1_CharSideCam": {
            "location": (3.10, -7.40, 1.05),
            "look_at": (0.0, -7.40, 0.90),
            "lens": 38.0,
        },
        "Task7A1_CharIsoCam": {
            "location": (2.55, -5.15, 1.65),
            "look_at": (0.0, -7.40, 0.90),
            "lens": 35.0,
        },
    }

    cameras: Dict[str, bpy.types.Object] = {}
    for cam_name, spec in specs.items():
        cam_obj = char_col.objects.get(cam_name)
        if cam_obj is not None and cam_obj.type != "CAMERA":
            raise ValueError(f"{cam_name} in {char_col.name!r} must be a camera")
        if cam_obj is None:
            cam_data = bpy.data.cameras.new(cam_name)
            cam_obj = bpy.data.objects.new(cam_name, cam_data)
            char_col.objects.link(cam_obj)
        else:
            cam_data = cam_obj.data

        cam_data.lens = spec["lens"]
        cam_data.clip_start = 0.05
        cam_data.clip_end = 100.0
        loc = Vector(spec["location"])
        target = Vector(spec["look_at"])
        direction = (target - loc).normalized()
        rot_quat = direction.to_track_quat("-Z", "Y")
        cam_obj.location = loc
        cam_obj.rotation_mode = "XYZ"
        cam_obj.rotation_euler = rot_quat.to_euler("XYZ")
        cameras[cam_name] = cam_obj

    bpy.context.view_layer.update()
    return cameras


# [UPDATED 2026-12-04T15:37:04+08:00] TASK: 动画专项 / 3-6
# FUNCTION: StationCameraPreset
# SOURCE: src/animation/presentation.py:532-545
# PURPOSE: Preserve the existing station camera preset data contract.
# REASON: Keep camera behavior in its independent observation and presentation module.
# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: StationCameraPreset
# SOURCE: src/scene/dynamics_visual_evidence.py:262-270
# PURPOSE: Keep the existing station camera presets and registration together.
# REASON: Move the approved animation responsibility to the unified animation package.
@dataclass
class StationCameraPreset:
    station_id: str
    station_index: int
    view_type: str  # "front", "side", "top"
    camera_name: str
    location: Tuple[float, float, float]
    look_at: Tuple[float, float, float]
    focal_length_mm: float = 35.0


# [UPDATED 2026-12-04T15:37:04+08:00] TASK: 动画专项 / 3-6
# FUNCTION: get_station_camera_presets
# SOURCE: src/animation/presentation.py:548-581
# PURPOSE: Return the original camera presets for all five dynamics stations.
# REASON: Keep camera behavior in its independent observation and presentation module.
# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: get_station_camera_presets
# SOURCE: src/scene/dynamics_visual_evidence.py:273-301
# PURPOSE: Keep the existing station camera presets and registration together.
# REASON: Move the approved animation responsibility to the unified animation package.
def get_station_camera_presets() -> List[StationCameraPreset]:
    """Define calibrated camera vantage points for all 5 stations and angles."""
    presets: List[StationCameraPreset] = [
        # Station 1: Static Support (X=-3.0, Y=-4.0)
        StationCameraPreset("scenario_1_static_support", 1, "front", "Cam_S1_Front", (0.0, -4.0, 1.2), (-3.0, -4.0, 0.8), 40.0),
        StationCameraPreset("scenario_1_static_support", 1, "side", "Cam_S1_Side", (-3.0, -6.8, 1.2), (-3.0, -4.0, 0.8), 40.0),
        StationCameraPreset("scenario_1_static_support", 1, "top", "Cam_S1_Top", (-3.0, -4.0, 4.5), (-3.0, -4.0, 0.8), 35.0),

        # Station 2: Gravity Free-Fall (X=-3.0, Y=-2.0, drops from Z=3.5 to 0.1)
        StationCameraPreset("scenario_2_free_fall", 2, "front", "Cam_S2_Front", (0.0, -2.0, 2.2), (-3.0, -2.0, 1.8), 35.0),
        StationCameraPreset("scenario_2_free_fall", 2, "side", "Cam_S2_Side", (-3.0, -5.2, 2.2), (-3.0, -2.0, 1.8), 35.0),
        StationCameraPreset("scenario_2_free_fall", 2, "top", "Cam_S2_Top", (-3.0, -2.0, 6.5), (-3.0, -2.0, 1.8), 30.0),

        # Station 3: Horizontal Acceleration (moves from X=-6.0 to +3.0 at Y=0.0)
        StationCameraPreset("scenario_3_horizontal_acceleration", 3, "front", "Cam_S3_Front", (5.0, 0.0, 1.4), (-1.5, 0.0, 1.0), 30.0),
        StationCameraPreset("scenario_3_horizontal_acceleration", 3, "side", "Cam_S3_Side", (-1.5, -6.8, 1.8), (-1.5, 0.0, 1.0), 24.0),
        StationCameraPreset("scenario_3_horizontal_acceleration", 3, "top", "Cam_S3_Top", (-1.5, 0.0, 8.5), (-1.5, 0.0, 1.0), 24.0),

        # Station 4: Friction Slip & Lag (moves from X=-6.0 to +3.0 at Y=2.0)
        StationCameraPreset("scenario_4_insufficient_friction", 4, "front", "Cam_S4_Front", (5.0, 2.0, 1.4), (-1.5, 2.0, 1.0), 30.0),
        StationCameraPreset("scenario_4_insufficient_friction", 4, "side", "Cam_S4_Side", (-1.5, -4.5, 1.8), (-1.5, 2.0, 1.0), 24.0),
        StationCameraPreset("scenario_4_insufficient_friction", 4, "top", "Cam_S4_Top", (-1.5, 2.0, 8.5), (-1.5, 2.0, 1.0), 24.0),

        # Station 5: Eccentric Roll Rotation (X=-3.0, Y=4.0)
        StationCameraPreset("scenario_5_eccentric_rotation", 5, "front", "Cam_S5_Front", (0.0, 4.0, 1.2), (-3.0, 4.0, 0.8), 38.0),
        StationCameraPreset("scenario_5_eccentric_rotation", 5, "side", "Cam_S5_Side", (-3.0, 1.2, 1.2), (-3.0, 4.0, 0.8), 38.0),
        StationCameraPreset("scenario_5_eccentric_rotation", 5, "top", "Cam_S5_Top", (-3.0, 4.0, 4.5), (-3.0, 4.0, 0.8), 35.0),
    ]
    return presets


# [UPDATED 2026-12-04T15:37:04+08:00] TASK: 动画专项 / 3-6
# FUNCTION: build_and_register_station_cameras
# SOURCE: src/animation/presentation.py:584-618
# PURPOSE: Apply the existing station presets to the inspection cameras.
# REASON: Keep camera behavior in its independent observation and presentation module.
# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: build_and_register_station_cameras
# SOURCE: src/scene/dynamics_visual_evidence.py:304-333
# PURPOSE: Keep the existing station camera presets and registration together.
# REASON: Move the approved animation responsibility to the unified animation package.
# [UPDATED 2026-12-04T16:20:35+08:00] TASK: 动画专项 / 3-9 / 05
# FUNCTION: build_and_register_station_cameras
# PURPOSE: Reuse station cameras from the scene's dynamics visualization collection.
# REASON: Keep station preset writes on the intended camera resources.
def build_and_register_station_cameras(scene: Any) -> Dict[str, Any]:
    """Create and register dedicated station cameras inside Playground_Dynamics_Visualization."""
    import bpy
    import mathutils

    viz_col = scene.collection.children.get("Playground_Dynamics_Visualization")
    if not viz_col:
        viz_col = bpy.data.collections.new("Playground_Dynamics_Visualization")
        scene.collection.children.link(viz_col)

    created_cams: Dict[str, Any] = {}
    for preset in get_station_camera_presets():
        cam_obj = viz_col.objects.get(preset.camera_name)
        if cam_obj is not None and cam_obj.type != "CAMERA":
            raise ValueError(f"{preset.camera_name} in {viz_col.name!r} must be a camera")
        if cam_obj is None:
            cam_data = bpy.data.cameras.new(preset.camera_name)
            cam_data.lens = preset.focal_length_mm
            cam_data.clip_start = 0.1
            cam_data.clip_end = 100.0
            cam_obj = bpy.data.objects.new(preset.camera_name, cam_data)
            viz_col.objects.link(cam_obj)

        cam_obj.location = preset.location
        cpos = mathutils.Vector(preset.location)
        tgt = mathutils.Vector(preset.look_at)
        direction = tgt - cpos
        cam_obj.rotation_mode = "QUATERNION"
        cam_obj.rotation_quaternion = direction.to_track_quat("-Z", "Y")
        created_cams[preset.camera_name] = cam_obj

    return created_cams
