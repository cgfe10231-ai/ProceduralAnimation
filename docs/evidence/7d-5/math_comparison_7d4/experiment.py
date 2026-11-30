"""TASK 7D-4 pure-math replay of the frozen production coordination path."""

import ast
import argparse
import __future__
import importlib.abc
import importlib.util
import json
import math
from pathlib import Path
import subprocess
import sys
import traceback
from collections.abc import Mapping
from dataclasses import asdict, is_dataclass, replace
from enum import Enum
from types import ModuleType
from xml.sax.saxutils import escape

import numpy as np
from scipy.spatial.transform import Rotation


ROOT = Path(__file__).resolve().parents[4]
HEAD = "c9698096ff412286e8d0366f81f0c6adc8a08ccd"
DT = 1 / 24
STEPS = 1440
MU = 0.65


# Introduced 2026-11-30T17:05:37+08:00, TASK 7D-4. Vector supplies the production kernels' mathutils vector operations without bpy or scene state.
class Vector(np.ndarray):
    def __new__(cls, values):
        return np.array(tuple(values), dtype=float).view(cls)

    x = property(lambda self: float(self[0]))
    y = property(lambda self: float(self[1]))
    z = property(lambda self: float(self[2]))
    length = property(lambda self: float(np.linalg.norm(self)))
    length_squared = property(lambda self: float(self @ self))

    def normalized(self):
        return Vector(self / self.length) if self.length else self.copy()

    def normalize(self):
        self[:] = self.normalized()

    def cross(self, other):
        return Vector(np.cross(self, other))

    def to_tuple(self):
        return tuple(self)

    def rotation_difference(self, other):
        a, b = self.normalized(), Vector(other).normalized()
        axis = a.cross(b)
        cosine = float(a.dot(b))
        if axis.length:
            return Quaternion(axis, np.arctan2(axis.length, cosine))
        if cosine < 0:
            return Quaternion(a.cross(np.eye(3)[np.argmin(np.abs(a))]), np.pi)
        return Quaternion()


# Introduced 2026-11-30T17:05:37+08:00, TASK 7D-4. Matrix preserves homogeneous point and rotation operations used by the frozen kinematics and inertia functions.
class Matrix:
    def __init__(self, rows):
        self.array = np.array(rows.array if isinstance(rows, Matrix) else rows, dtype=float)

    def __iter__(self):
        return iter(self.array)

    def __getitem__(self, index):
        return self.array[index]

    def __matmul__(self, other):
        if isinstance(other, Matrix):
            return Matrix(self.array @ other.array)
        if self.array.shape == (4, 4) and len(other) == 3:
            return Vector(self.array[:3, :3] @ other + self.array[:3, 3])
        return Vector(self.array @ other)

    @property
    def col(self):
        return tuple(Vector(column) for column in self.array.T)

    @property
    def translation(self):
        return Vector(self.array[:3, 3])

    @translation.setter
    def translation(self, value):
        self.array[:3, 3] = value

    def to_3x3(self):
        return Matrix(self.array[:3, :3])

    def to_4x4(self):
        value = np.eye(4)
        value[:self.array.shape[0], :self.array.shape[1]] = self.array
        return Matrix(value)

    def transposed(self):
        return Matrix(self.array.T)

    def inverted(self):
        return Matrix(np.linalg.inv(self.array))

    def determinant(self):
        return float(np.linalg.det(self.array))

    def to_quaternion(self):
        return Quaternion(Rotation.from_matrix(self.array[:3, :3]))

    def to_euler(self, order="XYZ", compatible=None):
        return self.to_quaternion().to_euler(order, compatible)

    @staticmethod
    def Translation(value):  # mathutils API spelling
        matrix = Matrix(np.eye(4))
        matrix.translation = value
        return matrix

    @staticmethod
    def Rotation(angle, size, axis):  # mathutils API spelling
        rotation = Matrix(Rotation.from_euler(axis.lower(), angle).as_matrix())
        return rotation if size == 3 else rotation.to_4x4()


# Introduced 2026-11-30T17:05:37+08:00, TASK 7D-4. Quaternion adapts SciPy rotation operations to the production wxyz interface and preserves quaternion sign.
class Quaternion:
    def __init__(self, values=(1, 0, 0, 0), angle=None):
        if angle is not None:
            values = Rotation.from_rotvec(Vector(values).normalized() * angle)
        if isinstance(values, Rotation):
            values = values.as_quat(scalar_first=True)
        self.values = tuple(float(x) for x in values)

    def __iter__(self):
        return iter(self.values)

    def __getitem__(self, index):
        return self.values[index]

    def __len__(self):
        return 4

    def __matmul__(self, other):
        left = Rotation.from_quat(self.values, scalar_first=True)
        if isinstance(other, Quaternion):
            return Quaternion(left * Rotation.from_quat(other.values, scalar_first=True))
        return Vector(left.apply(other))

    def normalized(self):
        return Quaternion(np.asarray(self.values) / np.linalg.norm(self.values))

    def negate(self):
        self.values = tuple(-x for x in self.values)

    def dot(self, other):
        return float(np.dot(self.values, other.values))

    def conjugated(self):
        w, x, y, z = self.values
        return Quaternion((w, -x, -y, -z))

    def inverted(self):
        return self.normalized().conjugated()

    def to_matrix(self):
        return Matrix(Rotation.from_quat(self.values, scalar_first=True).as_matrix())

    def to_euler(self, order="XYZ", compatible=None):
        values = Rotation.from_quat(self.values, scalar_first=True).as_euler(order.lower())
        if compatible is not None:
            other = np.array((values[0] + np.pi, np.pi - values[1], values[2] + np.pi))
            previous = np.asarray(compatible.values)
            candidates = np.array((values, other))
            candidates += 2 * np.pi * np.rint((previous - candidates) / (2 * np.pi))
            values = min(candidates, key=lambda candidate: np.linalg.norm(candidate - previous))
        return Euler(values, order)


# Introduced 2026-11-30T17:05:37+08:00, TASK 7D-4. Euler provides the production XYZ transform convention via SciPy for finite pose reconstruction and ROM.
class Euler:
    def __init__(self, values, order="XYZ"):
        self.values = tuple(values)
        self.order = order

    def __iter__(self):
        return iter(self.values)

    def to_quaternion(self):
        return Quaternion(Rotation.from_euler(self.order.lower(), self.values))

    def to_matrix(self):
        return self.to_quaternion().to_matrix()


# Introduced 2026-11-30T17:05:37+08:00, TASK 7D-4. MathLoader removes the bpy import and defers type annotations in process-local copies so any attempted bpy operation fails.
class MathLoader(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, fullname, path=None, target=None):
        if fullname != "src" and not fullname.startswith("src."):
            return None
        root = ROOT.joinpath(*fullname.split("."))
        if root.is_dir():
            return importlib.util.spec_from_loader(fullname, self, is_package=True)
        if root.with_suffix(".py").is_file():
            return importlib.util.spec_from_loader(fullname, self)
        return None

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        source = ROOT.joinpath(*module.__name__.split(".")).with_suffix(".py")
        if not source.is_file():
            return
        tree = ast.parse(source.read_text(encoding="utf-8-sig"), filename=str(source))
        tree.body = [node for node in tree.body if not (
            isinstance(node, ast.Import) and [item.name for item in node.names] == ["bpy"]
            or isinstance(node, ast.ImportFrom) and node.module == "src.motion.whole_body_controller"
        )]
        exec(compile(tree, str(source), "exec", flags=__future__.annotations.compiler_flag,
                     dont_inherit=True), module.__dict__)


mathutils = ModuleType("mathutils")
mathutils.Vector = Vector
mathutils.Matrix = Matrix
mathutils.Quaternion = Quaternion
mathutils.Euler = Euler
sys.modules["mathutils"] = mathutils
sys.meta_path.insert(0, MathLoader())

from src.motion import kinematic_bridge as bridge
from src.motion.body_inertia import DEFAULT_15_SEGMENT_INERTIA_MODEL as INERTIA_MODEL
from src.motion.body_inertia import compute_whole_body_inertia_from_snapshots
from src.motion.body_kinematics import (
    BodyMotionState, BodyPoseSnapshot, compute_body_geometric_jacobians,
    create_zero_velocity_state, relative_angular_velocity, relative_rotation_vector,
)
from src.motion.contact_model import DEFAULT_LIMB_LOCAL_ANCHORS, LIMB_TO_BONE_NAME
from src.motion.joint_limits import DEFAULT_HUMANOID_ROM_MODEL as ROM
from src.rig.builder import BONE_HIERARCHY, BONE_SPECIFICATIONS
from src.rig.ik import ANKLE_REST_Z, HIP_X_OFFSET
from src.scene.environment_query import create_standard_dynamics_playground_query

MASS_MODEL = INERTIA_MODEL.mass_distribution
CONFIG = bridge.ClosedLoopControllerConfig(dt=DT)
FEET = ("foot_L", "foot_R")


# Introduced 2026-11-30T17:05:37+08:00, TASK 7D-4. load_plan retains the authored 24 Hz movement intent from the frozen scene fixture while avoiding that fixture's Blender setup.
def load_plan():
    path = ROOT / "tests" / "verify_task7d5_continuous_coordination_scene.py"
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    node = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "planned_frame")
    namespace = {
        "math": math, "DT": DT, "HIP_X_OFFSET": HIP_X_OFFSET, "ANKLE_REST_Z": ANKLE_REST_Z,
        "KinematicPlannedPose": bridge.KinematicPlannedPose, "PlannedFootTarget": bridge.PlannedFootTarget,
    }
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), "exec"), namespace)
    return namespace[node.name]


PLAN = load_plan()


# Introduced 2026-11-30T17:05:37+08:00, TASK 7D-4. coord_kernel exposes the existing finite candidate and inserts the prescribed corrections only in the B kernel; both retain all production geometry and ROM gates.
def coord_kernel(group):
    path = ROOT / "src" / "motion" / "kinematic_bridge.py"
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    function = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                    and node.name == "coordinate_articulated_planned_pose")
    returned = function.body[-1].value.elts[1]
    returned.keys.append(ast.Constant("experiment_finite_state"))
    returned.values.append(ast.parse("(candidate_pose, candidate_velocity, candidate_inertia)", mode="eval").body)
    if group == "B":
        function.args.kwonlyargs.append(ast.arg(arg="experiment_feedback"))
        function.args.kw_defaults.append(ast.Constant(None))
        equations_index = next(i for i, node in enumerate(function.body) if isinstance(node, ast.Assign)
                               and any(isinstance(target, ast.Name) and target.id == "equations"
                                       for target in node.targets))
        function.body[equations_index:equations_index] = ast.parse(
            "h_mid = h_mid - experiment_feedback['momentum_error']"
        ).body
        projection = next(node for node in function.body if isinstance(node, ast.If)
                          and isinstance(node.test, ast.Name) and node.test.id == "equations")
        solve = next(i for i, node in enumerate(projection.body) if isinstance(node, ast.Try))
        projection.body[solve:solve + 2] = ast.parse(
            "u, rank, singular_values = experiment_projection("
            "c, b, basis, jc, pose, columns, experiment_feedback)"
        ).body
    namespace = dict(vars(bridge), experiment_projection=feedback_projection)
    module = ast.fix_missing_locations(ast.Module(body=[function], type_ignores=[]))
    exec(compile(module, str(path), "exec"), namespace)
    return namespace[function.name]


# Introduced 2026-11-30T17:05:37+08:00, TASK 7D-4. initial_pose builds the exact production rest hierarchy and bootstraps the first authored frame through its finite reference reconstruction.
def initial_pose():
    planned = PLAN(1)
    environment = create_standard_dynamics_playground_query()
    environment.get_surface_by_id("flat_ground").friction_coeff = MU
    rest, lengths = {}, {}
    for name, _, head, tail, _, roll in BONE_SPECIFICATIONS:
        delta = Vector(tail) - Vector(head)
        lengths[name] = delta.length
        y_axis = delta.normalized()
        x_axis = y_axis.cross(roll).normalized()
        z_axis = x_axis.cross(y_axis)
        matrix = Matrix((x_axis, y_axis, z_axis)).transposed().to_4x4()
        matrix.translation = head
        rest[name] = matrix
    world = {name: Matrix.Translation(planned.root_position) @ matrix for name, matrix in rest.items()}
    relative_rest = {name: tuple(map(tuple, rest[parent].inverted() @ rest[name] if parent else rest[name]))
                     for name, parent in BONE_HIERARCHY.items()}
    positions = {spec.segment_id: tuple(world[spec.bone_name] @ spec.get_local_com(lengths[spec.bone_name]))
                 for spec in MASS_MODEL.segments}
    quats = {spec.segment_id: tuple(world[spec.bone_name].to_quaternion()) for spec in MASS_MODEL.segments}
    com = tuple(math.fsum(spec.mass_ratio * positions[spec.segment_id][axis] for spec in MASS_MODEL.segments)
                for axis in range(3))
    joint_quats = {name: (1., 0., 0., 0.) for name, parent in BONE_HIERARCHY.items() if parent}
    modes = {name: "LEG_IK_RESERVED" if name.startswith(("thigh.", "shin.", "foot."))
             else "ARM_FK_CANDIDATE" for name in BONE_HIERARCHY}
    modes.update(root="FIXED_ROOT_BONE", pelvis="PELVIS_CANDIDATE", spine="AXIAL_FK_CANDIDATE",
                 neck="AXIAL_FK_CANDIDATE", head="AXIAL_FK_CANDIDATE")
    seed = BodyPoseSnapshot(
        time_sec=0., frame=0, root_position=planned.root_position, root_orientation_quat=(1., 0., 0., 0.),
        root_orientation_euler_deg=(0., 0., 0.), pelvis_position=tuple(world["pelvis"].translation),
        pelvis_orientation_quat=tuple(world["pelvis"].to_quaternion()), com_world=com,
        segment_positions=positions, segment_orientations=quats, joint_quats=joint_quats,
        joint_rotations_rad={name: (0., 0., 0.) for name in joint_quats},
        end_effectors={limb: tuple(world[bone].translation) for limb, bone in LIMB_TO_BONE_NAME.items()},
        contacts={limb: True for limb in FEET}, source="production_rig_spec_math",
        bone_world_matrices={name: tuple(map(tuple, matrix)) for name, matrix in world.items()},
        bone_rest_parent_matrices=relative_rest, bone_parent_names=BONE_HIERARCHY,
        joint_allowed_dofs={name: ROM.get_spec(name).allowed_dofs if ROM.get_spec(name) else ()
                            for name in BONE_HIERARCHY},
        joint_control_modes=modes, limb_constraint_influences={limb: {"ik": weight, "rotation": weight}
            for limb, weight in (("foot_L", 1.), ("foot_R", 1.), ("hand_L", 0.), ("hand_R", 0.))},
    )
    anchors = {}
    for limb in FEET:
        foot = getattr(planned, limb)
        hit = environment.query_ground_support_at(*foot.world_xyz[:2])
        if not hit.success or not hit.allows_regular_support or hit.friction_coeff != MU:
            raise ValueError(f"Initial ground support/friction unavailable: {limb}: {hit!r}")
        anchors[limb] = hit
    zero = create_zero_velocity_state(seed, dt=DT)
    inert = compute_whole_body_inertia_from_snapshots(seed, zero, INERTIA_MODEL)
    seed_contacts = contacts_at(seed, anchors)
    _, info = KERNEL_A(
        anchored_plan(replace(planned, time_seconds=DT), anchors), BodyMotionState(seed, zero), inert,
        seed_contacts, bridge.convert_effective_contacts_to_force_constraints(seed_contacts), None, ROM, MASS_MODEL,
        source_endpoint_state=bridge.convert_body_motion_to_dynamics_state(BodyMotionState(seed, zero), inert),
        inertia_model=INERTIA_MODEL,
    )
    pose = replace(info["experiment_finite_state"][0], time_sec=0.)
    zero = create_zero_velocity_state(pose, dt=DT)
    return pose, zero, compute_whole_body_inertia_from_snapshots(pose, zero, INERTIA_MODEL), anchors


# Introduced 2026-11-30T17:05:37+08:00, TASK 7D-4. anchored_plan threads each environmental sole point through the production lock contract without writing an ankle coordinate.
def anchored_plan(planned, anchors):
    return replace(planned, **{
        limb: replace(getattr(planned, limb), contact_anchor_world_xyz=anchors[limb].contact_point_world)
        for limb in FEET
    })


# Introduced 2026-11-30T17:05:37+08:00, TASK 7D-4. contacts_at verifies finite sole geometry and constructs the existing force solver's contact inputs.
def contacts_at(pose, anchors):
    records = {}
    for limb, hit in anchors.items():
        record = bridge.ContactRecord(
            contact_id=f"{limb}:{hit.surface_id}", limb=limb, surface_id=hit.surface_id,
            world_position=hit.contact_point_world, world_normal=hit.surface_normal_world,
            body_local_anchor=DEFAULT_LIMB_LOCAL_ANCHORS[limb], friction_coeff_static=hit.friction_coeff,
            friction_coeff_dynamic=max(0., hit.friction_coeff - 0.10),
            metadata={"allows_regular_support": hit.allows_regular_support},
        )
        point = record.compute_body_anchor_world_position(pose.bone_world_matrices[LIMB_TO_BONE_NAME[limb]])
        compliance = record.check_geometric_compliance(point)
        if not compliance.is_valid:
            raise ValueError(f"Finite contact {limb} at {point!r} violates {compliance!r}")
        record.set_compliance_result(compliance)
        records[limb] = record
    return bridge.MultiContactState(frame=pose.frame, time_sec=pose.time_sec, contacts=records)


# Introduced 2026-11-30T17:05:37+08:00, TASK 7D-4. displacement computes the ordered 63-coordinate SO(3) difference for the frozen Jacobian, including pelvis translation in its rest-parent basis.
def displacement(start, end, columns):
    pelvis = []
    for pose in (start, end):
        rest = Matrix(pose.bone_rest_parent_matrices["pelvis"])
        root = Matrix(pose.bone_world_matrices["root"])
        world = Matrix(pose.bone_world_matrices["pelvis"])
        pelvis.append((rest.inverted() @ root.inverted() @ world).translation)
    result = [*(np.asarray(end.root_position) - start.root_position),
              *relative_angular_velocity(Quaternion(start.root_orientation_quat),
                                         Quaternion(end.root_orientation_quat), 1., frame="world"),
              *(pelvis[1] - pelvis[0])]
    for _, name, axis in columns[9:]:
        if axis == "X":
            result.extend(relative_rotation_vector(Quaternion(start.joint_quats[name]),
                                                   Quaternion(end.joint_quats[name])))
    if len(result) != 63:
        raise ValueError(f"Expected 63 generalized coordinates, obtained {len(result)}")
    return np.asarray(result)


# Introduced 2026-11-30T17:05:37+08:00, TASK 7D-4. finite_measurement evaluates all 15 segment rates and centroidal momentum on the reconstructed pose; the production bridge's interval estimates are retained separately for its causal baseline.
def finite_measurement(state, previous):
    pose, velocity, inertia = state
    columns, jv, jw, jc = compute_body_geometric_jacobians(pose, MASS_MODEL)
    cmm_columns, _, ah = bridge.compute_body_centroidal_momentum_matrix(pose, inertia, MASS_MODEL)
    if columns != cmm_columns or len(columns) != 63:
        raise ValueError("Finite geometric and momentum coordinates differ")
    rates = displacement(previous, pose, columns) / DT
    com_velocity = tuple(np.asarray(jc).T @ rates)
    measured = replace(velocity, com_linear_velocity=com_velocity,
                       segment_linear_velocities={name: tuple(np.asarray(jac).T @ rates) for name, jac in jv.items()},
                       segment_angular_velocities={name: tuple(np.asarray(jac).T @ rates) for name, jac in jw.items()})
    inertia = compute_whole_body_inertia_from_snapshots(pose, measured, INERTIA_MODEL)
    check = np.asarray(ah).T @ rates - inertia.angular_momentum_body_com
    if not np.isfinite(check).all():
        raise ValueError("Finite H = A_H q_dot produced non-finite values")
    return measured, inertia, rates, check


# Introduced 2026-11-30T17:05:37+08:00, TASK 7D-4. feedback_projection applies the fixed translational/rotational PD increments and projects them onto the primary constraints' null space in the production actuation basis.
def feedback_projection(matrix, target, basis, jc, actual, columns, feedback):
    previous, next_pose = feedback["reference_pose"], feedback["next_reference_pose"]
    gains_p = np.full(63, 25.)
    gains_d = np.full(63, 8.)
    gains_p[np.r_[0:3, 6:9]] = 16.
    gains_d[np.r_[0:3, 6:9]] = 6.
    error_q = displacement(previous, actual, columns)
    error_v = feedback["actual_rates"] - feedback["reference_rates"]
    intended = displacement(previous, next_pose, columns)
    posture = intended - DT**2 * (gains_p * error_q + gains_d * error_v)
    error_c = np.asarray(actual.com_world) - previous.com_world
    error_vc = np.asarray(feedback["actual_velocity"].com_linear_velocity) - feedback["reference_velocity"].com_linear_velocity
    posture_c = np.asarray(next_pose.com_world) - previous.com_world - DT**2 * (16 * error_c + 6 * error_vc)
    posture_operator = np.vstack((basis, jc @ basis))
    posture_input = np.r_[posture, posture_c]
    inverse = np.linalg.pinv(matrix, rcond=1e-10)
    primary = inverse @ target
    null = np.eye(matrix.shape[1]) - inverse @ matrix
    posture_native = np.linalg.lstsq(posture_operator, posture_input, rcond=1e-10)[0]
    increment = primary + null @ posture_native
    singular = np.linalg.svd(matrix, compute_uv=False)
    feedback["diagnostics"].update(
        eq_error_q=error_q, eq_error_v=error_v, delta_q_ref=intended, delta_q_des=posture,
        com_error=error_c, com_velocity_error=error_vc, com_posture_increment=posture_c,
        primary_residual=matrix @ primary - target,
        null_constraint_max_abs=float(np.max(np.abs(matrix @ null))),
        posture_constraint_residual=matrix @ (null @ posture_native),
        primary_increment=basis @ primary, projected_posture_increment=basis @ (null @ posture_native),
    )
    feedback["failure_inputs"].update(primary_matrix=matrix, primary_target=target, actuation_basis=basis)
    return increment, int(np.count_nonzero(singular > singular[0] * 1e-10)), singular


KERNEL_A = coord_kernel("A")
KERNEL_B = coord_kernel("B")


# Introduced 2026-11-30T17:05:37+08:00, TASK 7D-4. errors records state deviations with SO(3) logs and keeps meters, radians and their rates as separate series.
def errors(actual_pose, actual_velocity, ref_pose, ref_velocity, momentum, h_star):
    return {
        "momentum_kg_m2_s": np.asarray(momentum) - h_star,
        "root_position_m": np.asarray(actual_pose.root_position) - ref_pose.root_position,
        "root_rotation_rad": relative_angular_velocity(Quaternion(ref_pose.root_orientation_quat),
                                                       Quaternion(actual_pose.root_orientation_quat), 1., frame="world"),
        "pelvis_position_m": np.asarray(actual_pose.pelvis_position) - ref_pose.pelvis_position,
        "com_position_m": np.asarray(actual_pose.com_world) - ref_pose.com_world,
        "com_velocity_m_s": np.asarray(actual_velocity.com_linear_velocity) - ref_velocity.com_linear_velocity,
        **{f"{name}_rotation_rad": relative_rotation_vector(Quaternion(ref_pose.joint_quats[name]),
                                                            Quaternion(actual_pose.joint_quats[name]))
           for name in actual_pose.joint_quats},
        **{f"{name}_angular_velocity_rad_s": np.asarray(velocity) - ref_velocity.joint_angular_velocities[name]
           for name, velocity in actual_velocity.joint_angular_velocities.items()},
    }


# Introduced 2026-11-30T17:05:37+08:00, TASK 7D-4. json_value serializes the original interval inputs, measurements, and diagnostics without dropping non-finite failure evidence.
def json_value(value):
    if is_dataclass(value):
        return json_value(asdict(value))
    if isinstance(value, Mapping):
        return {k: json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, np.ndarray)):
        return [json_value(x) for x in value]
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (float, np.floating)):
        return float(value) if math.isfinite(value) else str(value)
    return value


# Introduced 2026-11-30T17:05:37+08:00, TASK 7D-4. run_group advances one independent 1440-interval trajectory and preserves each interval before attempting the next one.
def run_group(group, directory, bootstrap):
    completed = []
    failure = None
    context = {"formula": "initial state", "frame": 1, "seconds": 0.}
    with (directory / f"{group}_intervals.jsonl").open("x", encoding="utf-8") as raw:
        try:
            pose, velocity, inertia, anchors = bootstrap
            actual = (pose, velocity, inertia)
            references = [actual]
            physical_state = bridge.convert_body_motion_to_dynamics_state(BodyMotionState(pose, velocity), inertia)
            previous_step = None
            h_star = np.asarray(inertia.angular_momentum_body_com)
            measurement = finite_measurement(actual, pose)
            ref_measurement = measurement
            for frame in range(2, STEPS + 2):
                time = (frame - 1) * DT
                context = {"formula": "environment contact geometry and independent reference", "frame": frame,
                           "seconds": time, "source_frame": frame - 1, "source_seconds": time - DT,
                           "reference_state": references[-1], "actual_state": actual,
                           "dynamics_source": physical_state, "H_star": h_star, "contact_queries": anchors}
                pose, velocity, inertia = actual
                source = BodyMotionState(pose, velocity)
                contacts = contacts_at(pose, anchors)
                constraints = bridge.convert_effective_contacts_to_force_constraints(contacts)
                if len(constraints) != len(FEET) or any(spec.friction_coeff != MU for spec in constraints):
                    raise ValueError("Production force constraints lost a support or its Coulomb coefficient")
                planned = anchored_plan(PLAN(frame), anchors)
                ref_pose, ref_velocity, ref_inertia = references[-1]
                ref_body = BodyMotionState(ref_pose, ref_velocity)
                ref_contacts = contacts_at(ref_pose, anchors)
                ref_constraints = bridge.convert_effective_contacts_to_force_constraints(ref_contacts)
                context.update(planned=planned, contact_constraints=constraints, reference_constraints=ref_constraints)
                _, reference_info = KERNEL_A(
                    planned, ref_body, ref_inertia, ref_contacts, ref_constraints, None, ROM, MASS_MODEL,
                    source_endpoint_state=bridge.convert_body_motion_to_dynamics_state(ref_body, ref_inertia),
                    inertia_model=INERTIA_MODEL,
                )
                next_reference = reference_info["reference_state"]
                reference_speed = Vector(ref_velocity.com_linear_velocity)
                reference_momentum = Vector(ref_inertia.angular_momentum_body_com)
                if len(references) == 2:
                    older_pose, older_velocity, older_inertia = references[0]
                    elapsed = ref_pose.time_sec - older_pose.time_sec
                    midpoint_spacing = elapsed / 2 if older_pose.frame == 1 else (elapsed + older_velocity.dt) / 2
                    factor = (elapsed / 2) / midpoint_spacing
                    reference_speed += factor * (reference_speed - Vector(older_velocity.com_linear_velocity))
                    reference_momentum += factor * (reference_momentum - Vector(older_inertia.angular_momentum_body_com))
                reference_omega = ref_inertia.inertia_tensor_body_com.to_matrix().inverted() @ reference_momentum
                desired = bridge.DesiredMotionReference(
                    target_com_position_world=next_reference[0].com_world,
                    target_orientation_quat_world=next_reference[0].root_orientation_quat,
                    target_com_velocity_world=tuple(reference_speed), target_angular_velocity_world=tuple(reference_omega),
                )
                context.update(formula="Coulomb contact forces and closed-loop forward dynamics", desired=desired,
                               next_reference=next_reference)
                step = bridge.step_closed_loop_dynamics(physical_state, desired, constraints, CONFIG, frame_index=pose.frame)
                context["step"] = step.to_dict()
                target = bridge.convert_dynamics_result_to_motion_target(
                    source, physical_state, step, target_frame=frame, target_time_sec=time, dt=DT,
                    source_interval_telemetry=previous_step, source_interval_inertia=inertia,
                )
                context.update(formula="H_bar_cmd, coupled joint constraints, finite IK reconstruction and ROM",
                               motion_target=target)
                momentum_error = np.asarray(measurement[1].angular_momentum_body_com) - h_star
                coordination_feedback = {}
                if group == "B":
                    coordination_feedback["experiment_feedback"] = {
                        "momentum_error": momentum_error, "reference_pose": ref_pose,
                        "next_reference_pose": next_reference[0], "actual_rates": measurement[2],
                        "reference_rates": ref_measurement[2], "actual_velocity": measurement[0],
                        "reference_velocity": ref_measurement[0], "diagnostics": {}, "failure_inputs": context,
                    }
                kernel = KERNEL_B if group == "B" else KERNEL_A
                _, info = kernel(
                    planned, source, inertia, contacts, constraints, target, ROM, MASS_MODEL,
                    source_endpoint_state=physical_state, planned_reference_pose=next_reference[0],
                    inertia_model=INERTIA_MODEL, **coordination_feedback,
                )
                candidate = info.pop("experiment_finite_state")
                next_pose, next_velocity, next_inertia = candidate
                context.update(formula="finite contact, geometric Jacobian, CMM and H_star recurrence",
                               finite_candidate=candidate, coordination=info)
                final_contacts = contacts_at(next_pose, anchors)
                new_measurement = finite_measurement(candidate, pose)
                new_reference_measurement = finite_measurement(next_reference, ref_pose)
                torque = np.asarray(step.actual_net_torque_about_com_world)
                next_h_star = h_star + torque * DT
                deviations = errors(next_pose, new_measurement[0], next_reference[0], new_reference_measurement[0],
                                    new_measurement[1].angular_momentum_body_com, next_h_star)
                if not all(np.isfinite(v).all() for v in deviations.values()):
                    raise ValueError("Non-finite experimental errors")

                # Reuse the baseline's measured-interval to endpoint conversion for the next production step.
                estimate = bridge.convert_body_motion_to_dynamics_state(BodyMotionState(next_pose, next_velocity),
                                                                       next_inertia)
                predicted_interval_velocity = (np.asarray(step.state_next.com_position_world)
                                               - step.state_current.com_position_world) / DT
                velocity_correction = np.asarray(step.state_next.com_velocity_world) - predicted_interval_velocity
                momentum_correction = 0.5 * (np.asarray(step.state_next.angular_momentum_about_com_world)
                                             - step.state_current.angular_momentum_about_com_world)
                physical_state = replace(estimate,
                    com_velocity_world=tuple(np.asarray(estimate.com_velocity_world) + velocity_correction),
                    angular_momentum_about_com_world=tuple(np.asarray(estimate.angular_momentum_about_com_world)
                                                           + momentum_correction))
                diagnostics = coordination_feedback.get("experiment_feedback", {}).get("diagnostics", {})
                deviations_norm = {name: float(np.linalg.norm(value)) for name, value in deviations.items()}
                forces = {}
                for spec in constraints:
                    force = np.asarray(step.actual_contact_forces[spec.contact_id])
                    normal = np.asarray(spec.surface_normal_world)
                    fn = float(force @ normal)
                    tangential = force - fn * normal
                    forces[spec.contact_id] = {"force_n": force, "normal_n": fn, "tangential_n": tangential,
                                              "cone_residual_n": float(np.linalg.norm(tangential)) - MU * fn}
                total_force = sum((forces[spec.contact_id]["force_n"] for spec in constraints), np.zeros(3))
                total_torque = sum((np.cross(np.asarray(spec.contact_point_world) - step.state_current.com_position_world,
                                             forces[spec.contact_id]["force_n"]) for spec in constraints), np.zeros(3))
                row = {
                    "group": group, "interval": frame - 1, "frame": frame, "seconds": time,
                    "H_star_source_kg_m2_s": h_star, "H_star_kg_m2_s": next_h_star,
                    "H_actual_kg_m2_s": new_measurement[1].angular_momentum_body_com,
                    "e_H_source_kg_m2_s": momentum_error,
                    "delta_n_kg_m2_s": deviations["momentum_kg_m2_s"] - (0 if group == "B" else momentum_error),
                    "errors_vectors": deviations, "errors_norms": deviations_norm, "actual_pose": next_pose,
                    "actual_jacobian_velocity": new_measurement[0], "actual_jacobian_inertia": new_measurement[1],
                    "reference_state": next_reference, "reference_jacobian_velocity": new_reference_measurement[0],
                    "actual_generalized_rates": new_measurement[2], "reference_generalized_rates": new_reference_measurement[2],
                    "angular_momentum_cmm_difference": new_measurement[3], "step": step.to_dict(),
                    "contact_forces": forces, "final_contact_geometry": final_contacts,
                    "newton_balance_residual_n": (MASS_MODEL.total_mass_kg
                        * (np.asarray(step.actual_linear_acceleration_world) - CONFIG.gravity_acceleration_world)
                        - total_force),
                    "torque_balance_residual_nm": torque - total_torque,
                    "coordination": info, "experiment_feedback": diagnostics,
                }
                raw.write(json.dumps(json_value(row), allow_nan=False, separators=(",", ":")) + "\n")
                raw.flush()
                completed.append((time, deviations_norm, tuple(deviations["momentum_kg_m2_s"])))
                actual, measurement, ref_measurement, h_star = candidate, new_measurement, new_reference_measurement, next_h_star
                references = [references[-1], next_reference]
                previous_step = step
                if frame == 2 or (frame - 1) % 240 == 0:
                    print(f"\033[36m{group}: interval {frame - 1}/{STEPS}\033[0m", flush=True)
        except Exception as exc:
            failure = {"frame": context["frame"], "seconds": context["seconds"], "formula": context["formula"],
                       "reason": str(exc), "traceback": traceback.format_exc(), "inputs": context}
            (directory / f"{group}_failure.json").write_text(json.dumps(json_value(failure), indent=2), encoding="utf-8")
            print(f"\033[31m{group}: frame {failure['frame']}: {exc}\033[0m", file=sys.stderr, flush=True)
    return completed, failure


# Introduced 2026-11-30T17:05:37+08:00, TASK 7D-4. statistics computes per-series summaries on the recorded sample domain, keeping signed axis values separate.
def statistics(values):
    values = np.asarray(values, dtype=float)
    return {"mean": float(np.mean(values)), "rms": float(np.sqrt(np.mean(values**2))),
            "max_abs": float(np.max(np.abs(values))), "final": float(values[-1])}


# Introduced 2026-11-30T17:05:37+08:00, TASK 7D-4. write_curves creates fixed 0–60 s overlays so early termination leaves clearly empty intervals instead of interpolated results.
def write_curves(path, title, series):
    width = 840
    height = len(series) * 152 + 66
    elements = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
                '<rect width="100%" height="100%" fill="white"/>',
                f'<text x="22" y="27" font-size="19">{escape(title)}</text>',
                '<text x="22" y="50" fill="#075985" font-size="13">A · Production</text>',
                '<text x="145" y="50" fill="#b45309" font-size="13">B · Joint feedback</text>']
    for index, (name, curves) in enumerate(series.items()):
        top = 74 + 152 * index
        minimum = min([0.] + [value for curve in curves.values() for _, value in curve])
        maximum = max([0.] + [value for curve in curves.values() for _, value in curve])
        end = maximum if maximum > minimum else minimum + 1.
        elements += [f'<text x="22" y="{top}" font-size="14">{escape(name)}</text>',
                     f'<rect x="105" y="{top+12}" width="700" height="89" fill="#f8fafc" stroke="#cbd5e1"/>',
                     f'<text x="98" y="{top+20}" text-anchor="end" font-size="10">{end:.4g}</text>',
                     f'<text x="98" y="{top+101}" text-anchor="end" font-size="10">{minimum:.4g}</text>']
        for second in range(0, 61, 10):
            x = 105 + second * 700 / 60
            elements.append(f'<text x="{x}" y="{top+120}" text-anchor="middle" font-size="11">{second} s</text>')
        for group, points in curves.items():
            if points:
                mapped = [(105 + time * 700 / 60, top + 101 - 89 * (value - minimum) / (end - minimum))
                          for time, value in points]
                color = "#075985" if group == "A" else "#b45309"
                vertices = " ".join(f"{x:.4f},{y:.4f}" for x, y in mapped)
                elements.append(f'<polyline fill="none" stroke="{color}" stroke-width="1.6" points="{vertices}"/>')
                x, y = mapped[-1]
                elements.append(f'<circle cx="{x:.4f}" cy="{y:.4f}" r="2.2" fill="{color}"/>')
    elements.append("</svg>")
    path.write_text("\n".join(elements), encoding="utf-8")


# Introduced 2026-11-30T17:05:37+08:00, TASK 7D-4. report summarizes the two recorded metric families and limits comparative statistics to their shared time domain.
def report(directory, groups):
    common = min(len(samples) for samples, _ in groups.values())
    stats = {"task": "7D-4", "frozen_head": HEAD, "intervals_requested": STEPS, "fps": 24,
             "friction": MU, "common_intervals": common, "groups": {}}
    notes = ["TASK 7D-4 | Pure mathematical A/B comparison", f"Frozen production commit {HEAD}",
             "19 bones, 15 segments, 63 generalized coordinates, 24 Hz, 60 s, Coulomb μ=0.65.",
             "Both groups use the existing planned_frame intent, model, analytic playground foot contacts,",
             "force solver, dynamics step, production actuation basis, and finite IK geometry.",
             "Root and pelvis start at the first authored pose with zero rates. The geometry is reconstructed",
             "from the frozen rig specification using SciPy/NumPy arithmetic in a standalone Python process.",
             "Recorded H is evaluated from the reconstructed pose with segment velocities J(q) q_dot.",
             "Generalized rates use the completed interval's finite SO(3) displacement evaluated at its end.",
             "The production predictor retains its finite-difference interval and endpoint-estimate semantics.",
             "H_star is initialized once and integrates the admitted solver's actual torque at each interval.",
             "B uses k=1, rotation PD (25,8), translation PD (16,6) in the allowed actuation basis.",
             "The B null space includes existing native control constraints along with contact, CoM and CMM.",
             "Contact, ROM and linear residuals are validity diagnostics. All statistics retain separate units.",
             "This experiment models IK geometry in Python. It contains no Blender execution measurements.", ""]
    metrics = next((list(samples[0][1]) for samples, _ in groups.values() if samples), [])
    curves = {metric: {} for metric in (*metrics, "momentum_x_kg_m2_s", "momentum_y_kg_m2_s", "momentum_z_kg_m2_s")}
    for group, (samples, failure) in groups.items():
        entry = {"runs": 1, "completed_intervals": len(samples), "last_seconds": samples[-1][0] if samples else 0.,
                 "completed": len(samples) == STEPS}
        if failure:
            entry["failure"] = {key: failure[key] for key in ("frame", "seconds", "formula", "reason")}
        notes.append(f"Group {group} completed {len(samples)}/{STEPS} intervals through t={entry['last_seconds']:.8g} s.")
        if failure:
            notes.append(f"Stopped at frame {failure['frame']}, t={failure['seconds']:.8g} s. {failure['reason']}")
        for name in metrics:
            curves[name][group] = [(time, norms[name]) for time, norms, _ in samples]
        for index, axis in enumerate("xyz"):
            curves[f"momentum_{axis}_kg_m2_s"][group] = [(time, vector[index]) for time, _, vector in samples]
        for label, count in (("available_interval_statistics", len(samples)), ("paired_interval_statistics", common)):
            entry[label] = {name: statistics([v for _, v in values[group][:count]])
                            for name, values in curves.items() if count}
        stats["groups"][group] = entry
    if common < STEPS:
        notes += ["", f"Only {common} paired intervals are available. The 60-second comparison is incomplete.",
                  "Statistics use the recorded domains shown in statistics.json. Blank time spans have no samples."]
    (directory / "statistics.json").write_text(json.dumps(stats, indent=2) + "\n", encoding="utf-8")
    (directory / "report.txt").write_text("\n".join(notes) + "\n", encoding="utf-8")
    if metrics:
        write_curves(directory / "angular_momentum.svg", "Angular momentum tracking error", {
            key: value for key, value in curves.items() if key.startswith("momentum_")})
        write_curves(directory / "motion_state.svg", "Motion state deviations", {
            key: value for key, value in curves.items() if not key.startswith("momentum_")})


# Introduced 2026-11-30T17:05:37+08:00, TASK 7D-4. main freezes the actual execution inputs, runs both groups once, and publishes the evidence from that invocation.
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    git = lambda *arguments: subprocess.check_output(["git", *arguments], cwd=ROOT, text=True).strip()
    branch, head = git("branch", "--show-current"), git("rev-parse", "HEAD")
    if branch != "task/7d-5" or head != HEAD:
        raise SystemExit(f"Frozen source mismatch: {branch} {head}")
    if git("status", "--porcelain", "--", "src", "tests"):
        raise SystemExit("Frozen source or plan fixture has local changes")
    directory = args.out.resolve()
    directory.mkdir(exist_ok=False)
    with (directory / "execution.json").open("x", encoding="utf-8") as output:
        json.dump({"branch": branch, "head": head, "interpreter": sys.executable, "runtime": sys.version,
                   "argv": sys.argv, "groups": ["A", "B"], "dt": DT, "interval_count": STEPS,
                   "friction": MU, "momentum_k": 1, "translation_gains": [16, 6], "rotation_gains": [25, 8]},
                  output, indent=2)
    bootstrap = initial_pose()
    with (directory / "initial_state.json").open("x", encoding="utf-8") as output:
        json.dump(json_value(bootstrap), output, indent=2, allow_nan=False)
    groups = {group: run_group(group, directory, bootstrap) for group in ("A", "B")}
    report(directory, groups)
    return int(any(failure is not None for _, failure in groups.values()))


if __name__ == "__main__":
    raise SystemExit(main())
