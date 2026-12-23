"""Whole Body Compensation (WBCP). Stateless planning references in the supplied body frame."""
from __future__ import annotations

from dataclasses import dataclass
from math import degrees, isclose, isfinite, pi, radians, sin, tanh
from typing import TYPE_CHECKING

from mathutils import Euler, Matrix, Quaternion, Vector

from .body_inertia import (WholeBodyInertiaState, compute_body_centroidal_momentum_matrix,
                           map_velocity_to_columns)
from .body_kinematics import (BodyMotionState, BodyPoseSnapshot, compute_body_geometric_jacobians,
                              linear_velocity, relative_angular_velocity)
from .contact_model import LIMB_TO_BONE_NAME, MultiContactState
from .joint_limits import JointModel, ROM_CANDIDATE_TOLERANCE_RAD

if TYPE_CHECKING:
    from .kinematic_bridge import KinematicPlannedPose


# [2026-12-23T15:19:12.9874492+08:00] WBCP-01 CompensationRequest binds intent and permissions to one caller-supplied observation without owning history.
@dataclass(frozen=True)
class CompensationRequest:
    source: BodyPoseSnapshot | BodyMotionState
    inertia: WholeBodyInertiaState
    contacts: MultiContactState | None
    joint_model: JointModel
    primary: frozenset[str]
    allowed: frozenset[str]
    phase: float  # normalized progress through the requested transfer interval
    strength: float = 1.
    shoulder_deg: float = 8.
    spine_deg: float = 7.
    pelvis_deg: float = 2.
    sink_m: float = .009
    balance_arm_deg: float = 11.
    support_flexion_deg: float = 4.


# [2026-12-23T15:19:12.9874492+08:00] WBCP-01 compensation_reference maps observed and requested motion to optional posture preferences without solving the body.
def compensation_reference(plan: KinematicPlannedPose, request: CompensationRequest) -> tuple[dict, dict]:
    """Return planning-field overrides and separate support advice. Never change a contact or actuator."""
    r = request
    if not isinstance(r, CompensationRequest):
        raise TypeError("Expected CompensationRequest")
    if not all(isfinite(x) and x >= 0 for x in (r.phase, r.strength, r.shoulder_deg, r.spine_deg,
            r.pelvis_deg, r.sink_m, r.balance_arm_deg, r.support_flexion_deg)) or r.phase > 1:
        raise ValueError("Invalid compensation phase or response scale")
    history = isinstance(r.source, BodyMotionState)
    pose = r.source.pose if history else r.source
    if not isinstance(pose, BodyPoseSnapshot) or pose.bone_world_matrices is None:
        raise TypeError("A joint-space observation is required")
    dt = plan.dt
    if dt is None or not isfinite(dt) or dt <= 0 or pose.frame is None:
        raise ValueError("Missing frame or interval")
    if plan.frame != pose.frame + int(history) or not isclose(
            plan.time_seconds, pose.time_sec + (dt if history else 0.), abs_tol=1e-9, rel_tol=0.):
        raise ValueError("Expected current initialization or preceding committed observation")
    if history and r.contacts is None:
        raise ValueError("Missing committed contact state")
    if r.contacts is not None and (r.contacts.frame != pose.frame or r.contacts.time_sec != pose.time_sec):
        raise ValueError("Contact source mismatch")
    if r.inertia.frame != pose.frame or r.inertia.time_sec != pose.time_sec:
        raise ValueError("Inertia source mismatch")
    if r.primary & r.allowed or not (r.primary | r.allowed) <= pose.bone_world_matrices.keys():
        raise ValueError("Unknown or overlapping primary and compensation bones")
    supports = {} if r.contacts is None else r.contacts.effective_contacts
    feet = [key for key in ("foot_L", "foot_R") if key in supports]
    report = dict(source_frame=pose.frame, initialized=not history, phase=r.phase, supports=list(supports),
                  rotation_delta_deg={}, support_advice={}, sink_m=0.)
    if not r.primary or not r.allowed or not r.strength or r.phase in (0., 1.):
        return {}, report

    columns, _, _, jc = compute_body_geometric_jacobians(pose)
    axes, _, angular = compute_body_centroidal_momentum_matrix(pose, r.inertia)
    if axes != columns:
        raise ValueError("Geometric and momentum columns differ")
    measured = None
    if history and r.source.velocity.measurement_interval_sec is not None:
        if r.source.velocity.time_sec != pose.time_sec or r.source.velocity.measurement_interval_sec[1] != pose.time_sec:
            raise ValueError("Velocity interval mismatch")
        measured = map_velocity_to_columns(columns, r.source.velocity)

    # FK offsets are compared in the local tangent frame used by the existing geometric maps.
    goals = dict(plan.fk_joint_rotations_deg, spine=plan.spine_rotation_deg, pelvis=plan.pelvis_rotation_deg)
    commanded = {}
    for bone in sorted(r.primary.intersection(goals)):
        desired = Euler(tuple(map(radians, goals[bone])), "XYZ").to_quaternion()
        commanded[bone] = relative_angular_velocity(Quaternion(pose.joint_quats[bone]), desired, dt, frame="local")
    tip = Vector((0., 0., 0.))
    for limb in ("foot_L", "foot_R", "hand_L", "hand_R"):
        bone = LIMB_TO_BONE_NAME[limb]
        target = getattr(plan, limb)
        if bone not in r.primary or target is None or target.is_locked or target.world_xyz is None:
            continue
        if limb.startswith("hand") and (not target.enabled or target.position_space != "WORLD"):
            continue
        actual = Matrix(pose.bone_world_matrices[bone]).translation
        tip += Vector(linear_velocity(actual, target.world_xyz, dt))

    # Project only primary columns. These are directional cues, never forces or joint torques.
    drift = Vector((0., 0., 0.))
    spin = Vector((0., 0., 0.))
    for i, (kind, bone, axis) in enumerate(columns):
        if kind != "JOINT_ROTATION" or bone not in r.primary:
            continue
        rate = measured[i] if measured is not None else 0.
        if bone in commanded:
            mix = .65 if measured is not None else 1.
            rate = mix*commanded[bone]["XYZ".index(axis)] + (1.-mix)*rate
        drift += Vector(jc[i])*rate
        spin += Vector(angular[i])*rate
    local = Quaternion(pose.root_orientation_quat).inverted()
    drift, spin, tip = local @ drift, local @ spin, local @ tip
    report.update(primary_com_cue=tuple(drift), primary_angular_cue=tuple(spin), endpoint_cue=tuple(tip),
                  measured_interval=measured is not None)
    if not all(isfinite(x) for v in (drift, spin, tip) for x in v):
        raise ValueError("Nonfinite compensation input")
    demand = tanh(drift.length/.09 + spin.length/2.5 + tip.length/1.8)
    if demand < 1e-5:
        return {}, report

    # Express support bias in the observed body frame. No support assumptions at sequence entry.
    bias = Vector((0., 0., 0.))
    if feet:
        center = sum((Vector(supports[key].world_position) for key in feet), Vector((0., 0., 0.))) / len(feet)
        bias = local @ (center - Vector(r.inertia.com_world))
    amplitude = r.strength * sin(pi*r.phase)**2 * demand
    lateral = tanh(drift.x/.075 + tip.x/2.3)
    fore = tanh(drift.y/.08 + tip.y/2. + spin.x/3.)
    yaw = tanh(spin.z/1.7 - .45*lateral)
    balance = tanh(bias.x/.13 - lateral + spin.y/3.)
    base = amplitude * (1. if len(feet) == 2 else .55 if feet else 0.)
    torso = amplitude * (1. if feet else .6)
    twist = torso * r.spine_deg * (-.80*yaw + .20*fore)
    lean = torso * r.spine_deg * (-.64*balance + .18*yaw)
    changes = {}
    fk = dict(plan.fk_joint_rotations_deg)
    offsets = report["rotation_delta_deg"]
    proposals = {"spine": (0., twist, lean),
                 "pelvis": (0., base*r.pelvis_deg*(.65*yaw + .35*balance), 0.)}
    for side, sign in (("L", -1.), ("R", 1.)):
        hand = getattr(plan, "hand_"+side)
        foot = "foot_"+side
        if foot in feet and getattr(plan, foot).is_locked and "shin."+side in r.allowed:
            report["support_advice"][foot] = dict(
                additional_flexion_deg=base*r.support_flexion_deg*(1.+.35*sign*balance),
                lateral_bias_m=bias.x, forward_bias_m=bias.y)
        if "hand_"+side in supports or (hand is not None and (hand.enabled or hand.is_locked or hand.contact_intent)):
            continue
        reach = tanh(fore + sign*(yaw + twist/12.))
        proposals["shoulder."+side] = (-torso*r.shoulder_deg*(.28+.18*sign*balance), 0.,
                                       torso*r.shoulder_deg*sign*reach)
        proposals["upper_arm."+side] = (torso*r.balance_arm_deg*(-.65*fore + sign*.55*yaw),
                                         0., torso*r.balance_arm_deg*.45*balance)
    for bone, delta in proposals.items():
        if bone not in r.allowed or not any(delta):
            continue
        prior = goals.get(bone, (0., 0., 0.))
        goal = tuple(a+b for a,b in zip(prior, delta))
        if bone != "pelvis":
            spec = r.joint_model.get_spec(bone)
            if spec is None:
                raise ValueError(f"Missing joint limits for {bone}")
            if spec.validate_euler_rad(*map(radians, goal), tolerance_deg=degrees(ROM_CANDIDATE_TOLERANCE_RAD)) is not None:
                report.setdefault("omitted_outside_rom", []).append(bone)
                continue
        offsets[bone] = delta
        if bone in ("pelvis", "spine"):
            changes[bone+"_rotation_deg"] = goal
        else:
            fk[bone] = goal
    if fk != plan.fk_joint_rotations_deg:
        changes["fk_joint_rotations_deg"] = fk
    if "pelvis" in r.allowed and base:
        x,y,z = plan.pelvis_location
        report["sink_m"] = base*r.sink_m*(.65+.35*abs(fore))
        changes["pelvis_location"] = (x, y-report["sink_m"], z)
    return changes, report
