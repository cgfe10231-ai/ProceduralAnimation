"""PARKOUR-06: two support-led actions on the unchanged playground runtime."""
from dataclasses import dataclass, replace
from math import radians, degrees, asin, sin, pi
from mathutils import Matrix, Quaternion, Vector
from . import active_parkour as active, playground_actions as route, parkour_actions as old
from .framework import MotionMode, MotionRuntimeContext
from .contact_model import ContactType
from .parkour_actions import UP, free_stride, point
from .terrain_walk import _smoothstep01 as ease


@dataclass
class SupportContext(MotionRuntimeContext):
    action: object=None

    # [2026-12-13T17:18:32+08:00] PARKOUR-06 compose_planned_pose: express bank and spinal counter-bend independently so the loaded shoulder stays over the palm.
    def compose_planned_pose(self,p,*args,**kwargs):
        a=self.action
        if a.bank or a.side:
            p=replace(p,pelvis_rotation_deg=(p.pelvis_rotation_deg[0],0.,-a.bank),
                      spine_rotation_deg=(p.spine_rotation_deg[0],0.,-a.side))
        return super().compose_planned_pose(p,*args,**kwargs)


class Supported:
    # [2026-12-13T17:18:32+08:00] PARKOUR-06 execute: retain the shared Bridge and existing arm segment composer when adding lateral pelvic motion.
    def execute(self,initial_state,context):
        self.bank=self.side=0.
        self.phase='approach'
        self.local=None
        return old._ParkourAction.execute(self,initial_state,SupportContext(**vars(context),action=self))

    # [2026-12-13T17:18:32+08:00] PARKOUR-06 orientation: match the plan's anatomical roll axis when expressing swing targets in the moving pelvis frame.
    def orientation(self,yaw,pitch):
        return yaw@Quaternion((0,1,0),radians(self.bank))@Quaternion((1,0,0),radians(-pitch))

    # [2026-12-13T17:18:32+08:00] PARKOUR-06 sweep: move left and right feet independently with the measured sole envelope and existing free-stride reference.
    def sweep(self,pose,side,hip,orient,flex,bend,fk,front,back,top,ground):
        foot=free_stride(pose,side,hip,orient,flex,bend,fk)
        pos=Vector(foot.world_xyz)
        rot=orient@Quaternion((1,0,0),radians(flex-bend+fk['foot.'+side][0]))
        offsets=[rot@v for v in self.local['Foot_'+side]]
        ys=[pos.y+v.y for v in offsets]
        floor=top if max(ys)>front and min(ys)<back else ground
        pos.z=max(pos.z,floor-min(v.z for v in offsets)+pose.bone_rest_lengths['foot.'+side]*.09)
        return replace(foot,world_xyz=tuple(pos))


class SpeedVaultAction(Supported,active.Vault):
    # [2026-12-13T17:18:32+08:00] PARKOUR-06 estimate_duration_frames: keep incoming travel per sample through the vault instead of waiting at the hand plant.
    def estimate_duration_frames(self,initial_state,config,environment=None):
        self.box=route.bounds('Surface_VaultBox')
        _,(_,back),(base,top)=self.box
        return round((back-initial_state.position[1]+top-base)*config.fps/initial_state.horizontal_speed_mps)+1

    # [2026-12-13T17:18:32+08:00] PARKOUR-06 prepare: select a real far-side palm patch and use incoming momentum and arm span to time the supported traverse.
    def prepare(self,ctx,pose,state,forward,leg,reach):
        setup,_=route.SpeedVaultAction.prepare(self,ctx,pose,state,forward,leg,reach)
        origin,dy,n,top,land,_,load,_=setup
        self.local=active.parts_in_rest(ctx,pose)
        self.front=self.measurements['front'][1]
        self.back=self.measurements['back'][1]
        shoulder=Matrix(pose.bone_world_matrices['upper_arm.R']).translation
        patch=ctx.environment.query_ground_support_at(shoulder.x+.29*reach,self.back-pose.bone_rest_lengths['hand.R']*.71)
        top=point(patch)
        hand=route.palm(ctx.environment,'R',patch,forward,ContactType.UNILATERAL)
        self.start_h=pose.pelvis_position[2]
        self.plant=round((top.y-origin.y-.87*reach)/dy)
        self.release=self.plant+max(2,round(.78*reach/dy))
        self.measurements.update(support=tuple(top),surface=patch.surface_id,plant=self.plant,release=self.release,entry_speed=state.horizontal_speed_mps)
        first=(self.plant-1)/(n-1)
        last=(self.release-1)/(n-1)
        keys=[(.28*first,(-24,58,0,6),(34,62,0,-8)),
              (first,(70,45,0,44),(18,83,39,-34)),
              (last,(109,24,0,51),(-4,32,53,-49)),
              ((1+last)/2,(37,51,0,19),(-32,50,12,-18)),
              (1.,(-22,70,0,-5),(25,74,0,5))]
        return (origin,dy,n,top,land,hand,load,reach),keys

    # [2026-12-13T17:18:32+08:00] PARKOUR-06 intent: carry the center forward as the right shoulder takes load and the two trailing legs scissor over the top.
    def intent(self,ctx,setup,state,pose,forward,yaw,leg,clearance,t,i):
        origin,dy,n,top,land,hand,load,reach=setup
        k=i+1
        plant,release,touch=self.plant,self.release,n-1
        push=ease((k-1)/(plant-1))
        press=ease((k-plant)/(release-plant))
        out=ease((k-release)/(touch-release))
        recover=ease((k-release-.27*(touch-release))/(.73*(touch-release)))
        on=plant<=k<=release
        self.phase='plant_push' if on else 'takeoff' if k<plant else 'landing' if k>=touch else 'follow_through'
        root=origin+forward*((land.y-origin.y)*min(1.,k/touch)+max(0,k-touch)*dy)
        # Shoulder travels over a stationary support while the pelvis trails the root's travel direction.
        hip=root.copy()
        hip.y+=(top.y-.91*reach-(origin.y+(land.y-origin.y)*plant/touch))*push*(1-out)
        hip.y-=.14*reach*press*(1-out)
        bank=(64+6*load)*push+20*press
        bank*=1-recover
        self.bank=bank
        self.side=-min(32.,bank*.32)
        pitch=5+(14*push-12*press)*(1-recover)
        spine=10+(3*push-13*press)*(1-recover)
        hip.x-=reach*(.34*push+.08*press)*(1-recover)
        high=top.z+reach*(.43+.21*press)
        hip.z=self.start_h+(high-self.start_h)*push+(land.z+leg-high)*recover
        orient=self.orientation(yaw,pitch)
        feet,fk=[],{}
        planted='L' if k==1 else 'R' if k==touch else None
        if planted:
            support=active.landing_leg(ctx,pose,root,hip,orient,pitch,planted,clearance,leg,dy*ctx.config.fps,fk)
        for j,side in enumerate('LR'):
            if side==planted:
                feet.append(support)
                continue
            swing=ease((k-plant+1.8-2.0*j)/(release-plant+2.2))
            extend=ease((k-release-1.4+.55*j)/(touch-release-1.4+.55*j))
            flex=36*(1-push)+(pitch-8+(103-11*j)*swing)*push
            flex+=(24+16*j-flex)*extend
            bend=65+(9*j-29)*push-(17-6*j)*swing
            bend+=(84-26*j-bend)*extend
            feet.append(self.sweep(pose,side,hip,orient,flex,bend,fk,self.front,self.back,top.z,origin.z))
        hands={'R':hand} if on else {}
        return root,hip,0.,pitch,spine,-9.,MotionMode.RUN if k>=touch else MotionMode.VAULT,feet,fk,hands


class WallSupport(Supported,old.WallTraverseAction):
    # [2026-12-13T17:18:32+08:00] PARKOUR-06 estimate_duration_frames: retain original approach timing and allow distinct palm transfers and weight settlement.
    def estimate_duration_frames(self,initial_state,config,environment=None):
        self.entry=old.WallTraverseAction()
        self.prefix=self.entry.estimate_duration_frames(initial_state,config)-1
        self.pull=round(.45*self.prefix)
        self.transfer=round(2.15*config.fps)
        return self.pull+1+self.transfer

    # [2026-12-13T17:18:32+08:00] PARKOUR-06 prepare: query separate top patches and derive the seated hip pitch from real pelvis and thigh mesh depths.
    def prepare(self,ctx,pose,state,forward,leg,reach):
        setup,keys=self.entry.prepare(ctx,pose,state,forward,leg,reach)
        origin,edge,inward,depth,rise,grips,trunk,_,speed=setup
        self.local=active.parts_in_rest(ctx,pose)
        self.cap={}
        self.patches={}
        for side,sign in (('L',-1),('R',1)):
            width=abs(Matrix(pose.bone_world_matrices['upper_arm.'+side]).translation.x-origin.x)
            at=edge+inward*depth*(.76 if side=='R' else .62)+inward.cross(UP)*sign*(width+reach*(.20 if side=='R' else .08))
            hit=ctx.environment.mesh_adapter.ray_cast(tuple(at+UP*reach),tuple(-UP),distance=reach*2)
            self.cap[side]=route.palm(ctx.environment,side,hit,inward,ContactType.UNILATERAL)
            self.patches[side]=tuple(point(hit))
        seat=max(abs(v.y) for v in self.local['Pelvis'])
        self.pad=max(abs(v.y) for v in self.local['UpperLeg_L'])
        self.seat_pitch=-degrees(asin(min(.85,self.pad/seat)))
        self.depth=min(depth-seat,max(seat,depth-.56*pose.bone_rest_lengths['thigh.L']))
        self.measurements=dict(edge=tuple(edge),depth=depth,palms=self.patches,seat_depth=self.depth,
                               seat_pitch=self.seat_pitch,seat_offset=self.pad,seat_model='mesh contact only, no force')
        total=self.pull+self.transfer
        self.lift_start,self.lift_end=.36,.40
        tracks=[(phase*self.prefix/total,left,right) for phase,left,right in keys if phase<=.49]
        for u,left,right in [
            (.12,(24,70,43,0),(46,79,27,-8)),
            (.20,(49,91,24,8),(40,63,38,-8)),
            (.25,(41,74,37,9),(38,56,44,-8)),
            (self.lift_start,(45,43,48,8),(43,40,52,-9)),
            (self.lift_end,(64,72,25,19),(40,44,51,-13)),
            (.51,(85,54,0,34),(21,52,49,-35)),
            (.68,(97,39,0,46),(5,46,52,-51)),
            (.85,(36,64,0,19),(6,45,48,-31)),
            (.92,(28,65,12,9),(5,48,45,-28)),
            (1.,(22,43,6,8),(12,36,6,-8))]:
            tracks.append(((self.pull+u*self.transfer)/total,left,right))
        return setup,tracks

    # [2026-12-13T17:18:32+08:00] PARKOUR-06 intent: pull, exchange each grip independently, push on the cap, sweep the legs past the far face and unload only on the seat.
    def intent(self,ctx,setup,state,pose,forward,yaw,leg,clearance,t,i):
        origin,edge,inward,depth,rise,grips,trunk,reach,speed=setup
        if i<=self.pull:
            self.phase='pull' if i>=.25*self.prefix else 'approach'
            return self.entry.intent(ctx,setup,state,pose,forward,yaw,leg,clearance,i/self.prefix,i)
        s=i-self.pull
        u=s/self.transfer
        change=round(.11*self.transfer)
        other=change+round(.10*self.transfer)
        push=ease((u-.15)/.21)
        pull=ease(u/.18)
        lean=ease((u-self.lift_start)/.22)
        lifting=ease((u-self.lift_start)/(self.lift_end-self.lift_start))
        cross=ease((u-.56)/.20)
        sit=ease((u-.74)/.15)
        rest=ease((u-.9)/.1)
        self.phase=('pull_to_press' if s<=other else 'press' if lifting<.5 else
                    'leg_transfer' if u<.75 else 'seat_transfer' if u<=.9 else 'seated')
        hands={}
        if s<change: hands['R']=grips['R']
        elif s>change: hands['R']=self.cap['R']
        if s<other: hands['L']=grips['L']
        elif s>other and lifting<.5: hands['L']=self.cap['L']
        if u>.9:
            seat=min(active.geometry(ctx.armature_obj)['Pelvis'],key=lambda v:v.z)
            if 0<=(seat-edge).dot(inward)<=depth and abs(seat.z-edge.z)<.002:
                hands={}
        # Bank around the last bearing arm, then settle the rear face of the pelvis and both thighs together.
        self.bank=86*lean*(1-sit)
        self.side=-30*lean*(1-sit)-33*sit*(1-rest)
        pitch=17+12*pull+6*push-36*lean+(self.seat_pitch+1)*sit
        spine=29+3*pull-3*push-13*lean+(36-11*rest)*sit
        approach=-.823*reach+.18*reach*pull+.18*reach*push
        offset=approach*(1-cross)+self.depth*cross
        root=edge+inward*offset-UP*rise
        hip=root.copy()
        hip.x-=reach*(.45*lean-.31*sit)
        base=-.185*reach+.162*reach*pull+.164*reach*push
        h=base+(.66*reach-base)*lean
        hip.z=edge.z+h*(1-sit)+self.pad*sit
        orient=self.orientation(yaw,pitch)
        feet,fk=[],{}
        for j,side in enumerate('LR'):
            sweep=ease((u-.49-.055*j)/.21)
            tuck=ease((u-.08)/.29)
            initial=78 if j==0 else 42
            trail=initial+(pitch+4-initial)*tuck
            flex=trail+(pitch+101-5*j-trail)*sweep
            flex+=(pitch+90-flex)*sit
            knee=(111-25*j)*(1-lean)+(58+9*j)*lean
            knee+=(42+5*j-knee)*sweep
            knee+=(90+2*j-knee)*sit
            feet.append(self.sweep(pose,side,hip,orient,flex,knee,fk,edge.y,edge.y+depth,edge.z,origin.z))
        return root,hip,0.,pitch,spine,-min(20.,(pitch+spine)*.46),MotionMode.STOP if not hands else MotionMode.CLIMB,feet,fk,hands

