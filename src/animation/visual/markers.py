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

"""Build and animate independent contact and control visualization markers."""

from __future__ import annotations

from typing import Dict, Tuple

import bpy
from mathutils import Euler, Matrix, Vector


# [UPDATED 2026-12-04T15:52:47+08:00] TASK: 动画专项 / 3-7
# FUNCTION: _get_or_create_material
# SOURCE: run_arm_ik_prototype.py:79-86
# PURPOSE: Create or reuse viewport materials for visual markers.
# REASON: Move the existing visual-resource responsibility to its owning animation module.
def _get_or_create_material(name: str, diffuse_color: Tuple[float, float, float, float]) -> bpy.types.Material:
    """Create or retrieve a simple colored viewport material."""
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)
        mat.diffuse_color = diffuse_color
        mat.roughness = 0.4
    return mat


# [UPDATED 2026-12-04T15:52:47+08:00] TASK: 动画专项 / 3-7
# FUNCTION: _create_arrow_marker
# SOURCE: run_contact_walk_integration.py:95-119
# PURPOSE: Share the original normal-arrow geometry across visual marker consumers.
# REASON: Move the existing visual-resource responsibility to its owning animation module.
def _create_arrow_marker(name: str, color: Tuple[float, float, float, float], length: float = 0.16) -> bpy.types.Object:
    """Create a directional arrow mesh pointing along +Z."""
    mesh = bpy.data.meshes.new(f"{name}_Mesh")
    obj = bpy.data.objects.new(name, mesh)

    r = 0.012
    tip_r = 0.032
    tip_start = length * 0.65
    verts = [
        (-r, -r, 0.0), (r, -r, 0.0), (r, r, 0.0), (-r, r, 0.0),
        (-r, -r, tip_start), (r, -r, tip_start), (r, r, tip_start), (-r, r, tip_start),
        (-tip_r, -tip_r, tip_start), (tip_r, -tip_r, tip_start), (tip_r, tip_r, tip_start), (-tip_r, tip_r, tip_start),
        (0.0, 0.0, length),
    ]
    faces = [
        (0, 1, 2, 3), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7),
        (8, 9, 10, 11),
        (8, 9, 12), (9, 10, 12), (10, 11, 12), (11, 8, 12),
    ]
    mesh.from_pydata(verts, [], faces)
    mesh.update()

    mat = _get_or_create_material(f"{name}_Mat", color)
    obj.data.materials.append(mat)
    return obj


# [UPDATED 2026-12-04T15:52:47+08:00] TASK: 动画专项 / 3-7
# FUNCTION: _create_octahedron
# SOURCE: run_contact_walk_integration.py:122-136
# PURPOSE: Share the original octahedron marker geometry across visual marker consumers.
# REASON: Move the existing visual-resource responsibility to its owning animation module.
def _create_octahedron(name: str, color: Tuple[float, float, float, float], size: float = 0.035) -> bpy.types.Object:
    """Create an octahedron marker object."""
    mesh = bpy.data.meshes.new(f"{name}_Mesh")
    obj = bpy.data.objects.new(name, mesh)
    s = size
    verts = [(0, 0, s), (0, 0, -s), (s, 0, 0), (-s, 0, 0), (0, s, 0), (0, -s, 0)]
    faces = [
        (0, 2, 4), (0, 4, 3), (0, 3, 5), (0, 5, 2),
        (1, 4, 2), (1, 3, 4), (1, 5, 3), (1, 2, 5),
    ]
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    mat = _get_or_create_material(f"{name}_Mat", color)
    obj.data.materials.append(mat)
    return obj


# [UPDATED 2026-12-04T15:52:47+08:00] TASK: 动画专项 / 3-7
# FUNCTION: _create_visual_markers
# SOURCE: src/animation/presentation.py:326-393
# PURPOSE: Create markers attached to the already resolved arm controls.
# REASON: Move the existing visual-resource responsibility to its owning animation module.
# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: _create_visual_markers
# SOURCE: run_arm_ik_prototype.py:87-152
# PURPOSE: Retain the retired prototype's independent visual resources.
# REASON: Move the approved animation responsibility to the unified animation package.
def _create_visual_markers(controls: Dict[str, bpy.types.Object]) -> Dict[str, bpy.types.Object]:
    """Create clean, colored visual markers parented to IK and Pole targets."""
    scene = bpy.context.scene
    markers_col = scene.collection.children.get("Markers")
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
        # [UPDATED 2026-12-04T16:20:35+08:00] TASK: 动画专项 / 3-9 / 05
        # FUNCTION: _create_visual_markers
        # PURPOSE: Limit cleanup to the matching visual mesh parented to the supplied controller.
        # REASON: Keep unrelated and shared same-name objects out of marker deletion.
        existing = markers_col.objects.get(marker_name)
        if (
            existing is not None
            and existing.type == "MESH"
            and parent_obj is not None
            and existing.parent == parent_obj
            and len(existing.users_collection) == 1
            and existing.users_scene == (scene,)
        ):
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


# [UPDATED 2026-12-04T15:52:47+08:00] TASK: 动画专项 / 3-7
# FUNCTION: create_contact_markers
# SOURCE: src/animation/presentation.py:401-441
# PURPOSE: Create the original four-limb contact visualization markers.
# REASON: Move the existing visual-resource responsibility to its owning animation module.
# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: create_contact_markers
# SOURCE: run_contact_model_prototype.py:194-232
# PURPOSE: Retain the retired prototype's independent visual resources.
# REASON: Move the approved animation responsibility to the unified animation package.
def create_contact_markers() -> Dict[str, Tuple[bpy.types.Object, bpy.types.Object]]:
    """Create anchor sphere and normal arrow for all 4 limbs."""
    markers_col = bpy.data.collections.get("ContactMarkers")
    if markers_col is None:
        markers_col = bpy.data.collections.new("ContactMarkers")
        bpy.context.scene.collection.children.link(markers_col)

    palette = {
        "foot_L": (0.15, 0.85, 0.25, 1.0),  # Green: ground unilateral
        "foot_R": (0.15, 0.85, 0.25, 1.0),  # Green: ground / Yellow for wall
        "hand_L": (0.15, 0.55, 0.95, 1.0),  # Blue: grasp ledge
        "hand_R": (0.95, 0.45, 0.15, 1.0),  # Orange/Coral: vault touch
    }

    markers: Dict[str, Tuple[bpy.types.Object, bpy.types.Object]] = {}
    for limb, col in palette.items():
        # Octahedron anchor sphere
        mesh = bpy.data.meshes.new(f"Marker_Anchor_{limb}_Mesh")
        obj_sphere = bpy.data.objects.new(f"Marker_Anchor_{limb}", mesh)
        markers_col.objects.link(obj_sphere)

        s = 0.035
        verts = [(0, 0, s), (0, 0, -s), (s, 0, 0), (-s, 0, 0), (0, s, 0), (0, -s, 0)]
        faces = [
            (0, 2, 4), (0, 4, 3), (0, 3, 5), (0, 5, 2),
            (1, 4, 2), (1, 3, 4), (1, 5, 3), (1, 2, 5),
        ]
        mesh.from_pydata(verts, [], faces)
        mesh.update()
        mat = _get_or_create_material(f"Mat_Anchor_{limb}", col)
        obj_sphere.data.materials.append(mat)

        # Normal arrow
        obj_arrow = _create_arrow_marker(f"Marker_Normal_{limb}", col, length=0.16)
        markers_col.objects.link(obj_arrow)

        markers[limb] = (obj_sphere, obj_arrow)

    return markers


# [UPDATED 2026-12-04T15:52:47+08:00] TASK: 动画专项 / 3-7
# FUNCTION: create_obstacle_markers
# SOURCE: src/animation/presentation.py:449-473
# PURPOSE: Create the original obstacle contact visualization markers.
# REASON: Move the existing visual-resource responsibility to its owning animation module.
# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: create_obstacle_markers
# SOURCE: run_contact_obstacle_integration.py:221-243
# PURPOSE: Retain the retired prototype's independent visual resources.
# REASON: Move the approved animation responsibility to the unified animation package.
def create_obstacle_markers() -> Dict[str, Tuple[bpy.types.Object, bpy.types.Object]]:
    """Create anchor octahedron and normal arrow for all 4 limbs."""
    markers_col = bpy.data.collections.get("ContactMarkers")
    if markers_col is None:
        markers_col = bpy.data.collections.new("ContactMarkers")
        bpy.context.scene.collection.children.link(markers_col)

    palette = {
        "foot_L": (0.15, 0.88, 0.28, 1.0),  # Green
        "foot_R": (0.15, 0.88, 0.28, 1.0),  # Green
        "hand_L": (0.15, 0.65, 0.95, 1.0),  # Blue (ledge grasp)
        "hand_R": (0.95, 0.45, 0.15, 1.0),  # Orange (vault touch)
    }

    markers: Dict[str, Tuple[bpy.types.Object, bpy.types.Object]] = {}
    for limb, col in palette.items():
        anchor = _create_octahedron(f"Marker_Anchor_{limb}", col, size=0.035)
        arrow = _create_arrow_marker(f"Marker_Normal_{limb}", col, length=0.16)
        markers_col.objects.link(anchor)
        markers_col.objects.link(arrow)
        markers[limb] = (anchor, arrow)

    return markers


# [UPDATED 2026-12-04T15:52:47+08:00] TASK: 动画专项 / 3-7
# FUNCTION: create_contact_walk_markers
# SOURCE: src/animation/presentation.py:652-670
# PURPOSE: Create and link the existing left and right foot contact walk markers.
# REASON: Move the existing visual-resource responsibility to its owning animation module.
# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: create_contact_walk_markers
# SOURCE: run_contact_walk_integration.py:172-185
# PURPOSE: Create ContactMarkers and the original left and right anchor and normal objects.
# REASON: Move the approved animation responsibility to the unified animation package.
def create_contact_walk_markers():
    # 3. Create visual contact markers
    markers_col = bpy.data.collections.get("ContactMarkers")
    if markers_col is None:
        markers_col = bpy.data.collections.new("ContactMarkers")
        bpy.context.scene.collection.children.link(markers_col)

    green_color = (0.15, 0.88, 0.28, 1.0)
    anchor_L = _create_octahedron("Marker_Anchor_foot_L", green_color, size=0.030)
    arrow_L = _create_arrow_marker("Marker_Normal_foot_L", green_color, length=0.15)
    anchor_R = _create_octahedron("Marker_Anchor_foot_R", green_color, size=0.030)
    arrow_R = _create_arrow_marker("Marker_Normal_foot_R", green_color, length=0.15)

    for m_obj in (anchor_L, arrow_L, anchor_R, arrow_R):
        markers_col.objects.link(m_obj)

    return anchor_L, arrow_L, anchor_R, arrow_R


# [UPDATED 2026-12-04T15:52:47+08:00] TASK: 动画专项 / 3-7
# FUNCTION: keyframe_contact_walk_markers
# SOURCE: src/animation/presentation.py:678-714
# PURPOSE: Keyframe the markers from recorded contact positions and stance flags.
# REASON: Move the existing visual-resource responsibility to its owning animation module.
# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: keyframe_contact_walk_markers
# SOURCE: run_contact_walk_integration.py:243-276
# PURPOSE: Publish contact marker poses using the already recorded stance and positions.
# REASON: Move the approved animation responsibility to the unified animation package.
def keyframe_contact_walk_markers(
    frame, is_l_stance, pos_l, is_r_stance, pos_r, anchor_L, arrow_L, anchor_R, arrow_R,
):
    # Keyframe visual markers:
    # Left foot marker
    if is_l_stance:
        anchor_L.location = Vector((pos_l[0], pos_l[1], 0.0))
        anchor_L.scale = Vector((1.0, 1.0, 1.0))
        arrow_L.location = Vector((pos_l[0], pos_l[1], 0.0))
        arrow_L.scale = Vector((1.0, 1.0, 1.0))
        arrow_L.rotation_euler = Euler((0.0, 0.0, 0.0))
    else:
        anchor_L.scale = Vector((0.0, 0.0, 0.0))
        arrow_L.scale = Vector((0.0, 0.0, 0.0))

    anchor_L.keyframe_insert("location", frame=frame)
    anchor_L.keyframe_insert("scale", frame=frame)
    arrow_L.keyframe_insert("location", frame=frame)
    arrow_L.keyframe_insert("scale", frame=frame)
    arrow_L.keyframe_insert("rotation_euler", frame=frame)

    # Right foot marker
    if is_r_stance:
        anchor_R.location = Vector((pos_r[0], pos_r[1], 0.0))
        anchor_R.scale = Vector((1.0, 1.0, 1.0))
        arrow_R.location = Vector((pos_r[0], pos_r[1], 0.0))
        arrow_R.scale = Vector((1.0, 1.0, 1.0))
        arrow_R.rotation_euler = Euler((0.0, 0.0, 0.0))
    else:
        anchor_R.scale = Vector((0.0, 0.0, 0.0))
        arrow_R.scale = Vector((0.0, 0.0, 0.0))

    anchor_R.keyframe_insert("location", frame=frame)
    anchor_R.keyframe_insert("scale", frame=frame)
    arrow_R.keyframe_insert("location", frame=frame)
    arrow_R.keyframe_insert("scale", frame=frame)
    arrow_R.keyframe_insert("rotation_euler", frame=frame)
