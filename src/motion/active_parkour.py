"""PARKOUR-05 planning only. One shared executor, no change to the Bridge dynamics mode."""
from dataclasses import dataclass, replace
from math import pi, radians, degrees, sin, cos, atan2, acos
import bpy
from mathutils import Vector, Quaternion, Matrix
from . import playground_actions as route
from .parkour_actions import UP, point, stance, free_stride
from .terrain_walk import _smoothstep01 as ease, pitch_from_surface_normal
from .framework import MotionMode, MotionRuntimeContext
from .sprint_start import SprintStartAction
from .sprint_brake import evaluate_brake_root_kinematics
from .contact_dynamics import SingleContactDynamics
from .contact_force_solver import ContactWrenchTarget
from .closed_loop_dynamics import ClosedLoopControllerConfig, DesiredMotionReference, step_closed_loop_dynamics
from .kinematic_bridge import convert_body_motion_to_dynamics_state, convert_effective_contacts_to_force_constraints


# [2026-12-13T16:19:45+08:00] PARKOUR-05 force_sample: use the repository contact lever and impulse for both requested moments and solved loads.
def force_sample(spec,force,state,dt):
    return SingleContactDynamics(spec.contact_id,spec.contact_point_world,force,state.com_position_world,
                                 spec.surface_normal_world,spec.friction_coeff,dt,spec.surface_id)


@dataclass
class RunningContext(MotionRuntimeContext):
    action: object=None

    # [2026-12-13T16:19:45+08:00] PARKOUR-05 compose_planned_pose: turn support-leg extension into a one-step forecast before the shared composer dispatches each stride.
    def compose_planned_pose(self,planned_pose,*args,**kwargs):
        a=self.action
        executor=self.bridge_executor
        source=executor._last_dynamics_source
        p=planned_pose
        if source is None:
            return super().compose_planned_pose(p,*args,**kwargs)
        body,_,_,inertia,_=source
        state=convert_body_motion_to_dynamics_state(body,inertia,mass_distribution=executor.controller.mass_distribution)
        contact=executor.last_multi_contact
        specs=convert_effective_contacts_to_force_constraints(contact)
        dt=p.dt
        cfg=self.config
        pose=body.pose
        leg=sum(pose.bone_rest_lengths[b+'.L'] for b in ('thigh','shin'))
        v=body.root_linear_velocity[1]
        sprint=isinstance(a,SprintStartAction)
        ramp=isinstance(a,route.RampRunAction)
        prep=sprint and p.active_step_index<0
        knees=[abs(pose.joint_rotations_rad['shin.'+key[-1]][0]) for key in contact.effective_contacts]
        load=min(1.,max(knees,default=0.)/(pi*.48))
        releasing=any(not getattr(p,key).is_locked for key in contact.effective_contacts)
        drive=(.70+.30*load) if specs else 0.
        goal=a.cruise
        if prep: goal=0.
        elif ramp:
            remaining=(a.finish_frame-p.frame+1)*dt
            goal=(a.target-pose.root_position[1])/remaining
            grade=pitch_from_surface_normal(self.environment.query_ground_support_at(*pose.root_position[:2]).surface_normal_world)
            goal+=max(-.19,min(.19,-grade*.016))
            exit_weight=ease(1-remaining/(cfg.run_cycle_frames*dt))
            goal=goal*(1-exit_weight)+cfg.sprint_target_speed*exit_weight
        thrust=min(6.4*drive,max(-3.5*drive,(goal-v)*(.86 if sprint else .77)/dt)) if specs else 0.
        vertical=(1.6+load*2.4+(1.6 if releasing else 0.)) if specs and not prep else 0.
        policy=ClosedLoopControllerConfig(dt=dt)
        intent=(0.,thrust,vertical) if specs else policy.gravity_acceleration_world
        wrench=ContactWrenchTarget.from_target_motion(state.mass,intent,state.com_position_world,
                                                       gravity_acceleration_world=policy.gravity_acceleration_world)
        moment=Vector((0,0,0))
        for spec in specs:
            share=tuple(Vector(wrench.target_force_world)/len(specs))
            moment+=Vector(force_sample(spec,share,state,dt).torque_about_com)
        ref=DesiredMotionReference(target_linear_acceleration_world=intent,target_angular_momentum_rate_world=tuple(moment))
        pred=step_closed_loop_dynamics(state,ref,specs,policy,frame_index=pose.frame)
        forces=pred.actual_contact_forces
        impulse=sum(force_sample(s,forces[s.contact_id],state,dt).linear_impulse[1] for s in specs if s.contact_id in forces)
        valid=pred.state_advanced and pred.is_physically_valid
        dv=pred.state_next.com_velocity_world[1]-state.com_velocity_world[1] if valid else 0.
        # Keep measured internal motion separate from the forward change predicted at the COM.
        speed=v+dv
        root=Vector(pose.root_position)
        root.y+=dt*speed
        env=self.environment
        root.z=point(env.query_ground_support_at(root.x,root.y)).z
        a.predictions[p.frame]=dict(source=pose.frame,source_com_v=state.com_velocity_world,source_support=list(contact.effective_contacts),
            intent_speed=goal,intent_accel=intent,load=load,releasing=releasing,solver=pred.solver_status.value,
            status=pred.step_status.value,valid=valid,control_feasible=pred.is_control_feasible,message=pred.message,
            predicted_forces_N=dict(forces),forward_impulse_Ns=impulse,predicted_com_v=pred.state_next.com_velocity_world,
            predicted_com=pred.state_next.com_position_world,reference_speed=speed)
        ratio=min(1.,max(0.,speed/cfg.sprint_target_speed))
        feet={}
        for side in 'LR':
            key='foot_'+side
            f=getattr(p,key)
            x,y,z=f.world_xyz
            if f.is_locked:
                if ramp:
                    feet[key]=f
                    continue
                if key not in contact.effective_contacts:
                    lead=(cfg.run_stance_frames-1)*.5*speed*dt
                    anchor=Vector((x,root.y+min(lead,leg*.25),root.z))
                    f=stance(env,anchor,z-f.contact_anchor_reference_world_xyz[2])
                    patch=env.query_ground_support_at(anchor.x,anchor.y)
                    f=replace(f,rotation_deg=(pitch_from_surface_normal(patch.surface_normal_world),0.,0.))
                else:
                    rec=contact.effective_contacts[key]
                    f=replace(f,world_xyz=tuple(Vector(rec.world_position)+Vector(rec.world_normal)*(z-f.contact_anchor_reference_world_xyz[2])),
                              contact_anchor_reference_world_xyz=rec.world_position,surface_id=rec.surface_id)
            else:
                offset=y-p.root_position[1]
                reach=min(.76*leg,leg*(.36+.40*ratio))
                dest=root.y+max(-reach,min(reach,offset*(1+.13*ratio)))
                ground=point(env.query_ground_support_at(x,y)).z
                height=z-ground+.054*ratio*abs(sin(radians(f.rotation_deg[0])))
                if p.is_flight and key in contact.effective_contacts:
                    # Follow through behind the pelvis before recovering the unloaded heel.
                    extension=leg*(.88+.08*drive)
                    lift=leg*(.15+.08*ratio)
                    hip_z=pose.pelvis_position[2]-pose.root_position[2]
                    behind=max(0.,extension**2-(hip_z-lift)**2)**.5
                    dest=root.y-min(leg*(.36+.17*ratio),behind)
                    height=lift
                elif sprint and not prep and p.is_flight and specs:
                    dest=max(dest,root.y+leg*(.30+.17*ratio))
                    height=max(height,leg*(.29+.11*ratio))
                f=replace(f,world_xyz=(x,dest,point(env.query_ground_support_at(x,dest)).z+height))
            feet[key]=f
        fk=dict(p.fk_joint_rotations_deg)
        lateral,h,fore=p.pelvis_location
        if sprint and not prep:
            for j,side in enumerate('LR'):
                key='upper_arm.'+side
                swing=(-1)**j*sin(2*pi*p.gait_phase)
                fk[key]=(cfg.sprint_arm_swing_deg*(.60+.40*ratio)*swing,0.,fk[key][2])
                fk['forearm.'+side]=(68+18*max(0.,swing),0.,0.)
            h+=leg*(.055 if p.is_flight and releasing else .032 if len(specs)==1 else -.015)*drive
        p=replace(p,root_position=tuple(root),speed_mps=speed,accel_mps2=dv/dt,
                  pelvis_location=(lateral,h,fore),fk_joint_rotations_deg=fk,**feet)
        return super().compose_planned_pose(p,*args,**kwargs)


class Propelled:
    # [2026-12-13T16:19:45+08:00] PARKOUR-05 execute: bind a planning context to the original action without replacing its Bridge or changing its dynamics policy.
    def execute(self,initial_state,context):
        self.predictions={}
        if isinstance(self,route.RampRunAction):
            self.leg=sum(context.bridge_executor._last_dynamics_source[0].pose.bone_rest_lengths[b+".L"] for b in ("thigh","shin"))
        self.cruise=initial_state.horizontal_speed_mps or context.config.sprint_target_speed
        return super().execute(initial_state,RunningContext(**vars(context),action=self))


class Launch(Propelled,SprintStartAction):
    pass


class Hills(Propelled,route.RampRunAction):
    # [2026-12-13T16:19:45+08:00] PARKOUR-05 estimate_duration_frames: budget alternating footholds using incline and measured leg length to keep uphill steps reachable.
    def estimate_duration_frames(self,initial_state,config,environment=None):
        from math import ceil
        nominal=super().estimate_duration_frames(initial_state,config,environment)
        _,(start,end),(base,peak)=route.bounds('Surface_Ramp_Up')
        grade=(peak-base)/(end-start)
        travel=self.edge-initial_state.position[1]-2*initial_state.horizontal_speed_mps/config.fps
        stride=self.leg/(1+.36*grade)
        return max(nominal,ceil(travel/(2*stride))*config.run_cycle_frames)

    # [2026-12-13T16:19:45+08:00] PARKOUR-05 prepare: use the measured remaining terrain and stride budget for speed feedback on the slopes.
    def prepare(self,ctx,pose,state,forward,leg,reach):
        setup,keys=super().prepare(ctx,pose,state,forward,leg,reach)
        self.target=setup[1]
        self.finish_frame=state.frame+setup[4]-1
        return setup,keys


class Link(Propelled,route.RunAction):
    # [2026-12-13T16:19:45+08:00] PARKOUR-05 execute: derive cadence and stride from incoming speed, support and measured leg reach before invoking RunAction.
    def execute(self,initial_state,context):
        cfg=context.config
        body=context.bridge_executor._last_dynamics_source[0]
        leg=sum(body.pose.bone_rest_lengths[b+'.L'] for b in ('thigh','shin'))
        v=initial_state.horizontal_speed_mps
        supported=bool(context.bridge_executor.last_multi_contact.effective_contacts)
        half=max(3,round(min(.35,leg*1.12/v)*cfg.fps))
        local=replace(cfg,run_cycle_frames=2*half,run_stance_frames=max(2,round(half*(.55 if supported else .5))),
                      run_step_length=v*half/cfg.fps)
        return super().execute(initial_state,replace(context,config=local))


@dataclass
class VaultContext(MotionRuntimeContext):
    action: object=None

    # [2026-12-13T16:19:45+08:00] PARKOUR-05 compose_planned_pose: turn the pelvic girdle with both legs while the shoulders counter-rotate to retain palm contact.
    def compose_planned_pose(self,p,*args,**kwargs):
        turn=self.action.turn
        p=replace(p,pelvis_rotation_deg=(p.pelvis_rotation_deg[0],turn,0.),
                  spine_rotation_deg=(p.spine_rotation_deg[0],-.65*turn,0.))
        return super().compose_planned_pose(p,*args,**kwargs)


# [2026-12-13T16:19:45+08:00] PARKOUR-05 landing_leg: request a level loaded foot by coordinating ankle dorsiflexion with knee flexion and the measured leg length.
def landing_leg(ctx,pose,root,hip,orient,pitch,side,clearance,leg,speed,fk):
    ankle=ctx.bridge_executor.controller.joint_model.get_spec('foot.'+side)
    bend=ankle.max_deg[0]*min(.94,.61+.07*speed)
    hip.z=root.z+clearance+leg*cos(radians(bend))
    contact=free_stride(pose,side,hip,orient,pitch+bend,2*bend,fk)
    fk['foot.'+side]=(bend,0.,0.)
    return stance(ctx.environment,Vector(contact.world_xyz),clearance)


class Vault(route.SpeedVaultAction):
    # [2026-12-13T16:19:45+08:00] PARKOUR-05 execute: supply the extra pelvic degree of freedom through the existing planning interface.
    def execute(self,initial_state,context):
        return super().execute(initial_state,VaultContext(**vars(context),action=self))

    # [2026-12-13T16:19:45+08:00] PARKOUR-05 prepare: preserve the queried support patch and tailor free-arm balance and supporting elbow extension to its height.
    def prepare(self,ctx,pose,state,forward,leg,reach):
        setup,keys=super().prepare(ctx,pose,state,forward,leg,reach)
        self.local=parts_in_rest(ctx,pose)
        origin,dy,n,top,land,hand,load,_=setup
        front=self.measurements['front'][1]
        usable=self.measurements['back'][1]-front
        inset=min(.5*usable,pose.bone_rest_lengths['hand.R']*.56)
        patch=ctx.environment.query_ground_support_at(top.x,front+inset)
        hand=route.palm(ctx.environment,'R',patch,forward,route.ContactType.UNILATERAL)
        top=point(patch)
        self.measurements.update(support=tuple(top),surface=patch.surface_id)
        setup=origin,dy,n,top,land,hand,load,reach
        keys[1]=(.32,(65,69,0,-57),(32,65+6*load,19,0))
        keys[2]=(.51,(78,36,0,-69),(2,32-5*load,49,0))
        self.start_z=pose.pelvis_position[2]
        return setup,keys

    # [2026-12-13T16:19:45+08:00] PARKOUR-05 intent: sequence single-leg compression, lateral lead, arm extension, asymmetric tuck and foot recovery around the measured box.
    def intent(self,ctx,setup,state,pose,forward,yaw,leg,clearance,t,i):
        origin,dy,n,top,land,hand,load,reach=setup
        k=i+1
        plant=max(3,round(.36*n))
        release=plant+max(2,round(.14*n))
        touch=n-1
        push=ease((k-1)/(plant-1))
        press=ease((k-plant)/(release-plant))
        arc=max(0.,min(1.,(k-release)/(touch-release)))
        fold=ease(arc/.14)*(1-ease((arc-.61)/.39))
        lead=push*(1-ease(arc/.14))
        center=top.y-.72*reach
        end=top.y-.54*reach
        root=origin.copy()
        if k<=plant:
            root.y=origin.y+dy*k+(center-origin.y-dy*plant)*(k/plant)**2
        elif k<=release:
            root.y=center+(end-center)*(k-plant)/(release-plant)
        else:
            root.y=end+(land.y-end)*arc**1.38+max(0,k-touch)*dy
        trunk=sum(pose.bone_rest_lengths[b] for b in ('pelvis','spine'))
        start=top.z+.80*reach-.97*trunk
        raised=start+.12*reach
        if k<=release:
            h=self.start_z+(start-self.start_z)*push-.07*leg*sin(pi*min(1.,k/plant))+.12*reach*press
        else:
            h=raised+(land.z+.94*leg-raised)*arc+(top.z+.92*leg-raised)*sin(pi*arc)**.70
        self.turn=5*press*(1-arc)+14*fold
        hip=root.copy()
        hip.x-=leg*(.045*press*(1-arc)+.136*fold)
        hip.z=h
        pitch=5+3*press*(1-arc)
        orient=yaw @ Quaternion(UP,radians(self.turn)) @ Quaternion((1,0,0),radians(-pitch))
        feet,fk=[],{}
        planted='L' if k==1 else 'R' if k==touch else None
        if planted:
            support=landing_leg(ctx,pose,root,hip,orient,pitch,planted,clearance,leg,dy*ctx.config.fps,fk)
        for j,side in enumerate('LR'):
            offset=Matrix(pose.bone_rest_parent_matrices['thigh.'+side]).translation
            if side==planted:
                feet.append(support)
            else:
                sweep=(14+4*j)*fold+(5 if j==0 else 19)*lead
                flex=39+(-33 if j==0 else -19)*lead+(71-4*j)*fold
                knee=75+(22-8*j)*lead+(26-6*j)*fold
                lateral=(32 if not j else 20)*lead
                rot=orient @ Quaternion((0,1,0),radians(lateral)) @ Quaternion(UP,radians(sweep))
                foot=free_stride(pose,side,hip+orient@offset-rot@offset,rot,flex,knee,fk)
                fk['thigh.'+side]=(flex,-sweep,lateral)
                pos=Vector(foot.world_xyz)
                heel=min((rot@Quaternion((1,0,0),radians(flex-knee+fk['foot.'+side][0]))@v).z for v in self.local['Foot_'+side])
                forefoot=rot@Quaternion((1,0,0),radians(flex-knee+fk['foot.'+side][0]))
                span=[pos.y+(forefoot@v).y for v in self.local['Foot_'+side]]
                crossing=max(span)>self.measurements['front'][1] and min(span)<self.measurements['back'][1]
                surface=top.z if crossing else root.z
                pos.z=max(pos.z,surface-heel+leg*.035)
                feet.append(replace(foot,world_xyz=tuple(pos)))
        hands={'R':hand} if plant<=k<=release else {}
        return root,hip,0.,pitch,12+4*lead-5*press*(1-arc),-7.,MotionMode.RUN if k>=touch else MotionMode.VAULT,feet,fk,hands


# [2026-12-13T16:19:45+08:00] PARKOUR-05 geometry: sample real bone-parented mesh vertices in world space for floor and roof feedback without posing any bones.
def geometry(arm):
    graph=bpy.context.evaluated_depsgraph_get()
    parts={}
    for obj in arm.children:
        if obj.type=='MESH' and obj.parent_bone:
            mesh=obj.evaluated_get(graph)
            parts[obj.name]=[mesh.matrix_world@v.co for v in mesh.data.vertices]
    return parts


# [2026-12-13T16:19:45+08:00] PARKOUR-05 parts_in_rest: recover mesh offsets from the current articulated pose so both heel clearance and seat height use the same geometry.
def parts_in_rest(ctx,pose):
    local={}
    for name,verts in geometry(ctx.armature_obj).items():
        bone=bpy.data.objects[name].parent_bone
        world=Matrix(pose.bone_world_matrices[bone])
        rest=ctx.armature_obj.data.bones[bone].matrix_local.to_3x3()
        local[name]=[rest@(world.inverted()@v) for v in verts]
    return local


class GroundSlide(route.SlideAction):
    # [2026-12-13T16:19:45+08:00] PARKOUR-05 prepare: measure actual mesh extents in their bone frames to seat the projected thigh and pelvis on the queried ground.
    def prepare(self,ctx,pose,state,forward,leg,reach):
        setup,keys=super().prepare(ctx,pose,state,forward,leg,reach)
        self.local=parts_in_rest(ctx,pose)
        self.start=pose.pelvis_position[2]-setup[0].z
        self.measurements['contact_model']='moving mesh clearance only, no friction force or locked slide anchor'
        self.flex_max=ctx.bridge_executor.controller.joint_model.get_spec('thigh.L').max_deg[0]
        return setup,keys

    # [2026-12-13T16:19:45+08:00] PARKOUR-05 bottom: project the measured mesh around its joint pivot so ankle pitch and thigh flexion affect required clearance.
    def bottom(self,name,pitch):
        return min((Quaternion((1,0,0),radians(pitch))@v).z for v in self.local[name])

    # [2026-12-13T16:19:45+08:00] PARKOUR-05 intent: align moving thigh, heel and seat during braking, then retract the trail foot before the first recovery stance.
    def intent(self,ctx,setup,state,pose,forward,yaw,leg,clearance,t,i):
        origin,n,v,end,front,back,_,recline,trunk=setup
        fps=ctx.config.fps
        d=evaluate_brake_root_kinematics(i+1,v-end,n-1,fps)[0]+end*(i+1)/fps
        travel=(end*n+(v-end)*(n-1)*.5)/fps
        d+=(back.y-origin.y+1.65*trunk-travel)*ease((i+1)/(n-1))
        root=origin+forward*d
        floor=ctx.environment.query_ground_support_at(root.x,root.y,start_z=origin.z+route.clearance_height(pose))
        root.z=point(floor).z
        down=ease(d/(front.y-origin.y))
        up=ease((root.y-back.y-.39*trunk)/(.91*trunk))
        slide=down*(1-up)
        tilt=min(recline*.81,40.)
        pitch=4-(tilt+4)*slide
        spine=11-(recline-tilt+11)*slide
        drift=sin(pi*max(0.,min(1.,(root.y-front.y)/(back.y-front.y))))
        height=max(-self.bottom('Pelvis',tilt),-self.bottom('UpperLeg_L',90))+.003
        self.measurements.update(seat_offset=height,tilt=tilt)
        h=(1-slide)*(self.start*(1-up)+leg*up)+height*slide
        hip=root+UP*h
        orientation=yaw@Quaternion((1,0,0),radians(-pitch))
        feet,fk=[],{}
        if i==n-1:
            support=landing_leg(ctx,pose,root,hip,orientation,pitch,'R',clearance,leg,end,fk)
        for j,side in enumerate('LR'):
            thigh=96+drift if not j else 128+4*drift
            bend=7+drift if not j else 71+8*drift
            flex=min(self.flex_max,39+(thigh-tilt-39)*slide+27*sin(pi*slide))
            knee=73+(bend-73)*slide+36*sin(pi*slide)
            if i==n-1 and j==1:
                feet.append(support)
                continue
            foot=free_stride(pose,side,hip,orientation,flex,knee,fk)
            pos=Vector(foot.world_xyz)
            pos.z=max(pos.z,root.z-self.bottom('Foot_'+side,foot.rotation_deg[0])+.004,root.z+clearance)
            feet.append(replace(foot,world_xyz=tuple(pos)))
        return root,hip,0.,pitch,spine,slide*17-6,MotionMode.RUN if i==n-1 else MotionMode.SLIDE,feet,fk,{}

