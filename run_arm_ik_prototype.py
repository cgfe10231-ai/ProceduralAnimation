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

"""Task 6F-A visual acceptance prototype runner: Arm IK and world-space control.

Builds an isolated interactive Blender scene (`output/character_arm_ik_prototype.blend`)
demonstrating the 5-phase visual acceptance timeline for two-bone arm IK:
  Phase 0 (Frames 1..20): Neutral standing rest pose
  Phase 1 (Frames 21..70): Sequential reach (L reaches forward, then R reaches outward)
  Phase 2 (Frames 71..110): Simultaneous bilateral motion without mutual interference
  Phase 3 (Frames 111..150): Fixed wrist position with 3D palm rotation
  Phase 4 (Frames 151..190): Fixed wrist position with elbow swivel via pole target
  Phase 5 (Frames 191..216): Smooth return to default neutral rest pose

Features:
- Concise colored markers on HandIK.L/R and ElbowPole.L/R for immediate 3D visualization.
- Dedicated camera framing upper body and arm motion.
- Fully self-contained .blend: opening and pressing Spacebar in Blender 5.1 plays the animation.
"""

import math
import os
import sys
from typing import Dict, Optional, Tuple

import bpy
from mathutils import Euler, Matrix, Vector

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.character.builder import build_character
from src.config import PipelineConfig
from src.lighting import setup_lighting
from src.rig.arm_ik import (
    ARM_IK_CONSTRAINT_NAMES,
    ARM_IK_TARGET_NAMES,
    ARM_POLE_TARGET_NAMES,
    DEFAULT_POLE_BACKWARD_OFFSET,
    DEFAULT_POLE_OUTWARD_OFFSET,
    HAND_ROT_CONSTRAINT_NAMES,
    SHOULDER_X_OFFSET,
    WRIST_REST_Z,
    reset_arm_ik,
    set_arm_ik_influence,
    setup_arm_ik,
)
from src.rig.builder import bind_character_to_rig, build_rig
from src.rig.ik import reset_leg_ik, setup_leg_ik
from src.rig.pose import reset_pose
from src.scene import setup_scene


def _get_or_create_material(name: str, diffuse_color: Tuple[float, float, float, float]) -> bpy.types.Material:
    """Create or retrieve a simple colored viewport material."""
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)
        mat.diffuse_color = diffuse_color
        mat.roughness = 0.4
    return mat


def _create_visual_markers(controls: Dict[str, bpy.types.Object]) -> Dict[str, bpy.types.Object]:
    """Create clean, colored visual markers parented to IK and Pole targets."""
    scene = bpy.context.scene
    markers_col = bpy.data.collections.get("Markers")
    if markers_col is None:
        markers_col = bpy.data.collections.new("Markers")
        scene.collection.children.link(markers_col)

    # Material color palette
    mat_hand_l = _get_or_create_material("Mat_Marker_Hand_L", (0.1, 0.5, 0.9, 1.0))   # Blue
    mat_hand_r = _get_or_create_material("Mat_Marker_Hand_R", (0.9, 0.3, 0.1, 1.0))   # Coral Red
    mat_pole_l = _get_or_create_material("Mat_Marker_Pole_L", (0.1, 0.8, 0.8, 1.0))   # Cyan
    mat_pole_r = _get_or_create_material("Mat_Marker_Pole_R", (0.9, 0.8, 0.1, 1.0))   # Yellow

    marker_specs = (
        ("HandIK.L", "Marker_HandIK_L", "CUBE", 0.032, mat_hand_l),
        ("HandIK.R", "Marker_HandIK_R", "CUBE", 0.032, mat_hand_r),
        ("ElbowPole.L", "Marker_ElbowPole_L", "SPHERE", 0.024, mat_pole_l),
        ("ElbowPole.R", "Marker_ElbowPole_R", "SPHERE", 0.024, mat_pole_r),
    )

    markers: Dict[str, bpy.types.Object] = {}
    for parent_name, marker_name, shape, size, mat in marker_specs:
        parent_obj = controls.get(parent_name)
        existing = bpy.data.objects.get(marker_name)
        if existing is not None:
            bpy.data.objects.remove(existing, do_unlink=True)

        mesh = bpy.data.meshes.new(f"{marker_name}_Mesh")
        marker_obj = bpy.data.objects.new(marker_name, mesh)
        markers_col.objects.link(marker_obj)

        if shape == "CUBE":
            # Simple cube geometry centered at origin
            hs = size * 0.5
            verts = [
                (-hs, -hs, -hs), (hs, -hs, -hs), (hs, hs, -hs), (-hs, hs, -hs),
                (-hs, -hs, hs), (hs, -hs, hs), (hs, hs, hs), (-hs, hs, hs),
            ]
            faces = [
                (0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4),
                (2, 3, 7, 6), (0, 3, 7, 4), (1, 2, 6, 5),
            ]
            mesh.from_pydata(verts, [], faces)
        else:
            # Simple octahedron / diamond for sphere marker
            r = size
            verts = [(0, 0, r), (0, 0, -r), (r, 0, 0), (-r, 0, 0), (0, r, 0), (0, -r, 0)]
            faces = [
                (0, 2, 4), (0, 4, 3), (0, 3, 5), (0, 5, 2),
                (1, 2, 4), (1, 4, 3), (1, 3, 5), (1, 5, 2),
            ]
            mesh.from_pydata(verts, [], faces)

        mesh.update()
        marker_obj.data.materials.append(mat)

        if parent_obj is not None:
            marker_obj.parent = parent_obj
            marker_obj.matrix_parent_inverse = Matrix.Identity(4)
            marker_obj.location = Vector((0.0, 0.0, 0.0))
            marker_obj.rotation_euler = Euler((0.0, 0.0, 0.0), "XYZ")

        markers[marker_name] = marker_obj

    return markers


def _setup_visual_camera(config: PipelineConfig) -> bpy.types.Object:
    """Create dedicated camera framing character upper body and arms."""
    scene = bpy.context.scene
    cam_col = bpy.data.collections.get("Camera")
    if cam_col is None:
        cam_col = bpy.data.collections.new("Camera")
        scene.collection.children.link(cam_col)

    cam_obj = bpy.data.objects.get("ArmIKCamera")
    if cam_obj is None:
        cam_data = bpy.data.cameras.new("ArmIKCameraData")
        cam_obj = bpy.data.objects.new("ArmIKCamera", cam_data)
        cam_col.objects.link(cam_obj)

    cam_obj.data.lens = 45.0  # 45mm lens for clear perspective without barrel distortion
    scene.camera = cam_obj

    # Position camera front-right at chest height
    cam_obj.location = Vector((1.75, -5.50, 1.55))

    target_obj = bpy.data.objects.get("ArmIKCameraTarget")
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


# Historical Task 6F-A pose references (in CharacterRoot local space).
# # Timeline keyframe specifications
# # Coordinates in CharacterRoot local space:
# # Root is at (0.0, -8.0, 0.0). Local offsets match world relative to root.
# # Rest positions:
# # L wrist: (-0.24, 0.00, 0.98), R wrist: (0.24, 0.00, 0.98)
# # L pole: (-0.32, -0.40, 1.24), R pole: (0.32, -0.40, 1.24)
#
# rest_l_pos = Vector((-0.24, 0.00, 0.98))
# rest_r_pos = Vector((0.24, 0.00, 0.98))
# rest_l_rot = Euler((0.0, 0.0, 0.0), "XYZ")
# rest_r_rot = Euler((0.0, 0.0, 0.0), "XYZ")
# rest_l_pole = Vector((-0.32, -0.40, 1.24))
# rest_r_pole = Vector((0.32, -0.40, 1.24))
#
# # Working chest position for Phases 2, 3, 4:
# work_l_pos = Vector((-0.22, 0.25, 1.28))
# work_r_pos = Vector((0.22, 0.25, 1.28))
#
# keyframes_data = [
#     # Frame, (L_pos, L_rot, L_pole), (R_pos, R_rot, R_pole)
#     # ---------------------------------------------------------------------
#     # Phase 0: Standing Neutral Rest (Frames 1..20)
#     # ---------------------------------------------------------------------
#     (1,
#      (rest_l_pos, rest_l_rot, rest_l_pole),
#      (rest_r_pos, rest_r_rot, rest_r_pole)),
#     (20,
#      (rest_l_pos, rest_l_rot, rest_l_pole),
#      (rest_r_pos, rest_r_rot, rest_r_pole)),
#
#     # ---------------------------------------------------------------------
#     # Phase 1: Sequential Reaching (Frames 21..70)
#     # Subphase 1A: Left hand reaches forward
#     # ---------------------------------------------------------------------
#     (35,
#      (Vector((-0.24, 0.28, 1.30)), rest_l_rot, Vector((-0.32, -0.38, 1.25))),
#      (rest_r_pos, rest_r_rot, rest_r_pole)),
#     (45,
#      (Vector((-0.24, 0.28, 1.30)), rest_l_rot, Vector((-0.32, -0.38, 1.25))),
#      (rest_r_pos, rest_r_rot, rest_r_pole)),
#
#     # Subphase 1B: Left relaxes slightly, Right reaches outward-forward
#     (52,
#      (Vector((-0.24, 0.10, 1.08)), rest_l_rot, rest_l_pole),
#      (rest_r_pos, rest_r_rot, rest_r_pole)),
#     (62,
#      (Vector((-0.24, 0.10, 1.08)), rest_l_rot, rest_l_pole),
#      (Vector((0.40, 0.22, 1.22)), rest_r_rot, Vector((0.46, -0.35, 1.22)))),
#     (70,
#      (Vector((-0.24, 0.10, 1.08)), rest_l_rot, rest_l_pole),
#      (Vector((0.40, 0.22, 1.22)), rest_r_rot, Vector((0.46, -0.35, 1.22)))),
#
#     # ---------------------------------------------------------------------
#     # Phase 2: Simultaneous Bilateral Motion without Mutual Interference (Frames 71..110)
#     # ---------------------------------------------------------------------
#     (88,
#      (Vector((-0.18, 0.25, 1.48)), rest_l_rot, Vector((-0.28, -0.35, 1.35))),
#      (Vector((0.30, 0.28, 1.12)), rest_r_rot, Vector((0.40, -0.38, 1.15)))),
#     (98,
#      (Vector((-0.18, 0.25, 1.48)), rest_l_rot, Vector((-0.28, -0.35, 1.35))),
#      (Vector((0.30, 0.28, 1.12)), rest_r_rot, Vector((0.40, -0.38, 1.15)))),
#     (110,
#      (work_l_pos, rest_l_rot, rest_l_pole),
#      (work_r_pos, rest_r_rot, rest_r_pole)),
#
#     # ---------------------------------------------------------------------
#     # Phase 3: Fixed Wrist Position with 3D Palm Rotation (Frames 111..150)
#     # Wrist position stays STRICTLY LOCKED at work_l_pos / work_r_pos
#     # ---------------------------------------------------------------------
#     (112,
#      (work_l_pos, rest_l_rot, rest_l_pole),
#      (work_r_pos, rest_r_rot, rest_r_pole)),
#     (124,
#      (work_l_pos, Euler((math.radians(35.0), math.radians(-25.0), math.radians(40.0)), "XYZ"), rest_l_pole),
#      (work_r_pos, rest_r_rot, rest_r_pole)),
#     (136,
#      (work_l_pos, Euler((math.radians(-25.0), math.radians(30.0), math.radians(-25.0)), "XYZ"), rest_l_pole),
#      (work_r_pos, rest_r_rot, rest_r_pole)),
#     (150,
#      (work_l_pos, rest_l_rot, rest_l_pole),
#      (work_r_pos, rest_r_rot, rest_r_pole)),
#
#     # ---------------------------------------------------------------------
#     # Phase 4: Fixed Wrist Position with Elbow Swivel via Pole Target (Frames 151..190)
#     # Right wrist position stays STRICTLY LOCKED at work_r_pos
#     # ---------------------------------------------------------------------
#     (152,
#      (work_l_pos, rest_l_rot, rest_l_pole),
#      (work_r_pos, rest_r_rot, rest_r_pole)),
#     (165,
#      (work_l_pos, rest_l_rot, rest_l_pole),
#      (work_r_pos, rest_r_rot, Vector((0.58, -0.25, 1.38)))),  # Elbow wings outward
#     (178,
#      (work_l_pos, rest_l_rot, rest_l_pole),
#      (work_r_pos, rest_r_rot, Vector((0.18, -0.48, 1.05)))),  # Elbow tucks inward
#     (190,
#      (work_l_pos, rest_l_rot, rest_l_pole),
#      (work_r_pos, rest_r_rot, rest_r_pole)),
#
#     # ---------------------------------------------------------------------
#     # Phase 5: Smooth Return to Default Neutral Rest Pose (Frames 191..216)
#     # ---------------------------------------------------------------------
#     (206,
#      (rest_l_pos, rest_l_rot, rest_l_pole),
#      (rest_r_pos, rest_r_rot, rest_r_pole)),
#     (216,
#      (rest_l_pos, rest_l_rot, rest_l_pole),
#      (rest_r_pos, rest_r_rot, rest_r_pole)),
# ]


# [UPDATED 2026-12-04T14:26:37+08:00] TASK: 动画专项 / 第一阶段 / BUG-01
# FUNCTION: generate_arm_ik_visual_prototype
# PURPOSE: Retire the standalone human animation runner.
# REASON: Remove direct IK control and human keyframe generation while retaining visual utilities.
if __name__ == "__main__":
    raise SystemExit("The standalone Arm IK visual animation generator has been retired.")
