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

"""Build derived dynamics visualization from existing offline scene results."""

from __future__ import annotations

import math
from typing import Any, Dict, Sequence, Tuple

from src.camera.controller import _setup_dynamics_inspection_camera

from ..sequence import set_playback_end, set_playback_start


# [UPDATED 2026-12-04T15:52:47+08:00] TASK: 动画专项 / 3-7
# FUNCTION: quat_from_z_to_vector
# SOURCE: src/animation/presentation.py:45-60
# PURPOSE: Preserve the original visual arrow direction and magnitude conversion.
# REASON: Move the existing visual-resource responsibility to its owning animation module.
# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: quat_from_z_to_vector
# SOURCE: src/scene/dynamics_visualizer.py:83-98
# PURPOSE: Orient the existing vector indicator.
# REASON: Move the approved animation responsibility to the unified animation package.
def quat_from_z_to_vector(v: Sequence[float]) -> Tuple[Tuple[float, float, float, float], float]:
    """Compute unit quaternion rotating default local +Z axis into 3D direction vector v."""
    vx, vy, vz = float(v[0]), float(v[1]), float(v[2])
    mag = math.sqrt(vx * vx + vy * vy + vz * vz)
    if mag < 1e-8:
        return (1.0, 0.0, 0.0, 0.0), 0.0
    nx, ny, nz = vx / mag, vy / mag, vz / mag
    dot = nz  # dot with (0, 0, 1)
    if dot > 0.9999999:
        return (1.0, 0.0, 0.0, 0.0), mag
    elif dot < -0.9999999:
        return (0.0, 1.0, 0.0, 0.0), mag  # 180 deg around X
    qw = 1.0 + dot
    qx, qy, qz = -ny, nx, 0.0
    qlen = math.sqrt(qw * qw + qx * qx + qy * qy + qz * qz)
    return (qw / qlen, qx / qlen, qy / qlen, qz / qlen), mag


# [UPDATED 2026-12-04T15:52:47+08:00] TASK: 动画专项 / 3-7
# FUNCTION: get_or_create_material
# SOURCE: src/scene/dynamics_visualizer.py:332-347
# PURPOSE: Create or reuse the original dynamics presentation material.
# REASON: Move the existing visual-resource responsibility to its owning animation module.
def get_or_create_material(name: str, color_rgba: Tuple[float, float, float, float], roughness: float = 0.5, alpha: float = 1.0):
    """Retrieve or create Blender material with Principled BSDF shader."""
    import bpy
    mat = bpy.data.materials.get(name)
    if not mat:
        mat = bpy.data.materials.new(name=name)
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        if bsdf:
            bsdf.inputs["Base Color"].default_value = color_rgba
            if "Roughness" in bsdf.inputs:
                bsdf.inputs["Roughness"].default_value = roughness
            if alpha < 0.999 and "Alpha" in bsdf.inputs:
                bsdf.inputs["Alpha"].default_value = alpha
                mat.blend_method = "BLEND"
    return mat


# [UPDATED 2026-12-04T15:52:47+08:00] TASK: 动画专项 / 3-7
# FUNCTION: create_arrow_mesh_data
# SOURCE: src/scene/dynamics_visualizer.py:350-389
# PURPOSE: Create or reuse the original unit-arrow mesh.
# REASON: Move the existing visual-resource responsibility to its owning animation module.
def create_arrow_mesh_data(name: str, length: float = 1.0, stem_radius: float = 0.025, head_length: float = 0.15, head_radius: float = 0.065):
    """Generate reusable unit arrow mesh pointing along local +Z axis with base at (0, 0, 0)."""
    import bpy
    existing = bpy.data.meshes.get(name)
    if existing:
        return existing

    num_sides = 8
    stem_len = max(0.05, length - head_length)
    verts = []
    # Base ring 0
    for i in range(num_sides):
        ang = 2.0 * math.pi * i / num_sides
        verts.append((stem_radius * math.cos(ang), stem_radius * math.sin(ang), 0.0))
    # Stem top ring 1
    for i in range(num_sides):
        ang = 2.0 * math.pi * i / num_sides
        verts.append((stem_radius * math.cos(ang), stem_radius * math.sin(ang), stem_len))
    # Head base ring 2
    for i in range(num_sides):
        ang = 2.0 * math.pi * i / num_sides
        verts.append((head_radius * math.cos(ang), head_radius * math.sin(ang), stem_len))
    # Tip vertex
    tip_idx = len(verts)
    verts.append((0.0, 0.0, length))

    faces = []
    for i in range(num_sides):
        i_next = (i + 1) % num_sides
        # Stem quad
        faces.append((i, i_next, num_sides + i_next, num_sides + i))
        # Head cone triangle
        faces.append((2 * num_sides + i, 2 * num_sides + i_next, tip_idx))
        # Head collar
        faces.append((num_sides + i, num_sides + i_next, 2 * num_sides + i_next, 2 * num_sides + i))

    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    return mesh


# [UPDATED 2026-12-04T15:52:47+08:00] TASK: 动画专项 / 3-7
# FUNCTION: inject_dynamics_visualization
# SOURCE: src/animation/presentation.py:68-318
# PURPOSE: Generate proxies, markers and keyframes from the existing offline dynamics results.
# REASON: Move the existing visual-resource responsibility to its owning animation module.
# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: inject_dynamics_visualization
# SOURCE: src/scene/dynamics_visualizer.py:406-675
# PURPOSE: Create and animate derived indicators from completed dynamics results.
# REASON: Move the approved animation responsibility to the unified animation package.
def inject_dynamics_visualization(
    scene: Any,
    scenarios_data: Dict[str, Any],
    collection_name: str = "Playground_Dynamics_Visualization",
) -> Any:
    """Instantiate and keyframe all 5 physical dynamics scenarios in the Blender scene.

    Preserves existing surface and visual collections completely intact.
    All dynamic indicators are linked into the dedicated `Playground_Dynamics_Visualization` collection.
    """
    import bpy

    # 1. Ensure dedicated collection
    viz_col = scene.collection.children.get(collection_name)
    if not viz_col:
        viz_col = bpy.data.collections.new(collection_name)
        scene.collection.children.link(viz_col)
    else:
        # Clean previous dynamics visual objects from collection
        # [UPDATED 2026-12-04T16:20:35+08:00] TASK: 动画专项 / 3-9 / 05
        # FUNCTION: inject_dynamics_visualization
        # PURPOSE: Restrict collection cleanup to this injector's named resources and expected object types.
        # REASON: Preserve cameras, unrelated objects and objects shared across collections or scenes.
        generated_types = {}
        for station_index, scenario in enumerate(scenarios_data.values(), 1):
            generated_types.update({
                f"Station_{station_index}_Label": "FONT",
                f"Dynamics_CoM_S{station_index}": "MESH",
                f"Dynamics_BodyProxy_S{station_index}": "MESH",
                f"Dynamics_TargetGhost_S{station_index}": "MESH",
                f"Dynamics_Trajectory_S{station_index}": "CURVE",
            })
            if scenario.get("has_angular_momentum", False):
                generated_types[f"Dynamics_AngMomArrow_S{station_index}"] = "MESH"
            for frame_telem in scenario["trajectory"].frames:
                for contact_id in frame_telem.actual_contact_forces:
                    generated_types[f"Dynamics_ContactDisc_S{station_index}_{contact_id}"] = "MESH"
                    generated_types[f"Dynamics_ForceArrow_S{station_index}_{contact_id}"] = "MESH"

        for obj in list(viz_col.objects):
            if (
                generated_types.get(obj.name) == obj.type
                and len(obj.users_collection) == 1
                and obj.users_scene == (scene,)
            ):
                bpy.data.objects.remove(obj, do_unlink=True)

    # 2. Reusable Materials
    mat_com = get_or_create_material("Mat_Dynamics_CoM", (0.0, 0.75, 1.0, 1.0), roughness=0.3)
    mat_body = get_or_create_material("Mat_Dynamics_BodyProxy", (0.15, 0.35, 0.75, 0.9), roughness=0.4)
    mat_ghost = get_or_create_material("Mat_Dynamics_TargetGhost", (1.0, 0.85, 0.1, 0.35), roughness=0.6, alpha=0.35)
    mat_contact = get_or_create_material("Mat_Dynamics_ContactDisc", (0.95, 0.45, 0.1, 1.0), roughness=0.5)
    mat_force = get_or_create_material("Mat_Dynamics_ForceArrow", (0.15, 0.95, 0.25, 1.0), roughness=0.3)
    mat_ang_mom = get_or_create_material("Mat_Dynamics_AngMomArrow", (0.95, 0.15, 0.85, 1.0), roughness=0.3)

    # Unit arrow mesh
    unit_arrow_mesh = create_arrow_mesh_data("Mesh_Dynamics_UnitArrow", length=1.0)

    # Force scale: 500 N = 1.0 m arrow length
    force_scale = 1.0 / 500.0
    ang_mom_scale = 1.0 / 500.0

    # 3. Setup timeline
    set_playback_start(scene, 1)
    set_playback_end(scene, 73)

    scenario_keys = list(scenarios_data.keys())

    for s_idx, s_key in enumerate(scenario_keys, 1):
        s_data = scenarios_data[s_key]
        traj: ClosedLoopSimulationTrajectory = s_data["trajectory"]
        frames = traj.frames
        station_x, station_y, _ = s_data["station_origin"]

        # A. Station Ground Text Label
        bpy.ops.object.text_add(location=(station_x - 1.2, station_y - 0.7, 0.02))
        lbl_obj = bpy.context.active_object
        lbl_obj.name = f"Station_{s_idx}_Label"
        lbl_obj.data.body = s_data["title"]
        lbl_obj.data.size = 0.22
        lbl_obj.data.extrude = 0.02
        lbl_obj.rotation_euler = (0.0, 0.0, 0.0)
        scene.collection.objects.unlink(lbl_obj)
        viz_col.objects.link(lbl_obj)

        # B. CoM Sphere
        bpy.ops.mesh.primitive_uv_sphere_add(radius=0.08, location=(0, 0, 0))
        com_obj = bpy.context.active_object
        com_obj.name = f"Dynamics_CoM_S{s_idx}"
        com_obj.data.materials.append(mat_com)
        scene.collection.objects.unlink(com_obj)
        viz_col.objects.link(com_obj)

        # C. Body Proxy Box (Aggregate rigid body indicator)
        bpy.ops.mesh.primitive_cube_add(size=1.0, scale=(0.30, 0.22, 0.45), location=(0, 0, 0))
        body_obj = bpy.context.active_object
        body_obj.name = f"Dynamics_BodyProxy_S{s_idx}"
        body_obj.rotation_mode = "QUATERNION"
        body_obj.data.materials.append(mat_body)
        scene.collection.objects.unlink(body_obj)
        viz_col.objects.link(body_obj)

        # D. Target Ghost (Wireframe/transparent marker)
        bpy.ops.mesh.primitive_cube_add(size=1.0, scale=(0.32, 0.24, 0.47), location=(0, 0, 0))
        ghost_obj = bpy.context.active_object
        ghost_obj.name = f"Dynamics_TargetGhost_S{s_idx}"
        ghost_obj.data.materials.append(mat_ghost)
        scene.collection.objects.unlink(ghost_obj)
        viz_col.objects.link(ghost_obj)

        # E. Angular Momentum Arrow (if applicable)
        ang_mom_obj = None
        if s_data.get("has_angular_momentum", False):
            ang_mom_obj = bpy.data.objects.new(f"Dynamics_AngMomArrow_S{s_idx}", unit_arrow_mesh)
            ang_mom_obj.rotation_mode = "QUATERNION"
            ang_mom_obj.data.materials.append(mat_ang_mom)
            viz_col.objects.link(ang_mom_obj)

        # F. Contact Points & Force Arrows
        # Determine unique contact IDs across frames
        unique_cids = set()
        for f in frames:
            for cid in f.actual_contact_forces.keys():
                unique_cids.add(cid)

        contact_objs: Dict[str, Tuple[bpy.types.Object, bpy.types.Object]] = {}
        for cid in sorted(unique_cids):
            # Disc
            bpy.ops.mesh.primitive_cylinder_add(radius=0.08, depth=0.015, location=(0, 0, 0))
            disc_obj = bpy.context.active_object
            disc_obj.name = f"Dynamics_ContactDisc_S{s_idx}_{cid}"
            disc_obj.data.materials.append(mat_contact)
            scene.collection.objects.unlink(disc_obj)
            viz_col.objects.link(disc_obj)

            # Dynamic Force Arrow
            arrow_obj = bpy.data.objects.new(f"Dynamics_ForceArrow_S{s_idx}_{cid}", unit_arrow_mesh)
            arrow_obj.rotation_mode = "QUATERNION"
            arrow_obj.data.materials.append(mat_force)
            viz_col.objects.link(arrow_obj)

            contact_objs[cid] = (disc_obj, arrow_obj)

        # Build 73 chronological states: S0 (t=0) at frame 1 ... S72 (t=3.0s) at frame 73
        timeline_samples = []
        dt = 1.0 / 24.0

        # [UPDATED 2026-12-04T16:20:35+08:00] TASK: 动画专项 / 3-9 / 03
        # FUNCTION: inject_dynamics_visualization
        # PURPOSE: Use the prepared frame contact positions and terminal reference.
        # REASON: Derived visuals consume scenario data without calling the numerical schedulers.
        visual_contact_positions = s_data["visual_contact_positions"]
        for k, frame_telem in enumerate(frames):
            curr_state = frame_telem.state_current
            c_map = visual_contact_positions[k]

            timeline_samples.append({
                "frame": k + 1,
                "timestamp": frame_telem.timestamp,
                "state": curr_state,
                "target_pos": frame_telem.motion_reference.target_com_position_world or curr_state.com_position_world,
                "contact_pos_map": c_map,
                "contact_forces": frame_telem.actual_contact_forces,
            })

        # Terminal state S72 at t = 72 * dt = 3.0s (frame 73)
        final_state = traj.final_state
        final_t = 72 * dt
        last_step = frames[-1]
        term_ref = s_data["terminal_reference"]
        term_tgt = term_ref.target_com_position_world or final_state.com_position_world
        final_c_map = visual_contact_positions[-1]

        timeline_samples.append({
            "frame": 73,
            "timestamp": final_t,
            "state": final_state,
            "target_pos": term_tgt,
            "contact_pos_map": final_c_map,
            "contact_forces": last_step.actual_contact_forces,
        })

        # G. Trajectory Spline Curve (73 points)
        curve_data = bpy.data.curves.new(f"Dynamics_TrajectoryData_S{s_idx}", type="CURVE")
        curve_data.dimensions = "3D"
        curve_data.bevel_depth = 0.015
        polyline = curve_data.splines.new("POLY")
        polyline.points.add(len(timeline_samples) - 1)

        traj_obj = bpy.data.objects.new(f"Dynamics_Trajectory_S{s_idx}", curve_data)
        traj_obj.data.materials.append(mat_com)
        viz_col.objects.link(traj_obj)

        # ---------------------------------------------------------------------
        # Keyframing Loop Across 73 Standardized States (S0 at F1 ... S72 at F73)
        # ---------------------------------------------------------------------
        for sample in timeline_samples:
            f_idx = sample["frame"]
            curr_state = sample["state"]
            p_actual = curr_state.com_position_world
            q_actual = curr_state.orientation_quat_world

            # 1. Update Trajectory Spline Point
            polyline.points[f_idx - 1].co = (p_actual[0], p_actual[1], p_actual[2], 1.0)

            # 2. CoM Sphere Location
            com_obj.location = p_actual
            com_obj.keyframe_insert("location", frame=f_idx)

            # 3. Body Proxy Position & Attitude
            body_obj.location = p_actual
            body_obj.rotation_quaternion = q_actual
            body_obj.keyframe_insert("location", frame=f_idx)
            body_obj.keyframe_insert("rotation_quaternion", frame=f_idx)

            # 4. Target Ghost Position
            p_target = sample["target_pos"]
            ghost_obj.location = p_target
            ghost_obj.keyframe_insert("location", frame=f_idx)

            # 5. Angular Momentum Arrow
            if ang_mom_obj:
                L = curr_state.angular_momentum_about_com_world
                q_L, mag_L = quat_from_z_to_vector(L)
                ang_mom_obj.location = p_actual
                ang_mom_obj.rotation_quaternion = q_L
                scale_L = mag_L * ang_mom_scale
                if scale_L < 1e-4:
                    ang_mom_obj.scale = (0.0, 0.0, 0.0)
                else:
                    ang_mom_obj.scale = (1.0, 1.0, scale_L)
                ang_mom_obj.keyframe_insert("location", frame=f_idx)
                ang_mom_obj.keyframe_insert("rotation_quaternion", frame=f_idx)
                ang_mom_obj.keyframe_insert("scale", frame=f_idx)

            # 6. Contact Discs and Force Arrows
            c_pos_map = sample["contact_pos_map"]
            forces_map = sample["contact_forces"]

            for cid, (disc, arrow) in contact_objs.items():
                if cid in c_pos_map:
                    cp = c_pos_map[cid]
                    disc.location = cp
                    disc.scale = (1.0, 1.0, 1.0)
                else:
                    disc.scale = (0.0, 0.0, 0.0)
                disc.keyframe_insert("location", frame=f_idx)
                disc.keyframe_insert("scale", frame=f_idx)

                # Force Arrow
                force_vec = forces_map.get(cid, (0.0, 0.0, 0.0))
                q_f, mag_f = quat_from_z_to_vector(force_vec)
                arrow.location = c_pos_map.get(cid, (0.0, 0.0, 0.0))
                arrow.rotation_quaternion = q_f
                scale_f = mag_f * force_scale
                if scale_f < 1e-4:
                    arrow.scale = (0.0, 0.0, 0.0)
                else:
                    arrow.scale = (1.0, 1.0, scale_f)
                arrow.keyframe_insert("location", frame=f_idx)
                arrow.keyframe_insert("rotation_quaternion", frame=f_idx)
                arrow.keyframe_insert("scale", frame=f_idx)

    _setup_dynamics_inspection_camera(scene, viz_col)

    return viz_col
