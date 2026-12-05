"""Rigid link inertia tensors and whole-body angular momentum model (Task 6G-B).

Implements the inertial properties of human mass segments and evaluates the whole-body
inertia tensor and angular momentum relative to the whole-body Center of Mass (CoM).

Key Capabilities:
- Defines mathematically rigorous 3x3 symmetric InertiaTensor data structure supporting:
  * Sylvester criterion positive-definiteness check
  * Exact Cardano principal moments of inertia (eigenvalues)
  * SO(3) coordinate transformation (R * I * R^T)
  * 3D Parallel Axis Theorem (Steiner's theorem)
- Provides configurable segment geometric models (ellipsoids, cylinders, boxes, elliptic cylinders)
  conforming to biomechanical literature (Dempster 1955, Hanavan 1964, Winter 2009).
- Evaluates whole-body inertia tensor relative to whole-body CoM:
  * Translation invariant: whole-body translation does not alter inertia relative to CoM.
  * Rotation covariant: whole-body rotation transforms inertia according to tensor laws.
  * Reflects postural changes (tuck vs extend, limb raising).
- Computes multi-link whole-body angular momentum relative to CoM:
  * Spin angular momentum (segment rotation about own CoM: I_world * omega)
  * Orbital angular momentum (segment CoM orbital motion relative to body CoM: r x (m * v))
  * Analytically consistent with rigid-body formula I_body * omega under rigid body rotation.
- Seamless integration with BodyPoseSnapshot, BodyVelocityState, and MotionState.
"""

from dataclasses import dataclass, field, replace
import math
from numbers import Real
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import bpy
from mathutils import Matrix, Quaternion, Vector

from src.human_model import (
    FOOT_NOMINAL_LENGTH,
    FOREARM_LENGTH,
    HAND_LENGTH,
    HEAD_LENGTH,
    HumanModel,
    PELVIS_LENGTH,
    SHIN_LENGTH,
    THIGH_LENGTH,
    TORSO_LENGTH,
    UPPER_ARM_LENGTH,
)
from src.motion.rigid_link import (
    BodyMassDistribution,
    DEMPSTER_WINTER_15_SEGMENT_MODEL,
    DEMPSTER_13_SEGMENT_MODEL,
    RigidSegmentSpec,
    SegmentCoMResult,
    WholeBodyCoMResult,
    compute_whole_body_com,
)
from src.motion.body_kinematics import (
    BodyPoseSnapshot,
    BodyVelocityState,
    BodyMotionState,
    compute_body_geometric_jacobians,
)
from src.motion.forward_dynamics import (
    InertiaTensor3x3,
    vec3_add,
    vec3_sub,
    vec3_scale,
    vec3_cross,
)


# =============================================================================
# 1. InertiaTensor 3x3 Symmetric Matrix Representation
# =============================================================================

@dataclass(frozen=True)
class InertiaTensor:
    """Rigorous 3x3 symmetric inertia tensor representation in SI units (kg*m^2).

    Matrix form:
        [ I_xx   I_xy   I_xz ]
        [ I_xy   I_yy   I_yz ]
        [ I_xz   I_yz   I_zz ]
    """
    ixx: float
    iyy: float
    izz: float
    ixy: float = 0.0
    ixz: float = 0.0
    iyz: float = 0.0

    @classmethod
    def from_diagonal(cls, ixx: float, iyy: float, izz: float) -> "InertiaTensor":
        """Construct diagonal inertia tensor (principal axes aligned)."""
        return cls(ixx=float(ixx), iyy=float(iyy), izz=float(izz), ixy=0.0, ixz=0.0, iyz=0.0)

    @classmethod
    def from_matrix(cls, mat: Sequence[Sequence[float]]) -> "InertiaTensor":
        """Construct InertiaTensor from a 3x3 matrix-like object."""
        ixx = float(mat[0][0])
        iyy = float(mat[1][1])
        izz = float(mat[2][2])
        ixy = 0.5 * (float(mat[0][1]) + float(mat[1][0]))
        ixz = 0.5 * (float(mat[0][2]) + float(mat[2][0]))
        iyz = 0.5 * (float(mat[1][2]) + float(mat[2][1]))
        return cls(ixx=ixx, iyy=iyy, izz=izz, ixy=ixy, ixz=ixz, iyz=iyz)

    @classmethod
    def zero(cls) -> "InertiaTensor":
        """Construct zero inertia tensor."""
        return cls(ixx=0.0, iyy=0.0, izz=0.0, ixy=0.0, ixz=0.0, iyz=0.0)

    def to_matrix(self) -> Matrix:
        """Convert to a Blender mathutils.Matrix (3x3)."""
        return Matrix((
            (self.ixx, self.ixy, self.ixz),
            (self.ixy, self.iyy, self.iyz),
            (self.ixz, self.iyz, self.izz),
        ))

    def to_tuple(self) -> Tuple[Tuple[float, float, float], ...]:
        """Convert to nested 3x3 tuple of floats."""
        return (
            (self.ixx, self.ixy, self.ixz),
            (self.ixy, self.iyy, self.iyz),
            (self.ixz, self.iyz, self.izz),
        )

    def is_symmetric(self, tol: float = 1e-7) -> bool:
        """By construction, InertiaTensor stores symmetric off-diagonals."""
        return True

    def is_positive_definite(self, tol: float = 1e-8) -> bool:
        """Check positive-definiteness: all principal moments (eigenvalues) > tol."""
        e1, e2, e3 = self.principal_moments()
        return (e1 > tol) and (e2 > tol) and (e3 > tol)

    def determinant(self) -> float:
        """Determinant of the 3x3 inertia matrix."""
        return (
            self.ixx * (self.iyy * self.izz - self.iyz * self.iyz)
            - self.ixy * (self.ixy * self.izz - self.iyz * self.ixz)
            + self.ixz * (self.ixy * self.iyz - self.iyy * self.ixz)
        )

    def trace(self) -> float:
        """Trace of the inertia matrix I_xx + I_yy + I_zz."""
        return self.ixx + self.iyy + self.izz

    def principal_moments(self) -> Tuple[float, float, float]:
        """Compute the 3 principal moments of inertia (eigenvalues) via Cardano's analytical algorithm."""
        m = self.to_matrix()
        p1 = m[0][1] ** 2 + m[0][2] ** 2 + m[1][2] ** 2
        q = (m[0][0] + m[1][1] + m[2][2]) / 3.0

        if p1 < 1e-14:
            vals = sorted([m[0][0], m[1][1], m[2][2]])
            return (vals[0], vals[1], vals[2])

        p2 = (m[0][0] - q) ** 2 + (m[1][1] - q) ** 2 + (m[2][2] - q) ** 2 + 2.0 * p1
        p = math.sqrt(p2 / 6.0)
        if p < 1e-14:
            return (q, q, q)

        inv_p = 1.0 / p
        b00 = (m[0][0] - q) * inv_p
        b11 = (m[1][1] - q) * inv_p
        b22 = (m[2][2] - q) * inv_p
        b01 = m[0][1] * inv_p
        b02 = m[0][2] * inv_p
        b12 = m[1][2] * inv_p

        det_b = (
            b00 * (b11 * b22 - b12 * b12)
            - b01 * (b01 * b22 - b12 * b02)
            + b02 * (b01 * b12 - b11 * b02)
        )
        r = det_b / 2.0
        r = max(-1.0, min(1.0, r))

        phi = math.acos(r) / 3.0
        eig1 = q + 2.0 * p * math.cos(phi)
        eig3 = q + 2.0 * p * math.cos(phi + 2.0 * math.pi / 3.0)
        eig2 = 3.0 * q - eig1 - eig3
        vals = sorted([eig1, eig2, eig3])
        return (vals[0], vals[1], vals[2])

    def rotate(self, r_mat: Union[Matrix, Sequence[Sequence[float]]]) -> "InertiaTensor":
        """Transform tensor into a new coordinate frame: I_new = R * I * R^T."""
        m_in = self.to_matrix()
        r = Matrix(r_mat).to_3x3() if not isinstance(r_mat, Matrix) else r_mat.to_3x3()
        m_out = r @ m_in @ r.transposed()
        return InertiaTensor.from_matrix(m_out)

    def parallel_axis(self, mass_kg: float, offset: Sequence[float]) -> "InertiaTensor":
        """Apply 3D Parallel Axis Theorem (Steiner's Theorem):

        I_offset = I_com + mass * ( ||r||^2 * E_3 - r * r^T )
        where offset r = (x, y, z) is the displacement vector from CoM to the new reference point.
        """
        x, y, z = float(offset[0]), float(offset[1]), float(offset[2])
        m = float(mass_kg)
        r_sq = x * x + y * y + z * z

        d_ixx = m * (r_sq - x * x)   # m * (y^2 + z^2)
        d_iyy = m * (r_sq - y * y)   # m * (x^2 + z^2)
        d_izz = m * (r_sq - z * z)   # m * (x^2 + y^2)
        d_ixy = -m * (x * y)
        d_ixz = -m * (x * z)
        d_iyz = -m * (y * z)

        return InertiaTensor(
            ixx=self.ixx + d_ixx,
            iyy=self.iyy + d_iyy,
            izz=self.izz + d_izz,
            ixy=self.ixy + d_ixy,
            ixz=self.ixz + d_ixz,
            iyz=self.iyz + d_iyz,
        )

    def multiply(self, vec: Sequence[float]) -> Vector:
        """Multiply tensor by 3D angular velocity vector: H = I * omega."""
        vx, vy, vz = float(vec[0]), float(vec[1]), float(vec[2])
        return Vector((
            self.ixx * vx + self.ixy * vy + self.ixz * vz,
            self.ixy * vx + self.iyy * vy + self.iyz * vz,
            self.ixz * vx + self.iyz * vy + self.izz * vz,
        ))

    def frobenius_norm(self) -> float:
        """Compute Frobenius norm of the 3x3 inertia matrix."""
        return math.sqrt(
            self.ixx ** 2 + self.iyy ** 2 + self.izz ** 2
            + 2.0 * (self.ixy ** 2 + self.ixz ** 2 + self.iyz ** 2)
        )

    def __add__(self, other: "InertiaTensor") -> "InertiaTensor":
        return InertiaTensor(
            ixx=self.ixx + other.ixx,
            iyy=self.iyy + other.iyy,
            izz=self.izz + other.izz,
            ixy=self.ixy + other.ixy,
            ixz=self.ixz + other.ixz,
            iyz=self.iyz + other.iyz,
        )

    def __sub__(self, other: "InertiaTensor") -> "InertiaTensor":
        return InertiaTensor(
            ixx=self.ixx - other.ixx,
            iyy=self.iyy - other.iyy,
            izz=self.izz - other.izz,
            ixy=self.ixy - other.ixy,
            ixz=self.ixz - other.ixz,
            iyz=self.iyz - other.iyz,
        )

    def __mul__(self, scalar: float) -> "InertiaTensor":
        s = float(scalar)
        return InertiaTensor(
            ixx=self.ixx * s,
            iyy=self.iyy * s,
            izz=self.izz * s,
            ixy=self.ixy * s,
            ixz=self.ixz * s,
            iyz=self.iyz * s,
        )


# =============================================================================
# 2. Segment Geometry & Local Inertia Model
# =============================================================================

@dataclass(frozen=True)
class SegmentGeometrySpec:
    """Configurable geometric specification used to compute a segment's local inertia tensor.

    Bone coordinate frame conventions (CharacterArmature):
        +Y: Longitudinal axis (from bone head/proximal to bone tail/distal).
        +X: Lateral / transverse axis (character right).
        +Z: Anterior-posterior / sagittal axis (character front/back or dorsal/ventral).

    Attributes:
        segment_id: Unique segment identifier matching RigidSegmentSpec.
        shape_type: Geometric primitive approximation:
            - 'cylinder': Circular cylinder along longitudinal +Y (radius, length).
            - 'elliptic_cylinder': Elliptical cylinder along +Y (radius_x, radius_z, length).
            - 'ellipsoid': 3D Ellipsoid (semi-axes radius_x, radius_y, radius_z).
            - 'box': Rectangular cuboid (dim_x, dim_y, dim_z).
            - 'custom': Directly specified custom diagonal inertia moments.
        radius_x: Semi-axis along local X (meters).
        radius_y: Semi-axis along local Y (meters). For ellipsoid, half-length.
        radius_z: Semi-axis along local Z (meters).
        nominal_length: Reference segment length (meters).
        dim_x: Box dimension along local X (meters).
        dim_y: Box dimension along local Y (meters).
        dim_z: Box dimension along local Z (meters).
        custom_moments: Optional (I_xx, I_yy, I_zz) for 'custom' shape_type.
        description: Biomechanical notes or references.
    """
    segment_id: str
    shape_type: str = "cylinder"
    radius_x: float = 0.05
    radius_y: float = 0.05
    radius_z: float = 0.05
    nominal_length: float = 0.30
    dim_x: float = 0.0
    dim_y: float = 0.0
    dim_z: float = 0.0
    custom_moments: Optional[Tuple[float, float, float]] = None
    description: str = ""

    def compute_local_tensor(
        self,
        mass_kg: float,
        actual_length: Optional[float] = None,
    ) -> InertiaTensor:
        """Compute the segment's local inertia tensor relative to its own CoM (kg*m^2).

        In local bone coordinates, longitudinal axis is +Y.
        """
        if mass_kg <= 0.0:
            raise ValueError(f"Segment '{self.segment_id}' mass must be > 0, got {mass_kg}")

        length = actual_length if actual_length is not None and actual_length > 0.0 else self.nominal_length
        m = mass_kg

        if self.shape_type == "custom" and self.custom_moments is not None:
            return InertiaTensor.from_diagonal(
                self.custom_moments[0],
                self.custom_moments[1],
                self.custom_moments[2],
            )

        if self.shape_type == "cylinder":
            # Circular cylinder along Y axis:
            # I_yy = 0.5 * m * r^2
            # I_xx = I_zz = (1/12) * m * (3 * r^2 + L^2)
            r = self.radius_x
            iyy = 0.5 * m * (r * r)
            ixx = (1.0 / 12.0) * m * (3.0 * r * r + length * length)
            izz = ixx
            return InertiaTensor.from_diagonal(ixx, iyy, izz)

        if self.shape_type == "elliptic_cylinder":
            # Elliptical cylinder along Y axis (semi-axes rx, rz):
            # I_yy = 0.25 * m * (rx^2 + rz^2)
            # I_xx = (1/12) * m * (3 * rz^2 + L^2)
            # I_zz = (1/12) * m * (3 * rx^2 + L^2)
            rx = self.radius_x
            rz = self.radius_z
            iyy = 0.25 * m * (rx * rx + rz * rz)
            ixx = (1.0 / 12.0) * m * (3.0 * rz * rz + length * length)
            izz = (1.0 / 12.0) * m * (3.0 * rx * rx + length * length)
            return InertiaTensor.from_diagonal(ixx, iyy, izz)

        if self.shape_type == "ellipsoid":
            # Ellipsoid with semi-axes a=rx, b=ry, c=rz:
            # I_xx = (1/5) * m * (b^2 + c^2)
            # I_yy = (1/5) * m * (a^2 + c^2)
            # I_zz = (1/5) * m * (a^2 + b^2)
            a = self.radius_x
            b = self.radius_y if self.radius_y > 0.0 else (length * 0.5)
            c = self.radius_z
            ixx = 0.2 * m * (b * b + c * c)
            iyy = 0.2 * m * (a * a + c * c)
            izz = 0.2 * m * (a * a + b * b)
            return InertiaTensor.from_diagonal(ixx, iyy, izz)

        if self.shape_type == "box":
            # Rectangular cuboid with dimensions dx, dy, dz:
            # I_xx = (1/12) * m * (dy^2 + dz^2)
            # I_yy = (1/12) * m * (dx^2 + dz^2)
            # I_zz = (1/12) * m * (dx^2 + dy^2)
            dx = self.dim_x if self.dim_x > 0.0 else (self.radius_x * 2.0)
            dy = self.dim_y if self.dim_y > 0.0 else length
            dz = self.dim_z if self.dim_z > 0.0 else (self.radius_z * 2.0)
            ixx = (1.0 / 12.0) * m * (dy * dy + dz * dz)
            iyy = (1.0 / 12.0) * m * (dx * dx + dz * dz)
            izz = (1.0 / 12.0) * m * (dx * dx + dy * dy)
            return InertiaTensor.from_diagonal(ixx, iyy, izz)

        # Fallback generic slender rod
        ixx = (1.0 / 12.0) * m * (length * length)
        iyy = 0.001 * m
        izz = ixx
        return InertiaTensor.from_diagonal(ixx, iyy, izz)


@dataclass(frozen=True)
class BodyInertiaModel:
    """Whole-body inertia model mapping mass distribution to segment geometric parameters."""
    model_name: str
    source: str
    mass_distribution: BodyMassDistribution
    geometries: Dict[str, SegmentGeometrySpec] = field(default_factory=dict)

    def get_geometry(self, segment_id: str) -> SegmentGeometrySpec:
        """Retrieve the geometry specification for a segment."""
        if segment_id in self.geometries:
            return self.geometries[segment_id]
        seg_spec = self.mass_distribution.get_segment(segment_id)
        # Default fallback geometry
        return SegmentGeometrySpec(
            segment_id=segment_id,
            shape_type="cylinder",
            radius_x=0.05,
            nominal_length=seg_spec.nominal_length,
        )

    def with_overrides(
        self,
        geometry_overrides: Dict[str, SegmentGeometrySpec],
        new_name: Optional[str] = None,
    ) -> "BodyInertiaModel":
        """Return a new BodyInertiaModel with updated segment geometries."""
        updated = dict(self.geometries)
        updated.update(geometry_overrides)
        return BodyInertiaModel(
            model_name=new_name or f"{self.model_name}_Custom",
            source=f"Derived from {self.source} with overrides",
            mass_distribution=self.mass_distribution,
            geometries=updated,
        )


# =============================================================================
# 3. Standard Predefined Anthropometric Inertia Models
# =============================================================================

# Standard 15-Segment Inertia Model based on Winter (2009) and Hanavan (1964)
# Approximates segments as ellipsoids, elliptical cylinders, circular cylinders, and boxes.
DEFAULT_15_SEGMENT_INERTIA_MODEL = BodyInertiaModel(
    model_name="WinterHanavan15",
    source="Winter (2009) Table 4.1 / Hanavan (1964) standard anthropometric geometric solids",
    mass_distribution=DEMPSTER_WINTER_15_SEGMENT_MODEL,
    geometries={
        "head": SegmentGeometrySpec(
            segment_id="head",
            shape_type="ellipsoid",
            radius_x=0.080,   # Half-breadth 8 cm
            radius_y=0.110,   # Half-height 11 cm
            radius_z=0.090,   # Half-depth 9 cm
            nominal_length=HEAD_LENGTH,
            description="Head modeled as triaxial ellipsoid",
        ),
        "torso": SegmentGeometrySpec(
            segment_id="torso",
            shape_type="elliptic_cylinder",
            radius_x=0.150,   # Chest half-width 15 cm
            radius_z=0.110,   # Chest half-depth 11 cm
            nominal_length=TORSO_LENGTH,
            description="Thorax & Abdomen modeled as elliptical cylinder",
        ),
        "pelvis": SegmentGeometrySpec(
            segment_id="pelvis",
            shape_type="elliptic_cylinder",
            radius_x=0.160,   # Hip half-width 16 cm
            radius_z=0.120,   # Hip half-depth 12 cm
            nominal_length=PELVIS_LENGTH,
            description="Pelvis modeled as elliptical cylinder",
        ),
        "upper_arm_L": SegmentGeometrySpec(
            segment_id="upper_arm_L",
            shape_type="cylinder",
            radius_x=0.045,   # Radius 4.5 cm
            nominal_length=UPPER_ARM_LENGTH,
            description="Left Upper Arm modeled as circular cylinder",
        ),
        "upper_arm_R": SegmentGeometrySpec(
            segment_id="upper_arm_R",
            shape_type="cylinder",
            radius_x=0.045,   # Radius 4.5 cm
            nominal_length=UPPER_ARM_LENGTH,
            description="Right Upper Arm modeled as circular cylinder",
        ),
        "forearm_L": SegmentGeometrySpec(
            segment_id="forearm_L",
            shape_type="cylinder",
            radius_x=0.035,   # Radius 3.5 cm
            nominal_length=FOREARM_LENGTH,
            description="Left Forearm modeled as circular cylinder",
        ),
        "forearm_R": SegmentGeometrySpec(
            segment_id="forearm_R",
            shape_type="cylinder",
            radius_x=0.035,   # Radius 3.5 cm
            nominal_length=FOREARM_LENGTH,
            description="Right Forearm modeled as circular cylinder",
        ),
        "hand_L": SegmentGeometrySpec(
            segment_id="hand_L",
            shape_type="box",
            dim_x=0.080,      # Palm breadth 8 cm
            dim_y=0.100,      # Hand length 10 cm
            dim_z=0.025,      # Hand thickness 2.5 cm
            nominal_length=HAND_LENGTH,
            description="Left Hand modeled as rectangular box",
        ),
        "hand_R": SegmentGeometrySpec(
            segment_id="hand_R",
            shape_type="box",
            dim_x=0.080,
            dim_y=0.100,
            dim_z=0.025,
            nominal_length=HAND_LENGTH,
            description="Right Hand modeled as rectangular box",
        ),
        "thigh_L": SegmentGeometrySpec(
            segment_id="thigh_L",
            shape_type="cylinder",
            radius_x=0.075,   # Thigh radius 7.5 cm
            nominal_length=THIGH_LENGTH,
            description="Left Thigh modeled as circular cylinder",
        ),
        "thigh_R": SegmentGeometrySpec(
            segment_id="thigh_R",
            shape_type="cylinder",
            radius_x=0.075,
            nominal_length=THIGH_LENGTH,
            description="Right Thigh modeled as circular cylinder",
        ),
        "shin_L": SegmentGeometrySpec(
            segment_id="shin_L",
            shape_type="cylinder",
            radius_x=0.050,   # Shank radius 5.0 cm
            nominal_length=SHIN_LENGTH,
            description="Left Shank modeled as circular cylinder",
        ),
        "shin_R": SegmentGeometrySpec(
            segment_id="shin_R",
            shape_type="cylinder",
            radius_x=0.050,
            nominal_length=SHIN_LENGTH,
            description="Right Shank modeled as circular cylinder",
        ),
        "foot_L": SegmentGeometrySpec(
            segment_id="foot_L",
            shape_type="box",
            dim_x=0.080,      # Foot breadth 8 cm
            dim_y=0.154,      # Foot length 15.4 cm
            dim_z=0.050,      # Foot height 5 cm
            nominal_length=FOOT_NOMINAL_LENGTH,
            description="Left Foot modeled as rectangular box",
        ),
        "foot_R": SegmentGeometrySpec(
            segment_id="foot_R",
            shape_type="box",
            dim_x=0.080,
            dim_y=0.154,
            dim_z=0.050,
            nominal_length=FOOT_NOMINAL_LENGTH,
            description="Right Foot modeled as rectangular box",
        ),
    },
)

# Standard 13-Segment Inertia Model matching DEMPSTER_13_SEGMENT_MODEL
DEFAULT_13_SEGMENT_INERTIA_MODEL = BodyInertiaModel(
    model_name="WinterHanavan13Combined",
    source="Dempster/Winter with Forearm+Hand combined into LowerArm matching 13 placeholder meshes",
    mass_distribution=DEMPSTER_13_SEGMENT_MODEL,
    geometries={
        "Head": DEFAULT_15_SEGMENT_INERTIA_MODEL.geometries["head"],
        "Torso": DEFAULT_15_SEGMENT_INERTIA_MODEL.geometries["torso"],
        "Pelvis": DEFAULT_15_SEGMENT_INERTIA_MODEL.geometries["pelvis"],
        "UpperArm_L": DEFAULT_15_SEGMENT_INERTIA_MODEL.geometries["upper_arm_L"],
        "UpperArm_R": DEFAULT_15_SEGMENT_INERTIA_MODEL.geometries["upper_arm_R"],
        "LowerArm_L": SegmentGeometrySpec(
            segment_id="LowerArm_L",
            shape_type="cylinder",
            radius_x=0.040,
            nominal_length=0.36,
            description="Combined Left Lower Arm & Hand cylinder",
        ),
        "LowerArm_R": SegmentGeometrySpec(
            segment_id="LowerArm_R",
            shape_type="cylinder",
            radius_x=0.040,
            nominal_length=0.36,
            description="Combined Right Lower Arm & Hand cylinder",
        ),
        "UpperLeg_L": DEFAULT_15_SEGMENT_INERTIA_MODEL.geometries["thigh_L"],
        "UpperLeg_R": DEFAULT_15_SEGMENT_INERTIA_MODEL.geometries["thigh_R"],
        "LowerLeg_L": DEFAULT_15_SEGMENT_INERTIA_MODEL.geometries["shin_L"],
        "LowerLeg_R": DEFAULT_15_SEGMENT_INERTIA_MODEL.geometries["shin_R"],
        "Foot_L": DEFAULT_15_SEGMENT_INERTIA_MODEL.geometries["foot_L"],
        "Foot_R": DEFAULT_15_SEGMENT_INERTIA_MODEL.geometries["foot_R"],
    },
)


# =============================================================================
# 4. Result Dataclasses
# =============================================================================

@dataclass(frozen=True)
class SegmentInertiaState:
    """Evaluated inertial state and angular momentum contribution of a single segment."""
    segment_id: str
    bone_name: str
    mass_kg: float
    world_com: Tuple[float, float, float]
    displacement_from_body_com: Tuple[float, float, float]
    local_inertia: InertiaTensor            # Relative to segment CoM, in bone local frame
    world_inertia_com: InertiaTensor        # Relative to segment CoM, in world frame (R * I * R^T)
    world_inertia_body_com: InertiaTensor   # Relative to whole-body CoM (Parallel Axis Theorem)
    spin_angular_momentum: Tuple[float, float, float]    # World frame (kg*m^2/s)
    orbital_angular_momentum: Tuple[float, float, float] # World frame (kg*m^2/s)
    total_angular_momentum: Tuple[float, float, float]   # World frame (kg*m^2/s)


@dataclass(frozen=True)
class WholeBodyInertiaState:
    """Complete evaluated whole-body inertia tensor and multi-link angular momentum state."""
    time_sec: float
    frame: Optional[int]
    total_mass_kg: float
    com_world: Tuple[float, float, float]
    com_linear_velocity: Tuple[float, float, float]
    inertia_tensor_body_com: InertiaTensor          # Relative to whole-body CoM in world frame
    # With interval velocities, these original estimates combine endpoint geometry with those rates.
    angular_momentum_body_com: Tuple[float, float, float] # Total H = H_spin + H_orbital (kg*m^2/s)
    spin_angular_momentum_total: Tuple[float, float, float]
    orbital_angular_momentum_total: Tuple[float, float, float]
    segments: Dict[str, SegmentInertiaState]
    reference_frame: str = "WORLD_Z_UP"
    reference_point: str = "WHOLE_BODY_COM"
    units: Dict[str, str] = field(default_factory=lambda: {
        "mass": "kg",
        "distance": "m",
        "linear_velocity": "m/s",
        "angular_velocity": "rad/s",
        "inertia": "kg*m^2",
        "angular_momentum": "kg*m^2/s",
    })

    # [INTRODUCED 2026-12-04T13:42:01+08:00] TASK 7-4
    # Keep the interval estimate and its sampled bounds separate from endpoint-geometry momentum.
    interval_angular_momentum_world: Optional[Tuple[float, float, float]] = None
    measurement_interval_sec: Optional[Tuple[float, float]] = None

    @property
    def principal_moments(self) -> Tuple[float, float, float]:
        """Principal moments of inertia (eigenvalues) of the whole body relative to CoM."""
        return self.inertia_tensor_body_com.principal_moments()

    @property
    def angular_momentum_magnitude(self) -> float:
        """Magnitude of whole-body angular momentum vector in kg*m^2/s."""
        hx, hy, hz = self.angular_momentum_body_com
        return math.sqrt(hx * hx + hy * hy + hz * hz)


# =============================================================================
# 5. Core Evaluation Algorithms
# =============================================================================

def compute_whole_body_inertia(
    armature_obj: Optional[bpy.types.Object] = None,
    velocity_state: Optional[BodyVelocityState] = None,
    inertia_model: Optional[BodyInertiaModel] = None,
    update_scene: bool = True,
    time_sec: float = 0.0,
    frame: Optional[int] = None,
    *,
    com_result: Optional[WholeBodyCoMResult] = None,
    # [UPDATED 2026-12-05T20:37:44+08:00] TASK 1-6
    # FUNCTION: compute_whole_body_inertia
    # SOURCE: Initialized HumanModel and the existing inertia pipeline.
    # PURPOSE: Reuse fixed local tensors for matching live rig and tensor inputs.
    # REASON: Preserve the exact segment mass from the CoM result.
    human_model: Optional[HumanModel] = None,
) -> WholeBodyInertiaState:
    """Compute whole-body inertia tensor and angular momentum from an evaluated Blender Armature.

    Non-destructive: Reads evaluated bone matrices without modifying rig or scene.

    Args:
        armature_obj: CharacterArmature object. Defaults to searching scene.
        velocity_state: Optional differential velocity state from Task 6G-A.
            If None, angular momentum is evaluated as zero.
        inertia_model: BodyInertiaModel specification. Defaults to DEFAULT_15_SEGMENT_INERTIA_MODEL.
        update_scene: If True, calls view_layer.update() before evaluation.
        time_sec: Timestamp in seconds.
        frame: Optional frame number.
        com_result: Optional precomputed WholeBodyCoMResult from authoritative frame owner (WBC).

    Returns:
        WholeBodyInertiaState containing whole-body inertia tensor and angular momentum breakdown.
    """
    if armature_obj is None:
        armature_obj = bpy.data.objects.get("CharacterArmature")
    if armature_obj is None or armature_obj.type != "ARMATURE":
        raise RuntimeError("Valid CharacterArmature object not found")

    model = inertia_model if inertia_model is not None else DEFAULT_15_SEGMENT_INERTIA_MODEL
    mass_dist = model.mass_distribution

    # [INTRODUCED 2026-11-27T21:19:40+08:00]
    # FUNCTION: compute_whole_body_inertia.authoritative_com_reuse
    # PURPOSE: Reuse externally supplied WholeBodyCoMResult after verifying mass and segment consistency against inertia model mass_distribution, avoiding duplicate compute_whole_body_com() evaluation in Bridge execution.
    # REASON: TASK 12-C BUG-02
    if com_result is not None:
        if not isinstance(com_result, WholeBodyCoMResult):
            raise TypeError("com_result must be a WholeBodyCoMResult instance")
        if not math.isclose(float(com_result.total_mass_kg), float(mass_dist.total_mass_kg), rel_tol=1e-9, abs_tol=1e-9):
            raise ValueError(
                f"com_result.total_mass_kg ({com_result.total_mass_kg}) does not match inertia model mass_distribution ({mass_dist.total_mass_kg})"
            )
        for seg_spec in mass_dist.segments:
            s_res = com_result.segments.get(seg_spec.segment_id)
            if (
                s_res is None
                or s_res.bone_name != seg_spec.bone_name
                or not math.isclose(float(s_res.mass_ratio), float(seg_spec.mass_ratio), rel_tol=1e-9, abs_tol=1e-9)
            ):
                raise ValueError(
                    f"com_result segment '{seg_spec.segment_id}' is missing or inconsistent with inertia model mass_distribution"
                )
        com_res = com_result
    else:
        # 1. Compute Whole-Body Center of Mass (CoM)
        com_res = compute_whole_body_com(
            armature_obj=armature_obj,
            mass_distribution=mass_dist,
            update_scene=update_scene,
            human_model=human_model,
        )
    # [UPDATED 2026-12-04T19:56:48+08:00] TASK: FIX-2-4
    # FUNCTION: compute_whole_body_inertia
    # PURPOSE: Aggregate the existing measured positions with the candidate's weighted sum.
    # REASON: Keep the full CoM float tuple without converting it to Vector.
    com_world = tuple(
        math.fsum(seg.mass_ratio * com_res.segments[seg.segment_id].world_com[axis] for seg in mass_dist.segments)
        for axis in range(3)
    )

    # Linear velocity of body CoM
    if velocity_state is not None:
        com_vel = Vector(velocity_state.com_linear_velocity)
        t_sec = velocity_state.time_sec
    else:
        com_vel = Vector((0.0, 0.0, 0.0))
        t_sec = time_sec

    # 2. Iterate segments and accumulate inertia and angular momentum
    seg_states: Dict[str, SegmentInertiaState] = {}
    accum_inertia = InertiaTensor.zero()
    total_spin_h = Vector((0.0, 0.0, 0.0))
    total_orbital_h = Vector((0.0, 0.0, 0.0))

    arm_mat_world = armature_obj.matrix_world
    use_fixed_inertias = (
        human_model is not None
        and model is human_model.inertia_model
        and armature_obj == human_model.armature_obj
        and armature_obj.data == human_model.armature_data
        and armature_obj.data.session_uid == human_model.armature_data_uid
    )

    for seg_spec in mass_dist.segments:
        seg_id = seg_spec.segment_id
        s_res = com_res.segments[seg_id]
        pb = armature_obj.pose.bones.get(seg_spec.bone_name)
        if pb is None:
            continue

        # A. Local inertia tensor relative to segment CoM in bone local frame
        # [UPDATED 2026-12-03T00:12:08+08:00]
        # TASK: 全身统一架构收敛 / 5-1
        # FUNCTION: compute_whole_body_inertia
        # PURPOSE: Build the local segment tensor from the static bone length.
        # REASON: Keep inertia geometry independent of evaluated bone deformation.
        actual_length = pb.bone.length
        if (
            use_fixed_inertias
            and actual_length == human_model.bone_rest_lengths[seg_spec.bone_name]
            and s_res.mass_kg == seg_spec.mass_ratio * mass_dist.total_mass_kg
        ):
            local_tensor = human_model.segment_local_inertias[seg_id]
        else:
            local_tensor = model.get_geometry(seg_id).compute_local_tensor(
                mass_kg=s_res.mass_kg,
                actual_length=actual_length,
            )

        # B. World orientation matrix of segment: R_world = (arm_world @ pb.matrix).to_3x3()
        seg_mat_3x3 = (arm_mat_world.to_3x3() @ pb.matrix.to_3x3())
        # Normalize via quaternion to guarantee strictly orthogonal SO(3) matrix
        r_world = seg_mat_3x3.to_quaternion().to_matrix()

        # C. Transform local inertia to world orientation (relative to segment's OWN CoM)
        world_tensor_com_i = local_tensor.rotate(r_world)

        # D. Parallel Axis Theorem to whole-body CoM
        # Displacement vector r_i = segment_com - whole_body_com
        # [UPDATED 2026-12-04T19:56:48+08:00] TASK: FIX-2-4
        # FUNCTION: compute_whole_body_inertia
        # PURPOSE: Subtract the CoM from each measured segment component before Vector conversion.
        # REASON: Preserve the float displacement for entry into the existing inertia and cross-product interfaces.
        r_i = Vector(tuple(s_res.world_com[axis] - com_world[axis] for axis in range(3)))
        world_tensor_body_com = world_tensor_com_i.parallel_axis(
            mass_kg=s_res.mass_kg,
            offset=r_i,
        )

        # Accumulate to whole-body inertia tensor
        accum_inertia = accum_inertia + world_tensor_body_com

        # E. Angular momentum terms
        spin_h = Vector((0.0, 0.0, 0.0))
        orbital_h = Vector((0.0, 0.0, 0.0))

        if velocity_state is not None:
            # Spin term: I_world * omega_world
            if seg_id in velocity_state.segment_angular_velocities:
                omega_w = Vector(velocity_state.segment_angular_velocities[seg_id])
                spin_h = world_tensor_com_i.multiply(omega_w)

            # Orbital term: r_i x (m * v_i)
            # Analytically: r_i x (m * (v_i - v_com)) == r_i x (m * v_i) since sum(m * r_i) == 0.
            if seg_id in velocity_state.segment_linear_velocities:
                v_w = Vector(velocity_state.segment_linear_velocities[seg_id])
                # Using relative velocity improves numerical conditioning
                v_rel = v_w - com_vel
                orbital_h = r_i.cross(s_res.mass_kg * v_rel)

        seg_total_h = spin_h + orbital_h
        total_spin_h += spin_h
        total_orbital_h += orbital_h

        seg_states[seg_id] = SegmentInertiaState(
            segment_id=seg_id,
            bone_name=seg_spec.bone_name,
            mass_kg=s_res.mass_kg,
            world_com=(s_res.world_com.x, s_res.world_com.y, s_res.world_com.z),
            displacement_from_body_com=(r_i.x, r_i.y, r_i.z),
            local_inertia=local_tensor,
            world_inertia_com=world_tensor_com_i,
            world_inertia_body_com=world_tensor_body_com,
            spin_angular_momentum=(spin_h.x, spin_h.y, spin_h.z),
            orbital_angular_momentum=(orbital_h.x, orbital_h.y, orbital_h.z),
            total_angular_momentum=(seg_total_h.x, seg_total_h.y, seg_total_h.z),
        )

    total_h = total_spin_h + total_orbital_h

    return WholeBodyInertiaState(
        time_sec=t_sec,
        frame=frame if frame is not None else (velocity_state.time_sec if velocity_state else None),
        total_mass_kg=mass_dist.total_mass_kg,
        com_world=com_world,
        com_linear_velocity=(com_vel.x, com_vel.y, com_vel.z),
        inertia_tensor_body_com=accum_inertia,
        angular_momentum_body_com=(total_h.x, total_h.y, total_h.z),
        spin_angular_momentum_total=(total_spin_h.x, total_spin_h.y, total_spin_h.z),
        orbital_angular_momentum_total=(total_orbital_h.x, total_orbital_h.y, total_orbital_h.z),
        segments=seg_states,
    )


def compute_whole_body_inertia_from_snapshots(
    pose_snapshot: BodyPoseSnapshot,
    velocity_state: Optional[BodyVelocityState] = None,
    inertia_model: Optional[BodyInertiaModel] = None,
    *,
    source_pose: Optional[BodyPoseSnapshot] = None,
    source_inertia: Optional[WholeBodyInertiaState] = None,
    source_momentum_matrix=None,
    # [UPDATED 2026-12-05T20:37:44+08:00] TASK 1-6
    # FUNCTION: compute_whole_body_inertia_from_snapshots
    # SOURCE: Initialized HumanModel and the existing inertia pipeline.
    # PURPOSE: Reuse fixed local tensors for matching inertia model and bone lengths.
    # REASON: Keep the inertia model's own mass and the standalone nominal-length fallback.
    human_model: Optional[HumanModel] = None,
) -> WholeBodyInertiaState:
    """Compute whole-body inertia tensor and angular momentum directly from snapshot data.

    Allows evaluation in headless, non-Blender-Armature pipelines or post-processing stages.
    """
    model = inertia_model if inertia_model is not None else DEFAULT_15_SEGMENT_INERTIA_MODEL
    mass_dist = model.mass_distribution

    # [UPDATED 2026-12-03T14:28:42+08:00] TASK: 全身统一架构收敛 / 5-6
    # compute_whole_body_inertia_from_snapshots checks model identities and state time
    # so every modeled segment contributes measured geometry and any supplied velocity.
    segment_ids = {
        spec.segment_id for spec in mass_dist.segments
    }

    if not (
        set(pose_snapshot.segment_positions)
        == set(pose_snapshot.segment_orientations)
        == segment_ids
    ):
        raise ValueError(
            "Snapshot inertia requires complete model segment geometry"
        )

    if velocity_state is not None:
        if not (
            set(velocity_state.segment_linear_velocities)
            == set(velocity_state.segment_angular_velocities)
            == segment_ids
        ):
            raise ValueError(
                "Snapshot inertia requires complete segment velocity data"
            )

        if not math.isclose(
            velocity_state.time_sec,
            pose_snapshot.time_sec,
            rel_tol=0.0,
            abs_tol=1e-9,
        ):
            raise ValueError(
                "Snapshot inertia pose and velocity timestamps must agree"
            )

    # [UPDATED 2026-12-04T19:56:48+08:00] TASK: FIX-2-4
    # FUNCTION: compute_whole_body_inertia_from_snapshots
    # PURPOSE: Use the snapshot's whole-body CoM tuple directly.
    # REASON: Keep the actual or candidate CoM without an intermediate Vector conversion.
    com_world = pose_snapshot.com_world
    if velocity_state is not None:
        com_vel = Vector(velocity_state.com_linear_velocity)
        t_sec = velocity_state.time_sec
    else:
        com_vel = Vector((0.0, 0.0, 0.0))
        t_sec = pose_snapshot.time_sec

    seg_states: Dict[str, SegmentInertiaState] = {}
    accum_inertia = InertiaTensor.zero()
    total_spin_h = Vector((0.0, 0.0, 0.0))
    total_orbital_h = Vector((0.0, 0.0, 0.0))

    for seg_spec in mass_dist.segments:
        seg_id = seg_spec.segment_id

        mass_kg = seg_spec.mass_ratio * mass_dist.total_mass_kg
        # [UPDATED 2026-12-03T00:12:08+08:00]
        # TASK: 全身统一架构收敛 / 5-1
        # FUNCTION: compute_whole_body_inertia_from_snapshots
        # PURPOSE: Use the snapshot's rest length for segment inertia.
        # REASON: Share actual and candidate geometry while preserving nominal lengths for legacy snapshots.
        # [UPDATED 2026-12-03T14:28:42+08:00] TASK: 全身统一架构收敛 / 5-6
        # compute_whole_body_inertia_from_snapshots requires rest lengths for joint-space geometry.
        actual_length = (
            pose_snapshot.bone_rest_lengths[seg_spec.bone_name]
            if (
                pose_snapshot.bone_world_matrices is not None
                or pose_snapshot.bone_rest_lengths is not None
            )
            else None
        )
        if (
            human_model is not None
            and model is human_model.inertia_model
            and actual_length == human_model.bone_rest_lengths[seg_spec.bone_name]
        ):
            local_tensor = human_model.segment_local_inertias[seg_id]
        else:
            local_tensor = model.get_geometry(seg_id).compute_local_tensor(
                mass_kg=mass_kg,
                actual_length=actual_length,
            )

        # Read orientation quaternion from snapshot
        sq = pose_snapshot.segment_orientations[seg_id]
        q = Quaternion((sq[0], sq[1], sq[2], sq[3])).normalized()
        r_world = q.to_matrix()

        world_tensor_com_i = local_tensor.rotate(r_world)

        # [UPDATED 2026-12-04T19:56:48+08:00] TASK: FIX-2-4
        # FUNCTION: compute_whole_body_inertia_from_snapshots
        # PURPOSE: Subtract the snapshot CoM from the original segment coordinates in float precision.
        # REASON: Convert the resulting displacement to Vector for the existing inertia and cross-product interfaces.
        segment_position = pose_snapshot.segment_positions[seg_id]
        seg_pos = Vector(segment_position)
        r_i = Vector(tuple(segment_position[axis] - com_world[axis] for axis in range(3)))
        world_tensor_body_com = world_tensor_com_i.parallel_axis(mass_kg=mass_kg, offset=r_i)

        accum_inertia = accum_inertia + world_tensor_body_com

        spin_h = Vector((0.0, 0.0, 0.0))
        orbital_h = Vector((0.0, 0.0, 0.0))

        if velocity_state is not None:
            omega_w = Vector(
                velocity_state.segment_angular_velocities[seg_id]
            )
            spin_h = world_tensor_com_i.multiply(omega_w)

            v_w = Vector(
                velocity_state.segment_linear_velocities[seg_id]
            )
            v_rel = v_w - com_vel
            orbital_h = r_i.cross(mass_kg * v_rel)

        seg_total_h = spin_h + orbital_h
        total_spin_h += spin_h
        total_orbital_h += orbital_h

        seg_states[seg_id] = SegmentInertiaState(
            segment_id=seg_id,
            bone_name=seg_spec.bone_name,
            mass_kg=mass_kg,
            world_com=(seg_pos.x, seg_pos.y, seg_pos.z),
            displacement_from_body_com=(r_i.x, r_i.y, r_i.z),
            local_inertia=local_tensor,
            world_inertia_com=world_tensor_com_i,
            world_inertia_body_com=world_tensor_body_com,
            spin_angular_momentum=(spin_h.x, spin_h.y, spin_h.z),
            orbital_angular_momentum=(orbital_h.x, orbital_h.y, orbital_h.z),
            total_angular_momentum=(seg_total_h.x, seg_total_h.y, seg_total_h.z),
        )

    total_h = total_spin_h + total_orbital_h

    target_inertia = WholeBodyInertiaState(
        time_sec=t_sec,
        frame=pose_snapshot.frame,
        total_mass_kg=mass_dist.total_mass_kg,
        com_world=com_world,
        com_linear_velocity=(com_vel.x, com_vel.y, com_vel.z),
        inertia_tensor_body_com=accum_inertia,
        angular_momentum_body_com=(total_h.x, total_h.y, total_h.z),
        spin_angular_momentum_total=(total_spin_h.x, total_spin_h.y, total_spin_h.z),
        orbital_angular_momentum_total=(total_orbital_h.x, total_orbital_h.y, total_orbital_h.z),
        segments=seg_states,
    )

    # [UPDATED 2026-12-04T13:42:01+08:00] TASK 7-4
    # compute_whole_body_inertia_from_snapshots attaches the interval estimate to the target inertia
    # while retaining the original segment and whole-body momentum estimates.
    if (
        source_pose is not None and source_inertia is not None
        and velocity_state is not None and velocity_state.measurement_interval_sec is not None
    ):
        interval_momentum = compute_interval_angular_momentum(
            source_pose, pose_snapshot, velocity_state, source_inertia, target_inertia,
            mass_dist, source_momentum_matrix=source_momentum_matrix, human_model=human_model,
        )
        target_inertia = replace(
            target_inertia,
            interval_angular_momentum_world=interval_momentum,
            measurement_interval_sec=velocity_state.measurement_interval_sec,
        )
    return target_inertia


def enrich_motion_state_with_inertia(
    motion_state: Any,
    inertia_state: WholeBodyInertiaState,
) -> Any:
    """Seamlessly inject inertia tensor and angular momentum into MotionState.params."""
    if not hasattr(motion_state, "params") or motion_state.params is None:
        motion_state.params = {}

    motion_state.params["inertia_tensor_com"] = inertia_state.inertia_tensor_body_com.to_tuple()
    motion_state.params["inertia_principal_moments"] = inertia_state.principal_moments
    motion_state.params["angular_momentum_com"] = inertia_state.angular_momentum_body_com
    motion_state.params["interval_angular_momentum_world"] = inertia_state.interval_angular_momentum_world
    motion_state.params["measurement_interval_sec"] = inertia_state.measurement_interval_sec
    motion_state.params["angular_momentum_magnitude"] = inertia_state.angular_momentum_magnitude
    motion_state.params["spin_angular_momentum"] = inertia_state.spin_angular_momentum_total
    motion_state.params["orbital_angular_momentum"] = inertia_state.orbital_angular_momentum_total
    return motion_state


# [INTRODUCED 2026-11-29T16:05:33+08:00]
# TASK: 7D-3
# FUNCTION: compute_body_centroidal_momentum_matrix
# PURPOSE: Map existing generalized velocities to world linear
#          and whole-body-CoM angular momentum.
# REASON: Reuse measured inertia and 7D-2 geometric Jacobians.
def compute_body_centroidal_momentum_matrix(
    snapshot: BodyPoseSnapshot,
    inertia: WholeBodyInertiaState,
    mass_distribution: Optional[BodyMassDistribution] = None,
    *,
    # [UPDATED 2026-12-05T20:37:44+08:00] TASK 1-6
    # FUNCTION: compute_body_centroidal_momentum_matrix
    # SOURCE: Initialized HumanModel and the existing inertia pipeline.
    # PURPOSE: Forward the initialized human to geometric differentiation.
    # REASON: Keep the existing momentum columns and supplied inertia.
    human_model: Optional[HumanModel] = None,
):
    """Return (columns, linear_columns, angular_columns).

    All three outputs preserve the exact 7D-2 column order.
    Each momentum column is a world-space three-vector.

    Angular momentum is about the whole-body CoM.

    Consumes existing evaluated inertia; never samples Blender
    or substitutes nominal-length segment inertia.

    This is an instantaneous geometric mapping, not an
    actuation, contact-feasibility or torque solver.
    """
    if not isinstance(snapshot, BodyPoseSnapshot):
        raise TypeError("Expected BodyPoseSnapshot")

    if not isinstance(inertia, WholeBodyInertiaState):
        raise TypeError("Expected WholeBodyInertiaState")

    dist = (
        DEMPSTER_WINTER_15_SEGMENT_MODEL
        if mass_distribution is None
        else mass_distribution
    )

    if not isinstance(dist, BodyMassDistribution):
        raise TypeError("Expected BodyMassDistribution")

    if (
        type(snapshot.frame) is not int
        or type(inertia.frame) is not int
        or snapshot.frame != inertia.frame
    ):
        raise ValueError("Snapshot and inertia frame mismatch")

    for value in (snapshot.time_sec, inertia.time_sec):
        if (
            isinstance(value, bool)
            or not isinstance(value, Real)
            or not math.isfinite(value)
            or value < 0.0
        ):
            raise ValueError("Invalid momentum source timestamp")

    if abs(snapshot.time_sec - inertia.time_sec) > 1e-9:
        raise ValueError("Snapshot and inertia timestamp mismatch")

    if (
        inertia.reference_frame != "WORLD_Z_UP"
        or inertia.reference_point != "WHOLE_BODY_COM"
    ):
        raise ValueError("Invalid inertia reference convention")

    columns, jv, jw, jc = compute_body_geometric_jacobians(
        snapshot, dist, human_model=human_model,
    )

    mass = dist.total_mass_kg

    if (
        isinstance(inertia.total_mass_kg, bool)
        or not isinstance(inertia.total_mass_kg, Real)
        or not math.isfinite(inertia.total_mass_kg)
        or not math.isclose(
            inertia.total_mass_kg, mass,
            rel_tol=1e-9, abs_tol=1e-9,
        )
    ):
        raise ValueError("Whole-body inertia mass mismatch")

    ids = {s.segment_id for s in dist.segments}

    if (
        set(inertia.segments) != ids
        or set(snapshot.segment_orientations) != ids
    ):
        raise ValueError("Momentum source segment identity mismatch")

    if (
        len(inertia.com_world) != 3
        or not all(math.isfinite(v) for v in inertia.com_world)
        or math.dist(inertia.com_world, snapshot.com_world) > 1e-5
    ):
        raise ValueError("Momentum source CoM mismatch")

    locked = inertia.inertia_tensor_body_com

    if not isinstance(locked, InertiaTensor):
        raise TypeError("Expected whole-body InertiaTensor")

    if (
        not all(
            math.isfinite(v)
            for row in locked.to_tuple()
            for v in row
        )
        or not locked.is_positive_definite(tol=0.0)
    ):
        raise ValueError("Invalid locked inertia tensor")

    accumulated = InertiaTensor.zero()
    validated_segments = {}

    for spec in dist.segments:
        sid = spec.segment_id
        segment = inertia.segments[sid]
        expected_mass = spec.mass_ratio * mass

        if not isinstance(segment, SegmentInertiaState):
            raise TypeError(f"Invalid inertia segment: {sid}")

        if (
            segment.segment_id != sid
            or segment.bone_name != spec.bone_name
        ):
            raise ValueError(f"Inertia segment identity mismatch: {sid}")

        if (
            isinstance(segment.mass_kg, bool)
            or not isinstance(segment.mass_kg, Real)
            or not math.isfinite(segment.mass_kg)
            or segment.mass_kg <= 0.0
            or not math.isclose(
                segment.mass_kg, expected_mass,
                rel_tol=1e-9, abs_tol=1e-9,
            )
        ):
            raise ValueError(f"Inertia segment mass mismatch: {sid}")

        for values in (
            segment.world_com,
            segment.displacement_from_body_com,
        ):
            if (
                len(values) != 3
                or not all(math.isfinite(v) for v in values)
            ):
                raise ValueError(f"Invalid inertia geometry: {sid}")

        position = snapshot.segment_positions[sid]
        offset = vec3_sub(position, snapshot.com_world)

        if (
            math.dist(segment.world_com, position) > 1e-5
            or math.dist(
                segment.displacement_from_body_com, offset
            ) > 1e-5
        ):
            raise ValueError(f"Inertia segment geometry mismatch: {sid}")

        local_tensor = segment.local_inertia
        world_tensor = segment.world_inertia_com
        shifted_tensor = segment.world_inertia_body_com

        for tensor in (
            local_tensor, world_tensor, shifted_tensor
        ):
            if not isinstance(tensor, InertiaTensor):
                raise TypeError(f"Invalid segment tensor type: {sid}")

            if (
                not all(
                    math.isfinite(v)
                    for row in tensor.to_tuple()
                    for v in row
                )
                or not tensor.is_positive_definite(tol=0.0)
            ):
                raise ValueError(f"Invalid segment inertia tensor: {sid}")

        # Check the existing inertia result against the
        # current evaluated orientation, without regenerating
        # segment mass, dimensions or local inertia.
        rotation = Matrix(
            snapshot.bone_world_matrices[spec.bone_name]
        ).to_3x3().to_quaternion().normalized()

        q = snapshot.segment_orientations[sid]

        if (
            len(q) != 4
            or not all(math.isfinite(v) for v in q)
            or abs(math.hypot(*q) - 1.0) > 1e-6
        ):
            raise ValueError(f"Invalid segment orientation: {sid}")

        if min(
            math.dist(q, tuple(rotation)),
            math.dist(q, tuple(-v for v in rotation)),
        ) > 1e-5:
            raise ValueError(f"Segment orientation mismatch: {sid}")

        expected_world = local_tensor.rotate(
            rotation.to_matrix()
        )

        expected_shifted = world_tensor.parallel_axis(
            segment.mass_kg,
            segment.displacement_from_body_com,
        )

        for actual, expected in (
            (world_tensor, expected_world),
            (shifted_tensor, expected_shifted),
        ):
            if not all(
                math.isclose(
                    a, b,
                    rel_tol=1e-5, abs_tol=1e-6,
                )
                for row_a, row_b in zip(
                    actual.to_tuple(), expected.to_tuple()
                )
                for a, b in zip(row_a, row_b)
            ):
                raise ValueError(f"Inertia tensor geometry mismatch: {sid}")

        accumulated = accumulated + shifted_tensor

        validated_segments[sid] = (
            segment.mass_kg,
            offset,
            InertiaTensor3x3.from_matrix(
                world_tensor.to_tuple()
            ),
        )

    if not all(
        math.isclose(a, b, rel_tol=1e-5, abs_tol=1e-6)
        for row_a, row_b in zip(
            accumulated.to_tuple(), locked.to_tuple()
        )
        for a, b in zip(row_a, row_b)
    ):
        raise ValueError("Whole-body inertia aggregate mismatch")

    linear_columns = tuple(
        vec3_scale(column, mass)
        for column in jc
    )

    angular_columns = []

    for j in range(len(columns)):
        contributions = []

        for sid, (m, offset, tensor) in validated_segments.items():
            spin = tensor.multiply_vec(jw[sid][j])

            relative_linear = vec3_sub(
                jv[sid][j], jc[j]
            )

            orbital = vec3_cross(
                offset,
                vec3_scale(relative_linear, m),
            )

            contributions.append(
                vec3_add(spin, orbital)
            )

        angular_columns.append(tuple(
            math.fsum(v[i] for v in contributions)
            for i in range(3)
        ))

    angular_columns = tuple(angular_columns)

    if not all(
        math.isfinite(v)
        for column in (*linear_columns, *angular_columns)
        for v in column
    ):
        raise ValueError("Non-finite centroidal momentum matrix")

    # Check the geometric base block against the existing
    # locked inertia. Do not replace computed columns with
    # analytical values merely to satisfy the assertion.
    axes = (
        (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0),
    )
    d = vec3_sub(
        snapshot.com_world, snapshot.root_position
    )

    locked_solver = InertiaTensor3x3.from_matrix(
        locked.to_tuple()
    )

    for k, axis in enumerate(axes):
        comparisons = (
            (linear_columns[k], vec3_scale(axis, mass)),
            (angular_columns[k], (0.0, 0.0, 0.0)),
            (
                linear_columns[k + 3],
                vec3_scale(vec3_cross(axis, d), mass),
            ),
            (
                angular_columns[k + 3],
                locked_solver.multiply_vec(axis),
            ),
        )

        for actual, expected in comparisons:
            if not all(
                math.isclose(
                    a, b,
                    rel_tol=1e-5, abs_tol=1e-4,
                )
                for a, b in zip(actual, expected)
            ):
                raise ValueError(
                    "Centroidal floating-base block mismatch"
                )

    return columns, linear_columns, angular_columns


# [INTRODUCED 2026-12-04T13:42:01+08:00] TASK 7-4
# FUNCTION: map_velocity_to_columns
# PURPOSE: Map measured tangent rates to the identified CMM axes.
# REASON: Share the existing 7-1 component contract with interval momentum.
def map_velocity_to_columns(
    columns: Sequence[Tuple[str, str, str]],
    velocity: BodyVelocityState,
) -> Tuple[float, ...]:
    """Read rates in the order and coordinate spaces of the supplied CMM columns."""
    axis_index = {"X": 0, "Y": 1, "Z": 2}
    selected_rates = []
    for kind, bone, axis in columns:
        if kind == "ROOT_TRANSLATION" and bone == "CharacterRoot":
            source_rate = velocity.root_linear_velocity
        elif kind == "ROOT_ROTATION" and bone == "CharacterRoot":
            source_rate = velocity.root_angular_velocity
        elif kind == "PELVIS_TRANSLATION" and bone == "pelvis":
            source_rate = velocity.pelvis_local_linear_velocity
        elif kind == "JOINT_ROTATION":
            source_rate = velocity.joint_angular_velocities.get(bone)
        else:
            raise ValueError(f"Unsupported internal CMM column {(kind, bone, axis)!r}")
        if (
            axis not in axis_index
            or not isinstance(source_rate, Sequence)
            or isinstance(source_rate, (str, bytes, bytearray))
            or len(source_rate) != 3
        ):
            raise ValueError(f"Missing or invalid internal rates for CMM column {(kind, bone, axis)!r}")
        rate = source_rate[axis_index[axis]]
        if isinstance(rate, bool) or not isinstance(rate, Real) or not math.isfinite(rate):
            raise ValueError(f"Invalid internal rate for CMM column {(kind, bone, axis)!r}")
        selected_rates.append(float(rate))
    return tuple(selected_rates)


# [INTRODUCED 2026-12-04T13:42:01+08:00] TASK 7-4
# FUNCTION: compute_interval_angular_momentum
# PURPOSE: Estimate WORLD_Z_UP interval angular momentum about the whole-body CoM.
# REASON: Use the same two-geometry quadrature for reference, candidate and actual intervals.
def compute_interval_angular_momentum(
    source_pose: BodyPoseSnapshot,
    target_pose: BodyPoseSnapshot,
    interval_velocity: BodyVelocityState,
    source_inertia: WholeBodyInertiaState,
    target_inertia: WholeBodyInertiaState,
    mass_distribution: BodyMassDistribution,
    *,
    source_momentum_matrix=None,
    # [UPDATED 2026-12-05T20:37:44+08:00] TASK 1-6
    # FUNCTION: compute_interval_angular_momentum
    # SOURCE: Initialized HumanModel and the existing inertia pipeline.
    # PURPOSE: Share the same initialized human across both endpoint calculations.
    # REASON: Preserve the supplied source matrix and the original quadrature.
    human_model: Optional[HumanModel] = None,
) -> Tuple[float, float, float]:
    """Trapezoidal interval estimate using one finite-interval rate at both geometries.

    Each endpoint product is a geometry-and-interval-rate approximation.
    """
    if source_momentum_matrix is None:
        source_momentum_matrix = compute_body_centroidal_momentum_matrix(
            source_pose, source_inertia, mass_distribution, human_model=human_model,
        )
    target_momentum_matrix = compute_body_centroidal_momentum_matrix(
        target_pose, target_inertia, mass_distribution, human_model=human_model,
    )
    endpoint_momenta = []
    for columns, _, angular_columns in (source_momentum_matrix, target_momentum_matrix):
        rates = map_velocity_to_columns(columns, interval_velocity)
        endpoint_momenta.append(tuple(
            math.fsum(column[axis] * rate for column, rate in zip(angular_columns, rates))
            for axis in range(3)
        ))
    source_momentum, target_momentum = endpoint_momenta
    return tuple(0.5 * (source + target) for source, target in zip(source_momentum, target_momentum))


# [INTRODUCED 2026-11-29T16:05:33+08:00]
# TASK: 7D-3
# FUNCTION: resolve_root_velocity_for_centroidal_momentum
# PURPOSE: Resolve candidate floating-base velocities for
#          prescribed internal rates and centroidal momentum.
# REASON: Separate rigid-base and articulated contributions
#         without adding another dynamics solver.
def resolve_root_velocity_for_centroidal_momentum(
    snapshot: BodyPoseSnapshot,
    inertia: WholeBodyInertiaState,
    internal_rates: Union[Sequence[float], BodyVelocityState],
    target_com_velocity_world: Sequence[float],
    target_angular_momentum_world: Sequence[float],
    mass_distribution: Optional[BodyMassDistribution] = None,
    *,
    # [UPDATED 2026-12-05T20:37:44+08:00] TASK 1-6
    # FUNCTION: resolve_root_velocity_for_centroidal_momentum
    # SOURCE: Initialized HumanModel and the existing inertia pipeline.
    # PURPOSE: Forward the initialized human to the momentum mapping.
    # REASON: Preserve the existing 63-component velocity contract.
    human_model: Optional[HumanModel] = None,
):
    """Resolve a geometric candidate, not an executed pose.

    A sequence follows CMM columns[6:] exactly. A BodyVelocityState supplies
    the pelvis-local translation and joint tangent rates by column identity.
    Its interval measurements remain unchanged by the current-pose estimate.

    The returned generalized velocity has 63 components.
    No ROM, IK, contact or actuator feasibility is asserted.
    """
    measured_rates = isinstance(internal_rates, BodyVelocityState)
    for name, values, length in (
        ("internal_rates", internal_rates, 57),
        ("target_com_velocity_world",
         target_com_velocity_world, 3),
        ("target_angular_momentum_world",
         target_angular_momentum_world, 3),
    ):
        if name == "internal_rates" and measured_rates:
            continue
        if (
            not isinstance(values, Sequence)
            or isinstance(values, (str, bytes, bytearray))
            or len(values) != length
        ):
            raise ValueError(f"Invalid {name} dimensions")

        if any(
            isinstance(v, bool)
            or not isinstance(v, Real)
            or not math.isfinite(v)
            for v in values
        ):
            raise ValueError(f"Invalid {name} components")

    columns, linear, angular = (
        compute_body_centroidal_momentum_matrix(
            snapshot, inertia, mass_distribution, human_model=human_model,
        )
    )

    if measured_rates:
        rates = map_velocity_to_columns(columns[6:], internal_rates)
    else:
        rates = tuple(float(v) for v in internal_rates)

    mass = inertia.total_mass_kg

    target_p = vec3_scale(
        target_com_velocity_world, mass
    )
    target_h = tuple(
        float(v) for v in target_angular_momentum_world
    )

    p_internal = tuple(
        math.fsum(
            linear[j + 6][i] * rate
            for j, rate in enumerate(rates)
        )
        for i in range(3)
    )

    h_internal = tuple(
        math.fsum(
            angular[j + 6][i] * rate
            for j, rate in enumerate(rates)
        )
        for i in range(3)
    )

    if not all(
        math.isfinite(v)
        for v in (
            *target_p, *target_h,
            *p_internal, *h_internal,
        )
    ):
        raise ValueError("Non-finite momentum decomposition")

    locked = InertiaTensor3x3.from_matrix(
        inertia.inertia_tensor_body_com.to_tuple()
    )

    # Existing solver: do not implement a second inverse.
    root_omega = locked.solve_angular_velocity(
        vec3_sub(target_h, h_internal)
    )

    equivalent_omega = locked.solve_angular_velocity(
        target_h
    )

    root_rotational_p = tuple(
        math.fsum(
            linear[j + 3][i] * root_omega[j]
            for j in range(3)
        )
        for i in range(3)
    )

    root_v = tuple(
        (
            target_p[i]
            - p_internal[i]
            - root_rotational_p[i]
        ) / mass
        for i in range(3)
    )

    nu = (*root_v, *root_omega, *rates)

    achieved_p = tuple(
        math.fsum(
            column[i] * rate
            for column, rate in zip(linear, nu)
        )
        for i in range(3)
    )

    achieved_h = tuple(
        math.fsum(
            column[i] * rate
            for column, rate in zip(angular, nu)
        )
        for i in range(3)
    )

    if not all(
        math.isfinite(v)
        for v in (
            *nu, *equivalent_omega,
            *achieved_p, *achieved_h,
        )
    ):
        raise ValueError("Non-finite resolved root velocity")

    for actual, expected in (
        (achieved_p, target_p),
        (achieved_h, target_h),
    ):
        if not all(
            math.isclose(
                a, b,
                rel_tol=1e-5, abs_tol=1e-4,
            )
            for a, b in zip(actual, expected)
        ):
            raise ValueError(
                "Centroidal momentum resolution residual"
            )

    return {
        "columns": columns,
        "generalized_velocity": nu,
        "internal_linear_momentum": p_internal,
        "internal_angular_momentum": h_internal,
        "equivalent_angular_velocity_world": equivalent_omega,
        "achieved_linear_momentum": achieved_p,
        "achieved_angular_momentum": achieved_h,
    }
