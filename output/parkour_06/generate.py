"""PARKOUR-06 full course. Blender 5.1.1."""
import sys, time, json, traceback
from pathlib import Path
from collections import Counter
import bpy
from mathutils import Vector
start=time.monotonic()
base=Path(__file__).resolve().parent
repo=base.parents[1]
sys.path.insert(0,str(repo))
from src.config import PipelineConfig
from src.scene import builder, playground_character_assembly as assembly, playground_terrain_traversal as traversal
from src.scene.blender_mesh_query_adapter import BlenderMeshEnvironmentAdapter as Mesh, create_mesh_backed_dynamics_query
from src.scene.environment_query import DynamicsEnvironmentQuery as Env
from src.camera.controller import setup_pipeline_tracking_camera
from src.motion import framework as fw, kinematic_bridge as kb, body_kinematics as body, body_inertia as inertia
from src.motion import upper_limb_trajectory as arms, contact_model as contact, joint_limits as limits
from src.motion import sprint_start as sprint, sprint_brake as brake, run_cycle as run, terrain_walk as terrain
from src.motion.whole_body_coordinator import coordinate_articulated_planned_pose
from src.motion.whole_body_controller import WholeBodyController
from src.motion import parkour_actions as old, playground_actions as course

from src.motion import active_parkour as active, closed_loop_dynamics as loop, forward_dynamics as dyn, contact_force_solver as force
from math import degrees
from src.motion import supported_parkour as revised
from mathutils import Matrix
strikes={}
variant=False
out=base/"variant" if variant else base
out.mkdir(exist_ok=True)
name="Parkour_06_Variant" if variant else "Parkour_06"
print(bpy.app.version_string,name,flush=True)
if bpy.app.version!=(5,1,1): raise RuntimeError(bpy.app.version_string)
cfg=PipelineConfig(fps=14,sprint_prep_frames=7,sprint_accel_frames=13,sprint_steady_frames=22,
    sprint_target_speed=4.05,sprint_step_frames_start=5,sprint_step_frames_sprint=3,
    sprint_stance_frames_start=4,sprint_stance_frames_sprint=2,sprint_crouch_start=-.143,
    sprint_pelvis_base_z=-.091,sprint_step_height_sprint=.31,sprint_arm_swing_deg=53.,
    sprint_lean_start_deg=25.,sprint_lean_sprint_deg=16.,sprint_start_frames=6,
    run_cycle_frames=6,run_stance_frames=2,run_pelvis_base_z=-.081,run_step_height=.285,
    run_torso_lean_deg=15.,run_arm_swing_deg=49.)
cfg.run_step_length=cfg.sprint_target_speed*cfg.run_half_step_frames/cfg.fps
layout=dict(gap=3.55 if variant else 3.2,bar_fraction=.54 if variant else .5,bar_height=2.32 if variant else 2.20,
            vault_height=.79 if variant else .9,clearance=1.02 if variant else 1.12,
            roof_length=1.6,wall_height=2.15,wall_depth=.44,ramp_cycles=3 if variant else 4)
calls=Counter()
stage="scene"
action=None
previous=None
seq=0
last=0
frames=[]
queries=[]
events=[]
mon=sys.monitoring
tool=mon.PROFILER_ID
bridge=kb.KinematicBridgeExecutor.execute_frame.__code__
entries={sprint.SprintStartAction.execute.__code__,old._ParkourAction.execute.__code__,active.Link.execute.__code__}
watch=[revised.SpeedVaultAction.intent,revised.SpeedVaultAction.prepare,revised.WallSupport.intent,
       revised.WallSupport.prepare,revised.SupportContext.compose_planned_pose,revised.Supported.sweep,course.palm,
       active.landing_leg,active.parts_in_rest,active.RunningContext.compose_planned_pose,active.VaultContext.compose_planned_pose,
    active.Vault.intent,active.GroundSlide.intent,active.geometry,active.force_sample,
    kb.convert_body_motion_to_dynamics_state,kb.convert_effective_contacts_to_force_constraints,
    loop.compute_commanded_accelerations,loop.step_closed_loop_dynamics,force.ContactWrenchTarget.from_target_motion,
    force.solve_contact_forces,dyn.integrate_forward_dynamics_single_step,active.SingleContactDynamics.linear_impulse.fget,
    active.SingleContactDynamics.torque_about_com.fget,builder.build_dynamics_playground,builder.create_box_mesh,builder.create_mesh_object,
    assembly.assemble_character_in_playground,traversal.ensure_ramp_corridor_ground_surfaces,
    setup_pipeline_tracking_camera,Mesh.__init__,Mesh.ray_cast,Mesh.find_nearest,create_mesh_backed_dynamics_query,
    Env.query_spatial_surface,Env.query_ground_support_at,Env.ray_ground_elevation,
    terrain.plan_terrain_footsteps,terrain.pitch_from_surface_normal,fw.MotionPlanner.execute,fw.MotionPlanner.add_action,
    fw.MotionRuntimeContext.compose_planned_pose,body.sample_body_pose_snapshot,inertia.compute_whole_body_inertia_from_snapshots,
    limits.compute_two_bone_reach_bounds,kb.KinematicBridgeExecutor.execute_frame,WholeBodyController.execute_frame,
    coordinate_articulated_planned_pose,arms.evaluate_upper_limb_sequence_at_time,arms.validate_upper_limb_segment_sequence,
    contact.compute_hand_target_from_surface,contact.prepare_frame_contacts,contact.confirm_frame_contacts,
    sprint.build_sprint_schedule,sprint.evaluate_sprint_root_kinematics,run.RunAction.execute,run.compute_run_swing_point,
    brake.evaluate_brake_root_kinematics,old.arm_tracks,old.free_stride,old.stance,old.ForwardRollAction.intent,
    old.WallTraverseAction.intent,course.ApproachRoll.execute,course.BarSwingAction.intent,course.RampRunAction.intent,
    course.SpeedVaultAction.intent,course.SlideAction.intent]
codes={f.__code__ for f in watch}|entries
paths={code:Path(code.co_filename).resolve().relative_to(repo).as_posix() for code in codes}
hit_codes={Mesh.ray_cast.__code__,Mesh.find_nearest.__code__,Env.query_ground_support_at.__code__,
           Env.query_spatial_surface.__code__,Env.ray_ground_elevation.__code__}

# [2026-12-13T00:15:03+08:00] PARKOUR-04 report: keep action-scoped live counts and measured results durable across timeout.
def report():
    rows=[dict(file=paths[code],function=code.co_qualname,caller=caller,line=line,phase=phase,count=count)
          for (code,caller,line,phase),count in calls.items()]
    data=dict(animation=name,layout=layout,interfaces=rows,queries=queries,actions=events,frames=frames,
        contact_limits="Kinematic grasp only. No bar force, vertical foot load, sliding friction or shoulder contact model.")
    tmp=out/"usage.tmp"
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=1),encoding="utf8")
    tmp.replace(out/"runtime_interface_usage.json")

# [2026-12-13T00:15:03+08:00] PARKOUR-04 save: keep recovery copies without modifying active animation resources or time.
def save(label):
    file=(base if label==name else out)/(label+".blend")
    if file.exists() or "FINISHED" not in bpy.ops.wm.save_as_mainfile(filepath=str(file),copy=True,relative_remap=False):
        raise RuntimeError(str(file))
    print("\033[36mSAVED",label,"\033[0m",flush=True)

# [2026-12-13T00:15:03+08:00] PARKOUR-04 entered: attribute live calls to the planner action and actual Python call site.
def entered(code,offset):
    global stage,action,seq
    frame=sys._getframe(1)
    if code in entries:
        action=frame.f_locals["self"]
        seq+=1
        stage=f"{seq:02d}_{action.name}"
        scene.timeline_markers.new(stage,frame=last+1)
        print("ACTION",stage,flush=True)
    caller=frame.f_back
    path=Path(caller.f_code.co_filename)
    calls[code,path.relative_to(repo).as_posix() if path.is_relative_to(repo) else str(path),caller.f_lineno,stage]+=1

# [2026-12-13T00:15:03+08:00] PARKOUR-04 returned: publish actual query hits, contact identities, speed and landing observations only after Bridge success.
def returned(code,offset,result):
    global last,previous
    if code in hit_codes:
        if result is None or isinstance(result,(float,int)):
            queries.append([stage,last+1,code.co_name,result])
        else:
            queries.append([stage,last+1,code.co_name,result.success,result.surface_id,
                            result.contact_point_world,result.surface_normal_world,result.allows_regular_support])
        return
    if code in entries:
        events.append(dict(stage=stage,end=last,measurements=getattr(action,"measurements",{})))
        save(stage)
        report()
        return
    if not result.success: return
    state=result.motion_state
    pose=result.body_motion_state.pose
    last=state.frame
    x,y,z=state.position
    scene.frame_end=last
    contacts={key:dict(surface=rec.surface_id,id=str(rec.contact_id),type=rec.contact_type.value,
                       world=rec.world_position,lifecycle=rec.lifecycle.value)
              for key,rec in result.multi_contact.contacts.items() if rec.is_effective_support}
    support=result.multi_contact.support_type
    landing={key:info["world"] for key,info in contacts.items() if key.startswith("foot") and key not in (previous or {})}
    previous=contacts
    elapsed=time.monotonic()-start
    frames.append(dict(frame=last,phase=stage,mode=state.mode.value,position=state.position,velocity=state.velocity,
        speed=state.horizontal_speed_mps,com=pose.com_world,hip=pose.pelvis_position,contacts=contacts,
        support=support.value,ledge_hang=support==contact.SupportType.LEDGE_HANG,landings=landing,elapsed=elapsed))
    row=frames[-1]
    row['com_velocity']=result.body_motion_state.velocity.com_linear_velocity
    row['joint_deg']={bone:tuple(map(degrees,angles)) for bone,angles in pose.joint_rotations_rad.items()
                      if bone.split('.')[0] in ('thigh','shin','foot','pelvis','upper_arm','forearm','spine')}
    row['prediction']=getattr(action,'predictions',{}).get(last)
    if isinstance(action,active.Propelled):
        for key,pos in landing.items():
            other='foot_R' if key=='foot_L' else 'foot_L'
            for prior,kind in ((other,'step'),(key,'stride')):
                if prior in strikes and strikes[prior][0]<last and strikes[prior][0]>1:
                    f,at=strikes[prior]
                    row[kind+'_length_m']=pos[1]-at[1]
                    row[kind+'_hz']=cfg.fps/(last-f)
            strikes[key]=(last,pos)
    else:
        strikes.clear()
    if isinstance(action,(active.Vault,active.GroundSlide,revised.WallSupport)):
        meshes=active.geometry(arm)
        row['bounds']={part:[[min(v[j] for v in vs),max(v[j] for v in vs)] for j in range(3)] for part,vs in meshes.items()}
        if isinstance(action,active.GroundSlide):
            measure=action.measurements
            floor=Vector(measure['floor'])
            normal=Vector(measure['normal'])
            row['floor_gaps_m']={part:min((v-floor).dot(normal) for v in vs) for part,vs in meshes.items()}
            row['roof_gaps_m']={part:measure['clearance']-max((v-floor).dot(normal) for v in vs)
                for part,vs in meshes.items() if row['bounds'][part][1][1]>=measure['entrance'][1] and row['bounds'][part][1][0]<=measure['exit'][1]}
        else:
            row['support_phase']=action.phase
            row['hands']={key:value for key,value in contacts.items() if key.startswith('hand_')}
            row['limbs']={b:tuple(Matrix(m).translation) for b,m in pose.bone_world_matrices.items()
                          if b.split('.')[0] in ('upper_arm','forearm','hand','thigh','shin','foot','head')}
            if isinstance(action,revised.WallSupport):
                row['pelvis_low']=tuple(min(meshes['Pelvis'],key=lambda v:v.z))
                row['seat_gap']=row['pelvis_low'][2]-action.measurements['edge'][2]
            row['right_wrist']=tuple(Vector([r[3] for r in pose.bone_world_matrices['hand.R'][:3]]))
            row['palm_contact']=contacts.get('hand_R')
    print(f"\033[32mCOMMIT {last} {stage} {state.mode.value} y={y:.3f} speed={state.horizontal_speed_mps:.3f} {support.value} {elapsed:.1f}s\033[0m",flush=True)
    u=0.
    if isinstance(action,old.WallTraverseAction):
        u=min(1.,max(0.,(last-events[-1]["end"])/cfg.fps/2.25))
        u=u*u*(3-2*u)
    aim=z+.97+u*(pose.pelvis_position[2]-z-.81)
    if isinstance(action,course.BarSwingAction): aim+=.16
    cam.location=(x+6.65,y-.8+u*2.8,aim+.56+u*.62)
    # Ease to three-quarter view around the measured obstacle so lateral leg clearance is visible.
    box_y=sum(course.bounds("Surface_VaultBox")[1])*.5
    orbit=course._smoothstep01(1-abs(y-box_y)/3.6)
    cam.location.x-=1.25*orbit
    cam.location.y+=4.8*orbit
    focus.location=(x,y+.29,aim+.22*orbit)
    for obj in (cam,focus): obj.keyframe_insert(data_path="location",frame=last)
    if isinstance(action,revised.Supported):
        vault=isinstance(action,revised.SpeedVaultAction)
        camera=close['Vault' if vault else 'Wall']
        hip=Vector(pose.pelvis_position)
        look=hip+Vector((0,.08,.035))
        if vault:
            look.x-=.09
            offset=Vector((2.86,-3.31,1.93))
        else:
            look.y+=.09
            shift=course._smoothstep01((last-events[-1]['end']-action.pull)/action.transfer)
            offset=Vector((4.30,-1.95+4.35*shift,1.42+shift*.44))
        view=(-offset).to_track_quat('-Z','Y')
        up=view@Vector((0,1,0))
        extent=[(v-look).dot(up) for vs in meshes.values() for v in vs]
        look+=up*((min(extent)+max(extent))*.5)
        camera.location=look+offset
        camera.rotation_euler=(-offset).to_track_quat('-Z','Y').to_euler()
        for key in ('location','rotation_euler'): camera.keyframe_insert(data_path=key,frame=last)
    milestones={"Surface_Ramp_Up":"uphill","Surface_Ramp_TopPlatform":"crest","Surface_Ramp_Down":"downhill"}
    for mesh,label in milestones.items():
        if stage.endswith("_ramp_run") and any(rec["surface"].startswith("mesh:"+mesh+":") for rec in contacts.values()) and not (out/(label+".blend")).exists():
            save(label)
    if last%12==0:
        save(f"progress_{last:04d}")
        report()
    if elapsed>875: raise TimeoutError("Preserve committed prefix before the 15 minute deadline")


# [2026-12-13T00:16:00+08:00] PARKOUR-04 place: resize a copied training asset to the configured corridor, preserving original mesh topology and materials.
def place(obj,yr,zr,xr=(-1.55,1.55)):
    old=[(min(v.co[i] for v in obj.data.vertices),max(v.co[i] for v in obj.data.vertices)) for i in range(3)]
    obj.location=(0,0,0)
    for v in obj.data.vertices:
        for i,(low,high) in enumerate((xr,yr,zr)):
            a,b=old[i]
            v.co[i]=low+(v.co[i]-a)*(high-low)/(b-a)
    obj.data.update()

mon.use_tool_id(tool,"parkour06")
mon.register_callback(tool,mon.events.PY_START,entered)
mon.register_callback(tool,mon.events.PY_RETURN,returned)
for code in codes:
    mon.set_local_events(tool,code,mon.events.PY_START | (mon.events.PY_RETURN if code in entries|hit_codes|{bridge} else 0))
try:
    original=base/"dynamics_playground.blend"
    assets=["Surface_Ramp_Up","Surface_Ramp_TopPlatform","Surface_Ramp_Down","Surface_LedgeBar_Crossbar",
            "Surface_VaultBox","Surface_VerticalWall","Surface_FlatGround"]
    with bpy.data.libraries.load(str(original),link=False) as (src,dst):
        print("ORIGINAL",original,src.objects,flush=True)
        if not set(assets).issubset(src.objects): raise ValueError("Training asset identity mismatch")
    scene,_=builder.build_dynamics_playground()
    surfaces=bpy.data.collections["Playground_Surfaces"]
    originals={key:bpy.data.objects[key] for key in assets}
    with bpy.data.libraries.load(str(original),link=False) as (src,dst):
        dst.objects=list(assets)
    for key,obj in zip(assets,dst.objects):
        originals[key].data=obj.data
        print("ASSET",key,obj.data.name,flush=True)
    traversal.ensure_ramp_corridor_ground_surfaces(scene,surfaces)
    for obj in list(surfaces.objects):
        if obj.name.startswith("Support_LedgeBar_Post"):
            surfaces.objects.unlink(obj)
        elif obj.name.startswith("Surface_Stair") or obj.name=="Surface_DebugPlatform":
            obj.location.x-=15
    bpy.data.collections["Playground_Visuals"].hide_viewport=True
    bpy.data.collections["Playground_Visuals"].hide_render=True
    cut=next(s["tau_start"] for s in sprint.build_sprint_schedule(cfg,0.) if s["stance_side"]=="L"
             and s["tau_start"]>cfg.sprint_prep_frames+cfg.sprint_accel_frames)
    cfg.sprint_steady_frames=cut-cfg.sprint_prep_frames-cfg.sprint_accel_frames
    disp,v,_,_=sprint.evaluate_sprint_root_kinematics(cut-1,cfg)
    cfg.character_path_points[0]=(0.,-12.5-disp,0.)
    origin=cfg.character_path_points[0][1]+disp
    step=v/cfg.fps
    length=layout["ramp_cycles"]*cfg.run_cycle_frames*step
    near=origin+length+2*step
    far=near+layout["gap"]
    bar=near+layout["bar_fraction"]*layout["gap"]
    a,b,c,d=(origin+length*t for t in (.105,.413,.585,.90))
    peak=.065*length
    place(originals["Surface_FlatGround"],(origin-disp-2,origin-.35),(-.3,0))
    place(bpy.data.objects["Surface_Ramp_ApproachGround"],(origin-.35,a),(-.3,0))
    place(originals["Surface_Ramp_Up"],(a,b),(0,peak))
    place(originals["Surface_Ramp_TopPlatform"],(b,c),(0,peak))
    place(originals["Surface_Ramp_Down"],(c,d),(0,peak))
    place(bpy.data.objects["Surface_Ramp_ExitGround"],(d,near),(-.3,0))
    rail=originals["Surface_LedgeBar_Crossbar"]
    place(rail,(bar-.05,bar+.05),(layout["bar_height"]-.05,layout["bar_height"]+.05))
    rail["allows_regular_support"]=False
    box=far+3.9
    place(originals["Surface_VaultBox"],(box,box+.55),(0,layout["vault_height"]))
    roof=box+5.0
    exit_y=roof+layout["roof_length"]
    wall=exit_y+1.52+30*2/cfg.fps+1.36
    place(originals["Surface_VerticalWall"],(wall,wall+layout["wall_depth"]),(0,layout["wall_height"]))
    builder.create_box_mesh("Landing",(-1.55,far,-.3),(1.55,wall+1.,0),surfaces,bpy.data.materials["Mat_Ground"])
    for side in (-1,1):
        center=side*1.30
        builder.create_box_mesh("Portal", (center-.05,roof,0),(center+.05,exit_y,layout["clearance"]),surfaces,bpy.data.materials["Mat_Stairs"])
    ceiling=builder.create_box_mesh("Underpass",(-1.35,roof,layout["clearance"]),(1.35,exit_y,layout["clearance"]+.11),
                                     surfaces,bpy.data.materials["Mat_Stairs"])
    ceiling["allows_regular_support"]=False
    # Narrow posts leave the side tracking shot unobstructed through most of the tunnel.
    for obj in surfaces.objects:
        if obj.name.startswith("Portal"):
            place(obj,(roof,roof+.09),(0,layout["clearance"]),(obj.data.vertices[0].co.x,obj.data.vertices[1].co.x))
    info=assembly.assemble_character_in_playground(cfg)
    arm=info["armature"]
    cam,focus=setup_pipeline_tracking_camera(scene,cfg)
    cam.data.lens=43
    close={}
    for label in ('Vault','Wall'):
        data=bpy.data.cameras.new(label+' detail')
        data.lens=43
        detail=bpy.data.objects.new('Close_'+label,data)
        scene.collection.objects.link(detail)
        close[label]=detail
    for side in "LR":
        bone=arm.data.bones["hand."+side]
        l=bone.length
        palm=builder.create_box_mesh("Palm."+side,(-.39*l,-.5*l,-.15*l),(.39*l,.5*l,.15*l),info["collection"],bpy.data.materials["Mat_Ramp"])
        palm.parent=arm
        palm.parent_type="BONE"
        palm.parent_bone=bone.name
        palm.location=(0,-l/2,0)
    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.update()
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type=="VIEW_3D":
                view=area.spaces.active
                view.region_3d.view_perspective="CAMERA"
                view.region_3d.view_camera_zoom=10
                view.overlay.show_overlays=False
                view.shading.type="SOLID"
                view.shading.color_type="MATERIAL"
                view.shading.show_cavity=True
                view.shading.show_shadows=True
    env=create_mesh_backed_dynamics_query(scene,collection_names=(surfaces.name,))
    initial=fw.create_initial_motion_state(cfg).clone_with(root_orientation_quat_world=(1.,0.,0.,0.))
    planner=fw.MotionPlanner(cfg,armature_obj=arm,environment=env)
    actions=[active.Launch(),active.Hills(),course.BarSwingAction(),active.Link(1),
             revised.SpeedVaultAction(),active.Link(1),active.GroundSlide(),active.Link(1)]
    if not variant: actions.extend((course.ApproachRoll(),revised.WallSupport()))
    for act in actions: planner.add_action(act)
    (out/"config.json").write_text(json.dumps(dict(course=layout,config=vars(cfg)),indent=2,default=str),encoding="utf8")
    scene.frame_end=1
    result=planner.execute(initial_state=initial)
    scene.frame_set(1)
    save(name)
    for label,suffix in (('Vault','speed_vault'),('Wall','wall_traverse')):
        ix=next(j for j,e in enumerate(events) if e['stage'].endswith(suffix))
        first=events[ix-1]['end']+1
        scene.camera=close[label]
        scene.frame_start=first
        scene.frame_end=events[ix]['end']
        scene.frame_set(first)
        for screen in bpy.data.screens:
            for area in screen.areas:
                if area.type=='VIEW_3D':
                    area.spaces.active.camera=scene.camera
        save(name+'_'+label+'_Close')
except BaseException:
    traceback.print_exc()
    print("\033[31mSTOP last committed",last,"\033[0m",flush=True)
    save("failure_scene")
    if last:
        scene=bpy.context.scene
        scene.frame_end=last
        scene.frame_set(1)
        save(name+"_partial")
    raise
finally:
    for code in codes: mon.set_local_events(tool,code,0)
    mon.free_tool_id(tool)
    report()



