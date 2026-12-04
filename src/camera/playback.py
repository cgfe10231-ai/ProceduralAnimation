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

"""Sample evaluated camera state during playback."""

from __future__ import annotations

from typing import Tuple

import bpy


# [UPDATED 2026-12-04T15:37:04+08:00] TASK: 动画专项 / 3-6
# FUNCTION: get_camera_state_at_frame
# SOURCE: src/animation/presentation.py:96-109
# PURPOSE: Sample the evaluated camera at the requested playback frame.
# REASON: Keep camera behavior in its independent observation and presentation module.
# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: get_camera_state_at_frame
# SOURCE: src/camera/controller.py:80-88
# PURPOSE: Build or evaluate the existing baseline camera animation.
# REASON: Move the approved animation responsibility to the unified animation package.
# [UPDATED 2026-12-04T16:20:35+08:00] TASK: 动画专项 / 3-9 / 01
# FUNCTION: get_camera_state_at_frame
# PURPOSE: Read camera state at the requested evaluated scene frame.
# REASON: Leave scene time selection to the existing offline caller.
def get_camera_state_at_frame(cam_obj: bpy.types.Object, scene: bpy.types.Scene, frame: int) -> Tuple[tuple, tuple]:
    """Read camera position and rotation at the caller's evaluated frame."""
    if scene.frame_current != frame or scene.frame_subframe != 0.0:
        raise ValueError(
            f"Requested camera frame {frame} does not match scene {scene.name!r} "
            f"at frame {scene.frame_current} with subframe {scene.frame_subframe}"
        )
    # Force dependency graph evaluation
    depsgraph = bpy.context.evaluated_depsgraph_get()
    if depsgraph.scene != scene:
        raise ValueError(f"The evaluated dependency graph does not belong to scene {scene.name!r}")
    eval_cam = cam_obj.evaluated_get(depsgraph)
    loc = tuple(round(coord, 4) for coord in eval_cam.location)
    rot_euler = tuple(round(math_deg, 4) for math_deg in eval_cam.rotation_euler)
    return loc, rot_euler
