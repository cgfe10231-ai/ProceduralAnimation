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
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

import bpy
from mathutils import Euler, Matrix, Quaternion, Vector

from src.config import PipelineConfig
from src.motion.body_inertia import (
    DEFAULT_15_SEGMENT_INERTIA_MODEL,
    BodyInertiaModel,
    InertiaTensor,
    WholeBodyInertiaState,
    compute_body_centroidal_momentum_matrix,
    compute_whole_body_inertia,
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
    SupportType,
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
    forward_unit_vector_from_yaw,
)
from src.motion.joint_limits import JointModel, normalize_angle_rad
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
    HIP_X_OFFSET,
    KNEE_REST_Z,
    POLE_FORWARD_OFFSET,
    IK_TARGET_NAMES,
    POLE_TARGET_NAMES,
)


# =============================================================================
# 1. Planned Motion Intermediate Representation
# =============================================================================

@dataclass
class PlannedFootTarget:
    """Kinematic target for a single foot at a discrete time step."""
    world_xyz: Tuple[float, float, float]
    is_locked: bool = False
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
    """Kinematic target for a single hand at a discrete time step."""
    world_xyz: Tuple[float, float, float]
    rotation_deg: Optional[Tuple[float, float, float]] = None
    enabled: bool = False  # False = hand in FK mode; True = hand in IK mode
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

    # Hand kinematics (IK mode or FK mode)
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
) -> WholeBodyControlTargets:
    """Convert a `KinematicPlannedPose` into standardized `WholeBodyControlTargets`.

    Guarantees:
    - Zero loss of root, pelvis, spine, neck, head, and limb coordinates.
    - Explicit FK/IK arbitration: when `hand_tgt.enabled == False`, arm IK is disabled
      and FK joint rotations in `fk_joint_rotations_deg` take complete control.
    - Explicit foot support lock flag forwarding: `is_locked` is propagated so
      WholeBodyController will not attempt to unlock or overwrite a stance foot.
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
        if hand is not None and hand.enabled:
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
    reference_only = not initializing and motion_target is None
    constrained_interval = motion_target is not None
    if initializing:
        if (source_body is not None or source_endpoint_state is not None
                or source_contacts is not None or source_constraints
                or constrained_interval or planned_reference_pose is not None):
            raise ValueError("ARTICULATED_INFEASIBLE: initialization cannot carry interval state")
        pose = initial_pose
        if (type(pose.frame) is not int or type(planned.frame) is not int
                or pose.frame != planned.frame or pose.time_sec != planned.time_seconds
                or not math.isfinite(pose.time_sec)):
            raise ValueError("ARTICULATED_INFEASIBLE: initialization sample does not match its frame")
        dt = None
    else:
        if source_body is None or source_contacts is None:
            raise ValueError("ARTICULATED_INFEASIBLE: missing pose or contacts for interval solve")
        pose = source_body.pose
        dt = planned.time_seconds - pose.time_sec if reference_only else motion_target.dt
        target_source_frame = pose.frame if reference_only else motion_target.source_frame
        target_frame = planned.frame if reference_only else motion_target.target_frame
        source_time = pose.time_sec if reference_only else motion_target.source_time_sec
        target_time = planned.time_seconds if reference_only else motion_target.target_time_sec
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
        # [INTRODUCED 2026-11-29T21:44:58+08:00]
        # TASK: 7D-5 FIX-1
        # FUNCTION: coordinate_articulated_planned_pose.source_endpoint
        # PURPOSE: Admit the committed endpoint back into the centroidal coordination interval.
        # REASON: Use endpoint momentum for the target while retaining evaluated inertia for the CMM.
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
    if not initializing:
        momentum_columns, _, angular_columns = compute_body_centroidal_momentum_matrix(
            pose, source_inertia, mass_distribution,
        )
        if columns != momentum_columns:
            raise ValueError("ARTICULATED_INFEASIBLE: geometric and momentum columns differ")

    world = pose.bone_world_matrices
    rest = pose.bone_rest_parent_matrices
    parents = pose.bone_parent_names
    dofs = pose.joint_allowed_dofs
    modes = pose.joint_control_modes
    influences = pose.limb_constraint_influences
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
        if bone == "root":
            expected = ("FIXED_ROOT_BONE",)
        elif bone == "pelvis":
            expected = ("PELVIS_CANDIDATE",)
        elif bone in ("spine", "neck", "head"):
            expected = ("AXIAL_FK_CANDIDATE",)
        elif bone.startswith(("thigh.", "shin.", "foot.")):
            expected = ("LEG_IK_RESERVED",)
        else:
            expected = ("ARM_FK_CANDIDATE", "ARM_IK_RESERVED")
        if modes[bone] not in expected:
            raise ValueError(f"ARTICULATED_INFEASIBLE: {bone} control mode {modes[bone]!r}")
    targets = {"foot_L": planned.foot_L, "foot_R": planned.foot_R,
               "hand_L": planned.hand_L, "hand_R": planned.hand_R}
    # [INTRODUCED 2026-11-29T22:04:51+08:00]
    # TASK: 7D-5 FIX-2
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Classify native two-bone controls before creating solver variables.
    # REASON: Exclude intrinsic directions the native controller cannot independently execute.
    chains = {}
    for limb, target in targets.items():
        weights = influences[limb]
        if set(weights) != {"ik", "rotation"} or any(
            isinstance(x, bool) or not isinstance(x, Real) or not math.isfinite(x) or not 0.0 <= x <= 1.0
            for x in weights.values()
        ):
            raise ValueError(f"ARTICULATED_INFEASIBLE: missing or invalid {limb} constraints")
        side = limb[-1]
        if limb.startswith("foot"):
            if any(weight != 1.0 for weight in weights.values()):
                raise ValueError(f"ARTICULATED_INFEASIBLE: {limb} requires full leg IK")
            chains[limb] = (f"thigh.{side}", f"shin.{side}", f"foot.{side}")
        else:
            is_ik = target is not None and target.enabled
            if is_ik:
                weight = target.weight
                if isinstance(weight, bool) or not isinstance(weight, Real) or not math.isfinite(weight) or not 0.0 <= weight <= 1.0:
                    raise ValueError(f"ARTICULATED_INFEASIBLE: invalid {limb} target weight")
                is_ik = weight > 0.0
            actual_mode = "ARM_IK_RESERVED" if any(weights.values()) else "ARM_FK_CANDIDATE"
            target_mode = "ARM_IK_RESERVED" if is_ik else "ARM_FK_CANDIDATE"
            # [INTRODUCED 2026-12-01T23:43:39+08:00]
            # TASK: 全身统一架构收敛 / 初始化与连续帧统一求解生命周期
            # FUNCTION: coordinate_articulated_planned_pose
            # PURPOSE: Classify the first native command from the requested full control mode.
            # REASON: The initial rig geometry can be sampled before WBC activates or releases the existing arm controls.
            arm_bones = tuple(f"{name}.{side}" for name in ("shoulder", "upper_arm", "forearm", "hand"))
            if any(modes[bone] != actual_mode for bone in arm_bones) or (
                actual_mode != target_mode and not initializing
            ):
                raise ValueError(f"ARTICULATED_INFEASIBLE: {limb} control mode transition")
            if target is not None and (
                target.position_space not in ("WORLD", "ROOT_LOCAL")
                or (target.position_space == "ROOT_LOCAL" and (target.is_locked or target.contact_intent))
            ):
                raise ValueError(f"ARTICULATED_INFEASIBLE: invalid {limb} target space or lock")
            # [INTRODUCED 2026-11-29T22:21:26+08:00]
            # TASK: 7D-5 FIX-2
            # FUNCTION: coordinate_articulated_planned_pose
            # PURPOSE: Require full influence for modeled native arm IK.
            # REASON: The evaluated snapshot lacks the unblended FK input needed to model partial influence.
            if is_ik:
                if target.weight != 1.0 or (not initializing and any(value != 1.0 for value in weights.values())):
                    raise ValueError(
                        f"ARTICULATED_PARTIAL_IK_UNMODELED: {limb}; "
                        "the evaluated snapshot does not expose "
                        "the unblended FK input required to model "
                        "partial native IK influence"
                    )

                chains[limb] = (
                    f"upper_arm.{side}",
                    f"forearm.{side}",
                    f"hand.{side}",
                )
            # [INTRODUCED 2026-12-01T23:44:47+08:00]
            # TASK: 全身统一架构收敛 / 初始化与连续帧统一求解生命周期
            # FUNCTION: coordinate_articulated_planned_pose
            # PURPOSE: Allocate the first arm commands in the requested native mode and retain the modeled control metadata.
            # REASON: Do not require the initial geometry sample to have already executed the mode selected by WBC.
            if initializing:
                if tuple(weights.values()) not in ((0.0, 0.0), (1.0, 1.0)):
                    raise ValueError(f"ARTICULATED_PARTIAL_IK_UNMODELED: {limb} initial evaluated influence")
                modes = {**modes, **dict.fromkeys(arm_bones, target_mode)}
                influences = {**influences, limb: dict.fromkeys(weights, float(is_ik))}
    native_axes = {}
    for upper, hinge, endpoint in chains.values():
        native_axes.update({upper: ("X", "Y", "Z"), hinge: ("X",), endpoint: ("X", "Y", "Z")})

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
    if not initializing:
        predicted_com = pose.com_world if reference_only else motion_target.predicted_com_position_world
        predicted_com_velocity = (source_body.velocity.com_linear_velocity if reference_only
                                  else motion_target.predicted_com_velocity_world)
        predicted_momentum = (source_inertia.angular_momentum_body_com if reference_only
                              else motion_target.predicted_angular_momentum_about_com_world)
        spatial_inputs.update({
            "predicted CoM": (predicted_com, 3),
            "predicted CoM velocity": (predicted_com_velocity, 3),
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
        if target is not None:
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
    local_translations = {}
    variable_axes = {}
    direct = []
    reserved = []
    axis_names = ("X", "Y", "Z")
    linear_pelvis = None
    reference_world = planned_reference_pose.bone_world_matrices if planned_reference_pose is not None else None
    for bone, parent in parents.items():
        if parent is None:
            continue
        local = Matrix(rest[bone]).inverted() @ Matrix(world[parent]).inverted() @ Matrix(world[bone])
        actual = tuple(local.to_euler("XYZ"))
        angles[bone] = actual
        local_translations[bone] = local.translation.copy()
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
        if modes[bone].endswith("_RESERVED"):
            allowed = tuple(axis for axis in allowed if axis in native_axes.get(bone, ()))
        indices = [axis_names.index(axis) for axis in allowed]
        selected = euler_to_tangent[:, indices]
        row = columns.index(("JOINT_ROTATION", bone, "X"))
        variable_axes[bone] = tuple(zip(indices, range(len(basis_columns), len(basis_columns) + len(indices))))
        for vector in selected.T:
            mapping = np.zeros(len(columns))
            mapping[row:row + 3] = vector
            basis_columns.append(mapping)
        if modes[bone].endswith("_RESERVED"):
            reserved.append(bone)
        else:
            direct.append(bone)
        if reference_world is not None:
            reference_local = (Matrix(rest[bone]).inverted() @ Matrix(reference_world[parent]).inverted()
                               @ Matrix(reference_world[bone]))
            target = reference_local.to_euler("XYZ", Euler(actual, "XYZ"))
            ref.extend(normalize_angle_rad(target[i] - actual[i]) for i in indices)
        elif modes[bone].endswith("_RESERVED") and constrained_interval:
            measured = source_body.velocity.joint_angular_velocities.get(bone)
            if measured is None or len(measured) != 3 or not all(math.isfinite(x) for x in measured):
                raise ValueError(f"ARTICULATED_INFEASIBLE: invalid measured local rate for {bone}")
            reference_rates, _, _, _ = np.linalg.lstsq(selected, measured, rcond=1e-10)
            ref.extend(reference_rates * dt)
        else:
            target = (getattr(planned, fields[bone]) if bone in fields
                      else planned.fk_joint_rotations_deg.get(bone))
            ref.extend(0.0 if target is None else normalize_angle_rad(math.radians(target[i]) - actual[i])
                       for i in indices)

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
    if not initializing:
        ah = np.asarray(angular_columns, dtype=float).T
        delta_c = np.asarray(predicted_com) - np.asarray(pose.com_world)
        h_mid = (np.asarray(source_endpoint_state.angular_momentum_about_com_world)
                 + np.asarray(predicted_momentum)) * 0.5
    inertia_scale = source_inertia.inertia_tensor_body_com.trace() / 3.0
    if not math.isfinite(inertia_scale) or inertia_scale <= 0.0:
        raise ValueError("ARTICULATED_INFEASIBLE: invalid inertia scaling")
    active_contacts = {} if initializing else source_contacts.effective_contacts
    if not initializing:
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

    source_arm_world = Matrix(world["root"]) @ Matrix(rest["root"]).inverted()
    rest_matrices = {name: Matrix(matrix) for name, matrix in rest.items()}
    rest_absolute = {"root": rest_matrices["root"]}
    for bone, parent in parents.items():
        if parent is not None:
            rest_absolute[bone] = rest_absolute[parent] @ rest_matrices[bone]
    source_rotations = {bone: Euler(value, "XYZ").to_quaternion() for bone, value in angles.items()}
    segments = tuple(mass_distribution.segments)
    local_centers = {
        segment.segment_id: Matrix(world[segment.bone_name]).inverted() @ Vector(pose.segment_positions[segment.segment_id])
        for segment in segments
    }
    limits = {bone: joint_model.get_spec(bone) for bone in angles if bone != "pelvis"}
    anchor_targets = {}
    anchored_hands = set()
    for limb in chains:
        target = targets[limb]
        record = active_contacts.get(limb)
        hand = limb.startswith("hand")
        explicit = None if hand else target.contact_anchor_world_xyz
        if hand and record is not None and (target.is_locked or target.contact_intent):
            anchored_hands.add(limb)
        if limb in anchored_hands or (not hand and target.is_locked and (record is not None or explicit is not None)):
            anchor_targets[limb] = (
                Vector(explicit if explicit is not None else record.world_position),
                Vector(record.body_local_anchor if record is not None else DEFAULT_LIMB_LOCAL_ANCHORS[limb]),
            )

    specs = []
    if constrained_interval:
        specs.extend((("com_displacement", 1e-6, 1.0), ("angular_momentum_integral", 1e-5, inertia_scale)))
    for limb in chains:
        specs.append((f"{limb}_anchor" if limb in anchor_targets else f"{limb}_endpoint", 1e-5, 1.0))
        if targets[limb].rotation_deg is not None and (limb.startswith("hand") or limb not in anchor_targets):
            specs.append((f"{limb}_rotation", 1e-5, 1.0))
        if targets[limb].pole_hint_world_xyz is not None:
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
        displacement = (Matrix.Translation(Vector(root_position)) @ delta_rotation.to_matrix().to_4x4()
                        @ Matrix.Translation(-Vector(pose.root_position)))
        arm_world = displacement @ source_arm_world
        matrices = {"root": displacement @ Matrix(world["root"])}
        eulers = {}
        for bone, parent in parents.items():
            if parent is None:
                continue
            axes = variable_axes[bone]
            vector = [0.0, 0.0, 0.0]
            for axis, index in axes:
                vector[axis] = float(values[index])
            tangent = Vector(vector)
            delta = Quaternion(tangent.normalized(), tangent.length) if tangent.length else Quaternion()
            local_rotation = source_rotations[bone] @ delta
            euler = list(local_rotation.to_euler("XYZ", Euler(angles[bone], "XYZ")))
            allowed = {axis for axis, _ in axes}
            spec = limits.get(bone)
            if spec is not None:
                for axis in range(3):
                    if axis not in allowed:
                        euler[axis] = 0.0
                if initial:
                    euler = list(spec.clamp_euler_rad(*euler)[0])
                    if bone.startswith("shin."):
                        euler[0] = min(0.0, euler[0])
                if (any(value < low - 1e-7 or value > high + 1e-7
                        for value, low, high in zip(euler, spec.min_rad, spec.max_rad))
                        or (bone.startswith("shin.") and euler[0] > 0.0)
                        or spec.validate_euler_rad(*euler, tolerance_deg=math.degrees(1e-7)) is not None):
                    return None
            eulers[bone] = tuple(euler)
            translation = Vector(pelvis_location) if bone == "pelvis" else local_translations[bone]
            matrices[bone] = (matrices[parent] @ rest_matrices[bone] @ Matrix.Translation(translation)
                              @ Euler(euler, "XYZ").to_matrix().to_4x4())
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
            # [INTRODUCED 2026-12-01T23:44:47+08:00]
            # TASK: 全身统一架构收敛 / 初始化与连续帧统一求解生命周期
            # FUNCTION: coordinate_articulated_planned_pose.evaluate_candidate
            # PURPOSE: Record the modeled native modes on the candidate snapshot.
            # REASON: The planned initialization reference is separate from the rig's measured mode before dispatch.
            joint_control_modes=modes,
            limb_constraint_influences=influences,
        )
        # [INTRODUCED 2026-12-01T23:43:39+08:00]
        # TASK: 全身统一架构收敛 / 初始化与连续帧统一求解生命周期
        # FUNCTION: coordinate_articulated_planned_pose.evaluate_candidate
        # PURPOSE: Evaluate finite geometry in both solves and measure motion only across a real interval.
        # REASON: Avoid attaching fictitious derivatives or momentum errors to first-frame trial poses.
        velocity = inertia = None
        residual = []
        if not initializing:
            velocity = compute_differential_velocity(candidate, pose, dt)
            inertia = compute_whole_body_inertia_from_snapshots(candidate, velocity, inertia_model)
            if constrained_interval:
                displacement_com = np.asarray(candidate.com_world) - np.asarray(pose.com_world)
                momentum = np.asarray(inertia.angular_momentum_body_com)
                residual.extend((displacement_com - delta_c, (momentum - h_mid) * dt))
        for limb, (upper, hinge, endpoint) in chains.items():
            target = targets[limb]
            is_hand = limb.startswith("hand")
            start, knee, ankle = (matrices[name].translation for name in (upper, hinge, endpoint))
            if limb in anchor_targets:
                anchor, offset = anchor_targets[limb]
                residual.append(tuple(matrices[endpoint] @ offset - anchor))
            else:
                goal = Vector(target.world_xyz)
                if is_hand and target.position_space == "ROOT_LOCAL":
                    goal = Vector(root_position) + orientation @ (q_plan.conjugated() @ (goal - Vector(plan_root)))
                residual.append(tuple(ankle - goal))
            if target.rotation_deg is not None and (is_hand or limb not in anchor_targets):
                goal = Euler(tuple(math.radians(v) for v in target.rotation_deg), "XYZ").to_quaternion()
                if not is_hand:
                    goal = arm_world.to_quaternion() @ rest_absolute[endpoint].to_quaternion() @ goal
                residual.append(tuple(relative_angular_velocity(matrices[endpoint].to_quaternion(), goal, 1.0, frame="world")))
            if target.pole_hint_world_xyz is not None:
                pole = Vector(target.pole_hint_world_xyz)
                if is_hand and target.position_space == "ROOT_LOCAL":
                    pole = Vector(root_position) + orientation @ (q_plan.conjugated() @ (pole - Vector(plan_root)))
                plane = (ankle - start).cross(pole - start)
                if plane.length <= 1e-8:
                    return None
                residual.append(((knee - start).dot(plane.normalized()),))
        residual = np.concatenate(residual)
        if not np.isfinite(residual).all():
            return None
        return residual, candidate, velocity, inertia, matrices, eulers, arm_world

    # [INTRODUCED 2026-12-01T20:57:22+08:00] TASK 7D-4. coordinate_articulated_planned_pose.chart_coordinates
    # Express a finite local rotation in the existing admitted tangent coordinates.
    def chart_coordinates(values, bone, local_rotation):
        tangent = relative_angular_velocity(source_rotations[bone], local_rotation, 1.0, frame="local")
        for axis, index in variable_axes[bone]:
            values[index] = tangent[axis]

    # [INTRODUCED 2026-12-01T20:57:22+08:00] TASK 7D-4. coordinate_articulated_planned_pose.analytic_seed
    # Seed knee flexion with finite two-bone lengths, including at the straight-leg singularity.
    def analytic_seed(values, evaluated):
        trial = values.copy()
        matrices, eulers, arm_world = evaluated[4:]
        for limb in ("foot_L", "foot_R"):
            target = targets[limb]
            upper, hinge, foot = chains[limb]
            hip, knee, ankle = (matrices[name].translation for name in (upper, hinge, foot))
            foot_rotation = matrices[foot].to_quaternion()
            if reference_only or limb not in anchor_targets:
                foot_rotation = (arm_world.to_quaternion() @ rest_absolute[foot].to_quaternion()
                                 @ Euler(tuple(math.radians(v) for v in target.rotation_deg), "XYZ").to_quaternion())
            if limb in anchor_targets:
                anchor, offset = anchor_targets[limb]
                goal = anchor - foot_rotation @ offset
            else:
                goal = Vector(target.world_xyz)
            axis = goal - hip
            distance = axis.length
            l1, l2 = rest_matrices[hinge].translation.length, rest_matrices[foot].translation.length
            if distance <= 1e-6 or distance < abs(l1 - l2) - 1e-7 or distance > l1 + l2 + 1e-7:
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
                chart_coordinates(trial, bone, rotation)
        return trial

    # [INTRODUCED 2026-12-01T20:57:22+08:00] TASK 7D-4. coordinate_articulated_planned_pose
    # Search the shared finite pose domain; only a verified iterate is dispatched.
    # Replace the authored Euler differences by finite local rotation differences.
    for bone, axes in variable_axes.items():
        values = list(angles[bone])
        for axis, index in axes:
            values[axis] = normalize_angle_rad(values[axis] + float(reference[index]))
        chart_coordinates(reference, bone, Euler(values, "XYZ").to_quaternion())
    initial = evaluate_candidate(reference, initial=True)
    if initial is None:
        raise ValueError("ARTICULATED_INFEASIBLE: authored finite initializer has no valid geometry")
    u = reference.copy()
    for bone, local in initial[5].items():
        chart_coordinates(u, bone, Euler(local, "XYZ").to_quaternion())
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

    authored_head = q_plan @ q_source.conjugated() @ Matrix(world["root"]).to_quaternion()
    for bone in ("pelvis", "spine", "neck", "head"):
        local = Euler(tuple(math.radians(value) for value in getattr(planned, fields[bone])), "XYZ")
        authored_head = authored_head @ rest_matrices[bone].to_quaternion() @ local.to_quaternion()
    authored_head.normalize()
    for iteration in range(64):
        f = evaluated[0]
        feasible = bool(np.all(residual_norms(f) <= tolerances))
        if feasible and np.linalg.norm(weights * (reference - u)) <= 1e-9:
            termination = "finite_constraints_satisfied"
            break
        jacobian = np.zeros((len(f), len(u)))
        directions = np.zeros(len(u), dtype=int)
        head_jacobian = np.zeros((3, len(u)))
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
                q0 = minus[4]["head"].to_quaternion() if minus is not None else current_head
                q1 = plus[4]["head"].to_quaternion() if plus is not None else current_head
                head_jacobian[:, index] = tuple(relative_angular_velocity(
                    q0, q1, 2e-4 if minus is not None and plus is not None else 1e-4, frame="world",
                ))
        if constrained_interval:
            _, _, _, candidate_com_columns = compute_body_geometric_jacobians(evaluated[1], mass_distribution)
            jacobian[:3, :3] = np.asarray(candidate_com_columns, dtype=float).T[:, :3]
        free = directions != 2
        step = np.zeros_like(u)
        for _ in range(len(u)):
            if not np.any(free):
                break
            matrix = jacobian[:, free] / scales[:, None]
            d_ref = reference[free] - u[free]
            # Consider the world head intent in the same angular scale as the joint reference.
            # Equality correction still has priority over this soft reference.
            preference_map = np.vstack((np.diag(weights[free]), inertia_scale * head_jacobian[:, free]))
            preference = np.concatenate((weights[free] * d_ref, inertia_scale * head_error))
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
        distance = np.linalg.norm(np.concatenate((weights*(u-reference), inertia_scale * head_error)))
        for halving in range(16):
            trial = u + step * (0.5 ** halving)
            candidate = evaluate_candidate(trial)
            if candidate is None:
                continue
            trial_feasible = np.all(residual_norms(candidate[0]) <= tolerances)
            trial_head = candidate[4]["head"].to_quaternion()
            trial_head_error = relative_angular_velocity(trial_head, authored_head, 1.0, frame="world")
            trial_distance = np.linalg.norm(np.concatenate((
                weights*(trial-reference), inertia_scale * np.asarray(tuple(trial_head_error)),
            )))
            if ((feasible and trial_feasible and trial_distance < distance)
                    or (not feasible and np.linalg.norm(candidate[0]/scales) < error)):
                u, evaluated = trial, candidate
                break
        else:
            termination = "finite_constraints_satisfied" if feasible else "no_improving_feasible_step"
            break
        iterations = iteration + 1
    raw_residual, candidate_pose, candidate_velocity, candidate_inertia, candidate_world, eulers, candidate_arm_world = evaluated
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
    validation = joint_model.validate_rotations({bone: values for bone, values in eulers.items() if bone != "pelvis"}, in_degrees=False)
    if not validation.is_valid:
        raise ValueError(f"ARTICULATED_INFEASIBLE: candidate ROM violations {validation.violations!r}")
    root_position, orientation = candidate_pose.root_position, candidate_pose.root_orientation_quat
    pelvis_location = tuple(linear_pelvis + u[6:9])
    candidate_degrees = {bone: tuple(math.degrees(value) for value in local) for bone, local in eulers.items()}
    fk = {bone: values for bone, values in planned.fk_joint_rotations_deg.items()
          if bone not in fields and modes[bone] == "ARM_FK_CANDIDATE"}
    for bone in direct:
        if modes[bone] == "ARM_FK_CANDIDATE":
            fk[bone] = candidate_degrees[bone]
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
            if limb in anchored_hands:
                record = active_contacts[limb]
                palm = record.compute_body_anchor_world_position(candidate_world[endpoint])
                compliance = record.check_geometric_compliance(palm)
                if not compliance.is_valid:
                    raise ValueError(f"ARTICULATED_INFEASIBLE: {limb} finite contact: {compliance.violation_reason}")
            target = replace(target, world_xyz=tuple(candidate_endpoint), rotation_deg=rotation,
                             pole_hint_world_xyz=pole, position_space="WORLD")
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
            world_rest = candidate_arm_world.to_quaternion() @ rest_absolute[endpoint].to_quaternion()
            controller_rotation = (world_rest.inverted() @ candidate_world[endpoint].to_quaternion()).to_euler("XYZ")
            rotation = tuple(math.degrees(value) for value in controller_rotation)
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
    geometric = basis @ u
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
        "direct_control_bones": ("CharacterRoot", *direct),
        "ik_reserved_bones": tuple(reserved),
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
            initial_candidate_pose=candidate_pose,
        )
    else:
        candidate_displacement = np.asarray(candidate_pose.com_world) - np.asarray(pose.com_world)
        evidence.update(
            source_frame=pose.frame,
            linear_com_displacement=tuple(jc @ geometric),
            linear_angular_momentum=tuple((ah @ geometric) / dt),
            candidate_com_displacement=tuple(float(x) for x in candidate_displacement),
            target_com_displacement=tuple(float(x) for x in delta_c),
            candidate_average_angular_momentum=tuple(candidate_inertia.angular_momentum_body_com),
            target_average_angular_momentum=tuple(float(x) for x in h_mid),
        )
        if reference_only:
            evidence["reference_state"] = (candidate_pose, candidate_velocity, candidate_inertia)
        else:
            evidence.update(
                finite_candidate_com_world=candidate_pose.com_world,
                finite_candidate_com_velocity_world=candidate_velocity.com_linear_velocity,
                finite_candidate_segment_positions=candidate_pose.segment_positions,
                finite_candidate_segment_orientations=candidate_pose.segment_orientations,
                finite_candidate_segment_linear_velocities=candidate_velocity.segment_linear_velocities,
                finite_candidate_segment_angular_velocities=candidate_velocity.segment_angular_velocities,
                finite_candidate_angular_momentum=candidate_inertia.angular_momentum_body_com,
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
    # [INTRODUCED 2026-11-29T16:35:01+08:00]
    # TASK: 7D-4
    # FUNCTION: BridgeExecutionResult.articulated_coordination
    # PURPOSE: Expose frame-local candidate and actual evidence for admitted coordination.
    # REASON: Omit coordination evidence from legacy and bootstrap frames.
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
    ) -> None:
        # [INTRODUCED 2026-11-28T21:33:34+08:00]
        # TASK: 7C-4
        # FUNCTION: KinematicBridgeExecutor.__init__.dynamics_config
        # PURPOSE: Validate the optional controller config and initialize causal source admission.
        # REASON: Keep the last measured source local to this executor.
        # [INTRODUCED 2026-11-29T16:35:01+08:00]
        # TASK: 7D-4
        # FUNCTION: enable_articulated_coordination admission
        # PURPOSE: Require an explicit Boolean and a valid dynamics config for articulated coordination.
        # REASON: Keep invalid requests out of the existing production scene owner.
        if type(enable_articulated_coordination) is not bool:
            raise ValueError("enable_articulated_coordination must be bool")
        if enable_articulated_coordination and not isinstance(dynamics_config, ClosedLoopControllerConfig):
            raise ValueError("Articulated coordination requires a valid dynamics_config")
        self.enable_articulated_coordination = enable_articulated_coordination
        if dynamics_config is not None and not isinstance(dynamics_config, ClosedLoopControllerConfig):
            raise TypeError("dynamics_config must be a ClosedLoopControllerConfig or None")
        self.dynamics_config = dynamics_config
        self.enable_environment_friction = enable_environment_friction
        self._last_dynamics_source: Optional[
            Union[
                Tuple[BodyMotionState, ForwardDynamicsState, Tuple[ContactConstraintSpec, ...]],
                # [INTRODUCED 2026-11-29T21:44:58+08:00]
                # TASK: 7D-5 FIX-1
                # FUNCTION: KinematicBridgeExecutor.__init__.committed_source
                # PURPOSE: Keep the admitted interval with the established feedback source tuple.
                # REASON: Use the existing publication and reset paths for temporal provenance.
                Tuple[
                    BodyMotionState, ForwardDynamicsState, Tuple[ContactConstraintSpec, ...],
                    WholeBodyInertiaState, Optional[ClosedLoopFrameTelemetry],
                ],
            ]
        ] = None
        self._dynamics_requires_reinitialization = False
        # [INTRODUCED 2026-11-28T22:19:49+08:00]
        # TASK: 7C-4 FIX-1 / BUG-02
        # FUNCTION: BUG-02 KinematicBridgeExecutor.__init__.committed_root_rotation_encoding
        # PURPOSE: Record which Root rotation representation the frame commit published.
        # REASON: Keep sequence identity independent of mutable scene properties and animation data.
        self._committed_root_rotation_encoding: Optional[str] = None
        self.armature_obj = armature_obj
        self.root_obj = root_obj or armature_obj.parent or bpy.data.objects.get("CharacterRoot")
        self.controller = controller or WholeBodyController(armature_obj=self.armature_obj, root_obj=self.root_obj)
        # [INTRODUCED 2026-11-29T16:35:01+08:00]
        # TASK: 7D-4
        # FUNCTION: KinematicBridgeExecutor.__init__.articulated_tracker
        # PURPOSE: Bind the single authoritative Tracker to the current controller's rig and ROM model.
        # REASON: Preserve the historical constructor arguments outside the opt-in path.
        if enable_articulated_coordination and (
            self.controller.armature_obj != self.armature_obj or self.controller.root_obj != self.root_obj
            or (kinematics_tracker is not None and (
                kinematics_tracker.armature_obj != self.armature_obj
                or kinematics_tracker.root_obj != self.root_obj
                or kinematics_tracker.joint_model != self.controller.joint_model
            ))
        ):
            raise ValueError("Articulated coordination requires the same controller and Tracker rig and joint model")
        self.kinematics_tracker = kinematics_tracker or BodyKinematicsTracker(
            armature_obj=self.armature_obj,
            root_obj=self.root_obj,
            mass_distribution=self.controller.mass_distribution,
            **({"joint_model": self.controller.joint_model} if enable_articulated_coordination else {}),
        )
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
        self._initial_reference_com_offset: Optional[Tuple[float, float, float]] = None
        self._reference_bootstrap_frame: Optional[int] = None

    def reset(self) -> None:
        """Reset internal sequential state tracker and differential kinematics cache."""
        self._last_time_sec = None
        self._last_frame = None
        self.last_multi_contact = None
        self.last_active_limb_targets = None
        # [INTRODUCED 2026-11-30T16:28:34+08:00]
        # TASK: 7D-5
        # FUNCTION: KinematicBridgeExecutor.reset
        # PURPOSE: Reset the independent reference with the frame sequence.
        # REASON: Avoid using reference derivatives across resets.
        self._reference_history = ()
        self._initial_reference_com_offset = None
        self._reference_bootstrap_frame = None
        # [INTRODUCED 2026-11-28T22:19:49+08:00]
        # TASK: 7C-4 FIX-1 / BUG-02
        # FUNCTION: BUG-02 KinematicBridgeExecutor.reset.root_rotation_encoding
        # PURPOSE: Clear the committed encoding when the frame sequence is reset.
        # REASON: Start a new encoding history while retaining the dynamics recovery gate.
        self._last_dynamics_source = None
        self._committed_root_rotation_encoding = None
        if hasattr(self.kinematics_tracker, "reset"):
            self.kinematics_tracker.reset()

    def execute_frame(
        self,
        planned: KinematicPlannedPose,
        keyframe: bool = True,
        enforce_rom_clamping: bool = False,
        dt: Optional[float] = None,
    ) -> BridgeExecutionResult:
        """Execute a single frame according to the official 6-phase pipeline protocol."""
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

        # [INTRODUCED 2026-11-29T22:21:26+08:00]
        # TASK: 7D-5 FIX-2
        # FUNCTION: KinematicBridgeExecutor.execute_frame
        # PURPOSE: Reject unsupported articulated hand weights after time admission.
        # REASON: Apply the same capability boundary to bootstrap and later frames before any dispatch.
        if self.enable_articulated_coordination:
            for limb, hand in (("hand_L", planned.hand_L), ("hand_R", planned.hand_R)):
                if hand is None or not hand.enabled:
                    continue

                weight = hand.weight
                if (
                    isinstance(weight, bool)
                    or not isinstance(weight, Real)
                    or not math.isfinite(weight)
                    or not 0.0 <= weight <= 1.0
                ):
                    raise ValueError(f"ARTICULATED_INFEASIBLE: invalid {limb} target weight")

                if 0.0 < weight < 1.0:
                    raise ValueError(f"ARTICULATED_PARTIAL_IK_UNMODELED: {limb}")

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
        dynamics_enabled = self.dynamics_config is not None
        if dynamics_enabled and self._dynamics_requires_reinitialization:
            raise RuntimeError("Dynamics sequence requires normal production reinitialization")

        telemetry = None
        motion_target = None
        coordination_evidence = None
        source = self._last_dynamics_source
        effective_planned = planned
        next_reference = None
        if dynamics_enabled:
            from src.motion.framework import validate_root_orientation_quat_world

            for hand in (planned.hand_L, planned.hand_R):
                if (hand is not None and hand.position_space == "ROOT_LOCAL"
                        and (hand.is_locked or hand.contact_intent)):
                    raise ValueError("A ROOT_LOCAL hand target cannot anchor a world contact")
            q_ref = planned.root_orientation_quat_world
            if q_ref is None:
                yaw = planned.root_yaw_deg
                if isinstance(yaw, bool) or not isinstance(yaw, (int, float)) or not math.isfinite(yaw):
                    raise ValueError("Dynamics requires finite legacy Root Yaw or a complete quaternion")
                half_yaw = math.radians(yaw) * 0.5
                q_ref = (math.cos(half_yaw), 0.0, 0.0, math.sin(half_yaw))
            q_ref = validate_root_orientation_quat_world(q_ref)
            effective_planned = replace(planned, root_orientation_quat_world=q_ref)
            # [INTRODUCED 2026-11-30T16:28:34+08:00]
            # TASK: 7D-5
            # FUNCTION: KinematicBridgeExecutor.execute_frame
            # PURPOSE: Resolve world support anchors independently of the ankle command.
            # REASON: Reuse committed environmental contact and query geometry only for new support.
            if self.enable_articulated_coordination:
                committed_contacts = self.last_multi_contact.lifecycle_active_contacts if self.last_multi_contact else {}
                support_targets = {}
                for limb, foot in (("foot_L", planned.foot_L), ("foot_R", planned.foot_R)):
                    if not foot.is_locked:
                        continue
                    record = committed_contacts.get(limb)
                    requested = foot.contact_anchor_world_xyz
                    if record is not None:
                        if record.world_position is None:
                            raise ValueError(f"ARTICULATED_LOCK_CONFLICT: {limb} established contact has no anchor")
                        if requested is not None and not math.dist(requested, record.world_position) <= 1e-5:
                            raise ValueError(f"ARTICULATED_LOCK_CONFLICT: {limb} planned anchor differs from established contact")
                        anchor = record.world_position
                    else:
                        point = requested
                        if point is None:
                            point = foot.contact_anchor_reference_world_xyz or foot.world_xyz
                        query = self.environment.query_ground_support_at(point[0], point[1])
                        if (not query.success or not query.allows_regular_support
                                or query.surface_id in ("", "none", "default_ground")):
                            raise ValueError(f"ARTICULATED_LOCK_CONFLICT: {limb} has no valid environment support")
                        anchor = query.contact_point_world
                    support_targets[limb] = replace(foot, contact_anchor_world_xyz=tuple(anchor))
                effective_planned = replace(effective_planned, **support_targets)

            if source is not None:
                # [INTRODUCED 2026-11-29T21:44:58+08:00]
                # TASK: 7D-5 FIX-1
                # FUNCTION: KinematicBridgeExecutor.execute_frame.source_interval
                # PURPOSE: Admit only the existing five-item articulated source contract.
                # REASON: Forward its original interval to the existing motion-target gate.
                if self.enable_articulated_coordination and len(source) != 5:
                    raise ValueError("ARTICULATED_INFEASIBLE: committed source has no inertia or interval provenance")
                source_body, source_state, source_constraints = source[:3]
                source_pose = source_body.pose
                source_contact = self.last_multi_contact
                if (source_pose.frame != self._last_frame or source_pose.time_sec != self._last_time_sec
                        or source_state.timestamp != source_pose.time_sec or source_contact is None
                        or source_contact.frame != source_pose.frame or source_contact.time_sec != source_pose.time_sec):
                    raise ValueError("Dynamics source pose, state and contacts must match the last committed frame")
                if not math.isclose(time_sec_f - source_pose.time_sec, effective_dt, rel_tol=0.0, abs_tol=1e-9):
                    raise ValueError("Dynamics effective_dt must equal target time minus the actual source time")

                # [INTRODUCED 2026-11-30T16:28:34+08:00]
                # TASK: 7D-5
                # FUNCTION: KinematicBridgeExecutor.execute_frame
                # PURPOSE: Build future pose intent and current-time velocity targets separately.
                # REASON: Feed the existing PD using reference history at the same endpoint as the actual dynamics state.
                if self.enable_articulated_coordination:
                    reference_pose, reference_interval, reference_inertia = self._reference_history[-1]
                    reference_body = replace(source_body, pose=reference_pose, velocity=reference_interval)
                    _, reference_evidence = self._reconstruct_reference(
                        effective_planned, reference_body, reference_inertia, source_contact, source_constraints,
                        None, self.controller.joint_model, ref_dist,
                        source_endpoint_state=source_state, inertia_model=self.inertia_model,
                    )
                    next_reference = reference_evidence["reference_state"]
                    reference_speed = Vector(reference_interval.com_linear_velocity)
                    reference_momentum = Vector(reference_inertia.angular_momentum_body_com)
                    if len(self._reference_history) == 2:
                        older_pose, older_interval, older_inertia = self._reference_history[0]
                        completed_dt = reference_pose.time_sec - older_pose.time_sec
                        if older_pose.frame != self._reference_bootstrap_frame:
                            midpoint_spacing = (completed_dt + older_interval.dt) * 0.5
                        else:
                            midpoint_spacing = completed_dt * 0.5
                        # Extrapolate the two completed measurements to the current endpoint.
                        factor = (completed_dt * 0.5) / midpoint_spacing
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
                else:
                    ref_com = Vector(planned.root_position) + Quaternion(q_ref) @ Vector(self._initial_reference_com_offset)
                    reference = DesiredMotionReference(
                        target_com_position_world=tuple(ref_com),
                        target_orientation_quat_world=q_ref,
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
                    **({"source_interval_telemetry": source[4], "source_interval_inertia": source[3]}
                       if self.enable_articulated_coordination else {}),
                )

                # [INTRODUCED 2026-11-29T16:35:01+08:00]
                # TASK: 7D-4
                # FUNCTION: KinematicBridgeExecutor.execute_frame.articulated_dispatch
                # PURPOSE: Coordinate the original untouched action targets after the single 7C dynamics step.
                # REASON: Run the old Root remapping only when articulation is off.
                if self.enable_articulated_coordination:
                    # [INTRODUCED 2026-11-29T18:16:00+08:00]
                    # TASK: 7D-4 FIX-2 BUG-03
                    # FUNCTION: execute_frame
                    # PURPOSE: Reject conflicting persistent foot lock targets.
                    # REASON: Prevent coordination against an old anchor
                    #         while WBC receives a different lock point.
                    for side, foot in (("L", effective_planned.foot_L), ("R", effective_planned.foot_R)):
                        if foot.is_locked and f"foot_{side}" in source_contact.effective_contacts:
                            lock = get_foot_support_state(self.armature_obj, side)
                            record = source_contact.effective_contacts[f"foot_{side}"]
                            if not lock["is_locked"] or math.dist(lock["contact_world"], record.world_position) > 1e-5:
                                raise ValueError(f"ARTICULATED_LOCK_CONFLICT: foot_{side} has no matching physical lock")
                    effective_planned, coordination_evidence = coordinate_articulated_planned_pose(
                        effective_planned, source_body, source[3], source_contact, source_constraints,
                        motion_target, self.controller.joint_model, ref_dist,
                        source_endpoint_state=source_state, planned_reference_pose=next_reference[0],
                        inertia_model=self.inertia_model,
                    )
                else:
                    new_root = Vector(motion_target.root_position_world)
                    old_root = Vector(planned.root_position)
                    remap_rotation = Quaternion(motion_target.root_orientation_quat_world) @ ref_rotation.conjugated()
                    remapped_hands = {}
                    for name, hand in (("hand_L", planned.hand_L), ("hand_R", planned.hand_R)):
                        if hand is not None and hand.position_space == "ROOT_LOCAL":
                            wrist = new_root + remap_rotation @ (Vector(hand.world_xyz) - old_root)
                            pole = hand.pole_hint_world_xyz
                            if pole is not None:
                                pole = tuple(new_root + remap_rotation @ (Vector(pole) - old_root))
                            remapped_hands[name] = replace(hand, world_xyz=tuple(wrist), pole_hint_world_xyz=pole)
                    effective_planned = replace(
                        effective_planned,
                        root_position=motion_target.root_position_world,
                        root_orientation_quat_world=motion_target.root_orientation_quat_world,
                        **remapped_hands,
                    )
            elif self._last_frame is not None:
                raise ValueError("Dynamics source missing for a previously committed frame")
            # [INTRODUCED 2026-12-01T23:43:39+08:00]
            # TASK: 全身统一架构收敛 / 初始化与连续帧统一求解生命周期
            # FUNCTION: KinematicBridgeExecutor.execute_frame
            # PURPOSE: Coordinate the measured first-frame seed before shared WBC conversion and native IK dispatch.
            # REASON: No committed predecessor exists, so do not advance dynamics or enter historical independent leg commands.
            elif self.enable_articulated_coordination:
                from src.motion.body_kinematics import sample_body_pose_snapshot

                initial_pose = sample_body_pose_snapshot(
                    armature_obj=arm, root_obj=root, frame=frame, time_sec=time_sec_f,
                    mass_distribution=ref_dist, joint_model=self.controller.joint_model,
                    include_joint_space=True,
                )
                initial_inertia = compute_whole_body_inertia_from_snapshots(
                    initial_pose, inertia_model=self.inertia_model,
                )
                effective_planned, coordination_evidence = coordinate_articulated_planned_pose(
                    effective_planned, None, initial_inertia, None, (), None,
                    self.controller.joint_model, ref_dist, source_endpoint_state=None,
                    inertia_model=self.inertia_model, initial_pose=initial_pose,
                )
                reference_pose = coordination_evidence.pop("initial_candidate_pose")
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

        # [INTRODUCED 2026-12-01T13:04:38+08:00] TASK 7D-4. KinematicBridgeExecutor.execute_frame
        # Convert authored initialization and compatibility references into explicit leg commands.
        # Coordinated leg commands bypass this conversion.
        # [INTRODUCED 2026-12-01T23:43:39+08:00]
        # TASK: 全身统一架构收敛 / 初始化与连续帧统一求解生命周期
        # FUNCTION: KinematicBridgeExecutor.execute_frame
        # PURPOSE: Retain independent leg conversion for the historical mode.
        # REASON: Both articulated phases already own their full leg commands.
        if not self.enable_articulated_coordination:
            root_rotation = (
                Quaternion(effective_planned.root_orientation_quat_world)
                if effective_planned.root_orientation_quat_world is not None
                else Quaternion((0.0, 0.0, 1.0), math.radians(effective_planned.root_yaw_deg))
            )
            planned_root_rotation = (
                Quaternion(planned.root_orientation_quat_world)
                if planned.root_orientation_quat_world is not None
                else Quaternion((0.0, 0.0, 1.0), math.radians(planned.root_yaw_deg))
            )
            arm_rotation = (
                root_rotation @ (arm.matrix_parent_inverse @ arm.matrix_basis).to_quaternion()
                if root is not None and arm.parent == root else arm.matrix_world.to_quaternion()
            )
            committed = self.last_multi_contact.lifecycle_active_contacts if self.last_multi_contact else {}
            commands = {}
            for side, sign in (("L", -1.0), ("R", 1.0)):
                limb = f"foot_{side}"
                foot = getattr(effective_planned, limb)
                pole = foot.pole_hint_world_xyz
                if pole is None:
                    pole = tuple(Vector(planned.root_position) + planned_root_rotation @ Vector(
                        (sign * HIP_X_OFFSET, POLE_FORWARD_OFFSET, KNEE_REST_Z),
                    ))
                if foot.is_locked:
                    reference_foot = getattr(planned, limb)
                    requested = reference_foot.contact_anchor_world_xyz
                    previous = committed.get(limb)
                    if previous is not None:
                        if previous.world_position is None:
                            raise ValueError(f"ARTICULATED_LOCK_CONFLICT: {limb} established contact has no anchor")
                        if requested is not None and not math.dist(requested, previous.world_position) <= 1e-5:
                            raise ValueError(f"ARTICULATED_LOCK_CONFLICT: {limb} planned anchor differs from established contact")
                        anchor = previous.world_position
                        surface_id, normal = previous.surface_id, previous.world_normal
                    else:
                        point = requested
                        if point is None:
                            point = reference_foot.contact_anchor_reference_world_xyz or reference_foot.world_xyz
                        support = self.environment.query_ground_support_at(point[0], point[1])
                        if not support.success or not support.allows_regular_support:
                            raise ValueError(f"ARTICULATED_LOCK_CONFLICT: {limb} has no valid environment support")
                        anchor = support.contact_point_world
                        surface_id, normal = support.surface_id, support.surface_normal_world
                    rest_rotation = arm.data.bones[f"foot.{side}"].matrix_local.to_quaternion()
                    controller_rotation = Euler(
                        tuple(math.radians(v) for v in foot.rotation_deg), "XYZ",
                    ).to_quaternion()
                    # FootRotation copies the world controller into the foot's local channel.
                    foot_rotation = arm_rotation @ rest_rotation @ controller_rotation
                    ankle = Vector(anchor) - foot_rotation @ Vector(DEFAULT_LIMB_LOCAL_ANCHORS[limb])
                    foot = replace(
                        foot, world_xyz=tuple(ankle), contact_anchor_world_xyz=tuple(anchor),
                        surface_id=surface_id, normal_world=tuple(normal),
                    )
                commands[limb] = replace(foot, pole_hint_world_xyz=pole)
            effective_planned = replace(effective_planned, **commands)

        wbc_targets = convert_planned_pose_to_wbc_targets(effective_planned)
        # [INTRODUCED 2026-11-30T00:34:12+08:00]
        # TASK: 7D-5 FIX-4
        # FUNCTION: KinematicBridgeExecutor.execute_frame
        # PURPOSE: Forward the current thigh and shin candidates as native IK seeds.
        # REASON: Preserve upstream lower-limb inputs without changing the planned pose or coordination solve.
        if coordination_evidence is not None:
            limb_targets = coordination_evidence["ik_controller_targets"]
            leg_seeds = {}
            for side in ("L", "R"):
                candidate = limb_targets[f"foot_{side}"]["candidate_joint_rotations_rad"]
                for bone in (f"thigh.{side}", f"shin.{side}"):
                    leg_seeds[bone] = tuple(math.degrees(value) for value in candidate[bone])
            wbc_targets.leg_ik_seed_rotations_deg = leg_seeds
            arm_seeds = {}
            for side, hand in (("L", wbc_targets.hand_L), ("R", wbc_targets.hand_R)):
                limb = f"hand_{side}"
                if hand is not None and hand.enabled and hand.weight > 0.0:
                    candidate = limb_targets[limb]["candidate_joint_rotations_rad"]
                    for bone in (f"upper_arm.{side}", f"forearm.{side}"):
                        arm_seeds[bone] = tuple(math.degrees(value) for value in candidate[bone])
            wbc_targets.arm_ik_seed_rotations_deg = arm_seeds or None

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

        # [INTRODUCED 2026-11-28T21:59:56+08:00]
        # TASK: 7C-4
        # FUNCTION: prepare_before_commit()
        # PURPOSE: Prepare actual feedback before the sole WBC transaction commits.
        # REASON: Keep contact and conversion failures inside existing pose compensation.
        def prepare_before_commit(wbc_result: WholeBodyControlResult) -> None:
            nonlocal prepared
            prepared = self._prepare_frame_result(
                effective_planned, planned, wbc_result, time_sec_f, effective_dt, telemetry, motion_target,
                **({"coordination_evidence": coordination_evidence} if coordination_evidence is not None else {}),
            )

        if dynamics_enabled:
            try:
                self.controller.execute_frame(
                    targets=wbc_targets,
                    update_scene=True,
                    enforce_rom_clamping=enforce_rom_clamping,
                    precommit_validate=prepare_before_commit,
                )
            except BaseException as exc:
                evidence = str(exc)
                if (prepared is not None or "WBC_FRAME_ROLLBACK_FAILED" in evidence
                        or "rollback verification failed" in evidence):
                    self._dynamics_requires_reinitialization = True
                raise
        else:
            wbc_res = self.controller.execute_frame(
                targets=wbc_targets, update_scene=True, enforce_rom_clamping=enforce_rom_clamping
            )
            prepared = self._prepare_frame_result(
                effective_planned, planned, wbc_res, time_sec_f, effective_dt, telemetry, motion_target
            )
        if prepared is None:
            self._dynamics_requires_reinitialization = True
            raise RuntimeError("WBC returned without preparing the frame")
        execution_result, kin_result, active_limb_targets, next_source = prepared
        multi_contact = execution_result.multi_contact
        overall_success = execution_result.success

        # [INTRODUCED 2026-11-27T20:57:40+08:00]
        # FUNCTION: KinematicBridgeExecutor.execute_frame.gated_commit_boundary
        # PURPOSE: Execute Blender keyframing and formally commit BodyKinematicsTracker and Bridge cross-frame state (_last_time_sec, _last_frame, last_multi_contact, last_active_limb_targets) strictly when overall_success=True, reusing precomputed kin_result without re-running differential kinematics.
        # REASON: TASK 12-B BUG-01 & BUG-02
        # [INTRODUCED 2026-11-28T21:59:56+08:00]
        # TASK: 7C-4
        # FUNCTION: KinematicBridgeExecutor.execute_frame.publish_frame
        # PURPOSE: Keyframe Root using the selected encoding and publish Tracker before Bridge state.
        # REASON: A frame that fails after WBC commit must stop consuming the old dynamics source.
        try:
            if overall_success:
                if keyframe:
                    # [INTRODUCED 2026-11-27T21:05:30+08:00]
                    # FUNCTION: KinematicBridgeExecutor.execute_frame.keyframe_return_checks
                    # PURPOSE: Enforce strict return-value checks on every Root, PoseBone, Leg controller, and Upper-limb controller keyframe_insert() call so any False return aborts frame commit with frame, target identity, and data_path before updating Tracker or Bridge state.
                    # REASON: TASK 12-B BUG-05
                    # Keyframe root object
                    if root is not None:
                        rotation_path = "rotation_quaternion" if quaternion_mode else "rotation_euler"
                        for data_path in ("location", rotation_path):
                            if not root.keyframe_insert(data_path, frame=frame):
                                raise RuntimeError(
                                    f"Failed to insert keyframe for object {root.name!r}.{data_path} at frame {frame}"
                                )

                    # Keyframe armature pose bones
                    for pb in arm.pose.bones:
                        for data_path in ("location", "rotation_euler"):
                            if not pb.keyframe_insert(data_path, frame=frame):
                                raise RuntimeError(
                                    f"Failed to insert keyframe for pose bone {arm.name!r}.{pb.name}.{data_path} at frame {frame}"
                                )

                    # [INTRODUCED 2026-11-26T17:52:00+08:00]
                    # TASK: TASK 10-d-4
                    # BLOCK: Phase 6 leg & upper-limb controller rotation-mode-preserving keyframing + arm constraint influence keyframing
                    # PURPOSE: Preserve rotation_mode on HandIK/ElbowPole empties when inserting location/rotation keyframes, and record true post-solve ArmIK/HandRotation constraint influences with CONSTANT FCurve interpolation via Blender 5.1.1 Action Slot/Channelbag.
                    # REASON: Resolve P02 (missing ArmIK/HandRotation influence persistence and controller rotation channel mismatch) without changing legacy Root/bone/leg controller contracts, fabricating weights, mutating rotation modes, or altering unrelated FCurves.
                    for name in ("FootIK.L", "FootIK.R", "KneePole.L", "KneePole.R"):
                        obj = bpy.data.objects.get(name)
                        if obj is not None:
                            for data_path in ("location", "rotation_euler"):
                                if not obj.keyframe_insert(data_path, frame=frame):
                                    raise RuntimeError(
                                        f"Failed to insert keyframe for controller {obj.name!r}.{data_path} at frame {frame}"
                                    )

                    for name in ("HandIK.L", "HandIK.R", "ElbowPole.L", "ElbowPole.R"):
                        obj = bpy.data.objects.get(name)
                        if obj is not None:
                            rot_mode = str(obj.rotation_mode)
                            if rot_mode == "QUATERNION":
                                rot_path = "rotation_quaternion"
                            elif rot_mode == "AXIS_ANGLE":
                                rot_path = "rotation_axis_angle"
                            elif rot_mode in ("XYZ", "XZY", "YXZ", "YZX", "ZXY", "ZYX"):
                                rot_path = "rotation_euler"
                            else:
                                raise ValueError(
                                    f"Unsupported rotation_mode {rot_mode!r} on upper-limb controller {name!r} at frame {frame}"
                                )
                            for data_path in ("location", rot_path):
                                if not obj.keyframe_insert(data_path, frame=frame):
                                    raise RuntimeError(
                                        f"Failed to insert keyframe for controller {obj.name!r}.{data_path} at frame {frame}"
                                    )

                    expected_influence_paths = set()
                    for side in ("L", "R"):
                        for bone_name, con_name in (
                            (f"forearm.{side}", ARM_IK_CONSTRAINT_NAMES[side]),
                            (f"hand.{side}", HAND_ROT_CONSTRAINT_NAMES[side]),
                        ):
                            pbone = arm.pose.bones.get(bone_name)
                            if pbone is None:
                                raise RuntimeError(
                                    f"Missing required pose bone {bone_name!r} on {arm.name!r} for Phase 6 influence keyframing"
                                )
                            con = pbone.constraints.get(con_name)
                            if con is None:
                                raise RuntimeError(
                                    f"Missing required constraint {con_name!r} on {bone_name!r} for Phase 6 influence keyframing"
                                )
                            _ = float(con.influence)
                            if not con.keyframe_insert("influence", frame=frame):
                                raise RuntimeError(
                                    f"Failed to insert influence keyframe for {bone_name!r}/{con_name!r} at frame {frame}"
                                )
                            expected_influence_paths.add(con.path_from_id("influence"))

                    adt = arm.animation_data
                    action = adt.action if adt is not None else None
                    if action is None:
                        raise RuntimeError(
                            f"Armature {arm.name!r} has no Action after Phase 6 constraint influence keyframing"
                        )
                    fcurve_groups = []
                    slot = getattr(adt, "action_slot", None)
                    if hasattr(action, "layers"):
                        if slot is None:
                            raise RuntimeError(
                                f"Armature {arm.name!r} Action {action.name!r} has no assigned action_slot"
                            )
                        for layer in action.layers:
                            for strip in layer.strips:
                                cb = strip.channelbag(slot)
                                if cb is not None:
                                    fcurve_groups.append(cb.fcurves)
                    elif hasattr(action, "fcurves"):
                        fcurve_groups.append(action.fcurves)

                    matched_paths = set()
                    for fcurves in fcurve_groups:
                        for fc in fcurves:
                            if fc.data_path not in expected_influence_paths:
                                continue
                            key_found = False
                            for kp in fc.keyframe_points:
                                if abs(float(kp.co[0]) - float(frame)) < 1e-4:
                                    kp.interpolation = "CONSTANT"
                                    key_found = True
                            if key_found:
                                matched_paths.add(fc.data_path)

                    if matched_paths != expected_influence_paths:
                        missing_paths = sorted(expected_influence_paths - matched_paths)
                        raise RuntimeError(
                            f"Failed to locate Phase 6 influence FCurves/keyframes on {arm.name!r} at frame {frame}: {missing_paths}"
                        )

                # Publish precomputed causal kinematics and cross-frame state after successful solve & keyframing
                self.kinematics_tracker.update(
                    kin_result.pose,
                    dt=effective_dt,
                    commit=True,
                    precomputed_state=kin_result,
                )
                self._last_time_sec = time_sec_f
                self._last_frame = frame
                self.last_multi_contact = multi_contact
                self.last_active_limb_targets = active_limb_targets
                self._last_dynamics_source = next_source
                # [INTRODUCED 2026-11-30T16:28:34+08:00]
                # TASK: 7D-5
                # FUNCTION: KinematicBridgeExecutor.execute_frame
                # PURPOSE: Commit the independent reference only with the original successful-frame publication.
                # REASON: Leave the original actual feedback and source interval semantics unchanged.
                if dynamics_enabled and source is None:
                    # [INTRODUCED 2026-12-01T23:43:39+08:00]
                    # TASK: 全身统一架构收敛 / 初始化与连续帧统一求解生命周期
                    # FUNCTION: KinematicBridgeExecutor.execute_frame
                    # PURPOSE: Publish the initial reference beside the verified actual state.
                    # REASON: Keep the mathematical reference separate from measured Tracker and dynamics source data.
                    if self.enable_articulated_coordination:
                        # Superseded reference bootstrap, retained for owner review:
                        # initial_pose = kin_result.pose
                        # reference_velocity = create_zero_velocity_state(initial_pose, effective_dt)
                        # initial_inertia = next_source[3]
                        # self._reference_history = ((initial_pose, reference_velocity, initial_inertia),)
                        self._reference_history = (next_reference,)
                        self._reference_bootstrap_frame = frame
                    else:
                        initial_pose = kin_result.pose
                        self._initial_reference_com_offset = tuple(
                            Quaternion(initial_pose.root_orientation_quat).conjugated()
                            @ (Vector(initial_pose.com_world) - Vector(initial_pose.root_position))
                        )
                elif next_reference is not None:
                    self._reference_history = (*self._reference_history[-1:], next_reference)
                # [INTRODUCED 2026-11-28T22:19:49+08:00]
                # TASK: 7C-4 FIX-1 / BUG-02
                # FUNCTION: BUG-02 KinematicBridgeExecutor.execute_frame.publish_root_rotation_encoding
                # PURPOSE: Publish the encoding with the other Bridge frame metadata after keyframes and Tracker commit.
                # REASON: Preserve the previous encoding across failures.
                self._committed_root_rotation_encoding = root_encoding
        except BaseException:
            if dynamics_enabled:
                self._dynamics_requires_reinitialization = True
            raise

        return execution_result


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
        coordination_evidence: Optional[Dict[str, Any]] = None,
    ) -> Tuple[
        BridgeExecutionResult,
        BodyMotionState,
        Dict[str, Dict[str, Any]],
        Optional[Union[
            Tuple[BodyMotionState, ForwardDynamicsState, Tuple[ContactConstraintSpec, ...]],
            Tuple[
                BodyMotionState, ForwardDynamicsState, Tuple[ContactConstraintSpec, ...],
                WholeBodyInertiaState, Optional[ClosedLoopFrameTelemetry],
            ],
        ]],
    ]:
        arm = self.armature_obj
        root = self.root_obj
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
        if not dynamics_enabled:
            bpy.context.view_layer.update()

        # Telemetry A: Authoritative Whole-Body CoM from WBC result
        if dynamics_enabled and (not wbc_res.success or unmet):
            raise RuntimeError(f"WBC frame {frame} failed before dynamics source preparation: {unmet!r}")
        com_res = wbc_res.com_result
        com_world = com_res.com_world

        # Telemetry B: Multi-Limb Contact State & Geometric Compliance Validation
        surfaces: List[EnvironmentalSurface] = list(self.surfaces) if self.surfaces else []
        # [INTRODUCED 2026-11-28T21:59:56+08:00]
        # TASK: 7C-4
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result.whitebox_surfaces
        # PURPOSE: Build frame-local surface metadata with explicit whitebox zero friction.
        # REASON: Preserve caller-owned surfaces and avoid consuming material or adapter-default friction.
        # [INTRODUCED 2026-11-30T14:58:43+08:00]
        # TASK: 7D-5
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
        # PURPOSE: Select the friction policy for the frame.
        # REASON: Keep caller-owned surfaces intact and restrict zeroing to whitebox dynamics.
        use_environment_friction = dynamics_enabled and self.enable_environment_friction
        whitebox_friction = dynamics_enabled and not use_environment_friction
        if whitebox_friction:
            surfaces = [replace(surface, friction_static=0.0, friction_dynamic=0.0) for surface in surfaces]
        active_limb_targets: Dict[str, Dict[str, Any]] = {}

        # Foot contact intent & locking
        for side, ft in [("L", planned.foot_L), ("R", planned.foot_R)]:
            limb_key = f"foot_{side}"
            local_anchor = DEFAULT_LIMB_LOCAL_ANCHORS[limb_key]

            if ft.is_locked:
                # [INTRODUCED 2026-12-01T13:04:38+08:00] TASK 7D-4. KinematicBridgeExecutor._prepare_frame_result
                # Query environment metadata at the commanded anchor. The evaluated sole is measured separately.
                lock = get_foot_support_state(arm, side)
                if not lock["is_locked"] or lock["contact_world"] is None:
                    raise ValueError(f"{limb_key} planned lock has no corresponding actual lock")
                lock_position = tuple(lock["contact_world"])
                commanded_anchor = ft.contact_anchor_world_xyz
                previous = (self.last_multi_contact.lifecycle_active_contacts.get(limb_key)
                            if self.last_multi_contact else None)
                if (
                    commanded_anchor is None
                    or not math.dist(commanded_anchor, lock_position) <= 1e-5
                    or (previous is not None and (
                        previous.world_position is None
                        or not math.dist(previous.world_position, lock_position) <= 1e-5
                    ))
                ):
                    raise ValueError(f"ARTICULATED_LOCK_CONFLICT: {limb_key} executed lock differs from commanded or established anchor")
                query_x, query_y = lock_position[:2]

                query_res = self.environment.query_ground_support_at(query_x, query_y)
                # [INTRODUCED 2026-11-28T22:19:49+08:00]
                # TASK: 7C-4 FIX-1 / BUG-03
                # FUNCTION: BUG-03 KinematicBridgeExecutor._prepare_frame_result.foot_query_admission
                # PURPOSE: Validate a successful query's world geometry, identity and support metadata before constructing contact data.
                # REASON: Prevent historical ContactRecord normalization from creating an effective contact for invalid geometry.
                if dynamics_enabled and query_res.success:
                    for field in ("contact_point_world", "surface_normal_world"):
                        vector = getattr(query_res, field)
                        if not isinstance(vector, Sequence) or isinstance(vector, (str, bytes, bytearray)) or len(vector) != 3:
                            raise ValueError(f"{limb_key} environment {field} requires three numeric components")
                        if not all(isinstance(value, Real) and not isinstance(value, bool) for value in vector):
                            raise ValueError(f"{limb_key} environment {field} requires three numeric components")
                        try:
                            finite = all(math.isfinite(value) for value in vector)
                        except OverflowError:
                            finite = False
                        if not finite:
                            raise ValueError(f"{limb_key} environment {field} must be finite")
                    if abs(math.hypot(*query_res.surface_normal_world) - 1.0) > 1e-6:
                        raise ValueError(f"{limb_key} environment surface_normal_world must be unit length")
                    distance = query_res.signed_distance
                    if not isinstance(distance, Real) or isinstance(distance, bool):
                        raise ValueError(f"{limb_key} environment signed_distance must be finite")
                    try:
                        finite_distance = math.isfinite(distance)
                    except OverflowError:
                        finite_distance = False
                    if not finite_distance:
                        raise ValueError(f"{limb_key} environment signed_distance must be finite")
                    identity = query_res.surface_id
                    if not isinstance(identity, str) or not identity.strip() or identity != identity.strip() or identity == "none":
                        raise ValueError(f"{limb_key} environment surface_id must identify a surface")
                    if type(query_res.allows_regular_support) is not bool:
                        raise ValueError(f"{limb_key} environment allows_regular_support must be bool")
                real_surface = query_res.surface_id not in ("", "none", "default_ground")
                same_surface = previous is None or query_res.surface_id == previous.surface_id
                if (query_res.success and query_res.allows_regular_support and same_surface
                        and (real_surface or not dynamics_enabled)):
                    target_pos = lock_position
                    target_normal = query_res.surface_normal_world
                    surf_id = query_res.surface_id if query_res.surface_id not in ("none", "") else ft.surface_id
                    # [INTRODUCED 2026-11-30T14:58:43+08:00]
                    # TASK: 7D-5
                    # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
                    # PURPOSE: Propagate admitted ground friction to the surface and foot target.
                    # REASON: Keep the frame-local surface metadata consistent with the valid query.
                    if use_environment_friction:
                        friction_s = query_res.friction_coeff
                        if (isinstance(friction_s, bool) or not isinstance(friction_s, Real)
                                or not math.isfinite(friction_s) or friction_s < 0.0):
                            raise ValueError(f"{limb_key} environment friction_coeff must be finite and non-negative")
                    else:
                        friction_s = 0.0 if whitebox_friction else getattr(query_res, "friction_coeff", 0.60)
                    friction_d = max(0.0, friction_s - 0.10)

                    # Ensure environmental surface is registered in surfaces list
                    surface_index = next((i for i, surface in enumerate(surfaces) if surface.surface_id == surf_id), None)
                    if surface_index is None:
                        surfaces.append(
                            EnvironmentalSurface(
                                surface_id=surf_id,
                                surface_type=query_res.surface_type,
                                center_world=target_pos,
                                normal_world=target_normal,
                                friction_static=friction_s,
                                friction_dynamic=friction_d,
                            )
                        )

                    elif use_environment_friction:
                        surfaces[surface_index] = replace(
                            surfaces[surface_index], friction_static=friction_s, friction_dynamic=friction_d,
                        )

                    active_limb_targets[limb_key] = {
                        "surface_id": surf_id,
                        "target_world": target_pos,
                        "normal_world": target_normal,
                        "contact_type": ft.contact_type,
                        "lifecycle": ContactLifecycle.ESTABLISHED,
                        "local_anchor": local_anchor,
                        "friction_static": friction_s,
                        "friction_dynamic": friction_d,
                    }
                    if dynamics_enabled:
                        active_limb_targets[limb_key]["allows_regular_support"] = query_res.allows_regular_support
                else:
                    # Query failed or surface does not allow regular support (never fake Z=0.0m ground)
                    err_reason = query_res.error_reason or (
                        f"NON_SUPPORT_SURFACE: surface '{query_res.surface_id}' does not allow regular support"
                        if not query_res.allows_regular_support
                        else "Persistent foot support surface changed"
                        if not same_surface else "No valid ground support surface intersected"
                    )
                    active_limb_targets[limb_key] = {
                        "surface_id": previous.surface_id if previous is not None else ft.surface_id,
                        "target_world": lock_position,
                        "normal_world": previous.world_normal if previous is not None else query_res.surface_normal_world,
                        "contact_type": ft.contact_type,
                        "lifecycle": ContactLifecycle.BROKEN,
                        "local_anchor": local_anchor,
                        "error_reason": err_reason,
                    }
            elif ft.contact_intent:
                active_limb_targets[limb_key] = {
                    "surface_id": ft.surface_id,
                    "target_world": ft.world_xyz,
                    "normal_world": ft.normal_world,
                    "contact_type": ContactType.FREE,
                    "lifecycle": ContactLifecycle.RELEASED,
                    "local_anchor": local_anchor,
                }
            else:
                active_limb_targets[limb_key] = {
                    "surface_id": "free",
                    "target_world": ft.world_xyz,
                    "normal_world": (0.0, 0.0, 1.0),
                    "contact_type": ContactType.FREE,
                    "lifecycle": ContactLifecycle.RELEASED,
                    "local_anchor": local_anchor,
                }

        # Ensure at least a fallback analytical ground surface exists in surfaces list if empty
        if not surfaces and not dynamics_enabled:
            default_gz = self.environment.ground_z if hasattr(self.environment, "ground_z") else 0.0
            surfaces.append(
                EnvironmentalSurface(
                    surface_id="ground",
                    surface_type="ground",
                    center_world=(0.0, 0.0, default_gz),
                    normal_world=(0.0, 0.0, 1.0),
                )
            )

        # [INTRODUCED 2026-11-28T21:59:56+08:00]
        # TASK: 7C-4
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result.measured_contact_anchors
        # PURPOSE: Sample sole and palm anchors from final solved bone matrices once for contact admission and compliance.
        # REASON: Preserve separate measured and commanded points when contacts are locked.
        actual_positions: Dict[str, Tuple[float, float, float]] = {}
        evaluated_arm = arm.evaluated_get(bpy.context.evaluated_depsgraph_get())
        for side in ("L", "R"):
            limb_key = f"foot_{side}"
            p_foot = evaluated_arm.pose.bones.get(f"foot.{side}")
            if p_foot is not None:
                foot_mat_world = evaluated_arm.matrix_world @ p_foot.matrix
                anchor_local = active_limb_targets.get(limb_key, {}).get("local_anchor", DEFAULT_LIMB_LOCAL_ANCHORS.get(limb_key, (0.0, 0.0, 0.0)))
                sole_world = foot_mat_world @ Vector(anchor_local)
                actual_positions[limb_key] = (sole_world.x, sole_world.y, sole_world.z)
            p_hand = arm.pose.bones.get(f"hand.{side}")
            if p_hand is not None:
                limb_key = f"hand_{side}"
                anchor = DEFAULT_LIMB_LOCAL_ANCHORS[limb_key]
                previous = self.last_multi_contact.effective_contacts.get(limb_key) if self.last_multi_contact else None
                if previous is not None:
                    anchor = previous.body_local_anchor
                actual_positions[limb_key] = tuple((arm.matrix_world @ p_hand.matrix) @ Vector(anchor))

        # Initiate contacts from the original intent and retain established physical anchors.
        for side in ("L", "R"):
            limb_key = f"hand_{side}"
            ht = getattr(reference_planned, limb_key)
            command = getattr(planned, limb_key)
            if ht is not None and (ht.is_locked or ht.contact_intent):
                if (command is None or not command.enabled or command.weight <= 0.0
                        or limb_key not in actual_positions or ht.rotation_deg is None
                        or (dynamics_enabled and ht.surface_id in (None, "", "none", "default_ground"))):
                    raise ValueError(f"{limb_key} contact requires enabled IK, a measured palm and reference rotation"
                                     " with a surface ID in dynamics mode")
                previous = self.last_multi_contact.effective_contacts.get(limb_key) if self.last_multi_contact else None
                if previous is not None:
                    active_limb_targets[limb_key] = {
                        "surface_id": previous.surface_id,
                        "target_world": previous.world_position,
                        "normal_world": previous.world_normal,
                        "contact_type": previous.contact_type,
                        "lifecycle": previous.lifecycle,
                        "local_anchor": previous.body_local_anchor,
                        "allows_regular_support": previous.metadata.get("allows_regular_support", False),
                        "friction_static": previous.friction_coeff_static,
                        "friction_dynamic": previous.friction_coeff_dynamic,
                    }
                    continue

                local_anchor = DEFAULT_LIMB_LOCAL_ANCHORS[limb_key]
                target_rotation = Euler(tuple(math.radians(a) for a in ht.rotation_deg), "XYZ")
                target_palm = Vector(ht.world_xyz) + target_rotation.to_quaternion() @ Vector(local_anchor)
                actual_palm = actual_positions[limb_key]
                query_res = self.environment.query_surface_at_point(tuple(target_palm), max_distance=0.015)
                # [INTRODUCED 2026-11-28T22:19:49+08:00]
                # TASK: 7C-4 FIX-1 / BUG-03
                # FUNCTION: BUG-03 KinematicBridgeExecutor._prepare_frame_result.hand_query_admission
                # PURPOSE: Validate a successful query's world geometry, identity and support metadata before constructing contact data.
                # REASON: Prevent historical ContactRecord normalization from creating an effective contact for invalid geometry.
                if dynamics_enabled and query_res.success:
                    for field in ("contact_point_world", "surface_normal_world"):
                        vector = getattr(query_res, field)
                        if not isinstance(vector, Sequence) or isinstance(vector, (str, bytes, bytearray)) or len(vector) != 3:
                            raise ValueError(f"{limb_key} environment {field} requires three numeric components")
                        if not all(isinstance(value, Real) and not isinstance(value, bool) for value in vector):
                            raise ValueError(f"{limb_key} environment {field} requires three numeric components")
                        try:
                            finite = all(math.isfinite(value) for value in vector)
                        except OverflowError:
                            finite = False
                        if not finite:
                            raise ValueError(f"{limb_key} environment {field} must be finite")
                    if abs(math.hypot(*query_res.surface_normal_world) - 1.0) > 1e-6:
                        raise ValueError(f"{limb_key} environment surface_normal_world must be unit length")
                    distance = query_res.signed_distance
                    if not isinstance(distance, Real) or isinstance(distance, bool):
                        raise ValueError(f"{limb_key} environment signed_distance must be finite")
                    try:
                        finite_distance = math.isfinite(distance)
                    except OverflowError:
                        finite_distance = False
                    if not finite_distance:
                        raise ValueError(f"{limb_key} environment signed_distance must be finite")
                    identity = query_res.surface_id
                    if not isinstance(identity, str) or not identity.strip() or identity != identity.strip() or identity == "none":
                        raise ValueError(f"{limb_key} environment surface_id must identify a surface")
                    if type(query_res.allows_regular_support) is not bool:
                        raise ValueError(f"{limb_key} environment allows_regular_support must be bool")
                same_surface = query_res.success and (
                    query_res.surface_id == ht.surface_id or (not dynamics_enabled and ht.surface_id is None)
                )
                surface_valid = (
                    same_surface and math.isfinite(query_res.signed_distance)
                    and abs(query_res.signed_distance) <= 0.015
                    and math.dist(tuple(target_palm), query_res.contact_point_world) <= 0.015
                )
                contact_type = ht.contact_type if ht.contact_type != ContactType.FREE else ContactType.UNILATERAL
                if surface_valid:
                    # [INTRODUCED 2026-11-30T14:58:43+08:00]
                    # TASK: 7D-5
                    # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
                    # PURPOSE: Propagate admitted hand friction to both records.
                    # REASON: Preserve contact geometry and lifecycle while retaining queried friction.
                    friction_s = 0.0
                    if use_environment_friction:
                        friction_s = query_res.friction_coeff
                        if (isinstance(friction_s, bool) or not isinstance(friction_s, Real)
                                or not math.isfinite(friction_s) or friction_s < 0.0):
                            raise ValueError(f"{limb_key} environment friction_coeff must be finite and non-negative")
                    friction_d = max(0.0, friction_s - 0.10)
                    surface_index = next(
                        (i for i, surface in enumerate(surfaces) if surface.surface_id == query_res.surface_id), None
                    )
                    if dynamics_enabled and surface_index is None:
                        surfaces.append(EnvironmentalSurface(
                            surface_id=query_res.surface_id,
                            surface_type=query_res.surface_type,
                            center_world=query_res.contact_point_world,
                            normal_world=query_res.surface_normal_world,
                            friction_static=friction_s,
                            friction_dynamic=friction_d,
                        ))
                    elif use_environment_friction:
                        surfaces[surface_index] = replace(
                            surfaces[surface_index], friction_static=friction_s, friction_dynamic=friction_d,
                        )
                    lifecycle = (
                        ContactLifecycle.ESTABLISHED
                        if ht.is_locked or math.dist(actual_palm, query_res.contact_point_world) <= 0.015
                        else ContactLifecycle.CANDIDATE
                    )
                    active_limb_targets[limb_key] = {
                        "surface_id": query_res.surface_id,
                        "target_world": query_res.contact_point_world,
                        "normal_world": query_res.surface_normal_world,
                        "contact_type": contact_type,
                        "lifecycle": lifecycle,
                        "local_anchor": local_anchor,
                        "allows_regular_support": query_res.allows_regular_support,
                    }
                    if dynamics_enabled:
                        active_limb_targets[limb_key].update(friction_static=friction_s, friction_dynamic=friction_d)
                else:
                    active_limb_targets[limb_key] = {
                        "surface_id": ht.surface_id,
                        "target_world": tuple(target_palm),
                        "normal_world": ht.normal_world,
                        "contact_type": contact_type,
                        "lifecycle": ContactLifecycle.BROKEN if ht.is_locked else ContactLifecycle.CANDIDATE,
                        "local_anchor": local_anchor,
                        "error_reason": query_res.error_reason or "No matching hand contact surface within tolerance",
                    }
            else:
                active_limb_targets[limb_key] = {
                    "surface_id": "free",
                    "target_world": command.world_xyz if command is not None and command.enabled else (0.0, 0.0, 0.0),
                    "normal_world": (0.0, 0.0, 1.0),
                    "contact_type": ContactType.FREE,
                    "lifecycle": ContactLifecycle.RELEASED,
                }

        # [INTRODUCED 2026-11-28T21:59:56+08:00]
        # TASK: 7C-4
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result.contact_record_contract
        # PURPOSE: Supply explicit zero friction to ContactRecord construction and set frame identity before geometry checks.
        # REASON: Retain verified contact provenance for the frozen 7C-2 conversion without consuming environmental friction.
        # [INTRODUCED 2026-11-30T14:58:43+08:00]
        # TASK: 7D-5
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
        # PURPOSE: Carry verified parameters into ContactRecord construction.
        # REASON: Keep unverified contacts from receiving default friction.
        if whitebox_friction:
            for target in active_limb_targets.values():
                target["friction_static"] = 0.0
                target["friction_dynamic"] = 0.0
        elif use_environment_friction:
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
        if dynamics_enabled:
            for limb, record in multi_contact.contacts.items():
                record.metadata["allows_regular_support"] = active_limb_targets[limb].get("allows_regular_support", False)

        # Contact Geometric Compliance Checking
        contact_geom_errors: Dict[str, GeometricConstraintResult] = {}
        if dynamics_enabled and not all(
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
        for limb, geom_res in geom_compliance.items():
            rec = multi_contact.contacts.get(limb)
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
            elif rec is not None and rec.lifecycle == ContactLifecycle.BROKEN:
                reason = (
                    active_limb_targets.get(limb, {}).get("error_reason")
                    or rec.metadata.get("error_reason")
                    or "No valid ground support surface intersected"
                )
                broken_res = GeometricConstraintResult(
                    is_valid=False,
                    total_position_error_m=float("inf"),
                    distance_normal_m=float("inf"),
                    penetration_depth_m=0.0,
                    tangential_slip_m=0.0,
                    violation_reason=f"NO_SUPPORT_SURFACE: {reason}",
                )
                if limb in ("foot_L", "foot_R"):
                    broken_res = replace(geom_res, is_valid=False, violation_reason=broken_res.violation_reason)
                    rec.set_compliance_result(broken_res)
                contact_geom_errors[limb] = broken_res
                unmet.append(
                    UnmetConstraint(
                        category="CONTACT_GEOMETRY",
                        target_name=limb,
                        description=f"Contact geometric constraint violated: {broken_res.violation_reason}",
                        error_amount=1.0,
                        details={"error": reason},
                    )
                )

        if dynamics_enabled and unmet:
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
        if coordination_evidence is not None and self.last_multi_contact is not None:
            previous_contacts = self.last_multi_contact.effective_contacts

            for limb, foot in (
                ("foot_L", planned.foot_L),
                ("foot_R", planned.foot_R),
            ):
                if not foot.is_locked or limb not in previous_contacts:
                    continue

                old = previous_contacts[limb]
                current = effective_contacts.get(limb)
                if (
                    current is None
                    or current.surface_id != old.surface_id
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
        if coordination_evidence is not None and motion_target is None:
            from src.motion.body_kinematics import sample_body_pose_snapshot

            initial_pose = sample_body_pose_snapshot(
                armature_obj=arm, root_obj=root, frame=frame, time_sec=time_sec_f,
                mass_distribution=self.kinematics_tracker.mass_distribution,
                joint_model=self.controller.joint_model, com_result=com_res,
                contacts_override=contacts_override, include_joint_space=True,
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
                **({"include_joint_space": True} if self.enable_articulated_coordination else {}),
            )

        # Telemetry D: Rigid Link Inertia Tensor & Whole-Body Angular Momentum
        inertia_state = compute_whole_body_inertia(
            armature_obj=arm,
            velocity_state=kin_result.velocity,
            inertia_model=self.inertia_model,
            update_scene=False,
            time_sec=time_sec_f,
            frame=frame,
            com_result=com_res,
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
        feedback_state = None
        next_source = None
        feedback_error = None
        if dynamics_enabled:
            for evidence in (pose.root_position, pose.root_orientation_euler_deg,
                             velocity.root_linear_velocity, velocity.root_linear_acceleration):
                if not all(math.isfinite(component) for component in evidence):
                    raise ValueError(f"Non-finite Root measurement at frame {frame}")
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
            if coordination_evidence is not None and motion_target is not None:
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
            # [INTRODUCED 2026-12-01T23:43:39+08:00]
            # TASK: 全身统一架构收敛 / 初始化与连续帧统一求解生命周期
            # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
            # PURPOSE: Validate evaluated native IK transforms against the candidate in both production phases.
            # REASON: A first-frame candidate must survive the same actual-feedback threshold checks before publication.
            if coordination_evidence is not None:
                # [INTRODUCED 2026-11-29T22:04:51+08:00]
                # TASK: 7D-5 FIX-2
                # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
                # PURPOSE: Sample the controller transforms and joint orientations after production IK evaluation.
                # REASON: Distinguish finite candidates from actual controller writes and evaluated feedback in precommit.
                actual_ik_controls = {}
                actual_world = pose.bone_world_matrices
                for limb, command in coordination_evidence["ik_controller_targets"].items():
                    side = limb[-1]
                    is_foot = limb.startswith("foot")
                    ik_names = IK_TARGET_NAMES if is_foot else ARM_IK_TARGET_NAMES
                    pole_names = POLE_TARGET_NAMES if is_foot else ARM_POLE_TARGET_NAMES
                    ik_matrix = bpy.data.objects[ik_names[side]].matrix_world
                    pole_world = tuple(bpy.data.objects[pole_names[side]].matrix_world.translation)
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
                    joint_rotation_limit = math.radians(1.0)
                    for bone, error in errors.items():
                        if not math.isfinite(error) or error > joint_rotation_limit:
                            raise ValueError(
                                f"ARTICULATED_TRACKING_FAILURE: {limb}/{bone} candidate joint error "
                                f"{math.degrees(error):.9g} deg"
                            )

                    hinge = f"shin.{side}" if is_foot else f"forearm.{side}"
                    actual_hinge = tuple(Matrix(actual_world[hinge]).translation)
                    candidate_hinge = command["candidate_hinge_world_xyz"]
                    hinge_error = math.dist(actual_hinge, candidate_hinge)
                    if not math.isfinite(hinge_error) or hinge_error > 0.005:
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
                    actual_tracking_satisfied=True,
                )
                # [INTRODUCED 2026-12-01T23:44:47+08:00]
                # TASK: 全身统一架构收敛 / 初始化与连续帧统一求解生命周期
                # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
                # PURPOSE: Label the measured initial endpoint and its configured initial rates.
                # REASON: Expose first-frame feedback without assigning motion to a preceding interval.
                if motion_target is None:
                    coordination_evidence.update(
                        actual_com_position_world=pose.com_world,
                        actual_com_velocity_world=velocity.com_linear_velocity,
                        actual_angular_momentum_world=inertia_state.angular_momentum_body_com,
                        actual_root_angular_velocity_world=velocity.root_angular_velocity,
                        feedback_time_semantics="MEASURED_INITIAL_CONFIGURATION",
                    )
            # [INTRODUCED 2026-11-29T21:44:58+08:00]
            # TASK: 7D-5 FIX-1
            # FUNCTION: KinematicBridgeExecutor._prepare_frame_result.temporal_source
            # PURPOSE: Publish the prepared feedback and original interval together.
            # REASON: Build the single source tuple after any endpoint correction succeeds.
            next_source = (kin_result, feedback_state, constraints)
            if self.enable_articulated_coordination:
                next_source += (inertia_state, telemetry)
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

        full_orientation = planned.root_orientation_quat_world is not None
        root_world = pose.root_position if dynamics_enabled else (
            root.location.to_tuple() if root is not None else (0.0, 0.0, 0.0)
        )
        motion_state = MotionState(
            frame=frame,
            time_sec=time_sec_f,
            position=root_world,
            orientation_deg=pose.root_orientation_euler_deg if full_orientation else (0.0, 0.0, planned.root_yaw_deg),
            velocity=velocity.root_linear_velocity if dynamics_enabled else planned_vel,
            acceleration=velocity.root_linear_acceleration if dynamics_enabled else planned_acc,
            root_orientation_quat_world=pose.root_orientation_quat if full_orientation else None,
            mode=planned.motion_mode,
            gait_phase=planned.gait_phase,
            is_airborne=planned.is_flight,
            params={
                "step_index": planned.active_step_index,
                "com_world": com_world,
                "support_type": multi_contact.support_type.value,
                "tracking_errors_m": tracking_errors,
                "has_rom_violation": wbc_res.has_rom_violation,
                "dt_seconds": effective_dt,
                "planned_linear_velocity": planned_vel,
            },
        )

        if dynamics_enabled:
            motion_state.params["planned_speed_mps"] = reference_planned.speed_mps
            motion_state.params["planned_linear_acceleration"] = planned_acc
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
            dynamics_bootstrap=dynamics_enabled and telemetry is None,
            articulated_coordination=coordination_evidence,
        )
        return execution_result, kin_result, active_limb_targets, next_source
