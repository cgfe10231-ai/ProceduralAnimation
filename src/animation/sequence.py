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

"""Playback sequence settings."""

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
