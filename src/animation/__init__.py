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

"""Unified animation business exports."""

from .initialization import _clear_existing_animation_data
from .sequence import (
    set_playback_end,
    set_playback_fps,
    set_playback_start,
)
from .frame.binding import (
    _resolve_frame_animation_targets,
    get_action_fcurves,
    has_incompatible_root_rotation_keys,
)
from .frame.snapshot import (
    _capture_animation_curve_state,
    _capture_frame_animation_state,
    _record_frame_animation_changes,
)
from .frame.writer import (
    _apply_constraint_keyframe_interpolation,
    _write_frame_keyframes,
)
from .frame.recovery import (
    _restore_animation_curve_state,
    _restore_frame_animation_state,
)
from .frame.verification import _verify_frame_animation_state
from .visual.debug import setup_control_chain_debug_presentation
from .visual.dynamics import (
    quat_from_z_to_vector,
    inject_dynamics_visualization,
)
from .visual.markers import (
    _create_visual_markers,
    create_contact_markers,
    create_obstacle_markers,
    create_contact_walk_markers,
    keyframe_contact_walk_markers,
)

# [UPDATED 2026-12-04T16:20:35+08:00] TASK: 动画专项 / 3-9 / 04
# FUNCTION: animation package exports
# PURPOSE: Keep camera exports in the camera package.
# REASON: Preserve the animation-owned exports and their existing sources.
__all__ = [
    "_apply_constraint_keyframe_interpolation",
    "_capture_animation_curve_state",
    "_capture_frame_animation_state",
    "_clear_existing_animation_data",
    "_create_visual_markers",
    "_record_frame_animation_changes",
    "_resolve_frame_animation_targets",
    "_restore_animation_curve_state",
    "_restore_frame_animation_state",
    "_verify_frame_animation_state",
    "_write_frame_keyframes",
    "create_contact_markers",
    "create_contact_walk_markers",
    "create_obstacle_markers",
    "get_action_fcurves",
    "has_incompatible_root_rotation_keys",
    "inject_dynamics_visualization",
    "keyframe_contact_walk_markers",
    "quat_from_z_to_vector",
    "set_playback_end",
    "set_playback_fps",
    "set_playback_start",
    "setup_control_chain_debug_presentation",
]
