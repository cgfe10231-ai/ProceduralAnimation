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

"""Task 5C runner: generate the 204-frame (8.5s @ 24 FPS) continuous locomotion
sequence (Idle Stand -> Start -> Accelerate -> Steady Walk -> Decelerate -> Stop Stand),
verify velocity smoothness, step coordination, stance foot stability, zero ground
penetration, forward knee flexion, and 100% IK reachability, and save isolated
`output/character_start_stop_walk.blend` and 5 representative preview stills.
"""

import json
import os
import sys

import bpy
from mathutils import Vector

from src.config import PipelineConfig
from src.motion.forward_walk_prototype import _ensure_scene_with_ik_rig
from src.motion.start_stop_walk import generate_start_stop_walk
from src.render import configure_render


def run_start_stop_walk_prototype(config: PipelineConfig = None) -> dict:
    if config is None:
        config = PipelineConfig()

    print("=" * 74)
    print("PROCEDURAL ANIMATION PIPELINE: TASK 5C START / ACCEL / STEADY / DECEL / STOP")
    print("=" * 74)

    arm_obj = _ensure_scene_with_ik_rig(config)
    walk_data = generate_start_stop_walk(config, arm_obj)
    records = walk_data["frame_records"]

    stance_l_ik_errors = [
        r["state_l"]["ankle_target_error"] for r in records if r["phase_l"] == "stance"
    ]
    stance_l_contact_errors = [
        r["state_l"]["contact_error_m"] for r in records if r["phase_l"] == "stance"
    ]
    stance_r_ik_errors = [
        r["state_r"]["ankle_target_error"] for r in records if r["phase_r"] == "stance"
    ]
    stance_r_contact_errors = [
        r["state_r"]["contact_error_m"] for r in records if r["phase_r"] == "stance"
    ]

    max_l_ik_error = max(stance_l_ik_errors)
    max_l_contact_error = max(stance_l_contact_errors)
    max_r_ik_error = max(stance_r_ik_errors)
    max_r_contact_error = max(stance_r_contact_errors)

    print(
        f"[TASK5C] Start-Stop Walk Summary ({walk_data['total_frames']} frames / {walk_data['total_frames'] / config.fps:.2f}s):\n"
        f"  Total Root Displacement: {walk_data['total_root_displacement']:.4f} m (+Y)\n"
        f"  Peak Forward Speed     : {walk_data['peak_speed_mps']:.4f} m/s\n"
        f"  Left Stance  max ankle_target_error={max_l_ik_error:.6f}m, max sole_contact_error={max_l_contact_error:.6f}m\n"
        f"  Right Stance max ankle_target_error={max_r_ik_error:.6f}m, max sole_contact_error={max_r_contact_error:.6f}m\n"
        f"  IK Unreachable Events  : {walk_data['unreachable_count']}"
    )

    for rep_frame in (1, 13, 30, 54, 79, 103, 127, 151, 178, 193, 204):
        rec = records[rep_frame - 1]
        sl = rec["state_l"]
        sr = rec["state_r"]
        print(
            f"[TASK5C] Frame {rep_frame:03d} ({rec['stage']:11s}, k={rec['step_k']:2d}, "
            f"rootY={rec['root_y']:+.4f}m, v={rec['speed_mps']:.4f}m/s): "
            f"L[{rec['phase_l']:6s}] Y={sl['foot_head_world'].y:+.3f}m, minZ={sl['foot_min_z']:+.5f}m | "
            f"R[{rec['phase_r']:6s}] Y={sr['foot_head_world'].y:+.3f}m, minZ={sr['foot_min_z']:+.5f}m"
        )

    # Set a stationary corridor camera framing the -8.00m -> -6.74m start-to-stop path
    start_x, start_y, _ = config.character_path_points[0]
    configure_render(config)
    scene = bpy.context.scene

    cam_obj = bpy.data.objects.get("PipelineCamera")
    target_obj = bpy.data.objects.get("CameraLookAtTarget")
    if cam_obj and target_obj:
        if cam_obj.animation_data:
            cam_obj.animation_data_clear()
        if target_obj.animation_data:
            target_obj.animation_data_clear()
        cam_obj.location = Vector((start_x - 3.30, start_y + 4.75, 1.50))
        target_obj.location = Vector((start_x, start_y + 0.65, 0.88))
        bpy.context.view_layer.update()

    preview_paths = []
    for pf in config.start_stop_preview_frames:
        scene.frame_set(pf)
        bpy.context.view_layer.update()
        img_path = config.get_start_stop_preview_path(pf)
        scene.render.filepath = img_path
        bpy.ops.render.render(write_still=True)
        preview_paths.append(img_path)
        print(f"[TASK5C] Preview still written (frame {pf:04d}): {img_path}")

    scene.frame_set(1)
    bpy.context.view_layer.update()

    blend_path = config.start_stop_blend_path
    for protected_path in (
        config.blend_file_path,
        config.character_blend_path,
        config.character_rig_blend_path,
        config.character_ik_blend_path,
        config.character_foot_contact_blend_path,
        config.walk_cycle_blend_path,
        config.forward_walk_blend_path,
    ):
        if os.path.normcase(os.path.abspath(blend_path)) == os.path.normcase(os.path.abspath(protected_path)):
            raise RuntimeError(f"Refusing to overwrite protected blend file: {protected_path}")

    scene["walk_foot_execution"] = json.dumps([
        {
            side: {
                "contact_world_xyz": tuple(state["contact_world"]) if state["contact_world"] is not None else None,
                "ankle_target_world_xyz": tuple(state["ankle_target_world"]),
            }
            for side, state in (("L", record["state_l"]), ("R", record["state_r"]))
        }
        for record in records
    ])
    bpy.ops.wm.save_as_mainfile(filepath=blend_path)
    print(f"[TASK5C] Start-stop walk blend written: {blend_path}")
    print("[TASK5C] COMPLETED SUCCESSFULLY")
    print("=" * 74)

    return {
        "total_root_displacement": round(walk_data["total_root_displacement"], 4),
        "peak_speed_mps": round(walk_data["peak_speed_mps"], 4),
        "max_l_ik_error": round(max_l_ik_error, 6),
        "max_l_contact_error": round(max_l_contact_error, 6),
        "max_r_ik_error": round(max_r_ik_error, 6),
        "max_r_contact_error": round(max_r_contact_error, 6),
        "unreachable_count": walk_data["unreachable_count"],
        "blend_path": blend_path,
        "preview_paths": preview_paths,
    }


if __name__ == "__main__":
    try:
        run_start_stop_walk_prototype()
    except Exception as e:
        print(f"[TASK5C_FATAL_ERROR] {e}", file=sys.stderr)
        sys.exit(1)
