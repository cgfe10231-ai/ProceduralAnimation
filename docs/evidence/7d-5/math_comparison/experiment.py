"""7D-5 isolated full-body math experiment. Run using Blender Python."""
import json, math, sys, traceback
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from contextlib import ExitStack
import bpy
import numpy as np
from mathutils import Euler, Matrix, Vector, Quaternion
from tests import verify_task7d5_continuous_coordination_scene as scene_test
from src.motion import kinematic_bridge as kb, whole_body_controller as wbc
from src.motion.body_kinematics import (compute_body_geometric_jacobians, compute_differential_velocity,
    relative_angular_velocity, relative_rotation_vector, create_zero_velocity_state)
from src.motion.body_inertia import compute_body_centroidal_momentum_matrix, compute_whole_body_inertia_from_snapshots
from src.rig.ik import IK_TARGET_NAMES

DT = 1 / 24
FRAMES = 1441
ZERO = (0.,0.,0.)
AX = "XYZ"
CONFIG = dict(frozen_head="4fa46d2014c03830839c6b6578f5f2d511784216",fps=24,dt=DT,
              duration_seconds=60,steps=1440,samples=FRAMES,mass=70,segments=15,bones=19,
              generalized_dimensions=63,friction=0.65,translation_pd=[16,6],rotation_pd=[25,8],
              momentum_correction=0.5,finite_difference_step=0.0005,maximum_iterations=8)
FIELD = {n:n+"_rotation_deg" for n in ("pelvis","spine","neck","head")}

def arr(v):
    return np.array(tuple(v),dtype=float)
def write(path,data):
    path.write_text(json.dumps(scene_test.json_value(data),allow_nan=False,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
def qstep(v):
    v = Vector(v)
    return Quaternion(v.normalized(),v.length) if v.length else Quaternion()
def transform(q,p):
    m=q.to_matrix().to_4x4()
    m.translation=p
    return m
def rows(m):
    return tuple(map(tuple,m))
def round_vec(v):
    return tuple(float(x) for x in v)
def unit(v,label):
    if v.length <= 1e-7:
        raise ValueError("Degenerate "+label)
    return v.normalized()

class Chart:
    """Finite 19-bone poses with both physical soles retracted onto fixed anchors."""
    def __init__(self, bridge, initial):
        self.bridge=bridge
        self.p=initial.body_motion_state.pose
        self.rest={k:Matrix(v) for k,v in self.p.bone_rest_parent_matrices.items()}
        self.parents=self.p.bone_parent_names
        self.w={k:Matrix(v) for k,v in self.p.bone_world_matrices.items()}
        self.q0=Quaternion(self.p.root_orientation_quat)
        self.arm_zero=self.w["root"] @ self.rest["root"].inverted()
        self.rest_absolute={}
        self.local={}
        for bone,parent in self.parents.items():
            self.rest_absolute[bone]=self.rest[bone] if parent is None else self.rest_absolute[parent] @ self.rest[bone]
            if parent is not None:
                self.local[bone]=self.rest[bone].inverted() @ self.w[parent].inverted() @ self.w[bone]
        self.dist=bridge.controller.mass_distribution
        self.model=bridge.inertia_model
        assert len(self.parents)==19 and len(self.dist.segments)==15 and self.dist.total_mass_kg==70
        self.length={b.name:b.length for b in bridge.armature_obj.pose.bones}
        self.contact={}
        self.coords=[]
        for bone,parent in self.parents.items():
            mode=self.p.joint_control_modes[bone]
            if parent is None or mode=="LEG_IK_RESERVED":
                continue
            if mode=="PELVIS_CANDIDATE":
                axes=AX
            elif mode in ("AXIAL_FK_CANDIDATE","ARM_FK_CANDIDATE"):
                axes=self.p.joint_allowed_dofs[bone]
            else:
                raise ValueError(f"Unmodeled reference ownership {bone}: {mode}")
            self.coords.extend((bone,AX.index(axis)) for axis in axes)
        for side in "LR":
            rec=initial.multi_contact.effective_contacts[f"foot_{side}"]
            up,hinge,foot=[self.w[f"{b}.{side}"] for b in ("thigh","shin","foot")]
            axis=unit(foot.translation-up.translation,"initial hip-ankle axis")
            radial=hinge.translation-up.translation
            bend=unit(radial-axis*radial.dot(axis),"initial knee plane")
            self.contact[side]=(Vector(rec.world_position),Vector(rec.body_local_anchor),
                                foot.to_quaternion(),axis,bend)
    def pose_rotation(self,pose,bone):
        w=pose.bone_world_matrices
        return (self.rest[bone].inverted() @ Matrix(w[self.parents[bone]]).inverted() @ Matrix(w[bone])).to_quaternion()
    def encode(self, pose, knee_azimuth=True):
        q=Quaternion(pose.root_orientation_quat)
        local=self.rest["pelvis"].inverted() @ Matrix(pose.bone_world_matrices["root"]).inverted() @ Matrix(pose.bone_world_matrices["pelvis"])
        vals=[*pose.root_position,*relative_rotation_vector(self.q0,q),*local.translation]
        vals.extend(self.pose_rotation(pose,bone).to_euler("XYZ")[axis] for bone,axis in self.coords)
        for side,(anchor,offset,footq,oldaxis,oldbend) in self.contact.items():
            up=Matrix(pose.bone_world_matrices[f"thigh.{side}"]).translation
            knee=Matrix(pose.bone_world_matrices[f"shin.{side}"]).translation
            axis=unit(anchor-footq@offset-up,"measured hip-ankle axis")
            base=oldaxis.rotation_difference(axis) @ oldbend
            radial=knee-up
            bend=unit(radial-axis*radial.dot(axis),"measured knee plane")
            vals.append(math.atan2(axis.dot(base.cross(bend)),base.dot(bend)) if knee_azimuth else 0.)
        return np.asarray(vals,dtype=float)
    def reference(self,planned):
        x=self.encode(self.p,knee_azimuth=False)
        x[:3]=planned.root_position
        x[3:6]=0.
        x[6:9]=planned.pelvis_location
        for i,(bone,axis) in enumerate(self.coords,9):
            angles=(getattr(planned,FIELD[bone]) if bone in FIELD else planned.fk_joint_rotations_deg.get(bone))
            if angles is not None:
                x[i]=math.radians(angles[axis])
        return self.decode(x,planned.frame,planned.time_seconds)
    def decode(self,x,frame,t):
        r=qstep(x[3:6])
        q=(self.q0@r).normalized()
        delta=Matrix.Translation(Vector(x[:3])) @ (q@self.q0.conjugated()).to_matrix().to_4x4() @ Matrix.Translation(-Vector(self.p.root_position))
        arm=delta@self.arm_zero
        w={"root":delta@self.w["root"]}
        local_angles={name:list(m.to_euler("XYZ")) for name,m in self.local.items()}
        for i,(bone,axis) in enumerate(self.coords,9):
            local_angles[bone][axis]=float(x[i])
        commands={}
        for bone,parent in self.parents.items():
            if parent is None:
                continue
            if bone.startswith("thigh."):
                side=bone[-1]
                shin,foot=f"shin.{side}",f"foot.{side}"
                c,offset,footq,oldaxis,oldbend=self.contact[side]
                ankle=c-footq@offset
                hip=(w[parent] @ self.rest[bone] @ self.local[bone]).translation
                d=ankle-hip
                length=d.length
                axis=unit(d,f"{side} hip-ankle")
                l1,l2=self.length[bone],self.length[shin]
                if not abs(l1-l2)<length<l1+l2:
                    raise ValueError(f"{side} ankle unreachable at distance {length:.9g}")
                tangent=oldaxis.rotation_difference(axis) @ oldbend
                bend=Quaternion(axis,float(x[-2 if side=="L" else -1])) @ tangent
                along=(l1*l1-l2*l2+length*length)/(2*length)
                knee=hip+axis*along+bend*math.sqrt(l1*l1-along*along)
                normal=unit((knee-hip).cross(ankle-knee),f"{side} bend plane")
                old_up,old_shin,old_foot=[self.w[n].translation for n in (bone,shin,foot)]
                old_normal=unit((old_shin-old_up).cross(old_foot-old_shin),f"{side} original plane")
                for name,position,segment in ((bone,hip,knee-hip),(shin,knee,ankle-knee)):
                    old_y=unit(self.w[name].to_3x3().col[1],name)
                    new_y=unit(segment,name)
                    basis_old=Matrix((old_normal,old_y,old_normal.cross(old_y))).transposed()
                    basis_new=Matrix((normal,new_y,normal.cross(new_y))).transposed()
                    w[name]=transform((basis_new@basis_old.transposed()@self.w[name].to_3x3()).to_quaternion(),position)
                w[foot]=transform(footq,ankle)
                rq=(self.rest_absolute[foot].to_quaternion().inverted() @ arm.to_quaternion().inverted() @ footq).normalized()
                commands[side]=(tuple(ankle),tuple(math.degrees(v) for v in rq.to_euler("XYZ")),tuple(knee))
            elif bone.startswith(("shin.","foot.")):
                continue
            else:
                loc=Vector(x[6:9]) if bone=="pelvis" else self.local[bone].translation
                w[bone]=w[parent] @ self.rest[bone] @ transform(Euler(local_angles[bone],"XYZ").to_quaternion(),loc)
        local={b:(self.rest[b].inverted() @ w[parent].inverted() @ w[b]).to_quaternion()
               for b,parent in self.parents.items() if parent is not None}
        validation=self.bridge.controller.joint_model.validate_rotations(
            {b:tuple(q.to_euler("XYZ")) for b,q in local.items() if b!="pelvis"},in_degrees=False)
        if not validation.is_valid:
            raise ValueError(f"Finite candidate ROM: {validation.violations!r}")
        pos={}
        orient={}
        for spec in self.dist.segments:
            pos[spec.segment_id]=tuple(w[spec.bone_name]@spec.get_local_com(actual_length=self.length[spec.bone_name]))
            orient[spec.segment_id]=tuple(w[spec.bone_name].to_quaternion())
        com=tuple(math.fsum(s.mass_ratio*pos[s.segment_id][k] for s in self.dist.segments) for k in range(3))
        effectors={f"{limb}_{side}":tuple(w[f"{limb}.{side}"].translation) for limb in ("hand","foot") for side in "LR"}
        pose=replace(self.p,frame=frame,time_sec=t,root_position=round_vec(x[:3]),root_orientation_quat=tuple(q),
                     root_orientation_euler_deg=tuple(math.degrees(v) for v in q.to_euler("XYZ")),
                     pelvis_position=tuple(w["pelvis"].translation),pelvis_orientation_quat=tuple(w["pelvis"].to_quaternion()),
                     bone_world_matrices={b:rows(m) for b,m in w.items()},com_world=com,segment_positions=pos,
                     segment_orientations=orient,joint_quats={b:tuple(q) for b,q in local.items()},
                     joint_rotations_rad={b:tuple(q.to_euler("XYZ")) for b,q in local.items()},end_effectors=effectors)
        return pose,commands,local
    def generalized(self,a,b):
        result=[*(arr(b.root_position)-arr(a.root_position)),
                *relative_angular_velocity(Quaternion(a.root_orientation_quat),Quaternion(b.root_orientation_quat),1.,frame="world")]
        def pelvis_local(p):
            return (self.rest["pelvis"].inverted() @ Matrix(p.bone_world_matrices["root"]).inverted()
                    @ Matrix(p.bone_world_matrices["pelvis"])).translation
        result.extend(pelvis_local(b)-pelvis_local(a))
        for name in self.parents:
            if name!="root":
                result.extend(relative_rotation_vector(self.pose_rotation(a,name),self.pose_rotation(b,name)))
        assert len(result)==63
        return np.array(result)

def friction_check(bridge,result):
    contacts=result.multi_contact.effective_contacts
    cfg=bridge.dynamics_config.solver_config
    checks={}
    for side in "LR":
        limb=f"foot_{side}"
        rec=contacts[limb]
        p=rec.world_position
        query=bridge.environment.query_ground_support_at(p[0],p[1])
        specs=[x for x in bridge._last_dynamics_source[2] if x.contact_id==rec.contact_id]
        vals=[query.friction_coeff,rec.friction_coeff_static,*(sp.friction_coeff for sp in specs)]
        checks[limb]={"query_success":query.success,"surface_id":query.surface_id,"values":vals}
        if not query.success or query.surface_id!=rec.surface_id or len(vals)!=3 or not all(math.isclose(v,.65,abs_tol=1e-12) for v in vals):
            raise ValueError(f"Friction provenance mismatch: {checks}")
    return checks

def force_metrics(telemetry,specs):
    if telemetry is None:
        return None
    items={}
    torque=np.zeros(3)
    for spec in specs:
        f=telemetry.actual_contact_forces.get(spec.contact_id)
        if f is None:
            continue
        fv,n=arr(f),arr(spec.surface_normal_world)
        fn=float(fv@n)
        ft=fv-fn*n
        torque+=np.cross(arr(spec.contact_point_world)-arr(telemetry.state_current.com_position_world),fv)
        items[spec.contact_id]=dict(position=spec.contact_point_world,normal=spec.surface_normal_world,
            force=f,normal_n=fn,tangent_n=round_vec(ft),tangent_norm_n=float(np.linalg.norm(ft)),
            unilateral_violation_n=max(0.,-fn),cone_residual_n=float(np.linalg.norm(ft))-spec.friction_coeff*fn,
            mu=spec.friction_coeff)
    return dict(contacts=items,force_derived_torque=round_vec(torque),actual_torque=telemetry.actual_net_torque_about_com_world,
                target_torque=telemetry.target_contact_wrench_torque_world,
                predicted_endpoint_h=telemetry.state_next.angular_momentum_about_com_world,
                predicted_com=telemetry.state_next.com_position_world,status=telemetry.step_status.value,
                torque_reconstruction_error=float(np.linalg.norm(torque-arr(telemetry.actual_net_torque_about_com_world))))

class Experiment:
    def __init__(self,group,out):
        self.group,self.out=group,out
        self.data=[]
        self.committed=[]
        self.original_step=kb.step_closed_loop_dynamics
        self.step=None
        self.specs=()
        self.chart=None
        self.h_phys=np.zeros(3)
        self.ref=self.prior_ref=None
        self.actual=self.prior_actual=None
        self.evaluations=[]
        self.pending={}
    def predict(self,**kw):
        if self.group=="B":
            vel=compute_differential_velocity(self.ref,self.prior_ref,DT)
            inertia=compute_whole_body_inertia_from_snapshots(self.ref,vel,self.chart.model)
            omega=np.linalg.solve(np.asarray(rows(inertia.inertia_tensor_body_com.to_matrix())),
                                  arr(inertia.angular_momentum_body_com))
            kw["reference"]=replace(kw["reference"],target_com_position_world=self.ref.com_world,
                target_com_velocity_world=vel.com_linear_velocity,target_orientation_quat_world=self.ref.root_orientation_quat,
                target_angular_velocity_world=round_vec(omega))
            self.row["pd_reference"]=dict(com_velocity=vel.com_linear_velocity, equivalent_world_omega=round_vec(omega),
                                         momentum=inertia.angular_momentum_body_com)
        self.specs=kw["contacts"]
        self.step=self.original_step(**kw)
        if self.group=="B" and self.step.state_advanced:
            fm=force_metrics(self.step,self.specs)
            tol=kw["config"].solver_config.constraint_tolerance
            if any(v["unilateral_violation_n"]>tol or v["cone_residual_n"]>tol for v in fm["contacts"].values()):
                raise ValueError("M01 actual force violated frozen contact tolerance")
            if fm["torque_reconstruction_error"]>1e-8:
                raise ValueError("M01 actual torque differs from physical contact wrench")
        return self.step
    def coordinate(self,planned,source_body,source_inertia,source_contacts,source_constraints,
                   motion_target,joint_model,mass_distribution,*,source_endpoint_state):
        chart=self.chart
        actual=source_body.pose
        dt=motion_target.dt
        c_goal=arr(motion_target.predicted_com_position_world)
        h_pred=(arr(source_endpoint_state.angular_momentum_about_com_world)
                +arr(motion_target.predicted_angular_momentum_about_com_world))/2
        error=arr(source_endpoint_state.angular_momentum_about_com_world)-self.h_phys
        h_goal=h_pred-CONFIG["momentum_correction"]*error
        self.row["momentum_targets"]=dict(H_phys=round_vec(self.h_phys),endpoint_error=round_vec(error),
                                       raw_mid=round_vec(h_pred),corrected_mid=round_vec(h_goal))
        dq_ref=chart.generalized(self.prior_ref,self.ref)
        q_error=chart.generalized(self.prior_ref,actual)
        measured_rate=(chart.generalized(self.prior_actual,actual)/dt
                       if self.prior_actual is not None and self.prior_actual is not actual else np.zeros(63))
        reference_rate=dq_ref/dt
        vel_error=measured_rate-reference_rate
        kp=np.full(63,25.)
        kd=np.full(63,8.)
        kp[[0,1,2,6,7,8]]=16.
        kd[[0,1,2,6,7,8]]=6.
        des=dq_ref-(kp*q_error+kd*vel_error)*dt**2
        self.row["state_feedback"]=dict(reference_increment=round_vec(dq_ref),position_rotation_error=round_vec(q_error),
                velocity_error=round_vec(vel_error),desired_increment=round_vec(des),
                com_position_error=round_vec(arr(actual.com_world)-arr(self.prior_ref.com_world)),
                com_velocity_error=round_vec(arr(source_body.velocity.com_linear_velocity)-
                                  (arr(self.ref.com_world)-arr(self.prior_ref.com_world))/dt))
        columns,jv,jw,jc=compute_body_geometric_jacobians(actual,mass_distribution)
        cm_cols,_,ah=compute_body_centroidal_momentum_matrix(actual,source_inertia,mass_distribution)
        if columns!=cm_cols or len(columns)!=63:
            raise ValueError("M02 generalized order mismatch")
        contact_rows=[]
        for side,(anchor,offset,_,_,_) in chart.contact.items():
            limb=f"foot_{side}"
            m=Matrix(actual.bone_world_matrices[f"foot.{side}"])
            lever=arr(m@offset)-arr(actual.segment_positions[limb])
            contact_rows.append((np.asarray(jv[limb])+np.cross(np.asarray(jw[limb]),lever)).T)
        B=np.vstack((*contact_rows,np.asarray(jc).T,np.asarray(ah).T/dt))
        N=np.eye(63)-np.linalg.pinv(B,rcond=1e-8)@B
        self.row["linear_constraints"]=dict(rank=int(np.linalg.matrix_rank(B,tol=1e-8)),null_space_error=float(np.linalg.norm(B@N)))
        def evaluate(x):
            p,commands,local=chart.decode(x,planned.frame,planned.time_seconds)
            v=compute_differential_velocity(p,actual,dt)
            inertia=compute_whole_body_inertia_from_snapshots(p,v,chart.model)
            contacts=np.concatenate([arr(Matrix(p.bone_world_matrices[f"foot.{side}"])@offset)-arr(anchor)
                            for side,(anchor,offset,*_) in chart.contact.items()])
            return p,commands,local,np.concatenate((contacts,arr(p.com_world)-c_goal,
                                        arr(inertia.angular_momentum_body_com)-h_goal))
        x=chart.encode(actual)
        h=CONFIG["finite_difference_step"]
        eps=np.eye(len(x))*h
        def differentiate(x,mode):
            result=[]
            for step in eps:
                plus=evaluate(x+step)
                minus=evaluate(x-step)
                if mode=="generalized":
                    result.append(chart.generalized(minus[0],plus[0])/(2*h))
                else:
                    result.append((plus[3]-minus[3])/(2*h))
            return np.column_stack(result)
        lift=differentiate(x,"generalized")
        primary=B@lift
        chart_null=np.eye(len(x))-np.linalg.pinv(primary,rcond=1e-6)@primary
        correction=chart_null@np.linalg.lstsq(lift@chart_null,N@des,rcond=1e-6)[0]
        # Accept posture motion only where the contact-retracted chart stays valid.
        for fraction in (1.,.5,.25,.125):
            try:
                evaluate(x+fraction*correction)
            except ValueError:
                continue
            x=x+fraction*correction
            break
        history=[]
        self.row["finite_iteration"]=history
        scale=np.array([1.]*9+[.01]*3)
        for iteration in range(CONFIG["maximum_iterations"]+1):
            pose,commands,local,res=evaluate(x)
            entry=dict(iteration=iteration,contact_residual=round_vec(res[:6]),com_residual=round_vec(res[6:9]),
                       momentum_residual=round_vec(res[9:]),rank=None,accepted_line_fraction=None)
            history.append(entry)
            # Same linear candidate resolution as the existing CoM/momentum projection.
            if np.linalg.norm(res[:6])<=1e-5 and np.linalg.norm(res[6:9])<=1e-6 and np.linalg.norm(res[9:])*dt<=1e-5:
                break
            if iteration==CONFIG["maximum_iterations"]:
                raise ValueError(f"M07 finite constraint iteration did not converge: {entry}")
            jac=differentiate(x,"residual")
            # Six contact rows are eliminated analytically by the leg retraction.
            A=jac[6:]*scale[6:,None]
            delta,_,rank,_=np.linalg.lstsq(A,-res[6:]*scale[6:],rcond=1e-6)
            entry["rank"]=int(rank)
            if rank<6:
                raise ValueError(f"M07 finite reduced constraint rank {rank}/6")
            previous_norm=np.linalg.norm(res*scale)
            for factor in (1.,.5,.25,.125,.0625):
                trial=x+factor*delta
                try:
                    trial_res=evaluate(trial)[3]
                except ValueError:
                    continue
                if np.linalg.norm(trial_res*scale)<previous_norm:
                    entry["accepted_line_fraction"]=factor
                    x=trial
                    break
            else:
                raise ValueError(f"M07 no ROM/reach-admissible finite residual descent: {entry}")
        cmd={}
        edits={}
        self.pending={}
        for side,(ankle,rot,knee) in commands.items():
            limb=f"foot_{side}"
            original=getattr(planned,limb)
            edits[limb]=replace(original,world_xyz=ankle,rotation_deg=rot,pole_hint_world_xyz=knee)
            self.pending[side]=(ankle,rot,knee)
            cmd[limb]=dict(mode="NATIVE_TWO_BONE_IK",endpoint_world_xyz=ankle,pole_world_xyz=knee,
                           rotation_deg=rot,weight=1.0,candidate_hinge_world_xyz=knee,candidate_endpoint_world_xyz=ankle,
                           candidate_joint_rotations_rad={f"{name}.{side}":pose.joint_rotations_rad[f"{name}.{side}"]
                                                         for name in ("thigh","shin","foot")})
        fk={name:tuple(math.degrees(v) for v in pose.joint_rotations_rad[name])
            for name,_ in chart.coords if chart.p.joint_control_modes[name]=="ARM_FK_CANDIDATE"}
        fields={field:tuple(math.degrees(v) for v in pose.joint_rotations_rad[name]) for name,field in FIELD.items()}
        effective=replace(planned,root_position=pose.root_position,root_orientation_quat_world=pose.root_orientation_quat,
                          pelvis_location=round_vec(x[6:9]),fk_joint_rotations_deg=fk,**fields,**edits)
        evidence=dict(ik_controller_targets=cmd,target_com_displacement=round_vec(c_goal-arr(actual.com_world)),
                      target_average_angular_momentum=round_vec(h_goal),candidate_rom_valid=True,
                      candidate_com_displacement=round_vec(arr(pose.com_world)-arr(actual.com_world)),
                      candidate_average_angular_momentum=round_vec(h_goal+res[9:]), finite_iterations=history,
                      source_frame=actual.frame,target_frame=planned.frame)
        self.row["finite_candidate"]=pose
        self.row["derived_controls"]=cmd
        return effective,evidence
    def dispatch(self,original,*args,**kwargs):
        # Called under the original WholeBodyController.execute_frame transaction.
        if not self.pending:
            return original(*args,**kwargs)
        for side,(ankle,rot,_) in self.pending.items():
            ctl=bpy.data.objects[IK_TARGET_NAMES[side]]
            if not ctl.get("is_locked") or ctl.parent is not None:
                raise ValueError("M08 requires an existing parentless persistent foot lock")
            ctl.location=ankle
            ctl.rotation_euler=Euler(tuple(math.radians(v) for v in rot),"XYZ")
            # These two fields describe actuator targets. The contact point and geometric
            # lock baselines remain the original immutable environmental anchor.
            ctl["locked_ankle_world_xyz"]=ankle
            ctl["target_rotation_deg"]=rot
        bpy.context.view_layer.update()
        def maintain(arm,side,**kw):
            if side not in self.pending:
                raise ValueError("M08 unexpected creation of a foot lock")
            return wbc.evaluate_foot_support(arm,side,pole_world_xyz=kw.get("pole_world_xyz"),
                                             use_legacy_prebend=False)
        with patch.object(wbc,"lock_foot_contact",side_effect=maintain):
            return original(*args,**kwargs)

def sample_record(exp,result,planned,previous):
    chart=exp.chart
    p=result.body_motion_state.pose
    v=(compute_differential_velocity(p,previous.body_motion_state.pose,DT)
       if previous else create_zero_velocity_state(p,DT))
    inert=compute_whole_body_inertia_from_snapshots(p,v,chart.model)
    ref=exp.ref
    ref_v=compute_differential_velocity(ref,exp.prior_ref,DT) if exp.prior_ref else create_zero_velocity_state(ref,DT)
    ref_inertia=compute_whole_body_inertia_from_snapshots(ref,ref_v,chart.model)
    if exp.step is None:
        exp.h_phys=arr(result.dynamics_feedback_state.angular_momentum_about_com_world)
    else:
        exp.h_phys+=arr(exp.step.actual_net_torque_about_com_world)*DT
    endpoint=arr(result.dynamics_feedback_state.angular_momentum_about_com_world)
    entry=dict(actual=p,reference=ref,actual_velocity=v,reference_velocity=ref_v,actual_inertia=inert,reference_inertia=ref_inertia,
               H_phys=round_vec(exp.h_phys),H_actual_endpoint=round_vec(endpoint),H_error=round_vec(endpoint-exp.h_phys),
               com_position_error=round_vec(arr(p.com_world)-arr(ref.com_world)),
               com_velocity_error=round_vec(arr(v.com_linear_velocity)-arr(ref_v.com_linear_velocity)),
               generalized_error=round_vec(chart.generalized(ref,p)),
               joint_errors={name:tuple(relative_rotation_vector(chart.pose_rotation(ref,name),chart.pose_rotation(p,name)))
                             for name in chart.parents if name!="root"},
               joint_velocity_errors={name:round_vec(arr(v.joint_angular_velocities.get(name,ZERO))
                                                    -arr(ref_v.joint_angular_velocities.get(name,ZERO)))
                                     for name in chart.parents if name!="root"},
               rom_violations=result.rom_violations,actual_end_effectors=result.wbc_result.end_effectors)
    _,ref_commands,_=chart.reference(planned)
    foot={}
    for side,(anchor,offset,*_) in chart.contact.items():
        limb=f"foot_{side}"
        actual=Matrix(p.bone_world_matrices[f"foot.{side}"])
        knee=Matrix(p.bone_world_matrices[f"shin.{side}"]).translation
        command=(result.articulated_coordination or {}).get("ik_controller_targets",{}).get(limb)
        target=(command["endpoint_world_xyz"] if command else getattr(planned,limb).world_xyz)
        ankle=Vector(p.end_effectors[limb])
        thigh=Matrix(p.bone_world_matrices[f"thigh.{side}"]).translation
        foot[side]=dict(contact_error=tuple(actual@offset-anchor),actual_knee=tuple(knee),actual_ankle=tuple(ankle),
                        commanded_ankle=target,ankle_error=tuple(ankle-Vector(target)),
                        reference_knee=ref_commands[side][2],hip_to_commanded_ankle_m=(thigh-Vector(target)).length,
                        knee_error=tuple(knee-Vector(command["candidate_hinge_world_xyz"])) if command else None)
    entry["feet"]=foot
    if exp.step is not None:
        prediction=(arr(exp.step.state_current.angular_momentum_about_com_world)+arr(exp.step.state_next.angular_momentum_about_com_world))*.5
        corrected=arr((result.articulated_coordination or {}).get("target_average_angular_momentum",prediction))
        entry.update(raw_prediction_mid_h=round_vec(prediction),corrected_mid_h=round_vec(corrected),
                     actual_interval_residual=round_vec(arr(inert.angular_momentum_body_com)-corrected))
    return entry

def main(group,out):
    exp=Experiment(group,out)
    exit_status=1
    failure=None
    frame=None
    bridge=None
    partial_measurement=None
    record=out/"frames.jsonl"
    try:
        assert bpy.app.version_string=="5.1.1" and bpy.app.build_hash==b"b70da489d7f4"
        assert scene_test._sha256_file(scene_test.PLAYGROUND_BLEND)==scene_test.SOURCE_SHA
        rig=scene_test._prepare_controlled_playground_scene()
        arm,root=rig["armature"],rig["root"]
        bpy.data.objects["Surface_FlatGround"]["friction_coeff"]=.65
        root.location=(0.,-8.,0.)
        bpy.context.view_layer.update()
        rig["query"].mesh_adapter.refresh(force=True)
        scene_test._clear_existing_animation_data(arm)
        bridge=kb.KinematicBridgeExecutor(armature_obj=arm,root_obj=root,environment=rig["query"],default_fps=24,
            dynamics_config=scene_test.ClosedLoopControllerConfig(),enable_articulated_coordination=True,
            enable_environment_friction=True)
        scene=bpy.context.scene
        scene.render.fps=24
        scene.render.fps_base=1.
        scene.frame_start,scene.frame_end=1,FRAMES
        obs={name:{} for name in ("WBC","prediction","coordination")}
        previous=None
        anchors={}
        original_sample=bridge.kinematics_tracker.sample_and_update
        def observe_sample(*args,**kwargs):
            measured=original_sample(*args,**kwargs)
            exp.row["evaluated_sample_before_commit"]=measured
            return measured
        original_dispatch=bridge.controller._execute_frame_dispatch
        with ExitStack() as stack:
            stack.enter_context(patch.object(bridge.kinematics_tracker,"sample_and_update",side_effect=observe_sample))
            for parent,name,label,callback in (
                (bridge.controller,"execute_frame","WBC",bridge.controller.execute_frame),
                (kb,"step_closed_loop_dynamics","prediction",exp.predict),
                (kb,"coordinate_articulated_planned_pose","coordination",
                 exp.coordinate if group=="B" else kb.coordinate_articulated_planned_pose),
            ):
                stack.enter_context(patch.object(parent,name,side_effect=scene_test.observe_call(label,callback,obs)))
            if group=="B":
                stack.enter_context(patch.object(bridge.controller,"_execute_frame_dispatch",
                                    side_effect=lambda *a,**kw:exp.dispatch(original_dispatch,*a,**kw)))
            for frame in range(1,FRAMES+1):
                for values in obs.values():
                    values.clear()
                    values["count"]=0
                exp.step=None
                exp.pending={}
                planned=scene_test.planned_frame(frame)
                exp.row=dict(frame=frame,time_seconds=planned.time_seconds,planned=planned,committed=False)
                partial_measurement=exp.row
                if exp.chart is not None:
                    exp.prior_ref=exp.ref
                    exp.ref=exp.chart.reference(planned)[0]
                    exp.row["reference_pose"]=exp.ref
                result=bridge.execute_frame(planned,keyframe=True)
                if bridge._last_frame==frame:
                    exp.row["committed"]=True
                    exp.committed.append(frame)
                exp.row.update(actual_pose=result.body_motion_state.pose, actual_kinematics=result.body_motion_state.velocity,
                               actual_inertia=result.inertia_state, coordination=result.articulated_coordination)
                if frame==1:
                    exp.row["friction_admission"]=friction_check(bridge,result)
                    exp.chart=Chart(bridge,result)
                    exp.ref=exp.chart.reference(planned)[0]
                    exp.actual=result.body_motion_state.pose
                exp.row["calls"]=scene_test.validate_progress(bridge,result,planned,previous,obs)
                exp.row["contacts"]=scene_test.record_contacts(arm,result,anchors)
                exp.row["endpoint_errors"]=scene_test.validate_tracking(result)
                exp.row["physical"]=force_metrics(exp.step,exp.specs)
                exp.row["measurements"]=sample_record(exp,result,planned,previous)
                exp.prior_actual,exp.actual=exp.actual,result.body_motion_state.pose
                previous=result
                with record.open("a",encoding="utf8") as f:
                    f.write(json.dumps(scene_test.json_value(exp.row),allow_nan=False,ensure_ascii=False)+"\n")
                partial_measurement=None
                if frame==1 or frame%240==1:
                    print(f"{group} committed frame {frame}/{FRAMES}",flush=True)
        exit_status=0
    except Exception as exc:
        failure=dict(frame=frame,exception_type=type(exc).__name__,reason=str(exc),traceback=traceback.format_exc())
        print(failure["traceback"],file=sys.stderr,flush=True)
        if partial_measurement is not None:
            partial_measurement.update(failure=failure,physical=force_metrics(exp.step,exp.specs),
                                       attempted_calls={name:data["count"] for name,data in obs.items()})
            if exp.step is not None:
                partial_measurement["prediction"]=exp.step.to_dict()
            with record.open("a",encoding="utf8") as f:
                f.write(json.dumps(scene_test.json_value(partial_measurement),allow_nan=False,ensure_ascii=False)+"\n")
    finally:
        write(out/"run_results.json",dict(group=group,configured_frames=FRAMES,attempted_frame=frame,
            committed_frames=exp.committed,last_committed_frame=bridge._last_frame if bridge else None,
            first_failure=failure,completed_duration=exit_status==0,
            mathematical_acceptance="PENDING_INDEPENDENT_REVIEW",
            source_asset_sha256=scene_test._sha256_file(scene_test.PLAYGROUND_BLEND)))
    if exit_status:
        raise SystemExit(exit_status)

if __name__=="__main__":
    args=sys.argv[sys.argv.index("--")+1:]
    main(args[0],Path(args[1]))
