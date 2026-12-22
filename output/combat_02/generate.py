"""Run in Blender with factory settings."""
import json
import linecache
from types import CodeType
import sys
from collections import Counter
from pathlib import Path
from math import radians
import bpy
from mathutils import Vector, Matrix

repo = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo))
name = sys.argv[-1]
out = repo/"output"/("combat_03" if name == "Sweep_01" else "combat_02/"+name)
from src.config import PipelineConfig
from src.scene import builder, playground_character_assembly
from src.scene.blender_mesh_query_adapter import create_mesh_backed_dynamics_query
from src.motion import framework, kinematic_bridge, body_kinematics, body_inertia, contact_model, upper_limb_trajectory
from src.motion.whole_body_controller import WholeBodyController
from src.motion.whole_body_coordinator import coordinate_articulated_planned_pose
from src.motion.unarmed_actions import HighGuardAction, LowGuardAction, SweepAction
from src.animation.frame.writer import _write_frame_keyframes

print(bpy.app.version_string, flush=True)
if bpy.app.version != (5, 1, 1):
    raise RuntimeError(bpy.app.version_string)
cfg = PipelineConfig(fps=30)
cfg.character_path_points[0] = (0., -4., 0.)
scene, _ = builder.build_dynamics_playground()
surfaces = bpy.data.collections["Playground_Surfaces"]
bpy.data.collections["Playground_Visuals"].hide_viewport = True
info = playground_character_assembly.assemble_character_in_playground(cfg)
arm, root = info["armature"], info["root"]
for side in "LR":
    bone = arm.data.bones["hand."+side]
    h = bone.length
    palm = builder.create_box_mesh("Palm."+side, (-.39*h,-.5*h,-.31*h), (.39*h,.5*h,.31*h),
                                   info["collection"], bpy.data.materials["Mat_Ramp"])
    palm.parent, palm.parent_type, palm.parent_bone = arm, "BONE", bone.name
    palm.location = (0, -.5*h, 0)

bpy.ops.object.select_all(action="DESELECT")
bpy.context.view_layer.update()
env = create_mesh_backed_dynamics_query(scene,collection_names=(surfaces.name,))
initial = framework.create_initial_motion_state(cfg).clone_with(root_orientation_quat_world=(1.,0.,0.,0.))
planner = framework.MotionPlanner(cfg,armature_obj=arm,environment=env)
attack = {"HighGuard_01":HighGuardAction, "LowGuard_01":LowGuardAction, "Sweep_01":SweepAction}[name]()
calls, frames, inputs = Counter(), [], []
bridge = kinematic_bridge.KinematicBridgeExecutor.execute_frame
watch = [framework.MotionPlanner.add_action, framework.MotionPlanner.execute, attack.intent,
         framework.MotionRuntimeContext.compose_planned_pose, attack.prepare, attack.execute,
         body_kinematics.sample_body_pose_snapshot, body_inertia.compute_whole_body_inertia_from_snapshots,
         contact_model.prepare_frame_contacts, contact_model.confirm_frame_contacts, upper_limb_trajectory.validate_upper_limb_segment_sequence,
         upper_limb_trajectory.evaluate_upper_limb_sequence_at_time, bridge,
         coordinate_articulated_planned_pose, WholeBodyController.execute_frame, _write_frame_keyframes]
mon = sys.monitoring
tool = mon.PROFILER_ID
# [2026-12-23T00:36:36.0620178+08:00] COMBAT-02/03 observe nested solver calls without replacing any implementation.
nested = {c.co_name:c for c in coordinate_articulated_planned_pose.__code__.co_consts if isinstance(c, CodeType)}
seed_code = nested["analytic_seed"]
candidate_code = nested["evaluate_candidate"]
chart_code = nested["chart_coordinates"]
norm_code = nested["residual_norms"]

# [2026-12-23T00:36:36.0620178+08:00] COMBAT-02/03 entered counts actual calls because imports alone do not demonstrate execution.
def entered(code, offset):
    # [2026-12-23T00:36:36.0620178+08:00] COMBAT-02/03 entered records the actual coordinator input before any failed candidate is rolled back.
    if code is coordinate_articulated_planned_pose.__code__:
        args = sys._getframe(1).f_locals
        plan, pose = args["planned"], args["actuator_pose"]
        feet = {}
        for limb in ("foot_L", "foot_R"):
            target = getattr(plan, limb)
            foot = Matrix(pose.bone_world_matrices[contact_model.LIMB_TO_BONE_NAME[limb]])
            local = Vector(contact_model.DEFAULT_LIMB_LOCAL_ANCHORS[limb])
            feet[limb] = dict(ankle_world=tuple(foot.translation), sole_world=tuple(foot @ local),
                              sole_local=tuple(local), ankle_target=target.world_xyz,
                              anchor_reference=target.contact_anchor_reference_world_xyz,
                              anchor_target=target.contact_anchor_world_xyz or target.contact_anchor_reference_world_xyz,
                              locked=target.is_locked, surface=target.surface_id, pole_world=target.pole_hint_world_xyz)
        inputs.append(dict(frame=plan.frame, time_sec=plan.time_seconds, observed_frame=pose.frame,
                           observed_time_sec=pose.time_sec, observed_source=pose.source,
                           actual_root=pose.root_position, actual_root_quat=pose.root_orientation_quat,
                           actual_pelvis=pose.pelvis_position, actual_pelvis_quat=pose.pelvis_orientation_quat,
                           actual_bones_world=pose.bone_world_matrices, actual_joints_rad=pose.joint_rotations_rad,
                           root_target=plan.root_position, root_target_quat=plan.root_orientation_quat_world,
                           pelvis_target_local=plan.pelvis_location, pelvis_target_deg=plan.pelvis_rotation_deg,
                           feet=feet, analytic_seed=dict(legs={})))
    # [2026-12-23T00:36:36.0620178+08:00] COMBAT-02/03 entered captures both legs while the solver still holds each analytic solution.
    if code is chart_code:
        frame = sys._getframe(1)
        if frame.f_back.f_code is seed_code:
            leg = frame.f_back.f_locals
            row = inputs[-1]["analytic_seed"]["legs"].setdefault(leg["limb"], dict(
                hip=tuple(leg["hip"]), knee=tuple(leg["knee"]), ankle_goal=tuple(leg["goal"]),
                bend_hint=tuple(leg["bend_hint"]), bend_direction=tuple(leg["bend"]),
                hinge_angle_rad=-leg["theta"], local_eulers_rad={}))
            row["local_eulers_rad"][frame.f_locals["bone"]] = tuple(frame.f_locals["local_euler"])
        return
    if code is norm_code:
        entry = inputs[-1]["analytic_seed"]
        if "selected" not in entry:
            owner = sys._getframe(1).f_back.f_locals
            entry["selected"] = owner["u"] is owner["seed"]
            if not entry["selected"] and owner["seeded"] is not None:
                entry["decision"] = "valid seed did not strictly improve scaled residual"
        return
    calls[Path(code.co_filename).name+"."+code.co_qualname] += 1

# [2026-12-23T00:36:36.0620178+08:00] COMBAT-02/03 returned captures measured support and mass motion unavailable in the exported clip.
def returned(code, offset, result):
    # [2026-12-23T00:36:36.0620178+08:00] COMBAT-02/03 returned distinguishes failed ROM validation from a feasible seed losing selection.
    if code is seed_code:
        inputs[-1]["analytic_seed"]["trial"] = result.tolist()
        return
    if code is candidate_code:
        frame = sys._getframe(1)
        owner = frame.f_back.f_locals
        if "seed" not in owner or owner["seed"] is not frame.f_locals["values"]:
            return
        data = frame.f_locals
        entry = inputs[-1]["analytic_seed"]
        entry["validated_eulers_rad"] = dict(data["eulers"])
        entry["candidate_valid"] = result is not None
        if result is None:
            line = frame.f_lineno
            entry.update(selected=False, rejection_line=line, bone=data.get("bone"),
                         euler_rad=data.get("euler"), native_intersect_x_rad=[data.get("lower"),data.get("upper")],
                         rejection_context=linecache.getlines(code.co_filename)[max(0,line-9):line])
            spec = data.get("spec")
            if spec is not None:
                entry.update(min_rad=spec.min_rad, max_rad=spec.max_rad)
            if data.get("violation") is not None:
                entry["violation"] = repr(data["violation"])
        else:
            entry["residual"] = result[0].tolist()
            entry["scales"] = owner["scales"].tolist()
            if owner["evaluated"] is not None:
                entry["reference_residual"] = owner["evaluated"][0].tolist()
        return
    if result.success:
        pose = result.body_motion_state.pose
        frames.append(dict(frame=result.motion_state.frame, com=tuple(pose.com_world),
                           root=tuple(result.motion_state.position),
                           supports={k:tuple(v.world_position) for k,v in result.multi_contact.contacts.items()
                                     if v.is_effective_support}))
        frames[-1]["joints_rad"] = {k:tuple(v) for k,v in pose.joint_rotations_rad.items()}
        print("\033[32mCOMMIT", frames[-1]["frame"], frames[-1]["supports"], "\033[0m", flush=True)

mon.use_tool_id(tool, "COMBAT-01")
mon.register_callback(tool,mon.events.PY_START,entered)
mon.register_callback(tool,mon.events.PY_RETURN,returned)
for code in (chart_code, norm_code):
    mon.set_local_events(tool, code, mon.events.PY_START)
for code in (seed_code, candidate_code):
    mon.set_local_events(tool, code, mon.events.PY_RETURN)
for f in watch:
    mon.set_local_events(tool,f.__code__,mon.events.PY_START | (mon.events.PY_RETURN if f is bridge else 0))
try:
    planner.add_action(attack)
    planner.execute(initial_state=initial)
except BaseException:
    bpy.ops.wm.save_as_mainfile(filepath=str(out/"Failure.blend"),copy=True)
    raise
finally:
    mon.free_tool_id(tool)
    (out/"runtime_interface_usage.json").write_text(json.dumps(dict(action=name,calls=calls,frames=frames,coordination_inputs=inputs),indent=2))
scene.render.fps = cfg.fps
scene.frame_start = scene.frame_end-round(attack.duration*cfg.fps)
scene.frame_set(scene.frame_start)
for obj in (arm,root):
    obj.animation_data.action.name = "Procedural_" + obj.name
data = bpy.data.cameras.new("Three quarter")
camera = bpy.data.objects.new("Attack view", data)
scene.collection.objects.link(camera)
scene.camera = camera
data.type = 'ORTHO'
scene.render.resolution_x, scene.render.resolution_y = 1440, 1080
offset = Vector((3.1,5,2.15) if name == "Sweep_01" else (3.6,5,1.25))
camera.rotation_euler = (-offset).to_track_quat('-Z','Y').to_euler()
rot = camera.rotation_euler.to_matrix()
points = []
for frame in range(scene.frame_start,scene.frame_end+1):
    scene.frame_set(frame)
    points.extend(rot.transposed() @ (arm.matrix_world @ b.head) for b in arm.pose.bones if b.name in
                  ('head','hand.L','hand.R','foot.L','foot.R','upper_arm.R','upper_arm.L'))
    points.extend(rot.transposed() @ (arm.matrix_world @ b.tail) for b in arm.pose.bones)
lo, hi = [Vector([fn(p[i] for p in points) for i in range(3)]) for fn in (min,max)]
camera.location = rot @ ((lo+hi)/2 + Vector((0,.065,0))) + offset
data.ortho_scale = max(hi.x-lo.x+.55,(hi.y-lo.y+.65)*4/3)
for screen in bpy.data.screens:
    for area in screen.areas:
        if area.type == 'VIEW_3D':
            view = area.spaces.active
            view.camera = camera
            view.region_3d.view_perspective = "CAMERA"
            view.region_3d.view_camera_zoom = 6
            view.overlay.show_overlays = False
            view.shading.type = 'SOLID'
            view.shading.color_type = 'MATERIAL'
            view.shading.show_cavity = True
            view.shading.show_shadows = True
scene.frame_set(scene.frame_start)
bpy.ops.wm.save_as_mainfile(filepath=str(out/"Source.blend"))
