"""Minimal Compatibility Bridge Layer (Task 6G-C-R3B-1).

Physics-constraint-assisted procedural animation: unifies historical MotionAction
kinematic generation with the WholeBodyController pose coordinator and the single-frame
6-phase execution protocol.

Architectural Principles Enforced:
1. MotionAction generates kinematic targets and contact intent (Phase 1).
2. Contact coordination layer preserves established stance foot anchors in world space
   via `foot_contact.py` (Phase 2).
3. WholeBodyController holds exclusive write ownership of Blender Armature pose bones
   and IK controller Empty objects, dispatching FK and IK solvers (Phase 3).
4. Truthful validation: JointModel ROM checking and reachability evaluation. If ROM
   clamping creates end-effector reach conflicts, failure is truthfully reported (Phase 4).
5. Read-only physics telemetry: CoM, kinematics, inertia, and contact model are evaluated
   post-pose and never act as unverified direct force actuators (Phase 5).
6. State commit: packaged into an immutable `MotionState` snapshot (Phase 6).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import math
from numbers import Real
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import bpy
from mathutils import Euler, Matrix, Quaternion, Vector

from src.config import PipelineConfig
from src.motion.body_inertia import (
    DEFAULT_15_SEGMENT_INERTIA_MODEL,
    BodyInertiaModel,
    InertiaTensor,
    WholeBodyInertiaState,
    compute_body_centroidal_momentum_matrix,
    compute_whole_body_inertia_from_snapshots,
    enrich_motion_state_with_inertia,
)
from src.motion.body_kinematics import (
    BodyKinematicsTracker,
    BodyMotionState,
    BodyPoseSnapshot,
    BodyVelocityState,
    compute_body_geometric_jacobians,
    compute_differential_velocity,
    create_zero_velocity_state,
    enrich_motion_state_with_kinematics,
    relative_angular_velocity,
)
from src.motion.closed_loop_dynamics import (
    ClosedLoopControllerConfig,
    ClosedLoopFrameTelemetry,
    ClosedLoopStepStatus,
    DesiredMotionReference,
    step_closed_loop_dynamics,
)
from src.motion.contact_force_solver import ContactConstraintSpec, ContactSolverStatus
from src.motion.contact_model import (
    ContactLifecycle,
    ContactRecord,
    ContactType,
    DEFAULT_LIMB_LOCAL_ANCHORS,
    EnvironmentalSurface,
    GeometricConstraintResult,
    LIMB_TO_BONE_NAME,
    MultiContactState,
    enrich_motion_state_with_contacts,
    evaluate_limb_contacts_from_armature,
)
from src.motion.forward_dynamics import (
    ForwardDynamicsState,
    InertiaTensor3x3,
    mat3_multiply_vec,
    mat3_transpose,
    quat_to_rot_matrix,
)
from src.motion.framework import (
    EnvironmentQuery,
    MotionMode,
    MotionState,
    WORLD_FORWARD_AXIS,
    WORLD_RIGHT_AXIS,
    WORLD_UP_AXIS,
    _prepare_scene_time_transition,
    forward_unit_vector_from_yaw,
)
from src.motion.joint_limits import (
    ROM_CANDIDATE_TOLERANCE_RAD,
    JointModel,
    compute_two_bone_reach_bounds,
    normalize_angle_rad,
)
from src.motion.rigid_link import BodyMassDistribution
from src.motion.whole_body_controller import (
    EndEffectorTarget,
    UnmetConstraint,
    WholeBodyControlResult,
    WholeBodyControlTargets,
    WholeBodyController,
)
from src.rig.arm_ik import (
    ARM_IK_CONSTRAINT_NAMES,
    ARM_IK_TARGET_NAMES,
    ARM_POLE_TARGET_NAMES,
    HAND_ROT_CONSTRAINT_NAMES,
)
from src.rig.foot_contact import (
    evaluate_foot_support,
    get_foot_support_state,
    lock_foot_contact,
    unlock_foot_contact,
)
from src.rig.ik import (
    ANKLE_REST_Z,
    IK_TARGET_NAMES,
    POLE_TARGET_NAMES,
)
from src.rig.pose import _resolve_rig_root


# =============================================================================
# 1. Planned Motion Intermediate Representation
# =============================================================================

@dataclass
class PlannedFootTarget:
    """Kinematic target for a single foot at a discrete time step."""
    world_xyz: Tuple[float, float, float]
    is_locked: bool = False
    # Authored input: world-oriented XYZ Euler offset from the neutral assembled foot frame.
    # Coordinated output: absolute world XYZ Euler orientation of the candidate foot bone.
    rotation_deg: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    clamp_reach: bool = True
    clamp_ground: bool = True

    # Contact semantics: distinct from IK target positioning
    contact_intent: bool = True  # In locomotion actions, foot targets a surface (ground)
    surface_id: str = "ground"
    contact_type: ContactType = ContactType.UNILATERAL
    normal_world: Tuple[float, float, float] = (0.0, 0.0, 1.0)
    # [INTRODUCED 2026-11-29T22:04:51+08:00]
    # TASK: 7D-5 FIX-2
    # FUNCTION: PlannedFootTarget
    # PURPOSE: Append an optional world KneePole target.
    # REASON: Retain compatibility with positional construction.
    pole_hint_world_xyz: Optional[Tuple[float, float, float]] = None
    # [INTRODUCED 2026-11-30T16:22:37+08:00]
    # TASK: 7D-5
    # FUNCTION: PlannedFootTarget
    # PURPOSE: Carry the environment-owned physical support point.
    # REASON: Keep it independent of native IK actuator commands.
    contact_anchor_world_xyz: Optional[Tuple[float, float, float]] = None
    # An authored placement reference is only queried on contact entry.
    contact_anchor_reference_world_xyz: Optional[Tuple[float, float, float]] = None


@dataclass
class PlannedHandTarget:
    """Hand motion intent and native execution request for one frame."""
    # [INTRODUCED 2026-12-02T15:04:40+08:00]
    # TASK: 全身统一架构收敛 / 第二项收尾
    # FUNCTION: PlannedHandTarget
    # PURPOSE: Allow an explicit request with no endpoint position.
    # REASON: Any finite coordinate, including the world origin, remains genuine position intent.
    world_xyz: Optional[Tuple[float, float, float]]
    rotation_deg: Optional[Tuple[float, float, float]] = None
    # [INTRODUCED 2026-12-02T14:50:51+08:00]
    # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
    # FUNCTION: PlannedHandTarget
    # PURPOSE: Treat the legacy flags as an actuator request and retain spatial intent separately.
    # REASON: An FK request can carry the same world target and contact constraints as an IK request.
    enabled: bool = False
    weight: float = 1.0

    # Explicit contact intent and locking fields (decoupling IK from contact)
    contact_intent: bool = False  # True only if action specifically intends surface contact
    is_locked: bool = False       # True if hand contact is established & locked in world space
    surface_id: Optional[str] = None  # Targeted surface ID (e.g. "vault_box", "bar", "wall")
    contact_type: ContactType = ContactType.FREE  # UNILATERAL, GRASP, or FREE
    normal_world: Tuple[float, float, float] = (0.0, 0.0, 1.0)
    # [2026-11-20T14:51:00+08:00] NODE: 10-c-child2 | FIELDS: pole_hint_world_xyz, clamp_reach | PURPOSE: Expose existing hand target Pole Hint and Reach Clamp capabilities while preserving legacy construction semantics.
    pole_hint_world_xyz: Optional[Tuple[float, float, float]] = None
    clamp_reach: bool = True  # Legacy hand option with no execution-time projection.
    position_space: str = "WORLD"


@dataclass
class KinematicPlannedPose:
    """Lossless container of kinematic targets generated by a MotionAction."""
    frame: int
    time_seconds: float
    root_position: Tuple[float, float, float]
    root_yaw_deg: float = 0.0
    speed_mps: float = 0.0
    accel_mps2: float = 0.0
    motion_mode: MotionMode = MotionMode.WALK
    dt: Optional[float] = None  # Optional explicit frame duration in seconds

    # Floating base & axial FK posture
    pelvis_location: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    pelvis_rotation_deg: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    spine_rotation_deg: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    neck_rotation_deg: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    head_rotation_deg: Tuple[float, float, float] = (0.0, 0.0, 0.0)

    # Foot kinematics
    foot_L: PlannedFootTarget = field(default_factory=lambda: PlannedFootTarget((0.0, 0.0, ANKLE_REST_Z)))
    foot_R: PlannedFootTarget = field(default_factory=lambda: PlannedFootTarget((0.0, 0.0, ANKLE_REST_Z)))

    # Hand spatial intent and optional native actuator requests.
    hand_L: Optional[PlannedHandTarget] = None
    hand_R: Optional[PlannedHandTarget] = None

    # Generic FK joint rotations (e.g. arm swinging in walk/run: upper_arm, forearm, hand)
    fk_joint_rotations_deg: Dict[str, Tuple[float, float, float]] = field(default_factory=dict)

    # Step metadata for analysis
    active_step_index: int = -1
    gait_phase: float = 0.0
    is_flight: bool = False
    root_orientation_quat_world: Optional[Tuple[float, float, float, float]] = None


# =============================================================================
# 2. Target Conversion & Ownership Mapping
# =============================================================================

def convert_planned_pose_to_wbc_targets(
    planned: KinematicPlannedPose,
    *,
    coordination_evidence: Optional[Mapping[str, Any]] = None,
) -> WholeBodyControlTargets:
    """Convert a `KinematicPlannedPose` into standardized `WholeBodyControlTargets`.

    Coordinated production passes resolved positions, rotations and actuator
    commands here. Native IK seeds come from that same candidate snapshot.
    """
    targets = WholeBodyControlTargets()

    # [INTRODUCED 2026-11-28T21:33:34+08:00]
    # TASK: 7C-4
    # FUNCTION: convert_planned_pose_to_wbc_targets.root_orientation
    # PURPOSE: Forward complete world rotation or legacy Yaw through the existing target contract.
    # REASON: Make the full orientation the sole pose command when provided.
    for hand in (planned.hand_L, planned.hand_R):
        if hand is not None and hand.position_space not in ("WORLD", "ROOT_LOCAL"):
            raise ValueError(f"Invalid hand target position_space: {hand.position_space!r}")

    # Floating base
    targets.root_position = planned.root_position
    if planned.root_orientation_quat_world is None:
        targets.root_yaw_deg = planned.root_yaw_deg
    else:
        from src.motion.framework import validate_root_orientation_quat_world

        targets.root_orientation_quat_world = validate_root_orientation_quat_world(planned.root_orientation_quat_world)
    targets.pelvis_location = planned.pelvis_location
    targets.pelvis_rotation_deg = planned.pelvis_rotation_deg

    # Trunk FK
    targets.spine_rotation_deg = planned.spine_rotation_deg
    targets.neck_rotation_deg = planned.neck_rotation_deg
    targets.head_rotation_deg = planned.head_rotation_deg

    # Forward generic FK rotations (arms, shoulders, etc.)
    targets.fk_joint_rotations_deg = dict(planned.fk_joint_rotations_deg)

    # [INTRODUCED 2026-11-29T22:04:51+08:00]
    # TASK: 7D-5 FIX-2
    # FUNCTION: convert_planned_pose_to_wbc_targets
    # PURPOSE: Pass both optional KneePole targets through EndEffectorTarget.
    # REASON: Use the existing WBC end-effector contract.
    # Feet
    targets.foot_L = EndEffectorTarget(
        effector_id="foot_L",
        target_world_xyz=planned.foot_L.world_xyz,
        contact_anchor_world_xyz=planned.foot_L.contact_anchor_world_xyz if planned.foot_L.is_locked else None,
        target_rotation_deg=planned.foot_L.rotation_deg,
        is_locked=planned.foot_L.is_locked,
        enabled=True,
        weight=1.0,
        clamp_reach=planned.foot_L.clamp_reach,
        clamp_ground=planned.foot_L.clamp_ground,
        pole_hint_world_xyz=planned.foot_L.pole_hint_world_xyz,
    )
    targets.foot_R = EndEffectorTarget(
        effector_id="foot_R",
        target_world_xyz=planned.foot_R.world_xyz,
        contact_anchor_world_xyz=planned.foot_R.contact_anchor_world_xyz if planned.foot_R.is_locked else None,
        target_rotation_deg=planned.foot_R.rotation_deg,
        is_locked=planned.foot_R.is_locked,
        enabled=True,
        weight=1.0,
        clamp_reach=planned.foot_R.clamp_reach,
        clamp_ground=planned.foot_R.clamp_ground,
        pole_hint_world_xyz=planned.foot_R.pole_hint_world_xyz,
    )

    # Each path supplies world-space commands by the time it reaches WBC.
    for side, hand in (("L", planned.hand_L), ("R", planned.hand_R)):
        # [INTRODUCED 2026-12-02T15:04:40+08:00]
        # TASK: 全身统一架构收敛 / 第二项收尾
        # FUNCTION: convert_planned_pose_to_wbc_targets
        # PURPOSE: Validate position before emitting an active native hand command.
        # REASON: A request with no positional intent must not pass an absent vector to WBC.
        if hand is not None and hand.enabled and (hand.world_xyz is not None or hand.weight != 0.0):
            if hand.world_xyz is None:
                raise ValueError(f"ARTICULATED_INFEASIBLE: hand_{side} active IK requires a position target")
            targets.set_hand(
                side,
                hand.world_xyz,
                rotation_deg=hand.rotation_deg,
                pole_hint_xyz=hand.pole_hint_world_xyz,
                weight=hand.weight,
                clamp_reach=hand.clamp_reach,
            )
        else:
            targets.set_hand(side, (0.0, 0.0, 0.0), enabled=False, weight=0.0)

    # [INTRODUCED 2026-12-02T14:47:49+08:00]
    # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
    # FUNCTION: convert_planned_pose_to_wbc_targets
    # PURPOSE: Convert the final candidate's native chain rotations to IK seeds.
    # REASON: The same conversion owns direct rotations, endpoints, and dependent actuator inputs.
    if coordination_evidence is not None:
        candidate = coordination_evidence["candidate_pose"]
        leg_seeds = {}
        arm_seeds = {}
        for limb in coordination_evidence["ik_controller_targets"]:
            endpoint = LIMB_TO_BONE_NAME[limb]
            hinge = candidate.bone_parent_names[endpoint]
            upper = candidate.bone_parent_names[hinge]
            seeds = leg_seeds if limb.startswith("foot") else arm_seeds
            for bone in (upper, hinge):
                seeds[bone] = tuple(math.degrees(value) for value in candidate.joint_rotations_rad[bone])
        targets.leg_ik_seed_rotations_deg = leg_seeds
        targets.arm_ik_seed_rotations_deg = arm_seeds or None

    return targets


# [INTRODUCED 2026-11-28T17:47:36+08:00]
# TASK: TASK 7C-1
# FUNCTION: convert_body_motion_to_dynamics_state
# PURPOSE: Convert a matched evaluated pose, velocity and inertia snapshot into an instantaneous equivalent rigid-body state.
# REASON: Give forward dynamics a validated initial state and express the world inertia tensor in the body's frame.
def convert_body_motion_to_dynamics_state(
    body_motion: BodyMotionState,
    inertia: WholeBodyInertiaState,
) -> ForwardDynamicsState:
    """Convert same-frame whole-body telemetry without updating either pipeline."""
    if not isinstance(body_motion, BodyMotionState):
        raise TypeError("body_motion must be a BodyMotionState")
    if not isinstance(inertia, WholeBodyInertiaState):
        raise TypeError("inertia must be a WholeBodyInertiaState")
    pose, velocity = body_motion.pose, body_motion.velocity
    tensor = inertia.inertia_tensor_body_com
    if not isinstance(pose, BodyPoseSnapshot):
        raise TypeError("body_motion.pose must be a BodyPoseSnapshot")
    if not isinstance(velocity, BodyVelocityState):
        raise TypeError("body_motion.velocity must be a BodyVelocityState")
    if not isinstance(tensor, InertiaTensor):
        raise TypeError("inertia.inertia_tensor_body_com must be an InertiaTensor")

    if pose.frame is None or inertia.frame is None:
        raise ValueError("pose.frame and inertia.frame are required")
    for name, value in (("pose.frame", pose.frame), ("inertia.frame", inertia.frame)):
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"{name} must be a non-boolean integer")
    if pose.frame != inertia.frame:
        raise ValueError("pose.frame and inertia.frame must match")

    for name, value, expected in (
        ("reference_frame", inertia.reference_frame, "WORLD_Z_UP"),
        ("reference_point", inertia.reference_point, "WHOLE_BODY_COM"),
    ):
        if not isinstance(value, str):
            raise TypeError(f"inertia.{name} must be a string")
        if value != expected:
            raise ValueError(f"inertia.{name} must be {expected}")

    segment_maps = (
        ("pose.segment_positions", pose.segment_positions),
        ("pose.segment_orientations", pose.segment_orientations),
        ("velocity.segment_linear_velocities", velocity.segment_linear_velocities),
        ("velocity.segment_angular_velocities", velocity.segment_angular_velocities),
        ("inertia.segments", inertia.segments),
    )
    for name, segments in segment_maps:
        if not isinstance(segments, Mapping):
            raise TypeError(f"{name} must be a mapping of segment IDs")
    segment_ids = set(inertia.segments)
    if not segment_ids or any(set(segments) != segment_ids for _, segments in segment_maps):
        raise ValueError("Pose, velocity and inertia segment IDs must match and be non-empty")

    masses = [
        (f"inertia.segments[{key!r}].mass_kg", getattr(segment, "mass_kg", None))
        for key, segment in inertia.segments.items()
    ]
    scalars = [
        ("pose.time_sec", pose.time_sec),
        ("velocity.time_sec", velocity.time_sec),
        ("inertia.time_sec", inertia.time_sec),
        ("velocity.dt", velocity.dt),
        ("inertia.total_mass_kg", inertia.total_mass_kg),
        *masses,
    ]
    scalars.extend(
        (f"inertia_tensor_body_com.{name}", getattr(tensor, name))
        for name in ("ixx", "iyy", "izz", "ixy", "ixz", "iyz")
    )

    coordinates = {}
    for name, values, length in (
        ("pose.com_world", pose.com_world, 3),
        ("inertia.com_world", inertia.com_world, 3),
        ("velocity.com_linear_velocity", velocity.com_linear_velocity, 3),
        ("inertia.com_linear_velocity", inertia.com_linear_velocity, 3),
        ("inertia.angular_momentum_body_com", inertia.angular_momentum_body_com, 3),
        ("pose.root_orientation_quat", pose.root_orientation_quat, 4),
    ):
        if not isinstance(values, Sequence) or isinstance(values, (str, bytes, bytearray)):
            raise TypeError(f"{name} must be a numeric sequence")
        if len(values) != length:
            raise ValueError(f"{name} must contain exactly {length} components")
        coordinates[name] = tuple(values)
        scalars.extend((f"{name}[{i}]", value) for i, value in enumerate(coordinates[name]))

    for name, value in scalars:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError(f"{name} must be a non-boolean number")
        try:
            finite = math.isfinite(value)
        except OverflowError as exc:
            raise ValueError(f"{name} must be finite") from exc
        if not finite:
            raise ValueError(f"{name} must be finite")

    times = (pose.time_sec, velocity.time_sec, inertia.time_sec)
    if min(times) < 0.0 or max(times) - min(times) > 1e-9:
        raise ValueError("Pose, velocity and inertia timestamps must be non-negative and match")
    if velocity.dt <= 1e-9:
        raise ValueError("velocity.dt must be greater than 1e-9 seconds")
    if inertia.total_mass_kg <= 0.0 or any(value <= 0.0 for _, value in masses):
        raise ValueError("Whole-body and segment masses must be strictly positive")
    try:
        segment_mass = math.fsum(value for _, value in masses)
    except OverflowError as exc:
        raise ValueError("Summed segment mass must be finite") from exc
    if abs(segment_mass / inertia.total_mass_kg - 1.0) > 1e-4:
        raise ValueError("Summed segment mass must agree with inertia.total_mass_kg")

    for left, right in (
        ("pose.com_world", "inertia.com_world"),
        ("velocity.com_linear_velocity", "inertia.com_linear_velocity"),
    ):
        if not all(
            math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-6)
            for a, b in zip(coordinates[left], coordinates[right])
        ):
            raise ValueError(f"{left} and {right} must agree")

    orientation = coordinates["pose.root_orientation_quat"]
    norm = math.hypot(*orientation)
    if abs(norm - 1.0) > 1e-6:
        raise ValueError("pose.root_orientation_quat must have unit length within 1e-6")
    q = tuple(value / norm for value in orientation)

    try:
        moments = tensor.principal_moments()
    except OverflowError as exc:
        raise ValueError("Inertia tensor is outside the supported principal-moment range") from exc
    if any(not math.isfinite(moment) or moment <= 0.0 for moment in moments):
        raise ValueError("Inertia principal moments must be finite and strictly positive")
    smallest, middle, largest = sorted(moments)
    if largest > smallest + middle + 1e-6 * max(1.0, abs(largest)):
        raise ValueError("Inertia principal moments violate the triangle inequality")

    rotation = quat_to_rot_matrix(q)
    inertia_world = InertiaTensor3x3.from_matrix(tensor.to_tuple())
    if not inertia_world.is_positive_definite():
        raise ValueError("World inertia tensor must be positive definite")
    inertia_body = inertia_world.rotate(mat3_transpose(rotation))
    if not inertia_body.is_positive_definite():
        raise ValueError("Body inertia tensor must be positive definite")

    return ForwardDynamicsState(
        timestamp=pose.time_sec,
        mass=inertia.total_mass_kg,
        com_position_world=coordinates["inertia.com_world"],
        com_velocity_world=coordinates["velocity.com_linear_velocity"],
        angular_momentum_about_com_world=coordinates["inertia.angular_momentum_body_com"],
        orientation_quat_world=q,
        inertia_tensor_body=inertia_body,
    )


# [INTRODUCED 2026-11-28T19:34:08+08:00]
# TASK: TASK 7C-2
# FUNCTION: convert_effective_contacts_to_force_constraints
# PURPOSE: Convert geometrically verified effective contacts into immutable world-space unilateral force constraints.
# REASON: Bridge the two existing data contracts while rejecting effective grasps that the current solver cannot express.
def convert_effective_contacts_to_force_constraints(
    multi_contact: MultiContactState,
) -> Tuple[ContactConstraintSpec, ...]:
    """Convert ContactModel's effective contacts without evaluating or solving them.

    ContactRecord does not guarantee ordinary ground-support information. A
    missing allows_regular_support metadata flag is emitted as False (unconfirmed);
    it does not exclude an effective unilateral contact.
    """
    if not isinstance(multi_contact, MultiContactState):
        raise TypeError("multi_contact must be a MultiContactState")
    if not isinstance(multi_contact.contacts, Mapping):
        raise TypeError("multi_contact.contacts must be a Mapping")
    for limb, record in multi_contact.contacts.items():
        if not isinstance(record, ContactRecord):
            raise TypeError(f"Contact {limb!r} must be a ContactRecord")
        if not isinstance(limb, str) or not isinstance(record.limb, str):
            raise TypeError("Contact keys and record.limb must be strings")
        if not limb or not record.limb or limb != record.limb:
            raise ValueError(f"Contact key {limb!r} must match its non-empty record.limb")
        if not isinstance(record.contact_type, ContactType):
            raise TypeError(f"Contact {limb!r} contact_type must be a ContactType")
        if not isinstance(record.lifecycle, ContactLifecycle):
            raise TypeError(f"Contact {limb!r} lifecycle must be a ContactLifecycle")
        compliance = record.last_compliance_result
        if compliance is not None:
            if not isinstance(compliance, GeometricConstraintResult):
                raise TypeError(f"Contact {limb!r} compliance must be a GeometricConstraintResult")
            if type(compliance.is_valid) is not bool:
                raise TypeError(f"Contact {limb!r} compliance.is_valid must be a bool")

    effective = multi_contact.effective_contacts
    for record in effective.values():
        if record.contact_type is not ContactType.UNILATERAL:
            raise ValueError(
                f"UNSUPPORTED_CONTACT_TYPE {record.contact_type.name}: contact_id={record.contact_id!r}"
            )

    constraints = {}
    for record in effective.values():
        for name, value in (("contact_id", record.contact_id), ("surface_id", record.surface_id)):
            if not isinstance(value, str):
                raise TypeError(f"Contact {record.limb!r} {name} must be a string")
            if not value or (name == "contact_id" and not value.strip()):
                raise ValueError(f"Contact {record.limb!r} {name} must be non-empty")
        contact_id = record.contact_id
        if contact_id in constraints:
            raise ValueError(f"Duplicate effective contact_id: {contact_id!r}")

        gap = record.max_allowable_gap_m
        penetration = record.max_allowable_penetration_m
        distance = record.last_compliance_result.distance_normal_m
        friction = record.friction_coeff_static
        numeric_fields = [
            ("friction_coeff_static", friction),
            ("max_allowable_gap_m", gap),
            ("max_allowable_penetration_m", penetration),
            ("distance_normal_m", distance),
        ]
        vectors = {}
        for name, vector in (("world_position", record.world_position), ("world_normal", record.world_normal)):
            if not isinstance(vector, Sequence) or isinstance(vector, (str, bytes, bytearray)):
                raise TypeError(f"Contact {contact_id!r} {name} must be a numeric sequence")
            if len(vector) != 3:
                raise ValueError(f"Contact {contact_id!r} {name} must contain exactly three components")
            vectors[name] = tuple(vector)
            numeric_fields.extend((f"{name}[{i}]", value) for i, value in enumerate(vectors[name]))
        for name, value in numeric_fields:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise TypeError(f"Contact {contact_id!r} {name} must be a non-boolean number")
            try:
                finite = math.isfinite(value)
            except OverflowError as exc:
                raise ValueError(f"Contact {contact_id!r} {name} must be finite") from exc
            if not finite:
                raise ValueError(f"Contact {contact_id!r} {name} must be finite")

        normal = vectors["world_normal"]
        if abs(math.hypot(*normal) - 1.0) > 1e-6:
            raise ValueError(f"Contact {contact_id!r} world_normal must be unit length within 1e-6")
        if friction < 0.0 or gap < 0.0 or penetration < 0.0:
            raise ValueError(f"Contact {contact_id!r} friction and geometric tolerances must be non-negative")
        tolerance = max(gap, penetration)
        if tolerance == 0.0:
            raise ValueError(f"Contact {contact_id!r} requires a positive contact_tolerance")
        if distance > gap or -distance > penetration:
            raise ValueError(f"Contact {contact_id!r} signed distance violates its original contact tolerances")

        if not isinstance(record.metadata, Mapping):
            raise TypeError(f"Contact {contact_id!r} metadata must be a Mapping")
        regular_support = record.metadata.get("allows_regular_support", False)
        if type(regular_support) is not bool:
            raise TypeError(f"Contact {contact_id!r} allows_regular_support must be a bool")
        constraints[contact_id] = ContactConstraintSpec(
            contact_id=contact_id,
            contact_point_world=vectors["world_position"],
            surface_normal_world=normal,
            friction_coeff=friction,
            is_in_contact=True,
            allows_regular_support=regular_support,
            min_normal_force=0.0,
            max_normal_force=float("inf"),
            surface_id=record.surface_id,
            surface_distance=distance,
            contact_tolerance=tolerance,
        )
    return tuple(constraints[contact_id] for contact_id in sorted(constraints))


# [INTRODUCED 2026-11-28T20:37:31+08:00]
# TASK: TASK 7C-3
# CLASS: DynamicsMotionTarget
# PURPOSE: Preserve a complete world-space candidate root pose and the admitted dynamics prediction.
# REASON: Carry all six pose degrees of freedom before existing consumers can accept full orientation.
@dataclass(frozen=True)
class DynamicsMotionTarget:
    """WORLD_Z_UP candidate pose and predictions for one admitted dynamics step.

    The root quaternion is an active (w, x, y, z) Body-to-World rotation.
    Position is in m, velocity in m/s, acceleration in m/s², angular momentum
    in kg·m²/s, angular momentum rate in N·m, and time in s. Predictions
    represent the equivalent rigid body; the production rig has yet to solve them.
    """

    source_frame: int
    target_frame: int
    source_time_sec: float
    target_time_sec: float
    dt: float
    root_position_world: Tuple[float, float, float]
    root_orientation_quat_world: Tuple[float, float, float, float]
    predicted_com_position_world: Tuple[float, float, float]
    predicted_com_velocity_world: Tuple[float, float, float]
    predicted_angular_momentum_about_com_world: Tuple[float, float, float]
    actual_linear_acceleration_world: Tuple[float, float, float]
    actual_angular_momentum_rate_world: Tuple[float, float, float]
    step_status: ClosedLoopStepStatus
    solver_status: ContactSolverStatus
    is_control_feasible: bool
    is_target_satisfied: bool


# [INTRODUCED 2026-11-28T20:37:31+08:00]
# TASK: TASK 7C-3
# FUNCTION: convert_dynamics_result_to_motion_target
# PURPOSE: Admit a same-source dynamics step and map its complete SE(3) prediction into a candidate root goal.
# REASON: Keep the measured local Root-CoM offset and preserve full rotation without resampling or solving.
def convert_dynamics_result_to_motion_target(
    body_motion: BodyMotionState,
    source_state: ForwardDynamicsState,
    dynamics_result: ClosedLoopFrameTelemetry,
    *,
    target_frame: int,
    target_time_sec: float,
    dt: float,
    source_interval_telemetry: Optional[ClosedLoopFrameTelemetry] = None,
    source_interval_inertia: Optional[WholeBodyInertiaState] = None,
) -> DynamicsMotionTarget:
    """Map admitted telemetry without advancing either pipeline or solving the rig."""
    for name, value, expected in (
        ("body_motion", body_motion, BodyMotionState),
        ("source_state", source_state, ForwardDynamicsState),
        ("dynamics_result", dynamics_result, ClosedLoopFrameTelemetry),
    ):
        if not isinstance(value, expected):
            raise TypeError(f"{name} must be a {expected.__name__}")

    pose, velocity = body_motion.pose, body_motion.velocity
    next_state = dynamics_result.state_next
    step_status, solver_status = dynamics_result.step_status, dynamics_result.solver_status
    for name, value, expected in (
        ("body_motion.pose", pose, BodyPoseSnapshot),
        ("body_motion.velocity", velocity, BodyVelocityState),
        ("dynamics_result.state_current", dynamics_result.state_current, ForwardDynamicsState),
        ("dynamics_result.state_next", next_state, ForwardDynamicsState),
        ("source_state.inertia_tensor_body", source_state.inertia_tensor_body, InertiaTensor3x3),
        ("state_next.inertia_tensor_body", next_state.inertia_tensor_body, InertiaTensor3x3),
        ("step_status", step_status, ClosedLoopStepStatus),
        ("solver_status", solver_status, ContactSolverStatus),
    ):
        if not isinstance(value, expected):
            raise TypeError(f"{name} must be a {expected.__name__}")

    for name, value in (
        ("pose.frame", pose.frame),
        ("dynamics_result.frame_index", dynamics_result.frame_index),
        ("target_frame", target_frame),
    ):
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"{name} must be a non-boolean integer")
    if dynamics_result.frame_index != pose.frame:
        raise ValueError("dynamics_result.frame_index must equal the source pose frame")
    if target_frame <= pose.frame:
        raise ValueError("target_frame must be greater than the source pose frame")
    if dynamics_result.state_current is not source_state:
        raise ValueError("dynamics_result.state_current must be the original source_state object")

    status_context = f"step_status={step_status.value}, solver_status={solver_status.value}"
    advancement_flags = (
        ("state_advanced", dynamics_result.state_advanced),
        ("is_physically_valid", dynamics_result.is_physically_valid),
        ("solver_is_physically_valid", dynamics_result.solver_is_physically_valid),
        ("is_contact_solution_physically_valid", dynamics_result.is_contact_solution_physically_valid),
        ("is_policy_admitted", dynamics_result.is_policy_admitted),
    )
    control_feasible = dynamics_result.is_control_feasible
    target_satisfied = dynamics_result.is_target_satisfied
    for name, flag in (*advancement_flags, ("is_control_feasible", control_feasible),
                       ("is_target_satisfied", target_satisfied)):
        if type(flag) is not bool:
            raise TypeError(f"{status_context}: {name} must be a bool")
    admitted_statuses = {
        ClosedLoopStepStatus.SUCCESS_EXACT: ((ContactSolverStatus.SOLVED,), True),
        ClosedLoopStepStatus.SUCCESS_APPROXIMATE: ((ContactSolverStatus.APPROXIMATE,), True),
        ClosedLoopStepStatus.CONTROL_INFEASIBLE_PHYSICS_ADVANCED: (
            (ContactSolverStatus.INFEASIBLE, ContactSolverStatus.APPROXIMATE), False,
        ),
    }
    if step_status not in admitted_statuses:
        raise ValueError(f"{status_context}: step did not admit physical advancement")
    for name, flag in advancement_flags:
        if not flag:
            raise ValueError(f"{status_context}: {name} must be True")
    allowed_solvers, expected_control = admitted_statuses[step_status]
    if solver_status not in allowed_solvers or (control_feasible, target_satisfied) != (expected_control, expected_control):
        raise ValueError(
            f"{status_context}: inconsistent solver or control flags "
            f"(is_control_feasible={control_feasible}, is_target_satisfied={target_satisfied})"
        )

    scalars = [
        ("pose.time_sec", pose.time_sec),
        ("velocity.time_sec", velocity.time_sec),
        ("source_state.timestamp", source_state.timestamp),
        ("dynamics_result.timestamp", dynamics_result.timestamp),
        ("state_next.timestamp", next_state.timestamp),
        ("target_time_sec", target_time_sec),
        ("dt", dt),
        ("source_state.mass", source_state.mass),
        ("state_next.mass", next_state.mass),
    ]
    for name, state in (("source_state", source_state), ("state_next", next_state)):
        scalars.extend(
            (f"{name}.inertia_tensor_body.{component}", getattr(state.inertia_tensor_body, component))
            for component in ("ixx", "iyy", "izz", "ixy", "ixz", "iyz")
        )
    vectors = {}
    for name, vector, size in (
        ("root", pose.root_position, 3),
        ("pose_com", pose.com_world, 3),
        ("pose_velocity", velocity.com_linear_velocity, 3),
        ("source_com", source_state.com_position_world, 3),
        ("source_velocity", source_state.com_velocity_world, 3),
        ("source_momentum", source_state.angular_momentum_about_com_world, 3),
        ("next_com", next_state.com_position_world, 3),
        ("next_velocity", next_state.com_velocity_world, 3),
        ("next_momentum", next_state.angular_momentum_about_com_world, 3),
        ("acceleration", dynamics_result.actual_linear_acceleration_world, 3),
        ("momentum_rate", dynamics_result.actual_angular_momentum_rate_world, 3),
        ("net_force", dynamics_result.actual_net_force_world, 3),
        ("net_torque", dynamics_result.actual_net_torque_about_com_world, 3),
        ("pose_quaternion", pose.root_orientation_quat, 4),
        ("source_quaternion", source_state.orientation_quat_world, 4),
        ("next_quaternion", next_state.orientation_quat_world, 4),
    ):
        if not isinstance(vector, Sequence) or isinstance(vector, (str, bytes, bytearray)):
            raise TypeError(f"{name} must be a numeric sequence")
        if len(vector) != size:
            raise ValueError(f"{name} must contain exactly {size} components")
        vectors[name] = tuple(vector)
        scalars.extend((f"{name}[{index}]", value) for index, value in enumerate(vectors[name]))
    for name, value in scalars:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError(f"{name} must be a non-boolean number")
        try:
            finite = math.isfinite(value)
        except OverflowError as exc:
            raise ValueError(f"{name} must be representable as a finite number") from exc
        if not finite:
            raise ValueError(f"{name} must be finite")

    times = (pose.time_sec, velocity.time_sec, source_state.timestamp, dynamics_result.timestamp)
    if min(times) < 0.0 or max(times) - min(times) > 1e-9:
        raise ValueError("Source timestamps must be non-negative and agree within 1e-9 seconds")
    if dt <= 1e-9:
        raise ValueError("dt must be greater than 1e-9 seconds")
    if target_time_sec <= source_state.timestamp or next_state.timestamp <= source_state.timestamp:
        raise ValueError("Target and next-state times must strictly advance the source timestamp")
    step_seconds = float(dt)
    predicted_time = float(source_state.timestamp) + step_seconds
    if (not math.isfinite(predicted_time)
            or not math.isclose(target_time_sec, predicted_time, rel_tol=0.0, abs_tol=1e-9)
            or not math.isclose(next_state.timestamp, target_time_sec, rel_tol=0.0, abs_tol=1e-9)):
        raise ValueError("Target and next-state times must agree with the explicit step")
    if source_state.mass <= 0.0 or next_state.mass <= 0.0 or next_state.mass != source_state.mass:
        raise ValueError("The dynamics step must preserve positive mass")
    if next_state.inertia_tensor_body != source_state.inertia_tensor_body:
        raise ValueError("The dynamics step must preserve body-fixed inertia")

    vectors = {name: tuple(float(component) for component in vector) for name, vector in vectors.items()}
    # [INTRODUCED 2026-11-29T21:44:58+08:00]
    # TASK: 7D-5 FIX-1
    # FUNCTION: convert_dynamics_result_to_motion_target.source_endpoint
    # PURPOSE: Reconstruct the admitted source endpoint from measured and previous interval data.
    # REASON: Maintain source-state consistency for both the legacy and articulated time contracts.
    source_comparison = [("pose_com", "source_com"), ("pose_velocity", "source_velocity")]
    if source_interval_inertia is not None or source_interval_telemetry is not None:
        if not isinstance(source_interval_inertia, WholeBodyInertiaState):
            raise TypeError("source_interval_inertia must be a WholeBodyInertiaState")
        inertia_time = source_interval_inertia.time_sec
        if (
            type(source_interval_inertia.frame) is not int
            or source_interval_inertia.frame != pose.frame
            or isinstance(inertia_time, bool)
            or not isinstance(inertia_time, Real)
            or not math.isfinite(inertia_time)
            or not math.isclose(inertia_time, pose.time_sec, rel_tol=0.0, abs_tol=1e-9)
        ):
            raise ValueError("Source interval inertia must belong to the measured source frame and time")

        expected_source_endpoint_velocity = vectors["pose_velocity"]
        expected_source_endpoint_momentum = source_interval_inertia.angular_momentum_body_com
        if len(expected_source_endpoint_momentum) != 3 or not all(
            isinstance(value, Real) and not isinstance(value, bool) and math.isfinite(value)
            for value in expected_source_endpoint_momentum
        ):
            raise ValueError("Source interval inertia must contain finite measured angular momentum")

        if source_interval_telemetry is not None:
            if not isinstance(source_interval_telemetry, ClosedLoopFrameTelemetry):
                raise TypeError("source_interval_telemetry must be a ClosedLoopFrameTelemetry")
            interval = source_interval_telemetry
            if not all(flag is True for flag in (
                interval.state_advanced, interval.is_physically_valid, interval.is_policy_admitted,
            )):
                raise ValueError("Source interval telemetry must describe an admitted physical step")
            if type(interval.frame_index) is not int or interval.frame_index >= pose.frame:
                raise ValueError("Source interval telemetry must start before the measured source frame")
            if not all(isinstance(state, ForwardDynamicsState) for state in (
                interval.state_current, interval.state_next,
            )):
                raise TypeError("Source interval telemetry must contain two ForwardDynamicsState objects")
            previous_dt = interval.state_next.timestamp - interval.state_current.timestamp
            if (
                not math.isclose(interval.state_next.timestamp, pose.time_sec, rel_tol=0.0, abs_tol=1e-9)
                or not isinstance(velocity.dt, Real) or isinstance(velocity.dt, bool)
                or not math.isfinite(velocity.dt) or velocity.dt <= 1e-9
                or not math.isfinite(previous_dt) or previous_dt <= 1e-9
                or not math.isclose(previous_dt, velocity.dt, rel_tol=0.0, abs_tol=1e-9)
            ):
                raise ValueError("Source interval telemetry must end at the measured time and span the Tracker interval")

            predicted_interval_velocity = tuple(
                (b - a) / velocity.dt
                for a, b in zip(
                    interval.state_current.com_position_world, interval.state_next.com_position_world,
                )
            )
            velocity_correction = tuple(
                endpoint - average for endpoint, average in zip(
                    interval.state_next.com_velocity_world, predicted_interval_velocity,
                )
            )
            momentum_correction = tuple(
                0.5 * (b - a) for a, b in zip(
                    interval.state_current.angular_momentum_about_com_world,
                    interval.state_next.angular_momentum_about_com_world,
                )
            )
            expected_source_endpoint_velocity = tuple(
                measured + correction for measured, correction in zip(
                    expected_source_endpoint_velocity, velocity_correction,
                )
            )
            expected_source_endpoint_momentum = tuple(
                measured + correction for measured, correction in zip(
                    expected_source_endpoint_momentum, momentum_correction,
                )
            )
            if not all(math.isfinite(value) for values in (
                predicted_interval_velocity, velocity_correction, momentum_correction,
                expected_source_endpoint_velocity, expected_source_endpoint_momentum,
            ) for value in values):
                raise ValueError("Source endpoint reconstruction must be finite")

        vectors["expected_source_endpoint_velocity"] = expected_source_endpoint_velocity
        vectors["expected_source_endpoint_momentum"] = expected_source_endpoint_momentum
        source_comparison = [
            ("pose_com", "source_com"),
            ("expected_source_endpoint_velocity", "source_velocity"),
            ("expected_source_endpoint_momentum", "source_momentum"),
        ]
    for left, right in source_comparison:
        if not all(math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-6)
                   for a, b in zip(vectors[left], vectors[right])):
            raise ValueError(f"{left} must agree with {right}")
    quaternions = {}
    for name in ("pose_quaternion", "source_quaternion", "next_quaternion"):
        quat = vectors[name]
        norm = math.hypot(*quat)
        if abs(norm - 1.0) > 1e-6:
            raise ValueError(f"{name} must have unit length within 1e-6")
        quaternions[name] = tuple(component / norm for component in quat)
    q0 = quaternions["source_quaternion"]
    q1 = quaternions["next_quaternion"]
    pose_q = quaternions["pose_quaternion"]
    if min(math.dist(q0, pose_q), math.dist(q0, tuple(-v for v in pose_q))) > 1e-6:
        raise ValueError("Source orientation must represent the pose's Root rotation")

    acceleration = vectors["acceleration"]
    momentum_rate = vectors["momentum_rate"]
    consistency_checks = (
        ("force / mass and acceleration", acceleration,
         tuple(force / float(source_state.mass) for force in vectors["net_force"])),
        ("torque and angular momentum rate", momentum_rate, vectors["net_torque"]),
        ("next CoM velocity", vectors["next_velocity"],
         tuple(v + a * step_seconds for v, a in zip(vectors["source_velocity"], acceleration))),
        ("next angular momentum", vectors["next_momentum"],
         tuple(h + rate * step_seconds for h, rate in zip(vectors["source_momentum"], momentum_rate))),
    )
    for name, actual, expected in consistency_checks:
        if not all(math.isfinite(b) and math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-8)
                   for a, b in zip(actual, expected)):
            raise ValueError(f"Inconsistent or non-finite dynamics step: {name}")

    # Keep the measured local Root-to-CoM offset of the current configuration.
    r0, c0, c1 = vectors["root"], vectors["source_com"], vectors["next_com"]
    rotation0, rotation1 = quat_to_rot_matrix(q0), quat_to_rot_matrix(q1)
    world_offset0 = tuple(c - r for c, r in zip(c0, r0))
    local_offset = mat3_multiply_vec(mat3_transpose(rotation0), world_offset0)
    world_offset1 = mat3_multiply_vec(rotation1, local_offset)
    r1 = tuple(c - offset for c, offset in zip(c1, world_offset1))
    reconstructed_com = tuple(r + offset for r, offset in zip(r1, world_offset1))
    if not all(math.isfinite(v) for vector in
               (world_offset0, local_offset, world_offset1, r1, reconstructed_com) for v in vector):
        raise ValueError("Root-CoM mapping produced a non-finite intermediate or target")
    if not all(math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-8) for a, b in zip(reconstructed_com, c1)):
        raise ValueError("Root target and rotated local offset do not reconstruct the predicted CoM")

    return DynamicsMotionTarget(
        source_frame=pose.frame,
        target_frame=target_frame,
        source_time_sec=source_state.timestamp,
        target_time_sec=next_state.timestamp,
        dt=dt,
        root_position_world=r1,
        root_orientation_quat_world=q1,
        predicted_com_position_world=c1,
        predicted_com_velocity_world=vectors["next_velocity"],
        predicted_angular_momentum_about_com_world=vectors["next_momentum"],
        actual_linear_acceleration_world=acceleration,
        actual_angular_momentum_rate_world=momentum_rate,
        step_status=step_status,
        solver_status=solver_status,
        is_control_feasible=control_feasible,
        is_target_satisfied=target_satisfied,
    )


# [INTRODUCED 2026-11-29T16:35:01+08:00]
# TASK: 7D-4
# FUNCTION: coordinate_articulated_planned_pose
# PURPOSE: Coordinate a frame-local mathematical candidate before the existing WBC dispatch.
# REASON: Reuse evaluated geometry, centroidal momentum, ROM and existing control ownership.
# [INTRODUCED 2026-12-01T23:44:47+08:00]
# TASK: 全身统一架构收敛 / 初始化与连续帧统一求解生命周期
# FUNCTION: coordinate_articulated_planned_pose
# PURPOSE: Accept either the initial geometry or the existing time-advanced inputs.
# REASON: Allow the geometry seed without a committed motion state, contact state or dynamics endpoint.
def coordinate_articulated_planned_pose(
    planned: KinematicPlannedPose,
    source_body: Optional[BodyMotionState],
    source_inertia: WholeBodyInertiaState,
    source_contacts: Optional[MultiContactState],
    source_constraints: Sequence[ContactConstraintSpec],
    motion_target: Optional[DynamicsMotionTarget],
    joint_model: JointModel,
    mass_distribution: BodyMassDistribution,
    *,
    source_endpoint_state: Optional[ForwardDynamicsState],
    # [INTRODUCED 2026-11-30T16:26:39+08:00]
    # TASK: 7D-5
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Reuse finite reconstruction for the independent reference and the physical candidate.
    # REASON: Keep reference-only sampling out of WBC and out of the dynamics integrator.
    planned_reference_pose: Optional[BodyPoseSnapshot] = None,
    inertia_model: Optional[BodyInertiaModel] = None,
    # [INTRODUCED 2026-12-01T23:43:39+08:00]
    # TASK: 全身统一架构收敛 / 初始化与连续帧统一求解生命周期
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Accept the evaluated geometry seed for production initialization.
    # REASON: Keep an uncommitted seed distinct from a measured interval and independent reference.
    initial_pose: Optional[BodyPoseSnapshot] = None,
    # [INTRODUCED 2026-12-02T13:37:11+08:00]
    # TASK: 全身统一架构收敛 / Bridge 多重生产路径与控制权收敛
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Distinguish reference reconstruction from production kinematics.
    # REASON: A production interval may have no dynamics prediction.
    reference_only: bool = False,
    # [INTRODUCED 2026-12-02T14:45:12+08:00]
    # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Accept live actuator facts and resolved contact intent separately from the pose seed.
    # REASON: Keep actual constraint metadata independent of action targets and of reference reconstruction.
    actuator_pose: Optional[BodyPoseSnapshot] = None,
    committed_actuator_pose: Optional[BodyPoseSnapshot] = None,
    native_hinge_limits: Optional[Mapping[str, Tuple[float, float]]] = None,
    active_limb_targets: Optional[Mapping[str, Dict[str, Any]]] = None,
) -> Tuple[KinematicPlannedPose, Dict[str, Any]]:
    """Solve finite articulated candidates in the existing native control domain."""
    import numpy as np

    from src.motion.framework import validate_root_orientation_quat_world

    # [INTRODUCED 2026-12-01T23:43:39+08:00]
    # TASK: 全身统一架构收敛 / 初始化与连续帧统一求解生命周期
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Admit initialization and time-advanced solves separately before shared geometry.
    # REASON: Require actual source identity and elapsed time only for interval inputs.
    initializing = initial_pose is not None
    constrained_interval = motion_target is not None
    if initializing:
        if (source_body is not None or source_endpoint_state is not None
                or source_contacts is not None or source_constraints
                or constrained_interval or reference_only or planned_reference_pose is not None):
            raise ValueError("ARTICULATED_INFEASIBLE: initialization cannot carry interval state")
        pose = initial_pose
        if (type(pose.frame) is not int or type(planned.frame) is not int
                or pose.frame != planned.frame or pose.time_sec != planned.time_seconds
                or not math.isfinite(pose.time_sec)):
            raise ValueError("ARTICULATED_INFEASIBLE: initialization sample does not match its frame")
        dt = None
    else:
        if reference_only and constrained_interval:
            raise ValueError("ARTICULATED_INFEASIBLE: a reference solve cannot consume a dynamics prediction")
        if source_body is None or source_contacts is None:
            raise ValueError("ARTICULATED_INFEASIBLE: missing pose or contacts for interval solve")
        pose = source_body.pose
        dt = motion_target.dt if constrained_interval else planned.time_seconds - pose.time_sec
        target_source_frame = motion_target.source_frame if constrained_interval else pose.frame
        target_frame = motion_target.target_frame if constrained_interval else planned.frame
        source_time = motion_target.source_time_sec if constrained_interval else pose.time_sec
        target_time = motion_target.target_time_sec if constrained_interval else planned.time_seconds
        if (
            type(pose.frame) is not int or type(planned.frame) is not int
            or pose.frame != target_source_frame
            or planned.frame != target_frame or planned.frame <= pose.frame
            or source_contacts.frame != pose.frame
        ):
            raise ValueError("ARTICULATED_INFEASIBLE: source, contact or target frame mismatch")
        times = (pose.time_sec, planned.time_seconds, source_time, target_time, source_contacts.time_sec, dt)
        if (
            any(isinstance(x, bool) or not isinstance(x, Real) or not math.isfinite(x) for x in times)
            or dt <= 1e-9
            or not math.isclose(pose.time_sec, source_time, rel_tol=0.0, abs_tol=1e-9)
            or not math.isclose(pose.time_sec, source_contacts.time_sec, rel_tol=0.0, abs_tol=1e-9)
            or not math.isclose(planned.time_seconds, target_time, rel_tol=0.0, abs_tol=1e-9)
            or not math.isclose(planned.time_seconds - pose.time_sec, dt, rel_tol=0.0, abs_tol=1e-9)
        ):
            raise ValueError("ARTICULATED_INFEASIBLE: source, contact or target time mismatch")
    # [INTRODUCED 2026-12-02T13:37:11+08:00]
    # TASK: 全身统一架构收敛 / Bridge 多重生产路径与控制权收敛
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Check physical endpoint provenance for intervals that supply it.
    # REASON: A kinematic source carries actual geometry without a forward dynamics endpoint.
    if constrained_interval or source_endpoint_state is not None:
        if not isinstance(source_endpoint_state, ForwardDynamicsState):
            raise TypeError("source_endpoint_state must be a ForwardDynamicsState")
        if (
            not math.isclose(source_endpoint_state.timestamp, pose.time_sec, rel_tol=0.0, abs_tol=1e-9)
            or not math.isfinite(source_endpoint_state.mass)
            or source_endpoint_state.mass <= 0.0
            or not math.isclose(source_endpoint_state.mass, mass_distribution.total_mass_kg, rel_tol=1e-9, abs_tol=1e-9)
        ):
            raise ValueError("ARTICULATED_INFEASIBLE: inconsistent source endpoint timestamp or mass")

    columns, _, _, com_columns = compute_body_geometric_jacobians(pose, mass_distribution)
    if constrained_interval:
        momentum_columns, _, angular_columns = compute_body_centroidal_momentum_matrix(
            pose, source_inertia, mass_distribution,
        )
        if columns != momentum_columns:
            raise ValueError("ARTICULATED_INFEASIBLE: geometric and momentum columns differ")

    world = pose.bone_world_matrices
    rest = pose.bone_rest_parent_matrices
    parents = pose.bone_parent_names
    dofs = pose.joint_allowed_dofs
    # [INTRODUCED 2026-12-02T14:45:12+08:00]
    # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Define the configuration from anatomy and admit actual native capabilities separately.
    # REASON: Legacy hand flags express the requested command, while measured constraint state controls actuator admission.
    observed = actuator_pose if actuator_pose is not None else pose
    expected_actuators = committed_actuator_pose if committed_actuator_pose is not None else pose
    modes = observed.joint_control_modes
    influences = observed.limb_constraint_influences
    if (dofs is None or modes is None or influences is None
            or set(dofs) != set(parents) or set(modes) != set(parents)
            or set(influences) != {"hand_L", "hand_R", "foot_L", "foot_R"}):
        raise ValueError("ARTICULATED_INFEASIBLE: incomplete joint control metadata")
    if "root" in planned.fk_joint_rotations_deg:
        raise ValueError("ARTICULATED_INFEASIBLE: internal root cannot receive FK")
    for bone in parents:
        spec = joint_model.get_spec(bone)
        if bone in ("root", "pelvis"):
            allowed = () if spec is None else None
        else:
            allowed = None if spec is None else spec.allowed_dofs
        if allowed is None or tuple(dofs[bone]) != tuple(allowed):
            raise ValueError(f"ARTICULATED_INFEASIBLE: ROM axes differ for {bone}")
        if modes[bone] not in (
            "FIXED_ROOT_BONE", "PELVIS_CANDIDATE", "AXIAL_FK_CANDIDATE",
            "ARM_FK_CANDIDATE", "ARM_IK_RESERVED", "LEG_IK_RESERVED",
        ):
            raise ValueError(f"ARTICULATED_INFEASIBLE: {bone} has an unresolved actuator")

    targets = {"foot_L": planned.foot_L, "foot_R": planned.foot_R,
               "hand_L": planned.hand_L, "hand_R": planned.hand_R}
    chains = {}
    for limb, target in targets.items():
        weights = influences[limb]
        if set(weights) != {"ik", "rotation"} or any(
            isinstance(weight, bool) or not isinstance(weight, Real) or not math.isfinite(weight)
            or not 0.0 <= weight <= 1.0 for weight in weights.values()
        ):
            raise ValueError(f"ARTICULATED_INFEASIBLE: missing or invalid {limb} constraints")
        endpoint = LIMB_TO_BONE_NAME[limb]
        hinge = parents[endpoint]
        upper = parents[hinge]
        native_active = all(weight == 1.0 for weight in weights.values())
        if limb.startswith("foot"):
            if not native_active or any(modes[bone] != "LEG_IK_RESERVED" for bone in (upper, hinge, endpoint)):
                raise ValueError(f"ARTICULATED_INFEASIBLE: {limb} requires full leg IK")
            chains[limb] = (upper, hinge, endpoint)
            continue

        if not native_active and any(weight != 0.0 for weight in weights.values()):
            raise ValueError(f"ARTICULATED_PARTIAL_IK_UNMODELED: {limb} measured influence")
        actual_mode = "ARM_IK_RESERVED" if native_active else "ARM_FK_CANDIDATE"
        if target is not None:
            if target.position_space not in ("WORLD", "ROOT_LOCAL") or (
                target.position_space == "ROOT_LOCAL" and (target.is_locked or target.contact_intent)
            ):
                raise ValueError(f"ARTICULATED_INFEASIBLE: invalid {limb} target space or lock")
            if target.enabled and (isinstance(target.weight, bool) or not isinstance(target.weight, Real)
                                   or target.weight not in (0.0, 1.0)):
                raise ValueError(f"ARTICULATED_PARTIAL_IK_UNMODELED: {limb} requested influence")
            wants_native = target.enabled and target.weight == 1.0
        else:
            wants_native = expected_actuators.joint_control_modes[hinge] == "ARM_IK_RESERVED"
        target_mode = "ARM_IK_RESERVED" if wants_native else "ARM_FK_CANDIDATE"
        if any(modes[bone] != actual_mode for bone in (upper, hinge, endpoint)) or (
            actual_mode != target_mode and not initializing
        ) or (
            not initializing and committed_actuator_pose is not None
            and actual_mode != committed_actuator_pose.joint_control_modes[hinge]
        ):
            raise ValueError(f"ARTICULATED_INFEASIBLE: {limb} control mode transition")
        # [INTRODUCED 2026-12-02T15:04:40+08:00]
        # TASK: 全身统一架构收敛 / 第二项收尾
        # FUNCTION: coordinate_articulated_planned_pose
        # PURPOSE: Keep actuator admission independent of optional spatial intent.
        # REASON: An explicit active IK request or contact intent still needs an authored position.
        if target is not None and target.world_xyz is None and (
            wants_native or target.is_locked or target.contact_intent
        ):
            raise ValueError(f"ARTICULATED_INFEASIBLE: {limb} IK or contact requires a position target")
        if wants_native:
            chains[limb] = (upper, hinge, endpoint)

    native_bones = {bone for chain in chains.values() for bone in chain}
    native_hinges = tuple(hinge for _, hinge, _ in chains.values())

    # [INTRODUCED 2026-11-29T16:35:01+08:00]
    # TASK: 7D-4
    # FUNCTION: coordinate_articulated_planned_pose.basis
    # PURPOSE: Reconstruct evaluated Euler coordinates and map their increments to local tangent rows.
    # REASON: Preserve ROM axis selection and distinguish dependent IK motion from directly writable targets.
    # [INTRODUCED 2026-12-01T23:43:39+08:00]
    # TASK: 全身统一架构收敛 / 初始化与连续帧统一求解生命周期
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Use authored spatial inputs for the first solve and dynamic prediction for the interval solve.
    # REASON: Do not construct source velocity or momentum from a geometry sample.
    predicted_root = motion_target.root_position_world if constrained_interval else planned.root_position
    spatial_inputs = {
        "source Root": (pose.root_position, 3),
        "planned Root": (planned.root_position, 3),
        "predicted Root": (predicted_root, 3),
        "pelvis location": (planned.pelvis_location, 3),
    }
    if constrained_interval:
        predicted_com = motion_target.predicted_com_position_world
        predicted_momentum = motion_target.predicted_angular_momentum_about_com_world
        spatial_inputs.update({
            "predicted CoM": (predicted_com, 3),
            "predicted CoM velocity": (motion_target.predicted_com_velocity_world, 3),
            "source angular momentum": (source_endpoint_state.angular_momentum_about_com_world, 3),
            "predicted angular momentum": (predicted_momentum, 3),
        })
    fields = {"pelvis": "pelvis_rotation_deg", "spine": "spine_rotation_deg",
              "neck": "neck_rotation_deg", "head": "head_rotation_deg"}
    for bone, attr in fields.items():
        spatial_inputs[attr] = (getattr(planned, attr), 3)
    for bone, values in planned.fk_joint_rotations_deg.items():
        if bone not in modes:
            raise ValueError(f"ARTICULATED_INFEASIBLE: unknown FK bone {bone}")
        spatial_inputs[f"FK {bone}"] = (values, 3)
    for limb, target in targets.items():
        # [INTRODUCED 2026-12-02T15:04:40+08:00]
        # TASK: 全身统一架构收敛 / 第二项收尾
        # FUNCTION: coordinate_articulated_planned_pose
        # PURPOSE: Validate positions only when supplied and retain independent direction inputs.
        # REASON: Absent position intent neither constrains the endpoint nor disables rotation or Pole intent.
        if target is not None:
            if target.world_xyz is not None or limb.startswith("foot"):
                spatial_inputs[limb] = (target.world_xyz, 3)
            if target.rotation_deg is not None:
                spatial_inputs[f"{limb} rotation"] = (target.rotation_deg, 3)
            if target.pole_hint_world_xyz is not None:
                spatial_inputs[f"{limb} pole"] = (target.pole_hint_world_xyz, 3)
    for name, (values, size) in spatial_inputs.items():
        if (not isinstance(values, Sequence) or len(values) != size or any(
            isinstance(x, bool) or not isinstance(x, Real) or not math.isfinite(x) for x in values
        )):
            raise ValueError(f"ARTICULATED_INFEASIBLE: invalid {name}")
    q_source = Quaternion(validate_root_orientation_quat_world(pose.root_orientation_quat))
    if planned.root_orientation_quat_world is None:
        yaw = planned.root_yaw_deg
        if isinstance(yaw, bool) or not isinstance(yaw, Real) or not math.isfinite(yaw):
            raise ValueError("ARTICULATED_INFEASIBLE: invalid planned Root yaw")
        q_plan = Quaternion((0.0, 0.0, 1.0), math.radians(yaw))
    else:
        q_plan = Quaternion(validate_root_orientation_quat_world(planned.root_orientation_quat_world))
    # [INTRODUCED 2026-12-01T23:43:39+08:00]
    # TASK: 全身统一架构收敛 / 初始化与连续帧统一求解生命周期
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Express the initial Root preference as a finite world rotation vector.
    # REASON: An absolute geometry solve has no physical interval to divide by.
    q_motion = (Quaternion(validate_root_orientation_quat_world(motion_target.root_orientation_quat_world))
                if constrained_interval else q_plan)
    source_root = np.asarray(pose.root_position, dtype=float)
    plan_root = np.asarray(planned.root_position, dtype=float)
    if initializing:
        from src.motion.body_kinematics import relative_rotation_vector

        root_increment = q_source @ relative_rotation_vector(q_source, q_motion)
    else:
        root_increment = relative_angular_velocity(q_source, q_motion, dt, frame="world") * dt
    ref = [*(np.asarray(predicted_root) - source_root), *root_increment]
    basis_columns = list(np.eye(len(columns), 9, dtype=float).T)
    angles = {}
    variable_axes = {}
    axis_names = ("X", "Y", "Z")
    linear_pelvis = None
    reference_world = planned_reference_pose.bone_world_matrices if planned_reference_pose is not None else None
    for bone, parent in parents.items():
        if parent is None:
            continue
        local = Matrix(rest[bone]).inverted() @ Matrix(world[parent]).inverted() @ Matrix(world[bone])
        actual = tuple(local.to_euler("XYZ"))
        angles[bone] = actual
        if bone == "pelvis":
            linear_pelvis = np.asarray(tuple(local.translation), dtype=float)
            ref.extend(np.asarray(planned.pelvis_location) - linear_pelvis)
        rx_t = Matrix.Rotation(actual[0], 3, "X").transposed()
        ry_t = Matrix.Rotation(actual[1], 3, "Y").transposed()
        euler_to_tangent = np.asarray((
            (1.0, 0.0, 0.0),
            tuple(rx_t @ Vector((0.0, 1.0, 0.0))),
            tuple(rx_t @ ry_t @ Vector((0.0, 0.0, 1.0))),
        ), dtype=float).T
        allowed = axis_names if bone == "pelvis" else dofs[bone]
        indices = [axis_names.index(axis) for axis in allowed]
        selected = euler_to_tangent[:, indices]
        row = columns.index(("JOINT_ROTATION", bone, "X"))
        variable_axes[bone] = tuple(zip(indices, range(len(basis_columns), len(basis_columns) + len(indices))))
        for vector in selected.T:
            mapping = np.zeros(len(columns))
            mapping[row:row + 3] = vector
            basis_columns.append(mapping)
        # [INTRODUCED 2026-12-02T14:45:12+08:00]
        # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
        # FUNCTION: coordinate_articulated_planned_pose
        # PURPOSE: Use every anatomical coordinate and preserve authored joint references across execution modes.
        # REASON: Native chain limitations apply as candidate constraints rather than removing variables.
        authored = (getattr(planned, fields[bone]) if bone in fields
                    else planned.fk_joint_rotations_deg.get(bone))
        # [UPDATED 2026-12-03T00:27:13+08:00]
        # TASK: 全身统一架构收敛 / 5-2
        # FUNCTION: coordinate_articulated_planned_pose
        # PURPOSE: Express anatomical references as differences in the XYZ Euler chart.
        # REASON: Wrap each target coordinate before subtraction to preserve the anatomical interval.
        if authored is not None:
            if bone == "pelvis":
                ref.extend(normalize_angle_rad(math.radians(authored[i]) - actual[i]) for i in indices)
            else:
                ref.extend(normalize_angle_rad(math.radians(authored[i])) - actual[i] for i in indices)
        elif reference_world is not None:
            reference_local = (Matrix(rest[bone]).inverted() @ Matrix(reference_world[parent]).inverted()
                               @ Matrix(reference_world[bone]))
            if bone == "pelvis":
                target = reference_local.to_euler("XYZ", Euler(actual, "XYZ"))
                ref.extend(normalize_angle_rad(target[i] - actual[i]) for i in indices)
            else:
                target = reference_local.to_euler("XYZ")
                ref.extend(normalize_angle_rad(target[i]) - actual[i] for i in indices)
        elif constrained_interval and bone in native_bones:
            measured = source_body.velocity.joint_angular_velocities.get(bone)
            if measured is None or len(measured) != 3 or not all(math.isfinite(x) for x in measured):
                raise ValueError(f"ARTICULATED_INFEASIBLE: invalid measured local rate for {bone}")
            reference_rates, _, _, _ = np.linalg.lstsq(selected, measured, rcond=1e-10)
            ref.extend(reference_rates * dt)
        else:
            ref.extend(0.0 for _ in indices)

    # [INTRODUCED 2026-11-29T16:35:01+08:00]
    # TASK: 7D-4
    # FUNCTION: coordinate_articulated_planned_pose.constraints
    # PURPOSE: Assemble the measured CoM, momentum, endpoint and locked-anchor equations.
    # REASON: Preserve world contact anchors and apply ROOT_LOCAL targets in the source Root frame.
    basis = np.column_stack(basis_columns)
    reference = np.asarray(ref, dtype=float)
    # [INTRODUCED 2026-12-01T23:43:39+08:00]
    # TASK: 全身统一架构收敛 / 初始化与连续帧统一求解生命周期
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Assemble interval momentum and source force checks only when a source interval is present.
    # REASON: Initialize with the same characteristic inertia and spatial contact geometry without creating force history.
    jc = np.asarray(com_columns, dtype=float).T
    if constrained_interval:
        ah = np.asarray(angular_columns, dtype=float).T
        delta_c = np.asarray(predicted_com) - np.asarray(pose.com_world)
        h_mid = (np.asarray(source_endpoint_state.angular_momentum_about_com_world)
                 + np.asarray(predicted_momentum)) * 0.5
    inertia_scale = source_inertia.inertia_tensor_body_com.trace() / 3.0
    if not math.isfinite(inertia_scale) or inertia_scale <= 0.0:
        raise ValueError("ARTICULATED_INFEASIBLE: invalid inertia scaling")
    active_contacts = {} if initializing else source_contacts.effective_contacts
    # [INTRODUCED 2026-12-02T13:37:11+08:00]
    # TASK: 全身统一架构收敛 / Bridge 多重生产路径与控制权收敛
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Check force correspondence separately from contact geometry.
    # REASON: Use measured anchors in kinematic intervals without force constraints.
    if constrained_interval or source_endpoint_state is not None:
        force_by_id = {constraint.contact_id: constraint for constraint in source_constraints}
        if (len(force_by_id) != len(source_constraints)
                or len(active_contacts) != len(force_by_id)
                or {record.contact_id for record in active_contacts.values()} != set(force_by_id)
                or set(active_contacts) - set(targets)):
            raise ValueError("ARTICULATED_INFEASIBLE: source contact and force constraint identities differ")
        for limb, record in active_contacts.items():
            constraint = force_by_id[record.contact_id]
            if (record.limb != limb or not constraint.is_in_contact or constraint.surface_id != record.surface_id
                    or constraint.contact_point_world != record.world_position):
                raise ValueError(f"ARTICULATED_INFEASIBLE: mismatched committed contact {limb}")

    # [UPDATED 2026-12-03T00:12:08+08:00]
    # TASK: 全身统一架构收敛 / 5-1
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Use sampled fixed assembly and bone geometry for finite reconstruction.
    # REASON: Separate rig geometry from the previous measured pose.
    root_to_armature = Matrix(pose.root_to_armature_matrix)
    rest_matrices = {name: Matrix(matrix) for name, matrix in rest.items()}
    rest_absolute = {"root": rest_matrices["root"]}
    for bone, parent in parents.items():
        if parent is not None:
            rest_absolute[bone] = rest_absolute[parent] @ rest_matrices[bone]
    # [MODIFIED 2026-12-03T00:42:00+08:00] TASK：全身统一架构收敛 / 5-3
    # coordinate_articulated_planned_pose uses the fixed assembly rotation for foot references
    # so authored offsets do not accumulate candidate Root rotation.
    neutral_arm_rotation = root_to_armature.to_quaternion()
    source_rotations = {bone: Euler(value, "XYZ").to_quaternion() for bone, value in angles.items()}
    segments = tuple(mass_distribution.segments)
    local_centers = {
        segment.segment_id: segment.get_local_com(
            actual_length=pose.bone_rest_lengths[segment.bone_name],
        )
        for segment in segments
    }
    limits = {bone: joint_model.get_spec(bone) for bone in angles if bone != "pelvis"}
    # [INTRODUCED 2026-12-02T14:45:12+08:00]
    # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Use resolved world anchors and all authored spatial targets in the same finite residuals.
    # REASON: A kinematic palm contact can constrain the whole configuration with or without native IK.
    anchor_targets = {
        limb: (Vector(contact["target_world"]), Vector(contact["local_anchor"]))
        for limb, contact in (active_limb_targets or {}).items()
        if contact["contact_type"] != ContactType.FREE and contact["target_world"] is not None
        and contact["lifecycle"] in (ContactLifecycle.CANDIDATE, ContactLifecycle.ESTABLISHED)
    }
    for limb, target in targets.items():
        if target is not None and target.is_locked and limb not in anchor_targets:
            raise ValueError(f"ARTICULATED_LOCK_CONFLICT: {limb} requires resolved contact geometry")

    specs = []
    if constrained_interval:
        specs.extend((("com_displacement", 1e-6, 1.0), ("angular_momentum_integral", 1e-5, inertia_scale)))
    specs.extend((f"{hinge}_native_axis", 1e-7, 1.0) for hinge in native_hinges)
    for limb, target in targets.items():
        # [INTRODUCED 2026-12-02T15:04:40+08:00]
        # TASK: 全身统一架构收敛 / 第二项收尾
        # FUNCTION: coordinate_articulated_planned_pose
        # PURPOSE: Allocate a position residual only for an actual anchor or position intent.
        # REASON: A pose-only actuator request keeps its anatomical degrees of freedom.
        if limb in anchor_targets or (target is not None and target.world_xyz is not None):
            specs.append((f"{limb}_anchor" if limb in anchor_targets else f"{limb}_endpoint", 1e-5, 1.0))
        if target is not None and target.rotation_deg is not None and (limb.startswith("hand") or limb not in anchor_targets):
            specs.append((f"{limb}_rotation", 1e-5, 1.0))
        if target is not None and target.pole_hint_world_xyz is not None:
            specs.append((f"{limb}_pole_plane", 1e-5, 1.0))
    widths = [1 if name.endswith("_pole_plane") else 3 for name, _, _ in specs]
    boundaries = np.cumsum([0, *widths])
    tolerances = np.asarray([tol for _, tol, _ in specs])
    scales = np.concatenate([np.full(1 if name.endswith("_pole_plane") else 3, scale)
                             for name, _, scale in specs])
    # Translation and rotation use the existing characteristic inertia scale.
    weights = np.sqrt(np.sum(basis * basis, axis=0))
    weights[3:6] *= inertia_scale
    weights[9:] *= inertia_scale

    # [INTRODUCED 2026-12-01T20:57:22+08:00] TASK 7D-4. coordinate_articulated_planned_pose.evaluate_candidate
    # Reconstruct and measure one finite candidate without touching the scene.
    def evaluate_candidate(values, *, initial=False):
        rotation_vector = Vector(values[3:6])
        delta_rotation = (Quaternion(rotation_vector.normalized(), rotation_vector.length)
                          if rotation_vector.length else Quaternion())
        root_position = tuple(source_root + values[:3])
        orientation = (delta_rotation @ q_source).normalized()
        if orientation.dot(q_source) < 0.0:
            orientation.negate()
        pelvis_location = tuple(linear_pelvis + values[6:9])
        root_world = (
            Matrix.Translation(Vector(root_position))
            @ orientation.to_matrix().to_4x4()
        )
        arm_world = root_world @ root_to_armature
        matrices = {"root": arm_world @ rest_matrices["root"]}
        eulers = {}
        for bone, parent in parents.items():
            if parent is None:
                continue
            # [UPDATED 2026-12-03T00:27:13+08:00]
            # TASK: 全身统一架构收敛 / 5-2
            # FUNCTION: coordinate_articulated_planned_pose.evaluate_candidate
            # PURPOSE: Reconstruct finite joint rotations from admitted Euler increments.
            # REASON: Apply the increments in the same coordinates used by the ROM limits.
            axes = variable_axes[bone]
            euler = list(angles[bone])
            for axis, index in axes:
                euler[axis] = angles[bone][axis] + float(values[index])
            allowed = {axis for axis, _ in axes}
            spec = limits.get(bone)
            if spec is not None:
                for axis in range(3):
                    if axis not in allowed:
                        euler[axis] = 0.0
                # [INTRODUCED 2026-12-02T16:12:12+08:00]
                # TASK: 全身统一架构收敛 / 3-2
                # FUNCTION: coordinate_articulated_planned_pose.evaluate_candidate
                # PURPOSE: Intersect anatomical and measured native hinge limits before projecting a candidate.
                # REASON: Use one feasible X interval and retain ROM validation and tolerances.
                lower, upper = spec.min_rad[0], spec.max_rad[0]
                if bone in native_hinges and native_hinge_limits is not None and bone in native_hinge_limits:
                    native_lower, native_upper = native_hinge_limits[bone]
                    lower = max(lower, native_lower)
                    upper = min(upper, native_upper)
                if lower > upper:
                    return None

                if initial:
                    euler = list(spec.clamp_euler_rad(*euler)[0])
                    euler[0] = min(upper, max(lower, euler[0]))
                if (
                    not lower - ROM_CANDIDATE_TOLERANCE_RAD <= euler[0] <= upper + ROM_CANDIDATE_TOLERANCE_RAD
                    or any(
                        value < low - ROM_CANDIDATE_TOLERANCE_RAD or value > high + ROM_CANDIDATE_TOLERANCE_RAD
                        for value, low, high in zip(euler[1:], spec.min_rad[1:], spec.max_rad[1:])
                    )
                    or spec.validate_euler_rad(
                        *euler, tolerance_deg=math.degrees(ROM_CANDIDATE_TOLERANCE_RAD)
                    ) is not None
                ):
                    return None
            eulers[bone] = tuple(euler)
            local_matrix = rest_matrices[bone]
            if bone == "pelvis":
                local_matrix = local_matrix @ Matrix.Translation(Vector(pelvis_location))
            matrices[bone] = (
                matrices[parent] @ local_matrix @ Euler(euler, "XYZ").to_matrix().to_4x4()
            )
        positions = {seg.segment_id: tuple(matrices[seg.bone_name] @ local_centers[seg.segment_id]) for seg in segments}
        rotations = {seg.segment_id: tuple(matrices[seg.bone_name].to_quaternion().normalized()) for seg in segments}
        com = tuple(math.fsum(seg.mass_ratio * positions[seg.segment_id][axis] for seg in segments) for axis in range(3))
        candidate = replace(
            pose, frame=planned.frame, time_sec=planned.time_seconds, root_position=root_position,
            root_orientation_quat=tuple(orientation),
            root_orientation_euler_deg=tuple(math.degrees(v) for v in orientation.to_euler("XYZ")),
            pelvis_position=tuple(matrices["pelvis"].translation),
            pelvis_orientation_quat=tuple(matrices["pelvis"].to_quaternion()),
            bone_world_matrices={name: tuple(map(tuple, matrix)) for name, matrix in matrices.items()},
            segment_positions=positions, segment_orientations=rotations, com_world=com,
            joint_rotations_rad=eulers,
            joint_quats={name: tuple(Euler(v, "XYZ").to_quaternion()) for name, v in eulers.items()},
            end_effectors={limb: tuple(matrices[bone].translation) for limb, bone in LIMB_TO_BONE_NAME.items()},
            source="coordinated_candidate", contacts={},
            limb_constraint_influences=None, joint_control_modes=None,
        )
        # [INTRODUCED 2026-12-01T23:43:39+08:00]
        # TASK: 全身统一架构收敛 / 初始化与连续帧统一求解生命周期
        # FUNCTION: coordinate_articulated_planned_pose.evaluate_candidate
        # PURPOSE: Evaluate finite geometry in both solves and measure motion only across a real interval.
        # REASON: Avoid attaching fictitious derivatives or momentum errors to first-frame trial poses.
        velocity = inertia = None
        # [INTRODUCED 2026-12-02T14:51:56+08:00]
        # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
        # FUNCTION: coordinate_articulated_planned_pose.evaluate_candidate
        # PURPOSE: Retain authored ankle and wrist intent beside exact contact rows.
        # REASON: The existing preference search can improve the motion intent within the feasible contact domain.
        residual = []
        anchored_preference = []
        if not initializing:
            velocity = compute_differential_velocity(candidate, pose, dt)
            inertia = compute_whole_body_inertia_from_snapshots(candidate, velocity, inertia_model)
            if constrained_interval:
                displacement_com = np.asarray(candidate.com_world) - np.asarray(pose.com_world)
                momentum = np.asarray(inertia.angular_momentum_body_com)
                residual.extend((displacement_com - delta_c, (momentum - h_mid) * dt))
        # [INTRODUCED 2026-12-02T14:45:12+08:00]
        # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
        # FUNCTION: coordinate_articulated_planned_pose.evaluate_candidate
        # PURPOSE: Keep native hinge admissibility in the residual and evaluate every intended limb.
        # REASON: Use the same body transform for driven and directly executed end effectors.
        residual.extend((0.0, eulers[hinge][1], eulers[hinge][2]) for hinge in native_hinges)
        for limb, target in targets.items():
            if limb not in anchor_targets and target is None:
                continue
            endpoint = LIMB_TO_BONE_NAME[limb]
            hinge = parents[endpoint]
            upper = parents[hinge]
            is_hand = limb.startswith("hand")
            start, knee, ankle = (matrices[name].translation for name in (upper, hinge, endpoint))
            if limb in anchor_targets:
                anchor, offset = anchor_targets[limb]
                residual.append(tuple(matrices[endpoint] @ offset - anchor))
                # [INTRODUCED 2026-12-02T15:04:40+08:00]
                # TASK: 全身统一架构收敛 / 第二项收尾
                # FUNCTION: coordinate_articulated_planned_pose.evaluate_candidate
                # PURPOSE: Evaluate only declared position targets and keep direction residuals independent.
                # REASON: Match the residual rows without passing an absent target to Vector.
                if target is not None and target.world_xyz is not None:
                    anchored_preference.extend(Vector(target.world_xyz) - ankle)
            elif target is not None and target.world_xyz is not None:
                goal = Vector(target.world_xyz)
                if is_hand and target.position_space == "ROOT_LOCAL":
                    goal = Vector(root_position) + orientation @ (q_plan.conjugated() @ (goal - Vector(plan_root)))
                residual.append(tuple(ankle - goal))
            if target is not None and target.rotation_deg is not None:
                goal = Euler(tuple(math.radians(v) for v in target.rotation_deg), "XYZ").to_quaternion()
                if not is_hand:
                    # [MODIFIED 2026-12-03T00:42:00+08:00] TASK：全身统一架构收敛 / 5-3
                    # evaluate_candidate applies the world offset to the assembled neutral foot.
                    goal = goal @ neutral_arm_rotation @ rest_absolute[endpoint].to_quaternion()
                rotation_error = relative_angular_velocity(matrices[endpoint].to_quaternion(), goal, 1.0, frame="world")
                if not is_hand and limb in anchor_targets:
                    anchored_preference.extend(inertia_scale * rotation_error)
                else:
                    residual.append(tuple(rotation_error))
            if target is not None and target.pole_hint_world_xyz is not None:
                pole = Vector(target.pole_hint_world_xyz)
                if is_hand and target.position_space == "ROOT_LOCAL":
                    pole = Vector(root_position) + orientation @ (q_plan.conjugated() @ (pole - Vector(plan_root)))
                plane = (ankle - start).cross(pole - start)
                if plane.length <= 1e-8:
                    return None
                residual.append(((knee - start).dot(plane.normalized()),))
        residual = np.concatenate(residual)
        anchored_preference = np.asarray(anchored_preference, dtype=float)
        if not np.isfinite(residual).all() or not np.isfinite(anchored_preference).all():
            return None
        return residual, candidate, velocity, inertia, matrices, eulers, arm_world, anchored_preference

    # [INTRODUCED 2026-12-01T20:57:22+08:00] TASK 7D-4. coordinate_articulated_planned_pose.chart_coordinates
    # [UPDATED 2026-12-03T00:27:13+08:00]
    # TASK: 全身统一架构收敛 / 5-2
    # FUNCTION: coordinate_articulated_planned_pose.chart_coordinates
    # PURPOSE: Encode finite XYZ Euler coordinates as admitted coordinate increments.
    # REASON: Use the inverse of the finite candidate's coordinate addition.
    def chart_coordinates(values, bone, local_euler):
        for axis, index in variable_axes[bone]:
            values[index] = float(local_euler[axis]) - angles[bone][axis]

    # [INTRODUCED 2026-12-01T20:57:22+08:00] TASK 7D-4. coordinate_articulated_planned_pose.analytic_seed
    # Seed knee flexion with finite two-bone lengths, including at the straight-leg singularity.
    def analytic_seed(values, evaluated):
        trial = values.copy()
        matrices, eulers, arm_world = evaluated[4:7]
        for limb in ("foot_L", "foot_R"):
            target = targets[limb]
            upper, hinge, foot = chains[limb]
            hip, knee, ankle = (matrices[name].translation for name in (upper, hinge, foot))
            foot_rotation = matrices[foot].to_quaternion()
            if reference_only or limb not in anchor_targets:
                # [MODIFIED 2026-12-03T00:42:00+08:00] TASK：全身统一架构收敛 / 5-3
                # analytic_seed uses the same assembled world foot reference as evaluate_candidate.
                foot_rotation = (
                    Euler(
                        tuple(math.radians(v) for v in target.rotation_deg),
                        "XYZ",
                    ).to_quaternion()
                    @ neutral_arm_rotation
                    @ rest_absolute[foot].to_quaternion()
                )
            if limb in anchor_targets:
                anchor, offset = anchor_targets[limb]
                goal = anchor - foot_rotation @ offset
            else:
                goal = Vector(target.world_xyz)
            axis = goal - hip
            distance = axis.length
            # [UPDATED 2026-12-03T00:12:08+08:00]
            # TASK: 全身统一架构收敛 / 5-1
            # FUNCTION: coordinate_articulated_planned_pose.analytic_seed
            # PURPOSE: Read both link lengths from the sampled rest bones.
            # REASON: Use the same static lengths as the segment geometry.
            l1 = pose.bone_rest_lengths[upper]
            l2 = pose.bone_rest_lengths[hinge]
            # [INTRODUCED 2026-12-02T16:24:41+08:00]
            # TASK: 全身统一架构收敛 / 3-3
            # FUNCTION: coordinate_articulated_planned_pose.analytic_seed
            # PURPOSE: Use shared hinge reach for the existing geometric initializer.
            # REASON: An infeasible radial interval discards this seed and leaves the full candidate search in control.
            native_x_limits = native_hinge_limits.get(hinge) if native_hinge_limits is not None else None
            try:
                min_reach, max_reach = compute_two_bone_reach_bounds(l1, l2, limits[hinge], native_x_limits)
            except ValueError:
                continue
            if distance <= 1e-6 or distance < min_reach - 1e-7 or distance > max_reach + 1e-7:
                continue
            direction = axis.normalized()
            axis_x = matrices[hinge].to_3x3().col[0].normalized()
            bend_hint = (Vector(target.pole_hint_world_xyz) - hip
                         if target.pole_hint_world_xyz is not None else knee - hip)
            bend = bend_hint - direction * bend_hint.dot(direction)
            if bend.length <= 1e-6:
                bend = axis_x.cross(direction)
            if bend.length <= 1e-6:
                continue
            bend.normalize()
            along = (l1*l1 - l2*l2 + distance*distance) / (2.0 * distance)
            height2 = l1*l1 - along*along
            if height2 < -1e-7:
                continue
            knee = hip + along * direction + math.sqrt(max(0.0, height2)) * bend
            theta = math.acos(max(-1.0, min(1.0, (distance*distance - l1*l1 - l2*l2) / (2*l1*l2))))
            if -theta < limits[hinge].min_rad[0]:
                continue
            normal = direction.cross(bend).normalized()
            upper_y = (knee - hip).normalized()
            # With negative local X at the knee, the bend fixes the native hinge frame.
            upper_rot = Matrix((normal, upper_y, normal.cross(upper_y))).transposed().to_quaternion()
            hinge_local = Quaternion((1.0, 0.0, 0.0), -theta)
            parent_rest = matrices[parents[upper]] @ rest_matrices[upper]
            upper_local = parent_rest.to_quaternion().inverted() @ upper_rot
            hinge_rotation = upper_rot @ rest_matrices[hinge].to_quaternion() @ hinge_local
            foot_local = (hinge_rotation @ rest_matrices[foot].to_quaternion()).inverted() @ foot_rotation
            for bone, rotation in ((upper, upper_local), (hinge, hinge_local), (foot, foot_local)):
                local_euler = rotation.to_euler("XYZ")
                chart_coordinates(trial, bone, local_euler)
        return trial

    # [INTRODUCED 2026-12-01T20:57:22+08:00] TASK 7D-4. coordinate_articulated_planned_pose
    # Search the shared finite pose domain; only a verified iterate is dispatched.
    initial = evaluate_candidate(reference, initial=True)
    if initial is None:
        raise ValueError("ARTICULATED_INFEASIBLE: authored finite initializer has no valid geometry")
    u = reference.copy()
    for bone, local in initial[5].items():
        chart_coordinates(u, bone, local)
    evaluated = evaluate_candidate(u)
    seed = analytic_seed(u, initial)
    seeded = evaluate_candidate(seed)
    if seeded is not None and (evaluated is None or np.linalg.norm(seeded[0]/scales) < np.linalg.norm(evaluated[0]/scales)):
        u, evaluated = seed, seeded
    if evaluated is None:
        raise ValueError("ARTICULATED_INFEASIBLE: finite initializer outside ROM after projection")

    rank = 0
    iterations = 0
    termination = "iteration_budget"
    # [INTRODUCED 2026-12-01T20:57:22+08:00] TASK 7D-4. coordinate_articulated_planned_pose.residual_norms
    # Keep convergence in the same original-unit block norms as final verification.
    def residual_norms(values):
        return np.asarray([np.linalg.norm(values[a:b]) for a, b in zip(boundaries, boundaries[1:])])

    authored_head = (
        q_plan
        @ root_to_armature.to_quaternion()
        @ rest_matrices["root"].to_quaternion()
    )
    for bone in ("pelvis", "spine", "neck", "head"):
        local = Euler(tuple(math.radians(value) for value in getattr(planned, fields[bone])), "XYZ")
        authored_head = authored_head @ rest_matrices[bone].to_quaternion() @ local.to_quaternion()
    authored_head.normalize()
    # [INTRODUCED 2026-12-02T14:51:56+08:00]
    # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Include contact-limb intent in the existing soft preference and line search.
    # REASON: Exact contact and dynamic residuals keep their priority and convergence standards.
    for iteration in range(64):
        f = evaluated[0]
        anchored_error = evaluated[7]
        feasible = bool(np.all(residual_norms(f) <= tolerances))
        if feasible and not anchored_error.size and np.linalg.norm(weights * (reference - u)) <= 1e-9:
            termination = "finite_constraints_satisfied"
            break
        jacobian = np.zeros((len(f), len(u)))
        directions = np.zeros(len(u), dtype=int)
        head_jacobian = np.zeros((3, len(u)))
        anchored_jacobian = np.zeros((len(anchored_error), len(u)))
        current_head = evaluated[4]["head"].to_quaternion()
        head_error = np.asarray(tuple(relative_angular_velocity(
            current_head, authored_head, 1.0, frame="world",
        )))
        for index in range(len(u)):
            shift = np.zeros(len(u))
            shift[index] = 1e-4
            minus, plus = evaluate_candidate(u - shift), evaluate_candidate(u + shift)
            if minus is not None and plus is not None:
                jacobian[:, index] = (plus[0] - minus[0]) / (2e-4)
            elif plus is not None:
                directions[index] = 1
                jacobian[:, index] = (plus[0] - f) / 1e-4
            elif minus is not None:
                directions[index] = -1
                jacobian[:, index] = (f - minus[0]) / 1e-4
            else:
                directions[index] = 2
            if plus is not None or minus is not None:
                # [UPDATED 2026-12-03T14:06:18+08:00] TASK: 全身统一架构收敛 / 5-4
                # coordinate_articulated_planned_pose differences the head error itself
                # with the sign required by the existing reference step.
                spacing = (
                    2e-4 if minus is not None and plus is not None
                    else 1e-4
                )

                prior_head_error = (
                    np.asarray(tuple(relative_angular_velocity(
                        minus[4]["head"].to_quaternion(),
                        authored_head,
                        1.0,
                        frame="world",
                    )))
                    if minus is not None
                    else head_error
                )

                after_head_error = (
                    np.asarray(tuple(relative_angular_velocity(
                        plus[4]["head"].to_quaternion(),
                        authored_head,
                        1.0,
                        frame="world",
                    )))
                    if plus is not None
                    else head_error
                )

                head_jacobian[:, index] = (
                    prior_head_error - after_head_error
                ) / spacing

                prior = minus[7] if minus is not None else anchored_error
                after = plus[7] if plus is not None else anchored_error
                anchored_jacobian[:, index] = (prior - after) / spacing
        # [UPDATED 2026-12-03T14:06:18+08:00] TASK: 全身统一架构收敛 / 5-4
        # coordinate_articulated_planned_pose maps the candidate CoM derivatives
        # into the current finite coordinates for the available solve directions.
        if constrained_interval:
            _, _, _, candidate_com_columns = compute_body_geometric_jacobians(
                evaluated[1], mass_distribution,
            )

            candidate_basis = basis.copy()

            phi = np.asarray(u[3:6], dtype=float)
            phi_x, phi_y, phi_z = phi
            skew_phi = np.asarray((
                (0.0, -phi_z, phi_y),
                (phi_z, 0.0, -phi_x),
                (-phi_y, phi_x, 0.0),
            ), dtype=float)

            theta_sq = float(phi @ phi)

            if theta_sq < 1e-8:
                coefficient_a = (
                    0.5 - theta_sq / 24.0
                    + theta_sq * theta_sq / 720.0
                )
                coefficient_b = (
                    1.0 / 6.0 - theta_sq / 120.0
                    + theta_sq * theta_sq / 5040.0
                )
            else:
                theta = math.sqrt(theta_sq)
                coefficient_a = (
                    (1.0 - math.cos(theta)) / theta_sq
                )
                coefficient_b = (
                    (theta - math.sin(theta))
                    / (theta_sq * theta)
                )

            candidate_basis[3:6, 3:6] = (
                np.eye(3, dtype=float)
                + coefficient_a * skew_phi
                + coefficient_b * (skew_phi @ skew_phi)
            )

            for bone, axes in variable_axes.items():
                local = evaluated[5][bone]

                rx_t = Matrix.Rotation(
                    local[0], 3, "X",
                ).transposed()
                ry_t = Matrix.Rotation(
                    local[1], 3, "Y",
                ).transposed()

                euler_to_tangent = np.asarray((
                    (1.0, 0.0, 0.0),
                    tuple(rx_t @ Vector((0.0, 1.0, 0.0))),
                    tuple(rx_t @ ry_t @ Vector((0.0, 0.0, 1.0))),
                ), dtype=float).T

                row = columns.index(("JOINT_ROTATION", bone, "X"))

                for axis, index in axes:
                    candidate_basis[row:row + 3, index] = (
                        euler_to_tangent[:, axis]
                    )

            candidate_com_jacobian = (
                np.asarray(candidate_com_columns, dtype=float).T
                @ candidate_basis
            )

            available = directions != 2

            jacobian[:3, available] = (
                candidate_com_jacobian[:, available]
            )
        free = directions != 2
        step = np.zeros_like(u)
        for _ in range(len(u)):
            if not np.any(free):
                break
            matrix = jacobian[:, free] / scales[:, None]
            d_ref = reference[free] - u[free]
            # Consider the world head intent in the same angular scale as the joint reference.
            # Equality correction still has priority over this soft reference.
            preference_map = np.vstack((
                np.diag(weights[free]), inertia_scale * head_jacobian[:, free], anchored_jacobian[:, free],
            ))
            preference = np.concatenate((weights[free] * d_ref, inertia_scale * head_error, anchored_error))
            reference_step, _, _, _ = np.linalg.lstsq(preference_map, preference, rcond=1e-10)
            correction, _, rank, _ = np.linalg.lstsq(
                matrix / weights[free], -f / scales - matrix @ reference_step, rcond=1e-10,
            )
            step[free] = reference_step + correction / weights[free]
            outward = free & (directions != 0) & (directions * step < 0)
            if not np.any(outward):
                break
            step[outward] = 0.0
            free[outward] = False
        error = np.linalg.norm(f/scales)
        distance = np.linalg.norm(np.concatenate((weights*(u-reference), inertia_scale * head_error, anchored_error)))
        for halving in range(16):
            trial = u + step * (0.5 ** halving)
            candidate = evaluate_candidate(trial)
            if candidate is None:
                continue
            trial_feasible = np.all(residual_norms(candidate[0]) <= tolerances)
            trial_head = candidate[4]["head"].to_quaternion()
            trial_head_error = relative_angular_velocity(trial_head, authored_head, 1.0, frame="world")
            trial_distance = np.linalg.norm(np.concatenate((
                weights*(trial-reference), inertia_scale * np.asarray(tuple(trial_head_error)), candidate[7],
            )))
            if ((feasible and trial_feasible and trial_distance < distance)
                    or (not feasible and np.linalg.norm(candidate[0]/scales) < error)):
                u, evaluated = trial, candidate
                break
        else:
            termination = "finite_constraints_satisfied" if feasible else "no_improving_feasible_step"
            break
        iterations = iteration + 1
    raw_residual, candidate_pose, candidate_velocity, candidate_inertia, candidate_world, eulers, _ = evaluated[:7]
    residuals = {}
    start = 0
    failures = {}
    for name, tolerance, _ in specs:
        stop = start + (1 if name.endswith("_pole_plane") else 3)
        residuals[name] = float(np.linalg.norm(raw_residual[start:stop]))
        if residuals[name] > tolerance:
            failures[name] = residuals[name]
        start = stop
    if failures:
        raise ValueError(f"ARTICULATED_INFEASIBLE: {termination}; iterations={iterations}; finite residuals={residuals!r}")
    termination = "finite_constraints_satisfied"
    validation = joint_model.validate_rotations(
        {bone: values for bone, values in eulers.items() if bone != "pelvis"},
        in_degrees=False,
        tolerance_deg=math.degrees(ROM_CANDIDATE_TOLERANCE_RAD),
    )
    if not validation.is_valid:
        raise ValueError(f"ARTICULATED_INFEASIBLE: candidate ROM violations {validation.violations!r}")
    root_position, orientation = candidate_pose.root_position, candidate_pose.root_orientation_quat
    pelvis_location = tuple(linear_pelvis + u[6:9])
    candidate_degrees = {bone: tuple(math.degrees(value) for value in local) for bone, local in eulers.items()}
    # [INTRODUCED 2026-12-02T14:45:12+08:00]
    # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Derive direct joint commands and native chain commands from the same final snapshot.
    # REASON: Shoulder and all other independently writable joints use the existing FK command map.
    fk = {bone: values for bone, values in candidate_degrees.items()
          if bone not in fields and bone not in native_bones}
    remapped = {}
    controller_targets = {}
    for limb, (upper, hinge, endpoint) in chains.items():
        target = targets[limb]
        start = candidate_world[upper].translation
        joint = candidate_world[hinge].translation
        candidate_endpoint = candidate_world[endpoint].translation
        if limb.startswith("hand"):
            axis = candidate_endpoint - start
            if not all(math.isfinite(value) for value in (*start, *joint, *candidate_endpoint)) or axis.length <= 1e-6:
                raise ValueError(f"ARTICULATED_INFEASIBLE: invalid finite {limb} chain axis")
            axis_unit = axis.normalized()
            radial = joint - start
            bend = radial - radial.dot(axis_unit) * axis_unit
            pole = joint
            if bend.length <= 1e-6:
                # At full extension the candidate's hinge axis still defines its bend plane.
                hinge_axis = candidate_world[hinge].to_3x3() @ Vector((1.0, 0.0, 0.0))
                bend = -radial.length * hinge_axis.cross(axis_unit)
                if bend.length <= 1e-6:
                    raise ValueError(f"ARTICULATED_INFEASIBLE: degenerate finite {limb} Pole plane")
                pole = joint + bend
            pole = tuple(pole)
            rotation = tuple(math.degrees(value) for value in candidate_world[endpoint].to_euler("XYZ"))
            if not all(math.isfinite(value) for value in (*pole, *rotation)):
                raise ValueError(f"ARTICULATED_INFEASIBLE: non-finite {limb} execution target")
            command = target if target is not None else PlannedHandTarget(tuple(candidate_endpoint))
            target = replace(command, world_xyz=tuple(candidate_endpoint), rotation_deg=rotation,
                             pole_hint_world_xyz=pole, position_space="WORLD", enabled=True, weight=1.0)
        else:
            axis = candidate_endpoint - start
            if axis.length <= 1e-6:
                raise ValueError(f"ARTICULATED_INFEASIBLE: degenerate {limb} final chain")
            axis_unit = axis.normalized()
            radial = joint - start
            bend = radial - radial.dot(axis_unit) * axis_unit
            if bend.length <= 1e-6:
                hinge_axis = candidate_world[hinge].to_3x3().col[0]
                pole = joint + radial.length * hinge_axis.cross(axis_unit).normalized()
            else:
                pole = joint
                if target.pole_hint_world_xyz is not None and bend.dot(Vector(target.pole_hint_world_xyz) - start) <= 0.0:
                    raise ValueError(f"ARTICULATED_INFEASIBLE: {limb} Pole selects opposite flexion")
            pole = tuple(pole)
            # [MODIFIED 2026-12-03T00:42:00+08:00] TASK：全身统一架构收敛 / 5-3
            # coordinate_articulated_planned_pose sends the candidate foot orientation to native world-space IK.
            rotation = tuple(math.degrees(value) for value in candidate_world[endpoint].to_euler("XYZ"))
            anchor = tuple(anchor_targets[limb][0]) if limb in anchor_targets else None
            target = replace(target, world_xyz=tuple(candidate_endpoint), rotation_deg=rotation,
                             pole_hint_world_xyz=pole, contact_anchor_world_xyz=anchor)
        remapped[limb] = target
        controller_targets[limb] = {
            "mode": "NATIVE_TWO_BONE_IK",
            "endpoint_world_xyz": tuple(target.world_xyz),
            "contact_anchor_world_xyz": getattr(target, "contact_anchor_world_xyz", None),
            "rotation_deg": rotation,
            "pole_world_xyz": pole,
            "weight": 1.0,
            "candidate_endpoint_world_xyz": tuple(candidate_endpoint),
            "candidate_hinge_world_xyz": tuple(joint),
            "candidate_joint_rotations_rad": {name: eulers[name] for name in (upper, hinge, endpoint)},
        }

    effective = replace(
        planned, root_position=root_position, root_orientation_quat_world=orientation,
        pelvis_location=pelvis_location, fk_joint_rotations_deg=fk,
        **{field: candidate_degrees[bone] for bone, field in fields.items()}, **remapped,
    )
    # [UPDATED 2026-12-03T14:06:18+08:00] TASK: 全身统一架构收敛 / 5-4
    # coordinate_articulated_planned_pose preserves the source linear increment
    # separately from the finite joint rotations returned in the feedback.
    linear_geometric = basis @ u
    geometric = linear_geometric.copy()
    geometric_reference = basis @ reference
    for bone in eulers:
        row = columns.index(("JOINT_ROTATION", bone, "X"))
        geometric[row:row + 3] = tuple(relative_angular_velocity(
            source_rotations[bone], Euler(eulers[bone], "XYZ").to_quaternion(), 1.0, frame="local",
        ))
    # [INTRODUCED 2026-12-01T23:43:39+08:00]
    # TASK: 全身统一架构收敛 / 初始化与连续帧统一求解生命周期
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Report modeled first-frame geometry separately from measured interval quantities.
    # REASON: Downstream feedback and reference history must retain their own provenance.
    evidence = {
        "target_frame": planned.frame,
        "columns": columns,
        "geometric_increment": tuple(float(x) for x in geometric),
        "reference_generalized_increment": tuple(float(x) for x in geometric_reference),
        "direct_control_bones": ("CharacterRoot", *fields, *fk),
        "ik_reserved_bones": tuple(bone for bone in candidate_degrees if bone in native_bones),
        "candidate_pose": candidate_pose,
        "ik_controller_targets": controller_targets,
        "constraint_rank": int(rank),
        "constraint_residuals": residuals,
        "iterations": iterations,
        "termination_reason": termination,
        "candidate_root_position": root_position,
        "candidate_root_orientation": orientation,
        "candidate_rom_valid": True,
    }
    if initializing:
        evidence.update(
            solve_phase="INITIAL_CONFIGURATION",
            finite_candidate_com_world=candidate_pose.com_world,
            finite_candidate_segment_positions=candidate_pose.segment_positions,
            finite_candidate_segment_orientations=candidate_pose.segment_orientations,
        )
    # [INTRODUCED 2026-12-02T13:37:11+08:00]
    # TASK: 全身统一架构收敛 / Bridge 多重生产路径与控制权收敛
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Publish finite candidate data and optional dynamics targets.
    # REASON: Keep reconstructed reference state separate from production evidence.
    elif reference_only:
        evidence["reference_state"] = (candidate_pose, candidate_velocity, candidate_inertia)
    else:
        candidate_displacement = np.asarray(candidate_pose.com_world) - np.asarray(pose.com_world)
        # [UPDATED 2026-12-03T14:06:18+08:00] TASK: 全身统一架构收敛 / 5-4
        # coordinate_articulated_planned_pose pairs the source CoM and momentum maps
        # with the source linear increment so both predictions expand about the same pose.
        evidence.update(
            source_frame=pose.frame,
            linear_com_displacement=tuple(jc @ linear_geometric),
            candidate_com_displacement=tuple(float(x) for x in candidate_displacement),
            candidate_average_angular_momentum=tuple(candidate_inertia.angular_momentum_body_com),
            finite_candidate_com_world=candidate_pose.com_world,
            finite_candidate_com_velocity_world=candidate_velocity.com_linear_velocity,
            finite_candidate_segment_positions=candidate_pose.segment_positions,
            finite_candidate_segment_orientations=candidate_pose.segment_orientations,
            finite_candidate_segment_linear_velocities=candidate_velocity.segment_linear_velocities,
            finite_candidate_segment_angular_velocities=candidate_velocity.segment_angular_velocities,
            finite_candidate_angular_momentum=candidate_inertia.angular_momentum_body_com,
        )
        if constrained_interval:
            evidence.update(
                linear_angular_momentum=tuple((ah @ linear_geometric) / dt),
                target_com_displacement=tuple(float(x) for x in delta_c),
                target_average_angular_momentum=tuple(float(x) for x in h_mid),
            )
    return effective, evidence


# =============================================================================
# 3. Unified Single-Frame 6-Phase Pipeline Executor
# =============================================================================

@dataclass
class BridgeExecutionResult:
    """Full execution output produced by `KinematicBridgeExecutor.execute_frame`."""
    success: bool
    frame: int
    wbc_result: WholeBodyControlResult
    motion_state: MotionState
    unmet_constraints: List[UnmetConstraint]
    tracking_errors: Dict[str, float]
    rom_violations: Dict[str, Any]
    com_world: Tuple[float, float, float]
    support_type: str
    inertia_state: Optional[WholeBodyInertiaState] = None
    contact_geometry_errors: Dict[str, GeometricConstraintResult] = field(default_factory=dict)
    multi_contact: Optional[MultiContactState] = None
    body_motion_state: Optional[BodyMotionState] = None
    dynamics_telemetry: Optional[ClosedLoopFrameTelemetry] = None
    dynamics_motion_target: Optional[DynamicsMotionTarget] = None
    dynamics_feedback_state: Optional[ForwardDynamicsState] = None
    dynamics_bootstrap: bool = False
    # [INTRODUCED 2026-12-02T13:40:12+08:00]
    # TASK: 全身统一架构收敛 / Bridge 多重生产路径与控制权收敛
    # FUNCTION: BridgeExecutionResult.articulated_coordination
    # PURPOSE: Expose candidate and verified actual IK data on every production result.
    # REASON: Keep the optional field default for external result construction.
    articulated_coordination: Optional[Dict[str, Any]] = None


class KinematicBridgeExecutor:
    """Executes the strict 6-phase single-frame motion pipeline via WholeBodyController."""

    # [INTRODUCED 2026-11-30T16:28:34+08:00]
    # TASK: 7D-5
    # FUNCTION: KinematicBridgeExecutor
    # PURPOSE: Reuse mathematical reconstruction for the independent reference.
    # REASON: Keep reference evaluation distinct from the one dispatched coordination call.
    _reconstruct_reference = staticmethod(coordinate_articulated_planned_pose)

    def __init__(
        self,
        armature_obj: bpy.types.Object,
        root_obj: Optional[bpy.types.Object] = None,
        controller: Optional[WholeBodyController] = None,
        kinematics_tracker: Optional[BodyKinematicsTracker] = None,
        inertia_model: Optional[BodyInertiaModel] = None,
        environment: Optional[EnvironmentQuery] = None,
        surfaces: Optional[Sequence[Any]] = None,
        default_fps: float = 24.0,
        dynamics_config: Optional[ClosedLoopControllerConfig] = None,
        enable_articulated_coordination: bool = False,
        # [INTRODUCED 2026-11-30T14:58:43+08:00]
        # TASK: 7D-5
        # FUNCTION: KinematicBridgeExecutor.__init__
        # PURPOSE: Expose the environment friction mode.
        # REASON: Preserve the default whitebox contract.
        enable_environment_friction: bool = False,
        *,
        sequence_initial_state: Optional[MotionState] = None,
    ) -> None:
        """Create the executor and wire its controller and tracker.

        sequence_initial_state initializes the sequence through the default
        controller's constructor. An injected controller is reused as supplied.
        """
        # [INTRODUCED 2026-11-28T21:33:34+08:00]
        # TASK: 7C-4
        # FUNCTION: KinematicBridgeExecutor.__init__.dynamics_config
        # PURPOSE: Validate the optional controller config and initialize causal source admission.
        # REASON: Keep the last measured source local to this executor.
        # [INTRODUCED 2026-12-02T13:38:13+08:00]
        # TASK: 全身统一架构收敛 / Bridge 多重生产路径与控制权收敛
        # FUNCTION: KinematicBridgeExecutor.__init__
        # PURPOSE: Keep the former switch as a compatibility input and store one actual frame source.
        # REASON: Every production frame uses coordination, with physical state populated only when configured.
        if type(enable_articulated_coordination) is not bool:
            raise ValueError("enable_articulated_coordination must be bool")
        self.enable_articulated_coordination = enable_articulated_coordination
        if dynamics_config is not None and not isinstance(dynamics_config, ClosedLoopControllerConfig):
            raise TypeError("dynamics_config must be a ClosedLoopControllerConfig or None")
        self.dynamics_config = dynamics_config
        self.enable_environment_friction = enable_environment_friction
        self._last_dynamics_source: Optional[Tuple[
            BodyMotionState, Optional[ForwardDynamicsState], Tuple[ContactConstraintSpec, ...],
            WholeBodyInertiaState, Optional[ClosedLoopFrameTelemetry],
        ]] = None
        self._dynamics_requires_reinitialization = False
        # [INTRODUCED 2026-11-28T22:19:49+08:00]
        # TASK: 7C-4 FIX-1 / BUG-02
        # FUNCTION: BUG-02 KinematicBridgeExecutor.__init__.committed_root_rotation_encoding
        # PURPOSE: Record which Root rotation representation the frame commit published.
        # REASON: Keep sequence identity independent of mutable scene properties and animation data.
        self._committed_root_rotation_encoding: Optional[str] = None
        self.armature_obj = armature_obj
        self.root_obj = _resolve_rig_root(armature_obj, root_obj)
        # [UPDATED 2026-12-02T21:44:51+08:00]
        # TASK: 全身统一架构收敛 / 4-2
        # FUNCTION: KinematicBridgeExecutor.__init__
        # PURPOSE: Forward sequence initialization data to the default WBC.
        # REASON: Keep scene initialization in WBC and reuse an injected controller.
        self.controller = controller or WholeBodyController(
            armature_obj=self.armature_obj,
            root_obj=self.root_obj,
            sequence_initial_state=sequence_initial_state,
        )
        # [INTRODUCED 2026-12-02T13:38:13+08:00]
        # TASK: 全身统一架构收敛 / Bridge 多重生产路径与控制权收敛
        # FUNCTION: KinematicBridgeExecutor.__init__
        # PURPOSE: Bind Controller and Tracker to the same rig and joint model.
        # REASON: All Bridge frames use the same articulated geometry and mass contract.
        if (
            self.controller.armature_obj != self.armature_obj or self.controller.root_obj != self.root_obj
            or (kinematics_tracker is not None and (
                kinematics_tracker.armature_obj != self.armature_obj
                or kinematics_tracker.root_obj != self.root_obj
                or kinematics_tracker.joint_model != self.controller.joint_model
            ))
        ):
            raise ValueError("Articulated coordination requires the same controller and Tracker rig and joint model")
        # [INTRODUCED 2026-12-02T20:48:47+08:00]
        # TASK: 全身统一架构收敛 / 3-9
        # FUNCTION: KinematicBridgeExecutor.__init__
        # PURPOSE: Bind the accepted tracker to the controller's joint model reference.
        # REASON: Preserve tracker history and share the exact model object after the existing checks.
        if kinematics_tracker is None:
            self.kinematics_tracker = BodyKinematicsTracker(
                armature_obj=self.armature_obj,
                root_obj=self.root_obj,
                mass_distribution=self.controller.mass_distribution,
                joint_model=self.controller.joint_model,
            )
        else:
            kinematics_tracker.joint_model = self.controller.joint_model
            self.kinematics_tracker = kinematics_tracker
        self.inertia_model = inertia_model or DEFAULT_15_SEGMENT_INERTIA_MODEL
        self.environment = environment or EnvironmentQuery()
        self.surfaces = surfaces
        self.default_fps = float(default_fps)
        self._last_time_sec: Optional[float] = None
        self._last_frame: Optional[int] = None
        self.last_multi_contact: Optional[MultiContactState] = None
        self.last_active_limb_targets: Optional[Dict[str, Dict[str, Any]]] = None
        # [INTRODUCED 2026-11-30T16:28:34+08:00]
        # TASK: 7D-5
        # FUNCTION: KinematicBridgeExecutor.__init__
        # PURPOSE: Store causal reference history separately from measured feedback.
        # REASON: Keep the articulated source tuple and its interval untouched.
        self._reference_history: Tuple[Tuple[BodyPoseSnapshot, BodyVelocityState, WholeBodyInertiaState], ...] = ()
        self._reference_bootstrap_frame: Optional[int] = None

    def reset(self) -> None:
        """Explicitly discard sequence history without resetting the physical rig.

        Clear committed frame, time, contact, reference and source history together
        with the existing tracker cache. The scene, controller configuration and
        animation data remain unchanged.

        This is not an action-transition or normal sequence-completion operation.
        An existing recovery requirement remains in force after this reset.
        """
        # [UPDATED 2026-12-03T20:54:58+08:00] TASK: 全身统一架构收敛 / 6-4
        # KinematicBridgeExecutor.reset verifies both histories are empty and restores both on failure.
        tracker = self.kinematics_tracker
        tracker_original = tracker._capture_history_state(for_reset=True)
        bridge_original = self._capture_frame_history()
        # [INTRODUCED 2026-11-28T22:19:49+08:00]
        # TASK: 7C-4 FIX-1 / BUG-02
        # FUNCTION: BUG-02 KinematicBridgeExecutor.reset.root_rotation_encoding
        # PURPOSE: Clear the committed encoding when the frame sequence is reset.
        # REASON: Start a new encoding history while retaining the dynamics recovery gate.
        # [INTRODUCED 2026-12-02T13:38:13+08:00]
        # TASK: 全身统一架构收敛 / Bridge 多重生产路径与控制权收敛
        # FUNCTION: KinematicBridgeExecutor.reset
        # PURPOSE: Clear the common committed source and independent reference history with the sequence.
        # REASON: Kinematic and dynamic intervals share the same state lifetime.
        cleared = dict.fromkeys(bridge_original)
        # [INTRODUCED 2026-11-30T16:28:34+08:00]
        # TASK: 7D-5
        # FUNCTION: KinematicBridgeExecutor.reset
        # PURPOSE: Reset the independent reference with the frame sequence.
        # REASON: Avoid using reference derivatives across resets.
        cleared["_reference_history"] = ()
        try:
            tracker.reset()
            for field, value in cleared.items():
                setattr(self, field, value)
            tracker._verify_history_state(tracker_original, expect_empty=True)
            self._verify_frame_history(cleared)
        except BaseException as reset_error:
            # [UPDATED 2026-12-03T21:07:54+08:00] TASK6-5: KinematicBridgeExecutor.reset reuses
            # joint history recovery so reset and transaction rollback verify the same owners.
            try:
                self._restore_publication_history(tracker_original, bridge_original)
            except BaseException as recovery_error:
                self._dynamics_requires_reinitialization = True
                raise BaseExceptionGroup(
                    "Tracker and Bridge reset recovery failed", [reset_error, recovery_error],
                ) from None
            raise

    # [INTRODUCED 2026-12-03T20:54:58+08:00] TASK: 全身统一架构收敛 / 6-4
    # _capture_frame_history records the eight original Bridge values for call-local recovery.
    def _capture_frame_history(self) -> Dict[str, Any]:
        return {
            "_last_frame": self._last_frame,
            "_last_time_sec": self._last_time_sec,
            "last_multi_contact": self.last_multi_contact,
            "last_active_limb_targets": self.last_active_limb_targets,
            "_last_dynamics_source": self._last_dynamics_source,
            "_reference_history": self._reference_history,
            "_reference_bootstrap_frame": self._reference_bootstrap_frame,
            "_committed_root_rotation_encoding": self._committed_root_rotation_encoding,
        }

    # [INTRODUCED 2026-12-03T20:54:58+08:00] TASK: 全身统一架构收敛 / 6-4
    # _restore_frame_history reinstates the original Bridge references after a failed publication or reset.
    def _restore_frame_history(self, original: Dict[str, Any]) -> None:
        for field, value in original.items():
            setattr(self, field, value)

    # [INTRODUCED 2026-12-03T20:54:58+08:00] TASK: 全身统一架构收敛 / 6-4
    # _verify_frame_history checks scalars by value and history objects by identity to prove the expected state.
    def _verify_frame_history(self, expected: Dict[str, Any]) -> None:
        for field, value in expected.items():
            current = getattr(self, field)
            if field in ("_last_frame", "_last_time_sec", "_reference_bootstrap_frame", "_committed_root_rotation_encoding"):
                matches = current == value
            else:
                matches = current is value
            if not matches:
                raise RuntimeError(f"Bridge history verification failed: {field}")

    # [INTRODUCED 2026-12-03T21:07:54+08:00] TASK6-5: _restore_publication_history restores and
    # verifies each owner's original history independently for transaction rollback and reset.
    def _restore_publication_history(
        self, tracker_original: Dict[str, Any], bridge_original: Dict[str, Any],
    ) -> None:
        tracker = self.kinematics_tracker
        recovery_errors = []
        for operation, original in (
            (tracker._restore_history_state, tracker_original),
            (self._restore_frame_history, bridge_original),
            (tracker._verify_history_state, tracker_original),
            (self._verify_frame_history, bridge_original),
        ):
            try:
                operation(original)
            except BaseException as recovery_error:
                recovery_errors.append(recovery_error)
        if recovery_errors:
            raise BaseExceptionGroup("Tracker and Bridge history recovery failed", recovery_errors)

    # [INTRODUCED 2026-12-03T20:54:58+08:00] TASK: 全身统一架构收敛 / 6-4
    # _prepare_frame_history assembles the complete next history from already prepared results
    # so reference tuple construction and checks finish before Tracker starts publishing.
    def _prepare_frame_history(
        self,
        execution_result: BridgeExecutionResult,
        kin_result: BodyMotionState,
        active_limb_targets: Dict[str, Dict[str, Any]],
        next_source: Tuple[
            BodyMotionState, Optional[ForwardDynamicsState], Tuple[ContactConstraintSpec, ...],
            WholeBodyInertiaState, Optional[ClosedLoopFrameTelemetry],
        ],
        next_reference: Optional[Tuple[BodyPoseSnapshot, BodyVelocityState, WholeBodyInertiaState]],
        root_encoding: str,
        frame: int,
        time_sec_f: float,
        *,
        initializing: bool,
    ) -> Dict[str, Any]:
        if next_source[0] is not kin_result or execution_result.body_motion_state is not kin_result:
            raise RuntimeError("Bridge history requires a shared actual motion state")
        multi_contact = execution_result.multi_contact
        if multi_contact is None or multi_contact.frame != frame or multi_contact.time_sec != time_sec_f:
            raise RuntimeError("Bridge history requires actual contacts for the frame being published")

        # [INTRODUCED 2026-12-02T13:38:13+08:00]
        # TASK: 全身统一架构收敛 / Bridge 多重生产路径与控制权收敛
        # FUNCTION: KinematicBridgeExecutor.execute_frame
        # PURPOSE: Publish the mathematical reference alongside the verified actual source.
        # REASON: Keep reference endpoints distinct and preserve the original midpoint extrapolation history.
        reference_history = self._reference_history
        bootstrap_frame = self._reference_bootstrap_frame
        if initializing:
            reference_history = (next_reference,)
            bootstrap_frame = frame
        elif next_reference is not None:
            reference_history = (*reference_history[-1:], next_reference)
        # [INTRODUCED 2026-11-28T22:19:49+08:00]
        # TASK: 7C-4 FIX-1 / BUG-02
        # FUNCTION: BUG-02 KinematicBridgeExecutor.execute_frame.publish_root_rotation_encoding
        # PURPOSE: Publish the encoding with the other Bridge frame metadata.
        # REASON: Preserve the previous encoding across failures.
        return {
            "_last_frame": frame,
            "_last_time_sec": time_sec_f,
            "last_multi_contact": multi_contact,
            "last_active_limb_targets": active_limb_targets,
            "_last_dynamics_source": next_source,
            "_reference_history": reference_history,
            "_reference_bootstrap_frame": bootstrap_frame,
            "_committed_root_rotation_encoding": root_encoding,
        }

    # [INTRODUCED 2026-12-03T20:54:58+08:00] TASK: 全身统一架构收敛 / 6-4
    # _publish_frame_history publishes and verifies both histories from precomputed data.
    # [UPDATED 2026-12-03T21:07:54+08:00] TASK6-5: _publish_frame_history consumes the prepared
    # history so the Layer 1 coordinator can own recovery until logical commit.
    def _publish_frame_history(
        self,
        kin_result: BodyMotionState,
        effective_dt: float,
        next_history: Dict[str, Any],
    ) -> None:
        tracker = self.kinematics_tracker
        tracker.update(
            snapshot=kin_result.pose,
            dt=effective_dt,
            commit=True,
            precomputed_state=kin_result,
        )
        for field, value in next_history.items():
            setattr(self, field, value)
        tracker._verify_committed_predecessor(kin_result)
        self._verify_frame_history(next_history)

    def execute_frame(
        self,
        planned: KinematicPlannedPose,
        keyframe: bool = True,
        enforce_rom_clamping: bool = False,
        dt: Optional[float] = None,
    ) -> BridgeExecutionResult:
        """Run the single coordinated frame pipeline.

        enforce_rom_clamping remains an accepted argument for callers. The
        coordinator supplies the ROM-valid candidate and WBC validates it.
        """
        arm = self.armature_obj
        root = self.root_obj
        frame = planned.frame

        # ---------------------------------------------------------------------
        # Time Step Resolution & Validation
        # ---------------------------------------------------------------------
        # [INTRODUCED 2026-11-27T21:05:10+08:00]
        # FUNCTION: KinematicBridgeExecutor.execute_frame.timing_admission_validation
        # PURPOSE: Reject invalid frame/time ordering before WBC and enforce a single unified finite and > 1e-9s validity gate on the final resolved effective_dt across all timestep sources.
        # REASON: TASK 12-B BUG-04
        if isinstance(frame, bool) or not isinstance(frame, int):
            raise ValueError(f"Frame number must be an integer, got {frame!r}")

        time_sec = planned.time_seconds
        if isinstance(time_sec, bool) or not isinstance(time_sec, (int, float)) or not math.isfinite(float(time_sec)):
            raise ValueError(f"Planned time_seconds={time_sec!r} must be a finite number")
        time_sec_f = float(time_sec)

        if self._last_frame is not None and frame <= self._last_frame:
            raise ValueError(
                f"Non-increasing frame number detected: current frame={frame} "
                f"<= previous committed frame={self._last_frame}"
            )
        if self._last_time_sec is not None and (time_sec_f <= self._last_time_sec or (time_sec_f - self._last_time_sec) <= 1e-9):
            raise ValueError(
                f"Non-increasing time step detected: current time_seconds={time_sec_f} "
                f"<= previous committed time_seconds={self._last_time_sec}"
            )

        if dt is not None:
            dt_source = "explicit dt"
            raw_dt = dt
        elif planned.dt is not None:
            dt_source = "planned.dt"
            raw_dt = planned.dt
        elif self._last_time_sec is not None:
            dt_source = "timestamp delta"
            raw_dt = time_sec_f - self._last_time_sec
        else:
            dt_source = f"default_fps={self.default_fps!r}"
            if isinstance(self.default_fps, bool) or not isinstance(self.default_fps, (int, float)):
                raise ValueError(f"Bridge default_fps={self.default_fps!r} must be numeric")
            fps_val = float(self.default_fps)
            raw_dt = (1.0 / fps_val) if fps_val != 0.0 else 0.0

        if isinstance(raw_dt, bool) or not isinstance(raw_dt, (int, float)):
            raise ValueError(f"Resolved timestep from {dt_source} must be numeric, got {raw_dt!r}")
        effective_dt = float(raw_dt)
        if not math.isfinite(effective_dt) or effective_dt <= 1e-9:
            raise ValueError(
                f"Resolved effective_dt={effective_dt!r} (from {dt_source}) must be finite and strictly greater than 1e-9s"
            )

        # [INTRODUCED 2026-11-27T21:22:00+08:00]
        # FUNCTION: KinematicBridgeExecutor.execute_frame.mass_distribution_consistency_gate
        # PURPOSE: Reject physically inconsistent BodyMassDistribution parameters across controller, kinematics_tracker, and inertia_model before WBC pose solving without relying on model_name or creating a global registry.
        # REASON: TASK 12-C BUG-02
        mass_dists = (
            ("controller", getattr(self.controller, "mass_distribution", None)),
            ("kinematics_tracker", getattr(self.kinematics_tracker, "mass_distribution", None)),
            ("inertia_model", getattr(self.inertia_model, "mass_distribution", None)),
        )
        ref_owner, ref_dist = mass_dists[0]
        if ref_dist is None or not hasattr(ref_dist, "total_mass_kg") or not hasattr(ref_dist, "segments"):
            raise ValueError(f"Missing valid mass_distribution on {ref_owner}")
        ref_segments = {seg.segment_id: seg for seg in ref_dist.segments}
        for owner_name, dist in mass_dists[1:]:
            if dist is ref_dist:
                continue
            if dist is None or not hasattr(dist, "total_mass_kg") or not hasattr(dist, "segments"):
                raise ValueError(f"Missing valid mass_distribution on {owner_name}")
            if not math.isclose(float(dist.total_mass_kg), float(ref_dist.total_mass_kg), rel_tol=1e-9, abs_tol=1e-9):
                raise ValueError(
                    f"Mass distribution total_mass_kg mismatch between {ref_owner} "
                    f"({ref_dist.total_mass_kg}) and {owner_name} ({dist.total_mass_kg})"
                )
            cand_segments = {seg.segment_id: seg for seg in dist.segments}
            if len(cand_segments) != len(dist.segments) or set(cand_segments.keys()) != set(ref_segments.keys()):
                raise ValueError(
                    f"Mass distribution segment mapping mismatch between {ref_owner} and {owner_name}"
                )
            for seg_id, ref_seg in ref_segments.items():
                cand_seg = cand_segments[seg_id]
                if cand_seg.bone_name != ref_seg.bone_name:
                    raise ValueError(
                        f"Mass distribution bone_name mismatch for segment '{seg_id}' between "
                        f"{ref_owner} ({ref_seg.bone_name!r}) and {owner_name} ({cand_seg.bone_name!r})"
                    )
                if not (
                    math.isclose(float(cand_seg.mass_ratio), float(ref_seg.mass_ratio), rel_tol=1e-9, abs_tol=1e-9)
                    and math.isclose(float(cand_seg.nominal_length), float(ref_seg.nominal_length), rel_tol=1e-9, abs_tol=1e-9)
                    and math.isclose(float(cand_seg.local_com_fraction), float(ref_seg.local_com_fraction), rel_tol=1e-9, abs_tol=1e-9)
                    and len(cand_seg.local_com_offset) == 3
                    and len(ref_seg.local_com_offset) == 3
                    and all(
                        math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=1e-9)
                        for a, b in zip(cand_seg.local_com_offset, ref_seg.local_com_offset)
                    )
                ):
                    raise ValueError(
                        f"Mass distribution physical parameter mismatch for segment '{seg_id}' between "
                        f"{ref_owner} and {owner_name}"
                    )

        # [INTRODUCED 2026-11-28T21:33:34+08:00]
        # TASK: 7C-4
        # FUNCTION: KinematicBridgeExecutor.execute_frame.admit_dynamics
        # PURPOSE: Advance the existing dynamics solver from the last committed actual frame and admit its spatial target.
        # REASON: Keep planned input and world locks intact while remapping only ROOT_LOCAL targets.
        # [INTRODUCED 2026-12-02T13:38:13+08:00]
        # TASK: 全身统一架构收敛 / Bridge 多重生产路径与控制权收敛
        # FUNCTION: KinematicBridgeExecutor.execute_frame
        # PURPOSE: Resolve shared support geometry and prepare the measured predecessor for coordination.
        # REASON: Keep initialization, kinematic continuation and dynamics continuation on one production path.
        if self._dynamics_requires_reinitialization:
            raise RuntimeError("Bridge sequence requires normal production reinitialization")

        telemetry = None
        motion_target = None
        source = self._last_dynamics_source
        # [UPDATED 2026-12-03T20:54:58+08:00] TASK: 全身统一架构收敛 / 6-4
        # execute_frame verifies a shared committed predecessor before solving a continuous frame.
        if source is not None:
            self.kinematics_tracker._verify_committed_predecessor(source[0])
        next_reference = None
        # [INTRODUCED 2026-12-02T14:46:31+08:00]
        # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
        # FUNCTION: KinematicBridgeExecutor.execute_frame
        # PURPOSE: Prepare one frame-local contact input before coordinating, for both soles and palms.
        # REASON: Only an existing effective record or the current environment can supply a contact anchor.
        from src.motion.body_kinematics import sample_body_pose_snapshot

        # [UPDATED 2026-12-03T18:46:03+08:00] TASK: 全身统一架构收敛 / 6-2
        # KinematicBridgeExecutor.execute_frame labels the observation at its current time
        # and passes the target transition to WBC for evaluation after snapshot capture.
        # [UPDATED 2026-12-03T19:37:06+08:00] TASK: 全身统一架构收敛 / 6-2
        # execute_frame distinguishes the initialization seed from a verified continuous observation
        # so Blender playback settings do not determine logical snapshot timestamps.
        scene = bpy.context.scene
        # [UPDATED 2026-12-03T20:32:01+08:00] TASK: 全身统一架构收敛 / 6-3
        # execute_frame forwards scene-time verification with the existing time callbacks.
        advance_scene_time, restore_scene_time, verify_scene_time = _prepare_scene_time_transition(
            scene, frame, expected_source_frame=self._last_frame,
        )
        if source is None:
            observed_frame = planned.frame
            observed_time_sec = planned.time_seconds
            observation_source = "initial_configuration_seed"
        else:
            observed_frame = scene.frame_current
            observed_time_sec = self._last_time_sec
            observation_source = "evaluated_armature"
        # [UPDATED 2026-12-03T15:38:02+08:00] TASK: 全身统一架构收敛 / 6-1
        # execute_frame retains original rig resources across observation, execution and publication.
        frame_resources = self.controller._resolve_frame_resources()
        observed_pose = sample_body_pose_snapshot(
            armature_obj=arm, root_obj=root, frame=observed_frame, time_sec=observed_time_sec,
            mass_distribution=ref_dist, joint_model=self.controller.joint_model,
            source=observation_source,
            include_joint_space=True, frame_resources=frame_resources,
        )
        # [INTRODUCED 2026-12-02T14:48:54+08:00]
        # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
        # FUNCTION: KinematicBridgeExecutor.execute_frame
        # PURPOSE: Read the configured native hinge ranges for this frame.
        # REASON: The actuator domain consumes rig limits without defining anatomical coordinates.
        native_hinge_limits = {}
        for limb in observed_pose.limb_constraint_influences:
            hinge_name = observed_pose.bone_parent_names[LIMB_TO_BONE_NAME[limb]]
            hinge = frame_resources["bones"][hinge_name]
            if hinge.use_ik_limit_x:
                native_hinge_limits[hinge_name] = (hinge.ik_min_x, hinge.ik_max_x)
        committed_actuator_pose = source[0].pose if source is not None else None

        committed_contacts = self.last_multi_contact.effective_contacts if self.last_multi_contact else {}
        surfaces = list(self.surfaces) if self.surfaces else []
        dynamics_enabled = self.dynamics_config is not None
        use_environment_friction = dynamics_enabled and self.enable_environment_friction
        whitebox_friction = dynamics_enabled and not use_environment_friction
        if whitebox_friction:
            surfaces = [replace(surface, friction_static=0.0, friction_dynamic=0.0) for surface in surfaces]
        active_limb_targets = {}
        support_targets = {}
        for limb, target in (("foot_L", planned.foot_L), ("foot_R", planned.foot_R),
                             ("hand_L", planned.hand_L), ("hand_R", planned.hand_R)):
            is_foot = limb.startswith("foot")
            local_anchor = DEFAULT_LIMB_LOCAL_ANCHORS[limb]
            if target is None or not (target.is_locked or (not is_foot and target.contact_intent)):
                active_limb_targets[limb] = {
                    "surface_id": target.surface_id if target is not None and is_foot and target.contact_intent else "free",
                    "target_world": target.world_xyz if target is not None else None,
                    "normal_world": target.normal_world if target is not None else (0.0, 0.0, 1.0),
                    "contact_type": ContactType.FREE,
                    "lifecycle": ContactLifecycle.RELEASED,
                    "local_anchor": local_anchor,
                }
                continue

            # [INTRODUCED 2026-12-02T15:04:40+08:00]
            # TASK: 全身统一架构收敛 / 第二项收尾
            # FUNCTION: KinematicBridgeExecutor.execute_frame
            # PURPOSE: Resolve new and persistent contacts with the same current environment query.
            # REASON: Persistent support must still match the committed surface and fixed world anchor.
            if not is_foot and target.world_xyz is None:
                raise ValueError(f"ARTICULATED_INFEASIBLE: {limb} contact requires a position target")
            previous = committed_contacts.get(limb)
            if previous is not None:
                if is_foot:
                    requested = target.contact_anchor_world_xyz
                    # [INTRODUCED 2026-12-02T20:48:47+08:00]
                    # TASK: 全身统一架构收敛 / 3-9
                    # FUNCTION: KinematicBridgeExecutor.execute_frame
                    # PURPOSE: Use the controller's model for persistent support queries.
                    # REASON: Keep pre-execution anchor confirmation and reach feedback on the same anatomy.
                    lock = get_foot_support_state(
                        arm, limb[-1], joint_model=self.controller.joint_model, frame_resources=frame_resources,
                    )
                    if ((requested is not None and not math.dist(requested, previous.world_position) <= 1e-5)
                            or not lock["is_locked"] or lock["contact_world"] is None
                            or not math.dist(lock["contact_world"], previous.world_position) <= 1e-5):
                        raise ValueError(f"ARTICULATED_LOCK_CONFLICT: {limb} has no matching physical lock")
                elif target.surface_id is not None and target.surface_id != previous.surface_id:
                    raise ValueError(f"ARTICULATED_LOCK_CONFLICT: {limb} established surface changed")
                point = previous.world_position
                local_anchor = previous.body_local_anchor
            elif is_foot:
                point = target.contact_anchor_world_xyz
                if point is None:
                    point = target.contact_anchor_reference_world_xyz or target.world_xyz
            else:
                if target.position_space != "WORLD" or target.rotation_deg is None:
                    raise ValueError(f"{limb} contact requires a world target and a palm reference rotation")
                rotation = Euler(tuple(math.radians(a) for a in target.rotation_deg), "XYZ").to_quaternion()
                point = tuple(Vector(target.world_xyz) + rotation @ Vector(local_anchor))

            if is_foot:
                query = self.environment.query_ground_support_at(point[0], point[1])
            else:
                query = self.environment.query_surface_at_point(point, max_distance=0.015)

            query_label = f"ARTICULATED_LOCK_CONFLICT: {limb}" if previous is not None else limb
            if query.success:
                for field in ("contact_point_world", "surface_normal_world"):
                    vector = getattr(query, field)
                    if (not isinstance(vector, Sequence) or isinstance(vector, (str, bytes, bytearray))
                            or len(vector) != 3 or any(isinstance(value, bool) or not isinstance(value, Real)
                                                       or not math.isfinite(value) for value in vector)):
                        raise ValueError(f"{query_label} environment {field} requires three finite numbers")
                if abs(math.hypot(*query.surface_normal_world) - 1.0) > 1e-6:
                    raise ValueError(f"{query_label} environment surface_normal_world must be unit length")
                distance = query.signed_distance
                if isinstance(distance, bool) or not isinstance(distance, Real) or not math.isfinite(distance):
                    raise ValueError(f"{query_label} environment signed_distance must be finite")
                identity = query.surface_id
                if not isinstance(identity, str) or not identity.strip() or identity != identity.strip() or identity == "none":
                    raise ValueError(f"{query_label} environment surface_id must identify a surface")
                if type(query.allows_regular_support) is not bool:
                    raise ValueError(f"{query_label} environment allows_regular_support must be a bool")

            resolved = query.success and (
                query.surface_id != "default_ground" or query.source_type in ("default", "analytical")
            ) and (
                query.allows_regular_support if is_foot else (
                    (target.surface_id is None or target.surface_id == query.surface_id)
                    and abs(query.signed_distance) <= 0.015 and math.dist(point, query.contact_point_world) <= 0.015
                )
            )
            if previous is not None:
                if not resolved or query.surface_id != previous.surface_id:
                    reason = query.error_reason or "committed surface is no longer valid"
                    raise ValueError(f"{query_label} {reason}")
                if not math.dist(query.contact_point_world, previous.world_position) <= 1e-5:
                    raise ValueError(f"{query_label} committed world anchor no longer matches the surface")
            elif target.is_locked and not resolved:
                reason = query.error_reason or "no valid environment support"
                raise ValueError(f"ARTICULATED_LOCK_CONFLICT: {limb} {reason}")

            contact_type = previous.contact_type if previous is not None else target.contact_type
            if not is_foot and contact_type == ContactType.FREE:
                contact_type = ContactType.UNILATERAL
            if not resolved:
                active_limb_targets[limb] = {
                    "surface_id": target.surface_id,
                    "target_world": None,
                    "normal_world": target.normal_world,
                    "contact_type": contact_type,
                    "lifecycle": ContactLifecycle.CANDIDATE,
                    "local_anchor": local_anchor,
                }
                continue

            # [INTRODUCED 2026-12-02T15:04:40+08:00]
            # TASK: 全身统一架构收敛 / 第二项收尾
            # FUNCTION: KinematicBridgeExecutor.execute_frame
            # PURPOSE: Keep the fixed anchor, identity and committed friction after reconfirming the surface.
            # REASON: Publish fresh surface geometry through the existing frame contact data.
            if previous is not None:
                anchor = previous.world_position
                friction_s = previous.friction_coeff_static
                friction_d = previous.friction_coeff_dynamic
            else:
                anchor = query.contact_point_world
                friction_s = 0.0 if whitebox_friction else query.friction_coeff
                if use_environment_friction and (
                    isinstance(friction_s, bool) or not isinstance(friction_s, Real)
                    or not math.isfinite(friction_s) or friction_s < 0.0
                ):
                    raise ValueError(f"{limb} environment friction_coeff must be finite and non-negative")
                friction_d = max(0.0, friction_s - 0.10)
            surface_index = next((i for i, surface in enumerate(surfaces) if surface.surface_id == query.surface_id), None)
            if surface_index is None:
                surfaces.append(EnvironmentalSurface(
                    surface_id=query.surface_id, surface_type=query.surface_type,
                    center_world=query.contact_point_world, normal_world=query.surface_normal_world,
                    friction_static=friction_s, friction_dynamic=friction_d,
                ))
            elif use_environment_friction:
                surfaces[surface_index] = replace(
                    surfaces[surface_index], friction_static=friction_s, friction_dynamic=friction_d,
                )
            active_limb_targets[limb] = {
                "surface_id": query.surface_id,
                "target_world": anchor,
                "normal_world": query.surface_normal_world,
                "contact_type": contact_type,
                "lifecycle": previous.lifecycle if previous is not None else ContactLifecycle.CANDIDATE,
                "local_anchor": local_anchor,
                "allows_regular_support": query.allows_regular_support,
                "friction_static": friction_s,
                "friction_dynamic": friction_d,
            }
            if previous is not None:
                active_limb_targets[limb]["contact_id"] = previous.contact_id
            if is_foot:
                support_targets[limb] = replace(target, contact_anchor_world_xyz=anchor)

        effective_planned = replace(planned, **support_targets)

        initial_pose = None
        reference_pose_target = None
        if source is None:
            if self._last_frame is not None:
                raise ValueError("Bridge source missing for a previously committed frame")
            initial_pose = observed_pose
            source_body, source_state, source_constraints, source_contact = None, None, (), None
            source_inertia = compute_whole_body_inertia_from_snapshots(initial_pose, inertia_model=self.inertia_model)
        else:
            source_body, source_state, source_constraints, source_inertia, source_telemetry = source
            source_pose = source_body.pose
            source_contact = self.last_multi_contact
            if (source_pose.frame != self._last_frame or source_pose.time_sec != self._last_time_sec
                    or source_contact is None or source_contact.frame != source_pose.frame
                    or source_contact.time_sec != source_pose.time_sec):
                raise ValueError("Bridge source pose and contacts must match the last committed frame")
            if not math.isclose(time_sec_f - source_pose.time_sec, effective_dt, rel_tol=0.0, abs_tol=1e-9):
                raise ValueError("Bridge effective_dt must equal target time minus the actual source time")
            if self.dynamics_config is not None:
                if source_state is None or source_state.timestamp != source_pose.time_sec:
                    raise ValueError("Dynamics endpoint must match the last committed frame")
                reference_pose, reference_interval, reference_inertia = self._reference_history[-1]
                reference_body = replace(source_body, pose=reference_pose, velocity=reference_interval)
                _, reference_evidence = self._reconstruct_reference(
                    effective_planned, reference_body, reference_inertia, source_contact, source_constraints,
                    None, self.controller.joint_model, ref_dist,
                    source_endpoint_state=source_state, inertia_model=self.inertia_model,
                    reference_only=True, actuator_pose=observed_pose,
                    committed_actuator_pose=committed_actuator_pose, native_hinge_limits=native_hinge_limits,
                    active_limb_targets=active_limb_targets,
                )
                next_reference = reference_evidence["reference_state"]
                reference_speed = Vector(reference_interval.com_linear_velocity)
                reference_momentum = Vector(reference_inertia.angular_momentum_body_com)
                if len(self._reference_history) == 2:
                    # [UPDATED 2026-12-03T14:28:42+08:00] TASK: 全身统一架构收敛 / 5-6
                    # KinematicBridgeExecutor.execute_frame uses measured interval midpoints
                    # to extrapolate the reference using the actual sample times.
                    _, older_interval, older_inertia = self._reference_history[0]

                    reference_start, reference_end = (
                        reference_interval.measurement_interval_sec
                    )
                    reference_midpoint = (
                        reference_start + reference_end
                    ) * 0.5

                    if older_interval.measurement_interval_sec is None:
                        older_midpoint = older_interval.time_sec
                    else:
                        older_start, older_end = (
                            older_interval.measurement_interval_sec
                        )
                        older_midpoint = (
                            older_start + older_end
                        ) * 0.5

                    midpoint_spacing = reference_midpoint - older_midpoint

                    factor = (
                        reference_pose.time_sec - reference_midpoint
                    ) / midpoint_spacing

                    reference_speed += factor * (
                        reference_speed - Vector(older_interval.com_linear_velocity)
                    )
                    reference_momentum += factor * (
                        reference_momentum - Vector(older_inertia.angular_momentum_body_com)
                    )
                reference_omega = reference_inertia.inertia_tensor_body_com.to_matrix().inverted() @ reference_momentum
                reference = DesiredMotionReference(
                    target_com_position_world=next_reference[0].com_world,
                    target_orientation_quat_world=next_reference[0].root_orientation_quat,
                    target_com_velocity_world=tuple(reference_speed),
                    target_angular_velocity_world=tuple(reference_omega),
                )
                telemetry = step_closed_loop_dynamics(
                    state_curr=source_state,
                    reference=reference,
                    contacts=source_constraints,
                    config=replace(self.dynamics_config, dt=effective_dt),
                    frame_index=source_pose.frame,
                )
                motion_target = convert_dynamics_result_to_motion_target(
                    body_motion=source_body,
                    source_state=source_state,
                    dynamics_result=telemetry,
                    target_frame=planned.frame,
                    target_time_sec=time_sec_f,
                    dt=effective_dt,
                    source_interval_telemetry=source_telemetry, source_interval_inertia=source_inertia,
                )
                reference_pose_target = next_reference[0]

        # [INTRODUCED 2026-12-02T13:38:13+08:00]
        # TASK: 全身统一架构收敛 / Bridge 多重生产路径与控制权收敛
        # FUNCTION: KinematicBridgeExecutor.execute_frame
        # PURPOSE: Use one production coordination call regardless of the presence of a prediction.
        # REASON: Only verified candidates supply Root, limbs and native control commands.
        effective_planned, coordination_evidence = coordinate_articulated_planned_pose(
            effective_planned, source_body, source_inertia, source_contact,
            source_constraints if motion_target is not None else (),
            motion_target, self.controller.joint_model, ref_dist,
            source_endpoint_state=source_state if motion_target is not None else None,
            planned_reference_pose=reference_pose_target,
            inertia_model=self.inertia_model, initial_pose=initial_pose,
            actuator_pose=observed_pose, committed_actuator_pose=committed_actuator_pose,
            native_hinge_limits=native_hinge_limits, active_limb_targets=active_limb_targets,
        )
        if initial_pose is not None:
            reference_pose = coordination_evidence["candidate_pose"]
            reference_velocity = create_zero_velocity_state(reference_pose, effective_dt)
            reference_inertia = compute_whole_body_inertia_from_snapshots(
                reference_pose, reference_velocity, self.inertia_model,
            )
            next_reference = (reference_pose, reference_velocity, reference_inertia)

        quaternion_mode = effective_planned.root_orientation_quat_world is not None
        # [INTRODUCED 2026-11-28T22:19:49+08:00]
        # TASK: 7C-4 FIX-1 / BUG-02
        # FUNCTION: BUG-02 KinematicBridgeExecutor.execute_frame.root_encoding_admission
        # PURPOSE: Reject a different rotation encoding against the last successful frame before dispatch.
        # REASON: Enforce sequence encoding even for unkeyed frames and externally edited Root state.
        root_encoding = "QUATERNION" if quaternion_mode else "EULER"
        if (self._committed_root_rotation_encoding is not None
                and root_encoding != self._committed_root_rotation_encoding):
            raise ValueError("Root rotation encoding changed; initialize a new sequence")
        # [INTRODUCED 2026-11-28T21:59:56+08:00]
        # TASK: 7C-4
        # FUNCTION: KinematicBridgeExecutor.execute_frame.root_encoding
        # PURPOSE: Check the current rotation mode and any previously keyed Root rotation channels before dispatch.
        # REASON: Reject sequence mixing even if the Root rotation mode was changed externally.
        if self._last_frame is not None and root is not None:
            if (root.rotation_mode == "QUATERNION") != quaternion_mode:
                raise ValueError("Root rotation encoding changed; initialize a new sequence")
            animation = root.animation_data
            if animation is not None and animation.action is not None and animation.action_slot is not None:
                incompatible_path = "rotation_euler" if quaternion_mode else "rotation_quaternion"
                for layer in animation.action.layers:
                    for strip in layer.strips:
                        channelbag = strip.channelbag(animation.action_slot)
                        if channelbag is not None and any(
                            curve.data_path == incompatible_path
                            and any(point.co.x <= self._last_frame for point in curve.keyframe_points)
                            for curve in channelbag.fcurves
                        ):
                            raise ValueError("Root action already contains another rotation encoding; initialize a new sequence")

        # [INTRODUCED 2026-12-02T14:47:49+08:00]
        # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
        # FUNCTION: KinematicBridgeExecutor.execute_frame
        # PURPOSE: Send one final configuration and its derived commands to WBC conversion.
        # REASON: Keep all native seeds and direct rotations tied to the same candidate.
        wbc_targets = convert_planned_pose_to_wbc_targets(
            effective_planned, coordination_evidence=coordination_evidence,
        )

        # ---------------------------------------------------------------------
        # Phase 2: Contact Coordination & Stance Locking
        # ---------------------------------------------------------------------
        # Stance foot locking is handled via `wbc_targets.foot_L.is_locked` and
        # `wbc_targets.foot_R.is_locked`. WholeBodyController coordinates with
        # `foot_contact.py` so locked feet remain at their world contact points.

        # ---------------------------------------------------------------------
        # Phase 3: WBC Pose Solve (FK & IK Dispatch)
        # ---------------------------------------------------------------------
        prepared = None
        publication = None
        history_started = False
        animation = None
        animation_started = False
        scene_execution_observed = False
        transaction_outcome: Dict[str, Any] = {}

        # [INTRODUCED 2026-11-28T21:59:56+08:00]
        # TASK: 7C-4
        # FUNCTION: prepare_before_commit()
        # PURPOSE: Prepare actual feedback before the sole WBC transaction commits.
        # REASON: Keep contact and conversion failures inside existing pose compensation.
        # [UPDATED 2026-12-03T21:07:54+08:00] TASK6-5: prepare_before_commit prepares the next history
        # and captures original references before either history owner writes.
        def prepare_before_commit(wbc_result: WholeBodyControlResult) -> None:
            nonlocal prepared, publication, animation, scene_execution_observed
            scene_execution_observed = True
            prepared = self._prepare_frame_result(
                effective_planned, planned, wbc_result, time_sec_f, effective_dt, telemetry, motion_target,
                coordination_evidence=coordination_evidence,
                active_limb_targets=active_limb_targets, surfaces=surfaces,
                frame_resources=frame_resources,
            )
            result, kin_result, prepared_targets, next_source = prepared
            next_history = self._prepare_frame_history(
                result, kin_result, prepared_targets, next_source, next_reference,
                root_encoding, frame, time_sec_f, initializing=source is None,
            )
            publication = (
                kin_result, next_history,
                self.kinematics_tracker._capture_history_state(), self._capture_frame_history(),
            )
            if keyframe and result.success:
                targets = self._resolve_frame_animation_targets(frame_resources, frame, quaternion_mode)
                animation = self._capture_frame_animation_state(targets)

        # [INTRODUCED 2026-12-03T21:07:54+08:00] TASK6-5: publish_before_commit starts the sole
        # history publication after commit preparation, while both writes remain reversible.
        def publish_before_commit() -> None:
            nonlocal history_started, animation_started
            if publication is None:
                raise RuntimeError("Bridge history publication was not prepared")
            kin_result, next_history, _, _ = publication
            history_started = True
            self._publish_frame_history(kin_result, effective_dt, next_history)
            if animation is not None:
                self.controller._verify_frame_resource_identity(frame_resources)
                self._verify_frame_animation_state(animation)
                animation_started = True
                self._write_frame_keyframes(arm, frame, animation)

        # [INTRODUCED 2026-12-03T21:07:54+08:00] TASK6-5: restore_history_before_commit reuses
        # the captured originals so only history writes attempted by this call are undone.
        def restore_history_before_commit() -> None:
            if history_started and publication is not None:
                _, _, tracker_original, bridge_original = publication
                self._restore_publication_history(tracker_original, bridge_original)

        # [INTRODUCED 2026-12-03T21:30:04+08:00] TASK6-6
        # FUNCTION: restore_animation_before_commit
        # PURPOSE: Restore attempted animation writes using this frame's evidence.
        # REASON: Revert animation before scene time evaluates the original frame.
        def restore_animation_before_commit() -> None:
            if animation_started:
                self._restore_frame_animation_state(animation)

        # [INTRODUCED 2026-12-03T21:30:04+08:00] TASK6-6
        # FUNCTION: verify_animation_before_commit
        # PURPOSE: Prove animation recovery after the original scene has evaluated.
        # REASON: Keep uncertain output recovery inside the existing failure classification.
        def verify_animation_before_commit() -> None:
            if animation_started:
                self._verify_frame_animation_state(animation)

        # [INTRODUCED 2026-12-02T13:38:13+08:00]
        # TASK: 全身统一架构收敛 / Bridge 多重生产路径与控制权收敛
        # FUNCTION: KinematicBridgeExecutor.execute_frame
        # PURPOSE: Run one WBC call with precommit feedback and the existing rollback boundary.
        # REASON: The coordinator owns posture decisions and WBC must not apply a second ROM correction.
        try:
            self.controller.execute_frame(
                targets=wbc_targets,
                update_scene=True,
                enforce_rom_clamping=False,
                precommit_validate=prepare_before_commit,
                frame_resources=frame_resources,
                advance_scene_time=advance_scene_time,
                restore_scene_time=restore_scene_time,
                verify_scene_time=verify_scene_time,
                publish_external_state=publish_before_commit,
                restore_external_history=restore_history_before_commit,
                restore_external_output=restore_animation_before_commit if keyframe else None,
                verify_external_output=verify_animation_before_commit if keyframe else None,
                transaction_outcome=transaction_outcome,
            )
        except BaseException:
            # [UPDATED 2026-12-03T21:07:54+08:00] TASK6-5: execute_frame uses the coordinator's
            # outcome to preserve proven rollback and protect uncertain or already committed frames.
            state = transaction_outcome.get("state")
            failure_class = transaction_outcome.get("failure_class")
            if state in ("COMMITTED", "CLEANUP_PENDING") or (
                state == "FAILED" and failure_class in ("FAILED-B", "FAILED-C", "FAILED-D")
            ):
                self._dynamics_requires_reinitialization = True
            elif state != "ROLLED_BACK" and (state, failure_class) != ("FAILED", "FAILED-A"):
                if scene_execution_observed or history_started:
                    self._dynamics_requires_reinitialization = True
            raise
        if prepared is None:
            self._dynamics_requires_reinitialization = True
            raise RuntimeError("WBC returned without preparing the frame")
        return prepared[0]


    # [INTRODUCED 2026-12-03T15:38:02+08:00] TASK: 全身统一架构收敛 / 6-1
    # _resolve_frame_animation_targets resolves channel paths on the original frame targets
    # so missing or replaced resources are rejected before animation writes begin.
    def _resolve_frame_animation_targets(
        self, frame_resources: Dict[str, Any], frame: int, quaternion_mode: bool,
    ) -> Tuple:
        self.controller._verify_frame_resource_identity(frame_resources)
        root = frame_resources["root"]
        root_channels = (root, ("location", "rotation_quaternion" if quaternion_mode else "rotation_euler"))

        # [UPDATED 2026-12-02T23:31:17+08:00]
        # TASK: 全身统一架构收敛 / 4-5
        # FUNCTION: KinematicBridgeExecutor.execute_frame
        # PURPOSE: Record the active rotation channel on bones and bound controllers.
        # REASON: Persist the successfully executed pose using its actual rig bindings.
        bones = []
        for bone in frame_resources["bones"].values():
            rotation_mode = str(bone.rotation_mode)
            if rotation_mode == "QUATERNION":
                rotation_path = "rotation_quaternion"
            elif rotation_mode == "AXIS_ANGLE":
                rotation_path = "rotation_axis_angle"
            else:
                rotation_path = "rotation_euler"
            bones.append((bone, ("location", rotation_path)))

        controllers = []
        seen = {frame_resources["root_ptr"], frame_resources["arm_ptr"]}
        for group, target_names, pole_names in (
            ("leg_controls", IK_TARGET_NAMES, POLE_TARGET_NAMES),
            ("arm_controls", ARM_IK_TARGET_NAMES, ARM_POLE_TARGET_NAMES),
        ):
            for role in (target_names, pole_names):
                for side in ("L", "R"):
                    name = role[side]
                    obj = frame_resources[group][name]
                    ptr = frame_resources["pointers"][group][name]
                    if ptr in seen:
                        continue
                    seen.add(ptr)
                    rotation_mode = str(obj.rotation_mode)
                    if rotation_mode == "QUATERNION":
                        rotation_path = "rotation_quaternion"
                    elif rotation_mode == "AXIS_ANGLE":
                        rotation_path = "rotation_axis_angle"
                    elif rotation_mode in ("XYZ", "XZY", "YXZ", "YZX", "ZXY", "ZYX"):
                        rotation_path = "rotation_euler"
                    else:
                        raise ValueError(
                            f"Unsupported rotation_mode {rotation_mode!r} on controller {obj.name!r} at frame {frame}"
                        )
                    controllers.append((obj, ("location", rotation_path)))

        influences = []
        for side in ("L", "R"):
            for bone_name, constraint_name in (
                (f"forearm.{side}", ARM_IK_CONSTRAINT_NAMES[side]),
                (f"hand.{side}", HAND_ROT_CONSTRAINT_NAMES[side]),
            ):
                constraint = frame_resources["constraints"][bone_name, constraint_name]
                _ = float(constraint.influence)
                influences.append((bone_name, constraint_name, constraint, constraint.path_from_id("influence")))
        return root_channels, bones, controllers, influences

    # [INTRODUCED 2026-12-03T21:30:04+08:00] TASK6-6
    # FUNCTION: _capture_frame_animation_state
    # PURPOSE: Resolve the native destinations and snapshot the original write scope.
    # REASON: Preserve existing assets and compensate only channels reached by this frame.
    def _capture_frame_animation_state(self, targets: Tuple) -> Dict[str, Any]:
        root_channels, bones, controllers, influences = targets
        operations = []
        for entries, is_bone in (((root_channels,), False), (bones, True), (controllers, False)):
            for target, paths in entries:
                group = target.name if is_bone else "Object Transforms"
                operations.extend((target, path, group) for path in paths)
        operations.extend((constraint, "influence", None) for _, _, constraint, _ in influences)
        owners = {}
        writes = []
        original_actions = {}
        original_curves = {}
        for target, path, group in operations:
            owner = target.id_data
            owner_ptr = owner.as_pointer()
            full_path = target.path_from_id(path)
            value = getattr(target, path)
            channels = {(full_path, index) for index in range(1 if path == "influence" else len(value))}
            if owner_ptr not in owners:
                binding = self._record_frame_animation_changes(owner, original_actions)
                owners[owner_ptr] = {
                    "owner": owner, "uid": owner.session_uid, "before": binding,
                    "channels": {}, "attempted": {},
                }
            entry = owners[owner_ptr]
            for channel in channels:
                entry["channels"][channel] = group
            writes.append((target, path, owner_ptr, channels))

        for owner_ptr, entry in owners.items():
            owner = entry["owner"]
            binding = entry["before"]
            action, slot = binding["action"], binding["slot"]
            if action is None:
                if binding["adt"] is not None and binding["handle"] != 0:
                    raise RuntimeError(f"Cannot restore a nonzero Slot handle without an Action on {owner.name!r}")
                continue
            if len(action.layers) > 1 or any(
                len(layer.strips) > 1 or any(strip.type != "KEYFRAME" for strip in layer.strips)
                for layer in action.layers
            ):
                raise RuntimeError(f"Cannot prove Blender's animated strip for {owner.name!r}")
            # Blender 5.1.1 uses the bound handle or falls back to a sole untyped slot,
            # which slot_setup_for_id would irreversibly type. Other untyped slots are inert.
            if slot is None:
                if binding["handle"] != 0:
                    raise RuntimeError(f"Original Action Slot handle for {owner.name!r} cannot be restored")
                if len(action.slots) == 1 and action.slots[0].target_id_type == "UNSPECIFIED":
                    raise RuntimeError(f"Keying {owner.name!r} would irreversibly type an original Action Slot")
                continue
            if slot.target_id_type != "OBJECT":
                raise RuntimeError(f"Cannot safely key or restore the original Slot type for {owner.name!r}")
            if slot.handle != binding["handle"] or any(
                user.as_pointer() != owner_ptr for user in slot.users()
            ):
                raise RuntimeError(f"Cannot prove exclusive write ownership of the Slot for {owner.name!r}")
            strip = action.layers[0].strips[0] if action.layers and action.layers[0].strips else None
            bag = strip.channelbag(slot) if strip is not None else None
            if bag is None:
                continue
            curves = {}
            for curve in bag.fcurves:
                channel = (curve.data_path, curve.array_index)
                if channel not in entry["channels"]:
                    continue
                if channel in curves:
                    raise RuntimeError(f"Ambiguous FCurve {channel!r} in the Slot for {owner.name!r}")
                curves[channel] = curve
                original_curves[bag.as_pointer(), curve.as_pointer()] = (
                    curve, self._capture_animation_curve_state(curve),
                )
            for channel, group_name in entry["channels"].items():
                if channel in curves or group_name is None or not bag.fcurves:
                    continue
                group = next((group for group in bag.groups if group.name == group_name), None)
                if group is not None and not group.channels:
                    raise RuntimeError(
                        f"Keying {channel!r} on {owner.name!r} would populate an original empty "
                        f"ActionGroup {group_name!r} that cannot be emptied without destroying it"
                    )

        return {
            "owners": owners, "writes": writes,
            "influences": {full_path for _, _, _, full_path in influences},
            "actions": original_actions, "curves": original_curves,
            "prior_action_uids": {action.session_uid for action in bpy.data.actions}
            if any(entry["before"]["action"] is None for entry in owners.values()) else set(),
            "after_actions": {}, "after_curves": {}, "record_error": None,
        }

    # [INTRODUCED 2026-12-03T21:30:04+08:00] TASK6-6
    # FUNCTION: _capture_animation_curve_state
    # PURPOSE: Save selected FCurve identity and exact point data in independent values.
    # REASON: Native key insertion can reallocate the points and change neighboring handles.
    def _capture_animation_curve_state(
        self, curve: bpy.types.FCurve, *, observe_write: bool = False,
    ) -> Dict[str, Any]:
        properties = (
            "handle_left_type", "handle_right_type", "interpolation", "easing",
            "amplitude", "back", "period", "type",
            "select_control_point", "select_left_handle", "select_right_handle",
        )
        points = []
        finite = True
        for point in curve.keyframe_points:
            values = {name: getattr(point, name) for name in properties}
            for name in ("co", "handle_left", "handle_right"):
                vector = tuple(getattr(point, name))
                finite &= all(math.isfinite(component) for component in vector)
                values[name] = tuple(component if math.isfinite(component) else repr(component) for component in vector)
            for name in ("amplitude", "back", "period"):
                if not math.isfinite(values[name]):
                    finite = False
                    values[name] = repr(values[name])
            points.append(values)
        if not finite and not observe_write:
            raise ValueError(f"Non-finite keyframe evidence on {curve.data_path!r}[{curve.array_index}]")
        return {
            "points": points, "finite": finite, "pointer": curve.as_pointer(),
            "channel": (curve.data_path, curve.array_index), "smoothing": curve.auto_smoothing,
            "group": curve.group.as_pointer() if curve.group is not None else None,
            "modifiers": tuple(modifier.as_pointer() for modifier in curve.modifiers),
            "flags": (curve.lock, curve.mute, curve.hide, curve.select, curve.extrapolation),
        }

    # [INTRODUCED 2026-12-03T21:30:04+08:00] TASK6-6
    # FUNCTION: _record_frame_animation_changes
    # PURPOSE: Record the owner's binding and the original or observed resource identities.
    # REASON: Establish provenance even when native key insertion exits after a partial write.
    def _record_frame_animation_changes(self, owner: bpy.types.Object, actions: Dict) -> Dict[str, Any]:
        adt = owner.animation_data
        action = adt.action if adt is not None else None
        slot = adt.action_slot if adt is not None else None
        resources = {}
        if action is not None:
            action_ptr = action.as_pointer()
            if action_ptr not in actions:
                for action_slot in action.slots:
                    resources["slot", action_ptr, action_slot.as_pointer()] = (
                        action_slot, action.slots,
                        (action_slot.handle, action_slot.identifier, action_slot.target_id_type,
                         action_slot.select, action_slot.show_expanded,
                         tuple(sorted(user.as_pointer() for user in action_slot.users()))),
                    )
                for layer in action.layers:
                    layer_ptr = layer.as_pointer()
                    resources["layer", action_ptr, layer_ptr] = (layer, action.layers, (layer.name,))
                    for strip in layer.strips:
                        strip_ptr = strip.as_pointer()
                        resources["strip", layer_ptr, strip_ptr] = (strip, layer.strips, (strip.type,))
                        if strip.type != "KEYFRAME":
                            continue
                        for bag in strip.channelbags:
                            bag_ptr = bag.as_pointer()
                            resources["bag", strip_ptr, bag_ptr] = (bag, strip.channelbags, (bag.slot_handle,))
                            for group in bag.groups:
                                resources["group", bag_ptr, group.as_pointer()] = (
                                    group, bag.groups,
                                    (group.name, group.lock, group.mute, group.select, group.show_expanded,
                                     group.show_expanded_graph, group.use_pin, group.color_set),
                                )
                            for curve in bag.fcurves:
                                resources["curve", bag_ptr, curve.as_pointer()] = (
                                    curve, bag.fcurves,
                                    (curve.data_path, curve.array_index,
                                     curve.group.as_pointer() if curve.group is not None else None),
                                )
                actions[action_ptr] = (action, action.session_uid, resources)
            else:
                resources = actions[action_ptr][2]

        nla = []
        drivers = ()
        nla_settings = None
        if adt is not None:
            drivers = tuple((fc.as_pointer(), fc.data_path, fc.array_index) for fc in adt.drivers)
            tweak_action = adt.action_tweak_storage
            nla_settings = (
                adt.use_nla, adt.use_tweak_mode, adt.action_slot_handle_tweak_storage,
                tweak_action.as_pointer() if tweak_action is not None else None,
                adt.action_blend_type, adt.action_extrapolation, adt.action_influence,
            )
            for track in adt.nla_tracks:
                nla.append((track.as_pointer(), track.name, track.mute, track.is_solo))
                strips = list(track.strips)
                while strips:
                    strip = strips.pop()
                    nla.append((
                        strip.as_pointer(), strip.type, strip.frame_start, strip.frame_end,
                        strip.action.as_pointer() if strip.action is not None else None,
                        strip.action_slot_handle, strip.last_slot_identifier,
                        tuple(fc.as_pointer() for fc in strip.fcurves),
                        tuple(child.as_pointer() for child in strip.strips),
                    ))
                    strips.extend(strip.strips)

        return {
            "adt": adt, "adt_ptr": adt.as_pointer() if adt is not None else None,
            "action": action, "action_ptr": action.as_pointer() if action is not None else None,
            "slot": slot, "slot_ptr": slot.as_pointer() if slot is not None else None,
            "handle": adt.action_slot_handle if adt is not None else None,
            "identifier": adt.last_slot_identifier if adt is not None else None,
            "external": (tuple(nla), drivers), "nla_settings": nla_settings, "resources": resources,
        }

    # [INTRODUCED 2026-12-03T15:38:02+08:00] TASK: 全身统一架构收敛 / 6-1
    # _write_frame_keyframes persists the preselected targets and retains the existing write order.
    def _write_frame_keyframes(self, arm: bpy.types.Object, frame: int, animation: Dict[str, Any]) -> None:
        # [INTRODUCED 2026-11-27T21:05:30+08:00]
        # FUNCTION: KinematicBridgeExecutor.execute_frame.keyframe_return_checks
        # PURPOSE: Enforce strict return-value checks on every Root, PoseBone, Leg controller, and Upper-limb controller keyframe_insert() call so any False return aborts frame commit with frame, target identity, and data_path before updating Tracker or Bridge state.
        # REASON: TASK 12-B BUG-05
        write_error = None
        animation["frame"] = frame
        try:
            for target, data_path, owner_ptr, channels in animation["writes"]:
                value = getattr(target, data_path)
                values = (value,) if data_path == "influence" else tuple(value)
                if not all(math.isfinite(component) for component in values):
                    raise ValueError(f"Non-finite animation value for {target.path_from_id(data_path)!r}")
                animation["owners"][owner_ptr]["attempted"].update(
                    (channel, values[channel[1]]) for channel in channels
                )
                if not target.keyframe_insert(data_path, frame=frame):
                    raise RuntimeError(
                        f"Failed to insert keyframe for {target.id_data.name!r}.{target.path_from_id(data_path)} "
                        f"at frame {frame}"
                    )
            # TASK 10-d-4: retain CONSTANT interpolation on the managed constraint channels.
            self._apply_constraint_keyframe_interpolation(arm, frame, animation["influences"])
        except BaseException as exc:
            write_error = exc
            raise
        finally:
            evidence_errors = []
            for entry in animation["owners"].values():
                try:
                    entry["after"] = self._record_frame_animation_changes(entry["owner"], animation["after_actions"])
                    binding = entry["after"]
                    bags = {
                        pointer for (kind, _, pointer), (_, _, metadata) in binding["resources"].items()
                        if kind == "bag" and metadata[0] == binding["handle"]
                    }
                    for (kind, parent, pointer), (curve, _, metadata) in binding["resources"].items():
                        if kind == "curve" and parent in bags and metadata[:2] in entry["attempted"]:
                            animation["after_curves"][parent, pointer] = self._capture_animation_curve_state(
                                curve, observe_write=True,
                            )
                except BaseException as exc:
                    evidence_errors.append(exc)
            if evidence_errors:
                animation["record_error"] = BaseExceptionGroup("Animation evidence capture failed", evidence_errors)
                failures = evidence_errors if write_error is None else [write_error, *evidence_errors]
                raise BaseExceptionGroup("Animation write has incomplete evidence", failures) from None
        self._verify_frame_animation_state(animation, published_frame=frame)

    # [INTRODUCED 2026-12-03T21:30:04+08:00] TASK6-6
    # FUNCTION: _restore_animation_curve_state
    # PURPOSE: Restore affected points inside the original FCurve.
    # REASON: Undo key insertion and handle recomputation without replacing the original curve.
    def _restore_animation_curve_state(self, curve: bpy.types.FCurve, state: Dict[str, Any]) -> None:
        original = state["points"]
        points = curve.keyframe_points
        original_times = [point["co"][0] for point in original]
        original_index = 0
        added = []
        for index, point in enumerate(points):
            if original_index < len(original_times) and point.co[0] == original_times[original_index]:
                original_index += 1
            else:
                added.append(index)
        if original_index != len(original_times):
            raise ReferenceError(f"Original key order cannot be recovered for {state['channel']!r}")
        for index in reversed(added):
            points.remove(points[index], fast=True)
        # Native insertion maintains chronological order. Recompute the automatic handle
        # state before restoring the exact handle coordinates. FCurve.update() also deduplicates.
        for point, saved in zip(points, original):
            for name, value in saved.items():
                if name not in ("handle_left", "handle_right"):
                    setattr(point, name, value)
        points.handles_recalc()
        for point, saved in zip(points, original):
            point.handle_left = saved["handle_left"]
            point.handle_right = saved["handle_right"]

    # [INTRODUCED 2026-12-03T21:30:04+08:00] TASK6-6
    # FUNCTION: _restore_frame_animation_state
    # PURPOSE: Restore the original animation binding and remove proven frame-owned additions.
    # REASON: Keep original resources in place and remove additions before scene time recovery.
    def _restore_frame_animation_state(self, state: Dict[str, Any]) -> None:
        additions = self._verify_frame_animation_state(state, before_restore=True)
        for identity, (curve, original) in state["curves"].items():
            observed = state["after_curves"].get(identity)
            if observed is not None and observed != original:
                self._restore_animation_curve_state(curve, original)

        for action_ptr, resources in additions.items():
            _, _, original = state["actions"].get(action_ptr, (None, None, {}))
            original_bags_with_curves = {parent for kind, parent, _ in original if kind == "curve"}
            original_group_bags = {parent for kind, parent, _ in original if kind == "group"}
            cleared = set()
            for (kind, parent, pointer), (resource, collection, _) in reversed(tuple(resources.items())):
                if kind == "curve":
                    if parent in cleared:
                        continue
                    if parent in original_group_bags and parent not in original_bags_with_curves:
                        # The read-only provenance check proved every curve in this bag is new.
                        collection.clear()
                        cleared.add(parent)
                    else:
                        collection.remove(resource)
                elif kind == "group":
                    # Blender may already have dropped the group with its last new FCurve.
                    current = next((group for group in collection if group.as_pointer() == pointer), None)
                    if current is not None:
                        if current.channels:
                            raise ReferenceError("A frame-created animation group still owns curves")
                        collection.remove(current)
                elif kind in ("bag", "strip", "layer"):
                    collection.remove(resource)

        for entry in state["owners"].values():
            owner, before, after = entry["owner"], entry["before"], entry["after"]
            adt = owner.animation_data
            if adt is None:
                continue
            if before["action_ptr"] != after["action_ptr"]:
                adt.action = before["action"]
            if before["adt"] is not None:
                if adt.action_slot_handle != before["handle"]:
                    adt.action_slot = before["slot"]
                if adt.last_slot_identifier != before["identifier"]:
                    adt.last_slot_identifier = before["identifier"]

        for resources in additions.values():
            for (kind, _, _), (resource, collection, _) in reversed(tuple(resources.items())):
                if kind == "slot":
                    if resource.users():
                        raise ReferenceError("A frame-created Action Slot still has users")
                    collection.remove(resource)
        for action_ptr in additions:
            if action_ptr not in state["actions"]:
                action, _, _ = state["after_actions"][action_ptr]
                if action.users != 0:
                    raise ReferenceError("A frame-created Action still has users")
                bpy.data.actions.remove(action, do_unlink=False)
        for entry in state["owners"].values():
            if entry["before"]["adt"] is None and entry["after"]["adt"] is not None:
                owner = entry["owner"]
                adt = owner.animation_data
                if adt.action is not None or adt.nla_tracks or adt.drivers or adt.action_tweak_storage is not None:
                    raise ReferenceError("Frame-created AnimationData acquired external contents")
                owner.animation_data_clear()

    # [INTRODUCED 2026-12-03T21:30:04+08:00] TASK6-6
    # FUNCTION: _verify_frame_animation_state
    # PURPOSE: Verify publication, restoration authority, or the final recovered animation state.
    # REASON: Check same-resource evidence before deletion and exact recovery before ROLLED_BACK.
    def _verify_frame_animation_state(
        self, state: Dict[str, Any], *, before_restore: bool = False, published_frame: Optional[int] = None,
    ) -> Dict:
        from struct import Struct

        during_write = before_restore or published_frame is not None
        native_float = Struct("f")
        key_time_threshold = native_float.unpack(native_float.pack(0.01))[0]
        if state["record_error"] is not None:
            raise ReferenceError("Incomplete evidence after animation write") from state["record_error"]
        actions = {}
        destinations = {}
        allowed_containers = set()
        observed_curves = set()
        for owner_ptr, entry in state["owners"].items():
            owner = entry["owner"]
            if owner.as_pointer() != owner_ptr or owner.session_uid != entry["uid"]:
                raise ReferenceError("Frame animation owner identity was lost")
            live = self._record_frame_animation_changes(owner, actions)
            original = entry["before"]
            expected = entry["after"] if during_write else original
            for field in ("adt_ptr", "action_ptr", "slot_ptr", "handle", "identifier", "external", "nla_settings"):
                if live[field] != expected[field]:
                    raise ReferenceError(f"Animation {field} evidence changed on {owner.name!r}")
            if not during_write:
                continue
            if original["external"] != live["external"] or (
                original["adt"] is not None and (
                    live["adt_ptr"] != original["adt_ptr"] or live["nla_settings"] != original["nla_settings"]
                )
            ):
                raise ReferenceError(f"Original animation bindings were replaced on {owner.name!r}")
            if original["adt"] is None and live["adt"] is not None and (
                live["adt"].use_tweak_mode or live["adt"].action_tweak_storage is not None
            ):
                raise ReferenceError(f"New AnimationData for {owner.name!r} has an unproven tweak binding")
            if not entry["attempted"]:
                if any(live[field] != original[field] for field in ("adt_ptr", "action_ptr", "slot_ptr")):
                    raise ReferenceError(f"Unattempted animation owner changed on {owner.name!r}")
                continue
            action, slot = live["action"], live["slot"]
            if original["action"] is not None and original["action_ptr"] != live["action_ptr"]:
                raise ReferenceError(f"Original Action was replaced on {owner.name!r}")
            if original["slot"] is not None and original["slot_ptr"] != live["slot_ptr"]:
                raise ReferenceError(f"Original Action Slot was replaced on {owner.name!r}")
            if action is None:
                if published_frame is not None:
                    raise RuntimeError(f"Animation publish created no Action for {owner.name!r}")
                continue
            if original["action"] is None and (
                action.session_uid in state["prior_action_uids"] or action.users != 1 or action.use_fake_user
            ):
                raise ReferenceError(f"Cannot prove ownership of the observed Action for {owner.name!r}")
            if slot is not None:
                if slot.handle != live["handle"] or {user.as_pointer() for user in slot.users()} != {owner_ptr}:
                    raise ReferenceError(f"Animation Slot is shared or unverified on {owner.name!r}")
                allowed_containers.add(("slot", live["action_ptr"], live["slot_ptr"]))
            layer = action.layers[0] if action.layers else None
            strip = layer.strips[0] if layer is not None and layer.strips else None
            if layer is not None:
                allowed_containers.add(("layer", live["action_ptr"], layer.as_pointer()))
            if strip is not None:
                allowed_containers.add(("strip", layer.as_pointer(), strip.as_pointer()))
            bag = strip.channelbag(slot) if strip is not None and slot is not None else None
            if bag is None:
                if published_frame is not None:
                    raise RuntimeError(f"Animation publish created no Channelbag for {owner.name!r}")
                continue
            bag_ptr = bag.as_pointer()
            allowed_containers.add(("bag", strip.as_pointer(), bag_ptr))
            if bag_ptr in destinations:
                raise ReferenceError("Multiple frame owners share an animation Channelbag")
            destinations[bag_ptr] = entry
            unverified_channels = set(entry["channels"])
            adt = live["adt"]
            action_frame = adt.nla_tweak_strip_time_to_scene(state["frame"], invert=True)
            raw_values = not (adt.use_nla and adt.nla_tracks)
            for curve in bag.fcurves:
                channel = curve.data_path, curve.array_index
                if channel not in entry["attempted"]:
                    continue
                identity = bag_ptr, curve.as_pointer()
                observed = state["after_curves"].get(identity)
                if observed is None or self._capture_animation_curve_state(curve, observe_write=True) != observed:
                    raise ReferenceError(f"Animation curve changed after recording {channel!r}")
                observed_curves.add(identity)
                original_points = state["curves"][identity][1]["points"] if identity in state["curves"] else ()
                original_times = [point["co"][0] for point in original_points]
                original_index = 0
                inserted_index = None
                points = observed["points"]
                for index, point in enumerate(points):
                    time = point["co"][0]
                    if original_index < len(original_times) and time == original_times[original_index]:
                        original_index += 1
                    elif time == action_frame and inserted_index is None:
                        inserted_index = index
                    else:
                        raise ReferenceError(f"An unproven key was added to {channel!r}")
                if original_index != len(original_times):
                    raise ReferenceError(f"Original and observed key order differ on {channel!r}")
                if published_frame is None or not observed["finite"] or not points:
                    continue

                # With no insertion, the original times are intact. Blender checks both
                # endpoints before its midpoint search, using BEZT_BINARYSEARCH_THRESH.
                key_index = inserted_index
                if key_index is None:
                    last = len(original_times) - 1
                    for index in (0, last):
                        distance = native_float.unpack(native_float.pack(abs(action_frame - original_times[index])))[0]
                        if distance <= key_time_threshold:
                            key_index = index
                            break
                    if key_index is None and original_times[0] < action_frame < original_times[last]:
                        start, end = 0, len(original_times)
                        while start <= end:
                            index = (start + end) // 2
                            time = original_times[index]
                            distance = native_float.unpack(native_float.pack(abs(action_frame - time)))[0]
                            if distance <= key_time_threshold:
                                key_index = index
                                break
                            if action_frame > time:
                                start = index + 1
                            else:
                                end = index - 1
                if key_index is None:
                    continue

                target = points[key_index]
                expected_value = entry["attempted"][channel]
                if raw_values and inserted_index is None:
                    # replace_bezt_keyframe_ypos rounds both the subtraction and the addition.
                    original_value = original_points[key_index]["co"][1]
                    delta = native_float.unpack(native_float.pack(expected_value - original_value))[0]
                    expected_value = native_float.unpack(native_float.pack(original_value + delta))[0]
                if (not raw_values or target["co"][1] == expected_value) and (
                    channel[0] not in state["influences"] or target["interpolation"] == "CONSTANT"
                ):
                    unverified_channels.discard(channel)
            if published_frame is not None and unverified_channels:
                raise RuntimeError(f"Missing published keys for {owner.name!r}: {sorted(unverified_channels)!r}")

        additions = {}
        baseline = state["after_actions"] if during_write else state["actions"]
        if actions.keys() != baseline.keys():
            raise ReferenceError("Frame Action identities do not match the recorded state")
        for action_ptr, (_, uid, resources) in actions.items():
            _, expected_uid, expected = baseline[action_ptr]
            if uid != expected_uid or tuple(resources) != tuple(expected) or any(
                value[2] != expected[key][2] for key, value in resources.items()
            ):
                raise ReferenceError("Animation resource identity, order or properties changed")
            if not during_write:
                continue
            _, _, original = state["actions"].get(action_ptr, (None, None, {}))
            if tuple(key for key in resources if key in original) != tuple(original) or any(
                resources[key][2] != value[2] for key, value in original.items()
            ):
                raise ReferenceError("Animation write changed original resource identity or properties")
            new = {}
            original_bags_with_curves = {parent for kind, parent, _ in original if kind == "curve"}
            originally_populated_groups = {
                value[2][2] for key, value in original.items() if key[0] == "curve"
            }
            for key, (resource, collection, metadata) in resources.items():
                if key in original:
                    continue
                kind, parent, pointer = key
                destination = destinations.get(parent)
                if kind == "curve":
                    owned = destination is not None and metadata[:2] in destination["attempted"]
                    group_ptr = metadata[2]
                    if (
                        parent in original_bags_with_curves and ("group", parent, group_ptr) in original
                        and group_ptr not in originally_populated_groups
                    ):
                        raise ReferenceError("An added FCurve would destroy an original empty group on removal")
                elif kind == "group":
                    owned = destination is not None and metadata[0] in {
                        destination["channels"][channel] for channel in destination["attempted"]
                    }
                else:
                    owned = key in allowed_containers
                if not owned:
                    raise ReferenceError(f"Cannot prove frame ownership of added animation {kind}")
                new[key] = (resource, collection, metadata)
            additions[action_ptr] = new

        if during_write:
            if set(state["after_curves"]) != observed_curves:
                raise ReferenceError("Original write scope no longer contains all observed curves")
            for identity, (_, original) in state["curves"].items():
                if identity not in observed_curves:
                    continue
                observed = state["after_curves"][identity]
                if any(observed[key] != original[key] for key in original if key not in ("points", "finite")):
                    raise ReferenceError("Key insertion changed original curve properties")
            return additions

        for curve, original in state["curves"].values():
            if self._capture_animation_curve_state(curve) != original:
                raise ReferenceError(f"Original points or curve attributes differ for {original['channel']!r}")
        added_uids = {uid for pointer, (_, uid, _) in state["after_actions"].items() if pointer not in actions}
        if added_uids and any(action.session_uid in added_uids for action in bpy.data.actions):
            raise ReferenceError("Frame-created Actions remain in the Blender database")
        return additions

    # [INTRODUCED 2026-12-03T15:38:02+08:00] TASK: 全身统一架构收敛 / 6-1
    # _apply_constraint_keyframe_interpolation retains the existing Action lookup
    # so only the keyed managed influence curves receive CONSTANT interpolation.
    def _apply_constraint_keyframe_interpolation(
        self, arm: bpy.types.Object, frame: int, expected_influence_paths: set,
    ) -> None:
        from struct import Struct

        adt = arm.animation_data
        action = adt.action if adt is not None else None
        if action is None:
            raise RuntimeError(
                f"Armature {arm.name!r} has no Action after Phase 6 constraint influence keyframing"
            )
        action_frame = adt.nla_tweak_strip_time_to_scene(frame, invert=True)
        native_float = Struct("f")
        key_time_threshold = native_float.unpack(native_float.pack(0.01))[0]
        fcurves = ()
        slot = getattr(adt, "action_slot", None)
        if hasattr(action, "layers"):
            if slot is None:
                raise RuntimeError(
                    f"Armature {arm.name!r} Action {action.name!r} has no assigned action_slot"
                )
            if action.layers and action.layers[0].strips:
                bag = action.layers[0].strips[0].channelbag(slot)
                if bag is not None:
                    fcurves = bag.fcurves
        elif hasattr(action, "fcurves"):
            fcurves = action.fcurves

        matched_paths = set()
        for curve in fcurves:
            path = curve.data_path
            points = curve.keyframe_points
            if path not in expected_influence_paths or path in matched_paths or curve.array_index != 0 or not points:
                continue
            # Insertion leaves only the new time within range if no existing key
            # matched. Overwrite preserves all times, so the native search still applies.
            key_index = None
            last = len(points) - 1
            for index in (0, last):
                distance = native_float.unpack(native_float.pack(abs(action_frame - points[index].co[0])))[0]
                if distance <= key_time_threshold:
                    key_index = index
                    break
            if key_index is None and points[0].co[0] < action_frame < points[last].co[0]:
                start, end = 0, len(points)
                while start <= end:
                    index = (start + end) // 2
                    time = points[index].co[0]
                    distance = native_float.unpack(native_float.pack(abs(action_frame - time)))[0]
                    if distance <= key_time_threshold:
                        key_index = index
                        break
                    if action_frame > time:
                        start = index + 1
                    else:
                        end = index - 1
            if key_index is not None:
                points[key_index].interpolation = "CONSTANT"
                matched_paths.add(path)

        if matched_paths != expected_influence_paths:
            missing_paths = sorted(expected_influence_paths - matched_paths)
            raise RuntimeError(
                f"Failed to locate Phase 6 influence FCurves/keyframes on {arm.name!r} at frame {frame}: {missing_paths}"
            )

    # [INTRODUCED 2026-11-28T21:59:56+08:00]
    # TASK: 7C-4
    # FUNCTION: KinematicBridgeExecutor._prepare_frame_result()
    # PURPOSE: Prepare actual WBC, contact, kinematics and inertia data and convert the next measured dynamics source.
    # REASON: Share preparation across legacy and transactional dynamics frames without publishing state.
    def _prepare_frame_result(
        self,
        planned: KinematicPlannedPose,
        reference_planned: KinematicPlannedPose,
        wbc_res: WholeBodyControlResult,
        time_sec_f: float,
        effective_dt: float,
        telemetry: Optional[ClosedLoopFrameTelemetry],
        motion_target: Optional[DynamicsMotionTarget],
        *,
        coordination_evidence: Dict[str, Any],
        active_limb_targets: Dict[str, Dict[str, Any]],
        surfaces: Sequence[EnvironmentalSurface],
        frame_resources: Dict[str, Any],
    ) -> Tuple[
        BridgeExecutionResult,
        BodyMotionState,
        Dict[str, Dict[str, Any]],
        Tuple[
            BodyMotionState, Optional[ForwardDynamicsState], Tuple[ContactConstraintSpec, ...],
            WholeBodyInertiaState, Optional[ClosedLoopFrameTelemetry],
        ],
    ]:
        self.controller._verify_frame_resource_identity(frame_resources)
        arm = frame_resources["arm"]
        root = frame_resources["root"]
        frame = planned.frame
        dynamics_enabled = self.dynamics_config is not None
        # ---------------------------------------------------------------------
        # Phase 4: Truthful Validation (ROM, Reach, Contacts)
        # ---------------------------------------------------------------------
        unmet = list(wbc_res.unmet_constraints)
        tracking_errors = {k: v.position_error_m for k, v in wbc_res.end_effectors.items() if v.enabled}
        rom_viols = wbc_res.rom_validation.violations

        # ---------------------------------------------------------------------
        # Phase 5: Read-Only Physics Telemetry
        # ---------------------------------------------------------------------
        # [INTRODUCED 2026-12-02T13:39:21+08:00]
        # TASK: 全身统一架构收敛 / Bridge 多重生产路径与控制权收敛
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
        # PURPOSE: Validate WBC feedback inside precommit for all frames.
        # REASON: Apply the existing failure propagation regardless of dynamics configuration.
        if not wbc_res.success or unmet:
            raise RuntimeError(f"WBC frame {frame} failed before Bridge source preparation: {unmet!r}")
        com_res = wbc_res.com_result
        com_world = com_res.com_world

        # [INTRODUCED 2026-12-02T14:46:31+08:00]
        # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
        # PURPOSE: Measure the executed soles and palms against the contacts supplied to the solver.
        # REASON: Validate and promote tentative contacts using evaluated bone transforms without querying new anchors.
        evaluated_arm = arm.evaluated_get(bpy.context.evaluated_depsgraph_get())
        actual_positions: Dict[str, Tuple[float, float, float]] = {}
        for limb, target in active_limb_targets.items():
            command = getattr(planned, limb)
            bone = evaluated_arm.pose.bones.get(LIMB_TO_BONE_NAME[limb])
            if bone is not None:
                actual_world = evaluated_arm.matrix_world @ bone.matrix
                actual_positions[limb] = tuple(actual_world @ Vector(target["local_anchor"]))
            if limb.startswith("foot") and command.is_locked:
                # [INTRODUCED 2026-12-02T20:48:47+08:00]
                # TASK: 全身统一架构收敛 / 3-9
                # FUNCTION: KinematicBridgeExecutor.execute_frame
                # PURPOSE: Use the controller's model for executed support queries.
                # REASON: Match post-execution support feedback to the model used to coordinate the frame.
                lock = get_foot_support_state(
                    arm, limb[-1], joint_model=self.controller.joint_model, frame_resources=frame_resources,
                )
                if (not lock["is_locked"] or lock["contact_world"] is None
                        or not math.dist(lock["contact_world"], target["target_world"]) <= 1e-5):
                    raise ValueError(f"ARTICULATED_LOCK_CONFLICT: {limb} executed location differs from its resolved anchor")

        if dynamics_enabled:
            for target in active_limb_targets.values():
                target.setdefault("friction_static", 0.0)
                target.setdefault("friction_dynamic", 0.0)

        multi_contact = evaluate_limb_contacts_from_armature(
            armature_obj=arm,
            surfaces=surfaces,
            active_limb_targets=active_limb_targets,
        )

        multi_contact.frame = frame
        multi_contact.time_sec = time_sec_f
        # [INTRODUCED 2026-12-02T15:04:40+08:00]
        # TASK: 全身统一架构收敛 / 第二项收尾
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
        # PURPOSE: Retain the committed contact identity in the actual record.
        # REASON: The frame's confirmed geometry still undergoes the existing measured compliance check.
        for limb, record in multi_contact.contacts.items():
            contact = active_limb_targets[limb]
            if "contact_id" in contact:
                record.contact_id = contact["contact_id"]
            record.metadata["allows_regular_support"] = contact.get("allows_regular_support", False)

        # Contact Geometric Compliance Checking
        contact_geom_errors: Dict[str, GeometricConstraintResult] = {}
        if not all(
            math.isfinite(component) for position in actual_positions.values() for component in position
        ):
            raise ValueError(f"Non-finite contact anchor measurement at frame {frame}")
        for side in ("L", "R"):
            limb = f"foot_{side}"
            record = multi_contact.contacts.get(limb)
            feedback = wbc_res.end_effectors.get(limb)
            if record is not None and feedback is not None and feedback.enabled:
                record.metadata.update(
                    is_reachable=feedback.is_reachable,
                    strictly_in_reach=feedback.strictly_in_reach,
                    hip_to_target_dist=feedback.requested_reach_distance_m,
                    ankle_target_world_xyz=feedback.requested_world_xyz,
                    actual_ankle_world_xyz=feedback.actual_world_xyz,
                    target_rotation_deg=feedback.requested_rotation_deg,
                    knee_pole_world_xyz=feedback.knee_pole_world_xyz,
                    ik_error_m=feedback.position_error_m,
                )
        geom_compliance = multi_contact.check_all_contacts(actual_positions)
        # [INTRODUCED 2026-12-02T14:46:31+08:00]
        # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
        # PURPOSE: Establish tentative contacts only after the shared contact geometry check.
        # REASON: Required locks fail precommit if their actual anchor is missing or noncompliant.
        for limb, geom_res in geom_compliance.items():
            rec = multi_contact.contacts[limb]
            intent = getattr(reference_planned, limb)
            required = intent is not None and intent.is_locked
            if rec.lifecycle == ContactLifecycle.CANDIDATE and rec.world_position is not None:
                actual = actual_positions.get(limb)
                if geom_res.is_valid and actual is not None and (
                    required or math.dist(actual, rec.world_position) <= 0.015
                ):
                    rec.lifecycle = ContactLifecycle.ESTABLISHED
                    rec.set_compliance_result(geom_res)
                    active_limb_targets[limb]["lifecycle"] = rec.lifecycle
                elif required:
                    raise ValueError(f"ARTICULATED_LOCK_CONFLICT: {limb} required contact failed actual geometry: "
                                     f"{geom_res.violation_reason}")
            if rec is not None and rec.is_lifecycle_active and not geom_res.is_valid:
                contact_geom_errors[limb] = geom_res
                unmet.append(
                    UnmetConstraint(
                        category="CONTACT_GEOMETRY",
                        target_name=limb,
                        description=geom_res.violation_reason or f"Geometric contact violation on {limb}",
                        error_amount=geom_res.total_position_error_m,
                        details={
                            "gap_m": geom_res.distance_normal_m,
                            "slip_m": geom_res.tangential_slip_m,
                            "penetration_m": geom_res.penetration_depth_m,
                        },
                    )
                )

        if unmet:
            raise RuntimeError(f"CONTACT_GEOMETRY failed at frame {frame}: {unmet!r}")

        # [INTRODUCED 2026-11-27T21:22:20+08:00]
        # FUNCTION: KinematicBridgeExecutor.execute_frame.effective_contact_and_com_telemetry
        # PURPOSE: Derive effective contact booleans from MultiContactState.effective_contacts after ContactModel validation and forward them together with authoritative wbc_res.com_result into BodyKinematicsTracker and BodyInertia without duplicate CoM computation or overwritten contact_states loops.
        # REASON: TASK 12-C BUG-02, BUG-03 & BUG-04
        effective_contacts = multi_contact.effective_contacts
        # [INTRODUCED 2026-11-29T18:16:00+08:00]
        # TASK: 7D-4 FIX-2 BUG-03
        # FUNCTION: _prepare_frame_result
        # PURPOSE: Validate persistent measured contact identity
        #          before publishing a coordinated frame.
        # REASON: Candidate anchor consistency alone cannot
        #         prove actual contact preservation.
        # [INTRODUCED 2026-12-01T23:43:39+08:00]
        # TASK: 全身统一架构收敛 / 初始化与连续帧统一求解生命周期
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
        # PURPOSE: Check persistent contact identity only when an earlier contact state exists.
        # REASON: Initial contact geometry was already measured and validated without any predecessor.
        if self.last_multi_contact is not None:
            previous_contacts = self.last_multi_contact.effective_contacts

            for limb, target in active_limb_targets.items():
                if target["lifecycle"] != ContactLifecycle.ESTABLISHED or limb not in previous_contacts:
                    continue

                old = previous_contacts[limb]
                current = effective_contacts.get(limb)
                if (
                    current is None
                    or current.surface_id != old.surface_id
                    or current.contact_id != old.contact_id
                    or math.dist(
                        current.world_position,
                        old.world_position,
                    ) > 1e-5
                    or math.dist(
                        current.body_local_anchor,
                        old.body_local_anchor,
                    ) > 1e-5
                ):
                    raise ValueError(
                        f"ARTICULATED_LOCK_CONFLICT: "
                        f"{limb} persistent contact changed "
                        f"before commit"
                    )
        contacts_override = {
            limb_key: (limb_key in effective_contacts)
            for limb_key in ("foot_L", "foot_R", "hand_L", "hand_R")
        }

        # Telemetry C: Differential Kinematics (non-publishing until final frame commit)
        # [INTRODUCED 2026-12-01T23:44:47+08:00]
        # TASK: 全身统一架构收敛 / 初始化与连续帧统一求解生命周期
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
        # PURPOSE: Sample the executed initial posture with the existing zero-velocity initial condition.
        # REASON: The first coordinated state has no prior committed interval, including with an injected Tracker.
        # [INTRODUCED 2026-12-02T13:39:21+08:00]
        # TASK: 全身统一架构收敛 / Bridge 多重生产路径与控制权收敛
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
        # PURPOSE: Select initialization from committed source identity.
        # REASON: A continued kinematic frame has a predecessor even without a motion target.
        initializing = self._last_dynamics_source is None
        if initializing:
            from src.motion.body_kinematics import sample_body_pose_snapshot

            initial_pose = sample_body_pose_snapshot(
                armature_obj=arm, root_obj=root, frame=frame, time_sec=time_sec_f,
                mass_distribution=self.kinematics_tracker.mass_distribution,
                joint_model=self.controller.joint_model, com_result=com_res,
                contacts_override=contacts_override, include_joint_space=True,
                frame_resources=frame_resources,
            )
            kin_result = BodyMotionState(
                pose=initial_pose, velocity=create_zero_velocity_state(initial_pose, effective_dt),
            )
        else:
            kin_result = self.kinematics_tracker.sample_and_update(
                time_sec=time_sec_f,
                frame=frame,
                dt=effective_dt,
                commit=False,
                com_result=com_res,
                contacts_override=contacts_override,
                include_joint_space=True,
                frame_resources=frame_resources,
            )

        # Telemetry D: Rigid Link Inertia Tensor & Whole-Body Angular Momentum
        # [UPDATED 2026-12-03T14:28:42+08:00] TASK: 全身统一架构收敛 / 5-6
        # KinematicBridgeExecutor._prepare_frame_result reuses the actual pose and velocity
        # so actual and candidate inertia use the same snapshot calculation.
        inertia_state = compute_whole_body_inertia_from_snapshots(
            kin_result.pose,
            kin_result.velocity,
            self.inertia_model,
        )

        # ---------------------------------------------------------------------
        # Phase 6: Prepare MotionState without issuing writes or publishing across frames
        # ---------------------------------------------------------------------
        # [INTRODUCED 2026-11-28T21:59:56+08:00]
        # TASK: 7C-4
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result.actual_feedback
        # PURPOSE: Build the next source from measured posture, differential velocity and effective contacts, and report error against the predicted target.
        # REASON: Keep planning, dynamics prediction, and achieved whole-body feedback independently observable.
        pose = kin_result.pose
        velocity = kin_result.velocity
        # [INTRODUCED 2026-12-02T13:39:21+08:00]
        # TASK: 全身统一架构收敛 / Bridge 多重生产路径与控制权收敛
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
        # PURPOSE: Always retain measured kinematics and inertia, and convert contacts only for configured dynamics.
        # REASON: Spatial geometry and force eligibility have separate responsibilities.
        for measured in (pose.root_position, pose.root_orientation_euler_deg,
                         velocity.root_linear_velocity, velocity.root_linear_acceleration):
            if not all(math.isfinite(component) for component in measured):
                raise ValueError(f"Non-finite Root measurement at frame {frame}")
        feedback_state = None
        constraints = ()
        feedback_error = None
        if dynamics_enabled:
            for limb, record in effective_contacts.items():
                if record.surface_id == "default_ground":
                    raise ValueError(f"{limb} dynamics requires identified support")
            for limb in ("hand_L", "hand_R"):
                hand = getattr(reference_planned, limb)
                if (hand is not None and (hand.is_locked or hand.contact_intent)
                        and hand.surface_id in (None, "", "none", "default_ground")):
                    raise ValueError(f"{limb} dynamics contact requires a surface ID")
            feedback_state = convert_body_motion_to_dynamics_state(kin_result, inertia_state)
            constraints = convert_effective_contacts_to_force_constraints(multi_contact)

        # [INTRODUCED 2026-11-29T16:35:01+08:00]
        # TASK: 7D-4
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result.articulated_tracking
        # PURPOSE: Validate measured tracking in the existing precommit callback.
        # REASON: Keep failed articulation out of animation and cross-frame state publication.
        # [INTRODUCED 2026-12-01T23:43:39+08:00]
        # TASK: 全身统一架构收敛 / 初始化与连续帧统一求解生命周期
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
        # PURPOSE: Keep interval tracking and endpoint estimates conditional on a measured time advance.
        # REASON: Initial precommit feedback must remain measured and have no synthetic source or interval telemetry.
        if motion_target is not None:
            source_pose = self._last_dynamics_source[0].pose
            actual_displacement = tuple(a - b for a, b in zip(pose.com_world, source_pose.com_world))
            actual_velocity = tuple(velocity.com_linear_velocity)
            actual_momentum = tuple(inertia_state.angular_momentum_body_com)
            actual_omega = tuple(velocity.root_angular_velocity)
            actual_local_rates = {bone: tuple(rate) for bone, rate in velocity.joint_angular_velocities.items()}
            target_displacement = coordination_evidence["target_com_displacement"]
            target_average_velocity = tuple(x / motion_target.dt for x in target_displacement)
            target_average_momentum = coordination_evidence["target_average_angular_momentum"]
            displacement_error = math.dist(actual_displacement, target_displacement)
            average_velocity_error = math.dist(actual_velocity, target_average_velocity)
            interval_momentum_error = math.dist(actual_momentum, target_average_momentum)
            # [INTRODUCED 2026-11-29T21:44:58+08:00]
            # TASK: 7D-5 FIX-1
            # FUNCTION: KinematicBridgeExecutor._prepare_frame_result.endpoint_estimation
            # PURPOSE: Correct the measured interval velocity and momentum to the admitted endpoint estimate.
            # REASON: Keep the raw Tracker and inertia measurements available for interval tracking.
            predicted_interval_velocity = tuple(
                (b - a) / effective_dt
                for a, b in zip(
                    telemetry.state_current.com_position_world,
                    telemetry.state_next.com_position_world,
                )
            )
            velocity_correction = tuple(
                endpoint - average
                for endpoint, average in zip(
                    telemetry.state_next.com_velocity_world,
                    predicted_interval_velocity,
                )
            )
            momentum_correction = tuple(
                0.5 * (b - a)
                for a, b in zip(
                    telemetry.state_current.angular_momentum_about_com_world,
                    telemetry.state_next.angular_momentum_about_com_world,
                )
            )
            estimated_endpoint_velocity = tuple(
                measured + correction
                for measured, correction in zip(actual_velocity, velocity_correction)
            )
            estimated_endpoint_momentum = tuple(
                measured + correction
                for measured, correction in zip(actual_momentum, momentum_correction)
            )
            endpoint_velocity_error = math.dist(
                estimated_endpoint_velocity, motion_target.predicted_com_velocity_world,
            )
            endpoint_momentum_error = math.dist(
                estimated_endpoint_momentum, motion_target.predicted_angular_momentum_about_com_world,
            )
            momentum_limit = max(0.1, 0.1 * math.hypot(*target_average_momentum))
            if not all(math.isfinite(x) for x in (
                *actual_displacement, *actual_velocity, *actual_momentum, *actual_omega,
                *(x for rate in actual_local_rates.values() for x in rate),
                *predicted_interval_velocity, *velocity_correction, *momentum_correction,
                *estimated_endpoint_velocity, *estimated_endpoint_momentum,
                displacement_error, average_velocity_error, interval_momentum_error,
                endpoint_velocity_error, endpoint_momentum_error, momentum_limit,
            )):
                raise ValueError("ARTICULATED_TRACKING_FAILURE: non-finite feedback")
            if displacement_error > 0.005 or interval_momentum_error > momentum_limit:
                raise ValueError(
                    f"ARTICULATED_TRACKING_FAILURE: frame {frame}, CoM displacement error "
                    f"{displacement_error:.9g} m, interval angular momentum error "
                    f"{interval_momentum_error:.9g} kg*m^2/s (limit {momentum_limit:.9g})"
                )
            feedback_state = replace(
                feedback_state,
                com_velocity_world=estimated_endpoint_velocity,
                angular_momentum_about_com_world=estimated_endpoint_momentum,
            )
            # [INTRODUCED 2026-11-29T21:44:58+08:00]
            # TASK: 7D-5 FIX-1
            # FUNCTION: KinematicBridgeExecutor._prepare_frame_result.contact_transition
            # PURPOSE: Record contact identity changes at the committed frame boundary.
            # REASON: Keep source-interval forces and unmodeled onset impulses distinct.
            source_contact_ids = {
                record.contact_id for record in self.last_multi_contact.effective_contacts.values()
            }
            target_contact_ids = {
                record.contact_id for record in multi_contact.effective_contacts.values()
            }
            added = tuple(sorted(target_contact_ids - source_contact_ids))
            removed = tuple(sorted(source_contact_ids - target_contact_ids))
            if added:
                coordination_evidence["contact_transition_note"] = "CONTACT_ONSET_NO_IMPULSE_MODEL"
            coordination_evidence.update(
                actual_com_displacement=actual_displacement,
                actual_com_velocity_world=actual_velocity,
                actual_angular_momentum_world=actual_momentum,
                actual_root_angular_velocity_world=actual_omega,
                actual_joint_angular_velocities_local_rad_per_sec=actual_local_rates,
                actual_com_displacement_error=displacement_error,
                actual_average_velocity_error=average_velocity_error,
                actual_angular_momentum_interval_error=interval_momentum_error,
                actual_endpoint_velocity_error=endpoint_velocity_error,
                actual_endpoint_angular_momentum_error=endpoint_momentum_error,
                estimated_endpoint_com_velocity_world=estimated_endpoint_velocity,
                estimated_endpoint_angular_momentum_world=estimated_endpoint_momentum,
                endpoint_velocity_correction_world=velocity_correction,
                endpoint_momentum_correction_world=momentum_correction,
                predicted_interval_com_velocity_world=predicted_interval_velocity,
                feedback_time_semantics="MEASURED_INTERVAL_CORRECTED_ENDPOINT_ESTIMATE",
                contact_ids_added=added,
                contact_ids_removed=removed,
                contact_transition=bool(added or removed),
                impact_resolved=False,
            )
        # [INTRODUCED 2026-12-02T13:39:21+08:00]
        # TASK: 全身统一架构收敛 / Bridge 多重生产路径与控制权收敛
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
        # PURPOSE: Verify native IK feedback for every production candidate.
        # REASON: The articulated posture checks also apply when no physical interval was integrated.
        # [INTRODUCED 2026-11-29T22:04:51+08:00]
        # TASK: 7D-5 FIX-2
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
        # PURPOSE: Sample the controller transforms and joint orientations after production IK evaluation.
        # REASON: Distinguish finite candidates from actual controller writes and evaluated feedback in precommit.
        # [INTRODUCED 2026-12-02T14:47:49+08:00]
        # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
        # PURPOSE: Verify the whole candidate against evaluated geometry inside the existing precommit callback.
        # REASON: Native controller checks alone do not validate the Root, axial joints, shoulders and direct limb execution.
        candidate_pose = coordination_evidence.pop("candidate_pose")
        position_limit = 0.005
        rotation_limit = math.radians(1.0)
        if set(candidate_pose.bone_world_matrices) != set(pose.bone_world_matrices):
            raise ValueError("ARTICULATED_TRACKING_FAILURE: actual and candidate bone topology differ")
        configuration_errors = {}
        for bone, candidate_matrix in candidate_pose.bone_world_matrices.items():
            actual_matrix = Matrix(pose.bone_world_matrices[bone])
            expected_matrix = Matrix(candidate_matrix)
            position_error = math.dist(actual_matrix.translation, expected_matrix.translation)
            rotation_error = relative_angular_velocity(
                expected_matrix.to_quaternion(), actual_matrix.to_quaternion(), 1.0, frame="world",
            ).length
            if (not math.isfinite(position_error) or position_error > position_limit
                    or not math.isfinite(rotation_error) or rotation_error > rotation_limit):
                raise ValueError(
                    f"ARTICULATED_TRACKING_FAILURE: {bone} candidate pose error "
                    f"{position_error:.9g} m, {math.degrees(rotation_error):.9g} deg"
                )
            configuration_errors[bone] = (position_error, rotation_error)
        root_position_error = math.dist(candidate_pose.root_position, pose.root_position)
        root_rotation_error = relative_angular_velocity(
            Quaternion(candidate_pose.root_orientation_quat), Quaternion(pose.root_orientation_quat),
            1.0, frame="world",
        ).length
        if (not math.isfinite(root_position_error) or root_position_error > position_limit
                or not math.isfinite(root_rotation_error) or root_rotation_error > rotation_limit):
            raise ValueError(
                f"ARTICULATED_TRACKING_FAILURE: CharacterRoot candidate pose error "
                f"{root_position_error:.9g} m, {math.degrees(root_rotation_error):.9g} deg"
            )
        configuration_errors["CharacterRoot"] = (root_position_error, root_rotation_error)

        # [INTRODUCED 2026-12-02T14:49:16+08:00]
        # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
        # PURPOSE: Compare commanded native participation with measured actuator weights.
        # REASON: An aligned endpoint alone cannot prove that the rig executed the admitted configuration.
        native_commands = coordination_evidence["ik_controller_targets"]
        for limb, measured_influences in pose.limb_constraint_influences.items():
            expected_influence = 1.0 if limb in native_commands else 0.0
            if any(value != expected_influence for value in measured_influences.values()):
                raise ValueError(f"ARTICULATED_TRACKING_FAILURE: {limb} actual actuator influence differs from command")
        actual_ik_controls = {}
        actual_world = pose.bone_world_matrices
        for limb, command in native_commands.items():
            side = limb[-1]
            is_foot = limb.startswith("foot")
            # [UPDATED 2026-12-03T14:56:51+08:00] TASK: 全身统一架构收敛 / 6-1
            # _prepare_frame_result reads the executing armature's bound controls for actual feedback.
            if is_foot:
                controls = frame_resources["leg_controls"]
                ik_obj = controls[IK_TARGET_NAMES[side]]
                pole_obj = controls[POLE_TARGET_NAMES[side]]
            else:
                controls = frame_resources["arm_controls"]
                ik_obj = controls[ARM_IK_TARGET_NAMES[side]]
                pole_obj = controls[ARM_POLE_TARGET_NAMES[side]]

            ik_matrix = ik_obj.matrix_world
            pole_world = tuple(pole_obj.matrix_world.translation)
            if (not all(math.isfinite(v) for v in (*ik_matrix.translation, *pole_world))
                    or (command["pole_world_xyz"] is not None
                        and math.dist(pole_world, command["pole_world_xyz"]) > 1e-5)):
                raise ValueError(f"ARTICULATED_TRACKING: {limb} executed Pole differs from command")
            rotations = {}
            errors = {}
            candidates = command["candidate_joint_rotations_rad"]
            for bone, candidate in candidates.items():
                parent = pose.bone_parent_names[bone]
                actual_local = (
                    Matrix(pose.bone_rest_parent_matrices[bone]).inverted()
                    @ Matrix(actual_world[parent]).inverted() @ Matrix(actual_world[bone])
                )
                actual_rotation = actual_local.to_quaternion()
                rotations[bone] = tuple(actual_rotation)
                errors[bone] = relative_angular_velocity(
                    Euler(candidate, "XYZ").to_quaternion(), actual_rotation,
                    1.0, frame="world",
                ).length

            # [INTRODUCED 2026-11-29T22:21:26+08:00]
            # TASK: 7D-5 FIX-2
            # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
            # PURPOSE: Gate measured IK joint rotations and hinge positions in precommit.
            # REASON: Reject candidates that the native rig does not reproduce before frame state is published.
            for bone, error in errors.items():
                if not math.isfinite(error) or error > rotation_limit:
                    raise ValueError(
                        f"ARTICULATED_TRACKING_FAILURE: {limb}/{bone} candidate joint error "
                        f"{math.degrees(error):.9g} deg"
                    )

            hinge = f"shin.{side}" if is_foot else f"forearm.{side}"
            actual_hinge = tuple(Matrix(actual_world[hinge]).translation)
            candidate_hinge = command["candidate_hinge_world_xyz"]
            hinge_error = math.dist(actual_hinge, candidate_hinge)
            if not math.isfinite(hinge_error) or hinge_error > position_limit:
                raise ValueError(
                    f"ARTICULATED_TRACKING_FAILURE: {limb} hinge tracking error {hinge_error:.9g} m"
                )

            actual_ik_controls[limb] = {
                "controller_endpoint_world_xyz": tuple(ik_matrix.translation),
                "controller_orientation_quat_world": tuple(ik_matrix.to_quaternion()),
                "controller_pole_world_xyz": pole_world,
                "actual_endpoint_world_xyz": tuple(pose.end_effectors[limb]),
                "actual_joint_quaternions": rotations,
                "candidate_joint_rotation_error_rad": errors,
                "actual_hinge_world_xyz": actual_hinge,
                "candidate_hinge_error_m": hinge_error,
                "constraint_influences": dict(pose.limb_constraint_influences[limb]),
            }
        coordination_evidence.update(
            actual_ik_controls=actual_ik_controls,
            actual_configuration_errors=configuration_errors,
            actual_tracking_satisfied=True,
        )
        # [INTRODUCED 2026-12-01T23:44:47+08:00]
        # TASK: 全身统一架构收敛 / 初始化与连续帧统一求解生命周期
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
        # PURPOSE: Label the measured initial endpoint and its configured initial rates.
        # REASON: Expose first-frame feedback without assigning motion to a preceding interval.
        if initializing:
            coordination_evidence.update(
                actual_com_position_world=pose.com_world,
                actual_com_velocity_world=velocity.com_linear_velocity,
                actual_angular_momentum_world=inertia_state.angular_momentum_body_com,
                actual_root_angular_velocity_world=velocity.root_angular_velocity,
                feedback_time_semantics="MEASURED_INITIAL_CONFIGURATION",
            )
        # [INTRODUCED 2026-12-02T13:39:21+08:00]
        # TASK: 全身统一架构收敛 / Bridge 多重生产路径与控制权收敛
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
        # PURPOSE: Build the single measured source tuple before publication.
        # REASON: Keep absent dynamics state and telemetry explicit in kinematic sequences.
        next_source = (kin_result, feedback_state, constraints, inertia_state, telemetry)
        if motion_target is not None:
            feedback_error = {}
            for name, actual, predicted in (
                ("root_position", pose.root_position, motion_target.root_position_world),
                ("com_position", feedback_state.com_position_world, motion_target.predicted_com_position_world),
                ("com_velocity", feedback_state.com_velocity_world, motion_target.predicted_com_velocity_world),
                ("angular_momentum", feedback_state.angular_momentum_about_com_world,
                 motion_target.predicted_angular_momentum_about_com_world),
            ):
                error = tuple(a - b for a, b in zip(actual, predicted))
                norm = math.hypot(*error)
                if not math.isfinite(norm):
                    raise ValueError(f"Non-finite {name} feedback error at frame {frame}")
                feedback_error[name] = {"vector": error, "norm": norm}
            dot = math.fsum(a * b for a, b in zip(feedback_state.orientation_quat_world,
                                                  motion_target.root_orientation_quat_world))
            feedback_error["orientation_rad"] = 2.0 * math.acos(min(1.0, abs(dot)))

        if reference_planned.root_orientation_quat_world is None:
            fx, fy, _ = forward_unit_vector_from_yaw(reference_planned.root_yaw_deg)
            planned_vel = (fx * reference_planned.speed_mps, fy * reference_planned.speed_mps, 0.0)
            planned_acc = (fx * reference_planned.accel_mps2, fy * reference_planned.accel_mps2, 0.0)
        else:
            from src.motion.framework import validate_root_orientation_quat_world

            ref_quat = validate_root_orientation_quat_world(reference_planned.root_orientation_quat_world)
            forward = Quaternion(ref_quat) @ Vector((0.0, 1.0, 0.0))
            planned_vel = tuple(component * reference_planned.speed_mps for component in forward)
            planned_acc = tuple(component * reference_planned.accel_mps2 for component in forward)

        # [INTRODUCED 2026-12-02T13:39:21+08:00]
        # TASK: 全身统一架构收敛 / Bridge 多重生产路径与控制权收敛
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
        # PURPOSE: Publish actual Root and contact state in both kinematic and dynamic sequences.
        # REASON: Preserve action intent in separate reference fields.
        motion_state = MotionState(
            frame=frame,
            time_sec=time_sec_f,
            position=pose.root_position,
            orientation_deg=pose.root_orientation_euler_deg,
            velocity=velocity.root_linear_velocity,
            acceleration=velocity.root_linear_acceleration,
            root_orientation_quat_world=pose.root_orientation_quat,
            mode=planned.motion_mode,
            gait_phase=planned.gait_phase,
            is_airborne=multi_contact.is_flight,
            params={
                "step_index": planned.active_step_index,
                "com_world": com_world,
                "support_type": multi_contact.support_type.value,
                "tracking_errors_m": tracking_errors,
                "has_rom_violation": wbc_res.has_rom_violation,
                "dt_seconds": effective_dt,
                "planned_linear_velocity": planned_vel,
                "planned_speed_mps": reference_planned.speed_mps,
                "planned_linear_acceleration": planned_acc,
                "planned_root_yaw_deg": reference_planned.root_yaw_deg,
                "planned_root_orientation_quat_world": reference_planned.root_orientation_quat_world,
            },
        )
        if feedback_error is not None:
            motion_state.params["dynamics_feedback_error"] = feedback_error

        motion_state = enrich_motion_state_with_kinematics(motion_state, kin_result)
        motion_state = enrich_motion_state_with_contacts(motion_state, multi_contact)
        motion_state = enrich_motion_state_with_inertia(motion_state, inertia_state)

        overall_success = wbc_res.success and (len(unmet) == 0)

        execution_result = BridgeExecutionResult(
            success=overall_success,
            frame=frame,
            wbc_result=wbc_res,
            motion_state=motion_state,
            unmet_constraints=unmet,
            tracking_errors=tracking_errors,
            rom_violations=rom_viols,
            com_world=com_world,
            support_type=multi_contact.support_type.value,
            inertia_state=inertia_state,
            contact_geometry_errors=contact_geom_errors,
            multi_contact=multi_contact,
            body_motion_state=kin_result,
            dynamics_telemetry=telemetry,
            dynamics_motion_target=motion_target,
            dynamics_feedback_state=feedback_state,
            dynamics_bootstrap=dynamics_enabled and initializing,
            articulated_coordination=coordination_evidence,
        )
        return execution_result, kin_result, active_limb_targets, next_source
