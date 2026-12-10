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

"""Extensible Procedural Motion System Foundation (Task 6A).

Establishes the minimal, modular architecture required to chain and compose procedural
3D character motions without hardcoding global frame numbers or duplicating biomechanics:

1. Coordinate Space Conventions (`WORLD_FORWARD_AXIS`, `world_to_root_local_vector`, `root_local_to_world_vector`):
   - **World Space**: Right-handed Blender world coordinates (`+X` Right, `+Y` Forward at 0° yaw, `+Z` Up, `Z = 0.0 m` ground plane).
   - **CharacterRoot Local Space**: Origin at `CharacterRoot.location` (between the ankles at `Z = 0.0 m` on flat ground). At `orientation_deg = (0, 0, 0)`, local `+X` is Right, local `+Y` is Forward, and local `+Z` is Up.
   - **Armature Bone Local Space**: Vertical rest-pose bones (`pelvis`, `spine`, `neck`, `head`) have bone `+Y` aligned with World `+Z` (Up), bone `+X` aligned with World `+X` (Right), and bone `+Z` aligned with World `-Y` (Backward).

2. Unified State Representation (`MotionMode`, `ContactPointState`, `MotionState`):
   - Captures position, orientation, velocity vector, acceleration vector, motion mode, gait phase,
     and multi-limb contact states (`foot_L`, `foot_R`, and extensible to `hand_L`, `hand_R`).

3. Explicit Responsibility Boundaries:
   - `EnvironmentQuery`: Ground height, surface normal, and future obstacle geometry queries.
   - `ContactConstraintAdapter`: Reads existing foot support for `MotionState.contacts`.
   - `BlenderPoseApplicator`: Retains armature, Root, and configuration references for the runtime context.
   - `MotionAction`: Composable action interface (`initial_state -> trajectory + final_state`) independent of hardcoded start frames.
   - `MotionPlanner`: Sequences and executes one or more `MotionAction` instances, threading `MotionState` across action boundaries.
   - `StartStopWalkAction`: Thin adapter wrapping the verified Task 5C start-accelerate-walk-decelerate-stop generator (`src/motion/start_stop_walk.py`).
"""

from src.animation.sequence import (
    set_playback_end,
    set_playback_fps,
    set_playback_start,
)

from abc import ABC, abstractmethod
from dataclasses import dataclass, field, replace
from enum import Enum
from functools import partial
import inspect
import math
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import bpy
from mathutils import Euler, Quaternion, Vector

from src.character.builder import character_start_location
from src.config import PipelineConfig
from src.motion.forward_walk import compute_forward_swing_point
from src.motion.start_stop_walk import (
    _evaluate_gait_phase_and_envelopes,
    _smooth_bell01,
    build_step_schedule,
    evaluate_root_kinematics,
)
from src.motion.upper_limb_trajectory import (
    UpperLimbSegment,
    evaluate_upper_limb_sequence_at_time,
    validate_upper_limb_segment_sequence,
)
from src.rig.foot_contact import get_foot_support_state
from src.rig.ik import (
    ANKLE_REST_Z,
    HIP_X_OFFSET,
    _resolve_armature,
)
from src.rig.pose import _resolve_rig_root

# ============================================================================
# 1. Coordinate Conventions & Spatial Helpers
# ============================================================================

WORLD_RIGHT_AXIS: Tuple[float, float, float] = (1.0, 0.0, 0.0)
WORLD_FORWARD_AXIS: Tuple[float, float, float] = (0.0, 1.0, 0.0)
WORLD_UP_AXIS: Tuple[float, float, float] = (0.0, 0.0, 1.0)


def forward_unit_vector_from_yaw(yaw_deg: float) -> Tuple[float, float, float]:
    """Return the World-space horizontal forward unit vector for a given `CharacterRoot` Z-yaw (deg).

    At `yaw_deg = 0.0`, character faces World `+Y` `(0.0, 1.0, 0.0)`.
    Positive yaw rotates counter-clockwise around World `+Z`.
    """
    rad = math.radians(yaw_deg)
    return (-math.sin(rad), math.cos(rad), 0.0)


def right_unit_vector_from_yaw(yaw_deg: float) -> Tuple[float, float, float]:
    """Return the World-space horizontal right unit vector (`+X` at `yaw_deg = 0.0`)."""
    rad = math.radians(yaw_deg)
    return (math.cos(rad), math.sin(rad), 0.0)


def world_to_root_local_vector(
    vec_world: Tuple[float, float, float],
    yaw_deg: float,
) -> Tuple[float, float, float]:
    """Convert a 3D vector (e.g., velocity or acceleration) from World Space to CharacterRoot Local Space."""
    rx, ry, _ = right_unit_vector_from_yaw(yaw_deg)
    fx, fy, _ = forward_unit_vector_from_yaw(yaw_deg)
    wx, wy, wz = vec_world
    local_x = wx * rx + wy * ry
    local_y = wx * fx + wy * fy
    local_z = wz
    return (local_x, local_y, local_z)


def root_local_to_world_vector(
    vec_local: Tuple[float, float, float],
    yaw_deg: float,
) -> Tuple[float, float, float]:
    """Convert a 3D vector from CharacterRoot Local Space (`+X` Right, `+Y` Forward, `+Z` Up) to World Space."""
    rx, ry, _ = right_unit_vector_from_yaw(yaw_deg)
    fx, fy, _ = forward_unit_vector_from_yaw(yaw_deg)
    lx, ly, lz = vec_local
    world_x = lx * rx + ly * fx
    world_y = lx * ry + ly * fy
    world_z = lz
    return (world_x, world_y, world_z)


# [INTRODUCED 2026-11-28T21:33:34+08:00]
# TASK: 7C-4
# FUNCTION: validate_root_orientation_quat_world()
# PURPOSE: Validate and normalize (w, x, y, z) for active Body-to-World rotation.
# REASON: Share full Root orientation admission without Euler projection.
def validate_root_orientation_quat_world(
    value: Sequence[float],
) -> Tuple[float, float, float, float]:
    from numbers import Real

    if isinstance(value, (str, bytes, bytearray, Mapping)):
        raise TypeError("Root orientation must be a four-component numeric sequence")
    try:
        if len(value) != 4:
            raise ValueError("Root orientation must contain four components")
        w, x, y, z = (value[index] for index in range(4))
    except (TypeError, IndexError, KeyError) as exc:
        raise TypeError("Root orientation must be a four-component numeric sequence") from exc
    components = (w, x, y, z)
    if any(isinstance(component, bool) or not isinstance(component, Real) for component in components):
        raise TypeError("Root orientation components must be real numbers")
    try:
        w, x, y, z = (float(component) for component in components)
    except OverflowError as exc:
        raise ValueError("Root orientation components must be finite") from exc
    norm = math.hypot(w, x, y, z)
    if not math.isfinite(norm) or abs(norm - 1.0) > 1e-6:
        raise ValueError("Root orientation must be finite and of unit length within 1e-6")
    return (w / norm, x / norm, y / norm, z / norm)


# ============================================================================
# 2. Unified MotionState & Contact Representation
# ============================================================================

class MotionMode(str, Enum):
    """Canonical locomotion and parkour/stunt motion modes.

    Currently active in Task 5A-6A:
      `IDLE`, `START`, `ACCELERATE`, `WALK`, `DECELERATE`, `STOP`.
    Reserved for Task 6B+ expansion:
      `TURN`, `RUN`, `SPRINT`, `JUMP`, `AIRBORNE`, `ROLL`, `SLIDE`,
      `VAULT`, `CLIMB`, `WALL_RUN`, `SLOPE_BOOST`.
    """

    IDLE = "idle"
    START = "start"
    ACCELERATE = "accelerate"
    WALK = "walk"
    DECELERATE = "decelerate"
    STOP = "stop"
    # Reserved modes for subsequent tasks (no action implementation in Task 6A)
    TURN = "turn"
    RUN = "run"
    SPRINT = "sprint"
    JUMP = "jump"
    AIRBORNE = "airborne"
    ROLL = "roll"
    SLIDE = "slide"
    VAULT = "vault"
    CLIMB = "climb"
    WALL_RUN = "wall_run"
    SLOPE_BOOST = "slope_boost"


STAGE_TO_MOTION_MODE: Dict[str, MotionMode] = {
    "stand_start": MotionMode.IDLE,
    "start": MotionMode.START,
    "accelerate": MotionMode.ACCELERATE,
    "steady_walk": MotionMode.WALK,
    "decelerate": MotionMode.DECELERATE,
    "stop_step": MotionMode.STOP,
    "stand_stop": MotionMode.IDLE,
}


@dataclass(frozen=True)
class ContactPointState:
    """State of a single limb contact point (foot_L, foot_R, or future hand_L, hand_R).

    All spatial coordinates (`contact_world_xyz`, `current_world_xyz`, `surface_normal`)
    are expressed in Blender World Space. The target, measurement and error
    are each absent when their corresponding data is unavailable.
    """

    limb: str  # e.g. "foot_L", "foot_R", "hand_L", "hand_R"
    phase: str  # "stance", "swing", "support", or "free"
    is_locked: bool
    contact_world_xyz: Optional[Tuple[float, float, float]]
    current_world_xyz: Optional[Tuple[float, float, float]]
    target_rotation_deg: Optional[Tuple[float, float, float]] = None
    drift_m: Optional[float] = None
    hip_to_target_dist: Optional[float] = None
    is_reachable: Optional[bool] = None
    strictly_in_reach: Optional[bool] = None
    surface_normal: Optional[Tuple[float, float, float]] = None
    lifecycle: Optional[str] = None
    geometric_compliance: Optional[bool] = None
    contact_type: Optional[str] = None
    ankle_target_world_xyz: Optional[Tuple[float, float, float]] = None
    actual_ankle_world_xyz: Optional[Tuple[float, float, float]] = None
    knee_pole_world_xyz: Optional[Tuple[float, float, float]] = None
    ik_error_m: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "limb": self.limb,
            "phase": self.phase,
            "is_locked": self.is_locked,
            "contact_world_xyz": self.contact_world_xyz,
            "current_world_xyz": self.current_world_xyz,
            "target_rotation_deg": self.target_rotation_deg,
            "drift_m": round(self.drift_m, 6) if self.drift_m is not None else None,
            "hip_to_target_dist": round(self.hip_to_target_dist, 6) if self.hip_to_target_dist is not None else None,
            "is_reachable": self.is_reachable,
            "strictly_in_reach": self.strictly_in_reach,
            "surface_normal": self.surface_normal,
            "lifecycle": self.lifecycle,
            "geometric_compliance": self.geometric_compliance,
            "contact_type": self.contact_type,
            "ankle_target_world_xyz": self.ankle_target_world_xyz,
            "actual_ankle_world_xyz": self.actual_ankle_world_xyz,
            "knee_pole_world_xyz": self.knee_pole_world_xyz,
            "ik_error_m": self.ik_error_m,
        }


@dataclass(frozen=True)
class MotionState:
    """Unified kinematic and contact state of the character at a discrete timeline frame.

    Coordinate Conventions:
    - `position`: `CharacterRoot` World-space position `(x, y, z)` in meters.
    - `orientation_deg`: `CharacterRoot` World-space Euler `(roll_x, pitch_y, yaw_z)` in degrees.
      At `(0, 0, 0)`, the character faces World `+Y`.
    - `velocity`: World-space velocity vector `(vx, vy, vz)` in `m/s`.
    - `acceleration`: World-space acceleration vector `(ax, ay, az)` in `m/s^2`.
    - `mode`: Active `MotionMode`.
    - `gait_phase`: Normalized cyclic gait phase `u` in `[0.0, 1.0)`.
    - `contacts`: Dictionary mapping limb keys (`"foot_L"`, `"foot_R"`, and optionally
      `"hand_L"`, `"hand_R"`) to `ContactPointState`.
    - `is_airborne`: True when no foot/hand contact is locked in support/stance.
    - `params`: Extensible dictionary for posture & step telemetry (`pelvis_dz`,
      `torso_lean_deg`, `gait_amp`, `step_k`, `stage`, etc.).
    """

    frame: int
    time_sec: float
    position: Tuple[float, float, float]
    orientation_deg: Tuple[float, float, float]
    velocity: Tuple[float, float, float]
    acceleration: Tuple[float, float, float]
    mode: MotionMode
    gait_phase: float
    contacts: Dict[str, ContactPointState] = field(default_factory=dict)
    is_airborne: bool = False
    params: Dict[str, Any] = field(default_factory=dict)
    root_orientation_quat_world: Optional[Tuple[float, float, float, float]] = None

    @property
    def yaw_deg(self) -> float:
        return self.orientation_deg[2]

    @property
    def speed_mps(self) -> float:
        vx, vy, vz = self.velocity
        return math.sqrt(vx * vx + vy * vy + vz * vz)

    @property
    def horizontal_speed_mps(self) -> float:
        vx, vy, _ = self.velocity
        return math.hypot(vx, vy)

    def forward_direction_world(self) -> Tuple[float, float, float]:
        # [INTRODUCED 2026-11-28T21:33:34+08:00]
        # TASK: 7C-4
        # FUNCTION: MotionState.forward_direction_world
        # PURPOSE: Map the vector using complete Root orientation when available.
        # REASON: Preserve the historical Yaw mapping for legacy states.
        if self.root_orientation_quat_world is not None:
            q = Quaternion(validate_root_orientation_quat_world(self.root_orientation_quat_world))
            vector = q @ Vector((0.0, 1.0, 0.0))
            return (vector.x, vector.y, vector.z)
        return forward_unit_vector_from_yaw(self.yaw_deg)

    def local_velocity(self) -> Tuple[float, float, float]:
        """Return velocity vector expressed in `CharacterRoot` Local Space (`+X` Right, `+Y` Forward, `+Z` Up)."""
        # [INTRODUCED 2026-11-28T21:33:34+08:00]
        # TASK: 7C-4
        # FUNCTION: MotionState.local_velocity
        # PURPOSE: Map the vector using complete Root orientation when available.
        # REASON: Preserve the historical Yaw mapping for legacy states.
        if self.root_orientation_quat_world is not None:
            q = Quaternion(validate_root_orientation_quat_world(self.root_orientation_quat_world))
            vector = q.conjugated() @ Vector(self.velocity)
            return (vector.x, vector.y, vector.z)
        return world_to_root_local_vector(self.velocity, self.yaw_deg)

    def local_acceleration(self) -> Tuple[float, float, float]:
        """Return acceleration vector expressed in `CharacterRoot` Local Space."""
        # [INTRODUCED 2026-11-28T21:33:34+08:00]
        # TASK: 7C-4
        # FUNCTION: MotionState.local_acceleration
        # PURPOSE: Map the vector using complete Root orientation when available.
        # REASON: Preserve the historical Yaw mapping for legacy states.
        if self.root_orientation_quat_world is not None:
            q = Quaternion(validate_root_orientation_quat_world(self.root_orientation_quat_world))
            vector = q.conjugated() @ Vector(self.acceleration)
            return (vector.x, vector.y, vector.z)
        return world_to_root_local_vector(self.acceleration, self.yaw_deg)

    def clone_with(self, **overrides: Any) -> "MotionState":
        return replace(self, **overrides)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "frame": self.frame,
            "time_sec": round(self.time_sec, 5),
            "position": tuple(round(v, 5) for v in self.position),
            "orientation_deg": tuple(round(v, 4) for v in self.orientation_deg),
            "root_orientation_quat_world": self.root_orientation_quat_world,
            "velocity": tuple(round(v, 5) for v in self.velocity),
            "acceleration": tuple(round(v, 5) for v in self.acceleration),
            "speed_mps": round(self.speed_mps, 5),
            "mode": self.mode.value,
            "gait_phase": round(self.gait_phase, 4),
            "is_airborne": self.is_airborne,
            "contacts": {k: v.to_dict() for k, v in self.contacts.items()},
            "params": dict(self.params),
        }


# ============================================================================
# 3. Environment Query, Contact Adapter & Blender Pose Applicator
# ============================================================================

from src.scene.environment_query import (
    EnvironmentQuery,
    DynamicsEnvironmentQuery,
    SurfaceQueryResult,
    SurfaceGeometryType,
)


class ContactConstraintAdapter:
    """Read existing foot support and convert it to the motion contact data contract."""

    def __init__(self, armature_obj: bpy.types.Object, environment: EnvironmentQuery) -> None:
        self.armature_obj = armature_obj
        self.environment = environment

    def evaluate_locked_foot(self, side: str) -> Tuple[Dict[str, Any], ContactPointState]:
        raw = get_foot_support_state(self.armature_obj, side)
        return raw, self._raw_to_contact_point(side, "stance", raw)

    def _raw_to_contact_point(
        self,
        side: str,
        phase: str,
        raw: Dict[str, Any],
    ) -> ContactPointState:
        contact_vec = raw["contact_world"]
        contact_xyz = tuple(float(value) for value in contact_vec) if contact_vec is not None else None
        normal = self.environment.surface_normal_at(*contact_xyz[:2]) if contact_xyz is not None else None
        return ContactPointState(
            limb=f"foot_{side}",
            phase=phase if raw["is_locked"] else "swing",
            is_locked=bool(raw["is_locked"]),
            contact_world_xyz=contact_xyz,
            current_world_xyz=tuple(raw["sole_world"]),
            target_rotation_deg=tuple(float(v) for v in raw["target_rotation_deg"]),
            drift_m=raw["contact_error_m"],
            hip_to_target_dist=float(raw["hip_to_target_dist"]),
            is_reachable=bool(raw["is_reachable"]),
            strictly_in_reach=bool(raw["strictly_in_reach"]),
            surface_normal=normal,
            lifecycle="established" if raw["is_locked"] else "released",
            ankle_target_world_xyz=tuple(raw["ankle_target_world"]),
            actual_ankle_world_xyz=tuple(raw["actual_ankle_world"]),
            knee_pole_world_xyz=tuple(raw["pole_world"]),
            ik_error_m=raw["ankle_target_error"],
        )


class BlenderPoseApplicator:
    """Keep the rig and configuration references used by the motion runtime context."""

    def __init__(self, armature_obj: bpy.types.Object, root_obj: bpy.types.Object, config: PipelineConfig) -> None:
        self.armature_obj = armature_obj
        self.root_obj = root_obj
        self.config = config


_UNSET = object()


# [INTRODUCED 2026-11-27T13:57:00+08:00]
# TASK: TASK 10-d-5
# FUNCTION: _round_optional_vec
# PURPOSE: Format optional 3D coordinate/rotation tuples into rounded diagnostic lists without repeating rounding logic across planned and actual upper-limb feedback.
# REASON: Eliminate duplicated optional vector rounding in MotionRuntimeContext.compose_planned_pose() and build_upper_limb_feedback_metadata().
def _round_optional_vec(vec: Optional[Sequence[float]], digits: int) -> Optional[List[float]]:
    """Round each component of an optional vector to the requested precision."""
    if vec is None:
        return None
    return [round(float(v), digits) for v in vec]


# [INTRODUCED 2026-11-27T13:55:00+08:00]
# TASK: TASK 10-d-5
# FUNCTION: build_upper_limb_feedback_metadata
# PURPOSE: Extract unified, non-misleading upper-limb feedback distinguishing planned targets, optional historical arm-swing references, and actual WBC/Bridge execution feedback along BridgeExecutionResult -> MotionState -> ActionExecutionResult.
# REASON: Enforce TASK 10-d-5 Section 9 across all five MotionAction classes without duplicating feedback formatting or allowing historical arm_l_rx/arm_r_rx values to masquerade as active independent targets or actual bone poses.
def build_upper_limb_feedback_metadata(
    bridge_res: Any,
    compose_diag: Dict[str, Any],
    hist_arm_l_rx: Optional[float] = None,
    hist_arm_r_rx: Optional[float] = None,
) -> Dict[str, Any]:
    """Assemble planned/historical/actual upper-limb feedback metadata for one executed frame."""
    end_effectors = getattr(getattr(bridge_res, "wbc_result", None), "end_effectors", {}) or {}
    rom_violations = getattr(bridge_res, "rom_violations", {}) or {}
    tracking_errors = getattr(bridge_res, "tracking_errors", {}) or {}

    planned_upper: Dict[str, Any] = {}
    actual_upper: Dict[str, Any] = {}
    for side in ("L", "R"):
        sdiag = compose_diag[side]
        planned_upper[side] = {
            "source": sdiag["source"],
            "is_independent": bool(sdiag["is_independent"]),
            "mode": sdiag["mode"],
            "segment_index": sdiag["segment_index"],
            "time_base": sdiag["time_base"],
            "time_sec": round(float(sdiag["time_sec"]), 6) if sdiag["time_sec"] is not None else None,
            "target": sdiag["planned_target"],
        }

        eff_hand = end_effectors.get(f"hand_{side}")
        side_rom_viols = {
            k: v for k, v in rom_violations.items() if str(k).endswith(f".{side}")
        }
        actual_upper[side] = {
            "enabled": bool(eff_hand and eff_hand.enabled),
            "weight": float(eff_hand.weight) if eff_hand is not None else 0.0,
            "wrist_world_xyz": _round_optional_vec(eff_hand.actual_world_xyz, 5) if eff_hand is not None else None,
            "requested_world_xyz": (
                _round_optional_vec(eff_hand.requested_world_xyz, 5)
                if (eff_hand is not None and eff_hand.enabled)
                else None
            ),
            "hand_rotation_deg": (
                _round_optional_vec(eff_hand.actual_rotation_deg, 4)
                if (eff_hand is not None and eff_hand.actual_rotation_deg is not None)
                else None
            ),
            "position_error_m": (
                round(float(eff_hand.position_error_m), 6)
                if (eff_hand is not None and eff_hand.enabled)
                else None
            ),
            "orientation_error_deg": (
                round(float(eff_hand.orientation_error_deg), 4)
                if (eff_hand is not None and eff_hand.enabled and eff_hand.orientation_error_deg is not None)
                else None
            ),
            "is_reachable": (
                bool(eff_hand.is_reachable)
                if (eff_hand is not None and eff_hand.enabled)
                else None
            ),
            "strictly_in_reach": (
                bool(eff_hand.strictly_in_reach)
                if (eff_hand is not None and eff_hand.enabled)
                else None
            ),
            "tracking_error_m": (
                round(float(tracking_errors[f"hand_{side}"]), 6)
                if f"hand_{side}" in tracking_errors
                else None
            ),
            "rom_violations": side_rom_viols,
        }

    hist_ref = {
        "L": round(float(hist_arm_l_rx), 2) if hist_arm_l_rx is not None else None,
        "R": round(float(hist_arm_r_rx), 2) if hist_arm_r_rx is not None else None,
    }
    return {
        "planned_upper_limb": planned_upper,
        "historical_arm_swing_ref_deg": hist_ref,
        "actual_upper_limb": actual_upper,
        "arm_l_rx_effective": (
            hist_ref["L"] if (hist_ref["L"] is not None and not compose_diag["L"]["is_independent"]) else None
        ),
        "arm_r_rx_effective": (
            hist_ref["R"] if (hist_ref["R"] is not None and not compose_diag["R"]["is_independent"]) else None
        ),
        "upper_limb_source_L": compose_diag["L"]["source"],
        "upper_limb_source_R": compose_diag["R"]["source"],
    }


# [INTRODUCED 2026-11-27T21:05:10+08:00]
# FUNCTION: KinematicBridgeExecutor.execute_frame.timing_admission_validation
# PURPOSE: Reject invalid frame/time ordering before WBC and enforce a single unified finite and > 1e-9s validity gate on the final resolved effective_dt across all timestep sources.
# REASON: TASK 12-B BUG-04
# [INTRODUCED 2026-12-03T22:17:46+08:00] TASK: Bridge拆分 / 1
# SOURCE: KinematicBridgeExecutor.execute_frame
# FUNCTION: resolve_frame_timing
# PURPOSE: Resolve and validate logical frame timing using the existing timestep priority.
# REASON: Keep timing resolution with the framework time interfaces.
def resolve_frame_timing(
    frame: int,
    time_sec: float,
    dt: Optional[float],
    planned_dt: Optional[float],
    last_frame: Optional[int],
    last_time_sec: Optional[float],
    default_fps: float,
) -> Tuple[float, float]:
    if isinstance(frame, bool) or not isinstance(frame, int):
        raise ValueError(f"Frame number must be an integer, got {frame!r}")
    if isinstance(time_sec, bool) or not isinstance(time_sec, (int, float)) or not math.isfinite(float(time_sec)):
        raise ValueError(f"Planned time_seconds={time_sec!r} must be a finite number")
    time_sec_f = float(time_sec)

    if last_frame is not None and frame <= last_frame:
        raise ValueError(
            f"Non-increasing frame number detected: current frame={frame} "
            f"<= previous committed frame={last_frame}"
        )
    if last_time_sec is not None and (time_sec_f <= last_time_sec or (time_sec_f - last_time_sec) <= 1e-9):
        raise ValueError(
            f"Non-increasing time step detected: current time_seconds={time_sec_f} "
            f"<= previous committed time_seconds={last_time_sec}"
        )

    if dt is not None:
        dt_source = "explicit dt"
        raw_dt = dt
    elif planned_dt is not None:
        dt_source = "planned.dt"
        raw_dt = planned_dt
    elif last_time_sec is not None:
        dt_source = "timestamp delta"
        raw_dt = time_sec_f - last_time_sec
    else:
        dt_source = f"default_fps={default_fps!r}"
        if isinstance(default_fps, bool) or not isinstance(default_fps, (int, float)):
            raise ValueError(f"Bridge default_fps={default_fps!r} must be numeric")
        fps_val = float(default_fps)
        raw_dt = (1.0 / fps_val) if fps_val != 0.0 else 0.0

    if isinstance(raw_dt, bool) or not isinstance(raw_dt, (int, float)):
        raise ValueError(f"Resolved timestep from {dt_source} must be numeric, got {raw_dt!r}")
    effective_dt = float(raw_dt)
    if not math.isfinite(effective_dt) or effective_dt <= 1e-9:
        raise ValueError(
            f"Resolved effective_dt={effective_dt!r} (from {dt_source}) must be finite and strictly greater than 1e-9s"
        )
    return time_sec_f, effective_dt


# [INTRODUCED 2026-12-03T18:46:03+08:00] TASK: 全身统一架构收敛 / 6-2
# _set_runtime_scene_time evaluates the requested scene time and makes repeated restores a no-op.
def _set_runtime_scene_time(scene: bpy.types.Scene, frame: int, subframe: float) -> None:
    if scene.frame_current == frame and scene.frame_subframe == subframe:
        return
    scene.frame_set(frame, subframe=subframe)


# [INTRODUCED 2026-12-03T20:32:01+08:00] TASK: 全身统一架构收敛 / 6-3
# _verify_runtime_scene_time verifies the original frame and subframe without evaluating the scene again.
def _verify_runtime_scene_time(scene: bpy.types.Scene, frame: int, subframe: float) -> None:
    if scene.frame_current != frame or scene.frame_subframe != subframe:
        raise ValueError(
            f"Scene time restoration unverified: expected frame {frame} at subframe {subframe}, "
            f"got frame {scene.frame_current} at subframe {scene.frame_subframe}"
        )


# [INTRODUCED 2026-12-03T18:46:03+08:00] TASK: 全身统一架构收敛 / 6-2
# _prepare_scene_time_transition binds the target and original scene times
# so the existing execution lifecycle can apply either without managing scene time.
# [UPDATED 2026-12-03T20:32:01+08:00] TASK: 全身统一架构收敛 / 6-3
# _prepare_scene_time_transition binds read-only verification to the same original scene time as restore.
def _prepare_scene_time_transition(
    scene: bpy.types.Scene,
    target_frame: int,
    *,
    expected_source_frame: Optional[int] = None,
) -> Tuple[Callable[[], None], Callable[[], None], Callable[[], None]]:
    frame = scene.frame_current
    subframe = scene.frame_subframe
    # [UPDATED 2026-12-03T19:37:06+08:00] TASK: 全身统一架构收敛 / 6-2
    # _prepare_scene_time_transition checks the committed scene time before a continuous-frame observation.
    if expected_source_frame is not None and (frame != expected_source_frame or subframe != 0.0):
        raise ValueError(
            f"Scene time identity mismatch: expected frame {expected_source_frame} at subframe 0.0, "
            f"got frame {frame} at subframe {subframe}"
        )
    advance_scene_time = partial(_set_runtime_scene_time, scene, target_frame, 0.0)
    restore_scene_time = partial(_set_runtime_scene_time, scene, frame, subframe)
    verify_scene_time = partial(_verify_runtime_scene_time, scene, frame, subframe)
    return advance_scene_time, restore_scene_time, verify_scene_time


@dataclass
class MotionRuntimeContext:
    """Execution context supplied by `MotionPlanner` to each `MotionAction`.

    Pure-data planning may omit the executor. Actual action execution uses the
    upstream `bridge_executor`. This context never creates or replaces it.
    """

    config: PipelineConfig
    armature_obj: bpy.types.Object
    root_obj: bpy.types.Object
    scene: bpy.types.Scene
    environment: EnvironmentQuery
    contact_adapter: ContactConstraintAdapter
    pose_applicator: BlenderPoseApplicator
    bridge_executor: Optional[Any] = None
    upper_limb_L: Optional[Tuple[UpperLimbSegment, ...]] = None
    upper_limb_R: Optional[Tuple[UpperLimbSegment, ...]] = None
    sequence_start_frame: Optional[int] = None
    sequence_duration_sec: Optional[float] = None
    # [INTRODUCED 2026-11-28T22:19:49+08:00]
    # TASK: 7C-4 FIX-1 / BUG-01
    # FUNCTION: BUG-01 MotionRuntimeContext.initial_root_orientation_quat_world
    # PURPOSE: Carry admitted sequence initialization into the existing goal composer.
    # REASON: Keep the initial Root pose available before ROOT_LOCAL trajectory mapping.
    initial_root_orientation_quat_world: Optional[Tuple[float, float, float, float]] = None

    # [INTRODUCED 2026-11-27T13:55:00+08:00]
    # [UPDATED 2026-11-27T14:26:00+08:00] TASK 10-d-5 (BUG-01; revert unsafe validate_segments bypass)
    # FUNCTION: MotionRuntimeContext.compose_planned_pose
    # PURPOSE: Pure-data combination interface merging a MotionAction's full KinematicPlannedPose with optional central or legal action-local upper-limb tracks while preserving all non-overridden targets and rejecting same-side control conflicts.
    # REASON: Enforce central sequence upper-bound gating and unconditional full sequence validation before target evaluation / Bridge / WBC.
    def compose_planned_pose(
        self,
        planned_pose: Any,
        action_upper_limb_L: Optional[Tuple[UpperLimbSegment, ...]] = None,
        action_upper_limb_R: Optional[Tuple[UpperLimbSegment, ...]] = None,
        action_time_sec: Optional[float] = None,
    ) -> Tuple[Any, Dict[str, Any]]:
        """Compose a KinematicPlannedPose with independent left/right upper-limb targets cleanly."""
        from src.motion.kinematic_bridge import KinematicPlannedPose

        if not isinstance(planned_pose, KinematicPlannedPose):
            raise TypeError(
                f"planned_pose must be KinematicPlannedPose, got {type(planned_pose).__name__}"
            )
        if (
            isinstance(self.config.fps, bool)
            or not isinstance(self.config.fps, (int, float))
            or not math.isfinite(float(self.config.fps))
            or float(self.config.fps) <= 0.0
        ):
            raise ValueError(
                f"MotionRuntimeContext.config.fps must be finite and positive, got {self.config.fps!r}"
            )
        fps = float(self.config.fps)

        # [INTRODUCED 2026-11-28T22:19:49+08:00]
        # TASK: 7C-4 FIX-1 / BUG-01
        # FUNCTION: BUG-01 MotionRuntimeContext.compose_planned_pose.root_orientation
        # PURPOSE: Give the explicit plan precedence and attach the admitted initial orientation only to the sequence's first plan.
        # REASON: Keep initial ROOT_LOCAL wrist and pole conversion aligned and continued legacy plans encoded consistently.
        if planned_pose.root_orientation_quat_world is None and self.initial_root_orientation_quat_world is not None:
            if planned_pose.frame == self.sequence_start_frame:
                planned_pose = replace(planned_pose, root_orientation_quat_world=self.initial_root_orientation_quat_world)
            elif getattr(self.bridge_executor, "dynamics_config", None) is None:
                yaw = planned_pose.root_yaw_deg
                if isinstance(yaw, bool) or not isinstance(yaw, (int, float)) or not math.isfinite(yaw):
                    raise ValueError("Quaternion sequence requires a finite planned Root Yaw")
                half_yaw = math.radians(yaw) * 0.5
                planned_pose = replace(
                    planned_pose,
                    root_orientation_quat_world=(math.cos(half_yaw), 0.0, 0.0, math.sin(half_yaw)),
                )

        uses_central = (self.upper_limb_L is not None) or (self.upper_limb_R is not None)
        sequence_time_sec: Optional[float] = None
        validated_seq_dur: Optional[float] = None
        if uses_central:
            if (
                isinstance(self.sequence_start_frame, bool)
                or not isinstance(self.sequence_start_frame, int)
                or self.sequence_start_frame < 1
            ):
                raise ValueError(
                    "Central upper-limb trajectory requires valid integer sequence_start_frame >= 1 "
                    f"in MotionRuntimeContext, got {self.sequence_start_frame!r}"
                )
            if self.sequence_duration_sec is None:
                raise ValueError(
                    "Central upper-limb trajectory requires explicit finite sequence_duration_sec "
                    "in MotionRuntimeContext"
                )
            if isinstance(self.sequence_duration_sec, bool) or not isinstance(self.sequence_duration_sec, (int, float)):
                raise TypeError(
                    f"sequence_duration_sec must be int or float, got {type(self.sequence_duration_sec).__name__}"
                )
            validated_seq_dur = float(self.sequence_duration_sec)
            if not math.isfinite(validated_seq_dur) or validated_seq_dur < 0.0:
                raise ValueError(
                    f"sequence_duration_sec must be finite and non-negative, got {self.sequence_duration_sec!r}"
                )
            raw_seq_intervals = validated_seq_dur * fps
            if not math.isfinite(raw_seq_intervals) or abs(raw_seq_intervals - round(raw_seq_intervals)) > 1e-6:
                raise ValueError(
                    f"sequence_duration_sec={validated_seq_dur!r} does not align with integer frame "
                    f"boundaries at fps={fps!r}"
                )

            if isinstance(planned_pose.frame, bool) or not isinstance(planned_pose.frame, int):
                raise TypeError(f"planned_pose.frame must be int, got {type(planned_pose.frame).__name__}")
            if planned_pose.frame < self.sequence_start_frame:
                raise ValueError(
                    f"planned_pose.frame ({planned_pose.frame}) precedes sequence_start_frame ({self.sequence_start_frame})"
                )
            # [UPDATED 2026-12-10T15:27:16+08:00]
            # TASK: FB-F02-1
            # FUNCTION: MotionRuntimeContext.compose_planned_pose
            # PURPOSE: Pass elapsed sequence time to the existing endpoint-hold evaluator.
            # REASON: The reference horizon bounds the trajectory input, not actual execution.
            sequence_time_sec = (planned_pose.frame - self.sequence_start_frame) / fps

        # Disallow simultaneous central + action-local control on the same side
        for side, c_segs, l_segs in (
            ("L", self.upper_limb_L, action_upper_limb_L),
            ("R", self.upper_limb_R, action_upper_limb_R),
        ):
            if c_segs is not None and l_segs is not None:
                raise ValueError(
                    f"Upper-limb control ownership conflict on side '{side}': "
                    f"central MotionPlanner upper_limb_{side} and action-local upper_limb_{side} cannot both be active."
                )

        central_L = validate_upper_limb_segment_sequence(
            self.upper_limb_L, "L", max_time_sec=validated_seq_dur, parameter_name="central_upper_limb_L"
        )
        central_R = validate_upper_limb_segment_sequence(
            self.upper_limb_R, "R", max_time_sec=validated_seq_dur, parameter_name="central_upper_limb_R"
        )
        local_L = validate_upper_limb_segment_sequence(
            action_upper_limb_L, "L", parameter_name="action_upper_limb_L"
        )
        local_R = validate_upper_limb_segment_sequence(
            action_upper_limb_R, "R", parameter_name="action_upper_limb_R"
        )

        uses_local = (local_L is not None) or (local_R is not None)

        validated_action_time_sec: Optional[float] = None
        if uses_local:
            if isinstance(action_time_sec, bool) or not isinstance(action_time_sec, (int, float)):
                raise TypeError(
                    f"action_time_sec must be finite non-negative float when action-local upper limb is used, got {type(action_time_sec).__name__}"
                )
            validated_action_time_sec = float(action_time_sec)
            if not math.isfinite(validated_action_time_sec) or validated_action_time_sec < 0.0:
                raise ValueError(
                    f"action_time_sec must be finite and non-negative, got {action_time_sec!r}"
                )
        elif action_time_sec is not None:
            if isinstance(action_time_sec, bool) or not isinstance(action_time_sec, (int, float)):
                raise TypeError(f"action_time_sec must be int or float, got {type(action_time_sec).__name__}")
            val_t = float(action_time_sec)
            if not math.isfinite(val_t) or val_t < 0.0:
                raise ValueError(f"action_time_sec must be finite and non-negative, got {action_time_sec!r}")
            validated_action_time_sec = val_t

        fk_rotations: Dict[str, Tuple[float, float, float]] = {
            str(k): tuple(float(c) for c in v)
            for k, v in planned_pose.fk_joint_rotations_deg.items()
        }

        composed_hands: Dict[str, Optional[Any]] = {}
        side_diag: Dict[str, Dict[str, Any]] = {}

        for side, c_segs, l_segs, orig_hand in (
            ("L", central_L, local_L, planned_pose.hand_L),
            ("R", central_R, local_R, planned_pose.hand_R),
        ):
            if c_segs is None and l_segs is None:
                cloned_hand = replace(orig_hand) if orig_hand is not None else None
                composed_hands[side] = cloned_hand
                if cloned_hand is not None and cloned_hand.enabled and cloned_hand.weight > 0.0:
                    for bone_prefix in ("upper_arm", "forearm", "hand"):
                        fk_rotations.pop(f"{bone_prefix}.{side}", None)
                    diag_mode = "IK"
                    planned_target_info: Any = {
                        "mode": "IK",
                        "world_xyz": [round(float(v), 5) for v in cloned_hand.world_xyz],
                        "rotation_deg": _round_optional_vec(cloned_hand.rotation_deg, 4),
                        "pole_hint_world_xyz": _round_optional_vec(cloned_hand.pole_hint_world_xyz, 5),
                        "weight": cloned_hand.weight,
                        "clamp_reach": bool(cloned_hand.clamp_reach),
                    }
                else:
                    diag_mode = "HISTORICAL_FK"
                    planned_target_info = {
                        "mode": "HISTORICAL_FK",
                        "fk_joint_rotations_deg": {
                            b_key: [round(float(v), 4) for v in fk_rotations[b_key]]
                            for b_key in (f"upper_arm.{side}", f"forearm.{side}", f"hand.{side}")
                            if b_key in fk_rotations
                        },
                    }
                side_diag[side] = {
                    "source": "HISTORICAL_ACTION",
                    "is_independent": False,
                    "mode": diag_mode,
                    "segment_index": None,
                    "time_base": "ACTION",
                    "time_sec": validated_action_time_sec,
                    "planned_target": planned_target_info,
                }
                continue

            if c_segs is not None:
                active_segs = c_segs
                source_label = "CENTRAL"
                time_base = "SEQUENCE"
                assert sequence_time_sec is not None
                eval_time = sequence_time_sec
            else:
                assert l_segs is not None and validated_action_time_sec is not None
                active_segs = l_segs
                source_label = "ACTION_LOCAL"
                time_base = "ACTION"
                eval_time = validated_action_time_sec

            for bone_prefix in ("upper_arm", "forearm", "hand"):
                fk_rotations.pop(f"{bone_prefix}.{side}", None)

            seg_idx, selected_seg, hand_target, side_fk = evaluate_upper_limb_sequence_at_time(
                active_segs,
                side,
                eval_time,
                planned_pose.root_position,
                planned_pose.root_yaw_deg,
                root_orientation_quat_world=planned_pose.root_orientation_quat_world,
            )

            if selected_seg.mode == "FK":
                fk_rotations.update(side_fk)
                composed_hands[side] = None
                planned_target_info = {
                    "mode": "FK",
                    "fk_joint_rotations_deg": {
                        b_key: [round(float(v), 4) for v in fk_rotations[b_key]]
                        for b_key in (f"upper_arm.{side}", f"forearm.{side}", f"hand.{side}")
                        if b_key in fk_rotations
                    },
                }
            else:
                composed_hands[side] = hand_target
                assert hand_target is not None
                planned_target_info = {
                    "mode": "IK",
                    "world_xyz": [round(float(v), 5) for v in hand_target.world_xyz],
                    "rotation_deg": _round_optional_vec(hand_target.rotation_deg, 4),
                    "pole_hint_world_xyz": _round_optional_vec(hand_target.pole_hint_world_xyz, 5),
                    "weight": hand_target.weight,
                    "clamp_reach": bool(hand_target.clamp_reach),
                }

            side_diag[side] = {
                "source": source_label,
                "is_independent": True,
                "mode": selected_seg.mode,
                "segment_index": int(seg_idx),
                "time_base": time_base,
                "time_sec": float(eval_time),
                "planned_target": planned_target_info,
            }

        composed_pose = replace(
            planned_pose,
            hand_L=composed_hands["L"],
            hand_R=composed_hands["R"],
            fk_joint_rotations_deg=fk_rotations,
        )
        diagnostics: Dict[str, Any] = {
            "sequence_start_frame": self.sequence_start_frame,
            "sequence_time_sec": sequence_time_sec,
            "action_time_sec": validated_action_time_sec,
            "L": side_diag["L"],
            "R": side_diag["R"],
        }
        return composed_pose, diagnostics


# ============================================================================
# 4. Extensible MotionAction Interface & Action Execution Result
# ============================================================================

def is_fatal_constraint(constraint: Any) -> bool:
    """Determine whether an unmet constraint represents a fatal execution failure
    rather than a non-fatal diagnostic/telemetry warning.

    Priority rules:
    1. Fatal physical categories (e.g. REACHABILITY, ROM_VIOLATION, etc.) take strict
       precedence over optional warning flags (is_fatal=False / severity='warning').
    2. Explicit fatal escalations (is_fatal=True, severity in ('fatal', 'error', 'critical'))
       are always fatal.
    3. Recognized diagnostic categories (WARNING, TELEMETRY, etc.) and non-fatal severity
       flags (when not attached to a known fatal category) are non-fatal.
    4. Unknown categories and unrecognized objects must NOT be silently considered safe;
       they default to fatal (fail-safe).
    """
    if constraint is None:
        return False

    # Extract category
    category = getattr(constraint, "category", None)
    if category is None and isinstance(constraint, dict):
        category = constraint.get("category")
    cat_upper = str(category).upper() if category is not None else None

    # Extract explicit boolean fatal flag
    is_fatal_flag: Optional[bool] = None
    if hasattr(constraint, "is_fatal"):
        is_fatal_flag = bool(constraint.is_fatal)
    elif isinstance(constraint, dict):
        if "is_fatal" in constraint:
            is_fatal_flag = bool(constraint["is_fatal"])
        elif "fatal" in constraint:
            is_fatal_flag = bool(constraint["fatal"])

    # Extract explicit severity string
    severity = getattr(constraint, "severity", None)
    if severity is None and isinstance(constraint, dict):
        severity = constraint.get("severity")
    sev_lower = str(severity).lower() if severity is not None else None

    # Rule 1: Fatal physical categories take strict precedence over optional warning flags
    KNOWN_FATAL_CATEGORIES = {
        "REACHABILITY",
        "ROM_VIOLATION",
        "ROM_CONFLICT",
        "DISALLOWED_DOF",
        "COLLISION",
        "CONTACT_FAILURE",
        "CONTACT_GEOMETRY",
        "ORIENTATION_ERROR",
        "FATAL",
    }
    if cat_upper in KNOWN_FATAL_CATEGORIES:
        return True

    # Rule 2: Explicit fatal escalations on non-fatal or generic items
    if is_fatal_flag is True:
        return True
    if sev_lower in ("fatal", "error", "critical"):
        return True

    # Rule 3: Recognized non-fatal diagnostic categories
    KNOWN_NON_FATAL_CATEGORIES = {
        "WARNING",
        "WARN",
        "INFO",
        "DIAGNOSTIC",
        "TELEMETRY",
        "NON_FATAL",
    }
    if cat_upper in KNOWN_NON_FATAL_CATEGORIES:
        return False

    # Rule 4: Explicit non-fatal severity/flag when category is absent (pure diagnostic dict)
    if cat_upper is None:
        if is_fatal_flag is False:
            return False
        if sev_lower in ("warning", "warn", "info", "diagnostic", "telemetry"):
            return False

    # Rule 5: Physical / kinematic UnmetConstraint instance
    if hasattr(constraint, "category") and hasattr(constraint, "error_amount"):
        return True

    # Rule 6: Fail-safe: Unknown category or unclassified constraint must NOT be silently safe
    return True


@dataclass
class ActionExecutionResult:
    """Standardized output produced by executing a `MotionAction`."""

    action_name: str
    initial_state: MotionState
    final_state: MotionState
    states: List[MotionState]
    frame_records: List[dict]
    step_schedule: List[dict] = field(default_factory=list)
    unreachable_count: int = 0
    metrics: Dict[str, Any] = field(default_factory=dict)
    success: bool = True
    unmet_constraints: List[Any] = field(default_factory=list)
    failure_reason: Optional[str] = None
    failure_frame: Optional[int] = None

    # [INTRODUCED 2026-12-10T15:14:29+08:00]
    # TASK: FB-F01-1
    # FUNCTION: ActionExecutionResult failure feedback
    # PURPOSE: Preserve the reported failure level, reason and original exception.
    # REASON: Action planning needs explicit feedback without inferring it from solver errors.
    # None means structured feedback was not supplied. candidate_rejected is diagnostic.
    # intent_infeasible and action_infeasible terminate execution at distinct scopes.
    failure_scope: Optional[str] = None
    # A terminal execution exception, independent of any candidate diagnostic.
    original_exception: Optional[Exception] = None

    def __post_init__(self) -> None:
        """Enforce contract consistency: do not let default success=True mask explicit failures."""
        if self.unreachable_count > 0 and self.success:
            self.success = False
            if not self.failure_reason:
                self.failure_reason = f"Encountered {self.unreachable_count} unreachable IK target(s)"

        fatal_unmet = [c for c in self.unmet_constraints if is_fatal_constraint(c)]
        if fatal_unmet and self.success:
            self.success = False
            if not self.failure_reason:
                self.failure_reason = f"Encountered {len(fatal_unmet)} fatal unmet constraint(s)"

        # [UPDATED 2026-12-10T15:19:50+08:00]
        # TASK: FB-F01-2
        # FUNCTION: ActionExecutionResult.__post_init__
        # PURPOSE: Reject terminal or invalid feedback as unsuccessful.
        # REASON: A candidate diagnostic cannot override a terminal exception.
        if self.original_exception is not None or self.failure_scope not in (None, "candidate_rejected"):
            self.success = False


class MotionAction(ABC):
    """Abstract base interface for composable procedural motion actions.

    Contract:
    - Reads `initial_state` (including start frame, position, orientation, velocity, and contacts).
    - Generates keyframes and per-frame `MotionState` trajectories relative to `initial_state.frame`
      rather than assuming hardcoded frame 1.
    - Returns an `ActionExecutionResult` whose `final_state` identifies the last trajectory state.
    - For a subsequent action, `MotionPlanner` derives an entry scheduling input from that state
      with the next frame and time. This input does not constitute a newly measured or committed state.
    - Actions in one sequence reuse the supplied runtime context and executor history.
    - Generates movement intent within the selected action. Action selection belongs to MotionPlanner.
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique human-readable action identifier."""

    def can_start_from(self, state: MotionState) -> bool:
        """Return True if this action can validly transition from `state`."""
        _ = state
        return True

    @abstractmethod
    def estimate_duration_frames(
        self,
        initial_state: MotionState,
        config: PipelineConfig,
        environment: Optional[EnvironmentQuery] = None,
    ) -> int:
        """Return the expected number of frames produced by this action."""

    @abstractmethod
    def execute(
        self,
        initial_state: MotionState,
        context: MotionRuntimeContext,
    ) -> ActionExecutionResult:
        """Execute the action from `initial_state` and return `ActionExecutionResult`."""


# ============================================================================
# 5. Task 5C Thin Adapter: StartStopWalkAction
# ============================================================================

def evaluate_root_acceleration_mps2(tau: float, config: PipelineConfig) -> float:
    """Analytical derivative `dv/dt` (`m/s^2`) of `evaluate_root_kinematics` at frame offset `tau`."""
    fps = float(config.fps)
    v_max = float(config.start_stop_target_speed)

    t_s = float(config.start_stop_stand_start_frames)  # 12
    dur_a = float(config.start_stop_accel_frames)      # 54
    dur_w = float(config.start_stop_steady_frames)     # 72
    dur_d = float(config.start_stop_decel_frames)      # 54

    t_a = t_s + dur_a  # 66
    t_w = t_a + dur_w  # 138
    t_d = t_w + dur_d  # 192

    if tau < t_s or (t_a <= tau <= t_w) or tau > t_d:
        return 0.0
    if t_s <= tau <= t_a:
        dt = tau - t_s
        return 0.5 * v_max * (math.pi / (dur_a / fps)) * math.sin(math.pi * dt / dur_a)
    if t_w <= tau <= t_d:
        dt = tau - t_w
        return -0.5 * v_max * (math.pi / (dur_d / fps)) * math.sin(math.pi * dt / dur_d)
    return 0.0


class StartStopWalkAction(MotionAction):
    """Thin `MotionAction` adapter wrapping the validated Task 5C start-accelerate-walk-decelerate-stop
    algorithm (`src/motion/start_stop_walk.py`) without duplicating biomechanics or step math.
    """

    @property
    def name(self) -> str:
        return "start_stop_walk"

    def can_start_from(self, state: MotionState) -> bool:
        return state.mode in (MotionMode.IDLE, MotionMode.STOP, MotionMode.WALK) and not state.is_airborne

    def estimate_duration_frames(
        self,
        initial_state: MotionState,
        config: PipelineConfig,
        environment: Optional[EnvironmentQuery] = None,
    ) -> int:
        _ = (initial_state, environment)
        return config.start_stop_total_frames

    def execute(
        self,
        initial_state: MotionState,
        context: MotionRuntimeContext,
    ) -> ActionExecutionResult:
        if not self.can_start_from(initial_state):
            raise ValueError(
                f"StartStopWalkAction cannot start from mode={initial_state.mode}, "
                f"is_airborne={initial_state.is_airborne}"
            )

        config = context.config

        from src.motion.kinematic_bridge import (
            KinematicPlannedPose,
            PlannedFootTarget,
            PlannedHandTarget,
        )
        # [UPDATED 2026-12-02T21:29:52+08:00]
        # TASK: 全身统一架构收敛 / 4-1
        # FUNCTION: StartStopWalkAction.execute
        # PURPOSE: Use the executor supplied by the runtime context.
        # REASON: Keep executor creation with the planner.
        execute_frame = context.bridge_executor.execute_frame

        start_frame = initial_state.frame
        experimental_budget_frames = config.start_stop_total_frames
        fps = float(config.fps)

        start_x, start_y, start_z = initial_state.position
        yaw_deg = initial_state.yaw_deg
        fx, fy, _ = forward_unit_vector_from_yaw(yaw_deg)

        schedule = build_step_schedule(config, start_y)
        t_s = config.start_stop_stand_start_frames  # 12
        t_d = (
            config.start_stop_stand_start_frames
            + config.start_stop_accel_frames
            + config.start_stop_steady_frames
            + config.start_stop_decel_frames
        )  # 192
        stop_y = schedule[-1]["swing_y_end"]

        states: List[MotionState] = []
        frame_records: List[dict] = []
        unreachable_events: List[dict] = []

        # [UPDATED 2026-12-10T15:56:45+08:00]
        # TASK: FB-F03-4
        # FUNCTION: StartStopWalkAction.execute reference scheduling
        # PURPOSE: Keep the physical frame, requested reference and confirmed support sequence separate.
        # REASON: The authored frame count is a finite experiment budget, not a completion criterion.
        next_request_tau = 0
        last_valid_observation = None
        confirmed_step_idx = None
        double_support = {"foot_L", "foot_R"}
        for frame_offset in range(experimental_budget_frames):
            frame = start_frame + frame_offset
            tau = next_request_tau

            disp_y, speed_mps, stage = evaluate_root_kinematics(tau, config)
            accel_mps2 = evaluate_root_acceleration_mps2(tau, config)
            root_y = start_y + disp_y
            ground_z = context.environment.ground_height_at(start_x, root_y)
            root_world = (start_x, root_y, ground_z)

            u, gait_amp, crouch_env, trans_drop, trans_lean_deg, active_step = (
                _evaluate_gait_phase_and_envelopes(tau, config, schedule)
            )

            prep_shift_x = 0.0
            if 6 <= tau <= 18:
                prep_shift_x = -0.008 * _smooth_bell01((tau - 6) / 12.0)

            # Analytical Upper Body FK Posture
            theta = 2.0 * math.pi * u
            sin_t = math.sin(theta)
            cos_2t = math.cos(2.0 * theta)

            pelvis_dx = -config.walk_pelvis_sway_amp * sin_t * gait_amp + prep_shift_x
            pelvis_dz = (
                config.forward_walk_pelvis_crouch * crouch_env
                - config.walk_pelvis_bob_amp * cos_2t * gait_amp
                + trans_drop
            )
            pelvis_rx = (-1.5 * crouch_env) + (1.0 * cos_2t * gait_amp)
            pelvis_ry = config.walk_pelvis_yaw_deg * sin_t * gait_amp
            pelvis_rz = config.walk_pelvis_roll_deg * sin_t * gait_amp

            spine_rx = (
                -config.walk_torso_lean_deg * gait_amp
                - 0.8 * cos_2t * gait_amp
                - trans_lean_deg
            )
            spine_ry = -config.walk_torso_yaw_deg * sin_t * gait_amp
            spine_rz = -0.6 * pelvis_rz

            total_rx = pelvis_rx + spine_rx
            total_ry = pelvis_ry + spine_ry
            total_rz = pelvis_rz + spine_rz
            neck_rot = (-0.45 * total_rx, -0.45 * total_ry, -0.45 * total_rz)
            head_rot = (-0.45 * total_rx, -0.45 * total_ry, -0.45 * total_rz)

            arm_l_rx = config.walk_arm_swing_deg * sin_t * gait_amp
            arm_r_rx = -config.walk_arm_swing_deg * sin_t * gait_amp
            elbow_l_rx = (
                config.walk_elbow_base_deg * crouch_env
                + config.walk_elbow_swing_deg * max(0.0, sin_t) * gait_amp
            )
            elbow_r_rx = (
                config.walk_elbow_base_deg * crouch_env
                + config.walk_elbow_swing_deg * max(0.0, -sin_t) * gait_amp
            )

            fk_rotations = {
                "upper_arm.L": (arm_l_rx, 0.0, -4.0),
                "forearm.L": (elbow_l_rx, 0.0, 0.0),
                "upper_arm.R": (arm_r_rx, 0.0, 4.0),
                "forearm.R": (elbow_r_rx, 0.0, 0.0),
            }

            # Lower Body Foot Targets
            if tau < t_s:
                z_l = context.environment.ground_height_at(start_x - HIP_X_OFFSET, start_y)
                z_r = context.environment.ground_height_at(start_x + HIP_X_OFFSET, start_y)
                foot_tgt_l = PlannedFootTarget(
                    world_xyz=(start_x - HIP_X_OFFSET, start_y, z_l + ANKLE_REST_Z),
                    is_locked=True,
                    rotation_deg=(0.0, 0.0, yaw_deg),
                    contact_intent=True,
                    contact_anchor_reference_world_xyz=(start_x - HIP_X_OFFSET, start_y, z_l),
                )
                foot_tgt_r = PlannedFootTarget(
                    world_xyz=(start_x + HIP_X_OFFSET, start_y, z_r + ANKLE_REST_Z),
                    is_locked=True,
                    rotation_deg=(0.0, 0.0, yaw_deg),
                    contact_intent=True,
                    contact_anchor_reference_world_xyz=(start_x + HIP_X_OFFSET, start_y, z_r),
                )
                phase_l, phase_r = "stance", "stance"
                step_idx = -1

            elif tau >= t_d:
                z_l = context.environment.ground_height_at(start_x - HIP_X_OFFSET, stop_y)
                z_r = context.environment.ground_height_at(start_x + HIP_X_OFFSET, stop_y)
                foot_tgt_l = PlannedFootTarget(
                    world_xyz=(start_x - HIP_X_OFFSET, stop_y, z_l + ANKLE_REST_Z),
                    is_locked=True,
                    rotation_deg=(0.0, 0.0, yaw_deg),
                    contact_intent=True,
                    contact_anchor_reference_world_xyz=(start_x - HIP_X_OFFSET, stop_y, z_l),
                )
                foot_tgt_r = PlannedFootTarget(
                    world_xyz=(start_x + HIP_X_OFFSET, stop_y, z_r + ANKLE_REST_Z),
                    is_locked=True,
                    rotation_deg=(0.0, 0.0, yaw_deg),
                    contact_intent=True,
                    contact_anchor_reference_world_xyz=(start_x + HIP_X_OFFSET, stop_y, z_r),
                )
                phase_l, phase_r = "stance", "stance"
                step_idx = len(schedule)

            else:
                assert active_step is not None
                step_idx = active_step["k"]
                s = (tau - active_step["tau_start"]) / float(active_step["duration_frames"])
                y_swing, z_lift = compute_forward_swing_point(
                    active_step["swing_y_start"],
                    active_step["swing_y_end"],
                    s,
                    active_step["step_height"],
                )

                pitch_sw = -12.0 * math.sin(math.pi * max(0.0, min(1.0, s)))

                if active_step["stance_side"] == "L":
                    z_st = context.environment.ground_height_at(
                        start_x - HIP_X_OFFSET, active_step["stance_y"]
                    )
                    foot_tgt_l = PlannedFootTarget(
                        world_xyz=(start_x - HIP_X_OFFSET, active_step["stance_y"], z_st + ANKLE_REST_Z),
                        is_locked=True,
                        rotation_deg=(0.0, 0.0, yaw_deg),
                        contact_intent=True,
                        contact_anchor_reference_world_xyz=(start_x - HIP_X_OFFSET, active_step['stance_y'], z_st),
                    )
                    z_sw_ground = context.environment.ground_height_at(start_x + HIP_X_OFFSET, y_swing)
                    foot_tgt_r = PlannedFootTarget(
                        world_xyz=(start_x + HIP_X_OFFSET, y_swing, z_sw_ground + ANKLE_REST_Z + z_lift),
                        is_locked=False,
                        rotation_deg=(pitch_sw, 0.0, yaw_deg),
                        contact_intent=False,
                    )
                    phase_l, phase_r = "stance", "swing"
                else:
                    z_st = context.environment.ground_height_at(
                        start_x + HIP_X_OFFSET, active_step["stance_y"]
                    )
                    foot_tgt_r = PlannedFootTarget(
                        world_xyz=(start_x + HIP_X_OFFSET, active_step["stance_y"], z_st + ANKLE_REST_Z),
                        is_locked=True,
                        rotation_deg=(0.0, 0.0, yaw_deg),
                        contact_intent=True,
                        contact_anchor_reference_world_xyz=(start_x + HIP_X_OFFSET, active_step['stance_y'], z_st),
                    )
                    z_sw_ground = context.environment.ground_height_at(start_x - HIP_X_OFFSET, y_swing)
                    foot_tgt_l = PlannedFootTarget(
                        world_xyz=(start_x - HIP_X_OFFSET, y_swing, z_sw_ground + ANKLE_REST_Z + z_lift),
                        is_locked=False,
                        rotation_deg=(pitch_sw, 0.0, yaw_deg),
                        contact_intent=False,
                    )
                    phase_l, phase_r = "swing", "stance"

            mode = STAGE_TO_MOTION_MODE.get(stage, MotionMode.WALK)
            planned_pose = KinematicPlannedPose(
                frame=frame,
                time_seconds=(frame - 1) / fps,
                root_position=root_world,
                root_yaw_deg=yaw_deg,
                speed_mps=speed_mps,
                accel_mps2=accel_mps2,
                motion_mode=mode,
                dt=1.0 / fps,
                pelvis_location=(pelvis_dx, pelvis_dz, 0.0),
                pelvis_rotation_deg=(pelvis_rx, pelvis_ry, pelvis_rz),
                spine_rotation_deg=(spine_rx, spine_ry, spine_rz),
                neck_rotation_deg=neck_rot,
                head_rotation_deg=head_rot,
                foot_L=foot_tgt_l,
                foot_R=foot_tgt_r,
                hand_L=PlannedHandTarget(world_xyz=None, enabled=False, contact_intent=False),
                hand_R=PlannedHandTarget(world_xyz=None, enabled=False, contact_intent=False),
                fk_joint_rotations_deg=fk_rotations,
                active_step_index=step_idx,
                gait_phase=u,
                is_flight=False,
            )

            planned_pose, upper_diag = context.compose_planned_pose(planned_pose)
            bridge_res = execute_frame(planned_pose, keyframe=True, dt=1.0 / fps)

            # [INTRODUCED 2026-11-27T20:57:10+08:00]
            # FUNCTION: StartStopWalkAction.execute.bridge_failure_gate
            # PURPOSE: Immediately reject failed Bridge frames or missing MotionState across both central upper-limb and historical execution paths so no action continues past a failed frame.
            # REASON: TASK 12-B BUG-03
            if not bridge_res.success:
                unmet_desc = "; ".join(
                    f"{uc.target_name} ({uc.category}): {uc.description} (err={uc.error_amount:.4f})"
                    for uc in bridge_res.unmet_constraints
                ) if bridge_res.unmet_constraints else "unspecified constraint failure"
                raise RuntimeError(
                    f"StartStopWalkAction failed at Frame {frame}: "
                    f"KinematicBridge execution failed (unmet={len(bridge_res.unmet_constraints)}): {unmet_desc}"
                )
            if bridge_res.motion_state is None:
                raise RuntimeError(
                    f"StartStopWalkAction failed at Frame {frame}: KinematicBridge returned motion_state=None"
                )

            has_central_upper = upper_diag["L"]["is_independent"] or upper_diag["R"]["is_independent"]
            eff_l = bridge_res.wbc_result.end_effectors.get("foot_L")
            eff_r = bridge_res.wbc_result.end_effectors.get("foot_R")
            eff_hand_l = bridge_res.wbc_result.end_effectors.get("hand_L")
            eff_hand_r = bridge_res.wbc_result.end_effectors.get("hand_R")

            if eff_l and (not eff_l.is_reachable or not eff_l.strictly_in_reach):
                unreachable_events.append({
                    "frame": frame,
                    "side": "L",
                    "phase": phase_l,
                    "dist": round(eff_l.reach_distance_m, 5),
                })
            if eff_r and (not eff_r.is_reachable or not eff_r.strictly_in_reach):
                unreachable_events.append({
                    "frame": frame,
                    "side": "R",
                    "phase": phase_r,
                    "dist": round(eff_r.reach_distance_m, 5),
                })

            if has_central_upper:
                if eff_hand_l and eff_hand_l.enabled and (not eff_hand_l.is_reachable or not eff_hand_l.strictly_in_reach):
                    unreachable_events.append({
                        "frame": frame,
                        "side": "L",
                        "phase": "hand_ik",
                        "dist": round(eff_hand_l.reach_distance_m, 5),
                    })
                if eff_hand_r and eff_hand_r.enabled and (not eff_hand_r.is_reachable or not eff_hand_r.strictly_in_reach):
                    unreachable_events.append({
                        "frame": frame,
                        "side": "R",
                        "phase": "hand_ik",
                        "dist": round(eff_hand_r.reach_distance_m, 5),
                    })

            state_l = {
                **bridge_res.motion_state.contacts["foot_L"].to_dict(),
                "target_world": eff_l.requested_world_xyz if eff_l is not None else None,
                "actual_world": eff_l.actual_world_xyz if eff_l is not None else None,
                "is_reachable": eff_l.is_reachable if eff_l is not None else None,
                "strictly_in_reach": eff_l.strictly_in_reach if eff_l is not None else None,
                "hip_to_target_dist": eff_l.requested_reach_distance_m if eff_l is not None else None,
                "position_error_m": eff_l.position_error_m if eff_l is not None else None,
            }
            state_r = {
                **bridge_res.motion_state.contacts["foot_R"].to_dict(),
                "target_world": eff_r.requested_world_xyz if eff_r is not None else None,
                "actual_world": eff_r.actual_world_xyz if eff_r is not None else None,
                "is_reachable": eff_r.is_reachable if eff_r is not None else None,
                "strictly_in_reach": eff_r.strictly_in_reach if eff_r is not None else None,
                "hip_to_target_dist": eff_r.requested_reach_distance_m if eff_r is not None else None,
                "position_error_m": eff_r.position_error_m if eff_r is not None else None,
            }

            # [INTRODUCED 2026-12-10T15:56:45+08:00]
            # TASK: FB-F03-4
            # FUNCTION: StartStopWalkAction.execute committed support and swing feedback
            # PURPOSE: Confirm the requested support and use the matching measured ankle for the next reference.
            # REASON: The monotone forward swing blend r(s) = (1 - cos(pi*s)) / 2 has a unique inverse.
            contacts = bridge_res.multi_contact
            actual_support = set(contacts.effective_contacts) if contacts is not None else None
            swing_step = active_step if 0 <= step_idx < len(schedule) else None
            requested_support = (
                {f"foot_{swing_step['stance_side']}"} if swing_step is not None else double_support
            )
            expected_step_idx = -1 if confirmed_step_idx is None else confirmed_step_idx + 1
            if step_idx == expected_step_idx and actual_support == requested_support:
                confirmed_step_idx = step_idx

            observed_y = None
            observed_ratio = None
            observed_s = None
            observed_tau = None
            observation_status = "support_unconfirmed"
            next_request_source = "pending_support_confirmation"
            if step_idx == confirmed_step_idx and actual_support == requested_support:
                next_request_source = "reference_only"
                phase_end = t_s if step_idx == -1 else experimental_budget_frames - 1
                observation_status = "no_swing"
                if swing_step is not None:
                    phase_end = min(t_d, swing_step["tau_end"])
                    swing_limb = f"foot_{swing_step['swing_side']}"
                    effector = eff_l if swing_limb == "foot_L" else eff_r
                    ankle = effector.actual_world_xyz if effector is not None else None
                    body = bridge_res.body_motion_state
                    if ankle is None and body is not None:
                        ankle = body.pose.end_effectors.get(swing_limb)
                    observation_status = "missing_ankle_measurement"
                    if ankle is not None and len(ankle) == 3:
                        measured_y = ankle[1]
                        observation_status = "invalid_swing_observation"
                        if (
                            isinstance(measured_y, (int, float)) and not isinstance(measured_y, bool)
                            and math.isfinite(measured_y)
                        ):
                            observed_y = measured_y
                            # Use the same rounded endpoints as the authored swing evaluator.
                            y_start = swing_step["swing_y_start"]
                            span = swing_step["swing_y_end"] - y_start
                            if math.isfinite(span) and span != 0.0:
                                ratio = (observed_y - y_start) / span
                                if math.isfinite(ratio):
                                    observed_ratio = ratio
                                    projected_ratio = min(1.0, max(0.0, ratio))
                                    observed_s = math.acos(1.0 - 2.0 * projected_ratio) / math.pi
                                    observed_tau = swing_step["tau_start"] + observed_s * swing_step["duration_frames"]
                                    observation_status = "observed"
                                    last_valid_observation = {
                                        "frame": frame,
                                        "support_stage": confirmed_step_idx,
                                        "swing_limb": swing_limb,
                                        "swing_y": observed_y,
                                        "swing_ratio": observed_ratio,
                                        "swing_phase": observed_s,
                                        "reference_frame": observed_tau,
                                    }

                if observed_tau is None:
                    next_request_tau = min(experimental_budget_frames - 1, phase_end, tau + 1)
                else:
                    next_request_tau = min(experimental_budget_frames - 1, phase_end, round(observed_tau) + 1)
                    next_request_source = "observed_phase"

            upper_fb = build_upper_limb_feedback_metadata(
                bridge_res, upper_diag, hist_arm_l_rx=arm_l_rx, hist_arm_r_rx=arm_r_rx
            )
            ms = bridge_res.motion_state
            ms_params = dict(ms.params)
            ms_params.update({
                "tau": tau,
                "stage": stage,
                "step_k": step_idx,
                "gait_amp": round(gait_amp, 4),
                "crouch_env": round(crouch_env, 4),
                "pelvis_dz": round(pelvis_dz, 5),
                "torso_lean_deg": round(-(pelvis_rx + spine_rx), 3),
                "arm_l_rx": upper_fb["arm_l_rx_effective"],
                "arm_r_rx": upper_fb["arm_r_rx_effective"],
                "upper_limb_source_L": upper_fb["upper_limb_source_L"],
                "upper_limb_source_R": upper_fb["upper_limb_source_R"],
                "planned_upper_limb": upper_fb["planned_upper_limb"],
                "historical_arm_swing_ref_deg": upper_fb["historical_arm_swing_ref_deg"],
                "actual_upper_limb": upper_fb["actual_upper_limb"],
            })
            ms = ms.clone_with(params=ms_params)
            states.append(ms)

            frame_records.append({
                "frame": frame,
                "tau": tau,
                "stage": stage,
                "mode": mode.value,
                "step_k": step_idx,
                "requested_support_stage": step_idx,
                "confirmed_support_stage": confirmed_step_idx,
                "actual_support": tuple(sorted(actual_support)) if actual_support is not None else None,
                "observed_swing_y": observed_y,
                "observed_swing_ratio": observed_ratio,
                "observed_swing_phase": observed_s,
                "observed_reference_frame": observed_tau,
                "observation_status": observation_status,
                "last_valid_phase_observation": last_valid_observation,
                "next_request_reference_frame": next_request_tau,
                "next_request_source": next_request_source,
                "u": round(u, 4),
                "gait_amp": round(gait_amp, 4),
                "root_y": round(root_y, 5),
                "speed_mps": round(speed_mps, 5),
                "accel_mps2": round(accel_mps2, 5),
                "pelvis_dz": round(pelvis_dz, 5),
                "torso_lean_deg": round(-(pelvis_rx + spine_rx), 3),
                "phase_l": phase_l,
                "phase_r": phase_r,
                "state_l": state_l,
                "state_r": state_r,
                "arm_l_rx": upper_fb["arm_l_rx_effective"],
                "arm_r_rx": upper_fb["arm_r_rx_effective"],
                "upper_limb_source_L": upper_fb["upper_limb_source_L"],
                "upper_limb_source_R": upper_fb["upper_limb_source_R"],
                "planned_upper_limb": upper_fb["planned_upper_limb"],
                "historical_arm_swing_ref_deg": upper_fb["historical_arm_swing_ref_deg"],
                "actual_upper_limb": upper_fb["actual_upper_limb"],
            })
            # [INTRODUCED 2026-11-28T21:59:56+08:00]
            # TASK: 7C-4
            # FUNCTION: StartStopWalkAction.execute().actual_root_record
            # PURPOSE: Record measured Root position, speed and acceleration from the successful Bridge MotionState.
            # REASON: Keep planned commands, predicted Root and measured motion separate in existing frame records.
            if getattr(bridge_res, "dynamics_feedback_state", None) is not None:
                predicted = bridge_res.dynamics_motion_target
                frame_records[-1].update({
                    "root_x": round(ms.position[0], 5),
                    "root_y": round(ms.position[1], 5),
                    "root_z": round(ms.position[2], 5),
                    "speed_mps": round(ms.horizontal_speed_mps, 5),
                    "accel_mps2": round(ms.local_acceleration()[1], 5),
                    "root_velocity_world": ms.velocity,
                    "root_acceleration_world": ms.acceleration,
                    "planned_root_position_world": planned_pose.root_position,
                    "planned_root_y": round(planned_pose.root_position[1], 5),
                    "planned_speed_mps": round(planned_pose.speed_mps, 5),
                    "planned_accel_mps2": round(planned_pose.accel_mps2, 5),
                    "predicted_root_position_world": (
                        predicted.root_position_world if predicted is not None else None
                    ),
                })

        if unreachable_events:
            raise RuntimeError(
                f"Encountered {len(unreachable_events)} IK reach violations during StartStopWalkAction: "
                f"{unreachable_events[:5]}"
            )

        total_disp = frame_records[-1]["root_y"] - frame_records[0]["root_y"]
        peak_speed = max(r["speed_mps"] for r in frame_records)

        # [UPDATED 2026-12-10T15:56:45+08:00]
        # TASK: FB-F03-4
        # FUNCTION: StartStopWalkAction.execute completion
        # PURPOSE: Report committed endpoint and closing support evidence separately from experiment resources.
        # REASON: Position and double support cannot certify a dynamically stopped walk.
        final_state = states[-1]
        closing_step_confirmed = confirmed_step_idx == len(schedule)
        final_double_support = actual_support == double_support
        return ActionExecutionResult(
            action_name=self.name,
            initial_state=initial_state,
            final_state=final_state,
            states=states,
            frame_records=frame_records,
            step_schedule=schedule,
            unreachable_count=len(unreachable_events),
            metrics={
                "total_frames": len(states),
                "execution_budget_frames": experimental_budget_frames,
                "experimental_budget_exhausted": len(states) == experimental_budget_frames,
                "action_completed": False,
                "closing_step_confirmed": closing_step_confirmed,
                "final_effective_double_support": final_double_support,
                "stop_target_y": stop_y,
                "actual_stop_offset_y": final_state.position[1] - stop_y,
                "final_actual_velocity_world": final_state.velocity,
                "fps": config.fps,
                "total_root_displacement": round(total_disp, 5),
                "peak_speed_mps": round(peak_speed, 5),
                "unreachable_count": len(unreachable_events),
            },
            success=False,
            unmet_constraints=[],
            failure_reason="Walk incomplete at the end of the experiment budget; actual endpoint and stable stop remain unverified",
            failure_frame=None,
        )


# ============================================================================
# 6. MotionPlanner Orchestrator
# ============================================================================

def create_initial_motion_state(
    config: PipelineConfig,
    start_frame: int = 1,
    position: Optional[Tuple[float, float, float]] = None,
    orientation_deg: Tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> MotionState:
    """Create the canonical initial stationary `MotionState` at `character_start_location(config)`."""
    pos = position if position is not None else character_start_location(config)
    sx, sy, sz = pos
    yaw_deg = orientation_deg[2]
    contacts = {
        "foot_L": ContactPointState(
            limb="foot_L",
            phase="stance",  # Authored intent; execution has not established contact.
            is_locked=False,
            contact_world_xyz=None,
            current_world_xyz=None,
            surface_normal=None,
            target_rotation_deg=(0.0, 0.0, yaw_deg),
        ),
        "foot_R": ContactPointState(
            limb="foot_R",
            phase="stance",  # Authored intent; execution has not established contact.
            is_locked=False,
            contact_world_xyz=None,
            current_world_xyz=None,
            surface_normal=None,
            target_rotation_deg=(0.0, 0.0, yaw_deg),
        ),
    }
    return MotionState(
        frame=start_frame,
        time_sec=(start_frame - 1) / float(config.fps),
        position=(float(sx), float(sy), float(sz)),
        orientation_deg=orientation_deg,
        velocity=(0.0, 0.0, 0.0),
        acceleration=(0.0, 0.0, 0.0),
        mode=MotionMode.IDLE,
        gait_phase=0.0,
        contacts=contacts,
        is_airborne=False,
        params={"stage": "stand_start", "step_k": -1},
    )


# [INTRODUCED 2026-11-27T13:55:00+08:00]
# TASK: TASK 10-d-5
# FUNCTION: _estimate_action_duration_frames
# PURPOSE: Query an action's declared estimate_duration_frames() cleanly while respecting 2-arg vs 3-arg (environment-aware) signatures and enforcing positive non-bool integer duration output.
# REASON: Enforce static and per-action declared duration contracts in MotionPlanner.execute() across legacy actions (RunAction, SprintStartAction, SprintBrakeAction) and environment-aware actions (StartStopWalkAction, TerrainWalkAction).
def _estimate_action_duration_frames(
    action: MotionAction,
    initial_state: MotionState,
    config: PipelineConfig,
    environment: EnvironmentQuery,
) -> int:
    """Invoke action.estimate_duration_frames safely and validate positive integer output."""
    fn = action.estimate_duration_frames
    supports_env = False
    try:
        sig = inspect.signature(fn)
        params = list(sig.parameters.values())
        supports_env = ("environment" in sig.parameters) or (len(params) >= 3) or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in params
        )
    except (ValueError, TypeError):
        supports_env = False
    est = fn(initial_state, config, environment) if supports_env else fn(initial_state, config)
    if isinstance(est, bool) or not isinstance(est, int) or est < 1:
        raise ValueError(
            f"Action '{action.name}'.estimate_duration_frames() returned invalid frame count {est!r}"
        )
    return int(est)


class MotionPlanner:
    """High-level motion sequence orchestrator.

    Responsibilities:
    - Owns action-level planning and selection and maintains an ordered queue of actions.
    - A hard instruction preserves the specified action and target. Callers may opt
      an individual queue entry into future replanning via `add_action`, within the
      caller's movement purpose. Replanning is not connected in this contract.
    - Consumes action-level feedback. The whole-body coordinator decides body
      configurations and increments, and the numerical solver supplies mathematical results.
    - Initializes the Blender character rig, IK constraints, `EnvironmentQuery`,
      `ContactConstraintAdapter`, and `BlenderPoseApplicator`.
    - Executes actions sequentially, feeding the `final_state` of action `i` (with
      `frame` advanced if starting a subsequent segment) into action `i + 1`.
    - Aggregates all `MotionState` trajectories, frame records, step schedules, and
      verification metrics without coupling callers to action-internal implementation details.
    """

    def __init__(
        self,
        config: PipelineConfig,
        armature_obj: Optional[bpy.types.Object] = None,
        environment: Optional[EnvironmentQuery] = None,
        upper_limb_L: Optional[Tuple[UpperLimbSegment, ...]] = None,
        upper_limb_R: Optional[Tuple[UpperLimbSegment, ...]] = None,
        sequence_duration_sec: Optional[float] = None,
        dynamics_config: Optional["ClosedLoopControllerConfig"] = None,
        enable_articulated_coordination: bool = False,
    ) -> None:
        # [INTRODUCED 2026-11-28T21:33:34+08:00]
        # TASK: 7C-4
        # FUNCTION: MotionPlanner.__init__.dynamics_config
        # PURPOSE: Admit the opt-in configuration before scene writes.
        # REASON: Keep the existing bridge as sole frame executor.
        from src.motion.closed_loop_dynamics import ClosedLoopControllerConfig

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
        if (
            isinstance(config.fps, bool)
            or not isinstance(config.fps, (int, float))
            or not math.isfinite(float(config.fps))
            or float(config.fps) <= 0.0
        ):
            raise ValueError(f"PipelineConfig.fps must be finite and positive, got {config.fps!r}")
        fps = float(config.fps)

        self.config = config
        self.armature_obj = armature_obj
        self.environment = environment or EnvironmentQuery(ground_z=0.0)
        # [UPDATED 2026-12-10T15:19:50+08:00]
        # TASK: FB-F01-2
        # FUNCTION: MotionPlanner action queue
        # PURPOSE: Hold each action with its caller-provided replanning authorization.
        # REASON: Repeated entries for the same action need independent permissions.
        self._actions: List[Tuple[MotionAction, bool]] = []
        if sequence_duration_sec is not None:
            if isinstance(sequence_duration_sec, bool) or not isinstance(sequence_duration_sec, (int, float)):
                raise TypeError(
                    f"sequence_duration_sec must be int or float, got {type(sequence_duration_sec).__name__}"
                )
            seq_dur = float(sequence_duration_sec)
            if not math.isfinite(seq_dur) or seq_dur < 0.0:
                raise ValueError(
                    f"sequence_duration_sec must be finite and non-negative, got {sequence_duration_sec!r}"
                )
            raw_seq_intervals = seq_dur * fps
            if not math.isfinite(raw_seq_intervals) or abs(raw_seq_intervals - round(raw_seq_intervals)) > 1e-6:
                raise ValueError(
                    f"sequence_duration_sec={seq_dur!r} does not align with integer frame boundaries at fps={fps!r}"
                )
        else:
            seq_dur = None

        if (upper_limb_L is not None or upper_limb_R is not None) and seq_dur is None:
            raise ValueError(
                "Enabling central upper_limb_L or upper_limb_R requires explicit finite reference sequence_duration_sec"
            )

        self.sequence_duration_sec: Optional[float] = seq_dur
        self.upper_limb_L: Optional[Tuple[UpperLimbSegment, ...]] = validate_upper_limb_segment_sequence(
            upper_limb_L, "L", max_time_sec=seq_dur, parameter_name="upper_limb_L"
        )
        self.upper_limb_R: Optional[Tuple[UpperLimbSegment, ...]] = validate_upper_limb_segment_sequence(
            upper_limb_R, "R", max_time_sec=seq_dur, parameter_name="upper_limb_R"
        )

    @property
    def actions(self) -> Sequence[MotionAction]:
        return tuple(action for action, _ in self._actions)

    # [UPDATED 2026-12-10T15:19:50+08:00]
    # TASK: FB-F01-2
    # FUNCTION: MotionPlanner.add_action
    # PURPOSE: Accept an explicit, keyword-only permission for the new queue entry.
    # REASON: Caller authorization must never be inferred from an action instance.
    def add_action(
        self, action: MotionAction, allow_env_override: bool = False, *, allow_replanning: bool = False
    ) -> "MotionPlanner":
        if type(allow_replanning) is not bool:
            raise TypeError("allow_replanning must be bool")
        bind_fn = getattr(action, "bind_environment", None)
        if callable(bind_fn):
            supports_allow_override = False
            try:
                sig = inspect.signature(bind_fn)
                supports_allow_override = "allow_override" in sig.parameters or any(
                    p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
                )
            except (ValueError, TypeError):
                supports_allow_override = False

            if supports_allow_override:
                bind_fn(self.environment, allow_override=allow_env_override)
            else:
                existing_env = getattr(action, "environment", None)
                if existing_env is not None and existing_env is not self.environment and not allow_env_override:
                    raise ValueError(
                        f"MotionPlanner.add_action({action.name}): environment ownership conflict — "
                        f"action is already bound to {existing_env!r}, which conflicts with planner "
                        f"environment {self.environment!r}."
                    )
                bind_fn(self.environment)
        elif hasattr(action, "environment"):
            existing_env = getattr(action, "environment", None)
            if existing_env is None or allow_env_override:
                action.environment = self.environment
            elif existing_env is not self.environment:
                raise ValueError(
                    f"MotionPlanner.add_action({action.name}): environment ownership conflict — "
                    f"action is already bound to {existing_env!r}, which conflicts with planner "
                    f"environment {self.environment!r}."
                )
        self._actions.append((action, allow_replanning))
        return self

    def execute(
        self,
        initial_state: Optional[MotionState] = None,
        upper_limb_L: Any = _UNSET,
        upper_limb_R: Any = _UNSET,
        sequence_duration_sec: Any = _UNSET,
    ) -> Dict[str, Any]:
        if not self._actions:
            raise ValueError("MotionPlanner requires at least one MotionAction before execute()")
        if (
            isinstance(self.config.fps, bool)
            or not isinstance(self.config.fps, (int, float))
            or not math.isfinite(float(self.config.fps))
            or float(self.config.fps) <= 0.0
        ):
            raise ValueError(f"PipelineConfig.fps must be finite and positive, got {self.config.fps!r}")
        fps = float(self.config.fps)

        if initial_state is not None:
            if not isinstance(initial_state, MotionState):
                raise TypeError(f"initial_state must be MotionState, got {type(initial_state).__name__}")
            if (
                isinstance(initial_state.frame, bool)
                or not isinstance(initial_state.frame, int)
                or initial_state.frame < 1
            ):
                raise ValueError(
                    f"initial_state.frame must be a positive integer >= 1, got {initial_state.frame!r}"
                )
        entry_state = initial_state or create_initial_motion_state(self.config, start_frame=1)
        sequence_start_frame = int(entry_state.frame)

        # Validate reference inputs, admission and ownership before any scene writes.
        resolved_seq_dur = self.sequence_duration_sec if sequence_duration_sec is _UNSET else sequence_duration_sec
        if resolved_seq_dur is not None:
            if isinstance(resolved_seq_dur, bool) or not isinstance(resolved_seq_dur, (int, float)):
                raise TypeError(
                    f"sequence_duration_sec must be int or float, got {type(resolved_seq_dur).__name__}"
                )
            resolved_seq_dur = float(resolved_seq_dur)
            if not math.isfinite(resolved_seq_dur) or resolved_seq_dur < 0.0:
                raise ValueError(
                    f"sequence_duration_sec must be finite and non-negative, got {resolved_seq_dur!r}"
                )
            raw_seq_intervals = resolved_seq_dur * fps
            if not math.isfinite(raw_seq_intervals) or abs(raw_seq_intervals - round(raw_seq_intervals)) > 1e-6:
                raise ValueError(
                    f"sequence_duration_sec={resolved_seq_dur!r} does not align with integer frame "
                    f"boundaries at fps={fps!r}"
                )

        raw_L = self.upper_limb_L if upper_limb_L is _UNSET else upper_limb_L
        raw_R = self.upper_limb_R if upper_limb_R is _UNSET else upper_limb_R
        has_central_upper = (raw_L is not None) or (raw_R is not None)
        if has_central_upper and resolved_seq_dur is None:
            raise ValueError(
                "MotionPlanner.execute(): enabling central upper_limb_L or upper_limb_R requires "
                "explicit finite reference sequence_duration_sec"
            )

        resolved_L = validate_upper_limb_segment_sequence(
            raw_L, "L", max_time_sec=resolved_seq_dur, parameter_name="upper_limb_L"
        )
        resolved_R = validate_upper_limb_segment_sequence(
            raw_R, "R", max_time_sec=resolved_seq_dur, parameter_name="upper_limb_R"
        )

        # BUG-02 exact runtime type admission & ownership conflict check BEFORE scene writes (only when central upper-limb enabled)
        if has_central_upper:
            from src.motion.terrain_walk import TerrainWalkAction
            from src.motion.run_cycle import RunAction
            from src.motion.sprint_start import SprintStartAction
            from src.motion.sprint_brake import SprintBrakeAction

            authorized_central_action_types = (
                StartStopWalkAction,
                TerrainWalkAction,
                RunAction,
                SprintStartAction,
                SprintBrakeAction,
            )
            for action, _ in self._actions:
                if type(action) not in authorized_central_action_types:
                    raise TypeError(
                        f"MotionPlanner.execute(): action '{action.name}' of type {type(action).__name__} "
                        f"is not an independently audited action type authorized for centralized upper-limb control."
                    )
                if resolved_L is not None and type(action) is TerrainWalkAction and action.upper_limb_L is not None:
                    raise ValueError(
                        f"MotionPlanner.execute(): upper_limb_L control conflict — central MotionPlanner "
                        f"trajectory conflicts with action '{action.name}'.upper_limb_L"
                    )
                if resolved_R is not None and type(action) is TerrainWalkAction and action.upper_limb_R is not None:
                    raise ValueError(
                        f"MotionPlanner.execute(): upper_limb_R control conflict — central MotionPlanner "
                        f"trajectory conflicts with action '{action.name}'.upper_limb_R"
                    )

        arm = _resolve_armature(self.armature_obj)
        # [UPDATED 2026-12-03T15:38:02+08:00] TASK: 全身统一架构收敛 / 6-1
        # MotionPlanner passes the assembly Root to the production action path.
        root_obj = _resolve_rig_root(arm)

        current_state = entry_state
        scene = bpy.context.scene
        # [INTRODUCED 2026-11-28T21:33:34+08:00]
        # TASK: 7C-4
        # FUNCTION: MotionPlanner.execute().sequence_root_orientation
        # PURPOSE: Initialize Root rotation encoding explicitly for the new sequence.
        # REASON: Prevent the preceding sequence's rotation mode from leaking.
        initial_quat = current_state.root_orientation_quat_world
        preserve_initial_quat = initial_quat is not None
        # [INTRODUCED 2026-11-28T22:19:49+08:00]
        # TASK: 7C-4 FIX-1 / BUG-01
        # FUNCTION: BUG-01 MotionPlanner.execute.initial_orientation
        # PURPOSE: Convert the entire admitted legacy Euler initializer for a dynamics sequence.
        # REASON: Preserve initial roll and pitch before handing the initial Root target to the composer.
        if initial_quat is None and self.dynamics_config is not None:
            euler = current_state.orientation_deg
            if len(euler) != 3 or not all(
                isinstance(angle, (int, float)) and not isinstance(angle, bool) and math.isfinite(angle)
                for angle in euler
            ):
                raise ValueError("Dynamics initialization requires three finite Root Euler angles")
            preserve_initial_quat = euler[0] != 0.0 or euler[1] != 0.0
            initial_quat = tuple(Euler(tuple(math.radians(angle) for angle in euler), "XYZ").to_quaternion())
        if initial_quat is not None:
            initial_quat = validate_root_orientation_quat_world(initial_quat)

        # [UPDATED 2026-12-02T21:44:51+08:00]
        # TASK: 全身统一架构收敛 / 4-2
        # FUNCTION: MotionPlanner.execute
        # PURPOSE: Pass the initial state to Bridge.
        # REASON: Preserve the initial rotation encoding while moving pose initialization to WBC.
        set_playback_fps(scene, self.config.fps)
        sequence_initial_state = current_state.clone_with(
            root_orientation_quat_world=initial_quat,
        )

        contact_adapter = ContactConstraintAdapter(arm, self.environment)
        pose_applicator = BlenderPoseApplicator(arm, root_obj, self.config)
        from src.motion.kinematic_bridge import KinematicBridgeExecutor
        bridge_executor = KinematicBridgeExecutor(
            armature_obj=arm,
            root_obj=root_obj,
            environment=self.environment,
            default_fps=self.config.fps,
            dynamics_config=self.dynamics_config,
            enable_articulated_coordination=self.enable_articulated_coordination,
            sequence_initial_state=sequence_initial_state,
        )
        context = MotionRuntimeContext(
            config=self.config,
            armature_obj=arm,
            root_obj=root_obj,
            scene=scene,
            environment=self.environment,
            contact_adapter=contact_adapter,
            pose_applicator=pose_applicator,
            bridge_executor=bridge_executor,
            upper_limb_L=resolved_L,
            upper_limb_R=resolved_R,
            sequence_start_frame=sequence_start_frame,
            sequence_duration_sec=resolved_seq_dur,
            initial_root_orientation_quat_world=initial_quat if preserve_initial_quat else None,
        )

        all_states: List[MotionState] = []
        all_frame_records: List[dict] = []
        all_step_schedules: List[dict] = []
        action_results: List[ActionExecutionResult] = []
        total_unreachable = 0

        for idx, (action, _) in enumerate(self._actions):
            # [UPDATED 2026-12-02T22:54:58+08:00]
            # TASK: 全身统一架构收敛 / 4-4
            # FUNCTION: MotionPlanner.execute
            # PURPOSE: Derive the next action's scheduling input separately.
            # REASON: Preserve the previous action's actual final state.
            action_entry_state = current_state
            if idx > 0:
                next_frame = current_state.frame + 1
                action_entry_state = current_state.clone_with(
                    frame=next_frame,
                    time_sec=(next_frame - 1) / fps,
                )
            result = action.execute(action_entry_state, context)

            # Contract Validation 1: Verify result type
            if not isinstance(result, ActionExecutionResult):
                raise TypeError(
                    f"MotionPlanner execution failed: Action '{action.name}' returned invalid result type "
                    f"{type(result).__name__}, expected ActionExecutionResult."
                )

            # Contract Validation 2: Verify action execution success and absence of fatal constraints
            fatal_unmet = [c for c in result.unmet_constraints if is_fatal_constraint(c)]
            # [UPDATED 2026-12-10T15:19:50+08:00]
            # TASK: FB-F01-2
            # FUNCTION: MotionPlanner.execute action feedback validation
            # PURPOSE: Honor the current feedback on the returned result.
            # REASON: An action can populate its mutable result after construction.
            failure_scope = result.failure_scope
            if (
                not result.success or fatal_unmet or result.unreachable_count > 0
                or result.original_exception is not None
                or failure_scope not in (None, "candidate_rejected")
            ):
                fail_parts = []
                if result.failure_reason:
                    fail_parts.append(result.failure_reason)
                elif not result.success:
                    fail_parts.append("Action reported execution failure (success=False)")

                if fatal_unmet:
                    unmet_details = "; ".join(
                        f"{getattr(c, 'target_name', 'target')} ({getattr(c, 'category', 'category')}): "
                        f"{getattr(c, 'description', str(c))}"
                        for c in fatal_unmet[:3]
                    )
                    fail_parts.append(f"fatal unmet constraints ({len(fatal_unmet)}): {unmet_details}")

                if result.unreachable_count > 0:
                    fail_parts.append(f"unreachable count={result.unreachable_count}")

                # [UPDATED 2026-12-10T15:19:50+08:00]
                # TASK: FB-F01-2
                # FUNCTION: MotionPlanner.execute action failure propagation
                # PURPOSE: Preserve the full result and classification on the RuntimeError.
                # REASON: Feedback consumers need the original data and exception chain.
                if failure_scope == "intent_infeasible":
                    fail_parts.append("current movement intent infeasible")
                elif failure_scope == "action_infeasible":
                    fail_parts.append("whole action infeasible")
                elif failure_scope not in (None, "candidate_rejected"):
                    fail_parts.append(f"invalid failure_scope={failure_scope!r}")
                if result.original_exception is not None:
                    fail_parts.append("action reported a terminal exception")

                reason_str = " | ".join(fail_parts)
                frame_str = f" at Frame {result.failure_frame}" if result.failure_frame is not None else ""
                failure = RuntimeError(
                    f"MotionPlanner execution failed: Action '{result.action_name}' failed{frame_str}: {reason_str}"
                )
                failure.action_result = result
                failure.failure_scope = failure_scope
                if result.original_exception is not None:
                    raise failure from result.original_exception
                raise failure

            # Contract Validation 3: Verify trajectory is non-empty (motion contract disallows 0-frame actions)
            if not result.states or not result.frame_records:
                raise RuntimeError(
                    f"MotionPlanner execution failed: Action '{result.action_name}' claims success but produced "
                    f"empty trajectory (states={len(result.states)}, frame_records={len(result.frame_records)})."
                )

            # [UPDATED 2026-12-10T15:27:16+08:00]
            # TASK: FB-F02-1
            # FUNCTION: MotionPlanner.execute actual trajectory validation
            # PURPOSE: Verify actual frames, timestamps and frame-record pairing.
            # REASON: These checks are independent of reference duration and Bridge timestep resolution.
            if len(result.states) != len(result.frame_records):
                raise RuntimeError(
                    f"MotionPlanner execution failed: Action '{result.action_name}' returned "
                    f"{len(result.states)} state(s) and {len(result.frame_records)} frame_record(s)."
                )
            previous_time_sec = all_states[-1].time_sec if all_states else None
            for offset, (state, record) in enumerate(zip(result.states, result.frame_records)):
                expected_frame = action_entry_state.frame + offset
                if state.frame != expected_frame or record.get("frame") != state.frame:
                    raise RuntimeError(
                        f"MotionPlanner execution failed: Action '{result.action_name}' returned "
                        f"state frame {state.frame} and record frame {record.get('frame')!r} "
                        f"at offset {offset}, expected frame {expected_frame}."
                    )
                if not math.isfinite(state.time_sec) or (
                    previous_time_sec is not None and state.time_sec - previous_time_sec <= 1e-9
                ):
                    raise RuntimeError(
                        f"MotionPlanner execution failed: Action '{result.action_name}' returned "
                        f"invalid timestamp {state.time_sec!r} at frame {state.frame} "
                        f"after {previous_time_sec!r}."
                    )
                previous_time_sec = state.time_sec

            # Contract Validation 5: Verify final_state consistency with last trajectory frame
            last_state = result.states[-1]
            if result.final_state is None:
                raise RuntimeError(
                    f"MotionPlanner execution failed: Action '{result.action_name}' returned final_state=None."
                )
            if result.final_state.frame != last_state.frame:
                raise RuntimeError(
                    f"MotionPlanner execution failed: Action '{result.action_name}' returned final_state.frame "
                    f"({result.final_state.frame}) mismatch with last state frame ({last_state.frame})."
                )
            if not math.isclose(result.final_state.time_sec, last_state.time_sec, rel_tol=0.0, abs_tol=1e-9):
                raise RuntimeError(
                    f"MotionPlanner execution failed: Action '{result.action_name}' returned "
                    f"final_state.time_sec={result.final_state.time_sec!r}, which differs from "
                    f"the last state timestamp {last_state.time_sec!r}."
                )
            pos_diff = max(abs(a - b) for a, b in zip(result.final_state.position, last_state.position))
            if pos_diff > 1e-4:
                raise RuntimeError(
                    f"MotionPlanner execution failed: Action '{result.action_name}' returned final_state.position "
                    f"{result.final_state.position} mismatch with last state position {last_state.position} "
                    f"(max_diff={pos_diff:.5f}m > 0.0001m)."
                )

            # [UPDATED 2026-12-02T22:54:58+08:00]
            # TASK: 全身统一架构收敛 / 4-4
            # FUNCTION: MotionPlanner.execute
            # PURPOSE: Publish the last trajectory state after the existing checks pass.
            # REASON: Use the same end-state reference for transitions and sequence results.
            result.final_state = last_state
            action_results.append(result)
            all_states.extend(result.states)
            all_frame_records.extend(result.frame_records)
            all_step_schedules.extend(result.step_schedule)
            total_unreachable += result.unreachable_count
            current_state = last_state

        # [UPDATED 2026-12-10T15:27:16+08:00]
        # TASK: FB-F02-1
        # FUNCTION: MotionPlanner.execute actual sequence completion
        # PURPOSE: Report the final actual frame and elapsed time of the sequence.
        # REASON: The reference horizon does not define sequence completion.
        actual_end_frame = current_state.frame
        actual_duration_sec = current_state.time_sec - all_states[0].time_sec

        set_playback_start(scene, sequence_start_frame)
        set_playback_end(scene, actual_end_frame)

        total_disp = all_frame_records[-1]["root_y"] - all_frame_records[0]["root_y"]
        peak_speed = max(r["speed_mps"] for r in all_frame_records)

        print(
            f"[MOTION_PLANNER] Executed {len(action_results)} action(s) "
            f"({[action.name for action, _ in self._actions]}): frames {scene.frame_start}..{scene.frame_end} "
            f"(@ {self.config.fps} FPS), root Y {all_frame_records[0]['root_y']:.4f}m -> "
            f"{all_frame_records[-1]['root_y']:.4f}m (disp={total_disp:.4f}m, "
            f"peak_speed={peak_speed:.4f}m/s, unreachable={total_unreachable})"
        )

        return {
            "success": True,
            "total_frames": len(all_frame_records),
            "fps": self.config.fps,
            "sequence_start_frame": sequence_start_frame,
            "sequence_end_frame": actual_end_frame,
            "sequence_duration_sec": round(actual_duration_sec, 6),
            "central_upper_limb_enabled": {
                "L": resolved_L is not None,
                "R": resolved_R is not None,
            },
            "total_root_displacement": round(total_disp, 5),
            "peak_speed_mps": round(peak_speed, 5),
            "unreachable_count": total_unreachable,
            "step_schedule": all_step_schedules,
            "frame_records": all_frame_records,
            "initial_state": entry_state,
            "final_state": current_state,
            "states": all_states,
            "action_results": action_results,
            "action_names": [action.name for action, _ in self._actions],
        }


def run_task5c_via_motion_framework(
    config: PipelineConfig,
    armature_obj: Optional[bpy.types.Object] = None,
) -> Dict[str, Any]:
    """Convenience entry point running the Task 5C start-stop walk through `MotionPlanner` + `StartStopWalkAction`."""
    planner = MotionPlanner(config, armature_obj=armature_obj)
    planner.add_action(StartStopWalkAction())
    return planner.execute()
