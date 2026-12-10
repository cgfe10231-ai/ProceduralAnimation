# ============================================================
# PERMANENT ARCHITECTURAL RULE — ANIMATION AUTHORITY
#
# 动画模块只拥有动画数据及表现资源的管理权。
# 动画模块绝对不拥有人体控制权。
#
# 禁止直接或间接修改人体、人体姿态、Root、骨骼、
# IK/FK 控制状态、关节约束、人体接触及动力学状态。
#
# 禁止绕过人体执行链自行计算、修正或决定人体姿态。
# 禁止通过动画曲线、Driver、回调或其他间接方式
# 反向操控正在运行的人体系统。
#
# 动画业务只能消费人体执行链已经产生的实际结果，
# 不得反向决定人体运动。
#
# 动画数据持久化及独立回放不构成人体控制授权。
#
# 本规则属于永久架构禁令，不存在例外或备用模式。
# ============================================================

# 本文件目前混合承载多种业务。
# 上述禁令适用于本文件中的全部动画业务。
# 现有人体执行职责仍受原有统一人体控制合同约束。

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

from src.animation.frame.binding import (
    _resolve_frame_animation_targets,
    has_incompatible_root_rotation_keys,
)
from src.animation.frame.snapshot import _capture_frame_animation_state
from src.animation.frame.writer import _write_frame_keyframes
from src.animation.frame.recovery import _restore_frame_animation_state
from src.animation.frame.verification import _verify_frame_animation_state

from dataclasses import dataclass, field, replace
import math
from numbers import Real
from typing import TYPE_CHECKING, Any, Dict, List, Mapping, Optional, Sequence, Tuple

if TYPE_CHECKING:
    from src.motion.experimental_joint_constraints import ExperimentalConstraints

import bpy
from mathutils import Euler, Matrix, Quaternion, Vector

from src.config import PipelineConfig
from src.motion.body_inertia import (
    DEFAULT_15_SEGMENT_INERTIA_MODEL,
    BodyInertiaModel,
    InertiaTensor,
    WholeBodyInertiaState,
    compute_whole_body_inertia_from_snapshots,
    enrich_motion_state_with_inertia,
    resolve_root_velocity_for_centroidal_momentum,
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
)
from src.motion.closed_loop_dynamics import (
    ClosedLoopControllerConfig,
    ClosedLoopFrameTelemetry,
    ClosedLoopStepStatus,
    compute_dynamics_feedback_error,
    estimate_dynamics_endpoint,
    prepare_dynamics_feedback,
    prepare_dynamics_reference,
    step_closed_loop_dynamics,
)
from src.motion.contact_force_solver import ContactConstraintSpec, ContactSolverStatus
from src.motion.contact_model import (
    ContactLifecycle,
    ContactRecord,
    ContactType,
    EnvironmentalSurface,
    GeometricConstraintResult,
    LIMB_TO_BONE_NAME,
    MultiContactState,
    confirm_frame_contacts,
    enrich_motion_state_with_contacts,
    prepare_frame_contacts,
    refresh_source_contacts,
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
    resolve_frame_timing,
)
from src.motion.joint_limits import JointModel
from src.motion.rigid_link import BodyMassDistribution, validate_mass_distribution_consistency
from src.motion.whole_body_controller import (
    EndEffectorTarget,
    UnmetConstraint,
    WholeBodyControlResult,
    WholeBodyControlTargets,
    WholeBodyController,
)
from src.motion.whole_body_coordinator import coordinate_articulated_planned_pose
from src.rig.foot_contact import (
    evaluate_foot_support,
    lock_foot_contact,
    unlock_foot_contact,
)
from src.rig.ik import ANKLE_REST_Z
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
    *,
    mass_distribution: Optional[BodyMassDistribution] = None,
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

    # [UPDATED 2026-12-04T13:42:01+08:00] TASK 7-4
    # convert_body_motion_to_dynamics_state decomposes the shared interval estimate when available.
    angular_momentum = coordinates["inertia.angular_momentum_body_com"]
    momentum_time_semantics = None
    if inertia.interval_angular_momentum_world is not None and inertia.measurement_interval_sec is not None:
        angular_momentum = inertia.interval_angular_momentum_world
        momentum_time_semantics = "INTERVAL_MOMENTUM_ESTIMATE"

    articulated_momentum = {}
    if mass_distribution is not None:
        resolved = resolve_root_velocity_for_centroidal_momentum(
            pose, inertia, velocity,
            coordinates["velocity.com_linear_velocity"],
            angular_momentum,
            mass_distribution=mass_distribution,
        )
        articulated_momentum = {
            "internal_linear_momentum_world": resolved["internal_linear_momentum"],
            "internal_angular_momentum_world": resolved["internal_angular_momentum"],
            "root_to_com_world": tuple(
                com - root for com, root in zip(pose.com_world, pose.root_position)
            ),
        }

    return ForwardDynamicsState(
        timestamp=pose.time_sec,
        mass=inertia.total_mass_kg,
        com_position_world=coordinates["inertia.com_world"],
        com_velocity_world=coordinates["velocity.com_linear_velocity"],
        angular_momentum_about_com_world=angular_momentum,
        momentum_time_semantics=momentum_time_semantics,
        orientation_quat_world=q,
        inertia_tensor_body=inertia_body,
        **articulated_momentum,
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
# [UPDATED 2026-12-04T00:28:51+08:00]
# TASK 7-3
# CLASS: DynamicsMotionTarget
# PURPOSE: Allow root_position_world and root_orientation_quat_world to be None for articulated centroidal predictions.
# REASON: Centroidal evolution supplies CoM and momentum predictions while the whole-body coordinator resolves actual Root pose.
@dataclass(frozen=True)
class DynamicsMotionTarget:
    """WORLD_Z_UP candidate pose and predictions for one admitted dynamics step.

    The root quaternion is an active (w, x, y, z) Body-to-World rotation when
    supplied for standalone rigid-body steps, or None when articulated Root
    configuration is resolved by the whole-body coordinator.
    Position is in m, velocity in m/s, acceleration in m/s², angular momentum
    in kg·m²/s, angular momentum rate in N·m, and time in s.
    """

    source_frame: int
    target_frame: int
    source_time_sec: float
    target_time_sec: float
    dt: float
    root_position_world: Optional[Tuple[float, float, float]]
    root_orientation_quat_world: Optional[Tuple[float, float, float, float]]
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
# [UPDATED 2026-12-04T00:28:51+08:00]
# TASK 7-3
# FUNCTION: convert_dynamics_result_to_motion_target
# PURPOSE: Omit Root pose prediction and rigid-body inertia invariance for articulated centroidal predictions while preserving standalone rigid-body conversion.
# REASON: Bridge transfers admitted centroidal quantities without predicting articulated Root pose from fixed Root-CoM offset or rigid-body orientation.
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
    is_centroidal_prediction = (
        next_state.configuration_time_sec is not None
        or source_state.configuration_time_sec is not None
        or source_state.internal_linear_momentum_world is not None
        or source_state.internal_angular_momentum_world is not None
        or source_state.root_to_com_world is not None
    )

    if source_state.mass <= 0.0 or next_state.mass <= 0.0 or next_state.mass != source_state.mass:
        raise ValueError("The dynamics step must preserve positive mass")
    if not is_centroidal_prediction and next_state.inertia_tensor_body != source_state.inertia_tensor_body:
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
        expected_source_endpoint_momentum = (
            source_interval_inertia.interval_angular_momentum_world
            if (
                source_interval_inertia.interval_angular_momentum_world is not None
                or source_state.momentum_time_semantics == "MEASURED_INTERVAL_CORRECTED_ENDPOINT_ESTIMATE"
            )
            else source_interval_inertia.angular_momentum_body_com
        )
        if expected_source_endpoint_momentum is None or len(expected_source_endpoint_momentum) != 3 or not all(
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

            (
                predicted_interval_velocity,
                velocity_correction,
                momentum_correction,
                expected_source_endpoint_velocity,
                expected_source_endpoint_momentum,
            ) = estimate_dynamics_endpoint(
                expected_source_endpoint_velocity, expected_source_endpoint_momentum, interval, velocity.dt,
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
    quat_names = ("pose_quaternion", "source_quaternion") if is_centroidal_prediction else (
        "pose_quaternion", "source_quaternion", "next_quaternion",
    )
    for name in quat_names:
        quat = vectors[name]
        norm = math.hypot(*quat)
        if abs(norm - 1.0) > 1e-6:
            raise ValueError(f"{name} must have unit length within 1e-6")
        quaternions[name] = tuple(component / norm for component in quat)
    q0 = quaternions["source_quaternion"]
    pose_q = quaternions["pose_quaternion"]
    if source_state.configuration_time_sec is None and (
        min(math.dist(q0, pose_q), math.dist(q0, tuple(-v for v in pose_q))) > 1e-6
    ):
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

    c1 = vectors["next_com"]
    if is_centroidal_prediction:
        r1 = None
        q1 = None
    else:
        # Keep the measured local Root-to-CoM offset of the current configuration.
        q1 = quaternions["next_quaternion"]
        r0, c0 = vectors["root"], vectors["source_com"]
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
        # [INTRODUCED 2026-12-10T17:25:39+08:00] TASK FB-F13/14-2
        # FUNCTION: KinematicBridgeExecutor frame history VB payload
        # PURPOSE: Publish and restore the immutable VB payload with the existing frame history.
        # REASON: The Bridge transports the payload without computing buffer transitions.
        self._vb_state = None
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
            "_vb_state": self._vb_state,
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
        vb_next_state=None,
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
            "_vb_state": vb_next_state,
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
        *,
        experiment: Optional[ExperimentalConstraints] = None,
    ) -> BridgeExecutionResult:
        """Run the single coordinated frame pipeline.

        enforce_rom_clamping remains an accepted argument for callers. The
        coordinator supplies the ROM-valid candidate and WBC validates it.
        The sandbox may supply read-only experimental math for this frame.
        """
        arm = self.armature_obj
        root = self.root_obj
        frame = planned.frame

        # ---------------------------------------------------------------------
        # Time Step Resolution & Validation
        # ---------------------------------------------------------------------
        time_sec_f, effective_dt = resolve_frame_timing(
            frame, planned.time_seconds, dt, planned.dt, self._last_frame, self._last_time_sec, self.default_fps,
        )

        mass_dists = (
            ("controller", getattr(self.controller, "mass_distribution", None)),
            ("kinematics_tracker", getattr(self.kinematics_tracker, "mass_distribution", None)),
            ("inertia_model", getattr(self.inertia_model, "mass_distribution", None)),
        )
        ref_dist = validate_mass_distribution_consistency(mass_dists)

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
        native_hinge_limits = self.controller._read_native_hinge_limits(observed_pose, frame_resources)
        committed_actuator_pose = source[0].pose if source is not None else None

        effective_planned, active_limb_targets, surfaces = prepare_frame_contacts(
            planned=planned,
            last_multi_contact=self.last_multi_contact,
            surfaces=self.surfaces,
            dynamics_enabled=self.dynamics_config is not None,
            enable_environment_friction=self.enable_environment_friction,
            environment=self.environment,
            armature_obj=arm,
            joint_model=self.controller.joint_model,
            frame_resources=frame_resources,
        )

        # [INTRODUCED 2026-12-10T16:45:40+08:00]
        # TASK: FB-F08-1
        # FUNCTION: KinematicBridgeExecutor.execute_frame same-frame feedback
        # PURPOSE: Retain stage outputs by identity and attach produced evidence to the original exception.
        # REASON: Reference, prediction and coordinated candidate data precede actual execution and commit.
        same_frame_feedback: Dict[str, Any] = {
            "source_frame": self._last_frame,
            "target_frame": planned.frame,
            "target_time_sec": time_sec_f,
            "original_intent": planned,
            "source_time_sec": self._last_time_sec,
            "observed_pose": observed_pose,
            "observation_source": observation_source,
        }
        feedback_stage = "prepare_source"
        try:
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
                same_frame_feedback["source_body_motion_state"] = source_body
                if source_state is not None:
                    same_frame_feedback["source_dynamics_state"] = source_state
                if source_contact is not None:
                    same_frame_feedback["source_contacts"] = source_contact
                if (source_pose.frame != self._last_frame or source_pose.time_sec != self._last_time_sec
                        or source_contact is None or source_contact.frame != source_pose.frame
                        or source_contact.time_sec != source_pose.time_sec):
                    raise ValueError("Bridge source pose and contacts must match the last committed frame")
                if not math.isclose(time_sec_f - source_pose.time_sec, effective_dt, rel_tol=0.0, abs_tol=1e-9):
                    raise ValueError("Bridge effective_dt must equal target time minus the actual source time")
                if self.dynamics_config is not None:
                    if source_state is None or source_state.timestamp != source_pose.time_sec:
                        raise ValueError("Dynamics endpoint must match the last committed frame")
                    # [UPDATED 2026-12-04T00:08:03+08:00] TASK 7-2
                    # Approximate this integration interval with the verified source-time contacts.
                    previous_contact_ids = {
                        record.contact_id for record in source_contact.effective_contacts.values()
                    }
                    feedback_stage = "refresh_source_contacts"
                    source_contact = refresh_source_contacts(
                        source_contact, observed_pose, active_limb_targets,
                        self.environment, self.enable_environment_friction,
                    )
                    same_frame_feedback.update(
                        refreshed_source_contacts=source_contact,
                        source_contact_invalidations=source_contact.metadata.get("source_contact_invalidations"),
                        source_contact_release_requests=source_contact.metadata.get("source_contact_release_requests"),
                    )
                    feedback_stage = "convert_effective_contacts_to_force_constraints"
                    source_constraints = convert_effective_contacts_to_force_constraints(source_contact)
                    source_interval_contact_ids = tuple(sorted(spec.contact_id for spec in source_constraints))
                    source_invalidated_contact_ids = tuple(sorted(previous_contact_ids.difference(source_interval_contact_ids)))
                    same_frame_feedback.update(
                        source_interval_contact_ids=source_interval_contact_ids,
                        source_invalidated_contact_ids=source_invalidated_contact_ids,
                    )
                    feedback_stage = "_reconstruct_reference"
                    reference_pose, reference_interval, reference_inertia = self._reference_history[-1]
                    reference_body = replace(source_body, pose=reference_pose, velocity=reference_interval)
                    # [UPDATED 2026-12-07T21:50:59+08:00] TASK third-joint final correction
                    # FUNCTION: KinematicBridgeExecutor.execute_frame
                    # PURPOSE: Forward the experiment without taking ownership of it.
                    # REASON: Reference-only coordination uses the experimental math and
                    # BOX while excluding actual speed bounds and EMD attribution.
                    reference_planned, reference_evidence = self._reconstruct_reference(
                        effective_planned, reference_body, reference_inertia, source_contact, source_constraints,
                        None, self.controller.joint_model, ref_dist,
                        source_endpoint_state=source_state, inertia_model=self.inertia_model,
                        reference_only=True, actuator_pose=observed_pose,
                        committed_actuator_pose=committed_actuator_pose, native_hinge_limits=native_hinge_limits,
                        active_limb_targets=active_limb_targets, experiment=experiment,
                    )
                    same_frame_feedback.update(
                        reference_planned_pose=reference_planned,
                        reference_coordination_evidence=reference_evidence,
                    )
                    next_reference = reference_evidence["reference_state"]
                    same_frame_feedback["reference_configuration"] = next_reference[0]
                    feedback_stage = "prepare_dynamics_reference"
                    reference = prepare_dynamics_reference(self._reference_history, next_reference)
                    same_frame_feedback["dynamics_reference"] = reference
                    feedback_stage = "step_closed_loop_dynamics"
                    telemetry = step_closed_loop_dynamics(
                        state_curr=source_state,
                        reference=reference,
                        contacts=source_constraints,
                        config=replace(self.dynamics_config, dt=effective_dt),
                        frame_index=source_pose.frame,
                    )
                    same_frame_feedback["dynamics_telemetry"] = telemetry
                    feedback_stage = "convert_dynamics_result_to_motion_target"
                    motion_target = convert_dynamics_result_to_motion_target(
                        body_motion=source_body,
                        source_state=source_state,
                        dynamics_result=telemetry,
                        target_frame=planned.frame,
                        target_time_sec=time_sec_f,
                        dt=effective_dt,
                        source_interval_telemetry=source_telemetry, source_interval_inertia=source_inertia,
                    )
                    same_frame_feedback["dynamics_motion_target"] = motion_target
                    reference_pose_target = next_reference[0]

            # [INTRODUCED 2026-12-02T13:38:13+08:00]
            # TASK: 全身统一架构收敛 / Bridge 多重生产路径与控制权收敛
            # FUNCTION: KinematicBridgeExecutor.execute_frame
            # PURPOSE: Use one production coordination call regardless of the presence of a prediction.
            # REASON: Only verified candidates supply Root, limbs and native control commands.
            feedback_stage = "coordinate_articulated_planned_pose"
            execution_candidates = [] if source is not None else None
            coordination_args = (
                effective_planned, source_body, source_inertia, source_contact,
                source_constraints if motion_target is not None else (),
                motion_target, self.controller.joint_model, ref_dist,
            )
            coordination_inputs = dict(
                source_endpoint_state=source_state if motion_target is not None else None,
                planned_reference_pose=reference_pose_target,
                inertia_model=self.inertia_model, initial_pose=initial_pose,
                actuator_pose=observed_pose, committed_actuator_pose=committed_actuator_pose,
                native_hinge_limits=native_hinge_limits, active_limb_targets=active_limb_targets,
                experiment=experiment, vb_previous=self._vb_state, execution_candidates=execution_candidates,
            )
            effective_planned, coordination_evidence = coordinate_articulated_planned_pose(
                *coordination_args, **coordination_inputs,
            )
        except Exception as failure:
            same_frame_feedback["failure_stage"] = feedback_stage
            failure.same_frame_feedback = same_frame_feedback
            if feedback_stage == "convert_dynamics_result_to_motion_target" and isinstance(failure, (TypeError, ValueError)):
                # Preserve the existing FB-F07 fields for target conversion errors.
                failure.dynamics_telemetry = telemetry
                failure.target_frame = planned.frame
                failure.target_time_sec = time_sec_f
            raise

        # [INTRODUCED 2026-12-10T21:12:11+08:00] TASK FB-F16-2
        # FUNCTION: KinematicBridgeExecutor.execute_frame same-frame execution attempts
        # PURPOSE: Present a structured tracking rejection to the coordinator only after verified rollback.
        # REASON: Every dispatch uses the existing physical transaction and the original frame inputs.
        frame_feedback = same_frame_feedback
        rejected_executions = []
        for _ in range(1 + len(execution_candidates or ())):
            same_frame_feedback = dict(frame_feedback)
            # [UPDATED 2026-12-10T20:26:32+08:00] TASK FB-F16-1
            # FUNCTION: KinematicBridgeExecutor.execute_frame candidate evidence
            # PURPOSE: Retain the original candidate before WBC verification consumes its input.
            # REASON: Later rejection must report the same candidate even after verification pops it.
            same_frame_feedback["coordinated_planned_pose"] = effective_planned
            if "candidate_pose" in coordination_evidence:
                same_frame_feedback["candidate_pose"] = coordination_evidence["candidate_pose"]
            # [INTRODUCED 2026-12-10T17:25:39+08:00] TASK FB-F13/14-2
            # FUNCTION: KinematicBridgeExecutor.execute_frame VB publication payload
            # PURPOSE: Preserve the prepared VB transition and its frame transaction evidence.
            # REASON: Only the existing physical frame transaction can publish the prepared state.
            vb_next_state = coordination_evidence.pop("vb_next_state", self._vb_state)
            vb_frame_feedback = coordination_evidence.get("vb_frame_feedback")
            if vb_frame_feedback is not None:
                same_frame_feedback["vb_frame_feedback"] = vb_frame_feedback
            if "experimental_candidate_feedback" in coordination_evidence:
                same_frame_feedback["experimental_candidate_feedback"] = coordination_evidence["experimental_candidate_feedback"]
            coordination_evidence["same_frame_feedback"] = same_frame_feedback
            if motion_target is not None:
                # [UPDATED 2026-12-10T16:32:51+08:00]
                # TASK: FB-F05-1
                # FUNCTION: KinematicBridgeExecutor.execute_frame source contact feedback
                # PURPOSE: Forward ContactModel's source invalidations and planned releases with the interval IDs.
                # REASON: The result's multi_contact remains the authority for current executed support.
                coordination_evidence.update(
                    source_interval_contact_ids=source_interval_contact_ids,
                    source_invalidated_contact_ids=source_invalidated_contact_ids,
                    source_contact_invalidations=source_contact.metadata["source_contact_invalidations"],
                    source_contact_release_requests=source_contact.metadata["source_contact_release_requests"],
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
                if has_incompatible_root_rotation_keys(root, quaternion_mode, self._last_frame):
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
            wbc_validation_result = None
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
                nonlocal prepared, publication, animation, scene_execution_observed, wbc_validation_result
                scene_execution_observed = True
                # [UPDATED 2026-12-10T16:50:07+08:00]
                # TASK: FB-F09-1
                # FUNCTION: KinematicBridgeExecutor.execute_frame WBC validation feedback
                # PURPOSE: Preserve the result already produced even if precommit preparation raises.
                # REASON: WBC validation evidence precedes physical frame publication.
                wbc_validation_result = wbc_result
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
                    vb_next_state=vb_next_state,
                )
                publication = (
                    kin_result, next_history,
                    self.kinematics_tracker._capture_history_state(), self._capture_frame_history(),
                )
                if keyframe and result.success:
                    self.controller._verify_frame_resource_identity(frame_resources)
                    targets = _resolve_frame_animation_targets(frame_resources, frame, quaternion_mode)
                    animation = _capture_frame_animation_state(targets)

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
                    _verify_frame_animation_state(animation)
                    animation_started = True
                    _write_frame_keyframes(arm, frame, animation)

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
                    _restore_frame_animation_state(animation)

            # [INTRODUCED 2026-12-03T21:30:04+08:00] TASK6-6
            # FUNCTION: verify_animation_before_commit
            # PURPOSE: Prove animation recovery after the original scene has evaluated.
            # REASON: Keep uncertain output recovery inside the existing failure classification.
            def verify_animation_before_commit() -> None:
                if animation_started:
                    _verify_frame_animation_state(animation)

            # [INTRODUCED 2026-12-02T13:38:13+08:00]
            # TASK: 全身统一架构收敛 / Bridge 多重生产路径与控制权收敛
            # FUNCTION: KinematicBridgeExecutor.execute_frame
            # PURPOSE: Run one WBC call with precommit feedback and the existing rollback boundary.
            # REASON: The coordinator owns posture decisions and WBC must not apply a second ROM correction.
            try:
                returned_wbc_result = self.controller.execute_frame(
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
            except BaseException as failure:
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
                # [UPDATED 2026-12-10T16:50:07+08:00]
                # TASK: FB-F09-1
                # FUNCTION: KinematicBridgeExecutor.execute_frame WBC exception feedback
                # PURPOSE: Attach the existing transaction outcome and only results produced before failure.
                # REASON: A prepared result is evidence from before commit, even if the transaction later rolls back.
                same_frame_feedback.update(failure_stage="wbc_execution", transaction_outcome=dict(transaction_outcome))
                # [INTRODUCED 2026-12-10T17:36:23+08:00] TASK FB-F13/14-3
                # FUNCTION: KinematicBridgeExecutor.execute_frame VB physical feedback
                # PURPOSE: Associate existing transaction outcomes with the frame's VB observations.
                # REASON: A physical outcome carries no independent proof of local capacity adoption.
                if vb_frame_feedback is not None:
                    vb_frame_feedback["physical_transaction_state"] = state
                if wbc_validation_result is not None:
                    same_frame_feedback["wbc_validation_result"] = wbc_validation_result
                if prepared is not None:
                    failure.precommit_bridge_result = prepared[0]
                failure.same_frame_feedback = same_frame_feedback
                rejection = getattr(failure, "execution_candidate_rejection", None)
                if rejection is not None:
                    same_frame_feedback["execution_candidate_rejection"] = rejection
                if (
                    state != "ROLLED_BACK" or self._dynamics_requires_reinitialization
                    or rejection is None or rejection.get("kind") != "finite_configuration_mismatch"
                    or execution_candidates is None
                ):
                    if rejected_executions:
                        failure.prior_execution_rejections = tuple(rejected_executions)
                    raise
                rejected_executions.append(failure)
                replacement = coordinate_articulated_planned_pose(
                    *coordination_args, **coordination_inputs, execution_rejection=failure,
                )
                if replacement is None:
                    original_failure = rejected_executions[0]
                    if original_failure is failure:
                        raise
                    original_failure.followup_execution_rejections = tuple(rejected_executions[1:])
                    raise original_failure from None
                effective_planned, coordination_evidence = replacement
                continue
            if prepared is None:
                self._dynamics_requires_reinitialization = True
                same_frame_feedback.update(failure_stage="wbc_result_preparation", transaction_outcome=dict(transaction_outcome))
                if vb_frame_feedback is not None:
                    vb_frame_feedback["physical_transaction_state"] = transaction_outcome.get("state")
                if returned_wbc_result is not None:
                    same_frame_feedback["wbc_validation_result"] = returned_wbc_result
                failure = RuntimeError("WBC returned without preparing the frame")
                failure.same_frame_feedback = same_frame_feedback
                raise failure
            if vb_frame_feedback is not None:
                same_frame_feedback["transaction_outcome"] = dict(transaction_outcome)
                vb_frame_feedback["physical_transaction_state"] = transaction_outcome.get("state")
            if rejected_executions:
                same_frame_feedback["prior_execution_rejections"] = tuple(rejected_executions)
            return prepared[0]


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

        multi_contact, contact_geom_errors, effective_contacts, contacts_override = confirm_frame_contacts(
            armature_obj=arm,
            planned=planned,
            reference_planned=reference_planned,
            frame=frame,
            time_sec=time_sec_f,
            dynamics_enabled=dynamics_enabled,
            active_limb_targets=active_limb_targets,
            surfaces=surfaces,
            joint_model=self.controller.joint_model,
            frame_resources=frame_resources,
            last_multi_contact=self.last_multi_contact,
            end_effectors=wbc_res.end_effectors,
            unmet=unmet,
        )

        # [INTRODUCED 2026-12-10T20:26:32+08:00] TASK FB-F16-1
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result precommit measurement
        # PURPOSE: Retain each raw measurement as it becomes available before publication.
        # REASON: Later verification or rollback may prevent a BridgeExecutionResult from being prepared.
        same_frame_feedback = coordination_evidence.get("same_frame_feedback")
        precommit_measurement = {
            "measurement_stage": "precommit",
            "multi_contact": multi_contact,
            "contact_geometry_errors": contact_geom_errors,
        }
        if same_frame_feedback is not None:
            same_frame_feedback["precommit_measurement"] = precommit_measurement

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
            precommit_measurement["pose"] = initial_pose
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

        precommit_measurement["pose"] = kin_result.pose
        precommit_measurement["body_motion_state"] = kin_result

        # Telemetry D: Rigid Link Inertia Tensor & Whole-Body Angular Momentum
        # [UPDATED 2026-12-03T14:28:42+08:00] TASK: 全身统一架构收敛 / 5-6
        # KinematicBridgeExecutor._prepare_frame_result reuses the actual pose and velocity
        # so actual and candidate inertia use the same snapshot calculation.
        source_pose = None
        source_inertia = None
        if not initializing:
            source_body, _, _, source_inertia, _ = self._last_dynamics_source
            source_pose = source_body.pose
        inertia_state = compute_whole_body_inertia_from_snapshots(
            kin_result.pose,
            kin_result.velocity,
            self.inertia_model,
            source_pose=source_pose,
            source_inertia=source_inertia,
        )
        precommit_measurement["inertia_state"] = inertia_state

        # ---------------------------------------------------------------------
        # Phase 6: Prepare MotionState without issuing writes or publishing across frames
        # ---------------------------------------------------------------------
        # [INTRODUCED 2026-11-28T21:59:56+08:00]
        # TASK: 7C-4
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result.actual_feedback
        # PURPOSE: Build the next source from measured posture, differential velocity and effective contacts, and report error against the predicted target.
        # REASON: Keep planning, dynamics prediction, and achieved whole-body feedback independently observable.
        pose = kin_result.pose
        # [UPDATED 2026-12-04T19:56:48+08:00] TASK: FIX-2-4
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
        # PURPOSE: Publish the measured pose snapshot's CoM tuple in the existing frame outputs.
        # REASON: Keep both outputs aligned with the committed snapshot without using the rounded Vector result.
        com_world = pose.com_world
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
            feedback_state = convert_body_motion_to_dynamics_state(
                kin_result, inertia_state, mass_distribution=self.controller.mass_distribution,
            )
            if initializing:
                feedback_state = replace(feedback_state, momentum_time_semantics="INITIAL_CONDITION")
            constraints = convert_effective_contacts_to_force_constraints(multi_contact)

        if motion_target is not None:
            feedback_state = prepare_dynamics_feedback(
                source_pose, pose, velocity, inertia_state, feedback_state, telemetry, motion_target,
                effective_dt, coordination_evidence, multi_contact, frame,
            )
        self.controller._verify_coordinated_pose(pose, coordination_evidence, frame_resources)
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
            feedback_error = compute_dynamics_feedback_error(pose, feedback_state, motion_target, frame)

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

        # [UPDATED 2026-12-10T16:39:20+08:00]
        # TASK: FB-F07-1
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result dynamics feasibility feedback
        # PURPOSE: Carry the producer's interval outcome in the measured state returned to the action.
        # REASON: Dynamics advancement and control satisfaction are separate; the raw interval and measured state remain on BridgeExecutionResult.
        if motion_target is not None and telemetry is not None:
            motion_state.params["dynamics_feasibility"] = {
                "source_frame": motion_target.source_frame,
                "target_frame": motion_target.target_frame,
                "source_time_sec": motion_target.source_time_sec,
                "target_time_sec": motion_target.target_time_sec,
                "step_status": telemetry.step_status.value,
                "solver_status": telemetry.solver_status.value,
                "state_advanced": telemetry.state_advanced,
                "is_physically_valid": telemetry.is_physically_valid,
                "solver_is_physically_valid": telemetry.solver_is_physically_valid,
                "is_contact_solution_physically_valid": telemetry.is_contact_solution_physically_valid,
                "is_policy_admitted": telemetry.is_policy_admitted,
                "is_control_feasible": telemetry.is_control_feasible,
                "is_target_satisfied": telemetry.is_target_satisfied,
                "message": telemetry.message,
            }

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
