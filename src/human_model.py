"""Static geometry and rest topology for the default human (Z up, +Y forward, meters)."""

from __future__ import annotations

from dataclasses import dataclass
import math
from types import MappingProxyType
from typing import TYPE_CHECKING, Dict, Mapping, Tuple

if TYPE_CHECKING:
    from bpy.types import Armature, Object
    from src.motion.body_inertia import BodyInertiaModel, InertiaTensor
    from src.motion.body_kinematics import Matrix4x4
    from src.motion.joint_limits import JointLimitSpec, JointModel
    from src.motion.rigid_link import BodyMassDistribution

# [INTRODUCED 2026-12-05T19:18:08+08:00] TASK 1-1
# SOURCE: src/rig/ik.py (Task 4A/4B)
# PURPOSE: Define fixed lower-limb geometry and historical reach constants.
# REASON: Share anatomy upstream while keeping contact and controller settings in IK.
# Exact segment geometry from Task 4A/4B (meters)
HIP_X_OFFSET: float = 0.11
HIP_REST_Z: float = 0.89
KNEE_REST_Z: float = 0.47
ANKLE_REST_Z: float = 0.07
THIGH_LENGTH: float = 0.42
SHIN_LENGTH: float = 0.40
# Historical compatibility values. Production reach is derived from the current rig and JointModel.
MAX_LEG_REACH: float = THIGH_LENGTH + SHIN_LENGTH  # 0.82 m
MIN_LEG_REACH: float = 0.16  # Safe minimum distance from hip to ankle avoiding self-folding

# [INTRODUCED 2026-12-05T19:18:08+08:00] TASK 1-1
# SOURCE: src/rig/arm_ik.py (Task 4B)
# PURPOSE: Define fixed upper-limb geometry and historical reach constants.
# REASON: Share anatomy upstream without transferring controller settings.
# Segment geometry matching Task 4B specifications (meters)
SHOULDER_X_OFFSET: float = 0.24
SHOULDER_REST_Z: float = 1.54
ELBOW_REST_Z: float = 1.24
WRIST_REST_Z: float = 0.98
HAND_TIP_REST_Z: float = 0.88

UPPER_ARM_LENGTH: float = 0.30
FOREARM_LENGTH: float = 0.26
HAND_LENGTH: float = 0.10

# Historical compatibility values. Production reach is derived from the current rig and JointModel.
MAX_ARM_REACH: float = UPPER_ARM_LENGTH + FOREARM_LENGTH  # 0.56 m
MIN_ARM_REACH: float = 0.08  # Minimum distance avoiding degenerate zero-length vectors

# [INTRODUCED 2026-12-05T19:18:08+08:00] TASK 1-1
# SOURCE: src/character/builder.py; src/motion/rigid_link.py; src/motion/body_inertia.py
# PURPOSE: Define reference lengths shared by the aligned body geometry and the default segment models.
# REASON: Keep the original reference lengths without recomputing them from rounded rest coordinates.
PELVIS_LENGTH = 0.18
TORSO_LENGTH = 0.48
NECK_LENGTH = 0.05
HEAD_LENGTH = 0.22

# [INTRODUCED 2026-12-05T19:29:56+08:00] TASK 1-1-fix-1
# SOURCE: src/motion/rigid_link.py and src/motion/body_inertia.py
# PURPOSE: Define the default nominal length of the foot segments in meters.
# REASON: Share the same reference length across mass and inertia models.
FOOT_NOMINAL_LENGTH = 0.154

# [INTRODUCED 2026-12-05T19:18:08+08:00] TASK 1-1
# SOURCE: src/character/builder.py (Task 4A)
# PURPOSE: Define the placeholder mesh proportions and assembly offsets.
# REASON: Keep mesh geometry distinct from bone and inertia approximation geometry.
HEAD_MESH_RADIUS = 0.11
TORSO_MESH_WIDTH = 0.34
TORSO_MESH_DEPTH = 0.20
PELVIS_MESH_WIDTH = 0.32
PELVIS_MESH_DEPTH = 0.18
UPPER_ARM_MESH_SECTION = (0.08, 0.08)
LOWER_ARM_MESH_SECTION = (0.07, 0.07)
UPPER_LEG_MESH_SECTION = (0.11, 0.11)
LOWER_LEG_MESH_SECTION = (0.09, 0.09)
UPPER_ARM_MESH_Z_OFFSET = 0.08
FOOT_MESH_WIDTH = 0.10
FOOT_MESH_LENGTH = 0.22
FOOT_MESH_Y_OFFSET = 0.04

# [INTRODUCED 2026-12-05T19:18:08+08:00] TASK 1-1
# SOURCE: src/rig/builder.py (Task 4B)
# PURPOSE: Provide the 19 ordered rest bones and derive their parent lookup.
# REASON: Place static topology upstream and keep rig construction and asset binding downstream.
# Ordered bone definitions:
# (bone_name, parent_name, head_local_xyz, tail_local_xyz, use_connect, roll_up_vec)
BONE_SPECIFICATIONS: Tuple[Tuple[str, str, tuple, tuple, bool, tuple], ...] = (
    # Central axial hierarchy
    ("root", None, (0.0, 0.0, 0.0), (0.0, 0.0, 0.20), False, (0.0, -1.0, 0.0)),
    ("pelvis", "root", (0.0, 0.0, HIP_REST_Z), (0.0, 0.0, 1.07), False, (0.0, -1.0, 0.0)),
    ("spine", "pelvis", (0.0, 0.0, 1.07), (0.0, 0.0, 1.55), True, (0.0, -1.0, 0.0)),
    ("neck", "spine", (0.0, 0.0, 1.55), (0.0, 0.0, 1.60), True, (0.0, -1.0, 0.0)),
    ("head", "neck", (0.0, 0.0, 1.60), (0.0, 0.0, 1.82), True, (0.0, -1.0, 0.0)),
    # Left arm chain (-X)
    ("shoulder.L", "spine",
     (-0.06, 0.0, SHOULDER_REST_Z), (-SHOULDER_X_OFFSET, 0.0, SHOULDER_REST_Z), False, (0.0, 0.0, 1.0)),
    ("upper_arm.L", "shoulder.L",
     (-SHOULDER_X_OFFSET, 0.0, SHOULDER_REST_Z), (-SHOULDER_X_OFFSET, 0.0, ELBOW_REST_Z), True, (0.0, 1.0, 0.0)),
    ("forearm.L", "upper_arm.L",
     (-SHOULDER_X_OFFSET, 0.0, ELBOW_REST_Z), (-SHOULDER_X_OFFSET, 0.0, WRIST_REST_Z), True, (0.0, 1.0, 0.0)),
    ("hand.L", "forearm.L",
     (-SHOULDER_X_OFFSET, 0.0, WRIST_REST_Z), (-SHOULDER_X_OFFSET, 0.0, HAND_TIP_REST_Z), True, (0.0, 1.0, 0.0)),
    # Right arm chain (+X)
    ("shoulder.R", "spine",
     (0.06, 0.0, SHOULDER_REST_Z), (SHOULDER_X_OFFSET, 0.0, SHOULDER_REST_Z), False, (0.0, 0.0, 1.0)),
    ("upper_arm.R", "shoulder.R",
     (SHOULDER_X_OFFSET, 0.0, SHOULDER_REST_Z), (SHOULDER_X_OFFSET, 0.0, ELBOW_REST_Z), True, (0.0, 1.0, 0.0)),
    ("forearm.R", "upper_arm.R",
     (SHOULDER_X_OFFSET, 0.0, ELBOW_REST_Z), (SHOULDER_X_OFFSET, 0.0, WRIST_REST_Z), True, (0.0, 1.0, 0.0)),
    ("hand.R", "forearm.R",
     (SHOULDER_X_OFFSET, 0.0, WRIST_REST_Z), (SHOULDER_X_OFFSET, 0.0, HAND_TIP_REST_Z), True, (0.0, 1.0, 0.0)),
    # Left leg chain (-X)
    ("thigh.L", "pelvis", (-HIP_X_OFFSET, 0.0, HIP_REST_Z), (-HIP_X_OFFSET, 0.0, KNEE_REST_Z), False, (0.0, 1.0, 0.0)),
    ("shin.L", "thigh.L",
     (-HIP_X_OFFSET, 0.0, KNEE_REST_Z), (-HIP_X_OFFSET, 0.0, ANKLE_REST_Z), True, (0.0, 1.0, 0.0)),
    ("foot.L", "shin.L", (-HIP_X_OFFSET, 0.0, ANKLE_REST_Z), (-HIP_X_OFFSET, 0.15, 0.035), True, (0.0, 0.0, 1.0)),
    # Right leg chain (+X)
    ("thigh.R", "pelvis", (HIP_X_OFFSET, 0.0, HIP_REST_Z), (HIP_X_OFFSET, 0.0, KNEE_REST_Z), False, (0.0, 1.0, 0.0)),
    ("shin.R", "thigh.R", (HIP_X_OFFSET, 0.0, KNEE_REST_Z), (HIP_X_OFFSET, 0.0, ANKLE_REST_Z), True, (0.0, 1.0, 0.0)),
    ("foot.R", "shin.R", (HIP_X_OFFSET, 0.0, ANKLE_REST_Z), (HIP_X_OFFSET, 0.15, 0.035), True, (0.0, 0.0, 1.0)),
)

# Parent-child lookup dictionary for validation and introspection
BONE_HIERARCHY: Dict[str, str] = {
    bone_name: parent_name for bone_name, parent_name, _, _, _, _ in BONE_SPECIFICATIONS
}


# [INTRODUCED 2026-12-05T19:40:44+08:00] TASK 1-2
# TYPE: HumanModel
# SOURCE: sample_body_pose_snapshot and KinematicBridgeExecutor.__init__
# PURPOSE: Hold one instance's identified rig, read-only rest geometry and existing specialist models.
# REASON: Keep sequence and frame state out of fixed human data.
@dataclass(frozen=True, eq=False)
class HumanModel:
    """Fixed definition of one assembled Blender human."""

    armature_obj: Object
    root_obj: Object
    armature_data: Armature
    armature_data_uid: int
    bone_pointers: Mapping[str, int]
    bone_parent_names: Mapping[str, str | None]
    bone_rest_lengths: Mapping[str, float]
    bone_rest_parent_matrices: Mapping[str, Matrix4x4]
    root_to_armature_matrix: Matrix4x4
    joint_model: JointModel
    mass_distribution: BodyMassDistribution
    inertia_model: BodyInertiaModel
    joint_allowed_dofs: Mapping[str, tuple[str, ...]]
    joint_specs: Mapping[str, JointLimitSpec]

    # [UPDATED 2026-12-05T20:01:07+08:00] TASK 1-3
    # TYPE: HumanModel
    # SOURCE: Existing segment CoM, inertia, rest reconstruction and geometric Jacobian calculations.
    # PURPOSE: Hold fixed mathematical quantities for this initialized human.
    # REASON: Separate model-lifetime geometry and mass properties from pose-dependent calculations.
    segment_masses_kg: Mapping[str, float]
    segment_local_coms: Mapping[str, tuple[float, float, float]]
    segment_local_inertias: Mapping[str, InertiaTensor]
    bone_rest_absolute_matrices: Mapping[str, Matrix4x4]
    root_to_armature_rotation: tuple[float, float, float, float]
    segment_bone_ancestors: Mapping[str, frozenset[str]]

    # [INTRODUCED 2026-12-05T20:17:55+08:00] TASK 1-4
    # TYPE: HumanModel
    # SOURCE: coordinate_articulated_planned_pose and the initialized bone topology and JointModel.
    # PURPOSE: Store ordered (kind, owner, axis) coordinates and the fixed internal root bone.
    # REASON: Make the intrinsic chart available for reuse with the existing joint_specs ROM definitions.
    configuration_coordinates: tuple[tuple[str, str, str], ...]
    fixed_internal_root_bone: str

    # [INTRODUCED 2026-12-05T20:24:58+08:00] TASK 1-5
    # TYPE: HumanModel
    # SOURCE: Geometric Jacobian segment ancestry and finite Pelvis transform composition.
    # PURPOSE: Store coordinate-to-segment influence and the Pelvis-to-Root translation basis.
    # REASON: Expose fixed geometric relationships at the human instance lifetime.
    configuration_coordinate_segment_ids: Mapping[tuple[str, str, str], frozenset[str]]
    pelvis_translation_to_root_local: tuple[tuple[float, float, float], ...]


# [INTRODUCED 2026-12-05T19:40:44+08:00] TASK 1-2
# FUNCTION: initialize_human_model
# SOURCE: sample_body_pose_snapshot and existing rig/mass identity checks
# PURPOSE: Read and validate rest geometry once and bind the existing anatomical and inertial models.
# REASON: Give all participating consumers the same fixed instance without writing to Blender.
def initialize_human_model(
    armature_obj: Object,
    root_obj: Object | None = None,
    *,
    joint_model: JointModel | None = None,
    mass_distribution: BodyMassDistribution | None = None,
    inertia_model: BodyInertiaModel | None = None,
) -> HumanModel:
    """Read fixed geometry from the actual armature and bind the existing models."""
    from mathutils import Matrix

    from src.motion.body_inertia import DEFAULT_15_SEGMENT_INERTIA_MODEL
    from src.motion.joint_limits import DEFAULT_HUMANOID_ROM_MODEL, JointLimitSpec
    from src.motion.rigid_link import validate_mass_distribution_consistency
    from src.rig.pose import _resolve_rig_root

    root_obj = _resolve_rig_root(armature_obj, root_obj)
    if root_obj is None:
        raise RuntimeError("Valid CharacterRoot object not found in scene")

    joint_model = DEFAULT_HUMANOID_ROM_MODEL if joint_model is None else joint_model
    inertia_model = DEFAULT_15_SEGMENT_INERTIA_MODEL if inertia_model is None else inertia_model
    if mass_distribution is None:
        mass_distribution = inertia_model.mass_distribution
    validate_mass_distribution_consistency((
        ("human_model", mass_distribution), ("inertia_model", inertia_model.mass_distribution),
    ))

    armature_data = armature_obj.data
    bones = armature_data.bones
    actual_names = set(bones.keys())
    if actual_names != set(BONE_HIERARCHY):
        raise ValueError("Pose bones do not match the canonical BONE_HIERARCHY")
    if any(segment.bone_name not in actual_names for segment in mass_distribution.segments):
        raise ValueError("Mass segment refers to a bone absent from the sampled rig")

    bone_pointers = {}
    parents = {}
    lengths = {}
    dofs = {}
    rest_matrices = {}
    absolute_rest_matrices = {name: bones[name].matrix_local for name in BONE_HIERARCHY}
    root_to_armature = armature_obj.matrix_parent_inverse @ armature_obj.matrix_basis
    transforms = [("Root-to-Armature", root_to_armature, None)]
    for name, expected_parent in BONE_HIERARCHY.items():
        bone = bones[name]
        bone_pointers[name] = int(bone.as_pointer())
        lengths[name] = float(bone.length)
        parent = bone.parent
        parent_name = parent.name if parent is not None else None
        if parent_name != expected_parent:
            raise ValueError(f"Unexpected parent for bone {name!r}: {parent_name!r}")
        parents[name] = parent_name
        if name in ("root", "pelvis"):
            dofs[name] = ()
        else:
            spec = joint_model.get_spec(name)
            if not isinstance(spec, JointLimitSpec) or spec.bone_name != name:
                raise ValueError(f"Missing matching ROM specification for {name!r}")
            dofs[name] = tuple(spec.allowed_dofs)
        rest = absolute_rest_matrices[name]
        if parent is not None:
            rest = absolute_rest_matrices[parent_name].inverted() @ rest
        transforms.append((f"{name} rest-parent", rest, name))

    for label, matrix, name in transforms:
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
        if name is None:
            root_to_armature_matrix = rows
        else:
            rest_matrices[name] = rows

    # [UPDATED 2026-12-05T20:01:07+08:00] TASK 1-3
    # FUNCTION: initialize_human_model
    # SOURCE: RigidSegmentSpec.get_local_com, SegmentGeometrySpec.compute_local_tensor,
    # coordinate_articulated_planned_pose and compute_body_geometric_jacobians.
    # PURPOSE: Precompute the segment and rest geometry data after fixed rig validation.
    # REASON: Reuse the original math once per initialized definition without sampling the current pose.
    segment_masses_kg = {}
    segment_local_coms = {}
    segment_bone_ancestors = {}
    for segment in mass_distribution.segments:
        segment_id = segment.segment_id
        segment_masses_kg[segment_id] = segment.mass_ratio * mass_distribution.total_mass_kg
        segment_local_coms[segment_id] = tuple(segment.get_local_com(actual_length=lengths[segment.bone_name]))
        ancestors = set()
        bone = segment.bone_name
        while bone is not None:
            ancestors.add(bone)
            bone = parents[bone]
        segment_bone_ancestors[segment_id] = frozenset(ancestors)

    # Match the inertia entry points' own mass distribution and geometry fallback.
    inertia_mass_distribution = inertia_model.mass_distribution
    segment_local_inertias = {
        segment.segment_id: inertia_model.get_geometry(segment.segment_id).compute_local_tensor(
            mass_kg=segment.mass_ratio * inertia_mass_distribution.total_mass_kg,
            actual_length=lengths[segment.bone_name],
        )
        for segment in inertia_mass_distribution.segments
    }

    accumulated_rest = {"root": Matrix(rest_matrices["root"])}
    for bone, parent in parents.items():
        if parent is not None:
            accumulated_rest[bone] = accumulated_rest[parent] @ Matrix(rest_matrices[bone])
    bone_rest_absolute_matrices = {
        bone: tuple(tuple(float(element) for element in row) for row in matrix)
        for bone, matrix in accumulated_rest.items()
    }
    root_to_armature_rotation = tuple(Matrix(root_to_armature_matrix).to_quaternion())

    # [INTRODUCED 2026-12-05T20:17:55+08:00] TASK 1-4
    # FUNCTION: initialize_human_model
    # SOURCE: coordinate_articulated_planned_pose chart order and initialized parents and allowed DOFs.
    # PURPOSE: Define world Root coordinates, local Pelvis coordinates and anatomical joint coordinates.
    # REASON: Assemble the intrinsic chart once per human while keeping ROM in the existing joint specs.
    axis_names = ("X", "Y", "Z")
    fixed_internal_root_bone = next(bone for bone, parent in parents.items() if parent is None)
    configuration_coordinates = [
        (kind, owner, axis)
        for kind, owner in (
            ("ROOT_TRANSLATION", "CharacterRoot"),
            ("ROOT_ROTATION", "CharacterRoot"),
            ("PELVIS_TRANSLATION", "pelvis"),
        )
        for axis in axis_names
    ]
    for bone, parent in parents.items():
        if parent is None:
            continue
        # Pelvis uses the full local XYZ chart. Anatomical joints use the model's ordered axes.
        allowed = axis_names if bone == "pelvis" else dofs[bone]
        configuration_coordinates.extend(("JOINT_ROTATION", bone, axis) for axis in allowed)

    # [INTRODUCED 2026-12-05T20:24:58+08:00] TASK 1-5
    # FUNCTION: initialize_human_model
    # SOURCE: compute_body_geometric_jacobians and coordinate_articulated_planned_pose.
    # PURPOSE: Derive segment influence from ancestry and express Pelvis translation axes in Root local space.
    # REASON: Provide fixed inputs for later analysis of whole-body and internal motion.
    all_segment_ids = frozenset(segment_bone_ancestors)
    configuration_coordinate_segment_ids = {}
    for coordinate in configuration_coordinates:
        kind, owner, _ = coordinate
        if kind in ("ROOT_TRANSLATION", "ROOT_ROTATION"):
            configuration_coordinate_segment_ids[coordinate] = all_segment_ids
        else:
            configuration_coordinate_segment_ids[coordinate] = frozenset(
                segment_id
                for segment_id, ancestors in segment_bone_ancestors.items()
                if owner in ancestors
            )

    pelvis_translation_basis = (
        Matrix(root_to_armature_matrix) @ Matrix(bone_rest_absolute_matrices["pelvis"])
    ).to_3x3()
    pelvis_translation_to_root_local = tuple(
        tuple(float(element) for element in row) for row in pelvis_translation_basis
    )

    return HumanModel(
        armature_obj=armature_obj,
        root_obj=root_obj,
        armature_data=armature_data,
        armature_data_uid=armature_data.session_uid,
        bone_pointers=MappingProxyType(bone_pointers),
        bone_parent_names=MappingProxyType(parents),
        bone_rest_lengths=MappingProxyType(lengths),
        bone_rest_parent_matrices=MappingProxyType(rest_matrices),
        root_to_armature_matrix=root_to_armature_matrix,
        joint_model=joint_model,
        mass_distribution=mass_distribution,
        inertia_model=inertia_model,
        joint_allowed_dofs=MappingProxyType(dofs),
        joint_specs=MappingProxyType(dict(joint_model.joints)),
        segment_masses_kg=MappingProxyType(segment_masses_kg),
        segment_local_coms=MappingProxyType(segment_local_coms),
        segment_local_inertias=MappingProxyType(segment_local_inertias),
        bone_rest_absolute_matrices=MappingProxyType(bone_rest_absolute_matrices),
        root_to_armature_rotation=root_to_armature_rotation,
        segment_bone_ancestors=MappingProxyType(segment_bone_ancestors),
        configuration_coordinates=tuple(configuration_coordinates),
        fixed_internal_root_bone=fixed_internal_root_bone,
        configuration_coordinate_segment_ids=MappingProxyType(configuration_coordinate_segment_ids),
        pelvis_translation_to_root_local=pelvis_translation_to_root_local,
    )
