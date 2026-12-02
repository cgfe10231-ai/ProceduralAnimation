"""Joint Degrees of Freedom (DOF) and Range of Motion (ROM) Constraint System (Task 6F-C).

Physics-constraint-assisted procedural animation: establishes a unified, configurable
Joint Model for anatomical joints of the 19-bone humanoid character rig.

Features:
- Configurable joint limits with biomechanical literature citations (Kapandji, Winter, AAOS).
- Supports independent 1-DOF, 2-DOF, and 3-DOF joints with coordinate convention documentation.
- Handles Euler wrap-around / +/-180 deg jump protection and multi-axis compound cone limits.
- Symmetrical lateral mirroring (L/R) with independent override support.
- Non-destructive `validate` interface reporting detailed violations.
- Precise `project`/`clamp` interface reporting all applied modifications.
- Evaluates both FK Euler poses and evaluated IK bone rotation transforms.
- Explicitly documents that `root` and `pelvis` are floating base frames rather than anatomical joints.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from numbers import Real
from typing import Dict, List, Mapping, Optional, Sequence, Set, Tuple, Union

import bpy
from mathutils import Euler, Matrix, Vector

from src.rig.builder import BONE_HIERARCHY


ROM_CANDIDATE_TOLERANCE_RAD = 1e-7
ROM_MEASUREMENT_TOLERANCE_DEG = 0.01
ROM_NONINDEPENDENT_MEASUREMENT_SLACK_DEG = 2.0


# =============================================================================
# Mathematical Helpers
# =============================================================================

def normalize_angle_rad(angle: float) -> float:
    """Normalize an angle in radians to the principal interval (-pi, +pi].

    Prevents Euler wrap-around / +/-180 deg jump artifacts during boundary comparison.
    """
    two_pi = 2.0 * math.pi
    a = (angle + math.pi) % two_pi
    if a < 0.0:
        a += two_pi
    return a - math.pi


def normalize_angle_deg(angle: float) -> float:
    """Normalize an angle in degrees to the principal interval (-180, +180]."""
    a = (angle + 180.0) % 360.0
    if a < 0.0:
        a += 360.0
    return a - 180.0


# =============================================================================
# Enums and Violation / Modification Reporting Structures
# =============================================================================

class ConstraintMode(Enum):
    """Mathematical constraint formulation applied to a joint."""
    BOX_EULER = "box_euler"           # Independent clamping along each allowed axis
    ELLIPTICAL_CONE = "elliptical_cone" # Compound 2D swing cone (X, Z) + axial twist (Y)
    HINGE_1D = "hinge_1d"             # Primary hinge constraint; independent axes come from allowed_dofs


@dataclass(frozen=True)
class AxisViolation:
    """Details of a single-axis ROM violation."""
    axis: str               # "X", "Y", or "Z"
    requested_deg: float    # Requested angle in degrees (normalized)
    limit_min_deg: float    # Lower bound in degrees
    limit_max_deg: float    # Upper bound in degrees
    excess_deg: float       # Positive magnitude of the violation in degrees


@dataclass(frozen=True)
class JointViolation:
    """Comprehensive violation information for a single joint."""
    joint_id: str
    bone_name: str
    axis_violations: Tuple[AxisViolation, ...] = ()
    compound_violation_deg: Optional[float] = None
    compound_limit_deg: Optional[float] = None
    compound_requested_deg: Optional[float] = None
    disallowed_dof_violations: Tuple[str, ...] = ()

    @property
    def has_violations(self) -> bool:
        return bool(self.axis_violations or self.compound_violation_deg or self.disallowed_dof_violations)

    @property
    def max_excess_deg(self) -> float:
        excesses = [v.excess_deg for v in self.axis_violations]
        if self.compound_violation_deg is not None:
            excesses.append(self.compound_violation_deg)
        return max(excesses) if excesses else 0.0


@dataclass(frozen=True)
class JointValidationResult:
    """Result of checking a whole-body or multi-joint pose against ROM limits."""
    is_valid: bool
    violations: Dict[str, JointViolation] = field(default_factory=dict)
    max_excess_deg: float = 0.0

    def summary(self) -> str:
        if self.is_valid:
            return "All joints comply with ROM specifications (0 violations)."
        lines = [f"ROM Violations detected on {len(self.violations)} joint(s) (max excess: {self.max_excess_deg:.2f} deg):"]
        for b_name, viol in self.violations.items():
            details = []
            for av in viol.axis_violations:
                details.append(f"Axis {av.axis}: req={av.requested_deg:+.1f} deg out of [{av.limit_min_deg:+.1f}, {av.limit_max_deg:+.1f}] by {av.excess_deg:.1f} deg")
            if viol.compound_violation_deg is not None:
                details.append(f"Compound swing: req={viol.compound_requested_deg:.1f} deg > limit {viol.compound_limit_deg:.1f} deg by {viol.compound_violation_deg:.1f} deg")
            if viol.disallowed_dof_violations:
                details.append(f"Disallowed DOFs: {', '.join(viol.disallowed_dof_violations)}")
            lines.append(f"  - {b_name} ({viol.joint_id}): {'; '.join(details)}")
        return "\n".join(lines)


@dataclass(frozen=True)
class AxisModification:
    """Details of modification applied to a single axis during projection/clamping."""
    axis: str
    original_deg: float
    clamped_deg: float
    delta_deg: float


@dataclass(frozen=True)
class JointModification:
    """Details of modification applied to a joint."""
    joint_id: str
    bone_name: str
    modifications: Tuple[AxisModification, ...] = ()
    compound_adjusted: bool = False

    @property
    def max_delta_deg(self) -> float:
        return max((abs(m.delta_deg) for m in self.modifications), default=0.0)


@dataclass(frozen=True)
class JointClampResult:
    """Result of projecting/clamping an out-of-range pose back into the ROM boundary."""
    clamped_rotations_deg: Dict[str, Tuple[float, float, float]]
    clamped_rotations_rad: Dict[str, Tuple[float, float, float]]
    modifications: Dict[str, JointModification] = field(default_factory=dict)
    max_adjustment_deg: float = 0.0
    is_modified: bool = False

    def summary(self) -> str:
        if not self.is_modified:
            return "No joints required adjustment (pose is fully within ROM)."
        lines = [f"Adjusted {len(self.modifications)} joint(s) to ROM boundaries (max adjustment: {self.max_adjustment_deg:.2f} deg):"]
        for b_name, mod in self.modifications.items():
            axis_strs = [f"{m.axis}: {m.original_deg:+.1f}->{m.clamped_deg:+.1f} (delta={m.delta_deg:+.1f} deg)" for m in mod.modifications]
            lines.append(f"  - {b_name} ({mod.joint_id}): {', '.join(axis_strs)}")
        return "\n".join(lines)


# =============================================================================
# Joint Specification Data Class
# =============================================================================

@dataclass(frozen=True)
class JointLimitSpec:
    """Specification of a single anatomical joint's local degrees of freedom and ROM limits.

    Coordinates & Units:
    - Angles stored internally in radians; constructor accepts degrees.
    - The rest bone frame sets +Y from head to tail, +Z from the projected
      roll-alignment vector, and +X = +Y cross +Z.
    - The axial chain has +X right, +Y up, and +Z backward. Upper arms, forearms,
      hands, thighs, and shins have +X right, +Y down, and +Z forward.
    - The shoulders point outward on local +Y and up on local +Z. Local +X
      points forward on the left and backward on the right. Feet have +X right
      and local +Y pointing forward and down along the foot.
    """
    joint_id: str
    bone_name: str
    allowed_dofs: Tuple[str, ...]                   # Independent anatomical axes; other axes are nominally zero.
    constraint_mode: ConstraintMode                # Constraint formulation, independent of axis selection.
    min_deg: Tuple[float, float, float]             # (min_X, min_Y, min_Z) in degrees
    max_deg: Tuple[float, float, float]             # (max_X, max_Y, max_Z) in degrees
    compound_cone_max_deg: Optional[float] = None   # Elliptical/spherical swing cone limit in deg
    preferred_deg: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    local_axis_description: str = ""
    source: str = "Kapandji / Winter / Biomechanical Standard"
    engineering_notes: str = ""

    # Pre-calculated radian representations for zero-overhead evaluation
    min_rad: Tuple[float, float, float] = field(init=False)
    max_rad: Tuple[float, float, float] = field(init=False)
    compound_cone_max_rad: Optional[float] = field(init=False)
    preferred_rad: Tuple[float, float, float] = field(init=False)

    def __post_init__(self) -> None:
        # [INTRODUCED 2026-12-02T20:10:28+08:00]
        # TASK: 全身统一架构收敛 / 3-7
        # FUNCTION: JointLimitSpec.__post_init__
        # PURPOSE: Validate the joint specification before generating the radian caches.
        # REASON: Ensure the stored limits and reference pose describe a feasible nominal configuration.
        identity = f"Joint {self.joint_id!r} ({self.bone_name!r})"
        for field_name in ("joint_id", "bone_name"):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{identity}: {field_name} must be a non-blank string")

        axes = ("X", "Y", "Z")
        if not isinstance(self.allowed_dofs, (list, tuple)):
            raise ValueError(f"{identity}: allowed_dofs must be a list or tuple of axis names")
        for i, axis in enumerate(self.allowed_dofs):
            if not isinstance(axis, str) or axis not in axes:
                raise ValueError(f"{identity}: allowed_dofs[{i}] must be X, Y or Z")
            if axis in self.allowed_dofs[:i]:
                raise ValueError(f"{identity}: allowed_dofs[{i}] repeats axis {axis}")
        object.__setattr__(self, "allowed_dofs", tuple(self.allowed_dofs))

        if not isinstance(self.constraint_mode, ConstraintMode):
            raise ValueError(f"{identity}: constraint_mode must be a ConstraintMode member")

        for field_name in ("min_deg", "max_deg", "preferred_deg"):
            values = getattr(self, field_name)
            if not isinstance(values, (list, tuple)) or len(values) != len(axes):
                raise ValueError(f"{identity}: {field_name} must contain exactly three X/Y/Z components")
            for axis, value in zip(axes, values):
                try:
                    finite_real = isinstance(value, Real) and not isinstance(value, bool) and math.isfinite(value)
                except OverflowError:
                    finite_real = False
                if not finite_real:
                    raise ValueError(f"{identity}: {field_name}[{axis}] must be a finite real number")
            object.__setattr__(self, field_name, tuple(float(value) for value in values))

        for i, axis in enumerate(axes):
            lower, upper = self.min_deg[i], self.max_deg[i]
            preferred = self.preferred_deg[i]
            if lower > upper:
                raise ValueError(
                    f"{identity}: min_deg[{axis}] ({lower}) exceeds max_deg[{axis}] ({upper})"
                )
            if lower < -180.0 or upper > 180.0 or (upper == 180.0 and lower != -180.0):
                raise ValueError(
                    f"{identity}: min_deg[{axis}] and max_deg[{axis}] must define an interval "
                    "within [-180, 180) or the complete [-180, 180] interval"
                )
            if axis in self.allowed_dofs:
                if not lower <= preferred <= upper:
                    raise ValueError(f"{identity}: preferred_deg[{axis}] is outside the axis limits")
            else:
                if not lower <= 0.0 <= upper:
                    raise ValueError(
                        f"{identity}: min_deg[{axis}] and max_deg[{axis}] must include zero for a non-independent axis"
                    )
                if preferred != 0.0:
                    raise ValueError(f"{identity}: preferred_deg[{axis}] must be zero for a non-independent axis")

        compound_limit = self.compound_cone_max_deg
        if compound_limit is None:
            if self.constraint_mode == ConstraintMode.ELLIPTICAL_CONE:
                raise ValueError(f"{identity}: compound_cone_max_deg is required for ELLIPTICAL_CONE")
        else:
            if (
                not isinstance(compound_limit, Real)
                or isinstance(compound_limit, bool)
                or not 0.0 < compound_limit <= 180.0
            ):
                raise ValueError(f"{identity}: compound_cone_max_deg must be a finite real number in (0, 180]")
            compound_limit = float(compound_limit)
            if compound_limit == 0.0:
                raise ValueError(f"{identity}: compound_cone_max_deg must remain positive as a float")
            object.__setattr__(self, "compound_cone_max_deg", compound_limit)
            magnitude, boundary = self._compound_rotation_measure_deg(*self.preferred_deg)
            if magnitude > boundary + math.degrees(ROM_CANDIDATE_TOLERANCE_RAD):
                raise ValueError(
                    f"{identity}: preferred_deg compound rotation ({magnitude} deg) exceeds "
                    f"the effective limit ({boundary} deg)"
                )

        object.__setattr__(
            self, "min_rad", tuple(math.radians(val) for val in self.min_deg)
        )
        object.__setattr__(
            self, "max_rad", tuple(math.radians(val) for val in self.max_deg)
        )
        object.__setattr__(
            self, "compound_cone_max_rad",
            math.radians(self.compound_cone_max_deg) if self.compound_cone_max_deg is not None else None
        )
        object.__setattr__(
            self, "preferred_rad", tuple(math.radians(val) for val in self.preferred_deg)
        )

    # [INTRODUCED 2026-12-02T19:59:15+08:00]
    # TASK: 全身统一架构收敛 / 3-6
    # FUNCTION: JointLimitSpec._compound_rotation_measure_deg
    # PURPOSE: Return the compound rotation measure and effective directional limit in degrees.
    # REASON: Use the same asymmetric ellipse or shortest finite rotation in validation and projection.
    def _compound_rotation_measure_deg(
        self, x_deg: float, y_deg: float, z_deg: float
    ) -> Tuple[float, float]:
        """Measure local XYZ Euler angles for a declared compound constraint."""
        boundary = self.compound_cone_max_deg
        assert boundary is not None

        if self.constraint_mode == ConstraintMode.ELLIPTICAL_CONE:
            x_radius = self.max_deg[0] if x_deg > 0.0 else -self.min_deg[0]
            z_radius = self.max_deg[2] if z_deg > 0.0 else -self.min_deg[2]
            # The axis validator handles coordinates in unavailable directions.
            normalized_x = x_deg / x_radius if x_deg != 0.0 and x_radius > 0.0 else 0.0
            normalized_z = z_deg / z_radius if z_deg != 0.0 and z_radius > 0.0 else 0.0
            magnitude = math.hypot(x_deg, z_deg)
            ratio = math.hypot(normalized_x, normalized_z)
            if magnitude > 0.0 and ratio > 0.0:
                boundary = min(boundary, magnitude / ratio)
            return magnitude, boundary

        angles = tuple(math.radians(value) for value in (x_deg, y_deg, z_deg))
        rotation = Euler(angles, "XYZ").to_quaternion().normalized()
        vector_norm = math.hypot(rotation.x, rotation.y, rotation.z)
        angle = 2.0 * math.atan2(vector_norm, abs(rotation.w))
        return math.degrees(angle), boundary

    def validate_euler_rad(
        self,
        rx_rad: float,
        ry_rad: float,
        rz_rad: float,
        tolerance_deg: float = ROM_MEASUREMENT_TOLERANCE_DEG,
    ) -> Optional[JointViolation]:
        """Validate a 3D Euler rotation in radians against this joint's ROM limits."""
        # [INTRODUCED 2026-12-02T20:10:28+08:00]
        # TASK: 全身统一架构收敛 / 3-7
        # FUNCTION: JointLimitSpec.validate_euler_rad
        # PURPOSE: Check Euler inputs and tolerance before evaluating ROM.
        # REASON: Invalid values would make the normalization or comparison results unreliable.
        for field_name, value in (
            ("rx_rad", rx_rad), ("ry_rad", ry_rad), ("rz_rad", rz_rad), ("tolerance_deg", tolerance_deg)
        ):
            try:
                finite_real = isinstance(value, Real) and not isinstance(value, bool) and math.isfinite(value)
            except OverflowError:
                finite_real = False
            if not finite_real:
                raise ValueError(f"Joint {self.joint_id!r} ({self.bone_name!r}): {field_name} must be a finite real number")
        if tolerance_deg < 0.0:
            raise ValueError(f"Joint {self.joint_id!r} ({self.bone_name!r}): tolerance_deg must be non-negative")

        # 1. Normalize angles to (-pi, pi] to protect against Euler wrap-around
        nx_rad = normalize_angle_rad(rx_rad)
        ny_rad = normalize_angle_rad(ry_rad)
        nz_rad = normalize_angle_rad(rz_rad)

        nx_deg = math.degrees(nx_rad)
        ny_deg = math.degrees(ny_rad)
        nz_deg = math.degrees(nz_rad)

        axis_violations: List[AxisViolation] = []
        disallowed_dof_violations: List[str] = []

        coords_deg = (nx_deg, ny_deg, nz_deg)
        axes = ("X", "Y", "Z")

        # 2. Check independent-axis ROM and non-independent-axis measurement deviation
        for i, axis in enumerate(axes):
            val_deg = coords_deg[i]
            low_deg = self.min_deg[i]
            high_deg = self.max_deg[i]

            # [INTRODUCED 2026-12-02T17:05:25+08:00]
            # TASK: 全身统一架构收敛 / 3-4
            # FUNCTION: JointLimitSpec.validate_euler_rad
            # PURPOSE: Apply measurement slack to non-independent axes with zero nominal bounds.
            # REASON: Preserve the existing axis bounds check when either bound is nonzero.
            if axis not in self.allowed_dofs:
                if abs(val_deg) > ROM_NONINDEPENDENT_MEASUREMENT_SLACK_DEG:
                    # [INTRODUCED 2026-12-02T20:33:50+08:00]
                    # TASK: 全身统一架构收敛 / 3-8
                    # FUNCTION: JointLimitSpec.validate_euler_rad
                    # PURPOSE: Record non-independent-axis excess in the existing numeric feedback.
                    # REASON: Include the measured slack violation in the max without changing its trigger.
                    slack = ROM_NONINDEPENDENT_MEASUREMENT_SLACK_DEG
                    axis_violations.append(AxisViolation(axis, val_deg, -slack, slack, abs(val_deg) - slack))
                    disallowed_dof_violations.append(f"{axis}({val_deg:+.1f}deg)")
                if low_deg == high_deg == 0.0:
                    continue

            if val_deg < low_deg - tolerance_deg:
                excess = low_deg - val_deg
                axis_violations.append(AxisViolation(axis, val_deg, low_deg, high_deg, excess))
            elif val_deg > high_deg + tolerance_deg:
                excess = val_deg - high_deg
                axis_violations.append(AxisViolation(axis, val_deg, low_deg, high_deg, excess))

        # [INTRODUCED 2026-12-01T20:57:22+08:00] TASK 7D-4. JointLimitSpec.validate_euler_rad
        # Apply the shared compound measure after checking the individual axes.
        compound_excess_deg: Optional[float] = None
        compound_req_deg: Optional[float] = None
        compound_limit_deg: Optional[float] = None
        if self.compound_cone_max_deg is not None:
            compound_req_deg, compound_limit_deg = self._compound_rotation_measure_deg(*coords_deg)
            if compound_req_deg > compound_limit_deg + tolerance_deg:
                compound_excess_deg = compound_req_deg - compound_limit_deg

        if axis_violations or compound_excess_deg is not None or disallowed_dof_violations:
            return JointViolation(
                joint_id=self.joint_id,
                bone_name=self.bone_name,
                axis_violations=tuple(axis_violations),
                compound_violation_deg=compound_excess_deg,
                compound_limit_deg=compound_limit_deg,
                compound_requested_deg=compound_req_deg,
                disallowed_dof_violations=tuple(disallowed_dof_violations),
            )
        return None

    def clamp_euler_rad(
        self,
        rx_rad: float,
        ry_rad: float,
        rz_rad: float,
    ) -> Tuple[Tuple[float, float, float], Optional[JointModification]]:
        """Project an out-of-range 3D Euler rotation in radians onto this joint's allowed ROM boundary."""
        # [INTRODUCED 2026-12-02T20:10:28+08:00]
        # TASK: 全身统一架构收敛 / 3-7
        # FUNCTION: JointLimitSpec.clamp_euler_rad
        # PURPOSE: Check Euler inputs before normalization and projection.
        # REASON: Preserve the nominal projection contract for finite real angles only.
        for field_name, value in (("rx_rad", rx_rad), ("ry_rad", ry_rad), ("rz_rad", rz_rad)):
            try:
                finite_real = isinstance(value, Real) and not isinstance(value, bool) and math.isfinite(value)
            except OverflowError:
                finite_real = False
            if not finite_real:
                raise ValueError(f"Joint {self.joint_id!r} ({self.bone_name!r}): {field_name} must be a finite real number")

        # 1. Normalize angles to (-pi, pi]
        nx_rad = normalize_angle_rad(rx_rad)
        ny_rad = normalize_angle_rad(ry_rad)
        nz_rad = normalize_angle_rad(rz_rad)

        orig_x_deg = math.degrees(nx_rad)
        orig_y_deg = math.degrees(ny_rad)
        orig_z_deg = math.degrees(nz_rad)

        clamped_x_deg = orig_x_deg
        clamped_y_deg = orig_y_deg
        clamped_z_deg = orig_z_deg

        axes = ("X", "Y", "Z")
        vals_deg = [orig_x_deg, orig_y_deg, orig_z_deg]

        # [INTRODUCED 2026-12-02T17:05:25+08:00]
        # TASK: 全身统一架构收敛 / 3-4
        # FUNCTION: JointLimitSpec.clamp_euler_rad
        # PURPOSE: Project non-independent axes to their zero nominal value.
        # REASON: Measurement slack and the constraint classification do not add mathematical pose coordinates.
        for i, axis in enumerate(axes):
            if axis not in self.allowed_dofs:
                vals_deg[i] = 0.0
            else:
                vals_deg[i] = max(self.min_deg[i], min(self.max_deg[i], vals_deg[i]))

        clamped_x_deg, clamped_y_deg, clamped_z_deg = vals_deg

        # [INTRODUCED 2026-12-01T20:57:22+08:00] TASK 7D-4. JointLimitSpec.clamp_euler_rad
        # Project onto the same ellipse and finite angular bounds used by validation.
        compound_adjusted = False
        if self.compound_cone_max_deg is not None:
            magnitude, boundary = self._compound_rotation_measure_deg(*vals_deg)
            if magnitude > boundary:
                reference = tuple(
                    max(self.min_deg[i], min(self.max_deg[i], 0.0)) if axis in self.allowed_dofs else 0.0
                    for i, axis in enumerate(axes)
                )
                if (
                    self.constraint_mode == ConstraintMode.ELLIPTICAL_CONE
                    and reference == (0.0, 0.0, 0.0)
                    and boundary >= 0.0
                ):
                    scale = boundary / magnitude
                    clamped_x_deg *= scale
                    clamped_z_deg *= scale
                else:
                    reference_measure, reference_boundary = self._compound_rotation_measure_deg(*reference)
                    if not reference_measure <= reference_boundary:
                        raise ValueError(
                            f"Joint '{self.joint_id}' ({self.bone_name}): "
                            "cannot construct a compound ROM projection from the nearest-to-zero axis reference"
                        )

                    # Keep the last verified feasible point on the axis-bounded segment.
                    low, high = 0.0, 1.0
                    projected = reference
                    for _ in range(48):
                        scale = (low + high) * 0.5
                        trial = tuple(
                            start + scale * (end - start) for start, end in zip(reference, vals_deg)
                        )
                        trial_measure, trial_boundary = self._compound_rotation_measure_deg(*trial)
                        if trial_measure <= trial_boundary:
                            low = scale
                            projected = trial
                        else:
                            high = scale
                    clamped_x_deg, clamped_y_deg, clamped_z_deg = projected
                compound_adjusted = True

        # 4. Compare clamped against original and record any modifications
        modifications: List[AxisModification] = []
        origs = (orig_x_deg, orig_y_deg, orig_z_deg)
        clampeds = (clamped_x_deg, clamped_y_deg, clamped_z_deg)
        for i, axis in enumerate(axes):
            delta = clampeds[i] - origs[i]
            if abs(delta) > 1e-4:
                modifications.append(AxisModification(axis, origs[i], clampeds[i], delta))

        final_rad = (
            math.radians(clamped_x_deg),
            math.radians(clamped_y_deg),
            math.radians(clamped_z_deg),
        )

        joint_mod = None
        if modifications or compound_adjusted:
            joint_mod = JointModification(
                joint_id=self.joint_id,
                bone_name=self.bone_name,
                modifications=tuple(modifications),
                compound_adjusted=compound_adjusted,
            )

        return final_rad, joint_mod


# [INTRODUCED 2026-12-02T16:24:17+08:00]
# TASK: 全身统一架构收敛 / 3-3
# FUNCTION: compute_two_bone_reach_bounds
# PURPOSE: Derive the radial interval from positive rest lengths and the legal hinge angle interval.
# REASON: Share the same anatomy and actuator intersection across production reach diagnostics.
def compute_two_bone_reach_bounds(
    a: float,
    b: float,
    spec: JointLimitSpec,
    native_x_limits: Optional[Tuple[float, float]] = None,
) -> Tuple[float, float]:
    """Return minimum and maximum radius in metres for an unstretched two-bone chain.

    The anatomical and optional native X-axis bounds are in radians.
    """
    if not (math.isfinite(a) and math.isfinite(b) and a > 0.0 and b > 0.0):
        raise ValueError("Two-bone geometry requires finite positive lengths")

    if not isinstance(spec, JointLimitSpec):
        raise ValueError("Two-bone reach requires an anatomical hinge specification")

    lower, upper = spec.min_rad[0], spec.max_rad[0]
    if not (math.isfinite(lower) and math.isfinite(upper)):
        raise ValueError("Two-bone anatomical hinge bounds must be finite")
    if native_x_limits is not None:
        native_lower, native_upper = native_x_limits
        if not (math.isfinite(native_lower) and math.isfinite(native_upper)):
            raise ValueError("Two-bone native hinge bounds must be finite")
        lower = max(lower, native_lower)
        upper = min(upper, native_upper)
    if not -math.pi <= lower <= upper <= math.pi:
        raise ValueError("Two-bone hinge interval is empty or outside [-pi, pi]")

    theta_near = 0.0 if lower <= 0.0 <= upper else min(abs(lower), abs(upper))
    theta_far = max(abs(lower), abs(upper))
    product_scale = 2.0 * math.sqrt(a) * math.sqrt(b)
    return (
        math.hypot(a - b, product_scale * math.cos(theta_far / 2.0)),
        math.hypot(a - b, product_scale * math.cos(theta_near / 2.0)),
    )


# =============================================================================
# Whole-Body Joint Model Data Class
# =============================================================================

@dataclass
class JointModel:
    """Configurable collection of joint DOF and ROM specifications for a humanoid character.

    Supports validation, clamping, lateral mirroring, and evaluation on Blender Armatures.
    """
    model_name: str
    joints: Dict[str, JointLimitSpec] = field(default_factory=dict)
    notes: str = ""

    def get_spec(self, bone_name: str) -> Optional[JointLimitSpec]:
        """Look up the JointLimitSpec for a bone name."""
        return self.joints.get(bone_name)

    def validate_rotations(
        self,
        rotations_dict: Mapping[str, Tuple[float, float, float]],
        in_degrees: bool = True,
        tolerance_deg: float = ROM_MEASUREMENT_TOLERANCE_DEG,
    ) -> JointValidationResult:
        """Validate a dictionary of bone rotations against this JointModel.

        Args:
            rotations_dict: Mapping of bone_name to (rx, ry, rz) rotation Euler.
            in_degrees: True if input angles are in degrees; False if in radians.
            tolerance_deg: Angular slack in degrees.

        Returns:
            JointValidationResult detailing validity and violations.
        """
        violations: Dict[str, JointViolation] = {}
        max_excess = 0.0

        # [INTRODUCED 2026-12-02T20:33:50+08:00]
        # TASK: 全身统一架构收敛 / 3-8
        # FUNCTION: JointModel.validate_rotations
        # PURPOSE: Check model identities and validate the supplied rotation subset.
        # REASON: Report missing or unknown anatomical input explicitly and retain numeric maxima.
        joint_ids = set()
        for bone_name, spec in self.joints.items():
            if not isinstance(spec, JointLimitSpec):
                raise ValueError(f"JointModel {self.model_name!r}: {bone_name!r} must map to a JointLimitSpec")
            if bone_name != spec.bone_name:
                raise ValueError(
                    f"JointModel {self.model_name!r}: key {bone_name!r} does not match spec bone {spec.bone_name!r}"
                )
            if bone_name in ("root", "pelvis") or bone_name not in BONE_HIERARCHY:
                raise ValueError(f"JointModel {self.model_name!r}: {bone_name!r} is not an anatomical bone")
            if spec.joint_id in joint_ids:
                raise ValueError(f"JointModel {self.model_name!r}: duplicate joint_id {spec.joint_id!r}")
            joint_ids.add(spec.joint_id)

        for bone_name, rot in rotations_dict.items():
            if bone_name in ("root", "pelvis"):
                continue
            if bone_name not in BONE_HIERARCHY:
                raise ValueError(f"JointModel {self.model_name!r}: unknown bone {bone_name!r}")
            spec = self.joints.get(bone_name)
            if spec is None:
                raise ValueError(f"JointModel {self.model_name!r}: missing JointLimitSpec for {bone_name!r}")

            rx, ry, rz = rot[0], rot[1], rot[2]
            if in_degrees:
                for axis, value in zip(("X", "Y", "Z"), (rx, ry, rz)):
                    if not isinstance(value, Real) or isinstance(value, bool):
                        raise ValueError(f"Bone {bone_name!r}: rotation {axis} must be a finite real number")
                    try:
                        finite = math.isfinite(value)
                    except OverflowError:
                        finite = False
                    if not finite:
                        raise ValueError(f"Bone {bone_name!r}: rotation {axis} must be a finite real number")
                rx, ry, rz = math.radians(rx), math.radians(ry), math.radians(rz)

            viol = spec.validate_euler_rad(rx, ry, rz, tolerance_deg=tolerance_deg)
            if viol is not None:
                violations[bone_name] = viol
                max_excess = max(max_excess, viol.max_excess_deg)

        return JointValidationResult(
            is_valid=(len(violations) == 0),
            violations=violations,
            max_excess_deg=max_excess,
        )

    def clamp_rotations(
        self,
        rotations_dict: Mapping[str, Tuple[float, float, float]],
        in_degrees: bool = True,
    ) -> JointClampResult:
        """Project/clamp a dictionary of bone rotations onto this JointModel's ROM boundaries.

        Args:
            rotations_dict: Mapping of bone_name to (rx, ry, rz) rotation Euler.
            in_degrees: True if input angles are in degrees; False if in radians.

        Returns:
            JointClampResult containing clamped angles and detailed modification report.
        """
        clamped_deg: Dict[str, Tuple[float, float, float]] = {}
        clamped_rad: Dict[str, Tuple[float, float, float]] = {}
        modifications: Dict[str, JointModification] = {}
        max_adj = 0.0

        # [INTRODUCED 2026-12-02T20:33:50+08:00]
        # TASK: 全身统一架构收敛 / 3-8
        # FUNCTION: JointModel.clamp_rotations
        # PURPOSE: Check model identities and project the supplied anatomical rotations.
        # REASON: Avoid passing missing or unknown joints through as unconstrained bones.
        joint_ids = set()
        for bone_name, spec in self.joints.items():
            if not isinstance(spec, JointLimitSpec):
                raise ValueError(f"JointModel {self.model_name!r}: {bone_name!r} must map to a JointLimitSpec")
            if bone_name != spec.bone_name:
                raise ValueError(
                    f"JointModel {self.model_name!r}: key {bone_name!r} does not match spec bone {spec.bone_name!r}"
                )
            if bone_name in ("root", "pelvis") or bone_name not in BONE_HIERARCHY:
                raise ValueError(f"JointModel {self.model_name!r}: {bone_name!r} is not an anatomical bone")
            if spec.joint_id in joint_ids:
                raise ValueError(f"JointModel {self.model_name!r}: duplicate joint_id {spec.joint_id!r}")
            joint_ids.add(spec.joint_id)

        for bone_name, rot in rotations_dict.items():
            if bone_name in ("root", "pelvis"):
                # Floating-base rotations retain their existing pass-through behavior.
                rx_d = rot[0] if in_degrees else math.degrees(rot[0])
                ry_d = rot[1] if in_degrees else math.degrees(rot[1])
                rz_d = rot[2] if in_degrees else math.degrees(rot[2])
                clamped_deg[bone_name] = (rx_d, ry_d, rz_d)
                clamped_rad[bone_name] = (math.radians(rx_d), math.radians(ry_d), math.radians(rz_d))
                continue

            if bone_name not in BONE_HIERARCHY:
                raise ValueError(f"JointModel {self.model_name!r}: unknown bone {bone_name!r}")
            spec = self.joints.get(bone_name)
            if spec is None:
                raise ValueError(f"JointModel {self.model_name!r}: missing JointLimitSpec for {bone_name!r}")

            rx, ry, rz = rot[0], rot[1], rot[2]
            if in_degrees:
                for axis, value in zip(("X", "Y", "Z"), (rx, ry, rz)):
                    if not isinstance(value, Real) or isinstance(value, bool):
                        raise ValueError(f"Bone {bone_name!r}: rotation {axis} must be a finite real number")
                    try:
                        finite = math.isfinite(value)
                    except OverflowError:
                        finite = False
                    if not finite:
                        raise ValueError(f"Bone {bone_name!r}: rotation {axis} must be a finite real number")
                rx, ry, rz = math.radians(rx), math.radians(ry), math.radians(rz)

            c_rad, mod = spec.clamp_euler_rad(rx, ry, rz)
            c_deg = (math.degrees(c_rad[0]), math.degrees(c_rad[1]), math.degrees(c_rad[2]))

            clamped_deg[bone_name] = c_deg
            clamped_rad[bone_name] = c_rad

            if mod is not None:
                modifications[bone_name] = mod
                max_adj = max(max_adj, mod.max_delta_deg)

        return JointClampResult(
            clamped_rotations_deg=clamped_deg,
            clamped_rotations_rad=clamped_rad,
            modifications=modifications,
            max_adjustment_deg=max_adj,
            is_modified=(len(modifications) > 0),
        )

    def validate_armature_pose(
        self,
        armature_obj: Optional[bpy.types.Object] = None,
        use_evaluated_ik: bool = False,
        tolerance_deg: float = ROM_MEASUREMENT_TOLERANCE_DEG,
    ) -> JointValidationResult:
        """Validate the current pose of a CharacterArmature in Blender.

        Args:
            armature_obj: CharacterArmature object.
            use_evaluated_ik: If True, extracts evaluated relative bone rotations from
                              `pose_bone.matrix` relative to rest pose (evaluates active IK chains).
                              If False, reads `pose_bone.rotation_euler` directly (FK mode).
            tolerance_deg: Angular tolerance in degrees.
        """
        if armature_obj is None:
            armature_obj = bpy.data.objects.get("CharacterArmature")
        if armature_obj is None or armature_obj.type != "ARMATURE":
            raise RuntimeError("Valid CharacterArmature object not found")

        # [INTRODUCED 2026-12-02T20:33:50+08:00]
        # TASK: 全身统一架构收敛 / 3-8
        # FUNCTION: JointModel.validate_armature_pose
        # PURPOSE: Require complete model coverage and the corresponding sampled pose bones.
        # REASON: Prevent incomplete actual poses from passing ROM validation.
        missing_specs = BONE_HIERARCHY.keys() - self.joints.keys() - {"root", "pelvis"}
        if missing_specs:
            names = ", ".join(sorted(missing_specs))
            raise ValueError(f"JointModel {self.model_name!r}: missing anatomical specifications for {names}")

        if use_evaluated_ik:
            dg = bpy.context.evaluated_depsgraph_get()
            dg.update()
            eval_arm = armature_obj.evaluated_get(dg)
        else:
            eval_arm = armature_obj

        rot_dict_rad: Dict[str, Tuple[float, float, float]] = {}
        for bone_name in self.joints:
            pb = eval_arm.pose.bones.get(bone_name)
            if pb is None:
                raise RuntimeError(f"Armature pose is missing model bone {bone_name!r}")

            if use_evaluated_ik:
                rot_rad = extract_evaluated_bone_rotation_rad(pb)
            else:
                rot_rad = (pb.rotation_euler.x, pb.rotation_euler.y, pb.rotation_euler.z)

            rot_dict_rad[bone_name] = rot_rad

        return self.validate_rotations(rot_dict_rad, in_degrees=False, tolerance_deg=tolerance_deg)

    def clamp_armature_pose(
        self,
        armature_obj: Optional[bpy.types.Object] = None,
        apply: bool = True,
        update_scene: bool = True,
    ) -> JointClampResult:
        """Read the current FK rotations and return a mathematical ROM projection.

        The result contains the candidate rotations and their adjustments.
        The legacy apply and update_scene parameters are accepted for compatibility.
        This method leaves the bones and dependency graph unchanged. The result's
        is_modified flag describes a change from input to candidate rotations.
        """
        if armature_obj is None:
            armature_obj = bpy.data.objects.get("CharacterArmature")
        if armature_obj is None or armature_obj.type != "ARMATURE":
            raise RuntimeError("Valid CharacterArmature object not found")

        # [INTRODUCED 2026-12-02T20:33:50+08:00]
        # TASK: 全身统一架构收敛 / 3-8
        # FUNCTION: JointModel.clamp_armature_pose
        # PURPOSE: Require a pose bone for every specification used by projection.
        # REASON: Report missing model bones before projecting the sampled rotations.
        rot_dict_rad: Dict[str, Tuple[float, float, float]] = {}
        for bone_name in self.joints:
            pb = armature_obj.pose.bones.get(bone_name)
            if pb is None:
                raise RuntimeError(f"Armature pose is missing model bone {bone_name!r}")
            rot_dict_rad[bone_name] = (pb.rotation_euler.x, pb.rotation_euler.y, pb.rotation_euler.z)

        # [INTRODUCED 2026-12-02T21:02:35+08:00]
        # TASK: 全身统一架构收敛 / 3-10
        # FUNCTION: JointModel.clamp_armature_pose
        # PURPOSE: Return the projected rotations and adjustments from the current FK pose.
        # REASON: Keep mathematical projection separate from pose execution.
        return self.clamp_rotations(rot_dict_rad, in_degrees=False)

    def with_overrides(
        self,
        overrides: Mapping[str, JointLimitSpec],
        new_model_name: Optional[str] = None,
    ) -> JointModel:
        """Create a new JointModel with specific joint specifications overridden."""
        # [INTRODUCED 2026-12-02T20:33:50+08:00]
        # TASK: 全身统一架构收敛 / 3-8
        # FUNCTION: JointModel.with_overrides
        # PURPOSE: Check override keys and preserve valid replacements.
        # REASON: Validate the merged identities through the existing custom construction path.
        new_joints = dict(self.joints)
        new_joints.update(overrides)
        for bone_name, spec in new_joints.items():
            if not isinstance(spec, JointLimitSpec):
                raise ValueError(f"JointModel {self.model_name!r}: {bone_name!r} must map to a JointLimitSpec")
            if bone_name != spec.bone_name:
                raise ValueError(
                    f"JointModel {self.model_name!r}: key {bone_name!r} does not match spec bone {spec.bone_name!r}"
                )
        return create_custom_joint_model(
            model_name=new_model_name or f"{self.model_name}_Overridden",
            joint_specs=tuple(new_joints.values()),
            notes=f"Derived from {self.model_name} with overrides on {list(overrides.keys())}",
        )


# =============================================================================
# Evaluated Relative Bone Rotation Extraction
# =============================================================================

def extract_evaluated_bone_rotation_rad(pose_bone: bpy.types.PoseBone) -> Tuple[float, float, float]:
    """Extract a PoseBone's evaluated 3D rotation in radians relative to its rest pose in parent space.

    Works identically under forward kinematics (FK) and active two-bone inverse kinematics (IK).

    Mathematics:
        rest_rel = parent.bone.matrix_local.inverted() @ bone.matrix_local
        pose_rel = parent.matrix.inverted() @ pose_bone.matrix
        evaluated_rot = rest_rel.inverted() @ pose_rel
    """
    if pose_bone.parent is None:
        # Root-level bone relative to armature origin
        rel_mat = pose_bone.bone.matrix_local.inverted() @ pose_bone.matrix
    else:
        rest_rel = pose_bone.parent.bone.matrix_local.inverted() @ pose_bone.bone.matrix_local
        pose_rel = pose_bone.parent.matrix.inverted() @ pose_bone.matrix
        rel_mat = rest_rel.inverted() @ pose_rel

    euler = rel_mat.to_euler("XYZ")
    return (euler.x, euler.y, euler.z)


# =============================================================================
# Default Biomechanical Humanoid Joint Model (Dempster / Kapandji / Winter)
# =============================================================================

# Scientific Citations & References:
# 1. Kapandji, I.A. (2008). "The Physiology of the Joints" (Volumes 1, 2, 3), Churchill Livingstone Elsevier.
#    - Vol 1: Upper Limb (Shoulder, Elbow, Wrist)
#    - Vol 2: Lower Limb (Hip, Knee, Ankle)
#    - Vol 3: The Spinal Column, Pelvic Girdle and Head
# 2. Winter, D.A. (2009). "Biomechanics and Motor Control of Human Movement", 4th ed., Wiley.
# 3. Greene, W.B. & Heckman, J.D. (1994). "The Clinical Measurement of Joint Motion", AAOS (American Academy of Orthopaedic Surgeons).
# 4. White, A.A. & Panjabi, M.M. (1990). "Clinical Biomechanics of the Spine", 2nd ed., Lippincott.
#
# Engineering Assumptions & Approximations:
# - Pelvis & Root are base floating frames (not anatomical human joints), therefore excluded from ROM joint checks.
# - Multi-vertebra spine is modeled as a single effective joint (`spine`) with aggregate lumbar+thoracic flexibility.
# - Shoulder complex is divided into clavicular scapulothoracic elevation (`shoulder.L/R`) and glenohumeral 3-DOF (`upper_arm.L/R`).
# - Elbows and knees use a primary hinge constraint. Non-independent axes have a zero nominal angle.
# - Left/right abduction has opposite local Z signs in the parallel upper-arm and thigh rest frames.

def _build_default_humanoid_rom_joints() -> Dict[str, JointLimitSpec]:
    """Construct the standard 17-joint humanoid ROM specification dictionary."""
    specs: List[JointLimitSpec] = [
        # ---------------------------------------------------------------------
        # 1. Axial Hierarchy (Spine, Neck, Head)
        # ---------------------------------------------------------------------
        JointLimitSpec(
            joint_id="spine",
            bone_name="spine",
            allowed_dofs=("X", "Y", "Z"),
            constraint_mode=ConstraintMode.BOX_EULER,
            # [INTRODUCED 2026-12-02T15:57:51+08:00]
            # TASK: 全身统一架构收敛 / 3-1
            # FUNCTION: _build_default_humanoid_rom_joints
            # PURPOSE: Map spine motion directions to the rest bone axes.
            # REASON: Preserve the existing anatomical magnitudes on the correct signed axes.
            # X: Forward flexion (-60 deg) / Backward extension (+30 deg)
            # Y: Axial torsion (+/-40 deg)
            # Z: Lateral bending (+/-35 deg)
            min_deg=(-60.0, -40.0, -35.0),
            max_deg=(30.0, 40.0, 35.0),
            compound_cone_max_deg=65.0,
            local_axis_description="X=Forward flexion(-)/backward extension(+), Y=Axial twist, Z=Lateral bend",
            source="White & Panjabi (1990) Table 2-1; Kapandji Vol 3 p. 44",
            engineering_notes="Lumbosacral + thoracic aggregate single-joint approximation.",
        ),
        JointLimitSpec(
            joint_id="neck",
            bone_name="neck",
            allowed_dofs=("X", "Y", "Z"),
            constraint_mode=ConstraintMode.BOX_EULER,
            # [INTRODUCED 2026-12-02T15:57:51+08:00]
            # TASK: 全身统一架构收敛 / 3-1
            # FUNCTION: _build_default_humanoid_rom_joints
            # PURPOSE: Map neck motion directions to the rest bone axes.
            # REASON: Preserve the existing anatomical magnitudes on the correct signed axes.
            # X: Forward flexion (-50 deg) / Backward extension (+50 deg)
            # Y: Neck axial rotation (+/-60 deg)
            # Z: Neck lateral tilt (+/-40 deg)
            min_deg=(-50.0, -60.0, -40.0),
            max_deg=(50.0, 60.0, 40.0),
            compound_cone_max_deg=55.0,
            local_axis_description="X=Forward flexion(-)/backward extension(+), Y=Axial rotation, Z=Lateral tilt",
            source="Kapandji Vol 3 p. 192; AAOS (1994)",
            engineering_notes="Cervical spine aggregate motion.",
        ),
        JointLimitSpec(
            joint_id="head",
            bone_name="head",
            allowed_dofs=("X", "Y", "Z"),
            constraint_mode=ConstraintMode.BOX_EULER,
            # [INTRODUCED 2026-12-02T15:57:51+08:00]
            # TASK: 全身统一架构收敛 / 3-1
            # FUNCTION: _build_default_humanoid_rom_joints
            # PURPOSE: Map head motion directions to the rest bone axes.
            # REASON: Preserve the existing anatomical magnitudes on the correct signed axes.
            min_deg=(-25.0, -35.0, -20.0),
            max_deg=(25.0, 35.0, 20.0),
            compound_cone_max_deg=35.0,
            local_axis_description="X=Forward nod(-)/backward extension(+), Y=Axial turn, Z=Lateral tilt",
            source="Kapandji Vol 3 p. 194",
            engineering_notes="Atlanto-occipital articulation tilt relative to neck.",
        ),

        # ---------------------------------------------------------------------
        # 2. Left Upper Limb (Shoulder, Arm, Forearm, Hand)
        # ---------------------------------------------------------------------
        JointLimitSpec(
            joint_id="shoulder_L",
            bone_name="shoulder.L",
            allowed_dofs=("X", "Y", "Z"),
            constraint_mode=ConstraintMode.BOX_EULER,
            # [INTRODUCED 2026-12-02T15:57:51+08:00]
            # TASK: 全身统一架构收敛 / 3-1
            # FUNCTION: _build_default_humanoid_rom_joints
            # PURPOSE: Map shoulder.L motion directions to the rest bone axes.
            # REASON: Preserve the existing anatomical magnitudes on the correct signed axes.
            # X: Elevation (+30 deg) / Depression (-10 deg)
            # Y: Clavicle axial roll (+/-10 deg)
            # Z: Protraction (-20 deg) / Retraction (+15 deg)
            # shoulder.L local axes: Y=(-1,0,0) left, X=(0,1,0) forward, Z=(0,0,1) up
            min_deg=(-10.0, -10.0, -20.0),
            max_deg=(30.0, 10.0, 15.0),
            local_axis_description="X=Elevation(+)/depression(-), Y=Axial roll, Z=Protraction(-)/retraction(+)",
            source="Inman et al. (1944); Kapandji Vol 1 p. 54",
            engineering_notes="Scapulothoracic / clavicular elevation-protraction.",
        ),
        JointLimitSpec(
            joint_id="upper_arm_L",
            bone_name="upper_arm.L",
            allowed_dofs=("X", "Y", "Z"),
            constraint_mode=ConstraintMode.ELLIPTICAL_CONE,
            # upper_arm.L: Y=(0,0,-1) down, X=(1,0,0) right(inward), Z=(0,1,0) forward
            # X: Forward pitch/flexion (+160 deg) / Extension backward (-50 deg)
            # Y: Internal/external humeral twist (+/-80 deg)
            # Z: Abduction outward away from body (+150 deg) / Adduction across chest (-30 deg)
            min_deg=(-50.0, -80.0, -30.0),
            max_deg=(160.0, 80.0, 150.0),
            compound_cone_max_deg=165.0,
            local_axis_description="X=Flexion/Extension(fwd/back), Y=Humeral axial twist, Z=Abduction/Adduction(out/in)",
            source="Kapandji Vol 1 p. 14; AAOS (1994)",
            engineering_notes="Glenohumeral 3-DOF ball-and-socket with elliptical swing cone.",
        ),
        JointLimitSpec(
            joint_id="forearm_L",
            bone_name="forearm.L",
            allowed_dofs=("X", "Y"),
            constraint_mode=ConstraintMode.HINGE_1D,
            # forearm.L: Y=(0,0,-1) down, X=(1,0,0) right, Z=(0,1,0) forward
            # X: Straight (0 deg) to elbow flexion (+145 deg)
            # Y: Forearm pronation/supination (+/-85 deg)
            # Z: Non-independent axis with a zero nominal angle
            # [INTRODUCED 2026-12-02T16:12:12+08:00]
            # TASK: 全身统一架构收敛 / 3-2
            # FUNCTION: _build_default_humanoid_rom_joints
            # PURPOSE: Set the forearm.L X interval to the existing anatomy and actuator intersection.
            # REASON: Keep neutral extension and the existing flexion direction.
            # [INTRODUCED 2026-12-02T17:05:25+08:00]
            # TASK: 全身统一架构收敛 / 3-4
            # FUNCTION: _build_default_humanoid_rom_joints
            # PURPOSE: Use zero nominal bounds for forearm.L's non-independent axes.
            # REASON: Execution and measurement slack are separate from anatomical rotation coordinates.
            min_deg=(0.0, -85.0, 0.0),
            max_deg=(145.0, 85.0, 0.0),
            local_axis_description="X=Elbow flexion (0 to +145 deg), Y=Pronation/supination, Z=Non-independent, nominal zero",
            source="Morrey et al. (1985); Kapandji Vol 1 p. 78",
            engineering_notes="Elbow hinge with radioulnar axial pronation/supination.",
        ),
        JointLimitSpec(
            joint_id="hand_L",
            bone_name="hand.L",
            allowed_dofs=("X", "Y", "Z"),
            constraint_mode=ConstraintMode.BOX_EULER,
            # [INTRODUCED 2026-12-02T15:57:51+08:00]
            # TASK: 全身统一架构收敛 / 3-1
            # FUNCTION: _build_default_humanoid_rom_joints
            # PURPOSE: Map hand.L motion directions to the rest bone axes.
            # REASON: Preserve the existing anatomical magnitudes on the correct signed axes.
            # X: Palmar flexion (-70 deg) / Dorsiflexion (+60 deg)
            # Y: Wrist axial twist (+/-20 deg, residual)
            # Z: Radial/ulnar deviation (+/-30 deg)
            min_deg=(-70.0, -20.0, -30.0),
            max_deg=(60.0, 20.0, 30.0),
            local_axis_description="X=Palmar flexion(-)/dorsiflexion(+), Y=Axial twist, Z=Radial/ulnar deviation",
            source="Kapandji Vol 1 p. 144; Ryu et al. (1991)",
            engineering_notes="Radiocarpal wrist joint.",
        ),

        # ---------------------------------------------------------------------
        # 3. Right Upper Limb (Shoulder, Arm, Forearm, Hand) - Mirrored
        # ---------------------------------------------------------------------
        JointLimitSpec(
            joint_id="shoulder_R",
            bone_name="shoulder.R",
            allowed_dofs=("X", "Y", "Z"),
            constraint_mode=ConstraintMode.BOX_EULER,
            # [INTRODUCED 2026-12-02T15:57:51+08:00]
            # TASK: 全身统一架构收敛 / 3-1
            # FUNCTION: _build_default_humanoid_rom_joints
            # PURPOSE: Map shoulder.R motion directions to the rest bone axes.
            # REASON: Preserve the existing anatomical magnitudes on the correct signed axes.
            # X: Elevation (+30 deg) / Depression (-10 deg)
            # Y: Clavicle axial roll (+/-10 deg)
            # Z: Protraction (+20 deg) / Retraction (-15 deg)
            # shoulder.R: Y=(1,0,0) right, X=(0,-1,0) back, Z=(0,0,1) up
            min_deg=(-10.0, -10.0, -15.0),
            max_deg=(30.0, 10.0, 20.0),
            local_axis_description="X=Elevation(+)/depression(-), Y=Axial roll, Z=Protraction(+)/retraction(-)",
            source="Inman et al. (1944); Kapandji Vol 1 p. 54",
            engineering_notes="Mirrored right scapulothoracic elevation.",
        ),
        JointLimitSpec(
            joint_id="upper_arm_R",
            bone_name="upper_arm.R",
            allowed_dofs=("X", "Y", "Z"),
            constraint_mode=ConstraintMode.ELLIPTICAL_CONE,
            # upper_arm.R: Y=(0,0,-1) down, X=(1,0,0) right(outward!), Z=(0,1,0) forward
            # X: Forward pitch/flexion (+160 deg) / Extension backward (-50 deg)
            # Y: Internal/external humeral twist (+/-80 deg)
            # Z: Abduction outward (-150 deg) / Adduction across chest (+30 deg) (inverted Z sign vs Left!)
            min_deg=(-50.0, -80.0, -150.0),
            max_deg=(160.0, 80.0, 30.0),
            compound_cone_max_deg=165.0,
            local_axis_description="X=Flexion/Extension(fwd/back), Y=Humeral axial twist, Z=Abduction(-150)/Adduction(+30)",
            source="Kapandji Vol 1 p. 14; AAOS (1994)",
            engineering_notes="Mirrored right glenohumeral ball-and-socket (Z axis sign flipped for abduction).",
        ),
        JointLimitSpec(
            joint_id="forearm_R",
            bone_name="forearm.R",
            allowed_dofs=("X", "Y"),
            constraint_mode=ConstraintMode.HINGE_1D,
            # [INTRODUCED 2026-12-02T16:12:12+08:00]
            # TASK: 全身统一架构收敛 / 3-2
            # FUNCTION: _build_default_humanoid_rom_joints
            # PURPOSE: Set the forearm.R X interval to the existing anatomy and actuator intersection.
            # REASON: Keep neutral extension and the existing flexion direction.
            # [INTRODUCED 2026-12-02T17:05:25+08:00]
            # TASK: 全身统一架构收敛 / 3-4
            # FUNCTION: _build_default_humanoid_rom_joints
            # PURPOSE: Use zero nominal bounds for forearm.R's non-independent axes.
            # REASON: Execution and measurement slack are separate from anatomical rotation coordinates.
            min_deg=(0.0, -85.0, 0.0),
            max_deg=(145.0, 85.0, 0.0),
            local_axis_description="X=Elbow flexion (0 to +145 deg), Y=Pronation/supination, Z=Non-independent, nominal zero",
            source="Morrey et al. (1985); Kapandji Vol 1 p. 78",
            engineering_notes="Mirrored right elbow hinge.",
        ),
        JointLimitSpec(
            joint_id="hand_R",
            bone_name="hand.R",
            allowed_dofs=("X", "Y", "Z"),
            constraint_mode=ConstraintMode.BOX_EULER,
            # [INTRODUCED 2026-12-02T15:57:51+08:00]
            # TASK: 全身统一架构收敛 / 3-1
            # FUNCTION: _build_default_humanoid_rom_joints
            # PURPOSE: Map hand.R motion directions to the rest bone axes.
            # REASON: Preserve the existing anatomical magnitudes on the correct signed axes.
            # X: Palmar flexion (-70 deg) / Dorsiflexion (+60 deg)
            min_deg=(-70.0, -20.0, -30.0),
            max_deg=(60.0, 20.0, 30.0),
            local_axis_description="X=Palmar flexion(-)/dorsiflexion(+), Y=Axial twist, Z=Radial/ulnar deviation",
            source="Kapandji Vol 1 p. 144; Ryu et al. (1991)",
            engineering_notes="Mirrored right wrist joint.",
        ),

        # ---------------------------------------------------------------------
        # 4. Left Lower Limb (Thigh, Shin, Foot)
        # ---------------------------------------------------------------------
        JointLimitSpec(
            joint_id="thigh_L",
            bone_name="thigh.L",
            allowed_dofs=("X", "Y", "Z"),
            constraint_mode=ConstraintMode.ELLIPTICAL_CONE,
            # thigh.L: Y=(0,0,-1) down, X=(1,0,0) right(inward), Z=(0,1,0) forward
            # X: Hip flexion forward (+120 deg) / Extension backward (-25 deg)
            # Y: Internal/external femoral rotation (+/-40 deg)
            # Z: Abduction outward (+50 deg) / Adduction inward across midline (-25 deg)
            min_deg=(-25.0, -40.0, -25.0),
            max_deg=(120.0, 40.0, 50.0),
            compound_cone_max_deg=125.0,
            local_axis_description="X=Hip Flex/Ext(fwd/back), Y=Femoral twist, Z=Abduction(+50)/Adduction(-25)",
            source="Kapandji Vol 2 p. 14; Winter (2009); Roach et al. (1991)",
            engineering_notes="Acetabulofemoral hip ball-and-socket joint.",
        ),
        JointLimitSpec(
            joint_id="shin_L",
            bone_name="shin.L",
            allowed_dofs=("X",),
            constraint_mode=ConstraintMode.HINGE_1D,
            # shin.L: Y=(0,0,-1) down, X=(1,0,0) right, Z=(0,1,0) forward
            # X: Knee flexion backward (-145 deg) to straight (0 deg)
            # Y and Z: Non-independent axes with zero nominal angles
            # [INTRODUCED 2026-12-02T16:12:12+08:00]
            # TASK: 全身统一架构收敛 / 3-2
            # FUNCTION: _build_default_humanoid_rom_joints
            # PURPOSE: Set the shin.L X interval to the existing anatomy and actuator intersection.
            # REASON: Keep neutral extension and the existing flexion direction.
            # [INTRODUCED 2026-12-02T17:05:25+08:00]
            # TASK: 全身统一架构收敛 / 3-4
            # FUNCTION: _build_default_humanoid_rom_joints
            # PURPOSE: Use zero nominal bounds for shin.L's non-independent axes.
            # REASON: Execution and measurement slack are separate from anatomical rotation coordinates.
            min_deg=(-145.0, 0.0, 0.0),
            max_deg=(0.0, 0.0, 0.0),
            local_axis_description="X=Knee flexion (-145 to 0 deg), Y and Z=Non-independent, nominal zero",
            source="Kapandji Vol 2 p. 76; Winter (2009)",
            engineering_notes="Tibiofemoral knee hinge with neutral extension at zero.",
        ),
        JointLimitSpec(
            joint_id="foot_L",
            bone_name="foot.L",
            allowed_dofs=("X", "Y", "Z"),
            constraint_mode=ConstraintMode.BOX_EULER,
            # [INTRODUCED 2026-12-02T15:57:51+08:00]
            # TASK: 全身统一架构收敛 / 3-1
            # FUNCTION: _build_default_humanoid_rom_joints
            # PURPOSE: Map foot.L motion directions to the rest bone axes.
            # REASON: Preserve the existing anatomical magnitudes on the correct signed axes.
            # X: Plantarflexion (-45 deg) / Dorsiflexion (+25 deg)
            # Y: Inversion/eversion (-25 to +20 deg)
            # foot.L: Y=(0, 0.97, -0.23), Z=(0, 0.23, 0.97), X=(1, 0, 0)
            # Z: Abduction/adduction (+/-15 deg)
            min_deg=(-45.0, -25.0, -15.0),
            max_deg=(25.0, 20.0, 15.0),
            local_axis_description="X=Plantarflexion(-)/dorsiflexion(+), Y=Inversion/eversion, Z=Abduction/adduction",
            source="Kapandji Vol 2 p. 158; Siegler et al. (1988)",
            engineering_notes="Talocrural & subtalar ankle joint complex.",
        ),

        # ---------------------------------------------------------------------
        # 5. Right Lower Limb (Thigh, Shin, Foot) - Mirrored
        # ---------------------------------------------------------------------
        JointLimitSpec(
            joint_id="thigh_R",
            bone_name="thigh.R",
            allowed_dofs=("X", "Y", "Z"),
            constraint_mode=ConstraintMode.ELLIPTICAL_CONE,
            # thigh.R: Y=(0,0,-1) down, X=(1,0,0) right(outward!), Z=(0,1,0) forward
            # X: Hip flexion forward (+120 deg) / Extension backward (-25 deg)
            # Y: Internal/external femoral rotation (+/-40 deg)
            # Z: Abduction outward (-50 deg) / Adduction inward across midline (+25 deg) (inverted Z sign vs Left!)
            min_deg=(-25.0, -40.0, -50.0),
            max_deg=(120.0, 40.0, 25.0),
            compound_cone_max_deg=125.0,
            local_axis_description="X=Hip Flex/Ext, Y=Femoral twist, Z=Abduction(-50)/Adduction(+25)",
            source="Kapandji Vol 2 p. 14; Winter (2009)",
            engineering_notes="Mirrored right acetabulofemoral hip (Z axis sign flipped for abduction).",
        ),
        JointLimitSpec(
            joint_id="shin_R",
            bone_name="shin.R",
            allowed_dofs=("X",),
            constraint_mode=ConstraintMode.HINGE_1D,
            # [INTRODUCED 2026-12-02T16:12:12+08:00]
            # TASK: 全身统一架构收敛 / 3-2
            # FUNCTION: _build_default_humanoid_rom_joints
            # PURPOSE: Set the shin.R X interval to the existing anatomy and actuator intersection.
            # REASON: Keep neutral extension and the existing flexion direction.
            # [INTRODUCED 2026-12-02T17:05:25+08:00]
            # TASK: 全身统一架构收敛 / 3-4
            # FUNCTION: _build_default_humanoid_rom_joints
            # PURPOSE: Use zero nominal bounds for shin.R's non-independent axes.
            # REASON: Execution and measurement slack are separate from anatomical rotation coordinates.
            min_deg=(-145.0, 0.0, 0.0),
            max_deg=(0.0, 0.0, 0.0),
            local_axis_description="X=Knee flexion (-145 to 0 deg), Y and Z=Non-independent, nominal zero",
            source="Kapandji Vol 2 p. 76; Winter (2009)",
            engineering_notes="Mirrored right tibiofemoral knee hinge with neutral extension at zero.",
        ),
        JointLimitSpec(
            joint_id="foot_R",
            bone_name="foot.R",
            allowed_dofs=("X", "Y", "Z"),
            constraint_mode=ConstraintMode.BOX_EULER,
            # [INTRODUCED 2026-12-02T15:57:51+08:00]
            # TASK: 全身统一架构收敛 / 3-1
            # FUNCTION: _build_default_humanoid_rom_joints
            # PURPOSE: Map foot.R motion directions to the rest bone axes.
            # REASON: Preserve the existing anatomical magnitudes on the correct signed axes.
            # X: Plantarflexion (-45 deg) / Dorsiflexion (+25 deg)
            # Y: Mirrored inversion/eversion (-20 to +25 deg)
            min_deg=(-45.0, -20.0, -15.0),
            max_deg=(25.0, 25.0, 15.0),
            local_axis_description="X=Plantarflexion(-)/dorsiflexion(+), Y=Inversion/eversion, Z=Abduction/adduction",
            source="Kapandji Vol 2 p. 158; Siegler et al. (1988)",
            engineering_notes="Mirrored right ankle joint complex.",
        ),
    ]

    # [INTRODUCED 2026-12-02T20:33:50+08:00]
    # TASK: 全身统一架构收敛 / 3-8
    # FUNCTION: _build_default_humanoid_rom_joints
    # PURPOSE: Check unique joint definitions and standard skeleton coverage.
    # REASON: Prevent dictionary construction from masking duplicate or missing default specifications.
    bone_names = set()
    joint_ids = set()
    anatomical_bones = BONE_HIERARCHY.keys() - {"root", "pelvis"}
    for spec in specs:
        if not isinstance(spec, JointLimitSpec):
            raise ValueError("DefaultHumanoidROM entries must be JointLimitSpec objects")
        if spec.bone_name not in anatomical_bones:
            raise ValueError(f"DefaultHumanoidROM: {spec.bone_name!r} is not an anatomical bone")
        if spec.bone_name in bone_names:
            raise ValueError(f"DefaultHumanoidROM: duplicate bone_name {spec.bone_name!r}")
        if spec.joint_id in joint_ids:
            raise ValueError(f"DefaultHumanoidROM: duplicate joint_id {spec.joint_id!r}")
        bone_names.add(spec.bone_name)
        joint_ids.add(spec.joint_id)
    missing = anatomical_bones - bone_names
    if missing:
        raise ValueError(f"DefaultHumanoidROM: missing anatomical specifications for {', '.join(sorted(missing))}")
    return {spec.bone_name: spec for spec in specs}


DEFAULT_HUMANOID_ROM_MODEL: JointModel = JointModel(
    model_name="DefaultHumanoidROM",
    joints=_build_default_humanoid_rom_joints(),
    notes=(
        "Standard 17-joint humanoid ROM model based on Kapandji, Winter, AAOS, and White & Panjabi. "
        "Root and Pelvis are excluded as non-joint floating base frames."
    ),
)


# =============================================================================
# Helper Constructors
# =============================================================================

def create_custom_joint_model(
    model_name: str,
    joint_specs: Sequence[JointLimitSpec],
    notes: str = "User custom joint model",
) -> JointModel:
    """Construct a custom JointModel from a sequence of JointLimitSpec objects."""
    # [INTRODUCED 2026-12-02T20:33:50+08:00]
    # TASK: 全身统一架构收敛 / 3-8
    # FUNCTION: create_custom_joint_model
    # PURPOSE: Reject malformed, unknown and duplicate custom joint definitions.
    # REASON: Preserve explicit anatomical subsets without losing entries during dictionary construction.
    joints = {}
    joint_ids = set()
    for spec in joint_specs:
        if not isinstance(spec, JointLimitSpec):
            raise ValueError(f"JointModel {model_name!r}: joint_specs entries must be JointLimitSpec objects")
        bone_name = spec.bone_name
        if bone_name in ("root", "pelvis") or bone_name not in BONE_HIERARCHY:
            raise ValueError(f"JointModel {model_name!r}: {bone_name!r} is not an anatomical bone")
        if bone_name in joints:
            raise ValueError(f"JointModel {model_name!r}: duplicate bone_name {bone_name!r}")
        if spec.joint_id in joint_ids:
            raise ValueError(f"JointModel {model_name!r}: duplicate joint_id {spec.joint_id!r}")
        joints[bone_name] = spec
        joint_ids.add(spec.joint_id)
    return JointModel(
        model_name=model_name,
        joints=joints,
        notes=notes,
    )
