"""Coordinate the existing finite whole-body configuration before WBC dispatch."""

from __future__ import annotations

from dataclasses import replace
import math
from numbers import Real
from typing import TYPE_CHECKING, Any, Dict, Mapping, Optional, Sequence, Tuple

from mathutils import Euler, Matrix, Quaternion, Vector

from src.motion.body_inertia import (
    compute_body_centroidal_momentum_matrix,
    compute_whole_body_inertia_from_snapshots,
    resolve_root_velocity_for_centroidal_momentum,
)
from src.motion.body_kinematics import (
    compute_body_geometric_jacobians,
    compute_differential_velocity,
    relative_angular_velocity,
)
from src.motion.contact_model import ContactLifecycle, ContactType, LIMB_TO_BONE_NAME
from src.motion.forward_dynamics import ForwardDynamicsState
from src.motion.joint_limits import (
    ROM_CANDIDATE_TOLERANCE_RAD,
    compute_two_bone_reach_bounds,
    normalize_angle_rad,
)

if TYPE_CHECKING:
    from src.motion.experimental_joint_constraints import ExperimentalConstraints
    from src.motion.body_inertia import BodyInertiaModel, WholeBodyInertiaState
    from src.motion.body_kinematics import BodyMotionState, BodyPoseSnapshot
    from src.motion.contact_force_solver import ContactConstraintSpec
    from src.motion.contact_model import MultiContactState
    from src.motion.joint_limits import JointModel
    from src.motion.kinematic_bridge import DynamicsMotionTarget, KinematicPlannedPose
    from src.motion.rigid_link import BodyMassDistribution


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
# [MOVED 2026-12-03T23:13:01+08:00] TASK: Bridge拆分 / 3
# FUNCTION: coordinate_articulated_planned_pose
# SOURCE: src/motion/kinematic_bridge.py:973–2071
# PURPOSE: Solve the existing finite whole-body candidate for reference reconstruction and dispatch.
# REASON: Place the existing configuration decision in the coordinator while Bridge retains dispatch.
# [UPDATED 2026-12-04T00:28:51+08:00]
# TASK 7-3
# FUNCTION: coordinate_articulated_planned_pose
# PURPOSE: Resolve the Root reference increment from interval-averaged centroidal momentum, CoM velocity and planned internal tangent rates when dynamics omits a rigid-body Root pose.
# REASON: Let the whole-body coordinator decide articulated Root and limb configuration while dynamics supplies centroidal CoM and angular momentum evolution.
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
    # [INTRODUCED 2026-12-02T13:37:11+08:00]
    # TASK: 全身统一架构收敛 / Bridge 多重生产路径与控制权收敛
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Distinguish reference reconstruction from production kinematics.
    # REASON: A production interval may have no dynamics prediction.
    reference_only: bool = False,
    # [INTRODUCED 2026-12-02T14:45:12+08:00]
    # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Accept live actuator facts and resolved contact intent separately from the pose seed.
    # REASON: Keep actual constraint metadata independent of action targets and of reference reconstruction.
    actuator_pose: Optional[BodyPoseSnapshot] = None,
    committed_actuator_pose: Optional[BodyPoseSnapshot] = None,
    native_hinge_limits: Optional[Mapping[str, Tuple[float, float]]] = None,
    active_limb_targets: Optional[Mapping[str, Dict[str, Any]]] = None,
    experiment: Optional[ExperimentalConstraints] = None,
    vb_previous=None,
    execution_candidates=None,
    execution_rejection=None,
) -> Optional[Tuple[KinematicPlannedPose, Dict[str, Any]]]:
    """Solve finite articulated candidates or select a retained candidate after rollback."""
    # [INTRODUCED 2026-12-10T20:53:54+08:00] TASK FB-F16-2
    # FUNCTION: coordinate_articulated_planned_pose execution rejection selection
    # PURPOSE: Select only a fully evaluated configuration retained by this frame's search.
    # REASON: Reselection must not restart numerical work or submit the rejected configuration again.
    if execution_rejection is not None:
        rejected_pose = execution_rejection.same_frame_feedback["candidate_pose"]
        execution_candidates[:] = [
            (effective, evidence)
            for effective, evidence in execution_candidates
            if evidence["candidate_pose"].root_position != rejected_pose.root_position
            or evidence["candidate_pose"].bone_world_matrices != rejected_pose.bone_world_matrices
        ]
        if execution_candidates:
            return execution_candidates.pop(0)
        return None

    import numpy as np

    # [INTRODUCED 2026-12-07T21:42:23+08:00] TASK third-joint
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Opt into read-only experimental domains within the same finite
    # evaluation and dispatch path. The sandbox owns the input lifecycle.
    # SOURCE: FIX-1 BOX, FIX3 directional bounds and the approved joint solve.
    if experiment is not None:
        from src.motion.experimental_joint_constraints import (
            clip_root_seed,
            final_margins,
            finite_metrics,
            inside_box,
            search_direction,
            soft_distance,
        )

    from src.motion.framework import validate_root_orientation_quat_world
    from src.motion.kinematic_bridge import PlannedHandTarget

    # [INTRODUCED 2026-12-01T23:43:39+08:00]
    # TASK: 全身统一架构收敛 / 初始化与连续帧统一求解生命周期
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Admit initialization and time-advanced solves separately before shared geometry.
    # REASON: Require actual source identity and elapsed time only for interval inputs.
    initializing = initial_pose is not None
    constrained_interval = motion_target is not None
    if initializing:
        if (source_body is not None or source_endpoint_state is not None
                or source_contacts is not None or source_constraints
                or constrained_interval or reference_only or planned_reference_pose is not None):
            raise ValueError("ARTICULATED_INFEASIBLE: initialization cannot carry interval state")
        pose = initial_pose
        if (type(pose.frame) is not int or type(planned.frame) is not int
                or pose.frame != planned.frame or pose.time_sec != planned.time_seconds
                or not math.isfinite(pose.time_sec)):
            raise ValueError("ARTICULATED_INFEASIBLE: initialization sample does not match its frame")
        dt = None
    else:
        if reference_only and constrained_interval:
            raise ValueError("ARTICULATED_INFEASIBLE: a reference solve cannot consume a dynamics prediction")
        if source_body is None or source_contacts is None:
            raise ValueError("ARTICULATED_INFEASIBLE: missing pose or contacts for interval solve")
        pose = source_body.pose
        dt = motion_target.dt if constrained_interval else planned.time_seconds - pose.time_sec
        target_source_frame = motion_target.source_frame if constrained_interval else pose.frame
        target_frame = motion_target.target_frame if constrained_interval else planned.frame
        source_time = motion_target.source_time_sec if constrained_interval else pose.time_sec
        target_time = motion_target.target_time_sec if constrained_interval else planned.time_seconds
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
    # [INTRODUCED 2026-12-02T13:37:11+08:00]
    # TASK: 全身统一架构收敛 / Bridge 多重生产路径与控制权收敛
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Check physical endpoint provenance for intervals that supply it.
    # REASON: A kinematic source carries actual geometry without a forward dynamics endpoint.
    if constrained_interval or source_endpoint_state is not None:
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
    # [UPDATED 2026-12-04T13:42:01+08:00] TASK 7-4
    # coordinate_articulated_planned_pose shares the fixed source CMM with all trial poses.
    source_momentum_matrix = None
    if not initializing:
        source_momentum_matrix = compute_body_centroidal_momentum_matrix(
            pose, source_inertia, mass_distribution,
        )
    if constrained_interval:
        momentum_columns, _, angular_columns = source_momentum_matrix
        if columns != momentum_columns:
            raise ValueError("ARTICULATED_INFEASIBLE: geometric and momentum columns differ")

    world = pose.bone_world_matrices
    rest = pose.bone_rest_parent_matrices
    parents = pose.bone_parent_names
    dofs = pose.joint_allowed_dofs
    # [INTRODUCED 2026-12-02T14:45:12+08:00]
    # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Define the configuration from anatomy and admit actual native capabilities separately.
    # REASON: Legacy hand flags express the requested command, while measured constraint state controls actuator admission.
    observed = actuator_pose if actuator_pose is not None else pose
    expected_actuators = committed_actuator_pose if committed_actuator_pose is not None else pose
    modes = observed.joint_control_modes
    influences = observed.limb_constraint_influences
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
        if modes[bone] not in (
            "FIXED_ROOT_BONE", "PELVIS_CANDIDATE", "AXIAL_FK_CANDIDATE",
            "ARM_FK_CANDIDATE", "ARM_IK_RESERVED", "LEG_IK_RESERVED",
        ):
            raise ValueError(f"ARTICULATED_INFEASIBLE: {bone} has an unresolved actuator")

    targets = {"foot_L": planned.foot_L, "foot_R": planned.foot_R,
               "hand_L": planned.hand_L, "hand_R": planned.hand_R}
    chains = {}
    for limb, target in targets.items():
        weights = influences[limb]
        if set(weights) != {"ik", "rotation"} or any(
            isinstance(weight, bool) or not isinstance(weight, Real) or not math.isfinite(weight)
            or not 0.0 <= weight <= 1.0 for weight in weights.values()
        ):
            raise ValueError(f"ARTICULATED_INFEASIBLE: missing or invalid {limb} constraints")
        endpoint = LIMB_TO_BONE_NAME[limb]
        hinge = parents[endpoint]
        upper = parents[hinge]
        native_active = all(weight == 1.0 for weight in weights.values())
        if limb.startswith("foot"):
            if not native_active or any(modes[bone] != "LEG_IK_RESERVED" for bone in (upper, hinge, endpoint)):
                raise ValueError(f"ARTICULATED_INFEASIBLE: {limb} requires full leg IK")
            chains[limb] = (upper, hinge, endpoint)
            continue

        if not native_active and any(weight != 0.0 for weight in weights.values()):
            raise ValueError(f"ARTICULATED_PARTIAL_IK_UNMODELED: {limb} measured influence")
        actual_mode = "ARM_IK_RESERVED" if native_active else "ARM_FK_CANDIDATE"
        if target is not None:
            if target.position_space not in ("WORLD", "ROOT_LOCAL") or (
                target.position_space == "ROOT_LOCAL" and (target.is_locked or target.contact_intent)
            ):
                raise ValueError(f"ARTICULATED_INFEASIBLE: invalid {limb} target space or lock")
            if target.enabled and (isinstance(target.weight, bool) or not isinstance(target.weight, Real)
                                   or target.weight not in (0.0, 1.0)):
                raise ValueError(f"ARTICULATED_PARTIAL_IK_UNMODELED: {limb} requested influence")
            wants_native = target.enabled and target.weight == 1.0
        else:
            wants_native = expected_actuators.joint_control_modes[hinge] == "ARM_IK_RESERVED"
        target_mode = "ARM_IK_RESERVED" if wants_native else "ARM_FK_CANDIDATE"
        if any(modes[bone] != actual_mode for bone in (upper, hinge, endpoint)) or (
            actual_mode != target_mode and not initializing
        ) or (
            not initializing and committed_actuator_pose is not None
            and actual_mode != committed_actuator_pose.joint_control_modes[hinge]
        ):
            raise ValueError(f"ARTICULATED_INFEASIBLE: {limb} control mode transition")
        # [INTRODUCED 2026-12-02T15:04:40+08:00]
        # TASK: 全身统一架构收敛 / 第二项收尾
        # FUNCTION: coordinate_articulated_planned_pose
        # PURPOSE: Keep actuator admission independent of optional spatial intent.
        # REASON: An explicit active IK request or contact intent still needs an authored position.
        if target is not None and target.world_xyz is None and (
            wants_native or target.is_locked or target.contact_intent
        ):
            raise ValueError(f"ARTICULATED_INFEASIBLE: {limb} IK or contact requires a position target")
        if wants_native:
            chains[limb] = (upper, hinge, endpoint)

    native_bones = {bone for chain in chains.values() for bone in chain}
    native_hinges = tuple(hinge for _, hinge, _ in chains.values())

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
    centroidal_target = constrained_interval and (
        motion_target.root_position_world is None or motion_target.root_orientation_quat_world is None
    )
    if centroidal_target and (
        motion_target.root_position_world is not None or motion_target.root_orientation_quat_world is not None
    ):
        raise ValueError("ARTICULATED_INFEASIBLE: incomplete DynamicsMotionTarget Root pose")
    spatial_inputs = {
        "source Root": (pose.root_position, 3),
        "planned Root": (planned.root_position, 3),
        "pelvis location": (planned.pelvis_location, 3),
    }
    if not constrained_interval:
        predicted_root = planned.root_position
        spatial_inputs["predicted Root"] = (predicted_root, 3)
    elif not centroidal_target:
        predicted_root = motion_target.root_position_world
        spatial_inputs["predicted Root"] = (predicted_root, 3)
    else:
        predicted_root = None
    if constrained_interval:
        predicted_com = motion_target.predicted_com_position_world
        predicted_momentum = motion_target.predicted_angular_momentum_about_com_world
        spatial_inputs.update({
            "predicted CoM": (predicted_com, 3),
            "predicted CoM velocity": (motion_target.predicted_com_velocity_world, 3),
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
        # [INTRODUCED 2026-12-02T15:04:40+08:00]
        # TASK: 全身统一架构收敛 / 第二项收尾
        # FUNCTION: coordinate_articulated_planned_pose
        # PURPOSE: Validate positions only when supplied and retain independent direction inputs.
        # REASON: Absent position intent neither constrains the endpoint nor disables rotation or Pole intent.
        if target is not None:
            if target.world_xyz is not None or limb.startswith("foot"):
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
    # [UPDATED 2026-12-04T00:28:51+08:00]
    # TASK 7-3
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Derive the local Root reference increment from centroidal momentum decomposition when motion_target carries no rigid-body Root pose.
    # REASON: Keep the full finite coordinator as sole authority over final Root and limb configuration.
    source_root = np.asarray(pose.root_position, dtype=float)
    plan_root = np.asarray(planned.root_position, dtype=float)
    if centroidal_target:
        if planned_reference_pose is None:
            raise ValueError("ARTICULATED_INFEASIBLE: centroidal momentum target requires planned_reference_pose")
        v_com_average = tuple(
            (com_next - com_src) / dt
            for com_next, com_src in zip(predicted_com, pose.com_world)
        )
        h_average = tuple(
            0.5 * (h_src + h_next)
            for h_src, h_next in zip(
                source_endpoint_state.angular_momentum_about_com_world,
                predicted_momentum,
            )
        )
        reference_internal_velocity = compute_differential_velocity(
            planned_reference_pose, pose, dt,
        )
        resolved_root = resolve_root_velocity_for_centroidal_momentum(
            pose,
            source_inertia,
            reference_internal_velocity,
            v_com_average,
            h_average,
            mass_distribution=mass_distribution,
        )
        nu_resolved = resolved_root["generalized_velocity"]
        root_position_increment = np.asarray(nu_resolved[:3], dtype=float) * dt
        root_increment = np.asarray(nu_resolved[3:6], dtype=float) * dt
        ref = [*root_position_increment, *root_increment]
    else:
        q_motion = (Quaternion(validate_root_orientation_quat_world(motion_target.root_orientation_quat_world))
                    if constrained_interval else q_plan)
        if initializing:
            from src.motion.body_kinematics import relative_rotation_vector

            root_increment = q_source @ relative_rotation_vector(q_source, q_motion)
        else:
            root_increment = relative_angular_velocity(q_source, q_motion, dt, frame="world") * dt
        ref = [*(np.asarray(predicted_root) - source_root), *root_increment]
    basis_columns = list(np.eye(len(columns), 9, dtype=float).T)
    angles = {}
    variable_axes = {}
    axis_names = ("X", "Y", "Z")
    linear_pelvis = None
    reference_world = planned_reference_pose.bone_world_matrices if planned_reference_pose is not None else None
    for bone, parent in parents.items():
        if parent is None:
            continue
        local = Matrix(rest[bone]).inverted() @ Matrix(world[parent]).inverted() @ Matrix(world[bone])
        actual = tuple(local.to_euler("XYZ"))
        angles[bone] = actual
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
        indices = [axis_names.index(axis) for axis in allowed]
        selected = euler_to_tangent[:, indices]
        row = columns.index(("JOINT_ROTATION", bone, "X"))
        variable_axes[bone] = tuple(zip(indices, range(len(basis_columns), len(basis_columns) + len(indices))))
        for vector in selected.T:
            mapping = np.zeros(len(columns))
            mapping[row:row + 3] = vector
            basis_columns.append(mapping)
        # [INTRODUCED 2026-12-02T14:45:12+08:00]
        # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
        # FUNCTION: coordinate_articulated_planned_pose
        # PURPOSE: Use every anatomical coordinate and preserve authored joint references across execution modes.
        # REASON: Native chain limitations apply as candidate constraints rather than removing variables.
        authored = (getattr(planned, fields[bone]) if bone in fields
                    else planned.fk_joint_rotations_deg.get(bone))
        # [UPDATED 2026-12-03T00:27:13+08:00]
        # TASK: 全身统一架构收敛 / 5-2
        # FUNCTION: coordinate_articulated_planned_pose
        # PURPOSE: Express anatomical references as differences in the XYZ Euler chart.
        # REASON: Wrap each target coordinate before subtraction to preserve the anatomical interval.
        if authored is not None:
            if bone == "pelvis":
                ref.extend(normalize_angle_rad(math.radians(authored[i]) - actual[i]) for i in indices)
            else:
                ref.extend(normalize_angle_rad(math.radians(authored[i])) - actual[i] for i in indices)
        elif reference_world is not None:
            reference_local = (Matrix(rest[bone]).inverted() @ Matrix(reference_world[parent]).inverted()
                               @ Matrix(reference_world[bone]))
            if bone == "pelvis":
                target = reference_local.to_euler("XYZ", Euler(actual, "XYZ"))
                ref.extend(normalize_angle_rad(target[i] - actual[i]) for i in indices)
            else:
                target = reference_local.to_euler("XYZ")
                ref.extend(normalize_angle_rad(target[i]) - actual[i] for i in indices)
        elif constrained_interval and bone in native_bones:
            measured = source_body.velocity.joint_angular_velocities.get(bone)
            if measured is None or len(measured) != 3 or not all(math.isfinite(x) for x in measured):
                raise ValueError(f"ARTICULATED_INFEASIBLE: invalid measured local rate for {bone}")
            reference_rates, _, _, _ = np.linalg.lstsq(selected, measured, rcond=1e-10)
            ref.extend(reference_rates * dt)
        else:
            ref.extend(0.0 for _ in indices)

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
    if constrained_interval:
        ah = np.asarray(angular_columns, dtype=float).T
        delta_c = np.asarray(predicted_com) - np.asarray(pose.com_world)
        h_mid = (np.asarray(source_endpoint_state.angular_momentum_about_com_world)
                 + np.asarray(predicted_momentum)) * 0.5
    inertia_scale = source_inertia.inertia_tensor_body_com.trace() / 3.0
    if not math.isfinite(inertia_scale) or inertia_scale <= 0.0:
        raise ValueError("ARTICULATED_INFEASIBLE: invalid inertia scaling")
    active_contacts = {} if initializing else source_contacts.effective_contacts
    # [INTRODUCED 2026-12-02T13:37:11+08:00]
    # TASK: 全身统一架构收敛 / Bridge 多重生产路径与控制权收敛
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Check force correspondence separately from contact geometry.
    # REASON: Use measured anchors in kinematic intervals without force constraints.
    if constrained_interval or source_endpoint_state is not None:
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

    # [UPDATED 2026-12-03T00:12:08+08:00]
    # TASK: 全身统一架构收敛 / 5-1
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Use sampled fixed assembly and bone geometry for finite reconstruction.
    # REASON: Separate rig geometry from the previous measured pose.
    root_to_armature = Matrix(pose.root_to_armature_matrix)
    rest_matrices = {name: Matrix(matrix) for name, matrix in rest.items()}
    rest_absolute = {"root": rest_matrices["root"]}
    for bone, parent in parents.items():
        if parent is not None:
            rest_absolute[bone] = rest_absolute[parent] @ rest_matrices[bone]
    # [MODIFIED 2026-12-03T00:42:00+08:00] TASK：全身统一架构收敛 / 5-3
    # coordinate_articulated_planned_pose uses the fixed assembly rotation for foot references
    # so authored offsets do not accumulate candidate Root rotation.
    neutral_arm_rotation = root_to_armature.to_quaternion()
    source_rotations = {bone: Euler(value, "XYZ").to_quaternion() for bone, value in angles.items()}
    segments = tuple(mass_distribution.segments)
    local_centers = {
        segment.segment_id: segment.get_local_com(
            actual_length=pose.bone_rest_lengths[segment.bone_name],
        )
        for segment in segments
    }
    limits = {bone: joint_model.get_spec(bone) for bone in angles if bone != "pelvis"}
    # [INTRODUCED 2026-12-02T14:45:12+08:00]
    # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Use resolved world anchors and all authored spatial targets in the same finite residuals.
    # REASON: A kinematic palm contact can constrain the whole configuration with or without native IK.
    anchor_targets = {
        limb: (Vector(contact["target_world"]), Vector(contact["local_anchor"]))
        for limb, contact in (active_limb_targets or {}).items()
        if contact["contact_type"] != ContactType.FREE and contact["target_world"] is not None
        and contact["lifecycle"] in (ContactLifecycle.CANDIDATE, ContactLifecycle.ESTABLISHED)
    }
    for limb, target in targets.items():
        if target is not None and target.is_locked and limb not in anchor_targets:
            raise ValueError(f"ARTICULATED_LOCK_CONFLICT: {limb} requires resolved contact geometry")

    specs = []
    if constrained_interval:
        specs.extend((("com_displacement", 1e-6, 1.0), ("angular_momentum_integral", 1e-5, inertia_scale)))
    specs.extend((f"{hinge}_native_axis", 1e-7, 1.0) for hinge in native_hinges)
    for limb, target in targets.items():
        # [INTRODUCED 2026-12-02T15:04:40+08:00]
        # TASK: 全身统一架构收敛 / 第二项收尾
        # FUNCTION: coordinate_articulated_planned_pose
        # PURPOSE: Allocate a position residual only for an actual anchor or position intent.
        # REASON: A pose-only actuator request keeps its anatomical degrees of freedom.
        if limb in anchor_targets or (target is not None and target.world_xyz is not None):
            specs.append((f"{limb}_anchor" if limb in anchor_targets else f"{limb}_endpoint", 1e-5, 1.0))
        if target is not None and target.rotation_deg is not None and (limb.startswith("hand") or limb not in anchor_targets):
            specs.append((f"{limb}_rotation", 1e-5, 1.0))
        if target is not None and target.pole_hint_world_xyz is not None:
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
    # [UPDATED 2026-12-04T19:51:05+08:00] TASK: FIX-2-3
    # FUNCTION: coordinate_articulated_planned_pose.evaluate_candidate
    # PURPOSE: Separate compound ROM derivative probes from joint projection of finite trials.
    # REASON: Retain coupled search directions and enforce all ROM limits on actual candidates.
    def evaluate_candidate(values, *, initial=False, compound_probe=False, project_compound=False):
        rotation_vector = Vector(values[3:6])
        delta_rotation = (Quaternion(rotation_vector.normalized(), rotation_vector.length)
                          if rotation_vector.length else Quaternion())
        root_position = tuple(source_root + values[:3])
        if experiment is not None and not inside_box(root_position, experiment.root_box):
            return None
        orientation = (delta_rotation @ q_source).normalized()
        if orientation.dot(q_source) < 0.0:
            orientation.negate()
        pelvis_location = tuple(linear_pelvis + values[6:9])
        root_world = (
            Matrix.Translation(Vector(root_position))
            @ orientation.to_matrix().to_4x4()
        )
        arm_world = root_world @ root_to_armature
        matrices = {"root": arm_world @ rest_matrices["root"]}
        eulers = {}
        for bone, parent in parents.items():
            if parent is None:
                continue
            # [UPDATED 2026-12-03T00:27:13+08:00]
            # TASK: 全身统一架构收敛 / 5-2
            # FUNCTION: coordinate_articulated_planned_pose.evaluate_candidate
            # PURPOSE: Reconstruct finite joint rotations from admitted Euler increments.
            # REASON: Apply the increments in the same coordinates used by the ROM limits.
            axes = variable_axes[bone]
            euler = list(angles[bone])
            for axis, index in axes:
                euler[axis] = angles[bone][axis] + float(values[index])
            allowed = {axis for axis, _ in axes}
            spec = limits.get(bone)
            if spec is not None:
                for axis in range(3):
                    if axis not in allowed:
                        euler[axis] = 0.0
                # [INTRODUCED 2026-12-02T16:12:12+08:00]
                # TASK: 全身统一架构收敛 / 3-2
                # FUNCTION: coordinate_articulated_planned_pose.evaluate_candidate
                # PURPOSE: Intersect anatomical and measured native hinge limits before projecting a candidate.
                # REASON: Use one feasible X interval and retain ROM validation and tolerances.
                lower, upper = spec.min_rad[0], spec.max_rad[0]
                if bone in native_hinges and native_hinge_limits is not None and bone in native_hinge_limits:
                    native_lower, native_upper = native_hinge_limits[bone]
                    lower = max(lower, native_lower)
                    upper = min(upper, native_upper)
                if lower > upper:
                    return None

                if initial:
                    euler = list(spec.clamp_euler_rad(*euler)[0])
                    euler[0] = min(upper, max(lower, euler[0]))
                can_project = project_compound
                while True:
                    if (
                        not lower - ROM_CANDIDATE_TOLERANCE_RAD <= euler[0] <= upper + ROM_CANDIDATE_TOLERANCE_RAD
                        or any(
                            value < low - ROM_CANDIDATE_TOLERANCE_RAD or value > high + ROM_CANDIDATE_TOLERANCE_RAD
                            for value, low, high in zip(euler[1:], spec.min_rad[1:], spec.max_rad[1:])
                        )
                    ):
                        return None
                    violation = spec.validate_euler_rad(
                        *euler, tolerance_deg=math.degrees(ROM_CANDIDATE_TOLERANCE_RAD)
                    )
                    if violation is None:
                        break
                    if (
                        violation.axis_violations
                        or violation.disallowed_dof_violations
                        or violation.compound_violation_deg is None
                    ):
                        return None
                    if compound_probe:
                        break
                    if not can_project:
                        return None
                    euler = list(spec.clamp_euler_rad(*euler)[0])
                    if any(value != 0.0 for axis, value in enumerate(euler) if axis not in allowed):
                        return None
                    can_project = False
            eulers[bone] = tuple(euler)
            local_matrix = rest_matrices[bone]
            if bone == "pelvis":
                local_matrix = local_matrix @ Matrix.Translation(Vector(pelvis_location))
            matrices[bone] = (
                matrices[parent] @ local_matrix @ Euler(euler, "XYZ").to_matrix().to_4x4()
            )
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
            # [UPDATED 2026-12-04T17:01:44+08:00] TASK: 人体完整执行链通用一致性验证 / FIX-1 / BUG-01
            # FUNCTION: coordinate_articulated_planned_pose.evaluate_candidate
            # PURPOSE: Record the four kinematic endpoints from the existing world matrices.
            # REASON: Match measured snapshot identities while preserving the broader contact-site mapping.
            end_effectors={
                limb: tuple(matrices[LIMB_TO_BONE_NAME[limb]].translation)
                for limb in ("foot_L", "foot_R", "hand_L", "hand_R")
            },
            source="coordinated_candidate", contacts={},
            limb_constraint_influences=None, joint_control_modes=None,
        )
        # [INTRODUCED 2026-12-01T23:43:39+08:00]
        # TASK: 全身统一架构收敛 / 初始化与连续帧统一求解生命周期
        # FUNCTION: coordinate_articulated_planned_pose.evaluate_candidate
        # PURPOSE: Evaluate finite geometry in both solves and measure motion only across a real interval.
        # REASON: Avoid attaching fictitious derivatives or momentum errors to first-frame trial poses.
        velocity = inertia = None
        # [INTRODUCED 2026-12-02T14:51:56+08:00]
        # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
        # FUNCTION: coordinate_articulated_planned_pose.evaluate_candidate
        # PURPOSE: Retain authored ankle and wrist intent beside exact contact rows.
        # REASON: The existing preference search can improve the motion intent within the feasible contact domain.
        residual = []
        anchored_preference = []
        if not initializing:
            velocity = compute_differential_velocity(candidate, pose, dt)
            inertia = compute_whole_body_inertia_from_snapshots(
                candidate, velocity, inertia_model, source_pose=pose, source_inertia=source_inertia,
                source_momentum_matrix=source_momentum_matrix,
            )
            if constrained_interval:
                displacement_com = np.asarray(candidate.com_world) - np.asarray(pose.com_world)
                momentum = np.asarray(inertia.interval_angular_momentum_world)
                residual.extend((displacement_com - delta_c, (momentum - h_mid) * dt))
        # [INTRODUCED 2026-12-02T14:45:12+08:00]
        # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
        # FUNCTION: coordinate_articulated_planned_pose.evaluate_candidate
        # PURPOSE: Keep native hinge admissibility in the residual and evaluate every intended limb.
        # REASON: Use the same body transform for driven and directly executed end effectors.
        residual.extend((0.0, eulers[hinge][1], eulers[hinge][2]) for hinge in native_hinges)
        for limb, target in targets.items():
            if limb not in anchor_targets and target is None:
                continue
            endpoint = LIMB_TO_BONE_NAME[limb]
            hinge = parents[endpoint]
            upper = parents[hinge]
            is_hand = limb.startswith("hand")
            start, knee, ankle = (matrices[name].translation for name in (upper, hinge, endpoint))
            if limb in anchor_targets:
                anchor, offset = anchor_targets[limb]
                residual.append(tuple(matrices[endpoint] @ offset - anchor))
                # [INTRODUCED 2026-12-02T15:04:40+08:00]
                # TASK: 全身统一架构收敛 / 第二项收尾
                # FUNCTION: coordinate_articulated_planned_pose.evaluate_candidate
                # PURPOSE: Evaluate only declared position targets and keep direction residuals independent.
                # REASON: Match the residual rows without passing an absent target to Vector.
                if target is not None and target.world_xyz is not None:
                    anchored_preference.extend(Vector(target.world_xyz) - ankle)
            elif target is not None and target.world_xyz is not None:
                goal = Vector(target.world_xyz)
                if is_hand and target.position_space == "ROOT_LOCAL":
                    goal = Vector(root_position) + orientation @ (q_plan.conjugated() @ (goal - Vector(plan_root)))
                residual.append(tuple(ankle - goal))
            if target is not None and target.rotation_deg is not None:
                goal = Euler(tuple(math.radians(v) for v in target.rotation_deg), "XYZ").to_quaternion()
                if not is_hand:
                    # [MODIFIED 2026-12-03T00:42:00+08:00] TASK：全身统一架构收敛 / 5-3
                    # evaluate_candidate applies the world offset to the assembled neutral foot.
                    goal = goal @ neutral_arm_rotation @ rest_absolute[endpoint].to_quaternion()
                rotation_error = relative_angular_velocity(matrices[endpoint].to_quaternion(), goal, 1.0, frame="world")
                if not is_hand and limb in anchor_targets:
                    anchored_preference.extend(inertia_scale * rotation_error)
                else:
                    residual.append(tuple(rotation_error))
            if target is not None and target.pole_hint_world_xyz is not None:
                pole = Vector(target.pole_hint_world_xyz)
                if is_hand and target.position_space == "ROOT_LOCAL":
                    pole = Vector(root_position) + orientation @ (q_plan.conjugated() @ (pole - Vector(plan_root)))
                plane = (ankle - start).cross(pole - start)
                if plane.length <= 1e-8:
                    return None
                residual.append(((knee - start).dot(plane.normalized()),))
        residual = np.concatenate(residual)
        anchored_preference = np.asarray(anchored_preference, dtype=float)
        if not np.isfinite(residual).all() or not np.isfinite(anchored_preference).all():
            return None
        return residual, candidate, velocity, inertia, matrices, eulers, arm_world, anchored_preference

    # [INTRODUCED 2026-12-01T20:57:22+08:00] TASK 7D-4. coordinate_articulated_planned_pose.chart_coordinates
    # [UPDATED 2026-12-03T00:27:13+08:00]
    # TASK: 全身统一架构收敛 / 5-2
    # FUNCTION: coordinate_articulated_planned_pose.chart_coordinates
    # PURPOSE: Encode finite XYZ Euler coordinates as admitted coordinate increments.
    # REASON: Use the inverse of the finite candidate's coordinate addition.
    def chart_coordinates(values, bone, local_euler):
        for axis, index in variable_axes[bone]:
            values[index] = float(local_euler[axis]) - angles[bone][axis]

    # [INTRODUCED 2026-12-01T20:57:22+08:00] TASK 7D-4. coordinate_articulated_planned_pose.analytic_seed
    # Seed knee flexion with finite two-bone lengths, including at the straight-leg singularity.
    def analytic_seed(values, evaluated):
        trial = values.copy()
        matrices, eulers, arm_world = evaluated[4:7]
        for limb in ("foot_L", "foot_R"):
            target = targets[limb]
            upper, hinge, foot = chains[limb]
            hip, knee, ankle = (matrices[name].translation for name in (upper, hinge, foot))
            foot_rotation = matrices[foot].to_quaternion()
            if reference_only or limb not in anchor_targets:
                # [MODIFIED 2026-12-03T00:42:00+08:00] TASK：全身统一架构收敛 / 5-3
                # analytic_seed uses the same assembled world foot reference as evaluate_candidate.
                foot_rotation = (
                    Euler(
                        tuple(math.radians(v) for v in target.rotation_deg),
                        "XYZ",
                    ).to_quaternion()
                    @ neutral_arm_rotation
                    @ rest_absolute[foot].to_quaternion()
                )
            if limb in anchor_targets:
                anchor, offset = anchor_targets[limb]
                goal = anchor - foot_rotation @ offset
            else:
                goal = Vector(target.world_xyz)
            axis = goal - hip
            distance = axis.length
            # [UPDATED 2026-12-03T00:12:08+08:00]
            # TASK: 全身统一架构收敛 / 5-1
            # FUNCTION: coordinate_articulated_planned_pose.analytic_seed
            # PURPOSE: Read both link lengths from the sampled rest bones.
            # REASON: Use the same static lengths as the segment geometry.
            l1 = pose.bone_rest_lengths[upper]
            l2 = pose.bone_rest_lengths[hinge]
            # [INTRODUCED 2026-12-02T16:24:41+08:00]
            # TASK: 全身统一架构收敛 / 3-3
            # FUNCTION: coordinate_articulated_planned_pose.analytic_seed
            # PURPOSE: Use shared hinge reach for the existing geometric initializer.
            # REASON: An infeasible radial interval discards this seed and leaves the full candidate search in control.
            native_x_limits = native_hinge_limits.get(hinge) if native_hinge_limits is not None else None
            try:
                min_reach, max_reach = compute_two_bone_reach_bounds(l1, l2, limits[hinge], native_x_limits)
            except ValueError:
                continue
            if distance <= 1e-6 or distance < min_reach - 1e-7 or distance > max_reach + 1e-7:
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
                local_euler = rotation.to_euler("XYZ")
                chart_coordinates(trial, bone, local_euler)
        return trial

    # [INTRODUCED 2026-12-01T20:57:22+08:00] TASK 7D-4. coordinate_articulated_planned_pose
    # Search the shared finite pose domain; only a verified iterate is dispatched.
    # [INTRODUCED 2026-12-01T20:57:22+08:00] TASK 7D-4. coordinate_articulated_planned_pose.residual_norms
    # Keep convergence in the same original-unit block norms as final verification.
    def residual_norms(values):
        return np.asarray([np.linalg.norm(values[a:b]) for a, b in zip(boundaries, boundaries[1:])])

    u = reference.copy()
    if experiment is not None:
        u = clip_root_seed(u, source_root, experiment.root_box)
    initial = evaluate_candidate(u, initial=True)
    if initial is None:
        raise ValueError("ARTICULATED_INFEASIBLE: authored finite initializer has no valid geometry")
    for bone, local in initial[5].items():
        chart_coordinates(u, bone, local)
    evaluated = evaluate_candidate(u)
    seed = analytic_seed(u, initial)
    if experiment is not None:
        seed = clip_root_seed(seed, source_root, experiment.root_box)
    seeded = evaluate_candidate(seed)
    if seeded is not None:
        if evaluated is None:
            u, evaluated = seed, seeded
        elif experiment is not None:
            if finite_metrics(locals(), seeded)[1] < finite_metrics(locals(), evaluated)[1]:
                u, evaluated = seed, seeded
        elif np.linalg.norm(seeded[0] / scales) < np.linalg.norm(evaluated[0] / scales):
            u, evaluated = seed, seeded
    if evaluated is None:
        raise ValueError("ARTICULATED_INFEASIBLE: finite initializer outside ROM after projection")

    rank = 0
    iterations = 0
    termination = "iteration_budget"
    authored_head = (
        q_plan
        @ root_to_armature.to_quaternion()
        @ rest_matrices["root"].to_quaternion()
    )
    for bone in ("pelvis", "spine", "neck", "head"):
        local = Euler(tuple(math.radians(value) for value in getattr(planned, fields[bone])), "XYZ")
        authored_head = authored_head @ rest_matrices[bone].to_quaternion() @ local.to_quaternion()
    authored_head.normalize()
    # [INTRODUCED 2026-12-02T14:51:56+08:00]
    # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
    # FUNCTION: coordinate_articulated_planned_pose
    # PURPOSE: Include contact-limb intent in the existing soft preference and line search.
    # REASON: Exact contact and dynamic residuals keep their priority and convergence standards.
    experimental_status = []
    # [INTRODUCED 2026-12-10T16:55:46+08:00]
    # TASK: FB-F10-1
    # FUNCTION: coordinate_articulated_planned_pose candidate feedback
    # PURPOSE: Associate the delivered direction and finite trials with their original search iteration.
    # REASON: A diagnostic candidate, a finite trial and an accepted search pose have different lifecycles.
    experimental_candidate_steps = []
    # [INTRODUCED 2026-12-10T17:25:39+08:00] TASK FB-F13/14-2
    # FUNCTION: coordinate_articulated_planned_pose VB frame scope
    # PURPOSE: Prepare one elastic update using only the existing actual frame interval.
    # REASON: Initialization, reference reconstruction and rejected trials cannot advance VB history.
    vb_enabled = (experiment is not None and experiment.vb_reference_capacity is not None
                  and experiment.vb_epsilon > 0.0 and not initializing and not reference_only)
    vb_state = None
    if not initializing and not reference_only and (vb_enabled or vb_previous is not None):
        from src.motion.bidirectional_elastic_buffer import vb_begin, vb_finish

        vb_state = (
            vb_begin(vb_previous, experiment.vb_reference_capacity, experiment.vb_epsilon)
            if vb_enabled else vb_previous
        )
    emd = None
    emd_suggestions = []
    retained_trials = []
    retained_search_error = None
    for iteration in range(64):
        finite_directions = []
        f = evaluated[0]
        feasible = bool(np.all(residual_norms(f) <= tolerances))
        anchored_error = evaluated[7]
        if experiment is not None:
            feasible, error, _ = finite_metrics(locals(), evaluated)
            # [UPDATED 2026-12-07T23:01:17+08:00] TASK third-joint B-4/B-6
            # FUNCTION: coordinate_articulated_planned_pose
            # SOURCE: FIX1 reference stages and their alpha / alpha-squared search.
            # PURPOSE: Pass distinct orders through the existing finite evaluator.
            # REASON: The actual joint search may supply just a checked first order step.
            # [INTRODUCED 2026-12-10T17:14:08+08:00]
            # FUNCTION: coordinate_articulated_planned_pose EMD candidate feedback
            # PURPOSE: Link local suggestions to this iteration's search and finite evaluation evidence.
            # REASON: FB-F14-1 preserves adoption and physical execution as unknown here.
            emd_feedback = {
                "suggestions": emd_suggestions,
                "included_in_joint_request": False,
                "actual_contribution": None,
                "actual_execution_result": None,
            }
            vb_feedback = {
                "reverse_absorption": "UNCALIBRATED_NO_ABSORPTION",
                "status": "NO_CHECKED_SOURCE_DIRECTION",
                "reverse_delivered": (),
                "included_in_joint_request": False,
                "accepted_search_candidate": None,
                "actual_contribution": None,
                "actual_execution_result": None,
            } if vb_enabled else None
            try:
                step, second, rank, status, emd, directional = search_direction(
                    locals(), feasible, emd, emd_feedback=emd_feedback,
                    vb_state=vb_state if vb_enabled else None, vb_feedback=vb_feedback,
                )
            except Exception as failure:
                failure.candidate_search_feedback = {
                    "termination_reason": "linear_search_exception",
                    "eligible_for_execution": False,
                    "iteration": iteration,
                    "steps": tuple(experimental_candidate_steps),
                    "accepted_search_coordinates": tuple(float(value) for value in u),
                }
                if emd_suggestions:
                    failure.candidate_search_feedback["emd_feedback"] = emd_feedback
                if vb_feedback is not None:
                    failure.candidate_search_feedback["vb_feedback"] = vb_feedback
                raise
            experimental_status.append((status, directional))
            # [INTRODUCED 2026-12-10T17:08:33+08:00]
            # FUNCTION: coordinate_articulated_planned_pose candidate search feedback
            # PURPOSE: Record the current search phase and its original finite baseline.
            # REASON: FB-F11-1 distinguishes recovery acceptance from feasible refinement.
            candidate_step = {
                "iteration": iteration,
                "search_phase": "feasible_refinement" if feasible else "recovery",
                "baseline_hard_constraints_satisfied": bool(feasible),
                "baseline_finite_error": float(error),
                "linearization_status": status,
                "directional": directional,
                "selected_first_order_direction": tuple(float(value) for value in step) if step is not None else None,
                "selected_second_order_direction": (
                    tuple(float(value) for value in second) if second is not None else None
                ),
                "finite_trials": [],
            }
            if emd_suggestions:
                candidate_step["emd_feedback"] = emd_feedback
            response_feedback = None
            if vb_feedback is not None:
                candidate_step["vb_feedback"] = vb_feedback
                response_feedback = vb_feedback.get("response_linear_feedback")
            experimental_candidate_steps.append(candidate_step)
            # [UPDATED 2026-12-10T17:03:06+08:00]
            # TASK: FB-F10-2
            # FUNCTION: coordinate_articulated_planned_pose finite candidate selection
            # PURPOSE: Keep the preferred direction first and admit ranked alternatives from the first solve only.
            # REASON: A different linearization, a zero vector or a duplicate must not spend a finite trial.
            # [UPDATED 2026-12-10T17:35:36+08:00] TASK FB-F13/14-3
            # FUNCTION: coordinate_articulated_planned_pose request-scoped candidate selection
            # PURPOSE: Keep both first-order requests eligible under the shared FB-F10 line search.
            # REASON: A rejected VB response must leave the original preferred direction and alternatives available.
            first_feedback = (directional or {}).get("first") or {}
            requests = {"original": first_feedback}
            if response_feedback is not None:
                requests = {"vb_response": response_feedback, **requests}
                if response_feedback["joint_constraints_checked"] and np.any(response_feedback["direction"]):
                    preferred_id = response_feedback["selected_candidate_id"] or "preferred"
                    finite_directions.append((
                        "vb_response", preferred_id, np.asarray(response_feedback["direction"], dtype=float), None,
                    ))
            preferred_id = first_feedback.get("selected_candidate_id") or "preferred"
            if step is not None and (np.any(step) or (second is not None and np.any(second))):
                finite_directions.append(("original", preferred_id, step, second))
            skipped_by_request = {}
            for request_id, request_feedback in requests.items():
                skipped = skipped_by_request[request_id] = {}
                for candidate_id, direction in request_feedback.get("alternative_directions", ()):
                    alternative = np.asarray(direction, dtype=float)
                    if not np.any(alternative):
                        skipped[candidate_id] = "zero_direction"
                    elif any(
                        request_id == owner and np.array_equal(alternative, prior)
                        for owner, _, prior, _ in finite_directions
                    ):
                        skipped[candidate_id] = "duplicate_direction"
                    else:
                        finite_directions.append((request_id, candidate_id, alternative, None))
            candidate_step["finite_candidate_order"] = tuple(key for _, key, _, _ in finite_directions)
            candidate_step["finite_candidate_requests"] = tuple(
                (request_id, key) for request_id, key, _, _ in finite_directions
            )
            candidate_step["skipped_candidates"] = skipped_by_request["original"]
            if response_feedback is not None:
                vb_feedback["skipped_candidates"] = skipped_by_request["vb_response"]
            if not finite_directions:
                termination = status if step is None or status == "finite_constraints_satisfied" else "no_improving_feasible_step"
                break
            if feasible:
                distance = soft_distance(locals(), u, evaluated, emd)
                candidate_step["baseline_soft_distance"] = float(distance)
                if any(owner == "vb_response" for owner, _, _, _ in finite_directions):
                    vb_distance = soft_distance(locals(), u, evaluated, vb_feedback["reverse_delivered"])
                    vb_feedback["baseline_soft_distance"] = float(vb_distance)
        else:
            if feasible and not anchored_error.size and np.linalg.norm(weights * (reference - u)) <= 1e-9:
                termination = "finite_constraints_satisfied"
                break
            jacobian = np.zeros((len(f), len(u)))
            directions = np.zeros(len(u), dtype=int)
            # [UPDATED 2026-12-04T19:46:25+08:00] TASK: FIX-2-2
            # FUNCTION: coordinate_articulated_planned_pose
            # PURPOSE: Limit infeasible search directions to hard-constraint recovery.
            # REASON: Soft motion intent may guide optimization only after all hard constraints are satisfied.
            if feasible:
                head_jacobian = np.zeros((3, len(u)))
                anchored_jacobian = np.zeros((len(anchored_error), len(u)))
                current_head = evaluated[4]["head"].to_quaternion()
                head_error = np.asarray(tuple(relative_angular_velocity(
                    current_head, authored_head, 1.0, frame="world",
                )))
            for index in range(len(u)):
                shift = np.zeros(len(u))
                shift[index] = 1e-4
                # [UPDATED 2026-12-04T19:51:05+08:00] TASK: FIX-2-3
                # FUNCTION: coordinate_articulated_planned_pose
                # PURPOSE: Sample derivatives across compound ROM boundaries.
                # REASON: Keep coupled directions available without treating probe poses as finite trials.
                minus = evaluate_candidate(u - shift, compound_probe=True)
                plus = evaluate_candidate(u + shift, compound_probe=True)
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
                if feasible and (plus is not None or minus is not None):
                    # [UPDATED 2026-12-03T14:06:18+08:00] TASK: 全身统一架构收敛 / 5-4
                    # coordinate_articulated_planned_pose differences the head error itself
                    # with the sign required by the existing reference step.
                    spacing = (
                        2e-4 if minus is not None and plus is not None
                        else 1e-4
                    )

                    prior_head_error = (
                        np.asarray(tuple(relative_angular_velocity(
                            minus[4]["head"].to_quaternion(),
                            authored_head,
                            1.0,
                            frame="world",
                        )))
                        if minus is not None
                        else head_error
                    )

                    after_head_error = (
                        np.asarray(tuple(relative_angular_velocity(
                            plus[4]["head"].to_quaternion(),
                            authored_head,
                            1.0,
                            frame="world",
                        )))
                        if plus is not None
                        else head_error
                    )

                    head_jacobian[:, index] = (
                        prior_head_error - after_head_error
                    ) / spacing

                    prior = minus[7] if minus is not None else anchored_error
                    after = plus[7] if plus is not None else anchored_error
                    anchored_jacobian[:, index] = (prior - after) / spacing
            # [UPDATED 2026-12-03T14:06:18+08:00] TASK: 全身统一架构收敛 / 5-4
            # coordinate_articulated_planned_pose maps the candidate CoM derivatives
            # into the current finite coordinates for the available solve directions.
            if constrained_interval:
                _, _, _, candidate_com_columns = compute_body_geometric_jacobians(
                    evaluated[1], mass_distribution,
                )

                candidate_basis = basis.copy()

                phi = np.asarray(u[3:6], dtype=float)
                phi_x, phi_y, phi_z = phi
                skew_phi = np.asarray((
                    (0.0, -phi_z, phi_y),
                    (phi_z, 0.0, -phi_x),
                    (-phi_y, phi_x, 0.0),
                ), dtype=float)

                theta_sq = float(phi @ phi)

                if theta_sq < 1e-8:
                    coefficient_a = (
                        0.5 - theta_sq / 24.0
                        + theta_sq * theta_sq / 720.0
                    )
                    coefficient_b = (
                        1.0 / 6.0 - theta_sq / 120.0
                        + theta_sq * theta_sq / 5040.0
                    )
                else:
                    theta = math.sqrt(theta_sq)
                    coefficient_a = (
                        (1.0 - math.cos(theta)) / theta_sq
                    )
                    coefficient_b = (
                        (theta - math.sin(theta))
                        / (theta_sq * theta)
                    )

                candidate_basis[3:6, 3:6] = (
                    np.eye(3, dtype=float)
                    + coefficient_a * skew_phi
                    + coefficient_b * (skew_phi @ skew_phi)
                )

                for bone, axes in variable_axes.items():
                    local = evaluated[5][bone]

                    rx_t = Matrix.Rotation(
                        local[0], 3, "X",
                    ).transposed()
                    ry_t = Matrix.Rotation(
                        local[1], 3, "Y",
                    ).transposed()

                    euler_to_tangent = np.asarray((
                        (1.0, 0.0, 0.0),
                        tuple(rx_t @ Vector((0.0, 1.0, 0.0))),
                        tuple(rx_t @ ry_t @ Vector((0.0, 0.0, 1.0))),
                    ), dtype=float).T

                    row = columns.index(("JOINT_ROTATION", bone, "X"))

                    for axis, index in axes:
                        candidate_basis[row:row + 3, index] = (
                            euler_to_tangent[:, axis]
                        )

                candidate_com_jacobian = (
                    np.asarray(candidate_com_columns, dtype=float).T
                    @ candidate_basis
                )

                available = directions != 2

                jacobian[:3, available] = (
                    candidate_com_jacobian[:, available]
                )
            free = directions != 2
            step = np.zeros_like(u)
            for _ in range(len(u)):
                if not np.any(free):
                    break
                matrix = jacobian[:, free] / scales[:, None]
                if feasible:
                    d_ref = reference[free] - u[free]
                    # Consider the world head intent in the same angular scale as the joint reference.
                    # Equality correction still has priority over this soft reference.
                    preference_map = np.vstack((
                        np.diag(weights[free]), inertia_scale * head_jacobian[:, free], anchored_jacobian[:, free],
                    ))
                    preference = np.concatenate((weights[free] * d_ref, inertia_scale * head_error, anchored_error))
                    reference_step, _, _, _ = np.linalg.lstsq(preference_map, preference, rcond=1e-10)
                    correction, _, rank, _ = np.linalg.lstsq(
                        matrix / weights[free], -f / scales - matrix @ reference_step, rcond=1e-10,
                    )
                    step[free] = reference_step + correction / weights[free]
                else:
                    correction, _, rank, _ = np.linalg.lstsq(
                        matrix / weights[free], -f / scales, rcond=1e-10,
                    )
                    step[free] = correction / weights[free]
                outward = free & (directions != 0) & (directions * step < 0)
                if not np.any(outward):
                    break
                step[outward] = 0.0
                free[outward] = False
            error = np.linalg.norm(f/scales)
            if feasible:
                distance = np.linalg.norm(np.concatenate((weights*(u-reference), inertia_scale * head_error, anchored_error)))
        if experiment is None:
            finite_directions.append(("original", "preferred", step, None))
        # [UPDATED 2026-12-10T17:03:06+08:00]
        # TASK: FB-F10-2
        # FUNCTION: coordinate_articulated_planned_pose shared finite trial budget
        # PURPOSE: Try the preferred direction and ranked alternatives at each existing halving level.
        # REASON: Every candidate trial uses one slot of the same budget and undergoes the original evaluation.
        # [INTRODUCED 2026-12-10T20:53:54+08:00] TASK FB-F16-2
        # FUNCTION: coordinate_articulated_planned_pose finite candidate retention
        # PURPOSE: Use the remaining trials against the same baseline to retain eligible alternatives.
        # REASON: Preparing alternatives must not displace the accepted search iterate or reset its budget.
        trial_origin = u
        accepted_trial = False
        try:
            for trial_index in range(16):
                halving, direction_index = divmod(trial_index, len(finite_directions))
                request_id, candidate_id, trial_step, trial_second = finite_directions[direction_index]
                alpha = 0.5 ** halving
                trial = trial_origin + trial_step * alpha
                if trial_second is not None:
                    trial += trial_second * (alpha * alpha)
                # [UPDATED 2026-12-10T16:55:46+08:00]
                # TASK: FB-F10-1
                # FUNCTION: coordinate_articulated_planned_pose finite trial feedback
                # PURPOSE: Preserve raw coordinates and outcomes from the existing finite evaluator.
                # REASON: Rejected trials must remain distinguishable from the accepted search configuration.
                trial_feedback = None
                if experiment is not None:
                    trial_feedback = {
                        "candidate_id": candidate_id,
                        "request_id": request_id,
                        "trial_index": trial_index,
                        "halving": halving,
                        "alpha": alpha,
                        "requested_coordinates": tuple(float(value) for value in trial),
                        "evaluation_stage": "finite_trial",
                        "accepted_as_search_configuration": None,
                        "hard_constraints_satisfied": None,
                        "eligible_for_execution": False,
                    }
                    if emd_suggestions:
                        trial_feedback["emd_in_soft_evaluation"] = False
                    if vb_feedback is not None:
                        trial_feedback["vb_emd_in_soft_evaluation"] = False
                    candidate_step["finite_trials"].append(trial_feedback)
                # [UPDATED 2026-12-04T19:51:05+08:00] TASK: FIX-2-3
                # FUNCTION: coordinate_articulated_planned_pose
                # PURPOSE: Project compound joints together and strictly evaluate the encoded finite trial.
                # REASON: Residuals, soft distance and accepted coordinates must describe the same legal pose.
                candidate = evaluate_candidate(trial, project_compound=True)
                if candidate is None:
                    if trial_feedback is not None:
                        trial_feedback.update(
                            accepted_as_search_configuration=False,
                            rejection_reason="finite_configuration_invalid",
                            evaluation="compound_projection",
                        )
                    continue
                projected = False
                for bone, local_euler in candidate[5].items():
                    if any(
                        local_euler[axis] != angles[bone][axis] + float(trial[index])
                        for axis, index in variable_axes[bone]
                    ):
                        chart_coordinates(trial, bone, local_euler)
                        projected = True
                if projected:
                    candidate = evaluate_candidate(trial)
                    if candidate is None:
                        if trial_feedback is not None:
                            trial_feedback.update(
                                accepted_as_search_configuration=False,
                                rejection_reason="finite_configuration_invalid",
                                evaluation="projected_coordinates",
                                evaluated_coordinates=tuple(float(value) for value in trial),
                            )
                        continue
                if experiment is not None:
                    trial_feasible, trial_error, trial_speed_margins = finite_metrics(locals(), candidate)
                    if feasible and trial_feasible:
                        if emd_suggestions:
                            trial_feedback["emd_in_soft_evaluation"] = bool(emd) and request_id == "original"
                        if vb_feedback is not None:
                            trial_feedback["vb_emd_in_soft_evaluation"] = request_id == "vb_response"
                        trial_emd = vb_feedback["reverse_delivered"] if request_id == "vb_response" else emd
                        trial_distance = soft_distance(locals(), trial, candidate, trial_emd)
                    trial_feedback.update(
                        evaluated_coordinates=tuple(float(value) for value in trial),
                        residuals=tuple(float(value) for value in candidate[0]),
                        hard_constraints_satisfied=bool(trial_feasible),
                        finite_error=float(trial_error),
                        speed_margins=trial_speed_margins,
                        soft_distance=float(trial_distance) if feasible and trial_feasible else None,
                    )
                else:
                    trial_feasible = np.all(residual_norms(candidate[0]) <= tolerances)
                    if feasible and trial_feasible:
                        trial_head = candidate[4]["head"].to_quaternion()
                        trial_head_error = relative_angular_velocity(trial_head, authored_head, 1.0, frame="world")
                        trial_distance = np.linalg.norm(np.concatenate((
                            weights*(trial-reference), inertia_scale * np.asarray(tuple(trial_head_error)), candidate[7],
                        )))
                # [UPDATED 2026-12-04T19:41:03+08:00] TASK: FIX-2-1
                # FUNCTION: coordinate_articulated_planned_pose
                # PURPOSE: Accept line-search trials according to hard-constraint feasibility.
                # REASON: Moving from infeasible to feasible takes priority over reducing
                # the scaled residual or improving the soft-reference distance.
                if ((not feasible and trial_feasible)
                        or (not feasible and not trial_feasible
                            and (trial_error if experiment is not None else np.linalg.norm(candidate[0]/scales)) < error)
                        or (feasible and trial_feasible
                            and trial_distance < (vb_distance if request_id == "vb_response" else distance))):
                    if accepted_trial:
                        if trial_feasible:
                            retained_trials.append((trial, candidate, trial_feedback))
                            if trial_feedback is not None:
                                trial_feedback["retained_for_execution_reselection"] = True
                        continue
                    u, evaluated = trial, candidate
                    accepted_trial = True
                    retained_trials = []
                    retained_search_error = None
                    if trial_feedback is not None:
                        # [INTRODUCED 2026-12-10T17:08:33+08:00]
                        # FUNCTION: coordinate_articulated_planned_pose finite acceptance feedback
                        # PURPOSE: Report which existing acceptance branch was taken.
                        # REASON: FB-F11-1 keeps an improving internal recovery pose distinct from a feasible pose.
                        trial_feedback.update(
                            accepted_as_search_configuration=True,
                            acceptance_reason=(
                                "soft_distance_reduced" if feasible
                                else "finite_feasibility_restored" if trial_feasible
                                else "finite_recovery_error_reduced"
                            ),
                        )
                        candidate_step["accepted_candidate_id"] = candidate_id
                        candidate_step["accepted_candidate_request_id"] = request_id
                        if request_id == "vb_response":
                            vb_feedback["accepted_search_candidate"] = (candidate_id, trial_index)
                            # [INTRODUCED 2026-12-10T17:35:36+08:00] TASK FB-F13/14-3
                            # FUNCTION: coordinate_articulated_planned_pose capacity adoption feedback
                            # PURPOSE: Associate acceptance with the proposal without assigning a load.
                            # REASON: Candidate acceptance cannot isolate the amount adopted by any joint.
                            for row in vb_feedback["joints"].values():
                                adoption = row.get("adoption_evidence")
                                if adoption is not None and adoption["included_in_joint_request"]:
                                    adoption["status"] = "UNKNOWN"
                                    adoption["accepted_search_candidate"] = (request_id, candidate_id, trial_index)
                    if execution_candidates is None or not trial_feasible:
                        break
                    continue
                if trial_feedback is not None:
                    trial_feedback.update(
                        accepted_as_search_configuration=False,
                        rejection_reason=(
                            "finite_hard_constraints_unsatisfied" if feasible and not trial_feasible
                            else "improvement_not_met"
                        ),
                    )
            if not accepted_trial:
                termination = "finite_candidate_rejected" if experiment is not None else (
                    "finite_constraints_satisfied" if feasible else "no_improving_feasible_step"
                )
                break
        except Exception as failure:
            if not accepted_trial:
                if experiment is not None:
                    failure.candidate_search_feedback = {
                        "termination_reason": "finite_search_exception",
                        "eligible_for_execution": False,
                        "iteration": iteration,
                        "steps": tuple(experimental_candidate_steps),
                        "accepted_search_coordinates": tuple(float(value) for value in u),
                        "accepted_search_pose": evaluated[1],
                    }
                raise
            retained_search_error = failure
        iterations = iteration + 1
        if experiment is not None and feasible:
            termination = "finite_constraints_satisfied"
            break
    # [INTRODUCED 2026-12-10T20:53:54+08:00] TASK FB-F16-2
    # FUNCTION: coordinate_articulated_planned_pose executable candidate output
    # PURPOSE: Apply the original final validation and native command construction to each retained trial.
    # REASON: Both the preferred and alternate outputs require identical mathematical and geometric admission.
    for index, (u, evaluated, retained_feedback) in enumerate(((u, evaluated, None), *retained_trials)):
        alternative = index != 0
        raw_residual, candidate_pose, candidate_velocity, candidate_inertia, candidate_world, eulers, _ = evaluated[:7]
        residuals = {}
        start = 0
        failures = {}
        for name, tolerance, _ in specs:
            stop = start + (1 if name.endswith("_pole_plane") else 3)
            residuals[name] = float(np.linalg.norm(raw_residual[start:stop]))
            if residuals[name] > tolerance:
                failures[name] = residuals[name]
            start = stop
        if experiment is not None:
            feasible, final_finite_error, candidate_speed_margins = finite_metrics(locals(), evaluated)
            # [UPDATED 2026-12-10T16:55:46+08:00]
            # TASK: FB-F10-1
            # FUNCTION: coordinate_articulated_planned_pose search termination feedback
            # PURPOSE: Return or attach the search evidence without relabeling an action failure.
            # REASON: Bridge propagates the original exception, including evidence already produced by this owner.
            # [INTRODUCED 2026-12-10T17:08:33+08:00]
            # FUNCTION: coordinate_articulated_planned_pose final candidate feedback
            # PURPOSE: Separate finite search evidence from the final ROM check and execution eligibility.
            # REASON: FB-F11-1 reserves handoff eligibility for the coordinator's completed output.
            candidate_search_feedback = {
                "termination_reason": termination,
                "configuration_stage": "accepted_search_configuration",
                "final_rom_valid": None,
                "eligible_for_execution": False,
                "iterations": iterations,
                "steps": tuple(experimental_candidate_steps),
                "accepted_search_coordinates": tuple(float(value) for value in u),
                "accepted_search_pose": candidate_pose,
                "hard_constraints_satisfied": bool(feasible),
                "finite_residual_violations": failures,
            }
            if emd_suggestions:
                candidate_search_feedback["final_finite_error"] = float(final_finite_error)
                candidate_search_feedback["final_finite_residuals"] = residuals
                candidate_search_feedback["final_finite_speed_margins"] = candidate_speed_margins
            if not feasible:
                if alternative:
                    continue
                exceeded_speed = {
                    key: (occupied, capacity, capacity - occupied)
                    for key, (occupied, capacity) in candidate_speed_margins.items() if occupied > capacity
                }
                candidate_search_feedback["finite_speed_violations"] = exceeded_speed
                failure = ValueError(
                    f"ARTICULATED_SEARCH_STOPPED: {termination}; iterations={iterations}; "
                    f"finite residual violations={failures!r}; finite speed violations={exceeded_speed!r}; "
                    f"linearization statuses={[status for status, _ in experimental_status]!r}"
                )
                failure.candidate_search_feedback = candidate_search_feedback
                raise failure
        elif failures:
            if alternative:
                continue
            raise ValueError(f"ARTICULATED_INFEASIBLE: {termination}; iterations={iterations}; finite residuals={residuals!r}")
        if experiment is None:
            termination = "finite_constraints_satisfied"
        validation = joint_model.validate_rotations(
            {bone: values for bone, values in eulers.items() if bone != "pelvis"},
            in_degrees=False,
            tolerance_deg=math.degrees(ROM_CANDIDATE_TOLERANCE_RAD),
        )
        if not validation.is_valid:
            if alternative:
                continue
            failure = ValueError(f"ARTICULATED_INFEASIBLE: candidate ROM violations {validation.violations!r}")
            if experiment is not None:
                candidate_search_feedback["final_rom_valid"] = False
                candidate_search_feedback["final_rom_violations"] = validation.violations
                failure.candidate_search_feedback = candidate_search_feedback
            raise failure
        root_position, orientation = candidate_pose.root_position, candidate_pose.root_orientation_quat
        pelvis_location = tuple(linear_pelvis + u[6:9])
        candidate_degrees = {bone: tuple(math.degrees(value) for value in local) for bone, local in eulers.items()}
        # [INTRODUCED 2026-12-02T14:45:12+08:00]
        # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
        # FUNCTION: coordinate_articulated_planned_pose
        # PURPOSE: Derive direct joint commands and native chain commands from the same final snapshot.
        # REASON: Shoulder and all other independently writable joints use the existing FK command map.
        fk = {bone: values for bone, values in candidate_degrees.items()
              if bone not in fields and bone not in native_bones}
        remapped = {}
        controller_targets = {}
        commands_valid = True
        for limb, (upper, hinge, endpoint) in chains.items():
            target = targets[limb]
            start = candidate_world[upper].translation
            joint = candidate_world[hinge].translation
            candidate_endpoint = candidate_world[endpoint].translation
            if limb.startswith("hand"):
                axis = candidate_endpoint - start
                if not all(math.isfinite(value) for value in (*start, *joint, *candidate_endpoint)) or axis.length <= 1e-6:
                    if alternative:
                        commands_valid = False
                        break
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
                        if alternative:
                            commands_valid = False
                            break
                        raise ValueError(f"ARTICULATED_INFEASIBLE: degenerate finite {limb} Pole plane")
                    pole = joint + bend
                pole = tuple(pole)
                rotation = tuple(math.degrees(value) for value in candidate_world[endpoint].to_euler("XYZ"))
                if not all(math.isfinite(value) for value in (*pole, *rotation)):
                    if alternative:
                        commands_valid = False
                        break
                    raise ValueError(f"ARTICULATED_INFEASIBLE: non-finite {limb} execution target")
                command = target if target is not None else PlannedHandTarget(tuple(candidate_endpoint))
                target = replace(command, world_xyz=tuple(candidate_endpoint), rotation_deg=rotation,
                                 pole_hint_world_xyz=pole, position_space="WORLD", enabled=True, weight=1.0)
            else:
                axis = candidate_endpoint - start
                if axis.length <= 1e-6:
                    if alternative:
                        commands_valid = False
                        break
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
                        if alternative:
                            commands_valid = False
                            break
                        raise ValueError(f"ARTICULATED_INFEASIBLE: {limb} Pole selects opposite flexion")
                pole = tuple(pole)
                # [MODIFIED 2026-12-03T00:42:00+08:00] TASK：全身统一架构收敛 / 5-3
                # coordinate_articulated_planned_pose sends the candidate foot orientation to native world-space IK.
                rotation = tuple(math.degrees(value) for value in candidate_world[endpoint].to_euler("XYZ"))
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

        if not commands_valid:
            continue

        effective = replace(
            planned, root_position=root_position, root_orientation_quat_world=orientation,
            pelvis_location=pelvis_location, fk_joint_rotations_deg=fk,
            **{field: candidate_degrees[bone] for bone, field in fields.items()}, **remapped,
        )
        # [UPDATED 2026-12-03T14:06:18+08:00] TASK: 全身统一架构收敛 / 5-4
        # coordinate_articulated_planned_pose preserves the source linear increment
        # separately from the finite joint rotations returned in the feedback.
        linear_geometric = basis @ u
        geometric = linear_geometric.copy()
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
            "direct_control_bones": ("CharacterRoot", *fields, *fk),
            "ik_reserved_bones": tuple(bone for bone in candidate_degrees if bone in native_bones),
            "candidate_pose": candidate_pose,
            "ik_controller_targets": controller_targets,
            "constraint_rank": int(rank),
            "constraint_residuals": residuals,
            "iterations": iterations,
            "termination_reason": termination,
            "candidate_root_position": root_position,
            "candidate_root_orientation": orientation,
            "candidate_rom_valid": True,
        }
        if experiment is not None:
            candidate_search_feedback.update(
                configuration_stage="final_coordinated_configuration",
                final_rom_valid=True,
                eligible_for_execution=not reference_only,
            )
            evidence.update(
                experimental_solver_steps=tuple(experimental_status),
                experimental_candidate_feedback=candidate_search_feedback,
                experimental_constraint_margins=final_margins(locals(), residuals),
                experimental_candidate_speed=tuple(
                    (channel, axis, side, occupied, capacity, capacity - occupied)
                    for (channel, axis, side), (occupied, capacity) in candidate_speed_margins.items()
                ),
            )
        if initializing:
            evidence.update(
                solve_phase="INITIAL_CONFIGURATION",
                finite_candidate_com_world=candidate_pose.com_world,
                finite_candidate_segment_positions=candidate_pose.segment_positions,
                finite_candidate_segment_orientations=candidate_pose.segment_orientations,
            )
        # [INTRODUCED 2026-12-02T13:37:11+08:00]
        # TASK: 全身统一架构收敛 / Bridge 多重生产路径与控制权收敛
        # FUNCTION: coordinate_articulated_planned_pose
        # PURPOSE: Publish finite candidate data and optional dynamics targets.
        # REASON: Keep reconstructed reference state separate from production evidence.
        elif reference_only:
            evidence["reference_state"] = (candidate_pose, candidate_velocity, candidate_inertia)
        else:
            candidate_displacement = np.asarray(candidate_pose.com_world) - np.asarray(pose.com_world)
            # [UPDATED 2026-12-03T14:06:18+08:00] TASK: 全身统一架构收敛 / 5-4
            # coordinate_articulated_planned_pose pairs the source CoM and momentum maps
            # with the source linear increment so both predictions expand about the same pose.
            evidence.update(
                source_frame=pose.frame,
                linear_com_displacement=tuple(jc @ linear_geometric),
                candidate_com_displacement=tuple(float(x) for x in candidate_displacement),
                candidate_average_angular_momentum=candidate_inertia.interval_angular_momentum_world,
                finite_candidate_com_world=candidate_pose.com_world,
                finite_candidate_com_velocity_world=candidate_velocity.com_linear_velocity,
                finite_candidate_segment_positions=candidate_pose.segment_positions,
                finite_candidate_segment_orientations=candidate_pose.segment_orientations,
                finite_candidate_segment_linear_velocities=candidate_velocity.segment_linear_velocities,
                finite_candidate_segment_angular_velocities=candidate_velocity.segment_angular_velocities,
                finite_candidate_angular_momentum=candidate_inertia.angular_momentum_body_com,
            )
            if constrained_interval:
                evidence.update(
                    linear_angular_momentum=tuple((ah @ linear_geometric) / dt),
                    target_com_displacement=tuple(float(x) for x in delta_c),
                    target_average_angular_momentum=tuple(float(x) for x in h_mid),
                )
        # [INTRODUCED 2026-12-10T17:25:39+08:00] TASK FB-F13/14-2
        # FUNCTION: coordinate_articulated_planned_pose VB history payload
        # PURPOSE: Prepare only the authorized occupation change for physical frame publication.
        # REASON: The available feedback does not independently establish VB adoption or its magnitude.
        if vb_state is not None:
            adoption_evidence = tuple(
                row["adoption_evidence"]
                for step_feedback in experimental_candidate_steps
                for row in step_feedback.get("vb_feedback", {}).get("joints", {}).values()
                if "adoption_evidence" in row
            )
            # [INTRODUCED 2026-12-10T17:35:36+08:00] TASK FB-F13/14-3
            # FUNCTION: coordinate_articulated_planned_pose confirmed demand input
            # PURPOSE: Pass the available attribution evidence to VB's existing frame transition.
            # REASON: No producer isolates the amount of local buffering adopted in the final whole-body result.
            vb_frame_feedback = {
                "adoption_evidence": adoption_evidence,
                "confirmed_demand": None,
                "confirmed_demand_source": "UNAVAILABLE_NO_INDEPENDENT_ATTRIBUTION",
                "physical_transaction_state": None,
                "previous_occupation": vb_state.occupation,
            }
            vb_next = vb_finish(vb_state, dt, confirmed_demand=vb_frame_feedback["confirmed_demand"])
            vb_frame_feedback["prepared_occupation"] = vb_next.occupation
            evidence["vb_next_state"] = vb_next
            evidence["vb_frame_feedback"] = vb_frame_feedback
        if alternative:
            if retained_feedback is not None:
                retained_feedback["eligible_for_execution"] = True
            execution_candidates.append((effective, evidence))
        else:
            primary_output = (effective, evidence)
            if retained_search_error is not None:
                evidence["retained_candidate_evaluation_error"] = retained_search_error
    return primary_output
