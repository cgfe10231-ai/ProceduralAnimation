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

"""Camera animation, derived visual resources and independent playback."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Dict, List, Sequence, Tuple

import bpy
from mathutils import Euler, Matrix, Vector

from src.config import PipelineConfig

from .sequence import set_playback_end, set_playback_start


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: setup_camera
# SOURCE: src/camera/controller.py:28-78
# PURPOSE: Build or evaluate the existing baseline camera animation.
# REASON: Move the approved animation responsibility to the unified animation package.
def setup_camera(config: PipelineConfig, scene: bpy.types.Scene = None) -> Dict[str, bpy.types.Object]:
    """Create reusable camera with Track-To target and baseline keyframe trajectory."""
    if scene is None:
        scene = bpy.context.scene

    # Camera collection
    cam_collection = bpy.data.collections.new("Camera")
    scene.collection.children.link(cam_collection)

    # 1. Create Look-At Target (Empty object)
    bpy.ops.object.empty_add(type='PLAIN_AXES', location=(0.0, -8.0, 1.0))
    target_obj = bpy.context.active_object
    target_obj.name = "CameraLookAtTarget"
    scene.collection.objects.unlink(target_obj)
    cam_collection.objects.link(target_obj)

    # 2. Create Camera
    bpy.ops.object.camera_add(location=(10.0, -14.0, 7.0))
    cam = bpy.context.active_object
    cam.name = "PipelineCamera"
    cam.data.lens = config.camera_focal_length
    scene.camera = cam
    scene.collection.objects.unlink(cam)
    cam_collection.objects.link(cam)

    # 3. Add Track-To constraint pointing at target_obj
    track_constraint = cam.constraints.new(type='TRACK_TO')
    track_constraint.target = target_obj
    track_constraint.track_axis = 'TRACK_NEGATIVE_Z'
    track_constraint.up_axis = 'UP_Y'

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

    return {"camera": cam, "target": target_obj}


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: get_camera_state_at_frame
# SOURCE: src/camera/controller.py:80-88
# PURPOSE: Build or evaluate the existing baseline camera animation.
# REASON: Move the approved animation responsibility to the unified animation package.
def get_camera_state_at_frame(cam_obj: bpy.types.Object, scene: bpy.types.Scene, frame: int) -> Tuple[tuple, tuple]:
    """Evaluate camera position and rotation at specified frame."""
    scene.frame_set(frame)
    # Force dependency graph evaluation
    depsgraph = bpy.context.evaluated_depsgraph_get()
    eval_cam = cam_obj.evaluated_get(depsgraph)
    loc = tuple(round(coord, 4) for coord in eval_cam.location)
    rot_euler = tuple(round(math_deg, 4) for math_deg in eval_cam.rotation_euler)
    return loc, rot_euler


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

    from src.scene.dynamics_visualizer import create_arrow_mesh_data, get_or_create_material

    # 1. Ensure dedicated collection
    viz_col = bpy.data.collections.get(collection_name)
    if not viz_col:
        viz_col = bpy.data.collections.new(collection_name)
        scene.collection.children.link(viz_col)
    else:
        # Clean previous dynamics visual objects from collection
        for obj in list(viz_col.objects):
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
    scene.frame_current = 1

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

        for k, frame_telem in enumerate(frames):
            curr_state = frame_telem.state_current
            if "contacts_sched" in s_data:
                c_list = s_data["contacts_sched"](k, frame_telem.timestamp, curr_state)
            else:
                c_list = s_data.get("contacts", [])
            c_map = {c.contact_id: c.contact_point_world for c in c_list}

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
        if "ref_sched" in s_data:
            term_ref = s_data["ref_sched"](72, final_t, final_state)
            term_tgt = term_ref.target_com_position_world or final_state.com_position_world
        else:
            term_tgt = last_step.motion_reference.target_com_position_world or final_state.com_position_world

        if "contacts_sched" in s_data:
            final_c_list = s_data["contacts_sched"](72, final_t, final_state)
        else:
            final_c_list = s_data.get("contacts", [])
        final_c_map = {c.contact_id: c.contact_point_world for c in final_c_list}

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

    # 4. Create Dedicated Inspection Camera
    cam_name = "DynamicsInspectionCam"
    insp_cam = bpy.data.objects.get(cam_name)
    if not insp_cam:
        cam_data = bpy.data.cameras.new(cam_name)
        cam_data.lens = 32.0  # Wide angle to frame all 5 stations
        cam_data.clip_start = 0.1
        cam_data.clip_end = 100.0
        insp_cam = bpy.data.objects.new(cam_name, cam_data)
        viz_col.objects.link(insp_cam)

    # Positioned at elevated isometric vantage point looking toward the flat stations
    insp_cam.location = (4.5, 0.0, 6.2)
    # Rotation pointing toward (-4.0, 0.0, 1.0): tilt ~ 55 deg
    insp_cam.rotation_euler = (math.radians(58.0), 0.0, math.radians(90.0))

    # Keep PlaygroundOverviewCam as primary scene camera for regression compatibility
    cam_over = bpy.data.objects.get("PlaygroundOverviewCam")
    if cam_over:
        scene.camera = cam_over
    else:
        scene.camera = insp_cam

    return viz_col


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: setup_task7a2_cameras_and_markers
# SOURCE: src/scene/playground_terrain_traversal.py:100-157
# PURPOSE: Configure terrain inspection cameras and timeline marker bindings.
# REASON: Move the approved animation responsibility to the unified animation package.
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
        cam_obj = bpy.data.objects.get(cam_name)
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


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: _setup_character_inspection_cameras
# SOURCE: src/scene/playground_character_assembly.py:136-181
# PURPOSE: Create the existing character inspection cameras.
# REASON: Move the approved animation responsibility to the unified animation package.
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
        cam_obj = bpy.data.objects.get(cam_name)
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


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: build_and_register_station_cameras
# SOURCE: src/scene/dynamics_visual_evidence.py:304-333
# PURPOSE: Keep the existing station camera presets and registration together.
# REASON: Move the approved animation responsibility to the unified animation package.
def build_and_register_station_cameras(scene: Any) -> Dict[str, Any]:
    """Create and register dedicated station cameras inside Playground_Dynamics_Visualization."""
    import bpy
    import mathutils

    viz_col = bpy.data.collections.get("Playground_Dynamics_Visualization")
    if not viz_col:
        viz_col = bpy.data.collections.new("Playground_Dynamics_Visualization")
        scene.collection.children.link(viz_col)

    created_cams: Dict[str, Any] = {}
    for preset in get_station_camera_presets():
        cam_obj = bpy.data.objects.get(preset.camera_name)
        if not cam_obj:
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


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: _create_visual_markers
# SOURCE: run_arm_ik_prototype.py:87-152
# PURPOSE: Retain the retired prototype's independent visual resources.
# REASON: Move the approved animation responsibility to the unified animation package.
def _create_visual_markers(controls: Dict[str, bpy.types.Object]) -> Dict[str, bpy.types.Object]:
    """Create clean, colored visual markers parented to IK and Pole targets."""
    from run_arm_ik_prototype import _get_or_create_material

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


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: _setup_visual_camera
# SOURCE: run_arm_ik_prototype.py:155-191
# PURPOSE: Retain the retired prototype's independent visual resources.
# REASON: Move the approved animation responsibility to the unified animation package.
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


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: create_contact_markers
# SOURCE: run_contact_model_prototype.py:194-232
# PURPOSE: Retain the retired prototype's independent visual resources.
# REASON: Move the approved animation responsibility to the unified animation package.
def create_contact_markers() -> Dict[str, Tuple[bpy.types.Object, bpy.types.Object]]:
    """Create anchor sphere and normal arrow for all 4 limbs."""
    from run_contact_model_prototype import _create_arrow_marker, _get_or_create_material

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


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: create_obstacle_markers
# SOURCE: run_contact_obstacle_integration.py:221-243
# PURPOSE: Retain the retired prototype's independent visual resources.
# REASON: Move the approved animation responsibility to the unified animation package.
def create_obstacle_markers() -> Dict[str, Tuple[bpy.types.Object, bpy.types.Object]]:
    """Create anchor octahedron and normal arrow for all 4 limbs."""
    from run_contact_obstacle_integration import _create_arrow_marker, _create_octahedron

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


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: setup_control_chain_debug_presentation
# SOURCE: src/scene/playground_terrain_traversal.py:182-335
# PURPOSE: Build the debug-only collection, camera, keyframed indicators and embedded HUD.
# REASON: Move the approved animation responsibility to the unified animation package.
def setup_control_chain_debug_presentation(debug_scene: bpy.types.Scene, frame_records: List[dict]):
    # Create dedicated Debug Visualization collection
    debug_col = bpy.data.collections.get("Task7A2_Debug_Visualization")
    if debug_col is None:
        debug_col = bpy.data.collections.new("Task7A2_Debug_Visualization")
    if debug_col.name not in debug_scene.collection.children:
        debug_scene.collection.children.link(debug_col)

    # 1. Dedicated Debug Camera
    cam_name = "Task7A2_DebugCam"
    debug_cam_obj = bpy.data.objects.get(cam_name)
    if debug_cam_obj is None:
        cam_data = bpy.data.cameras.new(cam_name)
        debug_cam_obj = bpy.data.objects.new(cam_name, cam_data)
        debug_col.objects.link(debug_cam_obj)
    debug_cam_obj.data.lens = 28.0
    debug_cam_obj.location = Vector((4.50, 15.00, 2.80))
    direction = (Vector((0.0, 16.50, 1.00)) - debug_cam_obj.location).normalized()
    debug_cam_obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler("XYZ")
    debug_scene.camera = debug_cam_obj

    # 2. 3D Keyframed Visual Indicators
    def _get_or_create_empty(name: str, display_type: str = "SPHERE", size: float = 0.10) -> bpy.types.Object:
        obj = bpy.data.objects.get(name)
        if obj is None:
            obj = bpy.data.objects.new(name, None)
            obj.empty_display_type = display_type
            obj.empty_display_size = size
            debug_col.objects.link(obj)
        return obj

    empty_tgt_l = _get_or_create_empty("Debug_TargetFoot_L", "SPHERE", 0.08)
    empty_tgt_r = _get_or_create_empty("Debug_TargetFoot_R", "SPHERE", 0.08)
    empty_com = _get_or_create_empty("Debug_CoM_Tracker", "CIRCLE", 0.12)
    empty_lock_l = _get_or_create_empty("Debug_LockIndicator_L", "SINGLE_ARROW", 0.15)
    empty_lock_r = _get_or_create_empty("Debug_LockIndicator_R", "SINGLE_ARROW", 0.15)

    # Keyframe indicators across all frames
    for rec in frame_records:
        f = rec["frame"]
        mp = rec.get("motion_planning", {})
        act = rec.get("actual_armature", {})
        val = rec.get("validation", {})
        wbc = rec.get("whole_body_controller", {})

        # Planned foot targets
        fl_xyz = mp.get("planned_foot_L", [0, 0, 0])
        fr_xyz = mp.get("planned_foot_R", [0, 0, 0])
        empty_tgt_l.location = Vector(fl_xyz)
        empty_tgt_l.keyframe_insert("location", frame=f)
        empty_tgt_r.location = Vector(fr_xyz)
        empty_tgt_r.keyframe_insert("location", frame=f)

        # CoM Tracker
        com_xyz = act.get("com_world", [0, 0, 0])
        empty_com.location = Vector(com_xyz)
        empty_com.keyframe_insert("location", frame=f)

        # Lock Indicators: point upward when locked, shrink when unlocked
        l_locked = wbc.get("foot_L_locked", False)
        r_locked = wbc.get("foot_R_locked", False)
        empty_lock_l.location = Vector(fl_xyz)
        empty_lock_l.scale = Vector((1.0, 1.0, 1.0)) if l_locked else Vector((0.001, 0.001, 0.001))
        empty_lock_l.keyframe_insert("location", frame=f)
        empty_lock_l.keyframe_insert("scale", frame=f)

        empty_lock_r.location = Vector(fr_xyz)
        empty_lock_r.scale = Vector((1.0, 1.0, 1.0)) if r_locked else Vector((0.001, 0.001, 0.001))
        empty_lock_r.keyframe_insert("location", frame=f)
        empty_lock_r.keyframe_insert("scale", frame=f)

    # 3. 6 Structured HUD Diagnostic Text Boards
    hud_stages = [
        ("HUD_Stage_01_Environment", (2.8, 13.8, 3.2), "[ENVIRONMENT] Surface: ramp_up | Height: 0.0m | Pitch: 15.0 deg"),
        ("HUD_Stage_02_MotionPlanning", (2.8, 14.1, 3.0), "[MOTION PLANNING] Action: TerrainWalk | Step: steady | Phase: L=stance R=swing"),
        ("HUD_Stage_03_KinematicBridge", (2.8, 14.4, 2.8), "[KINEMATIC BRIDGE] Root Target: (0, 12, 0.3) | Pelvis Offset: (0, 0, -0.063)"),
        ("HUD_Stage_04_WholeBodyController", (2.8, 14.7, 2.6), "[WHOLE BODY CONTROLLER] Reachable: True | Foot Lock: L=True R=False | Unmet: 0"),
        ("HUD_Stage_05_ActualArmature", (2.8, 15.0, 2.4), "[ACTUAL ARMATURE] CoM: (0, 12, 1.1) | Mass: 70.0kg | ROM: 0 violations"),
        ("HUD_Stage_06_Validation", (2.8, 15.3, 2.2), "[VALIDATION METRICS] Stance Drift: 0.000000m | Stretch: 0.000001m | STATUS: PASS"),
    ]

    for txt_name, loc, initial_body in hud_stages:
        txt_obj = bpy.data.objects.get(txt_name)
        if txt_obj is None:
            curve_data = bpy.data.curves.new(txt_name, "FONT")
            txt_obj = bpy.data.objects.new(txt_name, curve_data)
            debug_col.objects.link(txt_obj)
        txt_obj.data.body = initial_body
        txt_obj.data.size = 0.08
        txt_obj.location = Vector(loc)
        # Face the debug camera
        dir_to_cam = (debug_cam_obj.location - txt_obj.location).normalized()
        txt_obj.rotation_euler = dir_to_cam.to_track_quat("Z", "Y").to_euler("XYZ")

    # 4. Embed Interactive Frame-Change Driver Script
    driver_script_name = "task7a2_debug_hud_driver.py"
    driver_text = bpy.data.texts.get(driver_script_name)
    if driver_text is None:
        driver_text = bpy.data.texts.new(driver_script_name)
    driver_text.from_string('''# ============================================================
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

import bpy
import json

def update_debug_hud(scene):
    if scene.name != "Task7A2_ControlChain_Debug":
        return
    records_str = scene.get("task7a2_control_chain_diagnostics", "")
    if not records_str:
        return
    try:
        records = json.loads(records_str)
    except Exception:
        return
    frame = scene.frame_current
    rec = next((r for r in records if r["frame"] == frame), None)
    if rec is None:
        return

    # Update HUD text objects
    env_txt = bpy.data.objects.get("HUD_Stage_01_Environment")
    if env_txt:
        e = rec.get("environment", {})
        env_txt.data.body = f"[1. ENVIRONMENT]\\nQuery: {e.get('query_pos')}\\nTerrain Z: {e.get('terrain_height')}m | Pitch: {e.get('slope_pitch_deg')} deg"

    mp_txt = bpy.data.objects.get("HUD_Stage_02_MotionPlanning")
    if mp_txt:
        m = rec.get("motion_planning", {})
        mp_txt.data.body = f"[2. MOTION PLANNING]\\nAction: {m.get('action_name')} | Step: {m.get('active_step_k')}\\nPhase: L={m.get('phase_L')} R={m.get('phase_R')}"

    kb_txt = bpy.data.objects.get("HUD_Stage_03_KinematicBridge")
    if kb_txt:
        k = rec.get("kinematic_bridge", {})
        kb_txt.data.body = f"[3. KINEMATIC BRIDGE]\\nRoot: {k.get('root_target')}\\nPelvis dz: {k.get('pelvis_offset')}"

    wbc_txt = bpy.data.objects.get("HUD_Stage_04_WholeBodyController")
    if wbc_txt:
        w = rec.get("whole_body_controller", {})
        wbc_txt.data.body = f"[4. WHOLE BODY CONTROLLER]\\nReachable: {w.get('is_all_reachable')} | Lock L/R: {w.get('foot_L_locked')}/{w.get('foot_R_locked')}"

    arm_txt = bpy.data.objects.get("HUD_Stage_05_ActualArmature")
    if arm_txt:
        a = rec.get("actual_armature", {})
        arm_txt.data.body = f"[5. ACTUAL ARMATURE]\\nCoM: {a.get('com_world')} | Mass: {a.get('mass_kg')} kg"

    val_txt = bpy.data.objects.get("HUD_Stage_06_Validation")
    if val_txt:
        v = rec.get("validation", {})
        tracking_l = v.get("ik_tracking_error_L_m")
        tracking_text = f"{tracking_l:.6f}m" if tracking_l is not None else "unmeasured"
        val_txt.data.body = f"[6. VALIDATION METRICS]\\nIK error L: {tracking_text} | Reach: L={v.get('reach_L')} R={v.get('reach_R')}\\nSTATUS: {'PASS' if v.get('pass') else 'FAIL'}"

if update_debug_hud not in bpy.app.handlers.frame_change_post:
    bpy.app.handlers.frame_change_post.append(update_debug_hud)
''')
    driver_text.use_module = True


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: setup_playground_static_cameras
# SOURCE: src/scene/builder.py:506-522
# PURPOSE: Configure the same overview and close-up cameras independently of the lighting setup.
# REASON: Move the approved animation responsibility to the unified animation package.
def setup_playground_static_cameras(scene: bpy.types.Scene, col_lighting: bpy.types.Collection):
    # Main Overview Camera (Sweeping corridor view from elevated front angle)
    cam_over_data = bpy.data.cameras.new("PlaygroundOverviewCam")
    cam_over_data.lens = 28
    cam_over_obj = bpy.data.objects.new("PlaygroundOverviewCam", cam_over_data)
    cam_over_obj.location = (16.0, -8.0, 14.0)
    # Look down corridor
    cam_over_obj.rotation_euler = (math.radians(60.0), 0.0, math.radians(65.0))
    col_lighting.objects.link(cam_over_obj)
    scene.camera = cam_over_obj

    # Closeup Camera for Ramp and Wall Interaction
    cam_close_data = bpy.data.cameras.new("PlaygroundCloseUpCam")
    cam_close_data.lens = 35
    cam_close_obj = bpy.data.objects.new("PlaygroundCloseUpCam", cam_close_data)
    cam_close_obj.location = (6.5, 20.0, 3.5)
    cam_close_obj.rotation_euler = (math.radians(75.0), 0.0, math.radians(70.0))
    col_lighting.objects.link(cam_close_obj)


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: setup_pipeline_tracking_camera
# SOURCE: run_unified_motion_pipeline.py:71-89
# PURPOSE: Configure PipelineCamera and its Track-To target.
# REASON: Move the approved animation responsibility to the unified animation package.
def setup_pipeline_tracking_camera(scene: bpy.types.Scene, config: PipelineConfig):
    # 1. Look-at Target
    target_obj = bpy.data.objects.new("CameraLookAtTarget", None)
    target_obj.empty_display_type = "PLAIN_AXES"
    target_obj.location = Vector((0.0, -8.0, 0.90))
    scene.collection.objects.link(target_obj)

    # 2. Camera
    cam_data = bpy.data.cameras.new("PipelineCameraData")
    cam_data.lens = config.camera_focal_length
    cam_obj = bpy.data.objects.new("PipelineCamera", cam_data)
    cam_obj.location = Vector((-3.60, -11.20, 1.85))
    scene.collection.objects.link(cam_obj)
    scene.camera = cam_obj

    # 3. Track-To constraint pointing at target_obj
    track = cam_obj.constraints.new(type="TRACK_TO")
    track.target = target_obj
    track.track_axis = "TRACK_NEGATIVE_Z"
    track.up_axis = "UP_Y"

    return cam_obj, target_obj


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: keyframe_pipeline_follow_camera
# SOURCE: run_unified_motion_pipeline.py:162-181
# PURPOSE: Animate the independent camera against completed frame records using existing playback samples.
# REASON: Move the approved animation responsibility to the unified animation package.
def keyframe_pipeline_follow_camera(scene: bpy.types.Scene, frame_records, total_frames: int):
    cam_obj = bpy.data.objects.get("PipelineCamera")
    target_obj = bpy.data.objects.get("CameraLookAtTarget")

    if cam_obj and target_obj:
        if cam_obj.animation_data:
            cam_obj.animation_data_clear()
        if target_obj.animation_data:
            target_obj.animation_data_clear()

        # Keyframe camera tracking smoothly following character
        for r in frame_records:
            f = r["frame"]
            if f == 1 or f == total_frames or f % 12 == 0:
                scene.frame_set(f)
                ry = r["root_y"]
                target_obj.location = Vector((0.0, ry, 0.90))
                cam_obj.location = Vector((-3.60, ry - 3.20, 1.85))
                target_obj.keyframe_insert("location", frame=f)
                cam_obj.keyframe_insert("location", frame=f)


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: create_contact_walk_markers
# SOURCE: run_contact_walk_integration.py:172-185
# PURPOSE: Create ContactMarkers and the original left and right anchor and normal objects.
# REASON: Move the approved animation responsibility to the unified animation package.
def create_contact_walk_markers():
    from run_contact_walk_integration import _create_arrow_marker, _create_octahedron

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


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: frame_pipeline_corridor_camera
# SOURCE: src/motion/walk_cycle_prototype.py:133-142, src/motion/forward_walk_prototype.py:138-147, src/motion/start_stop_walk_prototype.py:101-110, run_motion_framework_prototype.py:94-103, run_run_prototype.py:118-128, run_contact_walk_integration.py:285-295
# PURPOSE: Set the existing pipeline camera and target to each caller's established framing.
# REASON: Move the approved animation responsibility to the unified animation package.
def frame_pipeline_corridor_camera(camera_location, target_location):
    cam_obj = bpy.data.objects.get("PipelineCamera")
    target_obj = bpy.data.objects.get("CameraLookAtTarget")
    if cam_obj and target_obj:
        if cam_obj.animation_data:
            cam_obj.animation_data_clear()
        if target_obj.animation_data:
            target_obj.animation_data_clear()
        cam_obj.location = Vector(camera_location)
        target_obj.location = Vector(target_location)
        bpy.context.view_layer.update()


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: keyframe_pipeline_preview_camera
# SOURCE: src/character/prototype.py:112-119, src/rig/prototype.py:155-162, src/rig/ik_prototype.py:266-273, src/rig/foot_contact_prototype.py:375-382
# PURPOSE: Set the existing pipeline camera and target to each caller's established framing.
# REASON: Move the approved animation responsibility to the unified animation package.
def keyframe_pipeline_preview_camera(camera_location, target_location, frame: int):
    cam_obj = bpy.data.objects.get("PipelineCamera")
    target_obj = bpy.data.objects.get("CameraLookAtTarget")
    if cam_obj and target_obj:
        cam_obj.location = camera_location
        target_obj.location = target_location
        cam_obj.keyframe_insert(data_path="location", frame=frame)
        target_obj.keyframe_insert(data_path="location", frame=frame)
        bpy.context.view_layer.update()


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: prepare_sprint_preview_camera
# SOURCE: run_sprint_prototype.py:71-75, run_sprint_brake_prototype.py:71-75
# PURPOSE: Resolve the existing preview camera and target and clear their old animation.
# REASON: Move the approved animation responsibility to the unified animation package.
def prepare_sprint_preview_camera():
    cam = bpy.data.objects.get("PipelineCamera")
    tgt = bpy.data.objects.get("CameraLookAtTarget")
    for obj in (cam, tgt):
        if obj and obj.animation_data:
            obj.animation_data_clear()
    return cam, tgt


# [UPDATED 2026-12-04T14:46:31+08:00] TASK: 动画专项 / 第二阶段
# FUNCTION: position_sprint_preview_camera
# SOURCE: run_sprint_prototype.py:80-82, run_sprint_brake_prototype.py:81-83
# PURPOSE: Position the existing preview camera from the rendered frame's recorded Root position.
# REASON: Move the approved animation responsibility to the unified animation package.
def position_sprint_preview_camera(cam, tgt, start_x, ry):
    if cam and tgt:
        cam.location = Vector((start_x - 3.6, ry + 3.9, 1.5))
        tgt.location = Vector((start_x, ry + 0.3, 0.88))
