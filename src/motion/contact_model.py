"""Multi-Limb Contact Geometry, Constraints, and Support State System (Task 6G-C).

Physics-constraint-assisted procedural animation: provides a unified, extensible contact
model for humanoid characters interacting with complex environments (ground, walls, obstacles, ledges).

Key Capabilities:
- Distinguishes clearly between contact constraint types:
  * UNILATERAL: One-way compression/push only, no adhesive pull (e.g. feet on ground, hand push).
  * GRASP / BILATERAL: Two-way fixed or constrained attachment (e.g. hand hanging from a bar/ledge).
  * FREE / FLIGHT: Disengaged limb, no contact constraint applied.
- Contact lifecycle management:
  * CANDIDATE -> ESTABLISHED (Active) -> RELEASED (Actively unlocked) / BROKEN (Violated).
- Read-only geometric constraint validation:
  * Distinguishes body local anchor (e.g. sole, palm) from bone origin.
  * Environment local anchor tracking under environment rigid transformations.
  * Normal distance (gap vs penetration depth) and tangential slip calculations.
  * Outward unit surface normal convention: unit vector pointing out from environment into free space.
- Unified multi-limb support state representation:
  * Double stance, single stance, hand vault/touch, ground+wall support, ledge hang, full flight phase.
  * Coplanar ground 2D support polygon computation (with documented physical disclaimers).
- Seamless bidirectional compatibility with MotionState, ContactPointState, and WholeBodyController.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field, replace
from enum import Enum
import math
from numbers import Real
from typing import TYPE_CHECKING, Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple, Union

import bpy
from mathutils import Euler, Matrix, Quaternion, Vector

from src.motion.framework import (
    ContactPointState,
    EnvironmentQuery,
    MotionState,
    WORLD_UP_AXIS,
)
from src.rig.foot_contact import get_foot_support_state
from src.scene.environment_query import SurfaceQueryResult

if TYPE_CHECKING:
    from src.motion.body_kinematics import BodyPoseSnapshot
    from src.motion.joint_limits import JointModel
    from src.motion.kinematic_bridge import KinematicPlannedPose
    from src.motion.whole_body_controller import EndEffectorFeedback, UnmetConstraint


# =============================================================================
# 1. Enums and Conventions
# =============================================================================

class ContactType(str, Enum):
    """Physical constraint category of a contact."""
    UNILATERAL = "unilateral"   # Normal push only; no adhesive pull; tangential friction limit
    GRASP = "grasp"             # Bilateral constraint; resists push and pull in all 3 axes (bar/ledge hold)
    FREE = "free"               # Disengaged limb, zero contact constraint (flight/swing phase)


class ContactLifecycle(str, Enum):
    """Lifecycle state of a contact constraint."""
    CANDIDATE = "candidate"       # In proximity, evaluating potential contact engagement
    ESTABLISHED = "established"   # Actively engaged and enforcing geometric constraint
    RELEASED = "released"         # Intentionally disengaged by controller; old anchor discarded
    BROKEN = "broken"             # Unintentionally violated (excessive slip, detachment, or penetration)


class SupportType(str, Enum):
    """High-level classification of instantaneous multi-limb support state."""
    DOUBLE_STANCE = "double_stance"         # Both feet on ground plane
    SINGLE_STANCE_L = "single_stance_l"     # Left foot support only, right foot free/swing
    SINGLE_STANCE_R = "single_stance_r"     # Right foot support only, left foot free/swing
    HAND_SUPPORT = "hand_support"           # Hand(s) on obstacle or ground
    WALL_FOOT_STANCE = "wall_foot_stance"   # Foot on ground + foot on vertical wall
    LEDGE_HANG = "ledge_hang"               # Hand(s) grasping bar/ledge, body suspended, feet free
    MULTI_SURFACE = "multi_surface"         # Complex contact across multiple non-coplanar surfaces
    FLIGHT = "flight"                       # Zero active contacts (running jump, hurdle, airborne)


# Standard nominal limb local anchor offsets (meters) in bone local coordinate frames:
# - Foot bone (foot.L/R): bone head is ankle joint (Z=0.07 m above ground at rest).
#   Local anchor (0.0, 0.015906, -0.068169) accounts for bone pitch tilt (-13.13 deg) and places
#   contact anchor directly beneath the ankle on the sole at rest ground plane Z=0.0m.
# - Hand bone (hand.L/R): bone head is wrist. Bone length is 0.10 m along +Y.
#   Local anchor (0, 0.050, -0.015) places contact point at palm center.
DEFAULT_LIMB_LOCAL_ANCHORS: Dict[str, Tuple[float, float, float]] = {
    "foot_L": (0.0, 0.015906, -0.068169),
    "foot_R": (0.0, 0.015906, -0.068169),
    "hand_L": (0.0, 0.050, -0.015),
    "hand_R": (0.0, 0.050, -0.015),
    "knee_L": (0.0, 0.000, 0.050),
    "knee_R": (0.0, 0.000, 0.050),
    "elbow_L": (0.0, 0.000, -0.040),
    "elbow_R": (0.0, 0.000, -0.040),
}

# Associated bone names in CharacterArmature
LIMB_TO_BONE_NAME: Dict[str, str] = {
    "foot_L": "foot.L",
    "foot_R": "foot.R",
    "hand_L": "hand.L",
    "hand_R": "hand.R",
    "knee_L": "shin.L",
    "knee_R": "shin.R",
    "elbow_L": "forearm.L",
    "elbow_R": "forearm.R",
}

# Known lowercase legacy keys mapping to canonical public MotionState limb names
KNOWN_LEGACY_LIMB_MAP: Dict[str, str] = {
    "foot_l": "foot_L",
    "foot_r": "foot_R",
    "hand_l": "hand_L",
    "hand_r": "hand_R",
}


# =============================================================================
# 2. Geometric Constraint Checking Result
# =============================================================================

@dataclass(frozen=True)
class GeometricConstraintResult:
    """Quantitative evaluation of a contact's instantaneous geometric compliance.

    Normal distance sign convention:
    - distance_normal > 0: GAP (body anchor is detached/separated from environment surface).
    - distance_normal < 0: PENETRATION (body anchor has penetrated inside the surface).
    - distance_normal == 0: Exact contact alignment.
    """
    is_valid: bool
    total_position_error_m: float
    distance_normal_m: float
    penetration_depth_m: float
    tangential_slip_m: float
    violation_reason: Optional[str] = None
    details: Dict[str, Any] = field(default_factory=dict)
    measured_world_xyz: Optional[Tuple[float, float, float]] = None


# =============================================================================
# 3. Contact Record Data Structure
# =============================================================================

@dataclass
class ContactRecord:
    """Comprehensive multi-limb physical contact specification and state.

    Attributes:
        contact_id: Unique identifier for this contact event (e.g. 'ground_foot_L_001').
        limb: Body contact site ('foot_L', 'foot_R', 'hand_L', 'hand_R', etc.).
        surface_id: Identifier of the environmental surface or obstacle (e.g. 'ground_plane', 'wall_01').
        contact_type: UNILATERAL, GRASP, or FREE.
        lifecycle: CANDIDATE, ESTABLISHED, RELEASED, or BROKEN.
        world_position: World-space target contact point (m), absent for a free limb.
        world_normal: Outward unit normal vector in World Space (pointing out from surface).
        body_local_anchor: Local anchor offset in bone local frame (m).
        env_local_anchor: Optional local anchor offset in environment object space (m).
        env_object_name: Optional Blender object name of the environment obstacle.
        friction_coeff_static: Static friction coefficient mu_s (stored & validated).
        friction_coeff_dynamic: Dynamic friction coefficient mu_d.
        max_allowable_gap_m: Tolerance for normal separation before flagging violation (m).
        max_allowable_penetration_m: Tolerance for surface penetration before flagging violation (m).
        max_allowable_slip_m: Tolerance for tangential drift/slip before flagging violation (m).
        metadata: Extensible property bag for high-level action context.
    """
    contact_id: str
    limb: str
    surface_id: str
    contact_type: ContactType = ContactType.UNILATERAL
    lifecycle: ContactLifecycle = ContactLifecycle.ESTABLISHED
    world_position: Optional[Tuple[float, float, float]] = None
    world_normal: Tuple[float, float, float] = (0.0, 0.0, 1.0)
    body_local_anchor: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    env_local_anchor: Optional[Tuple[float, float, float]] = None
    env_object_name: Optional[str] = None
    friction_coeff_static: float = 0.60
    friction_coeff_dynamic: float = 0.50
    max_allowable_gap_m: float = 0.015          # 15 mm allowable air gap
    max_allowable_penetration_m: float = 0.010  # 10 mm allowable penetration
    max_allowable_slip_m: float = 0.020         # 20 mm allowable tangential slip
    metadata: Dict[str, Any] = field(default_factory=dict)
    last_compliance_result: Optional[GeometricConstraintResult] = None

    def __setattr__(self, name: str, value: Any) -> None:
        # Invalidate compliance verification if lifecycle, contact type, geometric targets, or tolerances change
        if name in (
            "lifecycle",
            "contact_type",
            "world_position",
            "world_normal",
            "body_local_anchor",
            "max_allowable_gap_m",
            "max_allowable_penetration_m",
            "max_allowable_slip_m",
        ):
            if hasattr(self, name) and getattr(self, name) != value:
                super().__setattr__("last_compliance_result", None)
        super().__setattr__(name, value)

    def __post_init__(self):
        # Guarantee normal is strictly unit length
        nx, ny, nz = self.world_normal
        n_len = math.sqrt(nx * nx + ny * ny + nz * nz)
        if n_len < 1e-6:
            self.world_normal = (0.0, 0.0, 1.0)
        else:
            self.world_normal = (nx / n_len, ny / n_len, nz / n_len)

        # Validate friction
        if self.friction_coeff_static < 0.0 or self.friction_coeff_dynamic < 0.0:
            raise ValueError("Friction coefficients must be non-negative")

    @property
    def is_lifecycle_active(self) -> bool:
        """True if contact lifecycle is ESTABLISHED and type is not FREE."""
        return self.lifecycle == ContactLifecycle.ESTABLISHED and self.contact_type != ContactType.FREE

    @property
    def is_effective_support(self) -> bool:
        """True if contact has valid lifecycle AND passed instantaneous geometric compliance check."""
        if not self.is_lifecycle_active or self.world_position is None:
            return False
        if self.last_compliance_result is None:
            # UNVALIDATED: unmeasured contacts cannot be assumed valid!
            return False
        return self.last_compliance_result.is_valid

    @property
    def is_active(self) -> bool:
        """True if contact provides effective physical support (SSOT)."""
        return self.is_effective_support

    def set_compliance_result(self, result: Optional[GeometricConstraintResult]) -> None:
        """Set instantaneous geometric compliance result for this contact record."""
        self.last_compliance_result = result

    def reset_compliance(self) -> None:
        """Reset instantaneous compliance verification to UNVALIDATED (None)."""
        self.last_compliance_result = None

    def update_from_environment_transform(
        self,
        env_matrix_world: Union[Matrix, Sequence[Sequence[float]]],
    ) -> None:
        """Update world_position and world_normal when the environment object moves/rotates."""
        if self.env_local_anchor is None:
            return
        m = Matrix(env_matrix_world) if not isinstance(env_matrix_world, Matrix) else env_matrix_world
        local_p = Vector(self.env_local_anchor)
        world_p = m @ local_p
        self.world_position = (world_p.x, world_p.y, world_p.z)

        # Rotate normal vector via rotation submatrix
        rot_mat = m.to_3x3()
        # Assume initial local normal was aligned or compute via inverse-transpose for non-uniform scale
        local_n = Vector(self.metadata.get("env_local_normal", (0.0, 0.0, 1.0)))
        world_n = (rot_mat @ local_n).normalized()
        self.world_normal = (world_n.x, world_n.y, world_n.z)

    def compute_body_anchor_world_position(
        self,
        bone_matrix_world: Union[Matrix, Sequence[Sequence[float]]],
    ) -> Tuple[float, float, float]:
        """Compute the world-space coordinate of the body contact anchor given bone's world matrix."""
        m = Matrix(bone_matrix_world) if not isinstance(bone_matrix_world, Matrix) else bone_matrix_world
        p_world = m @ Vector(self.body_local_anchor)
        return (p_world.x, p_world.y, p_world.z)

    def check_geometric_compliance(
        self,
        current_body_world_pos: Tuple[float, float, float],
    ) -> GeometricConstraintResult:
        """Evaluate geometric error between current body anchor and environment target surface."""
        if self.contact_type == ContactType.FREE or self.lifecycle == ContactLifecycle.RELEASED:
            return GeometricConstraintResult(
                is_valid=True,
                total_position_error_m=0.0,
                distance_normal_m=0.0,
                penetration_depth_m=0.0,
                tangential_slip_m=0.0,
                measured_world_xyz=tuple(current_body_world_pos),
            )

        if self.world_position is None:
            return GeometricConstraintResult(
                False, float("inf"), float("inf"), 0.0, 0.0,
                violation_reason="MISSING_CONTACT_ANCHOR",
                measured_world_xyz=tuple(current_body_world_pos),
            )
        p_body = Vector(current_body_world_pos)
        p_target = Vector(self.world_position)
        n_surf = Vector(self.world_normal).normalized()

        disp = p_body - p_target
        tot_err = disp.length

        # Normal distance: disp . n (positive = gap away from surface; negative = penetration)
        d_norm = disp.dot(n_surf)
        gap = max(0.0, d_norm)
        penetration = max(0.0, -d_norm)

        # Tangential slip vector: disp - (disp . n) * n
        disp_tangent = disp - d_norm * n_surf
        slip = disp_tangent.length

        is_valid = True
        reason = None

        if self.contact_type == ContactType.UNILATERAL:
            # Unilateral constraint: cannot penetrate surface, cannot have large air gap, slip must be bounded
            if gap > self.max_allowable_gap_m:
                is_valid = False
                reason = f"EXCESSIVE_GAP: {gap * 1000.0:.2f} mm > {self.max_allowable_gap_m * 1000.0:.1f} mm"
            elif penetration > self.max_allowable_penetration_m:
                is_valid = False
                reason = f"EXCESSIVE_PENETRATION: {penetration * 1000.0:.2f} mm > {self.max_allowable_penetration_m * 1000.0:.1f} mm"
            elif slip > self.max_allowable_slip_m:
                is_valid = False
                reason = f"EXCESSIVE_SLIP: {slip * 1000.0:.2f} mm > {self.max_allowable_slip_m * 1000.0:.1f} mm"

        elif self.contact_type == ContactType.GRASP:
            # Bilateral constraint: holds fixed point in 3D (both normal and tangential displacement bounded)
            grasp_tol = max(self.max_allowable_gap_m, self.max_allowable_slip_m)
            if tot_err > grasp_tol:
                is_valid = False
                reason = f"GRASP_DISPLACEMENT: {tot_err * 1000.0:.2f} mm > {grasp_tol * 1000.0:.1f} mm"

        return GeometricConstraintResult(
            is_valid=is_valid,
            total_position_error_m=tot_err,
            distance_normal_m=d_norm,
            penetration_depth_m=penetration,
            tangential_slip_m=slip,
            violation_reason=reason,
            measured_world_xyz=tuple(current_body_world_pos),
        )


# =============================================================================
# 4. Multi-Contact and Support State
# =============================================================================

@dataclass
class MultiContactState:
    """Container representing all limb contacts and global support state at a frame."""
    frame: Optional[int] = None
    time_sec: float = 0.0
    contacts: Dict[str, ContactRecord] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __setattr__(self, name: str, value: Any) -> None:
        # If frame advances on an existing state, reset compliance on all contacts
        if name == "frame" and hasattr(self, "frame") and getattr(self, "frame") != value:
            for c in getattr(self, "contacts", {}).values():
                c.reset_compliance()
        super().__setattr__(name, value)

    @property
    def effective_contacts(self) -> Dict[str, ContactRecord]:
        """Return subset of contacts providing effective physical support (SSOT)."""
        return {k: v for k, v in self.contacts.items() if v.is_effective_support}

    @property
    def active_contacts(self) -> Dict[str, ContactRecord]:
        """Return subset of contacts providing effective physical support (SSOT)."""
        return self.effective_contacts

    @property
    def lifecycle_active_contacts(self) -> Dict[str, ContactRecord]:
        """Return subset of contacts with established lifecycle, regardless of compliance."""
        return {k: v for k, v in self.contacts.items() if v.is_lifecycle_active}

    @property
    def supporting_limbs(self) -> List[str]:
        """List of limb keys currently providing active physical support."""
        return list(self.active_contacts.keys())

    @property
    def active_contact_count(self) -> int:
        """Number of contacts providing effective physical support."""
        return len(self.active_contacts)

    @property
    def is_flight(self) -> bool:
        """True if the character has zero active support contacts (airborne)."""
        return len(self.active_contacts) == 0

    @property
    def support_type(self) -> SupportType:
        """Classify instantaneous support state based on active limbs and surfaces."""
        active = self.active_contacts
        if not active:
            return SupportType.FLIGHT

        has_foot_l = any(k in active for k in ("foot_L", "foot_l"))
        has_foot_r = any(k in active for k in ("foot_R", "foot_r"))
        has_hand_l = any(k in active for k in ("hand_L", "hand_l"))
        has_hand_r = any(k in active for k in ("hand_R", "hand_r"))

        # Ledge hang: hands active with GRASP, feet free
        if (has_hand_l or has_hand_r) and not has_foot_l and not has_foot_r:
            if any(c.contact_type == ContactType.GRASP for c in active.values()):
                return SupportType.LEDGE_HANG
            return SupportType.HAND_SUPPORT

        # Wall + foot stance: check if one contact normal is vertical and another is horizontal
        normals = [Vector(c.world_normal) for c in active.values()]
        has_ground_norm = any(abs(n.z - 1.0) < 0.1 for n in normals)
        has_wall_norm = any(abs(n.z) < 0.2 and (n.x * n.x + n.y * n.y) > 0.8 for n in normals)
        if has_ground_norm and has_wall_norm:
            return SupportType.WALL_FOOT_STANCE

        # Hand touch / vault
        if (has_hand_l or has_hand_r) and (has_foot_l or has_foot_r):
            return SupportType.MULTI_SURFACE

        # Stance configurations
        if has_foot_l and has_foot_r:
            return SupportType.DOUBLE_STANCE
        elif has_foot_l:
            return SupportType.SINGLE_STANCE_L
        elif has_foot_r:
            return SupportType.SINGLE_STANCE_R

        return SupportType.MULTI_SURFACE

    def check_all_contacts(
        self,
        current_limb_positions: Dict[str, Tuple[float, float, float]],
    ) -> Dict[str, GeometricConstraintResult]:
        """Check geometric constraints for all contacts given evaluated limb positions.

        Evaluates geometric compliance, commits the result to each ContactRecord,
        and returns the dictionary of results mapping limb -> GeometricConstraintResult.
        """
        results = {}
        for limb, c in self.contacts.items():
            if limb in current_limb_positions:
                res = c.check_geometric_compliance(current_limb_positions[limb])
            elif c.contact_type == ContactType.FREE or c.lifecycle == ContactLifecycle.RELEASED:
                res = GeometricConstraintResult(True, 0.0, 0.0, 0.0, 0.0)
            else:
                # Deterministic failure for missing limb measurement on non-free/non-released contact
                res = GeometricConstraintResult(
                    is_valid=False,
                    total_position_error_m=float("inf"),
                    distance_normal_m=float("inf"),
                    penetration_depth_m=0.0,
                    tangential_slip_m=0.0,
                    violation_reason=f"MISSING_MEASUREMENT: Limb '{limb}' has no measured position in current_limb_positions",
                    details={"missing_limb": limb},
                )
            c.set_compliance_result(res)
            results[limb] = res
        return results

    def reset_compliance(self) -> None:
        """Reset instantaneous compliance status for all contacts."""
        for c in self.contacts.values():
            c.reset_compliance()

    def get_coplanar_support_polygon(
        self,
        coplanar_tolerance_z: float = 0.03,
        vertical_normal_tol: float = 0.05,
    ) -> Tuple[bool, Optional[List[Tuple[float, float]]]]:
        """Compute the 2D convex hull of active coplanar ground contact points.

        Returns:
            (is_coplanar, polygon_2d_points)
            - If contacts are non-coplanar (e.g. wall contact or hanging), is_coplanar is False
              and polygon is None.
            - If in flight phase, returns (True, []).

        Physical Disclaimer:
            A 2D support polygon defines the geometric boundary of ground contacts;
            it does NOT guarantee dynamic stability (no ZMP, capture point, or balance recovery).
        """
        active = self.active_contacts
        if not active:
            return (True, [])

        # Check coplanarity with horizontal ground
        z_vals = [c.world_position[2] for c in active.values()]
        normals = [c.world_normal for c in active.values()]

        min_z, max_z = min(z_vals), max(z_vals)
        if (max_z - min_z) > coplanar_tolerance_z:
            return (False, None)  # Non-coplanar heights (e.g. one foot on ground, one on ledge/wall)

        for nx, ny, nz in normals:
            if abs(nz - 1.0) > vertical_normal_tol:
                return (False, None)  # Non-vertical surface normal (e.g. vertical wall)

        # Extract 2D ground points (X, Y)
        points_2d = [(c.world_position[0], c.world_position[1]) for c in active.values()]
        hull = _compute_2d_convex_hull(points_2d)
        return (True, hull)


# =============================================================================
# 5. Convex Hull Utility (Monotone Chain Algorithm)
# =============================================================================

def _compute_2d_convex_hull(points: Sequence[Tuple[float, float]]) -> List[Tuple[float, float]]:
    """Compute 2D convex hull of points in Counter-Clockwise order (Monotone Chain algorithm)."""
    pts = sorted(set((round(p[0], 6), round(p[1], 6)) for p in points))
    if len(pts) <= 2:
        return list(pts)

    def cross(o: Tuple[float, float], a: Tuple[float, float], b: Tuple[float, float]) -> float:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: List[Tuple[float, float]] = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 1e-9:
            lower.pop()
        lower.append(p)

    upper: List[Tuple[float, float]] = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 1e-9:
            upper.pop()
        upper.append(p)

    return lower[:-1] + upper[:-1]


# =============================================================================
# 6. Adapter & Compatibility Helpers
# =============================================================================

def contact_record_to_legacy_contact_point(record: ContactRecord) -> ContactPointState:
    """Convert a modern ContactRecord to a legacy ContactPointState for MotionState compatibility."""
    is_effective = record.is_effective_support
    phase = "stance" if is_effective else "swing"
    target = (record.world_position
              if record.contact_type != ContactType.FREE and record.lifecycle != ContactLifecycle.RELEASED
              else None)
    result = record.last_compliance_result
    measured = result.measured_world_xyz if result is not None else None
    return ContactPointState(
        limb=record.limb,
        phase=phase,
        is_locked=is_effective,
        contact_world_xyz=target,
        current_world_xyz=measured,
        surface_normal=record.world_normal if target is not None else None,
        drift_m=result.total_position_error_m if target is not None and measured is not None else None,
        lifecycle=record.lifecycle.value,
        contact_type=record.contact_type.value,
        geometric_compliance=record.metadata.get(
            "legacy_geometric_compliance",
            result.is_valid if target is not None and result is not None else None,
        ),
        is_reachable=record.metadata.get("is_reachable"),
        strictly_in_reach=record.metadata.get("strictly_in_reach"),
        hip_to_target_dist=record.metadata.get("hip_to_target_dist"),
        target_rotation_deg=record.metadata.get("target_rotation_deg"),
        ankle_target_world_xyz=record.metadata.get("ankle_target_world_xyz"),
        actual_ankle_world_xyz=record.metadata.get("actual_ankle_world_xyz"),
        knee_pole_world_xyz=record.metadata.get("knee_pole_world_xyz"),
        ik_error_m=record.metadata.get("ik_error_m"),
    )


def legacy_contact_point_to_contact_record(
    legacy: ContactPointState,
    contact_id: Optional[str] = None,
    surface_id: str = "ground_plane",
) -> ContactRecord:
    """Convert a legacy ContactPointState to a full ContactRecord."""
    has_target = legacy.contact_world_xyz is not None
    if legacy.is_locked and not has_target:
        raise ValueError(f"Locked contact '{legacy.limb}' has no physical anchor")
    c_type = (ContactType(legacy.contact_type) if legacy.contact_type is not None else
              ContactType.UNILATERAL if has_target else ContactType.FREE)
    c_life = (ContactLifecycle(legacy.lifecycle) if legacy.lifecycle is not None else
              ContactLifecycle.ESTABLISHED if legacy.is_locked else
              ContactLifecycle.BROKEN if has_target and legacy.geometric_compliance is False else
              ContactLifecycle.CANDIDATE if has_target else ContactLifecycle.RELEASED)
    cid = contact_id or f"{surface_id}_{legacy.limb}"
    anchor = DEFAULT_LIMB_LOCAL_ANCHORS.get(legacy.limb, (0.0, 0.0, 0.0))
    record = ContactRecord(
        contact_id=cid,
        limb=legacy.limb,
        surface_id=surface_id,
        contact_type=c_type,
        lifecycle=c_life,
        world_position=legacy.contact_world_xyz,
        world_normal=legacy.surface_normal if legacy.surface_normal is not None else WORLD_UP_AXIS,
        body_local_anchor=anchor,
    )
    for field_name in ("is_reachable", "strictly_in_reach", "hip_to_target_dist", "target_rotation_deg",
                       "ankle_target_world_xyz", "actual_ankle_world_xyz", "knee_pole_world_xyz", "ik_error_m"):
        record.metadata[field_name] = getattr(legacy, field_name)
    record.metadata["legacy_geometric_compliance"] = legacy.geometric_compliance
    if legacy.current_world_xyz is not None:
        geometry = record.check_geometric_compliance(legacy.current_world_xyz)
        record.set_compliance_result(replace(
            geometry,
            is_valid=legacy.geometric_compliance is True and geometry.is_valid,
            total_position_error_m=legacy.drift_m if legacy.drift_m is not None else geometry.total_position_error_m,
        ))
    return record


def enrich_motion_state_with_contacts(
    motion_state: MotionState,
    multi_contact: MultiContactState,
) -> MotionState:
    """Publish the current contact results, including absent targets and measurements."""
    legacy_contacts: Dict[str, ContactPointState] = {}
    for limb, rec in multi_contact.contacts.items():
        canonical_limb = KNOWN_LEGACY_LIMB_MAP.get(limb, limb)
        if canonical_limb in legacy_contacts:
            raise ValueError(
                f"Conflicting contact input for canonical limb '{canonical_limb}': "
                f"attempted to register '{limb}' but '{canonical_limb}' is already present in contacts."
            )
        legacy_contacts[canonical_limb] = contact_record_to_legacy_contact_point(rec)

    is_flight = multi_contact.is_flight
    support_str = multi_contact.support_type.value

    updated_params = dict(motion_state.params)
    updated_params["support_type"] = support_str
    updated_params["supporting_limbs"] = multi_contact.supporting_limbs
    updated_params["active_contact_count"] = multi_contact.active_contact_count

    is_coplanar, poly = multi_contact.get_coplanar_support_polygon()
    if is_coplanar and poly is not None:
        updated_params["support_polygon_2d"] = poly
        updated_params["is_support_coplanar"] = True
    else:
        updated_params["support_polygon_2d"] = None
        updated_params["is_support_coplanar"] = False

    return motion_state.clone_with(
        contacts=legacy_contacts,
        is_airborne=is_flight,
        params=updated_params,
    )


# =============================================================================
# 7. Environment Geometry Generator & Evaluator
# =============================================================================

@dataclass
class EnvironmentalSurface:
    """Explicit geometry description of a physical environment surface/obstacle."""
    surface_id: str
    surface_type: str                   # 'ground', 'wall', 'box_top', 'ledge_bar'
    center_world: Tuple[float, float, float]
    normal_world: Tuple[float, float, float]
    dimensions: Tuple[float, float, float] = (1.0, 1.0, 1.0) # Length, Width, Height
    friction_static: float = 0.60
    friction_dynamic: float = 0.50


# [INTRODUCED 2026-11-28T13:57:00+08:00]
# FUNCTION: compute_hand_target_from_surface
# PURPOSE: Statelessly convert a validated mesh SurfaceQueryResult and world tangent hint into (wrist_world_xyz, hand_rotation_deg) via DEFAULT_LIMB_LOCAL_ANCHORS and mathutils basis construction, without mutating inputs, accessing bpy, or checking IK/ROM/reachability.
# REASON: TASK 7B-2 — Implement geometric conversion from acquired environmental surface targets to hand IK wrist position and 3D world XYZ Euler orientation.
def compute_hand_target_from_surface(
    side: str,
    surface: SurfaceQueryResult,
    tangent_hint_world: Tuple[float, float, float],
) -> Tuple[
    Tuple[float, float, float],
    Tuple[float, float, float],
]:
    """Convert an environmental mesh surface target into (wrist_world_xyz, hand_rotation_deg).

    Stateless geometric transform using ``DEFAULT_LIMB_LOCAL_ANCHORS`` and ``mathutils``:
    - Local +Z aligns with outward ``surface.surface_normal_world``.
    - Local +Y aligns with projected ``tangent_hint_world`` on the surface tangent plane.
    - Local +X = ``y_axis.cross(z_axis)`` forming a right-handed SO(3) frame.
    - Wrist origin solves ``wrist_world = surface_point - R @ local_anchor``.

    Does not touch bpy scenes, write bone poses, create ContactRecord instances,
    or claim IK reachability / ROM feasibility.
    """
    # 1. Validate side strictly ('L' or 'R' only)
    if not isinstance(side, str) or side not in ("L", "R"):
        raise ValueError(f"Invalid hand side {side!r}; expected strictly 'L' or 'R'")

    # 2. Validate surface is a valid and successful SurfaceQueryResult
    if not isinstance(surface, SurfaceQueryResult):
        raise TypeError(f"surface must be SurfaceQueryResult, got {type(surface).__name__}")
    if surface.success is not True:
        raise ValueError(
            f"surface query must succeed (success={surface.success!r}, error_reason={surface.error_reason!r})"
        )

    # 3. Require source_type == 'mesh' and authoritative 'mesh:<object_name>:<polygon_index>' format
    # [INTRODUCED 2026-11-28T14:07:00+08:00]
    # FUNCTION: compute_hand_target_from_surface.validate_mesh_surface_id_and_tangent_precision
    # PURPOSE: Validate strict `mesh:<object_name>:<polygon_index>` identity via `rpartition(":")` (allowing colons in object name, requiring non-negative ASCII integer polygon index) and perform normal/tangent normalization and tangent-plane projection in IEEE-754 float64 using `math.hypot`, `math.fsum`, and max-abs scaling without a `1e-6` pre-normalization length cutoff.
    # REASON: TASK 7B-2 BUG-01 / BUG-02 — Fix mesh identity edge-case acceptance and preserve float64 precision across large/small tangent scales and near-degenerate projections.
    if surface.source_type != "mesh":
        raise ValueError(f"surface.source_type must be 'mesh', got {surface.source_type!r}")
    if not isinstance(surface.surface_id, str) or not surface.surface_id.startswith("mesh:"):
        raise ValueError(
            f"surface.surface_id must start with 'mesh:', got {surface.surface_id!r}"
        )
    sid_rest = surface.surface_id[len("mesh:"):]
    obj_name_part, colon_sep, poly_idx_part = sid_rest.rpartition(":")
    if (
        not colon_sep
        or not obj_name_part.strip()
        or not poly_idx_part
        or not (poly_idx_part.isascii() and poly_idx_part.isdigit())
    ):
        raise ValueError(
            f"surface.surface_id must match 'mesh:<object_name>:<polygon_index>' with non-empty "
            f"object name and non-negative ASCII integer polygon index, got {surface.surface_id!r}"
        )

    # 4. Validate 3D dimensionality, numeric type, and finiteness in Python float64 precision
    parsed_xyz: List[Tuple[float, float, float]] = []
    for vec_name, vec_raw in (
        ("surface.contact_point_world", surface.contact_point_world),
        ("surface.surface_normal_world", surface.surface_normal_world),
        ("tangent_hint_world", tangent_hint_world),
    ):
        if (
            isinstance(vec_raw, (str, bytes, dict))
            or not hasattr(vec_raw, "__len__")
            or not hasattr(vec_raw, "__getitem__")
        ):
            raise TypeError(
                f"'{vec_name}' must be a 3-element sequence of finite numbers, got {type(vec_raw).__name__}"
            )
        if len(vec_raw) != 3:
            raise ValueError(f"'{vec_name}' must have exactly 3 components, got {len(vec_raw)}: {vec_raw!r}")
        coords: List[float] = []
        for idx, comp in enumerate(vec_raw):
            if isinstance(comp, bool) or not isinstance(comp, (int, float)):
                raise TypeError(
                    f"'{vec_name}[{idx}]' must be a real number, got {type(comp).__name__}: {comp!r}"
                )
            f_comp = float(comp)
            if not math.isfinite(f_comp):
                raise ValueError(f"'{vec_name}[{idx}]' must be finite, got {comp!r}")
            coords.append(f_comp)
        parsed_xyz.append((coords[0], coords[1], coords[2]))
    surface_point_xyz, normal_xyz, tangent_xyz = parsed_xyz

    # 5. Validate environment normal unit length within 1e-6 and normalize in float64
    nx, ny, nz = normal_xyz
    normal_len = math.hypot(nx, ny, nz)
    if not math.isfinite(normal_len) or normal_len <= 0.0 or abs(normal_len - 1.0) > 1e-6:
        raise ValueError(
            f"surface.surface_normal_world must be unit length within 1e-6, got length={normal_len!r}"
        )
    ux_n = nx / normal_len
    uy_n = ny / normal_len
    uz_n = nz / normal_len

    # 6. Normalize non-zero tangent hint in float64 with max-abs component scaling (no 1e-6 raw length cutoff)
    tx_raw, ty_raw, tz_raw = tangent_xyz
    t_max_abs = max(abs(tx_raw), abs(ty_raw), abs(tz_raw))
    if not math.isfinite(t_max_abs) or t_max_abs == 0.0:
        raise ValueError("tangent_hint_world must be non-zero")
    tx_scaled = tx_raw / t_max_abs
    ty_scaled = ty_raw / t_max_abs
    tz_scaled = tz_raw / t_max_abs
    t_scaled_len = math.hypot(tx_scaled, ty_scaled, tz_scaled)
    if not math.isfinite(t_scaled_len) or t_scaled_len == 0.0:
        raise ValueError("tangent_hint_world could not be normalized")
    tx_u = tx_scaled / t_scaled_len
    ty_u = ty_scaled / t_scaled_len
    tz_u = tz_scaled / t_scaled_len

    # 7-8. Project unit tangent hint onto tangent plane in float64 and reject projected length <= 1e-6
    dot_tn = math.fsum((tx_u * ux_n, ty_u * uy_n, tz_u * uz_n))
    px = math.fsum((tx_u, -dot_tn * ux_n))
    py = math.fsum((ty_u, -dot_tn * uy_n))
    pz = math.fsum((tz_u, -dot_tn * uz_n))
    tangent_proj_len = math.hypot(px, py, pz)
    if not math.isfinite(tangent_proj_len) or tangent_proj_len <= 1e-6:
        raise ValueError(
            f"tangent_hint_world is parallel or near-degenerate with surface normal "
            f"(projected length={tangent_proj_len!r} <= 1e-6)"
        )
    tx_dir = px / tangent_proj_len
    ty_dir = py / tangent_proj_len
    tz_dir = pz / tangent_proj_len

    # Convert validated surface point and float64-normalized axes to mathutils.Vector
    surface_point = Vector(surface_point_xyz)
    normal = Vector((ux_n, uy_n, uz_n))
    tangent = Vector((tx_dir, ty_dir, tz_dir))

    # 9. Construct right-handed orthonormal basis using mathutils
    z_axis = normal
    y_axis = tangent
    x_axis_raw = y_axis.cross(z_axis)
    if not math.isfinite(x_axis_raw.length) or x_axis_raw.length <= 1e-6:
        raise ValueError("Degenerate cross product while constructing hand orientation basis")
    x_axis = x_axis_raw.normalized()
    y_axis = z_axis.cross(x_axis).normalized()

    # 10. Assemble 3x3 rotation matrix with [x_axis, y_axis, z_axis] as column vectors
    rotation_matrix = Matrix((
        (x_axis.x, y_axis.x, z_axis.x),
        (x_axis.y, y_axis.y, z_axis.y),
        (x_axis.z, y_axis.z, z_axis.z),
    ))

    # 11-12. Read hand palm local anchor and solve wrist world coordinate
    local_anchor = Vector(DEFAULT_LIMB_LOCAL_ANCHORS[f"hand_{side}"])
    wrist_world = surface_point - (rotation_matrix @ local_anchor)

    # 13. Convert rotation matrix to 'XYZ' Euler angles in degrees via mathutils
    euler_rad = rotation_matrix.to_euler("XYZ")
    hand_rotation_deg = (
        math.degrees(euler_rad.x),
        math.degrees(euler_rad.y),
        math.degrees(euler_rad.z),
    )

    # 14-15. Validate finiteness of derived outputs and return independent 3-tuples
    wrist_world_xyz = (
        float(wrist_world.x),
        float(wrist_world.y),
        float(wrist_world.z),
    )
    if not (
        all(math.isfinite(c) for c in wrist_world_xyz)
        and all(math.isfinite(a) for a in hand_rotation_deg)
    ):
        raise ValueError("Derived hand target position or orientation contains non-finite values")
    return (wrist_world_xyz, hand_rotation_deg)


def evaluate_limb_contacts_from_armature(
    armature_obj: bpy.types.Object,
    surfaces: Sequence[EnvironmentalSurface],
    active_limb_targets: Dict[str, Dict[str, Any]],
) -> MultiContactState:
    """Build contact records from the supplied targets for subsequent geometry validation."""
    contacts: Dict[str, ContactRecord] = {}

    for limb, spec in active_limb_targets.items():
        anchor_local = spec.get("local_anchor", DEFAULT_LIMB_LOCAL_ANCHORS.get(limb, (0.0, 0.0, 0.0)))

        # The target comes from the environment. Real measurements arrive through check_all_contacts.
        surface_id = spec.get("surface_id", "ground")
        target_pos = spec.get("target_world")
        target_normal = spec.get("normal_world", (0.0, 0.0, 1.0))
        c_type = spec.get("contact_type", ContactType.UNILATERAL)
        c_life = spec.get("lifecycle", ContactLifecycle.ESTABLISHED)

        if limb in ("foot_L", "foot_R", "foot_l", "foot_r") and c_type == ContactType.FREE:
            target_pos = None
        rec = ContactRecord(
            contact_id=f"{surface_id}_{limb}",
            limb=limb,
            surface_id=surface_id,
            contact_type=c_type,
            lifecycle=c_life,
            world_position=target_pos,
            world_normal=target_normal,
            body_local_anchor=anchor_local,
            friction_coeff_static=spec.get("friction_static", 0.60),
            friction_coeff_dynamic=spec.get("friction_dynamic", 0.50),
        )
        contacts[limb] = rec

    return MultiContactState(contacts=contacts)


# [INTRODUCED 2026-12-03T22:29:30+08:00] TASK: Bridge拆分 / 2
# FUNCTION: prepare_frame_contacts
# SOURCE: KinematicBridgeExecutor.execute_frame
# PURPOSE: Resolve frame-local contact targets and surfaces before motion execution.
# REASON: Move existing contact preparation into its owner while Bridge retains dispatch.
def prepare_frame_contacts(
    planned: KinematicPlannedPose,
    last_multi_contact: Optional[MultiContactState],
    surfaces: Optional[Sequence[EnvironmentalSurface]],
    dynamics_enabled: bool,
    enable_environment_friction: bool,
    environment: EnvironmentQuery,
    armature_obj: bpy.types.Object,
    joint_model: JointModel,
    frame_resources: Dict[str, Any],
) -> Tuple[KinematicPlannedPose, Dict[str, Dict[str, Any]], List[EnvironmentalSurface]]:
    committed_contacts = last_multi_contact.effective_contacts if last_multi_contact else {}
    surfaces = list(surfaces) if surfaces else []
    use_environment_friction = dynamics_enabled and enable_environment_friction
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
                    armature_obj, limb[-1], joint_model=joint_model, frame_resources=frame_resources,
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
            query = environment.query_ground_support_at(point[0], point[1])
        else:
            query = environment.query_surface_at_point(point, max_distance=0.015)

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
        # [UPDATED 2026-12-04T00:08:03+08:00] TASK 7-2
        # Dynamics uses the current surface friction while preserving the committed anchor.
        if previous is not None:
            anchor = previous.world_position
        else:
            anchor = query.contact_point_world
        if previous is not None and not dynamics_enabled:
            friction_s = previous.friction_coeff_static
            friction_d = previous.friction_coeff_dynamic
        else:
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
    return effective_planned, active_limb_targets, surfaces


# [INTRODUCED 2026-12-04T00:08:03+08:00] TASK 7-2
# FUNCTION: refresh_source_contacts
# PURPOSE: Reconfirm interval force sources at the observed start of the interval.
# REASON: Keep released or stale historical geometry from supplying an invalid force.
def refresh_source_contacts(
    last_multi_contact: MultiContactState,
    observed_pose: BodyPoseSnapshot,
    active_limb_targets: Mapping[str, Mapping[str, Any]],
    environment: EnvironmentQuery,
    enable_environment_friction: bool,
) -> MultiContactState:
    """Build a frame-local set of physical force sources from historical contacts."""
    refreshed = MultiContactState(
        frame=last_multi_contact.frame,
        time_sec=last_multi_contact.time_sec,
        metadata=deepcopy(last_multi_contact.metadata),
    )
    # [UPDATED 2026-12-10T16:32:51+08:00]
    # TASK: FB-F05-1
    # FUNCTION: refresh_source_contacts source feedback
    # PURPOSE: Record refresh exclusions and target release requests for this source frame.
    # REASON: Planned release and invalid source support describe different time endpoints.
    invalidations: List[Dict[str, Any]] = []
    release_requests: List[Dict[str, Any]] = []
    refreshed.metadata["source_contact_invalidations"] = invalidations
    refreshed.metadata["source_contact_release_requests"] = release_requests

    matrices = observed_pose.bone_world_matrices or {}
    for limb, previous in last_multi_contact.effective_contacts.items():
        identity = {
            "contact_id": previous.contact_id,
            "limb": limb,
            "source_surface_id": previous.surface_id,
            "source_frame": last_multi_contact.frame,
        }
        prepared = active_limb_targets.get(limb)
        if prepared is not None and prepared.get("lifecycle") == ContactLifecycle.RELEASED:
            release_requests.append(identity)

        bone_world = matrices.get(LIMB_TO_BONE_NAME[limb])
        if bone_world is None:
            invalidations.append({**identity, "reason": "missing_bone_world_matrix"})
            continue
        measured_anchor = tuple(Matrix(bone_world) @ Vector(previous.body_local_anchor))
        if not all(math.isfinite(component) for component in measured_anchor):
            invalidations.append({**identity, "reason": "invalid_measured_anchor"})
            continue

        if prepared is not None and prepared.get("contact_id") == previous.contact_id:
            surface_id = prepared["surface_id"]
            anchor = prepared["target_world"]
            if surface_id != previous.surface_id:
                invalidations.append({
                    **identity, "reason": "surface_identity_mismatch", "observed_surface_id": surface_id,
                })
                continue
            if not math.dist(anchor, previous.world_position) <= 1e-5:
                invalidations.append({**identity, "reason": "anchor_mismatch"})
                continue
            normal = prepared["normal_world"]
            allows_support = prepared["allows_regular_support"]
            friction_static = prepared["friction_static"]
            friction_dynamic = prepared["friction_dynamic"]
        else:
            # A planned release has no target contact query to reuse.
            point = previous.world_position
            is_foot = limb.startswith("foot")
            query = (
                environment.query_ground_support_at(point[0], point[1])
                if is_foot else environment.query_surface_at_point(point, max_distance=0.015)
            )
            if not query.success:
                invalidations.append({
                    **identity, "reason": "environment_query_failed", "environment_error_reason": query.error_reason,
                })
                continue
            if query.surface_id == "default_ground" and query.source_type not in ("default", "analytical"):
                invalidations.append({
                    **identity, "reason": "environment_unverified_surface",
                    "observed_surface_id": query.surface_id, "environment_source_type": query.source_type,
                })
                continue
            surface_id = query.surface_id
            anchor = query.contact_point_world
            normal = query.surface_normal_world
            allows_support = query.allows_regular_support
            distance = query.signed_distance
            if (
                any(
                    not isinstance(vector, Sequence) or isinstance(vector, (str, bytes, bytearray))
                    or len(vector) != 3 or any(
                        isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value)
                        for value in vector
                    )
                    for vector in (anchor, normal)
                )
                or abs(math.hypot(*normal) - 1.0) > 1e-6
                or isinstance(distance, bool) or not isinstance(distance, Real) or not math.isfinite(distance)
                or type(allows_support) is not bool
            ):
                raise ValueError(f"{limb} environment returned invalid source contact geometry")
            if is_foot and not allows_support:
                invalidations.append({**identity, "reason": "environment_support_disallowed"})
                continue
            if not is_foot and (abs(distance) > 0.015 or math.dist(point, anchor) > 0.015):
                invalidations.append({**identity, "reason": "attachment_outside_source_query_range"})
                continue
            if surface_id != previous.surface_id:
                invalidations.append({
                    **identity, "reason": "surface_identity_mismatch", "observed_surface_id": surface_id,
                })
                continue
            if not math.dist(anchor, previous.world_position) <= 1e-5:
                invalidations.append({**identity, "reason": "anchor_mismatch"})
                continue
            friction_static = query.friction_coeff if enable_environment_friction else 0.0
            if (
                isinstance(friction_static, bool) or not isinstance(friction_static, Real)
                or not math.isfinite(friction_static) or friction_static < 0.0
            ):
                raise ValueError(f"{limb} environment friction_coeff must be finite and non-negative")
            friction_dynamic = max(0.0, friction_static - 0.10)

        record = replace(
            previous,
            world_normal=tuple(normal),
            friction_coeff_static=friction_static,
            friction_coeff_dynamic=friction_dynamic,
            metadata=deepcopy(previous.metadata),
            last_compliance_result=None,
        )
        record.metadata["allows_regular_support"] = allows_support
        compliance = record.check_geometric_compliance(measured_anchor)
        record.set_compliance_result(compliance)
        if record.is_effective_support:
            refreshed.contacts[limb] = record
        else:
            invalidations.append({
                **identity, "reason": "geometry_noncompliant", "violation_reason": compliance.violation_reason,
            })
    return refreshed


# [INTRODUCED 2026-12-03T22:29:30+08:00] TASK: Bridge拆分 / 2
# FUNCTION: confirm_frame_contacts
# SOURCE: KinematicBridgeExecutor._prepare_frame_result
# PURPOSE: Confirm executed contacts against existing targets and collect compliance feedback.
# REASON: Keep measured contact validation in the contact model before frame publication.
def confirm_frame_contacts(
    armature_obj: bpy.types.Object,
    planned: KinematicPlannedPose,
    reference_planned: KinematicPlannedPose,
    frame: int,
    time_sec: float,
    dynamics_enabled: bool,
    active_limb_targets: Dict[str, Dict[str, Any]],
    surfaces: Sequence[EnvironmentalSurface],
    joint_model: JointModel,
    frame_resources: Dict[str, Any],
    last_multi_contact: Optional[MultiContactState],
    end_effectors: Mapping[str, EndEffectorFeedback],
    unmet: List[UnmetConstraint],
) -> Tuple[
    MultiContactState, Dict[str, GeometricConstraintResult], Dict[str, ContactRecord], Dict[str, bool],
]:
    from src.motion.whole_body_controller import UnmetConstraint

    # [INTRODUCED 2026-12-02T14:46:31+08:00]
    # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
    # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
    # PURPOSE: Measure the executed soles and palms against the contacts supplied to the solver.
    # REASON: Validate and promote tentative contacts using evaluated bone transforms without querying new anchors.
    evaluated_arm = armature_obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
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
                armature_obj, limb[-1], joint_model=joint_model, frame_resources=frame_resources,
            )
            if (not lock["is_locked"] or lock["contact_world"] is None
                    or not math.dist(lock["contact_world"], target["target_world"]) <= 1e-5):
                raise ValueError(f"ARTICULATED_LOCK_CONFLICT: {limb} executed location differs from its resolved anchor")

    if dynamics_enabled:
        for target in active_limb_targets.values():
            target.setdefault("friction_static", 0.0)
            target.setdefault("friction_dynamic", 0.0)

    multi_contact = evaluate_limb_contacts_from_armature(
        armature_obj=armature_obj,
        surfaces=surfaces,
        active_limb_targets=active_limb_targets,
    )

    multi_contact.frame = frame
    multi_contact.time_sec = time_sec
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
        feedback = end_effectors.get(limb)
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
    if last_multi_contact is not None:
        previous_contacts = last_multi_contact.effective_contacts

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
    return multi_contact, contact_geom_errors, effective_contacts, contacts_override
