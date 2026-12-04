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

"""AnimationData cleanup for resources confirmed by the sequence initializer."""

from typing import Iterable

import bpy


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: _clear_existing_animation_data
# SOURCE: src/motion/walk_cycle.py:79-124
# PURPOSE: Clear prior AnimationData from the resolved and admitted sequence resources.
# REASON: Move the approved animation responsibility to the unified animation package.
# [UPDATED 2026-12-04T14:58:56+08:00] TASK: 动画专项 / 3-1
# FUNCTION: _clear_existing_animation_data
# SOURCE: src/animation/sequence.py:61-108
# PURPOSE: Clear each confirmed resource's existing AnimationData once in input order.
# REASON: Keep rig identity and controller ownership checks in the human execution chain.
def _clear_existing_animation_data(targets: Iterable[bpy.types.Object]) -> None:
    """Clear old animation from the resources confirmed by the caller."""
    seen_controller_ptrs = set()
    for obj in targets:
        obj_ptr = int(obj.as_pointer())
        if obj_ptr in seen_controller_ptrs:
            continue
        seen_controller_ptrs.add(obj_ptr)

        if obj.animation_data is not None:
            obj.animation_data_clear()
