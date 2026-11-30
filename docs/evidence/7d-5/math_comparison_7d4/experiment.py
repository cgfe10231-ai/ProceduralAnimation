"""TASK 7D-4 whole-body A/B experiment using Blender's production execution chain."""

import argparse
import ast
from collections.abc import Mapping
from dataclasses import fields, is_dataclass, replace
from enum import Enum
import json
import math
from pathlib import Path
import sys
import traceback
from unittest.mock import patch
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True

import bpy
from mathutils import Euler, Matrix, Quaternion, Vector
import numpy as np

from src.motion import kinematic_bridge as bridge
from src.motion.body_inertia import compute_whole_body_inertia, compute_whole_body_inertia_from_snapshots
from src.motion.body_kinematics import (
    compute_body_geometric_jacobians, relative_angular_velocity, relative_rotation_vector,
)
from tests import verify_task7d5_continuous_coordination_scene as scene_fixture

HEAD = "9a15f779f66fd918cff915750733db015c733fd8"
DT = 1 / 24
STEPS = 1440
MU = 0.65
MASS_MODEL = bridge.DEFAULT_15_SEGMENT_INERTIA_MODEL.mass_distribution
INERTIA_MODEL = bridge.DEFAULT_15_SEGMENT_INERTIA_MODEL

# Introduced 2026-11-30T17:17:47+08:00, TASK 7D-4. coord_kernel inserts B's two feedback equations into an in-process copy of the production numerical coordinator so all subsequent WBC and native IK remain unchanged.
def coord_kernel():
    path = ROOT / "src" / "motion" / "kinematic_bridge.py"
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    function = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                    and node.name == "coordinate_articulated_planned_pose")
    function.args.kwonlyargs.append(ast.arg(arg="experiment_feedback"))
    function.args.kw_defaults.append(ast.Constant(None))
    equations_index = next(i for i, node in enumerate(function.body) if isinstance(node, ast.Assign)
                           and any(isinstance(target, ast.Name) and target.id == "equations"
                                   for target in node.targets))
    momentum_edit = ast.parse(
        "experiment_feedback['diagnostics']['H_bar_pred'] = h_mid\n"
        "h_mid = h_mid - experiment_feedback['momentum_error']"
    )
    ast.increment_lineno(momentum_edit, function.body[equations_index].lineno - 1)
    function.body[equations_index:equations_index] = momentum_edit.body
    projection = next(node for node in function.body if isinstance(node, ast.If)
                      and isinstance(node.test, ast.Name) and node.test.id == "equations")
    solve = next(i for i, node in enumerate(projection.body) if isinstance(node, ast.Try))
    projection_edit = ast.parse(
        "u, rank, singular_values = experiment_projection("
        "c, b, basis, jc, pose, columns, experiment_feedback)"
    )
    ast.increment_lineno(projection_edit, projection.body[solve].lineno - 1)
    projection.body[solve:solve + 2] = projection_edit.body
    namespace = dict(vars(bridge), experiment_projection=feedback_projection)
    module = ast.fix_missing_locations(ast.Module(body=[function], type_ignores=[]))
    exec(compile(module, str(path), "exec"), namespace)
    return namespace[function.name]


# Introduced 2026-11-30T17:05:37+08:00, TASK 7D-4. displacement computes the ordered 63-coordinate SO(3) difference for the frozen Jacobian, including pelvis translation in its rest-parent basis.
def displacement(start, end, columns):
    local_transforms = []
    joint_names = dict.fromkeys(name for kind, name, _ in columns if kind == "JOINT_ROTATION")
    for pose in (start, end):
        local_transforms.append({name: (
            Matrix(pose.bone_rest_parent_matrices[name]).inverted()
            @ Matrix(pose.bone_world_matrices[pose.bone_parent_names[name]]).inverted()
            @ Matrix(pose.bone_world_matrices[name])
        ) for name in joint_names})
    start_local, end_local = local_transforms
    coordinates = {
        ("ROOT_TRANSLATION", "CharacterRoot"): np.asarray(end.root_position) - start.root_position,
        ("ROOT_ROTATION", "CharacterRoot"): relative_angular_velocity(
            Quaternion(start.root_orientation_quat), Quaternion(end.root_orientation_quat), 1., frame="world"),
        ("PELVIS_TRANSLATION", "pelvis"): end_local["pelvis"].translation - start_local["pelvis"].translation,
        **{("JOINT_ROTATION", name): relative_rotation_vector(
            start_local[name].to_quaternion(), end_local[name].to_quaternion()) for name in joint_names},
    }
    return np.asarray([coordinates[kind, name]["XYZ".index(axis)] for kind, name, axis in columns])


# Introduced 2026-11-30T17:05:37+08:00, TASK 7D-4. finite_measurement evaluates all 15 segment rates and centroidal momentum on the reconstructed pose; the production bridge's interval estimates are retained separately for its causal baseline.
def finite_measurement(state, previous, *, evaluated=None):
    pose, velocity, _ = state
    columns, jv, jw, jc = compute_body_geometric_jacobians(pose, MASS_MODEL)
    rates = displacement(previous, pose, columns) / DT
    joint_rates = {}
    for index, (kind, name, axis) in enumerate(columns):
        if kind == "JOINT_ROTATION":
            joint_rates.setdefault(name, {})[axis] = float(rates[index])
    local_angular_rates = {name: tuple(components[axis] for axis in "XYZ")
                           for name, components in joint_rates.items()}
    com_velocity = tuple(np.asarray(jc).T @ rates)
    measured = replace(velocity, com_linear_velocity=com_velocity,
                       segment_linear_velocities={name: tuple(np.asarray(jac).T @ rates) for name, jac in jv.items()},
                       segment_angular_velocities={name: tuple(np.asarray(jac).T @ rates) for name, jac in jw.items()},
                       joint_angular_velocities=local_angular_rates,
                       joint_angular_velocities_deg={name: tuple(math.degrees(value) for value in values)
                                                     for name, values in local_angular_rates.items()})
    if evaluated is None:
        inertia = compute_whole_body_inertia_from_snapshots(pose, measured, INERTIA_MODEL)
    else:
        armature, com_result = evaluated
        inertia = compute_whole_body_inertia(
            armature_obj=armature, velocity_state=measured, inertia_model=INERTIA_MODEL,
            update_scene=False, time_sec=pose.time_sec, frame=pose.frame, com_result=com_result,
        )
    cmm_columns, linear, ah = bridge.compute_body_centroidal_momentum_matrix(pose, inertia, MASS_MODEL)
    if columns != cmm_columns or len(columns) != 63 or np.shape(linear) != (63, 3) or np.shape(ah) != (63, 3):
        raise ValueError("Finite geometric and momentum coordinates differ")
    check = np.asarray(ah).T @ rates - inertia.angular_momentum_body_com
    if not np.isfinite(check).all():
        raise ValueError("Finite H = A_H q_dot produced non-finite values")
    return measured, inertia, rates, check, columns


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


KERNEL_A = bridge.coordinate_articulated_planned_pose
KERNEL_B = coord_kernel()


# Introduced 2026-11-30T17:05:37+08:00, TASK 7D-4. errors records state deviations with SO(3) logs and keeps meters, radians and their rates as separate series.
def errors(actual_pose, actual_velocity, ref_pose, ref_velocity, momentum, h_star, columns):
    delta = displacement(ref_pose, actual_pose, columns)
    joint_errors = {}
    for index, (kind, name, axis) in enumerate(columns):
        if kind == "JOINT_ROTATION":
            joint_errors.setdefault(name, {})[axis] = float(delta[index])
    return {
        "momentum_kg_m2_s": np.asarray(momentum) - h_star,
        "root_position_m": np.asarray(actual_pose.root_position) - ref_pose.root_position,
        "root_rotation_rad": relative_angular_velocity(Quaternion(ref_pose.root_orientation_quat),
                                                       Quaternion(actual_pose.root_orientation_quat), 1., frame="world"),
        "pelvis_position_m": np.asarray(actual_pose.pelvis_position) - ref_pose.pelvis_position,
        "com_position_m": np.asarray(actual_pose.com_world) - ref_pose.com_world,
        "com_velocity_m_s": np.asarray(actual_velocity.com_linear_velocity) - ref_velocity.com_linear_velocity,
        **{f"{name}_rotation_rad": tuple(components[axis] for axis in "XYZ")
           for name, components in joint_errors.items()},
        **{f"{name}_angular_velocity_rad_s": (np.asarray(actual_velocity.joint_angular_velocities[name])
                                            - ref_velocity.joint_angular_velocities[name])
           for name in joint_errors},
    }


# Introduced 2026-11-30T17:05:37+08:00, TASK 7D-4. json_value serializes the original interval inputs, measurements, and diagnostics without dropping non-finite failure evidence.
def json_value(value):
    if is_dataclass(value):
        return {field.name: json_value(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, Mapping):
        return {k: json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, np.ndarray, Matrix, Vector, Quaternion, Euler)):
        return [json_value(x) for x in value]
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (float, np.floating)):
        return float(value) if math.isfinite(value) else str(value)
    if isinstance(value, np.generic):
        return value.item()
    return value


# Introduced 2026-11-30T17:17:47+08:00, TASK 7D-4. run_group opens a fresh copy of the source scene and records each actual native IK result through the existing Bridge and WBC entry point.
def run_group(group, directory):
    completed = []
    failure = None
    context = {"frame": 1, "seconds": 0., "stage": "initial native rig setup"}
    with (directory / f"{group}_intervals.jsonl").open("x", encoding="utf-8") as raw:
        try:
            rig = scene_fixture._prepare_controlled_playground_scene()
            armature, root = rig["armature"], rig["root"]
            bpy.data.objects["Surface_FlatGround"]["friction_coeff"] = MU
            root.location = scene_fixture.planned_frame(1).root_position
            bpy.context.view_layer.update()
            rig["query"].mesh_adapter.refresh(force=True)
            scene_fixture._clear_existing_animation_data(armature)
            config = bridge.ClosedLoopControllerConfig(dt=DT)
            executor = bridge.KinematicBridgeExecutor(
                armature_obj=armature, root_obj=root, environment=rig["query"], default_fps=24,
                dynamics_config=config, enable_environment_friction=True, enable_articulated_coordination=True,
            )
            scene = bpy.context.scene
            scene.render.fps = 24
            scene.render.fps_base = 1.
            scene.frame_start, scene.frame_end = 1, STEPS + 1
            h_star = None
            actual = reference = measurement = ref_measurement = None
            original_step = bridge.step_closed_loop_dynamics
            original_reference = executor._reconstruct_reference
            original_sample = executor.kinematics_tracker.sample_and_update

            def observe_reference(*args, **kwargs):
                context.update(stage="independent reference", reference_source=args[1])
                result = original_reference(*args, **kwargs)
                context["next_reference"] = result[1]["reference_state"]
                return result

            def observe_step(*args, **kwargs):
                constraints = kwargs["contacts"]
                context.update(stage="Coulomb contact force and actual torque solve",
                               contact_constraints=constraints, predictor_input=kwargs)
                if not constraints or any(spec.friction_coeff != MU for spec in constraints):
                    raise ValueError("Effective support lost the specified Coulomb coefficient 0.65")
                step = original_step(*args, **kwargs)
                context["prediction"] = step.to_dict()
                return step

            def coordinate(*args, **kwargs):
                context.update(stage="whole-body projection and finite contact/IK/ROM reconstruction",
                               coordinate_input=args[:6], coordinate_source_endpoint=kwargs["source_endpoint_state"])
                if group == "B":
                    kwargs["experiment_feedback"] = {
                        "momentum_error": np.asarray(measurement[1].angular_momentum_body_com) - h_star,
                        "reference_pose": reference[0], "next_reference_pose": kwargs["planned_reference_pose"],
                        "actual_rates": measurement[2], "reference_rates": ref_measurement[2],
                        "actual_velocity": measurement[0], "reference_velocity": ref_measurement[0],
                        "diagnostics": context.setdefault("experiment_feedback", {}), "failure_inputs": context,
                    }
                effective, info = (KERNEL_B if group == "B" else KERNEL_A)(*args, **kwargs)
                context.update(stage="native WBC and IK, dependency graph, and production commit checks",
                               coordinated_plan=effective, coordination=info)
                return effective, info

            def observe_sample(*args, **kwargs):
                sample = original_sample(*args, **kwargs)
                context["post_ik_sample_before_commit"] = sample
                return sample

            # Only the coordinator callable is redirected, and only B changes its mathematics.
            with (
                patch.object(executor, "_reconstruct_reference", side_effect=observe_reference),
                patch.object(bridge, "step_closed_loop_dynamics", side_effect=observe_step),
                patch.object(bridge, "coordinate_articulated_planned_pose", side_effect=coordinate),
                patch.object(executor.kinematics_tracker, "sample_and_update", side_effect=observe_sample),
            ):
                for frame in range(1, STEPS + 2):
                    planned = scene_fixture.planned_frame(frame)
                    context = {"frame": frame, "seconds": planned.time_seconds, "planned": planned,
                               "stage": "bootstrap native WBC and IK" if frame == 1 else "environment support and reference",
                               "previous_actual": actual, "previous_reference": reference, "H_star": h_star}
                    result = executor.execute_frame(planned, keyframe=True)
                    if not result.success:
                        context.update(unmet=result.unmet_constraints, rom=result.rom_violations)
                        raise RuntimeError("Production Bridge did not commit the frame")
                    context["stage"] = "post-IK geometry, Jacobian rates and centroidal momentum"
                    body = result.body_motion_state
                    candidate_actual = (body.pose, body.velocity, result.inertia_state)
                    candidate_reference = executor._reference_history[-1]
                    actual_previous = actual[0] if actual else body.pose
                    reference_previous = reference[0] if reference else candidate_reference[0]
                    next_measurement = finite_measurement(candidate_actual, actual_previous,
                        evaluated=(armature, result.wbc_result.com_result))
                    next_ref_measurement = finite_measurement(candidate_reference, reference_previous)
                    context.update(actual_state=candidate_actual, reference_state=candidate_reference)
                    columns = next_measurement[4]
                    if frame == 1:
                        h_star = np.asarray(next_measurement[1].angular_momentum_body_com)
                        context["stage"] = "initial post-IK state and error serialization"
                        if columns != next_ref_measurement[4]:
                            raise ValueError("Initial actual and reference Jacobian coordinate order differs")
                        initial_errors = errors(body.pose, next_measurement[0], candidate_reference[0],
                                                next_ref_measurement[0], h_star, h_star, columns)
                        local_bones = tuple(dict.fromkeys(name for kind, name, _ in columns if kind == "JOINT_ROTATION"))
                        if (len(body.pose.bone_world_matrices) != 19
                                or len(candidate_reference[0].bone_world_matrices) != 19
                                or len(next_measurement[1].segments) != 15 or len(next_ref_measurement[1].segments) != 15
                                or len(columns) != 63 or len(local_bones) != 18 or "pelvis" not in local_bones
                                or any(tuple(value[0].joint_angular_velocities) != local_bones
                                       for value in (next_measurement, next_ref_measurement))
                                or not all(np.isfinite(initial_errors[key]).all() for key in initial_errors)):
                            raise ValueError("Initial actual or reference state is missing required full-body measurements")
                        initial = {"actual_state": candidate_actual, "reference_state": candidate_reference,
                                   "H_star_kg_m2_s": h_star, "contacts": result.multi_contact,
                                   "bones": len(body.pose.bone_world_matrices),
                                   "segments": len(next_measurement[1].segments),
                                   "dimensions": len(next_measurement[2]), "coordinates": columns,
                                   "local_rotation_bones": local_bones,
                                   "actual_generalized_rates": next_measurement[2],
                                   "reference_generalized_rates": next_ref_measurement[2],
                                   "actual_local_angular_velocities": next_measurement[0].joint_angular_velocities,
                                   "reference_local_angular_velocities": next_ref_measurement[0].joint_angular_velocities,
                                   "initial_errors": initial_errors}
                        (directory / f"{group}_initial.json").write_text(
                            json.dumps(json_value(initial), indent=2, allow_nan=False), encoding="utf-8")
                    else:
                        context["stage"] = "actual torque integration and motion state error measurement"
                        step = result.dynamics_telemetry
                        torque = np.asarray(step.actual_net_torque_about_com_world)
                        h_next = h_star + torque * DT
                        h_actual = next_measurement[1].angular_momentum_body_com
                        e_source = np.asarray(measurement[1].angular_momentum_body_com) - h_star
                        deviations = errors(body.pose, next_measurement[0], candidate_reference[0],
                                            next_ref_measurement[0], h_actual, h_next, columns)
                        if not all(np.isfinite(value).all() for value in deviations.values()):
                            raise ValueError("Non-finite error after native IK evaluation")
                        norms = {name: float(np.linalg.norm(value)) for name, value in deviations.items()}
                        contact_forces = {}
                        contact_sum = np.zeros(3)
                        torque_sum = np.zeros(3)
                        for spec in context["contact_constraints"]:
                            force = np.asarray(step.actual_contact_forces[spec.contact_id])
                            normal = np.asarray(spec.surface_normal_world)
                            fn = float(force @ normal)
                            ft = force - fn * normal
                            contact_sum += force
                            torque_sum += np.cross(np.asarray(spec.contact_point_world)
                                                   - step.state_current.com_position_world, force)
                            contact_forces[spec.contact_id] = {"force_n": force, "normal_n": fn, "tangent_n": ft,
                                "mu": spec.friction_coeff, "cone_residual_n": float(np.linalg.norm(ft)) - MU * fn}
                        row = {
                            "group": group, "interval": frame - 1, "frame": frame, "seconds": planned.time_seconds,
                            "H_star_source_kg_m2_s": h_star, "H_star_kg_m2_s": h_next, "H_actual_kg_m2_s": h_actual,
                            "e_H_source_kg_m2_s": e_source,
                            "delta_n_kg_m2_s": deviations["momentum_kg_m2_s"] - (0 if group == "B" else e_source),
                            "errors_vectors": deviations, "errors_norms": norms,
                            "actual_evaluated_pose": body.pose, "actual_jacobian_velocity": next_measurement[0],
                            "actual_jacobian_inertia": next_measurement[1], "actual_generalized_rates": next_measurement[2],
                            "actual_production_interval_velocity": body.velocity, "actual_production_inertia": result.inertia_state,
                            "angular_momentum_cmm_difference": next_measurement[3],
                            "reference_state": candidate_reference, "reference_jacobian_velocity": next_ref_measurement[0],
                            "reference_generalized_rates": next_ref_measurement[2],
                            "prediction": step.to_dict(), "contact_forces": contact_forces,
                            "linear_force_balance_residual_n": MASS_MODEL.total_mass_kg
                                * (np.asarray(step.actual_linear_acceleration_world) - config.gravity_acceleration_world) - contact_sum,
                            "torque_balance_residual_nm": torque - torque_sum,
                            "actual_contact_geometry": result.contact_geometry_errors, "rom": result.rom_violations,
                            "coordination": result.articulated_coordination,
                            "experiment_feedback": context.get("experiment_feedback", {}),
                        }
                        raw.write(json.dumps(json_value(row), allow_nan=False, separators=(",", ":")) + "\n")
                        raw.flush()
                        completed.append((planned.time_seconds, norms, tuple(deviations["momentum_kg_m2_s"])))
                        h_star = h_next
                        if frame == 2 or (frame - 1) % 240 == 0:
                            print(f"\033[36m{group}: interval {frame - 1}/{STEPS}\033[0m", flush=True)
                    actual, reference = candidate_actual, candidate_reference
                    measurement, ref_measurement = next_measurement, next_ref_measurement
        except Exception as exc:
            failure = {"frame": context["frame"], "seconds": context["seconds"], "formula": context["stage"],
                       "reason": str(exc), "traceback": traceback.format_exc(), "inputs": context}
            (directory / f"{group}_failure.json").write_text(
                json.dumps(json_value(failure), indent=2, allow_nan=False), encoding="utf-8")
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
    notes = ["TASK 7D-4 | Blender whole-body A/B comparison", f"Frozen experiment baseline {HEAD}",
             "19 bones, 15 segments, 63 generalized coordinates, 24 Hz, 60 s, Coulomb μ=0.65.",
             "Both groups use the existing planned_frame intent, model, evaluated playground mesh contacts,",
             "force solver, dynamics step, production actuation basis, and finite IK geometry.",
             "Each group reopens the source scene. The first authored frame initializes the existing WBC and IK.",
             "Recorded H uses the actual post-IK armature with segment velocities J(q) q_dot.",
             "Generalized rates use the completed interval's finite SO(3) displacement evaluated at its end.",
             "The production Bridge retains its independently generated reference and interval feedback semantics.",
             "H_star is initialized once and integrates the admitted solver's actual torque at each interval.",
             "B uses k=1, rotation PD (25,8), translation PD (16,6) in the allowed actuation basis.",
             "The B null space includes existing native control constraints along with contact, CoM and CMM.",
             "Contact, ROM and linear residuals are validity diagnostics. All statistics retain separate units.", ""]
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


# Introduced 2026-11-30T17:17:47+08:00, TASK 7D-4. main executes each group once and writes a scope-limited comparison from the original records.
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    directory = args.out.resolve()
    directory.mkdir(exist_ok=False)
    if not bpy.app.background or bpy.app.version_string != "5.1.1":
        raise RuntimeError(f"Expected Blender 5.1.1 background mode, got {bpy.app.version_string}")
    manifest = {
        "task": "7D-4", "branch": "task/7d-5", "baseline": HEAD, "command_argv": sys.argv,
        "blender_version": bpy.app.version_string, "build_hash": bpy.app.build_hash.decode(),
        "friction": MU, "fps": 24, "intervals_per_group": STEPS, "dt": DT,
        "momentum_k": 1, "translation_gains": [16, 6], "rotation_gains": [25, 8],
        "source_scene_sha256_before": scene_fixture._sha256_file(scene_fixture.PLAYGROUND_BLEND),
    }
    (directory / "execution.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    groups = {group: run_group(group, directory) for group in ("A", "B")}
    manifest["source_scene_sha256_after"] = scene_fixture._sha256_file(scene_fixture.PLAYGROUND_BLEND)
    manifest["groups_executed"] = list(groups)
    (directory / "execution.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    report(directory, groups)
    return int(any(failure is not None for _, failure in groups.values()))


if __name__ == "__main__":
    raise SystemExit(main())

