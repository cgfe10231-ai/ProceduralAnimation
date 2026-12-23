"""WBCP-01 application comparison. Open the corresponding A/Source.blend before running."""
import json
import sys
import traceback
from collections import Counter
from pathlib import Path

import bpy
from mathutils import Vector

base = Path(__file__).resolve().parent
sys.path.insert(0, str(base.parents[1]))
from src.config import PipelineConfig
from src.scene import builder, playground_character_assembly
from src.scene.blender_mesh_query_adapter import create_mesh_backed_dynamics_query
from src.motion import body_kinematics as kin, body_inertia as inertia, contact_model, framework
from src.motion.combat_actions import LightAttackAction
from src.motion.unarmed_actions import SweepAction
from src.motion.whole_body_compensation import CompensationRequest, compensation_reference
from src.motion.kinematic_bridge import KinematicBridgeExecutor
from src.motion.whole_body_controller import WholeBodyController
from src.motion.whole_body_coordinator import coordinate_articulated_planned_pose
from src.animation.frame.writer import _write_frame_keyframes

original = Path(bpy.data.filepath)
case = original.parent.parent.name
out = base/case/"B"
action = {"LightAttack":LightAttackAction, "Sweep":SweepAction}[case]()
camera_matrix = bpy.context.scene.camera.matrix_world.copy()
camera_scale = bpy.context.scene.camera.data.ortho_scale
width = bpy.context.scene.render.resolution_x
height = bpy.context.scene.render.resolution_y
start = bpy.context.scene.frame_start
if case == "LightAttack":
    weapon = bpy.data.objects["Sword.R"]
    mesh_name = weapon.data.name
    grip = weapon.matrix_basis.copy()
    parent_inverse = weapon.matrix_parent_inverse.copy()
    primary = frozenset(("upper_arm.R", "forearm.R", "hand.R"))
    allowed = frozenset(("shoulder.L", "shoulder.R", "spine", "pelvis", "upper_arm.L", "shin.L", "shin.R"))
    window = (.23, 1.)
else:
    primary = frozenset(("thigh.R", "shin.R", "foot.R"))
    allowed = frozenset(("shoulder.L", "shoulder.R", "spine", "pelvis", "upper_arm.L", "upper_arm.R", "shin.L"))
    window = (.34, .88)
print(bpy.app.version_string, original, flush=True)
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
if case == "LightAttack":
    with bpy.data.libraries.load(str(original), link=False) as (src, dst):
        dst.meshes = [mesh_name]
    sword = bpy.data.objects.new("Sword.R", dst.meshes[0])
    info["collection"].objects.link(sword)
    sword.parent, sword.parent_type, sword.parent_bone = arm, "BONE", "hand.R"
    sword.matrix_parent_inverse = parent_inverse
    sword.matrix_basis = grip

data = bpy.data.cameras.new("Comparison")
camera = bpy.data.objects.new("Comparison", data)
scene.collection.objects.link(camera)
scene.camera = camera
data.type = "ORTHO"
data.ortho_scale = camera_scale
camera.matrix_world = camera_matrix
scene.render.resolution_x, scene.render.resolution_y = width, height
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
bpy.ops.object.select_all(action="DESELECT")
bpy.context.view_layer.update()
env = create_mesh_backed_dynamics_query(scene, collection_names=(surfaces.name,))
initial = framework.create_initial_motion_state(cfg).clone_with(root_orientation_quat_world=(1.,0.,0.,0.))
planner = framework.MotionPlanner(cfg, armature_obj=arm, environment=env)
calls, frames, requests = Counter(), [], []
records = dict(case=case, primary=sorted(primary), allowed=sorted(allowed), window=window,
               calls=calls, frames=frames, requests=requests, fps=cfg.fps, original=str(original))


# [2026-12-23T15:20:39.9623621+08:00] WBCP-01 Comparison keeps all application choices outside the public module and original actions.
class Comparison(framework.MotionAction):
    name = action.name

    # [2026-12-23T15:20:39.9623621+08:00] WBCP-01 estimate_duration_frames delegates timing so both clips retain the same entry and cadence.
    def estimate_duration_frames(self, initial_state, config, environment=None):
        return action.estimate_duration_frames(initial_state, config, environment)

    # [2026-12-23T15:20:39.9623621+08:00] WBCP-01 execute supplies the last committed observation and explicit permissions at the single planning boundary.
    def execute(self, initial_state, context):
        bridge = context.bridge_executor
        model = bridge.controller.joint_model
        fps = context.config.fps
        count = self.estimate_duration_frames(initial_state, context.config)
        pose = kin.sample_body_pose_snapshot(context.armature_obj, context.root_obj, frame=initial_state.frame,
            time_sec=initial_state.time_sec, include_joint_space=True, joint_model=model)
        setup, tracks = action.prepare(context, pose, (count-1)/fps)
        source = pose
        mass = inertia.compute_whole_body_inertia_from_snapshots(pose)
        contacts = None
        state, states = initial_state, []
        for index in range(count):
            t = index/(count-1)
            elapsed = index/fps
            plan = action.intent(setup, state, initial_state.frame+index, initial_state.time_sec+elapsed,
                                 1/fps, t)
            phase = min(1., max(0., (t-window[0])/(window[1]-window[0])))
            request = CompensationRequest(source, mass, contacts, model, primary, allowed, phase)
            row = dict(frame=plan.frame, observed_frame=source.frame, root=plan.root_position,
                       pelvis=plan.pelvis_location, feet={s:vars(getattr(plan,"foot_"+s)) for s in "LR"})
            requests.append(row)
            composed, diagnostic = context.compose_planned_pose(
                plan, *tracks, action_time_sec=elapsed, compensation_request=request)
            row["reference"] = diagnostic["wbcp"]
            # Keep the original contact schedule and stance. Record support advice without commanding a step.
            row["support_policy"] = "retain authored foot placements and knee poles"
            result = bridge.execute_frame(composed, keyframe=True, dt=1/fps)
            if not result.success or result.motion_state is None or result.body_motion_state is None:
                raise RuntimeError((plan.frame, result.unmet_constraints))
            state = result.motion_state
            source, mass, contacts = result.body_motion_state, result.inertia_state, result.multi_contact
            states.append(state)
            frames.append(dict(frame=state.frame, root_y=state.position[1], speed_mps=state.horizontal_speed_mps,
                               root=state.position, com=source.pose.com_world, joints_rad=source.pose.joint_rotations_rad,
                               supports={k:v.world_position for k,v in contacts.effective_contacts.items()}))
            print("\033[32mCOMMIT", state.frame, frames[-1]["supports"], "\033[0m", flush=True)
        return framework.ActionExecutionResult(self.name, initial_state, state, states, frames)


# [2026-12-23T15:20:39.9623621+08:00] WBCP-01 entered counts production calls independently of stored reference values.
def entered(code, offset):
    calls[Path(code.co_filename).name+"."+code.co_qualname] += 1


mon = sys.monitoring
tool = mon.PROFILER_ID
mon.use_tool_id(tool, "WBCP-01")
mon.register_callback(tool, mon.events.PY_START, entered)
for fn in (framework.MotionPlanner.execute, framework.MotionRuntimeContext.compose_planned_pose,
           action.prepare, action.intent, compensation_reference, kin.sample_body_pose_snapshot,
           kin.compute_body_geometric_jacobians, inertia.compute_body_centroidal_momentum_matrix,
           inertia.map_velocity_to_columns, inertia.compute_whole_body_inertia_from_snapshots,
           KinematicBridgeExecutor.execute_frame, contact_model.prepare_frame_contacts,
           coordinate_articulated_planned_pose, WholeBodyController.execute_frame,
           contact_model.confirm_frame_contacts, _write_frame_keyframes):
    mon.set_local_events(tool, fn.__code__, mon.events.PY_START)
try:
    planner.add_action(Comparison())
    planner.execute(initial_state=initial)
    scene.frame_start = start
    scene.frame_set(start)
    for obj in (arm, root):
        obj.animation_data.action.name = case+"_B_Procedural_"+obj.name
    bpy.ops.wm.save_as_mainfile(filepath=str(out/"Source.blend"))
except BaseException:
    records["exception"] = traceback.format_exc()
    print("\033[31mSTOP", records["exception"], "\033[0m", flush=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out/"Failure.blend"), copy=True)
    raise
finally:
    mon.free_tool_id(tool)
    (out/"runtime_interface_usage.json").write_text(json.dumps(records, indent=2, default=str), encoding="utf8")
