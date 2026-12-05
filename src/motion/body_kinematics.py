"""Continuous Body Motion State and Differential Kinematics (Task 6G-A).

Physics-constraint-assisted procedural animation: establishes a unified, reusable body
kinematics and differential velocity computation engine for the 19-bone humanoid character rig.

Core Capabilities:
1. Samples actual evaluated body postures from Blender Armature and WholeBodyController.
2. Derives spatial linear and angular velocities for:
   - Root node (world position, orientation, linear velocity, angular velocity vector).
   - Whole-body Center of Mass (CoM position and linear velocity).
   - 15 rigid mass segments (segment world CoM position, linear velocity, world angular velocity).
   - 17 anatomical joints (relative local rotation Euler/quaternion, local angular velocity).
   - 4 end effectors (world position, linear velocity, contact grounding flag).
3. Geodesic SO(3) angular velocity formulation via shortest-path quaternions:
   - Eliminates Euler wrap-around jump artifacts at +/-180 deg.
   - Singularity-free 3D angular velocity vectors in rad/s (and deg/s).
4. Explicit parameterization by arbitrary dt (no hardcoded 24 FPS assumption).
5. Explicit distinction between commanded velocities and derived velocities.
6. Transparent boundary handling for single-step causal tracking and full-trajectory smoothing.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from enum import Enum
from numbers import Real
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

import bpy
from mathutils import Euler, Matrix, Quaternion, Vector

from src.config import PipelineConfig
from src.motion.framework import ContactPointState, MotionMode, MotionState
from src.motion.forward_dynamics import (
    quat_normalize,
    quat_multiply,
)
from src.motion.joint_limits import (
    DEFAULT_HUMANOID_ROM_MODEL,
    JointLimitSpec,
    JointModel,
    extract_evaluated_bone_rotation_rad,
    normalize_angle_deg,
    normalize_angle_rad,
)
from src.motion.rigid_link import (
    DEMPSTER_WINTER_15_SEGMENT_MODEL,
    BodyMassDistribution,
    SegmentCoMResult,
    WholeBodyCoMResult,
    compute_whole_body_com,
)
from src.motion.whole_body_controller import WholeBodyControlResult
from src.rig.arm_ik import (
    ARM_IK_CONSTRAINT_NAMES,
    ARM_IK_TARGET_NAMES,
    HAND_ROT_CONSTRAINT_NAMES,
    _resolve_arm_controls,
)
from src.human_model import BONE_HIERARCHY, HumanModel, initialize_human_model
from src.rig.ik import FOOT_ROT_CONSTRAINT_NAMES, IK_CONSTRAINT_NAMES, IK_TARGET_NAMES, _resolve_leg_controls
from src.rig.pose import _resolve_rig_root


# [INTRODUCED 2026-11-29T15:26:26+08:00]
# TASK: 7D-1
# FUNCTION: Matrix4x4
# PURPOSE: Express the exact row-major shape of the persisted matrices.
# REASON: The snapshot must retain plain float values independently of Blender RNA.
Matrix4x4 = Tuple[
    Tuple[float, float, float, float],
    Tuple[float, float, float, float],
    Tuple[float, float, float, float],
    Tuple[float, float, float, float],
]


# =============================================================================
# Mathematical Helpers for Differential Kinematics
# =============================================================================

def relative_angular_velocity(
    q0: Quaternion,
    q1: Quaternion,
    dt: float,
    frame: str = "world",
) -> Vector:
    """Compute the 3D angular velocity vector in rad/s from orientation q0 to q1 over time dt.

    Mathematics:
        Uses the shortest geodesic path on the 3-sphere S^3 to represent relative rotation in SO(3).
        Guarantees dot(q0, q1) >= 0 to avoid antipodal ambiguity where q and -q represent
        the identical 3D rotation.

        - For frame="world" (Spatial angular velocity in World frame):
            R_rel = R_1 * R_0^(-1)  <=>  delta_q = q1 * q0^(-1)
            omega_world = (theta * n) / dt

        - For frame="local" (Body-fixed angular velocity in local frame):
            R_rel = R_0^(-1) * R_1  <=>  delta_q = q0^(-1) * q1
            omega_local = (theta * n) / dt

    Properties:
        - 100% free of Euler angle wrap-around spikes at +/-180 deg.
        - Robust against gimbal lock and kinematic singularities.
        - Returns a zero vector for a zero relative rotation within
          the existing numerical resolution. Invalid elapsed time
          does not represent a zero angular velocity.

    The result is the shortest relative-rotation vector divided
    by the supplied duration. It does not reconstruct an
    unobserved rotation path between the endpoints.
    """
    # [UPDATED 2026-12-03T14:15:55+08:00] TASK: 全身统一架构收敛 / 5-5
    # relative_angular_velocity rejects invalid time to preserve zero for measured zero rotation.
    if (
        isinstance(dt, bool)
        or not isinstance(dt, Real)
        or not math.isfinite(dt)
        or dt <= 1e-9
    ):
        raise ValueError(
            "Angular differentiation requires a finite positive dt"
        )

    # [INTRODUCED 2026-11-29T20:08:20+08:00]
    # TASK: 7D-4 FIX-3 BUG-01
    # FUNCTION: relative_angular_velocity
    # PURPOSE: Preserve small-angle angular velocity.
    # REASON: Avoid precision loss in mathutils axis-angle
    #         conversion by using existing float64 helpers.
    a = quat_normalize(tuple(q0))
    b = quat_normalize(tuple(q1))

    if math.fsum(x * y for x, y in zip(a, b)) < 0.0:
        b = tuple(-v for v in b)

    a_inv = (a[0], -a[1], -a[2], -a[3])

    if frame == "world":
        diff = quat_multiply(b, a_inv)
    elif frame == "local":
        diff = quat_multiply(a_inv, b)
    else:
        raise ValueError(
            f"Unknown frame '{frame}', expected 'world' or 'local'"
        )

    w, x, y, z = diff

    if w < 0.0:
        w, x, y, z = -w, -x, -y, -z

    s = math.hypot(x, y, z)
    angle = 2.0 * math.atan2(s, w)

    if s == 0.0 or angle < 1e-8:
        return Vector((0.0, 0.0, 0.0))

    scale = angle / (s * dt)

    return Vector((
        x * scale,
        y * scale,
        z * scale,
    ))


def relative_rotation_vector(
    q0: Quaternion,
    q1: Quaternion,
) -> Vector:
    """Compute the minimal 3D rotation displacement vector theta * n in radians from q0 to q1."""
    # [INTRODUCED 2026-11-29T20:08:20+08:00]
    # TASK: 7D-4 FIX-3 BUG-01
    # FUNCTION: relative_rotation_vector
    # PURPOSE: Reuse stable relative rotation extraction.
    # REASON: Keep one shortest-arc rotation kernel.
    return relative_angular_velocity(
        q0, q1, 1.0, frame="local"
    )


def linear_velocity(
    p0: Sequence[float],
    p1: Sequence[float],
    dt: float,
) -> Tuple[float, float, float]:
    """Compute 3D linear velocity (p1 - p0) / dt in m/s."""
    # [UPDATED 2026-12-03T14:15:55+08:00] TASK: 全身统一架构收敛 / 5-5
    # linear_velocity rejects invalid time so an undefined difference cannot appear stationary.
    if (
        isinstance(dt, bool)
        or not isinstance(dt, Real)
        or not math.isfinite(dt)
        or dt <= 1e-9
    ):
        raise ValueError(
            "Linear differentiation requires a finite positive dt"
        )
    return (
        (p1[0] - p0[0]) / dt,
        (p1[1] - p0[1]) / dt,
        (p1[2] - p0[2]) / dt,
    )


def linear_acceleration(
    v0: Sequence[float],
    v1: Sequence[float],
    dt: float,
) -> Tuple[float, float, float]:
    """Compute 3D linear acceleration (v1 - v0) / dt in m/s^2."""
    # [UPDATED 2026-12-03T14:15:55+08:00] TASK: 全身统一架构收敛 / 5-5
    # linear_acceleration rejects invalid time so an undefined change cannot appear constant.
    if (
        isinstance(dt, bool)
        or not isinstance(dt, Real)
        or not math.isfinite(dt)
        or dt <= 1e-9
    ):
        raise ValueError(
            "Acceleration differentiation requires a finite positive dt"
        )
    return (
        (v1[0] - v0[0]) / dt,
        (v1[1] - v0[1]) / dt,
        (v1[2] - v0[2]) / dt,
    )


# =============================================================================
# Data Structures: Snapshot, Velocities, and Motion State
# =============================================================================

@dataclass(frozen=True)
class BodyPoseSnapshot:
    """Evaluated kinematic snapshot of the character at a single discrete instant t.

    Stores the actual physical positions and orientations evaluated after FK/IK solving.
    """
    time_sec: float
    frame: Optional[int]
    root_position: Tuple[float, float, float]
    root_orientation_quat: Tuple[float, float, float, float]       # (w, x, y, z)
    root_orientation_euler_deg: Tuple[float, float, float]        # (roll, pitch, yaw) in deg
    pelvis_position: Tuple[float, float, float]
    pelvis_orientation_quat: Tuple[float, float, float, float]
    com_world: Tuple[float, float, float]
    segment_positions: Dict[str, Tuple[float, float, float]]      # segment_id -> (x, y, z) in world (m)
    segment_orientations: Dict[str, Tuple[float, float, float, float]]  # segment_id -> (w, x, y, z) quat
    joint_rotations_rad: Dict[str, Tuple[float, float, float]]    # bone_name -> (rx, ry, rz) relative local rad
    joint_quats: Dict[str, Tuple[float, float, float, float]]      # bone_name -> (w, x, y, z) relative local quat
    end_effectors: Dict[str, Tuple[float, float, float]]          # "hand_L", "hand_R", "foot_L", "foot_R" world (m)
    contacts: Dict[str, bool]                                     # limb -> is_locked / in_contact
    commanded_velocity: Optional[Tuple[float, float, float]] = None # Optional controller goal velocity (m/s)
    source: str = "evaluated_armature"

    # [INTRODUCED 2026-11-29T15:21:32+08:00]
    # TASK: 7D-1
    # FUNCTION: BodyPoseSnapshot.joint_space
    # PURPOSE: Store optional evaluated bone geometry and conservative control metadata as detached values.
    # REASON: Extend the existing snapshot only for explicitly requested joint-space sampling.
    bone_world_matrices: Optional[Dict[str, Matrix4x4]] = None
    bone_rest_parent_matrices: Optional[Dict[str, Matrix4x4]] = None
    bone_parent_names: Optional[Dict[str, Optional[str]]] = None
    joint_allowed_dofs: Optional[Dict[str, Tuple[str, ...]]] = None
    # [INTRODUCED 2026-12-02T14:45:12+08:00]
    # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
    # FUNCTION: BodyPoseSnapshot
    # PURPOSE: Store observed native actuator state independently of joint coordinates.
    # REASON: Constraint influence and actuator labels describe the rig, not anatomical freedoms.
    limb_constraint_influences: Optional[Dict[str, Dict[str, Optional[float]]]] = None
    joint_control_modes: Optional[Dict[str, str]] = None
    # [UPDATED 2026-12-03T00:12:08+08:00]
    # TASK: 全身统一架构收敛 / 5-1
    # FUNCTION: BodyPoseSnapshot.bone_rest_lengths / root_to_armature_matrix
    # PURPOSE: Store detached rest lengths in metres and the object assembly transform.
    # REASON: Let candidates inherit the same fixed geometry sampled for the actual rig.
    bone_rest_lengths: Optional[Dict[str, float]] = None
    root_to_armature_matrix: Optional[Matrix4x4] = None

    @property
    def root_yaw_deg(self) -> float:
        return self.root_orientation_euler_deg[2]


@dataclass(frozen=True)
class BodyVelocityState:
    """Derived finite-interval kinematic measurements or an initial velocity condition.

    time_sec labels the associated state. measurement_interval_sec records
    the actual sampled interval when available. Interval measurements are
    not guaranteed to equal instantaneous endpoint velocities.
    """
    time_sec: float
    dt: float                                                     # Time step used for differentiation (s)
    root_linear_velocity: Tuple[float, float, float]              # World frame (m/s)
    root_angular_velocity: Tuple[float, float, float]             # World frame (rad/s)
    root_angular_velocity_deg: Tuple[float, float, float]         # World frame (deg/s)
    pelvis_linear_velocity: Tuple[float, float, float]            # World frame (m/s)
    com_linear_velocity: Tuple[float, float, float]               # World frame (m/s)
    segment_linear_velocities: Dict[str, Tuple[float, float, float]]    # segment_id -> World CoM linear v (m/s)
    segment_angular_velocities: Dict[str, Tuple[float, float, float]]   # segment_id -> World angular v (rad/s)
    joint_angular_velocities: Dict[str, Tuple[float, float, float]]     # bone_name -> Body-local rate from the right-multiplied relative rotation (rad/s)
    joint_angular_velocities_deg: Dict[str, Tuple[float, float, float]] # bone_name -> Body-local rate from the right-multiplied relative rotation (deg/s)
    end_effector_velocities: Dict[str, Tuple[float, float, float]]      # limb -> World linear v (m/s)
    root_linear_acceleration: Tuple[float, float, float] = (0.0, 0.0, 0.0)  # World (m/s^2)
    root_angular_acceleration: Tuple[float, float, float] = (0.0, 0.0, 0.0) # World (rad/s^2)
    com_linear_acceleration: Tuple[float, float, float] = (0.0, 0.0, 0.0)   # World (m/s^2)
    commanded_velocity: Optional[Tuple[float, float, float]] = None         # Controller reference velocity
    velocity_tracking_error_mps: Optional[float] = None                     # ||derived_v - commanded_v|| (m/s)
    # [UPDATED 2026-12-03T14:15:55+08:00] TASK: 全身统一架构收敛 / 5-5
    # BodyVelocityState records the parent-rest rate and sampled times to identify each measurement.
    pelvis_local_linear_velocity: Optional[
        Tuple[float, float, float]
    ] = None
    measurement_interval_sec: Optional[
        Tuple[float, float]
    ] = None

    @property
    def root_speed_mps(self) -> float:
        vx, vy, vz = self.root_linear_velocity
        return math.sqrt(vx * vx + vy * vy + vz * vz)

    @property
    def root_horizontal_speed_mps(self) -> float:
        return math.hypot(self.root_linear_velocity[0], self.root_linear_velocity[1])

    @property
    def com_speed_mps(self) -> float:
        vx, vy, vz = self.com_linear_velocity
        return math.sqrt(vx * vx + vy * vy + vz * vz)

    @property
    def root_angular_speed_radps(self) -> float:
        wx, wy, wz = self.root_angular_velocity
        return math.sqrt(wx * wx + wy * wy + wz * wz)

    @property
    def root_angular_speed_degps(self) -> float:
        return math.degrees(self.root_angular_speed_radps)


@dataclass(frozen=True)
class BodyMotionState:
    """Unified composite body motion state containing both snapshot pose and differential velocities."""
    pose: BodyPoseSnapshot
    velocity: BodyVelocityState

    @property
    def frame(self) -> Optional[int]:
        return self.pose.frame

    @property
    def time_sec(self) -> float:
        return self.pose.time_sec

    @property
    def root_position(self) -> Tuple[float, float, float]:
        return self.pose.root_position

    @property
    def root_linear_velocity(self) -> Tuple[float, float, float]:
        return self.velocity.root_linear_velocity

    @property
    def root_angular_velocity(self) -> Tuple[float, float, float]:
        return self.velocity.root_angular_velocity

    @property
    def com_world(self) -> Tuple[float, float, float]:
        return self.pose.com_world

    @property
    def com_linear_velocity(self) -> Tuple[float, float, float]:
        return self.velocity.com_linear_velocity

    @property
    def speed_mps(self) -> float:
        return self.velocity.root_speed_mps

    @property
    def com_speed_mps(self) -> float:
        return self.velocity.com_speed_mps


# =============================================================================
# Sampling and Extraction Engine
# =============================================================================

def sample_body_pose_snapshot(
    armature_obj: Optional[bpy.types.Object] = None,
    root_obj: Optional[bpy.types.Object] = None,
    time_sec: float = 0.0,
    frame: Optional[int] = None,
    mass_distribution: Optional[BodyMassDistribution] = None,
    joint_model: Optional[JointModel] = None,
    commanded_velocity: Optional[Tuple[float, float, float]] = None,
    contacts_override: Optional[Mapping[str, bool]] = None,
    source: str = "evaluated_armature",
    *,
    com_result: Optional[WholeBodyCoMResult] = None,
    include_joint_space: bool = False,
    frame_resources: Optional[Mapping[str, Any]] = None,
    human_model: Optional[HumanModel] = None,
) -> BodyPoseSnapshot:
    """Sample a complete, evaluated BodyPoseSnapshot from the active Blender scene.

    Reads:
    - `CharacterRoot` World location and rotation quaternion.
    - `pelvis` PoseBone evaluated position and rotation quaternion.
    - Whole-Body CoM and 15 segment positions via `compute_whole_body_com`.
    - 17 anatomical joint evaluated relative rotations and quaternions via `extract_evaluated_bone_rotation_rad`.
    - Joint-space sampling also includes the pelvis relative rotation,
      without treating the pelvis as an anatomical ROM joint.
    - 4 end effectors (`hand_L`, `hand_R`, `foot_L`, `foot_R`) evaluated world positions.
    - Contact lock state for feet and hands.
    """
    # [UPDATED 2026-12-05T19:40:44+08:00] TASK 1-2
    # FUNCTION: sample_body_pose_snapshot
    # SOURCE: existing frame resource and fixed joint-space snapshot contract
    # PURPOSE: Match supplied model identities before reusing initialized rest data.
    # REASON: Allow the same fixed geometry to back both candidate seeds and measured snapshots.
    if human_model is not None:
        if armature_obj is None:
            armature_obj = human_model.armature_obj
        if root_obj is None:
            root_obj = human_model.root_obj
    # [UPDATED 2026-12-03T15:38:02+08:00] TASK: 全身统一架构收敛 / 6-1
    # sample_body_pose_snapshot uses the frame's original bindings for measured contacts and rig identity.
    if frame_resources is not None:
        if ((armature_obj is not None and armature_obj != frame_resources["arm"])
                or (root_obj is not None and root_obj != frame_resources["root"])):
            raise ValueError("Snapshot rig differs from the selected frame resources")
        armature_obj, root_obj = frame_resources["arm"], frame_resources["root"]
    if armature_obj is None:
        armature_obj = bpy.data.objects.get("CharacterArmature")
    if armature_obj is None or armature_obj.type != "ARMATURE":
        raise RuntimeError("Valid CharacterArmature object not found in scene")

    root_obj = _resolve_rig_root(
        armature_obj, root_obj, allow_unparented=not include_joint_space and frame_resources is None,
    )
    if root_obj is None:
        raise RuntimeError("Valid CharacterRoot object not found in scene")

    if human_model is not None:
        if (
            armature_obj != human_model.armature_obj
            or root_obj != human_model.root_obj
            or armature_obj.data != human_model.armature_data
            or armature_obj.data.session_uid != human_model.armature_data_uid
        ):
            raise ValueError("Snapshot rig differs from the initialized human model")
        if (
            (mass_distribution is not None and mass_distribution is not human_model.mass_distribution)
            or (joint_model is not None and joint_model is not human_model.joint_model)
        ):
            raise ValueError("Snapshot models differ from the initialized human model")
        dist = human_model.mass_distribution
        jm = human_model.joint_model
    else:
        dist = mass_distribution or DEMPSTER_WINTER_15_SEGMENT_MODEL
        jm = joint_model or DEFAULT_HUMANOID_ROM_MODEL
    bones = armature_obj.pose.bones if frame_resources is None else frame_resources["bones"]

    # [INTRODUCED 2026-11-29T15:21:32+08:00]
    # TASK: 7D-1
    # FUNCTION: sample_body_pose_snapshot.joint_space_admission
    # PURPOSE: Validate real pose hierarchy, ROM coverage and rigid transforms before reusing historical derived measurements.
    # REASON: Retain the actual bases and origins for later differential mappings without repairing invalid geometry.
    if type(include_joint_space) is not bool:
        raise TypeError("include_joint_space must be bool")
    joint_space = {}
    if include_joint_space:
        if isinstance(time_sec, bool) or not isinstance(time_sec, Real):
            raise TypeError("joint-space time_sec must be a finite non-negative number")
        if not math.isfinite(time_sec) or time_sec < 0:
            raise ValueError("joint-space time_sec must be finite and non-negative")
        if frame is not None and (isinstance(frame, bool) or not isinstance(frame, int)):
            raise TypeError("joint-space frame must be an integer or None")
        actual_names = set(bones.keys())
        if actual_names != set(BONE_HIERARCHY):
            raise ValueError("Pose bones do not match the canonical BONE_HIERARCHY")
        if any(segment.bone_name not in actual_names for segment in dist.segments):
            raise ValueError("Mass segment refers to a bone absent from the sampled rig")

        # [UPDATED 2026-12-03T00:12:08+08:00]
        # TASK: 全身统一架构收敛 / 5-1
        # FUNCTION: sample_body_pose_snapshot
        # PURPOSE: Capture static bone lengths and the Root-to-Armature object transform.
        # REASON: Keep fixed geometry independent of the internal root bone pose.
        if human_model is None:
            # A standalone snapshot has no inertia consumer. Retain its independently
            # validated mass distribution for measured CoM and reuse the rig initializer.
            human_model = initialize_human_model(armature_obj, root_obj, joint_model=jm)
        elif jm.joints != human_model.joint_specs:
            raise ValueError("Snapshot ROM specifications changed after human initialization")

        bone_rest_lengths = human_model.bone_rest_lengths
        world_matrices = {}
        world_from_armature = armature_obj.matrix_world
        if len(world_from_armature) != 4 or any(len(row) != 4 for row in world_from_armature):
            raise ValueError("Armature world transform must be a 4x4 matrix")
        transforms = [
            ("CharacterRoot world", root_obj.matrix_world, None, None),
            ("Armature world", world_from_armature, None, None),
        ]
        for name, expected_parent in human_model.bone_parent_names.items():
            bone = bones[name]
            parent = bone.parent
            parent_name = parent.name if parent is not None else None
            if parent_name != expected_parent:
                raise ValueError(f"Unexpected parent for bone {name!r}: {parent_name!r}")
            if int(bone.bone.as_pointer()) != human_model.bone_pointers[name]:
                raise ValueError(f"Rest bone identity changed for {name!r}")
            transforms.append((f"{name} world", world_from_armature @ bone.matrix, world_matrices, name))

        for label, matrix, destination, name in transforms:
            if len(matrix) != 4 or any(len(row) != 4 for row in matrix):
                raise ValueError(f"{label} transform must be a 4x4 matrix")
            rows = tuple(tuple(float(element) for element in row) for row in matrix)
            if not all(math.isfinite(x) for row in rows for x in row):
                raise ValueError(f"{label} transform must be finite")
            if any(abs(a - b) > 1e-6 for a, b in zip(rows[3], (0.0, 0.0, 0.0, 1.0))):
                raise ValueError(f"{label} transform has an invalid homogeneous row")
            if any(
                abs(math.fsum(rows[k][i] * rows[k][j] for k in range(3)) - float(i == j)) > 1e-5
                for i in range(3) for j in range(3)
            ) or abs(matrix.to_3x3().determinant() - 1.0) > 1e-5:
                raise ValueError(f"{label} transform must have a proper orthonormal rotation")
            if destination is not None:
                destination[name] = rows

        # [INTRODUCED 2026-11-29T15:21:32+08:00]
        # TASK: 7D-1
        # FUNCTION: sample_body_pose_snapshot.joint_control_modes
        # PURPOSE: Read the authority constraints and classify only conservative existing control candidates.
        # REASON: Distinguish missing constraints and active IK without creating control rights or writing the rig.
        influences = {}
        expected_constraints = {}
        for limb, ik_bone, rotation_bone, ik_names, rotation_names in (
            ("hand", "forearm", "hand", ARM_IK_CONSTRAINT_NAMES, HAND_ROT_CONSTRAINT_NAMES),
            ("foot", "shin", "foot", IK_CONSTRAINT_NAMES, FOOT_ROT_CONSTRAINT_NAMES),
        ):
            for side in ("L", "R"):
                values = {}
                for channel, placement, constraint_name, constraint_type in (
                    ("ik", f"{ik_bone}.{side}", ik_names[side], "IK"),
                    ("rotation", f"{rotation_bone}.{side}", rotation_names[side], "COPY_ROTATION"),
                ):
                    expected_constraints[placement] = constraint_name
                    constraint = (
                        bones[placement].constraints.get(constraint_name) if frame_resources is None
                        else frame_resources["constraints"][placement, constraint_name]
                    )
                    if constraint is None:
                        values[channel] = None
                        continue
                    if constraint.type != constraint_type:
                        raise ValueError(f"Invalid constraint type for {placement}/{constraint_name}")
                    # [INTRODUCED 2026-12-02T14:49:16+08:00]
                    # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
                    # FUNCTION: sample_body_pose_snapshot
                    # PURPOSE: Read only native geometry the finite execution model can represent.
                    # REASON: The modeled native hinge has two bones, no stretch and locked secondary IK axes.
                    if channel == "ik":
                        hinge = bones[placement]
                        if (constraint.chain_count != 2 or constraint.use_stretch or not constraint.use_tail
                                or hinge.lock_ik_x or not hinge.lock_ik_y or not hinge.lock_ik_z):
                            raise ValueError(f"Unsupported native IK configuration for {placement}/{constraint_name}")
                    weight = constraint.influence
                    if (isinstance(weight, bool) or not isinstance(weight, Real)
                            or not math.isfinite(weight) or not 0.0 <= weight <= 1.0):
                        raise ValueError(f"Invalid influence for {placement}/{constraint_name}")
                    values[channel] = 0.0 if constraint.mute else float(weight)
                influences[f"{limb}_{side}"] = values

        modes = {}
        for name in BONE_HIERARCHY:
            if name == "root":
                mode = "FIXED_ROOT_BONE"
            elif name == "pelvis":
                mode = "PELVIS_CANDIDATE"
            elif name in ("spine", "neck", "head"):
                mode = "AXIAL_FK_CANDIDATE"
            else:
                component, side = name.split(".")
                if component in ("thigh", "shin", "foot"):
                    mode = "LEG_IK_RESERVED"
                # [INTRODUCED 2026-12-02T14:45:12+08:00]
                # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
                # FUNCTION: sample_body_pose_snapshot
                # PURPOSE: Classify the clavicle as directly writable and the native two-bone chain separately.
                # REASON: The shoulder is outside the upper-arm and forearm IK chain and the hand rotation constraint.
                elif component == "shoulder":
                    mode = "ARM_FK_CANDIDATE"
                else:
                    weights = influences[f"hand_{side}"].values()
                    if any(weight is not None and weight > 0.0 for weight in weights):
                        mode = "ARM_IK_RESERVED"
                    elif all(weight == 0.0 for weight in weights):
                        mode = "ARM_FK_CANDIDATE"
                    else:
                        mode = "UNRESOLVED"

            if mode.endswith("_CANDIDATE"):
                for constraint in bones[name].constraints:
                    if constraint.name == expected_constraints.get(name):
                        continue
                    weight = constraint.influence
                    if (isinstance(weight, bool) or not isinstance(weight, Real)
                            or not math.isfinite(weight) or not 0.0 <= weight <= 1.0):
                        raise ValueError(f"Invalid influence for {name}/{constraint.name}")
                    if not constraint.mute and weight > 0.0:
                        mode = "UNRESOLVED"
                        break
            modes[name] = mode

        joint_space = {
            "bone_world_matrices": world_matrices,
            "bone_rest_parent_matrices": dict(human_model.bone_rest_parent_matrices),
            "bone_parent_names": dict(human_model.bone_parent_names),
            "joint_allowed_dofs": dict(human_model.joint_allowed_dofs),
            "limb_constraint_influences": influences,
            "joint_control_modes": modes,
            "bone_rest_lengths": dict(bone_rest_lengths),
            "root_to_armature_matrix": human_model.root_to_armature_matrix,
        }

    # 1. Root World Transform
    root_mat = root_obj.matrix_world
    root_pos = (root_mat.translation.x, root_mat.translation.y, root_mat.translation.z)
    root_q = root_mat.to_quaternion()
    root_quat = (root_q.w, root_q.x, root_q.y, root_q.z)
    root_euler = root_mat.to_euler("XYZ")
    root_euler_deg = (
        round(math.degrees(root_euler.x), 4),
        round(math.degrees(root_euler.y), 4),
        round(math.degrees(root_euler.z), 4),
    )

    # 2. Pelvis Pose
    pb_pelvis = bones.get("pelvis")
    if pb_pelvis is not None:
        pelvis_world_pos_v = armature_obj.matrix_world @ pb_pelvis.head
        pelvis_pos = (pelvis_world_pos_v.x, pelvis_world_pos_v.y, pelvis_world_pos_v.z)
        pelvis_world_mat = (armature_obj.matrix_world.to_3x3() @ pb_pelvis.matrix.to_3x3())
        pelvis_q = pelvis_world_mat.to_quaternion()
        pelvis_quat = (pelvis_q.w, pelvis_q.x, pelvis_q.y, pelvis_q.z)
    else:
        pelvis_pos = root_pos
        pelvis_quat = root_quat

    # 3. Whole-Body CoM and Segments
    # [INTRODUCED 2026-11-27T21:20:10+08:00]
    # FUNCTION: sample_body_pose_snapshot.authoritative_com_reuse
    # PURPOSE: Reuse externally provided WholeBodyCoMResult after validating mass distribution consistency so production callers avoid duplicate CoM computation while standalone callers preserve original behavior.
    # REASON: TASK 12-C BUG-02
    if com_result is not None:
        if not isinstance(com_result, WholeBodyCoMResult):
            raise TypeError("com_result must be a WholeBodyCoMResult instance")
        if not math.isclose(float(com_result.total_mass_kg), float(dist.total_mass_kg), rel_tol=1e-9, abs_tol=1e-9):
            raise ValueError(
                f"com_result.total_mass_kg ({com_result.total_mass_kg}) does not match mass_distribution ({dist.total_mass_kg})"
            )
        if len(com_result.segments) != len(dist.segments):
            raise ValueError(
                f"com_result segment count ({len(com_result.segments)}) does not match mass_distribution ({len(dist.segments)})"
            )
        for seg_spec in dist.segments:
            s_res = com_result.segments.get(seg_spec.segment_id)
            if (
                s_res is None
                or s_res.bone_name != seg_spec.bone_name
                or not math.isclose(float(s_res.mass_ratio), float(seg_spec.mass_ratio), rel_tol=1e-9, abs_tol=1e-9)
            ):
                raise ValueError(
                    f"com_result segment '{seg_spec.segment_id}' is missing or inconsistent with mass_distribution"
                )
        com_res = com_result
    else:
        # [UPDATED 2026-12-05T20:37:44+08:00] TASK 1-6
        # FUNCTION: sample_body_pose_snapshot
        # SOURCE: Existing resolved HumanModel and measured CoM entry point.
        # PURPOSE: Share initialized segment data with CoM sampling.
        # REASON: Let CoM keep the supplied distribution for standalone samples.
        com_res = compute_whole_body_com(armature_obj, dist, update_scene=False, human_model=human_model)
    # [INTRODUCED 2026-11-29T15:36:22+08:00]
    # TASK: 7D-1 FIX-1 BUG-01
    # FUNCTION: sample_body_pose_snapshot
    # PURPOSE: Validate supplied CoM against sampled joint geometry.
    # REASON: Reject stale or inconsistent segment measurements.
    if include_joint_space and com_result is not None:
        # [UPDATED 2026-12-05T20:01:07+08:00] TASK 1-3
        # FUNCTION: sample_body_pose_snapshot
        # SOURCE: Existing per-segment CoM validation and initialized HumanModel.
        # PURPOSE: Use fixed local CoM and segment mass for the matching instance.
        # REASON: Preserve independent sampling with a different mass definition.
        use_fixed_segments = human_model is not None and dist is human_model.mass_distribution
        weighted_positions = []
        for seg_spec in dist.segments:
            s_res = com_res.segments[seg_spec.segment_id]
            if use_fixed_segments:
                local = Vector(human_model.segment_local_coms[seg_spec.segment_id])
                mass = human_model.segment_masses_kg[seg_spec.segment_id]
            else:
                local = seg_spec.get_local_com(
                    actual_length=bone_rest_lengths[seg_spec.bone_name],
                )
                mass = seg_spec.mass_ratio * dist.total_mass_kg
            world = Matrix(world_matrices[seg_spec.bone_name]) @ local

            if (
                not all(math.isfinite(v) for vec in (
                    local, world, s_res.local_com, s_res.world_com
                ) for v in vec)
                or not math.isfinite(s_res.mass_kg)
                or not math.isfinite(mass)
                or not math.isclose(
                    s_res.mass_kg, mass,
                    rel_tol=1e-9, abs_tol=1e-9,
                )
                or math.dist(local, s_res.local_com) > 1e-6
                or math.dist(world, s_res.world_com) > 1e-5
            ):
                raise ValueError(
                    f"Inconsistent CoM geometry for {seg_spec.segment_id}"
                )

            weighted_positions.append(
                tuple(mass * v for v in s_res.world_com)
            )

        expected_com = tuple(
            math.fsum(p[i] for p in weighted_positions)
            / dist.total_mass_kg
            for i in range(3)
        )
        if (
            not all(math.isfinite(v) for v in expected_com)
            or not all(math.isfinite(v) for v in com_res.com_world)
            or math.dist(expected_com, com_res.com_world) > 1e-5
        ):
            raise ValueError("Inconsistent whole-body CoM geometry")

    # [UPDATED 2026-12-04T19:56:48+08:00] TASK: FIX-2-4
    # FUNCTION: sample_body_pose_snapshot
    # PURPOSE: Aggregate the measured segment positions with the candidate's weighted sum.
    # REASON: Keep snapshot CoM in a float tuple without resampling or aggregate Vector rounding.
    com_world = tuple(
        math.fsum(seg.mass_ratio * com_res.segments[seg.segment_id].world_com[axis] for seg in dist.segments)
        for axis in range(3)
    )

    seg_positions: Dict[str, Tuple[float, float, float]] = {}
    seg_orientations: Dict[str, Tuple[float, float, float, float]] = {}

    for seg_id, s_res in com_res.segments.items():
        seg_positions[seg_id] = (s_res.world_com.x, s_res.world_com.y, s_res.world_com.z)
        pb = bones.get(s_res.bone_name)
        if pb is not None:
            seg_mat = armature_obj.matrix_world.to_3x3() @ pb.matrix.to_3x3()
            sq = seg_mat.to_quaternion()
            seg_orientations[seg_id] = (sq.w, sq.x, sq.y, sq.z)
        else:
            seg_orientations[seg_id] = root_quat

    # 4. Joint Rotations (Local relative to rest pose in parent space)
    joint_rot_rad: Dict[str, Tuple[float, float, float]] = {}
    joint_quats: Dict[str, Tuple[float, float, float, float]] = {}

    # [UPDATED 2026-12-03T14:15:55+08:00] TASK: 全身统一架构收敛 / 5-5
    # sample_body_pose_snapshot aligns joint-space rotation keys with finite candidates.
    rotation_bone_names = (
        tuple(name for name in BONE_HIERARCHY if name != "root")
        if include_joint_space
        else tuple(jm.joints)
    )

    for bone_name in rotation_bone_names:
        pb = bones.get(bone_name)
        if pb is None:
            continue
        rx, ry, rz = extract_evaluated_bone_rotation_rad(pb)
        joint_rot_rad[bone_name] = (rx, ry, rz)
        jq = Euler((rx, ry, rz), "XYZ").to_quaternion()
        joint_quats[bone_name] = (jq.w, jq.x, jq.y, jq.z)

    # 5. End Effectors (hand_L, hand_R, foot_L, foot_R)
    end_effs: Dict[str, Tuple[float, float, float]] = {}
    contacts: Dict[str, bool] = {
        "foot_L": False,
        "foot_R": False,
        "hand_L": False,
        "hand_R": False,
    }

    if frame_resources is None:
        leg_controls = _resolve_leg_controls(armature_obj, allow_missing=True)
        arm_controls = _resolve_arm_controls(armature_obj, allow_missing=True)
    else:
        leg_controls = frame_resources["leg_controls"]
        arm_controls = frame_resources["arm_controls"]

    # Feet (ankle / shin.tail)
    for side in ("L", "R"):
        p_shin = bones.get(f"shin.{side}")
        if p_shin is not None:
            ankle_w = armature_obj.matrix_world @ p_shin.tail
            end_effs[f"foot_{side}"] = (ankle_w.x, ankle_w.y, ankle_w.z)
        ik_obj = leg_controls.get(IK_TARGET_NAMES[side])
        if ik_obj is not None:
            contacts[f"foot_{side}"] = bool(ik_obj.get("is_locked", False))

    # Hands (wrist / forearm.tail)
    for side in ("L", "R"):
        p_fore = bones.get(f"forearm.{side}")
        if p_fore is not None:
            wrist_w = armature_obj.matrix_world @ p_fore.tail
            end_effs[f"hand_{side}"] = (wrist_w.x, wrist_w.y, wrist_w.z)
        ik_obj = arm_controls.get(ARM_IK_TARGET_NAMES[side])
        if ik_obj is not None:
            contacts[f"hand_{side}"] = bool(ik_obj.get("is_locked", False))

    if contacts_override is not None:
        contacts.update(contacts_override)

    return BodyPoseSnapshot(
        time_sec=time_sec,
        frame=frame,
        root_position=root_pos,
        root_orientation_quat=root_quat,
        root_orientation_euler_deg=root_euler_deg,
        pelvis_position=pelvis_pos,
        pelvis_orientation_quat=pelvis_quat,
        com_world=com_world,
        segment_positions=seg_positions,
        segment_orientations=seg_orientations,
        joint_rotations_rad=joint_rot_rad,
        joint_quats=joint_quats,
        end_effectors=end_effs,
        contacts=contacts,
        commanded_velocity=commanded_velocity,
        source=source,
        **joint_space,
    )


def sample_body_pose_from_controller_result(
    ctrl_res: WholeBodyControlResult,
    time_sec: float,
    frame: Optional[int] = None,
    armature_obj: Optional[bpy.types.Object] = None,
    root_obj: Optional[bpy.types.Object] = None,
    mass_distribution: Optional[BodyMassDistribution] = None,
    joint_model: Optional[JointModel] = None,
    commanded_velocity: Optional[Tuple[float, float, float]] = None,
    *,
    include_joint_space: bool = False,
    frame_resources: Optional[Mapping[str, Any]] = None,
    # [UPDATED 2026-12-05T20:37:44+08:00] TASK 1-6
    # FUNCTION: sample_body_pose_from_controller_result
    # SOURCE: Existing sample_body_pose_snapshot interface.
    # PURPOSE: Forward the optional initialized human.
    # REASON: Preserve the historical wrapper's default sampling behavior.
    human_model: Optional[HumanModel] = None,
) -> BodyPoseSnapshot:
    """Sample a BodyPoseSnapshot directly from a WholeBodyControlResult and its armature."""
    # [INTRODUCED 2026-11-29T15:21:32+08:00]
    # TASK: 7D-1
    # FUNCTION: sample_body_pose_from_controller_result.joint_space
    # PURPOSE: Forward the opt-in and reuse the WBC CoM result for joint-space snapshots.
    # REASON: Preserve the historical controller-result wrapper for default callers.
    com_result = ctrl_res.com_result if include_joint_space is True else None
    return sample_body_pose_snapshot(
        armature_obj=armature_obj,
        root_obj=root_obj,
        time_sec=time_sec,
        frame=frame,
        mass_distribution=mass_distribution,
        joint_model=joint_model,
        commanded_velocity=commanded_velocity,
        source="whole_body_controller",
        com_result=com_result,
        include_joint_space=include_joint_space,
        frame_resources=frame_resources,
        human_model=human_model,
    )


# =============================================================================
# Differential Kinematics Evaluator & Tracker
# =============================================================================

def compute_differential_velocity(
    curr: BodyPoseSnapshot,
    prev: BodyPoseSnapshot,
    dt: Optional[float] = None,
    prev_velocity: Optional[BodyVelocityState] = None,
) -> BodyVelocityState:
    """Compute complete differential velocity state between two sequential snapshots.

    Args:
        curr: Current pose snapshot at time t.
        prev: Previous pose snapshot at time t - dt.
        dt: Optional interval to check against curr.time_sec - prev.time_sec.
        prev_velocity: Optional preceding velocity state to compute linear/angular accelerations.

    Returns:
        BodyVelocityState containing all linear and angular velocities.
    """
    # [UPDATED 2026-12-03T14:15:55+08:00] TASK: 全身统一架构收敛 / 5-5
    # compute_differential_velocity checks explicit dt and measures over the sampled interval.
    elapsed = curr.time_sec - prev.time_sec
    effective_dt = elapsed if dt is None else dt

    if (
        isinstance(effective_dt, bool)
        or not isinstance(effective_dt, Real)
        or not math.isfinite(effective_dt)
        or not math.isfinite(elapsed)
        or effective_dt <= 1e-9
        or elapsed <= 1e-9
        or not math.isclose(
            effective_dt,
            elapsed,
            rel_tol=0.0,
            abs_tol=1e-9,
        )
    ):
        raise ValueError(
            "Differential velocity requires the actual positive snapshot interval"
        )

    effective_dt = elapsed

    # [UPDATED 2026-12-03T14:28:42+08:00] TASK: 全身统一架构收敛 / 5-6
    # compute_differential_velocity matches the identities at both endpoints
    # so a missing entry cannot be skipped by the current-snapshot traversal.
    if not (
        set(curr.segment_positions)
        == set(curr.segment_orientations)
        == set(prev.segment_positions)
        == set(prev.segment_orientations)
    ):
        raise ValueError(
            "Differential segment identities must match across both snapshots"
        )

    if not (
        set(curr.joint_rotations_rad)
        == set(curr.joint_quats)
        == set(prev.joint_rotations_rad)
        == set(prev.joint_quats)
    ):
        raise ValueError(
            "Differential joint identities must match across both snapshots"
        )

    if set(curr.end_effectors) != set(prev.end_effectors):
        raise ValueError(
            "Differential end-effector identities must match across both snapshots"
        )

    # 1. Root Linear & Angular Velocities
    root_v = linear_velocity(prev.root_position, curr.root_position, effective_dt)
    q_root_prev = Quaternion(prev.root_orientation_quat)
    q_root_curr = Quaternion(curr.root_orientation_quat)
    root_w = relative_angular_velocity(q_root_prev, q_root_curr, effective_dt, frame="world")
    root_w_tuple = (root_w.x, root_w.y, root_w.z)
    root_w_deg_tuple = (
        math.degrees(root_w.x),
        math.degrees(root_w.y),
        math.degrees(root_w.z),
    )

    # 2. Pelvis & CoM Linear Velocities
    pelvis_v = linear_velocity(prev.pelvis_position, curr.pelvis_position, effective_dt)
    com_v = linear_velocity(prev.com_world, curr.com_world, effective_dt)

    # [UPDATED 2026-12-03T14:15:55+08:00] TASK: 全身统一架构收敛 / 5-5
    # compute_differential_velocity uses the finite pose's parent-rest frame for pelvis translation.
    pelvis_local_v = None

    if (
        curr.bone_world_matrices is not None
        or prev.bone_world_matrices is not None
    ):
        # [UPDATED 2026-12-03T14:28:42+08:00] TASK: 全身统一架构收敛 / 5-6
        # compute_differential_velocity requires both joint-space inputs
        # to define the same full set of local rotations and pelvis geometry.
        if (
            curr.bone_world_matrices is None
            or prev.bone_world_matrices is None
            or curr.bone_rest_parent_matrices is None
            or prev.bone_rest_parent_matrices is None
            or curr.bone_parent_names is None
            or prev.bone_parent_names is None
        ):
            raise ValueError(
                "Joint-space differentiation requires geometry at both endpoints"
            )

        expected_rotation_bones = set(BONE_HIERARCHY) - {"root"}

        if set(curr.joint_quats) != expected_rotation_bones:
            raise ValueError(
                "Joint-space differentiation requires all non-root bone rotations"
            )

        curr_pelvis_local = (
            Matrix(curr.bone_rest_parent_matrices["pelvis"]).inverted()
            @ Matrix(
                curr.bone_world_matrices[
                    curr.bone_parent_names["pelvis"]
                ]
            ).inverted()
            @ Matrix(curr.bone_world_matrices["pelvis"])
        ).translation

        prev_pelvis_local = (
            Matrix(prev.bone_rest_parent_matrices["pelvis"]).inverted()
            @ Matrix(
                prev.bone_world_matrices[
                    prev.bone_parent_names["pelvis"]
                ]
            ).inverted()
            @ Matrix(prev.bone_world_matrices["pelvis"])
        ).translation

        pelvis_local_v = linear_velocity(
            prev_pelvis_local,
            curr_pelvis_local,
            effective_dt,
        )

    # 3. Segment Linear & Angular Velocities
    seg_v: Dict[str, Tuple[float, float, float]] = {}
    seg_w: Dict[str, Tuple[float, float, float]] = {}

    # [UPDATED 2026-12-03T14:15:55+08:00] TASK: 全身统一架构收敛 / 5-5
    # compute_differential_velocity reads prior samples directly so missing history surfaces.
    for seg_id, p_curr in curr.segment_positions.items():
        p_prev = prev.segment_positions[seg_id]
        seg_v[seg_id] = linear_velocity(p_prev, p_curr, effective_dt)

        q_prev_s = Quaternion(prev.segment_orientations[seg_id])
        q_curr_s = Quaternion(curr.segment_orientations[seg_id])
        w_s = relative_angular_velocity(q_prev_s, q_curr_s, effective_dt, frame="world")
        seg_w[seg_id] = (w_s.x, w_s.y, w_s.z)

    # 4. Body-local rates from right-multiplied relative rotations
    joint_w: Dict[str, Tuple[float, float, float]] = {}
    joint_w_deg: Dict[str, Tuple[float, float, float]] = {}

    for bone_name, q_curr_t in curr.joint_quats.items():
        q_prev_t = prev.joint_quats[bone_name]
        jq_prev = Quaternion(q_prev_t)
        jq_curr = Quaternion(q_curr_t)
        jw = relative_angular_velocity(jq_prev, jq_curr, effective_dt, frame="local")
        joint_w[bone_name] = (jw.x, jw.y, jw.z)
        joint_w_deg[bone_name] = (math.degrees(jw.x), math.degrees(jw.y), math.degrees(jw.z))

    # 5. End Effector Linear Velocities
    eff_v: Dict[str, Tuple[float, float, float]] = {}
    for eff_id, pos_curr in curr.end_effectors.items():
        pos_prev = prev.end_effectors[eff_id]
        eff_v[eff_id] = linear_velocity(pos_prev, pos_curr, effective_dt)

    # 6. Accelerations (if previous velocity is provided)
    # [UPDATED 2026-12-03T14:15:55+08:00] TASK: 全身统一架构收敛 / 5-5
    # compute_differential_velocity uses the reference times of the two velocity values
    # so unequal intervals and initial conditions carry their actual timing.
    if prev_velocity is not None and prev_velocity.dt > 1e-9:
        current_midpoint = (
            prev.time_sec + curr.time_sec
        ) * 0.5

        if prev_velocity.measurement_interval_sec is None:
            previous_midpoint = prev_velocity.time_sec
        else:
            previous_start, previous_end = (
                prev_velocity.measurement_interval_sec
            )
            previous_midpoint = (
                previous_start + previous_end
            ) * 0.5

        acceleration_dt = current_midpoint - previous_midpoint

        root_a = linear_acceleration(
            prev_velocity.root_linear_velocity,
            root_v,
            acceleration_dt,
        )
        com_a = linear_acceleration(
            prev_velocity.com_linear_velocity,
            com_v,
            acceleration_dt,
        )
        prev_root_w = Vector(prev_velocity.root_angular_velocity)
        root_alpha_tuple = linear_acceleration(
            prev_root_w,
            root_w,
            acceleration_dt,
        )
    else:
        root_a = (0.0, 0.0, 0.0)
        com_a = (0.0, 0.0, 0.0)
        root_alpha_tuple = (0.0, 0.0, 0.0)

    # 7. Commanded vs Derived Velocity Comparison
    tracking_err = None
    if curr.commanded_velocity is not None:
        cmd_v = Vector(curr.commanded_velocity)
        der_v = Vector(root_v)
        tracking_err = (der_v - cmd_v).length

    return BodyVelocityState(
        time_sec=curr.time_sec,
        dt=effective_dt,
        root_linear_velocity=root_v,
        root_angular_velocity=root_w_tuple,
        root_angular_velocity_deg=root_w_deg_tuple,
        pelvis_linear_velocity=pelvis_v,
        com_linear_velocity=com_v,
        segment_linear_velocities=seg_v,
        segment_angular_velocities=seg_w,
        joint_angular_velocities=joint_w,
        joint_angular_velocities_deg=joint_w_deg,
        end_effector_velocities=eff_v,
        root_linear_acceleration=root_a,
        root_angular_acceleration=root_alpha_tuple,
        com_linear_acceleration=com_a,
        commanded_velocity=curr.commanded_velocity,
        velocity_tracking_error_mps=tracking_err,
        pelvis_local_linear_velocity=pelvis_local_v,
        measurement_interval_sec=(
            prev.time_sec,
            curr.time_sec,
        ),
    )


def create_zero_velocity_state(
    snapshot: BodyPoseSnapshot,
    dt: float = 1.0 / 24.0,
) -> BodyVelocityState:
    """Create the explicit stationary initial velocity condition without
    inventing a preceding measurement interval.
    """
    # [UPDATED 2026-12-03T14:15:55+08:00] TASK: 全身统一架构收敛 / 5-5
    # create_zero_velocity_state validates the initial time scale and records no sampled interval.
    if (
        isinstance(dt, bool)
        or not isinstance(dt, Real)
        or not math.isfinite(dt)
        or dt <= 1e-9
    ):
        raise ValueError(
            "Initial velocity condition requires a finite positive dt"
        )

    zeros_3 = (0.0, 0.0, 0.0)
    seg_zeros = {s: zeros_3 for s in snapshot.segment_positions}
    joint_zeros = {j: zeros_3 for j in snapshot.joint_rotations_rad}
    eff_zeros = {e: zeros_3 for e in snapshot.end_effectors}
    return BodyVelocityState(
        time_sec=snapshot.time_sec,
        dt=dt,
        root_linear_velocity=zeros_3,
        root_angular_velocity=zeros_3,
        root_angular_velocity_deg=zeros_3,
        pelvis_linear_velocity=zeros_3,
        com_linear_velocity=zeros_3,
        segment_linear_velocities=seg_zeros,
        segment_angular_velocities=seg_zeros,
        joint_angular_velocities=joint_zeros,
        joint_angular_velocities_deg=joint_zeros,
        end_effector_velocities=eff_zeros,
        root_linear_acceleration=zeros_3,
        root_angular_acceleration=zeros_3,
        com_linear_acceleration=zeros_3,
        commanded_velocity=snapshot.commanded_velocity,
        velocity_tracking_error_mps=0.0 if snapshot.commanded_velocity is not None else None,
        pelvis_local_linear_velocity=(
            zeros_3
            if snapshot.bone_world_matrices is not None
            else None
        ),
        measurement_interval_sec=None,
    )


# =============================================================================
# BodyKinematicsTracker Class
# =============================================================================

class BodyKinematicsTracker:
    """Stateful body kinematics tracking coordinator.

    Provides sequential online frame updates and batch trajectory evaluation across animations.
    """

    def __init__(
        self,
        armature_obj: Optional[bpy.types.Object] = None,
        root_obj: Optional[bpy.types.Object] = None,
        mass_distribution: Optional[BodyMassDistribution] = None,
        joint_model: Optional[JointModel] = None,
        config: Optional[PipelineConfig] = None,
        *,
        human_model: Optional[HumanModel] = None,
    ) -> None:
        self.config = config or PipelineConfig()
        # [UPDATED 2026-12-05T19:40:44+08:00] TASK 1-2
        # FUNCTION: BodyKinematicsTracker.__init__
        # SOURCE: existing tracker model parameters
        # PURPOSE: Bind an optional shared human instance independently of tracker history.
        # REASON: Keep standalone construction and custom inputs compatible.
        self.human_model = human_model
        if human_model is not None:
            if armature_obj is None:
                armature_obj = human_model.armature_obj
            if root_obj is None:
                root_obj = human_model.root_obj
        if armature_obj is None:
            armature_obj = bpy.data.objects.get("CharacterArmature")
        self.armature_obj = armature_obj

        if self.armature_obj is not None:
            root_obj = _resolve_rig_root(self.armature_obj, root_obj, allow_unparented=True)
        self.root_obj = root_obj

        if human_model is not None:
            if (
                self.armature_obj != human_model.armature_obj
                or self.root_obj != human_model.root_obj
                or self.armature_obj.data != human_model.armature_data
                or self.armature_obj.data.session_uid != human_model.armature_data_uid
                or (mass_distribution is not None and mass_distribution != human_model.mass_distribution)
                or (joint_model is not None and joint_model != human_model.joint_model)
            ):
                raise ValueError("Tracker inputs differ from the initialized human model")
            mass_distribution = human_model.mass_distribution
            joint_model = human_model.joint_model

        self.mass_distribution = mass_distribution or DEMPSTER_WINTER_15_SEGMENT_MODEL
        self.joint_model = joint_model or DEFAULT_HUMANOID_ROM_MODEL

        self._prev_snapshot: Optional[BodyPoseSnapshot] = None
        self._prev_velocity: Optional[BodyVelocityState] = None
        self._history: List[BodyMotionState] = []

    def reset(self) -> None:
        """Reset internal history and tracking buffers."""
        # [UPDATED 2026-12-03T20:54:58+08:00] TASK: 全身统一架构收敛 / 6-4
        # BodyKinematicsTracker.reset protects the existing history when clearing it or verifying the reset fails.
        original = self._capture_history_state(for_reset=True)
        try:
            self._prev_snapshot = None
            self._prev_velocity = None
            self._history.clear()
            self._verify_history_state(original, expect_empty=True)
        except BaseException as reset_error:
            try:
                self._restore_history_state(original)
                self._verify_history_state(original)
            except BaseException as recovery_error:
                raise BaseExceptionGroup(
                    "Tracker reset and history recovery failed", [reset_error, recovery_error],
                ) from None
            raise

    # [INTRODUCED 2026-12-03T20:54:58+08:00] TASK: 全身统一架构收敛 / 6-4
    # _capture_history_state records the original history boundary and predecessor references
    # so frame recovery needs constant space and only an explicit reset saves all shallow references.
    def _capture_history_state(self, *, for_reset: bool = False) -> Dict[str, Any]:
        history = self._history
        return {
            "history": history,
            "length": len(history),
            "tail": history[-1] if history else None,
            "previous_pose": self._prev_snapshot,
            "previous_velocity": self._prev_velocity,
            "reset_items": tuple(history) if for_reset else None,
        }

    # [INTRODUCED 2026-12-03T20:54:58+08:00] TASK: 全身统一架构收敛 / 6-4
    # _restore_history_state preserves the original list and restores its append boundary
    # or original reset contents so existing history entries retain their identities.
    def _restore_history_state(self, original: Dict[str, Any]) -> None:
        history = self._history
        if history is not original["history"]:
            raise RuntimeError("Tracker history recovery unverified: original list identity changed")
        reset_items = original["reset_items"]
        if reset_items is not None:
            history[:] = reset_items
        else:
            length = original["length"]
            if len(history) < length or (length and history[length - 1] is not original["tail"]):
                raise RuntimeError("Tracker history recovery unverified: original history boundary changed")
            del history[length:]
        self._prev_snapshot = original["previous_pose"]
        self._prev_velocity = original["previous_velocity"]

    # [INTRODUCED 2026-12-03T20:54:58+08:00] TASK: 全身统一架构收敛 / 6-4
    # _verify_history_state verifies reference identities after recovery or an explicit reset.
    def _verify_history_state(self, original: Dict[str, Any], *, expect_empty: bool = False) -> None:
        history = self._history
        length = 0 if expect_empty else original["length"]
        previous_pose = None if expect_empty else original["previous_pose"]
        previous_velocity = None if expect_empty else original["previous_velocity"]
        if (
            history is not original["history"]
            or len(history) != length
            or (length and history[-1] is not original["tail"])
            or self._prev_snapshot is not previous_pose
            or self._prev_velocity is not previous_velocity
        ):
            raise RuntimeError("Tracker history verification failed: list, boundary, or predecessor changed")
        reset_items = original["reset_items"]
        if reset_items is not None and not expect_empty and any(
            actual is not expected for actual, expected in zip(history, reset_items)
        ):
            raise RuntimeError("Tracker history verification failed: original reset entry identity changed")

    # [INTRODUCED 2026-12-03T20:54:58+08:00] TASK: 全身统一架构收敛 / 6-4
    # _verify_committed_predecessor confirms the actual motion state and both pointers share one publication.
    def _verify_committed_predecessor(self, expected_state: BodyMotionState) -> None:
        if (
            not self._history
            or self._history[-1] is not expected_state
            or self._prev_snapshot is not expected_state.pose
            or self._prev_velocity is not expected_state.velocity
        ):
            raise RuntimeError("Tracker committed predecessor does not match the expected motion state")

    # [INTRODUCED 2026-11-27T20:56:20+08:00]
    # FUNCTION: BodyKinematicsTracker.update() / BodyKinematicsTracker.sample_and_update()
    # PURPOSE: Support non-publishing differential evaluation (commit=False) and precomputed BodyMotionState commit without repeating differential kinematics or exposing private Tracker state to callers.
    # REASON: TASK 12-B BUG-02
    def update(
        self,
        snapshot: BodyPoseSnapshot,
        dt: Optional[float] = None,
        *,
        commit: bool = True,
        precomputed_state: Optional[BodyMotionState] = None,
    ) -> BodyMotionState:
        """Process a new pose snapshot in causal sequential order and return the updated BodyMotionState."""
        if precomputed_state is not None:
            if not isinstance(precomputed_state, BodyMotionState):
                raise TypeError("precomputed_state must be a BodyMotionState instance")
            if precomputed_state.pose is not snapshot:
                raise ValueError("precomputed_state.pose must match the passed snapshot")
            motion_state = precomputed_state
        else:
            if self._prev_snapshot is None:
                # First frame: initialize with zero velocity (or dt from config)
                # [UPDATED 2026-12-03T14:15:55+08:00] TASK: 全身统一架构收敛 / 5-5
                # BodyKinematicsTracker.update defaults only when the caller omits dt.
                default_dt = (
                    1.0 / self.config.fps
                    if dt is None
                    else dt
                )
                vel_state = create_zero_velocity_state(snapshot, dt=default_dt)
            else:
                vel_state = compute_differential_velocity(
                    curr=snapshot,
                    prev=self._prev_snapshot,
                    dt=dt,
                    prev_velocity=self._prev_velocity,
                )

            motion_state = BodyMotionState(pose=snapshot, velocity=vel_state)

        # [INTRODUCED 2026-11-28T21:33:34+08:00]
        # TASK: 7C-4
        # FUNCTION: BodyKinematicsTracker.update.commit
        # PURPOSE: Append the exact prepared state before publishing history pointers.
        # REASON: A failed append must preserve the previous frame.
        # [UPDATED 2026-12-03T20:54:58+08:00] TASK: 全身统一架构收敛 / 6-4
        # BodyKinematicsTracker.update restores all three history fields when publication cannot be verified.
        if commit:
            original = self._capture_history_state()
            if original["tail"] is motion_state:
                raise RuntimeError("Tracker motion state is already the committed predecessor")
            try:
                self._history.append(motion_state)
                self._prev_snapshot = motion_state.pose
                self._prev_velocity = motion_state.velocity
                if self._history is not original["history"] or len(self._history) != original["length"] + 1:
                    raise RuntimeError("Tracker publication did not append exactly one state to the original list")
                self._verify_committed_predecessor(motion_state)
            except BaseException as publication_error:
                try:
                    self._restore_history_state(original)
                    self._verify_history_state(original)
                except BaseException as recovery_error:
                    raise BaseExceptionGroup(
                        "Tracker publication and history recovery failed", [publication_error, recovery_error],
                    ) from None
                raise
        return motion_state

    # [INTRODUCED 2026-11-27T21:21:10+08:00]
    # FUNCTION: BodyKinematicsTracker.sample_and_update()
    # PURPOSE: Accept optional authoritative com_result and MultiContactState-derived contacts_override keyword-only arguments and forward them to sample_body_pose_snapshot() while preserving standalone defaults.
    # REASON: TASK 12-C BUG-02 & BUG-03
    def sample_and_update(
        self,
        time_sec: float,
        frame: Optional[int] = None,
        commanded_velocity: Optional[Tuple[float, float, float]] = None,
        dt: Optional[float] = None,
        *,
        commit: bool = True,
        com_result: Optional[WholeBodyCoMResult] = None,
        contacts_override: Optional[Mapping[str, bool]] = None,
        include_joint_space: bool = False,
        frame_resources: Optional[Mapping[str, Any]] = None,
    ) -> BodyMotionState:
        """Sample current scene state and perform sequential differential update."""
        # [INTRODUCED 2026-11-29T15:21:32+08:00]
        # TASK: 7D-1
        # FUNCTION: BodyKinematicsTracker.sample_and_update.joint_space
        # PURPOSE: Forward explicit joint-space sampling into the existing snapshot and update path.
        # REASON: Reuse the same history and candidate commit contract.
        snap = sample_body_pose_snapshot(
            armature_obj=self.armature_obj,
            root_obj=self.root_obj,
            time_sec=time_sec,
            frame=frame,
            mass_distribution=self.mass_distribution,
            joint_model=self.joint_model,
            commanded_velocity=commanded_velocity,
            contacts_override=contacts_override,
            com_result=com_result,
            include_joint_space=include_joint_space,
            frame_resources=frame_resources,
            human_model=self.human_model,
        )
        return self.update(snap, dt=dt, commit=commit)

    def compute_trajectory_motion_states(
        self,
        snapshots: Sequence[BodyPoseSnapshot],
        method: str = "backward",
        default_dt: Optional[float] = None,
    ) -> List[BodyMotionState]:
        """Compute complete BodyMotionState trajectory from a pre-recorded sequence of snapshots.

        Methods:
            - "backward": Causal backward difference (v[k] = (p[k] - p[k-1]) / dt).
            - "central": Two-sided interval differences for interior frames,
              with one-sided endpoint estimates. The full sampled duration
              and actual measurement interval are retained. The interior
              estimate has the usual second-order central-difference
              interpretation for uniform time spacing.
        """
        n = len(snapshots)
        if n == 0:
            return []
        if n == 1:
            # [UPDATED 2026-12-03T14:15:55+08:00] TASK: 全身统一架构收敛 / 5-5
            # BodyKinematicsTracker.compute_trajectory_motion_states defaults only an omitted initial dt.
            dt = (
                1.0 / self.config.fps
                if default_dt is None
                else default_dt
            )
            return [BodyMotionState(pose=snapshots[0], velocity=create_zero_velocity_state(snapshots[0], dt=dt))]

        results: List[BodyMotionState] = []

        if method == "backward":
            prev_v = None
            for i, snap in enumerate(snapshots):
                if i == 0:
                    # [UPDATED 2026-12-03T14:15:55+08:00] TASK: 全身统一架构收敛 / 5-5
                    # BodyKinematicsTracker.compute_trajectory_motion_states uses available sample times.
                    dt = snapshots[1].time_sec - snapshots[0].time_sec
                    vel = create_zero_velocity_state(snap, dt=dt)
                else:
                    vel = compute_differential_velocity(snap, snapshots[i - 1], prev_velocity=prev_v)
                prev_v = vel
                results.append(BodyMotionState(pose=snap, velocity=vel))
            return results

        elif method == "central":
            # Interior frames use central difference; endpoints use one-sided differences
            vel_states: List[BodyVelocityState] = []
            for i in range(n):
                if i == 0:
                    dt = snapshots[1].time_sec - snapshots[0].time_sec
                    vel = compute_differential_velocity(snapshots[1], snapshots[0], dt=dt)
                    vel = replace(vel, time_sec=snapshots[0].time_sec)
                elif i == n - 1:
                    dt = snapshots[n - 1].time_sec - snapshots[n - 2].time_sec
                    vel = compute_differential_velocity(snapshots[n - 1], snapshots[n - 2], dt=dt)
                else:
                    # Central difference: compare i+1 with i-1 over total span (t[i+1] - t[i-1])
                    dt_span = snapshots[i + 1].time_sec - snapshots[i - 1].time_sec
                    vel = compute_differential_velocity(snapshots[i + 1], snapshots[i - 1], dt=dt_span)
                    # [UPDATED 2026-12-03T14:15:55+08:00] TASK: 全身统一架构收敛 / 5-5
                    # BodyKinematicsTracker.compute_trajectory_motion_states labels the central estimate
                    # with its state time while preserving the full sampled duration.
                    vel = replace(vel, time_sec=snapshots[i].time_sec)
                vel_states.append(vel)

            # Compute accelerations via central difference on velocity states
            for i in range(n):
                snap = snapshots[i]
                v_curr = vel_states[i]
                if 0 < i < n - 1:
                    # [UPDATED 2026-12-03T14:15:55+08:00] TASK: 全身统一架构收敛 / 5-5
                    # BodyKinematicsTracker.compute_trajectory_motion_states compares velocity samples
                    # at their interval midpoints to account for the actual measurement times.
                    previous_start, previous_end = (
                        vel_states[i - 1].measurement_interval_sec
                    )

                    next_start, next_end = (
                        vel_states[i + 1].measurement_interval_sec
                    )

                    previous_midpoint = (
                        previous_start + previous_end
                    ) * 0.5

                    next_midpoint = (
                        next_start + next_end
                    ) * 0.5

                    dt_span = next_midpoint - previous_midpoint
                    if dt_span > 1e-9:
                        a_root = linear_velocity(vel_states[i - 1].root_linear_velocity, vel_states[i + 1].root_linear_velocity, dt_span)
                        a_com = linear_velocity(vel_states[i - 1].com_linear_velocity, vel_states[i + 1].com_linear_velocity, dt_span)
                        w_diff = Vector(vel_states[i + 1].root_angular_velocity) - Vector(vel_states[i - 1].root_angular_velocity)
                        alpha_root = tuple(w_diff / dt_span)
                        v_curr = replace(
                            v_curr,
                            root_linear_acceleration=a_root,
                            com_linear_acceleration=a_com,
                            root_angular_acceleration=alpha_root,
                        )
                results.append(BodyMotionState(pose=snap, velocity=v_curr))
            return results
        else:
            raise ValueError(f"Unknown differentiation method: '{method}', expected 'backward' or 'central'")


# =============================================================================
# Seamless Integration Helpers with MotionState
# =============================================================================

def enrich_motion_state_with_kinematics(
    motion_state: MotionState,
    body_motion_state: BodyMotionState,
) -> MotionState:
    """Enrich an existing MotionState with comprehensive body kinematics telemetry.

    Injects:
    - `params["com_world"]`: (x, y, z)
    - `params["com_linear_velocity"]`: (vx, vy, vz)
    - `params["root_angular_velocity_radps"]`: (wx, wy, wz)
    - `params["root_angular_velocity_degps"]`: (wx, wy, wz)
    - `params["segment_linear_velocities"]`: dict of segment speeds
    - `params["joint_angular_velocities_deg"]`: dict of joint angular speeds
    - `params["velocity_tracking_error_mps"]`: float

    Returns a new MotionState clone without mutating the original.
    """
    p = dict(motion_state.params)
    v = body_motion_state.velocity
    snap = body_motion_state.pose

    p["com_world"] = snap.com_world
    p["com_linear_velocity"] = v.com_linear_velocity
    p["root_angular_velocity_radps"] = v.root_angular_velocity
    p["root_angular_velocity_degps"] = v.root_angular_velocity_deg
    p["root_derived_linear_velocity"] = v.root_linear_velocity
    p["segment_linear_velocities"] = v.segment_linear_velocities
    p["joint_angular_velocities_deg"] = v.joint_angular_velocities_deg
    if v.velocity_tracking_error_mps is not None:
        p["velocity_tracking_error_mps"] = v.velocity_tracking_error_mps

    return motion_state.clone_with(params=p)


# [INTRODUCED 2026-11-29T15:43:55+08:00]
# TASK: 7D-2
# FUNCTION: compute_body_geometric_jacobians
# PURPOSE: Map generalized instantaneous motion to segment and CoM velocities.
# REASON: Reuse evaluated joint geometry for subsequent momentum mapping.
def compute_body_geometric_jacobians(
    snapshot: BodyPoseSnapshot,
    mass_distribution: Optional[BodyMassDistribution] = None,
    *,
    # [UPDATED 2026-12-05T20:37:44+08:00] TASK 1-6
    # FUNCTION: compute_body_geometric_jacobians
    # SOURCE: Initialized segment ancestry and finite-coordinate influence.
    # PURPOSE: Share fixed topology where the snapshot and physical segment bindings agree.
    # REASON: Keep the entire geometric tangent space and evaluate its axes at the current pose.
    human_model: Optional[HumanModel] = None,
):
    """Return columns, segment Jv, segment Jw and whole-body Jc.

    Jacobians are column-major tuples of world-space 3-vectors.

    Root translation and rotation use world-space axes.
    Pelvis translation uses parent-rest axes.
    Internal rotation uses right-multiplied local tangent axes.

    This is geometric differentiation with other relative
    transforms held fixed, not differentiation of the IK solver.
    For the fixed-geometry configuration model, these columns
    map instantaneous geometric tangent rates, not arbitrary
    finite Euler or rotation-vector coordinates. A finite
    coordinate chart must apply its differential mapping at
    the configuration being differentiated before using these
    Jacobians as coordinate derivatives.
    Columns are not independent actuation permissions.
    """
    if not isinstance(snapshot, BodyPoseSnapshot):
        raise TypeError("Expected BodyPoseSnapshot")

    world = snapshot.bone_world_matrices
    rest = snapshot.bone_rest_parent_matrices
    parents = snapshot.bone_parent_names

    if world is None or rest is None or parents is None:
        raise ValueError("Joint-space snapshot required")

    names = tuple(BONE_HIERARCHY)

    if (
        set(world) != set(names)
        or set(rest) != set(names)
        or parents != BONE_HIERARCHY
    ):
        raise ValueError("Incomplete or inconsistent joint geometry")

    dist = mass_distribution or DEMPSTER_WINTER_15_SEGMENT_MODEL
    dist.validate()

    if not math.isfinite(dist.total_mass_kg):
        raise ValueError("Non-finite body mass")

    if not all(
        math.isfinite(s.mass_ratio) and s.mass_ratio > 0
        for s in dist.segments
    ):
        raise ValueError("Invalid segment mass ratio")

    if not math.isclose(
        math.fsum(s.mass_ratio for s in dist.segments),
        1.0, rel_tol=0.0, abs_tol=1e-9,
    ):
        raise ValueError("Jacobian requires normalized mass ratios")

    segment_ids = {s.segment_id for s in dist.segments}

    if set(snapshot.segment_positions) != segment_ids:
        raise ValueError("Segment position identity mismatch")

    if not all(s.bone_name in world for s in dist.segments):
        raise ValueError("Unknown segment bone")

    if not all(
        len(snapshot.segment_positions[sid]) == 3
        and all(
            math.isfinite(v)
            for v in snapshot.segment_positions[sid]
        )
        for sid in segment_ids
    ):
        raise ValueError("Invalid segment position")

    if (
        len(snapshot.root_position) != 3
        or not all(math.isfinite(v) for v in snapshot.root_position)
        or len(snapshot.com_world) != 3
        or not all(math.isfinite(v) for v in snapshot.com_world)
    ):
        raise ValueError("Invalid Root or CoM position")

    for mapping in (world, rest):
        for rows in mapping.values():
            if (
                len(rows) != 4
                or any(len(row) != 4 for row in rows)
                or not all(
                    math.isfinite(v)
                    for row in rows for v in row
                )
            ):
                raise ValueError("Invalid joint transform")
            # [INTRODUCED 2026-11-29T15:47:47+08:00]
            # TASK: 7D-2 FIX-1 BUG-01
            # FUNCTION: compute_body_geometric_jacobians
            # PURPOSE: Reject non-rigid snapshot transforms.
            # REASON: Geometric rotation axes require SO(3).
            if (
                any(
                    abs(a - b) > 1e-6
                    for a, b in zip(
                        rows[3], (0.0, 0.0, 0.0, 1.0)
                    )
                )
                or any(
                    abs(
                        math.fsum(
                            rows[k][i] * rows[k][j]
                            for k in range(3)
                        ) - float(i == j)
                    ) > 1e-5
                    for i in range(3)
                    for j in range(3)
                )
                or abs(
                    Matrix(rows).to_3x3().determinant() - 1.0
                ) > 1e-5
            ):
                raise ValueError("Non-rigid joint transform")

    expected_com = tuple(
        math.fsum(
            s.mass_ratio * snapshot.segment_positions[s.segment_id][i]
            for s in dist.segments
        )
        for i in range(3)
    )

    if math.dist(expected_com, snapshot.com_world) > 1e-5:
        raise ValueError("Inconsistent segment and whole-body CoM")

    axes = (
        (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0),
    )
    axis_names = ("X", "Y", "Z")
    zero = (0.0, 0.0, 0.0)

    columns = []
    geometry = []

    for index, axis in enumerate(axes):
        columns.append(
            ("ROOT_TRANSLATION", "CharacterRoot", axis_names[index])
        )
        geometry.append((None, axis, None))

    for index, axis in enumerate(axes):
        columns.append(
            ("ROOT_ROTATION", "CharacterRoot", axis_names[index])
        )
        geometry.append((None, axis, snapshot.root_position))

    parent_matrix = Matrix(world[parents["pelvis"]])
    pelvis_rest = Matrix(rest["pelvis"])
    pelvis_translation = (parent_matrix @ pelvis_rest).to_3x3()

    for index in range(3):
        columns.append(
            ("PELVIS_TRANSLATION", "pelvis", axis_names[index])
        )
        geometry.append(
            ("pelvis", tuple(pelvis_translation.col[index]), None)
        )

    for name in names:
        if name == "root":
            continue

        matrix = world[name]
        origin = tuple(matrix[i][3] for i in range(3))

        for index in range(3):
            axis = tuple(matrix[i][index] for i in range(3))
            columns.append(
                ("JOINT_ROTATION", name, axis_names[index])
            )
            geometry.append((name, axis, origin))

    use_fixed_topology = (
        human_model is not None
        and parents == human_model.bone_parent_names
        and (
            dist is human_model.mass_distribution
            or {s.segment_id: s.bone_name for s in dist.segments}
            == {s.segment_id: s.bone_name for s in human_model.mass_distribution.segments}
        )
    )
    segment_jv = {}
    segment_jw = {}

    for segment in dist.segments:
        sid = segment.segment_id
        position = snapshot.segment_positions[sid]

        if use_fixed_topology:
            ancestors = human_model.segment_bone_ancestors[sid]
        else:
            ancestors = set()
            name = segment.bone_name
            while name is not None:
                ancestors.add(name)
                name = parents[name]

        linear = []
        angular = []

        for column, (bone, axis, origin) in zip(columns, geometry):
            affected_segments = (
                human_model.configuration_coordinate_segment_ids.get(column)
                if use_fixed_topology else None
            )
            affected = (
                sid in affected_segments if affected_segments is not None
                else bone is None or bone in ancestors
            )
            if not affected:
                linear.append(zero)
                angular.append(zero)
                continue

            if origin is None:
                linear.append(axis)
                angular.append(zero)
                continue

            offset = Vector(position) - Vector(origin)
            linear.append(tuple(Vector(axis).cross(offset)))
            angular.append(axis)

        segment_jv[sid] = tuple(linear)
        segment_jw[sid] = tuple(angular)

    com_jacobian = tuple(
        tuple(
            math.fsum(
                s.mass_ratio * segment_jv[s.segment_id][j][i]
                for s in dist.segments
            )
            for i in range(3)
        )
        for j in range(len(columns))
    )

    if not all(
        math.isfinite(v)
        for jacobian in (
            *segment_jv.values(),
            *segment_jw.values(),
            com_jacobian,
        )
        for column in jacobian
        for v in column
    ):
        raise ValueError("Non-finite geometric Jacobian")

    return (
        tuple(columns),
        segment_jv,
        segment_jw,
        com_jacobian,
    )
