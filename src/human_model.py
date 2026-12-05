"""Static geometry and rest topology for the default human (Z up, +Y forward, meters)."""

from typing import Dict, Tuple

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
