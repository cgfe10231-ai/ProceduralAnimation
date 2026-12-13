"""PARKOUR-04 route-aware intentions for the shared motion runtime."""
from dataclasses import replace
from math import sin, cos, pi, radians, degrees, acos, atan2
import bpy
from mathutils import Vector, Matrix, Quaternion
from .parkour_actions import _ParkourAction, UP, point, free_stride, stance, heading
from .framework import MotionMode
from .kinematic_bridge import PlannedFootTarget, PlannedHandTarget
from .contact_model import compute_hand_target_from_surface, ContactType
from .run_cycle import RunAction, compute_run_swing_point
from .terrain_walk import TerrainRouteInput, plan_terrain_footsteps, pitch_from_surface_normal, _smoothstep01
from .sprint_brake import evaluate_brake_root_kinematics
from .body_inertia import compute_whole_body_inertia_from_snapshots


# [2026-12-13T00:11:28+08:00] PARKOUR-04 bounds: get the real target envelope for ray origins without coupling actions to course dimensions.
def bounds(name):
    obj=bpy.data.objects[name].evaluated_get(bpy.context.evaluated_depsgraph_get())
    pts=[obj.matrix_world @ Vector(c) for c in obj.bound_box]
    return tuple((min(values),max(values)) for values in zip(*pts))


# [2026-12-13T00:11:28+08:00] PARKOUR-04 palm: express a measured grasp or unilateral contact after FK track composition without changing actuators.
def palm(env, side, hit, tangent, kind):
    patch=env.mesh_adapter.find_nearest(tuple(point(hit)),max_distance=.01)
    wrist,angle=compute_hand_target_from_surface(side,patch,tuple(tangent))
    return PlannedHandTarget(wrist,rotation_deg=angle,is_locked=True,contact_intent=True,
        surface_id=patch.surface_id,contact_type=kind,normal_world=patch.surface_normal_world,enabled=False)


# [2026-12-13T00:11:28+08:00] PARKOUR-04 symmetric: package arm goals for the existing independent segment evaluator.
def symmetric(t,arm,elbow,wrist=0.,spread=0.):
    return (t,(arm,elbow,wrist,-spread),(arm,elbow,wrist,spread))


class StrideLink(RunAction):
    # [2026-12-13T00:11:28+08:00] PARKOUR-04 execute: advance the first gait sample from actual velocity, matching step length and cadence on flat exits.
    def execute(self,initial_state,context):
        cfg=context.config
        v=initial_state.horizontal_speed_mps
        origin=Vector(initial_state.position)+heading(initial_state)*v/cfg.fps
        half=round(cfg.fps*(.22 if v>3 else .35))
        local=replace(cfg,run_cycle_frames=2*half,run_stance_frames=max(2,round(half*.53)),run_step_length=v*half/cfg.fps)
        result=super().execute(initial_state.clone_with(position=tuple(origin)),replace(context,config=local))
        result.initial_state=initial_state
        return result


class RampRunAction(_ParkourAction):
    name="ramp_run"
    # [2026-12-13T00:11:28+08:00] PARKOUR-04 estimate_duration_frames: derive an even number of strides from remaining support and incoming cadence.
    def estimate_duration_frames(self,initial_state,config,environment=None):
        self.edge=bounds("Surface_Ramp_ExitGround")[1][1]
        travel=self.edge-initial_state.position[1]-initial_state.horizontal_speed_mps/config.fps*2
        cycles=max(1,round(travel*config.fps/(initial_state.horizontal_speed_mps*config.run_cycle_frames)))
        return cycles*config.run_cycle_frames

    # [2026-12-13T00:11:28+08:00] PARKOUR-04 prepare: use seam-aware landing plans and real slope normals to time running support.
    def prepare(self,ctx,pose,state,forward,leg,reach):
        c=ctx.config
        n=self.estimate_duration_frames(state,c)
        half=c.run_half_step_frames
        origin=Vector(state.position)
        step=state.horizontal_speed_mps/c.fps
        target=self.edge-2*step
        stride=(target-origin.y)*half/n
        start=origin+forward*(1.5*stride/half)
        finish=start+forward*((n//half-1)*stride)
        width=abs(Matrix(pose.bone_rest_parent_matrices["thigh.L"]).translation.x)*2
        route=TerrainRouteInput(tuple(start),tuple(finish),nominal_stride_m=stride,step_width_m=width,
            max_step_length_m=2.6*stride,step_frames=half,stand_start_frames=0,stand_stop_frames=0,
            base_clearance_m=c.run_step_height)
        steps,_=plan_terrain_footsteps(route,ctx.environment,state.frame)
        anchors=[steps[0].stance_xyz]+[s.swing_end_xyz for s in steps[:-1]]
        self.surfaces=[s.stance_surface_id for s in steps]
        print("FOOTHOLDS",anchors,flush=True)
        keys=[]
        for k in range(n//half):
            drive=c.run_arm_swing_deg*(-1)**k
            keys.append(((k+.5)*half/n,(drive,77,0,-5),(-drive,77,0,5)))
        keys.append(symmetric(1.,-16,56))
        return (origin,target,anchors,half,n,stride),keys

    # [2026-12-13T00:11:28+08:00] PARKOUR-04 intent: alternate true sole locks and swing arcs, letting downhill stride travel grow with speed.
    def intent(self,ctx,setup,state,pose,forward,yaw,leg,clearance,t,i):
        origin,target,anchors,half,n,stride=setup
        env=ctx.environment
        u=(i+1)/n
        root=origin+forward*((target-origin.y)*(u+.055*u*(1-u)*(1-2*u)))
        ground=env.query_ground_support_at(root.x,root.y)
        root.z=point(ground).z
        grade=pitch_from_surface_normal(ground.surface_normal_world)
        k,local=divmod(i,half)
        anchor=Vector(anchors[k])
        support=env.query_ground_support_at(anchor.x,anchor.y)
        slope=pitch_from_surface_normal(support.surface_normal_world)
        h=leg+clearance+ctx.config.run_pelvis_base_z-.035-.002*abs(grade)
        h+=.028*sin(pi*local/half)**2
        hip=root+UP*h
        feet=[]
        for j,side in enumerate("LR"):
            age=local if k%2==j else local+half
            if age<ctx.config.run_stance_frames:
                feet.append(replace(stance(env,anchor,clearance),rotation_deg=(slope,0.,0.)))
                continue
            start=k if k%2==j else k-1
            span=ctx.config.run_stance_frames-1
            phase=(age-span)/(2*half-span)
            a=anchors[start][1] if start>=0 else anchors[0][1]-stride
            b=anchors[start+2][1] if start+2<len(anchors) else a+2*stride
            y,lift=compute_run_swing_point(a,b,phase,ctx.config.run_step_height)
            x=root.x+Matrix(pose.bone_rest_parent_matrices["thigh."+side]).translation.x
            floor=env.query_ground_support_at(x,y)
            pos=point(floor)+UP*(clearance+lift)
            feet.append(PlannedFootTarget(tuple(pos),rotation_deg=(grade-39*sin(pi*phase),0.,0.),contact_intent=False))
        lean=ctx.config.run_torso_lean_deg+.44*grade
        return root,hip,0.,4.,lean,-lean*.55,MotionMode.RUN,feet,{},{}


class BarSwingAction(_ParkourAction):
    name="bar_swing"
    # [2026-12-13T00:11:28+08:00] PARKOUR-04 estimate_duration_frames: derive jump timing from the two real lips and bar, including a planted landing.
    def estimate_duration_frames(self,initial_state,config,environment=None):
        self.near=bounds("Surface_Ramp_ExitGround")[1][1]
        self.far=bounds("Landing")[1][0]
        box=bounds("Surface_LedgeBar_Crossbar")
        self.bar=tuple((a+b)/2 for a,b in box)
        v=initial_state.horizontal_speed_mps
        return round((self.far-initial_state.position[1])/v*config.fps)+round(.45*config.fps)

    # [2026-12-13T00:11:28+08:00] PARKOUR-04 prepare: measure reach, center of mass, air gap and the real front face for a bilateral hang.
    def prepare(self,ctx,pose,state,forward,leg,reach):
        env=ctx.environment
        c=ctx.config
        n=self.estimate_duration_frames(state,c)
        origin=Vector(state.position)
        v=state.horizontal_speed_mps
        dy=v/c.fps
        take=point(env.query_ground_support_at(origin.x,self.near-dy))
        land=point(env.query_ground_support_at(origin.x,self.far+dy))
        air=env.ray_ground_elevation(origin.x,(self.near+self.far)/2,start_z=take.z+clearance_height(pose))
        if air is not None: raise ValueError(("Unexpected support in gap",air))
        inertia=compute_whole_body_inertia_from_snapshots(pose)
        com=Vector(inertia.com_world)
        arms={}
        for side in "LR":
            shoulder=Matrix(pose.bone_world_matrices["upper_arm."+side]).translation
            ray=(shoulder.x,self.near,self.bar[2])
            hit=env.query_spatial_surface(ray,tuple(forward),max_distance=self.far-self.near)
            arms[side]=palm(env,side,hit,UP,ContactType.GRASP)
        wrist=(Vector(arms["L"].world_xyz)+Vector(arms["R"].world_xyz))*.5
        spine=pose.bone_rest_lengths["pelvis"]+pose.bone_rest_lengths["spine"]
        radius=spine+.80*reach
        angle=min(23.,degrees(atan2(v*.14,radius+abs(com.z-pose.pelvis_position[2]))))
        extent=radius*sin(radians(angle))
        catch=max(3,round((wrist.y-extent-origin.y)/dy))
        release=catch+max(4,round(2*radius*radians(angle)*c.fps/(v*.66)))
        landing=n-1
        self.measurements=dict(takeoff=tuple(take),gap_support=air,landing=tuple(land),wrist=tuple(wrist),
            entry_speed=v,com=tuple(com),bar_surface=arms["L"].surface_id,catch=catch,release=release)
        keys=[symmetric(.08,-26,50),symmetric((catch-1)/(n-1),143-angle*.18,74,-40+angle),
              symmetric((release-1)/(n-1),143+angle*.18,74,-40-angle),
              symmetric(.89,44,58,0,8),symmetric(1.,-10,67,0,5)]
        self.free=None
        return (origin,dy,take,land,wrist,radius,angle,extent,catch,release,landing,arms),keys

    # [2026-12-13T00:11:28+08:00] PARKOUR-04 intent: rotate an articulated hanging body around the grasp and carry measured release speed into flight.
    def intent(self,ctx,setup,state,pose,forward,yaw,leg,clearance,t,i):
        origin,dy,take,land,wrist,radius,angle,extent,catch,release,landing,arms=setup
        k=i+1
        hands={}
        root=origin.copy()
        level=wrist.z-radius*cos(radians(angle))
        if k<catch:
            u=k/catch
            root.y=origin.y+dy*k+(wrist.y-extent-origin.y-dy*catch)*u*u
            h=take.z+leg+(level-take.z-leg)*u-.11*leg*sin(2*pi*u)
            lean=12+(angle-12)*u
        elif k<=release:
            u=(k-catch)/(release-catch)
            theta=angle*(2*u-1)
            root.y=wrist.y+radius*sin(radians(theta))
            h=wrist.z-radius*cos(radians(theta))
            lean=-theta
            hands=arms
        else:
            if self.free is None:
                self.free=(Vector(state.position),Vector(state.velocity),pose.pelvis_position[2])
            pos,vel,h0=self.free
            span=landing-release
            u=min(1.,(k-release)/span)
            distance=land.y-pos.y
            advance=vel.dot(forward)*span/ctx.config.fps
            root=pos+forward*(advance*u+(distance-advance)*u*u)
            root.z=take.z+(land.z-take.z)*u
            h=h0+(land.z+.90*leg-h0)*u+.30*leg*sin(pi*u)
            lean=-angle+(angle+15)*u
            if k>landing:
                root.y=land.y+dy*(k-landing)
                h=land.z+leg
        hip=Vector((root.x,root.y,h))
        p=lean*.80
        orient=yaw @ Quaternion((1,0,0),radians(-p))
        feet,fk=[],{}
        for j,side in enumerate("LR"):
            lateral=Matrix(pose.bone_rest_parent_matrices["thigh."+side]).translation
            if k==1 and j==0:
                feet.append(stance(ctx.environment,take+lateral,clearance))
            elif k>=landing and j==1:
                feet.append(stance(ctx.environment,land+lateral+forward*(dy*.5),clearance))
            else:
                tuck=sin(pi*t)
                flex=44+35*tuck+(1-2*j)*19*sin(2*pi*t)
                bend=76+37*tuck+(1-2*j)*10*sin(2*pi*t)
                feet.append(free_stride(pose,side,hip,orient,flex,bend,fk))
        mode=MotionMode.RUN if k>=landing else MotionMode.CLIMB if hands else MotionMode.JUMP
        return root,hip,0.,p,lean-p,-lean*.4,mode,feet,fk,hands


# [2026-12-13T00:12:50+08:00] PARKOUR-04 clearance_height: place low probes below ceilings and the bar using measured torso size.
def clearance_height(pose):
    return pose.bone_rest_lengths["spine"]


class SpeedVaultAction(_ParkourAction):
    name="speed_vault"
    # [2026-12-13T00:12:50+08:00] PARKOUR-04 estimate_duration_frames: adjust flight and planting time to the barrier profile and approach speed.
    def estimate_duration_frames(self,initial_state,config,environment=None):
        self.box=bounds("Surface_VaultBox")
        _,(front,back),(base,top)=self.box
        return round(config.fps*((back-initial_state.position[1]+(top-base))/initial_state.horizontal_speed_mps+.3))

    # [2026-12-13T00:12:50+08:00] PARKOUR-04 prepare: query the support patch, opposite face and receiving ground before choosing one supporting palm.
    def prepare(self,ctx,pose,state,forward,leg,reach):
        env=ctx.environment
        c=ctx.config
        n=self.estimate_duration_frames(state,c)
        origin=Vector(state.position)
        (xmin,xmax),(a,b),(low,high)=self.box
        probe=origin+UP*((high-low)*.5)
        front=point(env.query_spatial_surface(tuple(probe),tuple(forward),max_distance=b-origin.y))
        back=point(env.mesh_adapter.ray_cast((origin.x,b+leg,probe.z),tuple(-forward),distance=2*leg))
        side="R"
        shoulder=Matrix(pose.bone_world_matrices["upper_arm.R"]).translation
        width=back.y-front.y
        patch=env.query_ground_support_at(shoulder.x,front.y+width*.42)
        top=point(patch)
        hand=palm(env,side,patch,forward,ContactType.UNILATERAL)
        land=point(env.query_ground_support_at(origin.x,back.y+leg*1.04))
        dy=state.horizontal_speed_mps/c.fps
        self.measurements=dict(front=tuple(front),back=tuple(back),support=tuple(top),surface=patch.surface_id,
                               lateral_interval=(xmin,xmax),landing=tuple(land),duration=n)
        load=(top.z-origin.z)/leg
        keys=[(.14,(-24,45,0,-8),(31,41,0,3)),
              (.35,(55,51,0,-49),(20,52,24,0)),
              (.53,(81,36,0,-62),(4,52,46,0)),
              (.72,(34,56,0,-29),(-27,39,11,4)),
              (1.,(-18,68,0,-5),(22,72,0,5))]
        return (origin,dy,n,top,land,hand,load,reach),keys

    # [2026-12-13T00:12:50+08:00] PARKOUR-04 intent: use unilateral support, free-arm balance and lateral knee tucking to clear the measured top.
    def intent(self,ctx,setup,state,pose,forward,yaw,leg,clearance,t,i):
        origin,dy,n,top,land,hand,load,reach=setup
        k=i+1
        plant=max(3,round(n*.36))
        release=plant+max(1,round(n*.12))
        touch=n-1
        root=origin.copy()
        if k<=plant:
            u=k/plant
            root.y=origin.y+dy*k+(top.y-.69*reach-origin.y-dy*plant)*u*u
        elif k<=release:
            root.y=top.y-reach*(.69-.21*(k-plant)/(release-plant))
        else:
            progress=min(1.,(k-release)/(touch-release))
            root.y=top.y-.48*reach+(land.y-top.y+.48*reach)*progress**1.45
        if k>touch: root.y=land.y+dy
        hands={"R":hand} if plant<=k<=release else {}
        torso=pose.bone_rest_lengths["pelvis"]+pose.bone_rest_lengths["spine"]
        base=origin.z+.93*leg
        push=top.z+.86*reach-.97*torso
        apex=top.z+leg*(.70+.18*load)
        if k<plant:
            h=base+(push-base)*_smoothstep01(k/plant)
        elif k<=release:
            h=push
        else:
            u=(k-release)/(touch-release)
            h=push+(base-push)*u+(apex-push)*sin(pi*min(1.,u))
        lift=sin(pi*_smoothstep01(t))
        hip=Vector((root.x-.14*leg*lift*_smoothstep01((k-release)/3),root.y,h))
        lean=13+6*lift
        p=5.
        # Move the tuck to the free side after the plant without rotating the grasped wrist.
        orientation=yaw @ Quaternion((1,0,0),radians(-p))
        feet,fk=[],{}
        for j,side in enumerate("LR"):
            lateral=Matrix(pose.bone_rest_parent_matrices["thigh."+side]).translation
            if k==1 and j==0:
                feet.append(stance(ctx.environment,root+lateral,clearance))
            elif k>=touch and j==1:
                feet.append(stance(ctx.environment,land+lateral+forward*dy*.5,clearance))
            else:
                # [2026-12-13T00:25:29+08:00] PARKOUR-04 SpeedVaultAction.intent: pivot both limbs at the hips to keep foot and joint references consistent.
                arc=max(0.,min(1.,(k-release)/(touch-release)))
                tuck=_smoothstep01(arc/.34)*(1-_smoothstep01((arc-.62)/.38))
                trail=_smoothstep01(k/plant)*(1-_smoothstep01(arc/.28))
                flex=42-27*trail+(60+7*load)*tuck
                bend=73+26*trail+(55-6*j)*tuck
                sweep=(20+4*j)*tuck
                rotated=orientation @ Quaternion(UP,radians(sweep))
                pivot=hip+(orientation @ lateral)-(rotated @ lateral)
                foot=free_stride(pose,side,pivot,rotated,flex,bend,fk)
                fk["thigh."+side]=(flex,-sweep,0.)
                feet.append(foot)
        return root,hip,0.,p,lean-p,-7.,MotionMode.RUN if k>=touch else MotionMode.VAULT,feet,fk,hands


class SlideAction(_ParkourAction):
    name="slide"
    # [2026-12-13T00:12:50+08:00] PARKOUR-04 estimate_duration_frames: reserve a body-length beyond the roof so recovery starts in clear air.
    def estimate_duration_frames(self,initial_state,config,environment=None):
        self.roof=bounds("Underpass")
        length=self.roof[1][1]-initial_state.position[1]
        return round(config.fps*(length/(.76*initial_state.horizontal_speed_mps)+.65))

    # [2026-12-13T00:12:50+08:00] PARKOUR-04 prepare: probe the ceiling from below and use a low ground ray instead of standing on the roof.
    def prepare(self,ctx,pose,state,forward,leg,reach):
        c=ctx.config
        n=self.estimate_duration_frames(state,c)
        env=ctx.environment
        origin=Vector(state.position)
        _,(a,b),(lo,hi)=self.roof
        front=point(env.query_spatial_surface((origin.x,origin.y,(hi+lo)/2),tuple(forward),max_distance=b-origin.y))
        back=point(env.mesh_adapter.ray_cast((origin.x,b+leg,(hi+lo)/2),tuple(-forward),distance=2*leg))
        probe=(origin.x,(front.y+back.y)/2,origin.z+clearance_height(pose))
        floor=env.query_ground_support_at(*probe)
        roof=point(env.mesh_adapter.ray_cast(probe,tuple(UP),distance=leg*3))
        gap=(roof-point(floor)).dot(Vector(floor.surface_normal_world))
        trunk=sum(pose.bone_rest_lengths[b] for b in ("pelvis","spine","neck","head"))
        low=min(leg*.32,gap*.23)
        recline=degrees(acos(min(1.,(gap-low-leg*.20)/trunk)))+6
        v=state.horizontal_speed_mps
        exit_speed=min(v*.56,2.)
        self.measurements=dict(entrance=tuple(front),exit=tuple(back),floor=tuple(point(floor)),normal=floor.surface_normal_world,
            clearance=gap,recline=recline,contact_model="kinematic slide without stationary foot locks")
        keys=[symmetric(.19,24,51,0,9),symmetric(.4,-24,44,0,16),
              symmetric(.70,-18,41,0,12),symmetric(.87,31,62,0,6),symmetric(1.,0,65,0,5)]
        return (origin,n,v,exit_speed,front,back,low,recline,trunk),keys

    # [2026-12-13T00:12:50+08:00] PARKOUR-04 intent: reuse braking displacement and preserve a moving slide under real clearance without false locks.
    def intent(self,ctx,setup,state,pose,forward,yaw,leg,clearance,t,i):
        origin,n,v,end,front,back,low,recline,trunk=setup
        fps=ctx.config.fps
        distance=evaluate_brake_root_kinematics(i+1,v-end,n-1,fps)[0]+end*(i+1)/fps
        travel=(end*n+(v-end)*(n-1)*.5)/fps
        correction=(back.y-origin.y+1.65*trunk)-travel
        distance+=correction*_smoothstep01(min(1.,(i+1)/(n-1)))
        root=origin+forward*distance
        ground=ctx.environment.query_ground_support_at(root.x,root.y,start_z=origin.z+clearance_height(pose))
        root.z=point(ground).z
        down=_smoothstep01(distance/(front.y-origin.y))
        up=_smoothstep01((root.y-back.y-.33*trunk)/(trunk*.9))
        slide=down*(1-up)
        h=leg*(1-slide)+low*slide
        hip=root+UP*h
        pitch=4.-(recline*.33+4.)*slide
        spine=11.-(recline*.67+11.)*slide
        orient=yaw @ Quaternion((1,0,0),radians(-pitch))
        feet,fk=[],{}
        for j,side in enumerate("LR"):
            flex=38+(85-.33*recline+(19 if j else 0)-38)*slide
            knee=74+((59 if j else 14)-74)*slide
            foot=free_stride(pose,side,hip,orient,flex,knee,fk)
            pos=Vector(foot.world_xyz)
            pos.z=max(pos.z,root.z+clearance)
            feet.append(replace(foot,world_xyz=tuple(pos)))
        return root,hip,0.,pitch,spine,slide*22-6,MotionMode.RUN if i==n-1 else MotionMode.SLIDE,feet,fk,{}



from .parkour_actions import ForwardRollAction


class ApproachRoll(ForwardRollAction):
    # [2026-12-13T00:14:12+08:00] PARKOUR-04 execute: retain the final slower run cadence after braking so the inherited roll sees matching swing phases.
    def execute(self,initial_state,context):
        cfg=context.config
        half=round(.35*cfg.fps)
        local=replace(cfg,run_cycle_frames=2*half,run_stance_frames=max(2,round(.53*half)),
                      run_step_length=initial_state.horizontal_speed_mps*half/cfg.fps)
        return super().execute(initial_state,replace(context,config=local))


