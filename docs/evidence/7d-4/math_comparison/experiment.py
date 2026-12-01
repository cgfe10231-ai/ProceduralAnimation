"""Run the frozen 7D-4 A/B evidence collection through the production Bridge."""
from dataclasses import asdict
from hashlib import sha256
import json
import math
from pathlib import Path
import sys
import traceback

HERE = Path(__file__).resolve().parent


def write(path, data):
    with path.open("w", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, allow_nan=False, indent=2)
        stream.write("\n")


def run_group(label, source, source_version):
    sys.path.insert(0, str(source))
    import bpy
    from mathutils import Vector
    from src.motion.closed_loop_dynamics import ClosedLoopControllerConfig
    from src.motion.kinematic_bridge import KinematicBridgeExecutor, KinematicPlannedPose, PlannedFootTarget
    from src.motion.walk_cycle import _clear_existing_animation_data
    from src.rig.ik import ANKLE_REST_Z, HIP_X_OFFSET
    from tests import verify_task7b3_environment_hand_integration as scene_fixture
    from tests.verify_task7d1_joint_space_contract import _prepare_controlled_playground_scene
    from tests.verify_task7d5_continuous_coordination_scene import json_value

    config = json.loads((HERE / "experiment_config.json").read_text(encoding="utf-8"))
    inputs = json.loads((HERE / "reference_inputs.json").read_text(encoding="utf-8"))
    asset = HERE.parents[3] / config["source_asset"]
    assert sha256(asset.read_bytes()).hexdigest() == config["source_asset_sha256"]
    assert bpy.app.version_string == config["blender_version"]
    # Both fixtures read the same immutable source asset. Git worktrees need not contain ignored blends.
    scene_fixture.PLAYGROUND_BLEND = str(asset)
    output = HERE / f"group_{label}"
    write(output / "run.json", {
        "group": label,
        "source_version": source_version,
        "source_tree": str(source),
        "blender": bpy.app.version_string,
        "build_hash": bpy.app.build_hash.decode(),
        "source_asset_sha256": config["source_asset_sha256"],
        "reference_sha256": sha256((HERE / "reference_inputs.json").read_bytes()).hexdigest(),
        "command": [bpy.app.binary_path, *sys.argv[1:]],
    })
    summary = {}
    for name, frames in inputs.items():
        path = output / f"{name}.jsonl"
        scene_summary = {
            "expected": len(frames), "attempted": 0, "committed": 0, "first_failure": None,
            "final_valid_state": None, "blend": None, "blend_status": "no_committed_frames",
        }
        summary[name] = scene_summary
        stage, frame = "scene_initialization", None
        with path.open("x", encoding="utf-8") as log:
            try:
                rig = _prepare_controlled_playground_scene()
                arm, root = rig["armature"], rig["root"]
                scene = bpy.context.scene
                scene.render.fps = config["fps"]
                scene.render.fps_base = 1.0
                scene.frame_start, scene.frame_end = 1, len(frames)
                bpy.data.objects["Surface_FlatGround"]["friction_coeff"] = config["friction"]
                bpy.context.view_layer.update()
                rig["query"].mesh_adapter.refresh(force=True)
                _clear_existing_animation_data(arm)
                dynamics = ClosedLoopControllerConfig()
                assert tuple(dynamics.gravity_acceleration_world) == tuple(config["gravity_world"])
                bridge = KinematicBridgeExecutor(
                    armature_obj=arm, root_obj=root, environment=rig["query"],
                    default_fps=config["fps"], dynamics_config=dynamics,
                    enable_articulated_coordination=True, enable_environment_friction=True,
                )
                for sample in frames:
                    frame = sample["frame"]
                    scene_summary["attempted"] += 1
                    stage = "production_bridge"
                    feet = {}
                    for side, sign in (("L", -1), ("R", 1)):
                        foot = sample["feet"][side]
                        support = foot["support"]
                        z = sample["root_position"][2] if name == "flight" else foot["lift"]
                        feet[f"foot_{side}"] = PlannedFootTarget(
                            (sign * HIP_X_OFFSET, -8.0, ANKLE_REST_Z + z),
                            is_locked=support, contact_intent=support,
                        )
                    command = KinematicPlannedPose(
                        frame=frame, time_seconds=sample["time_seconds"], dt=config["dt"],
                        root_position=tuple(sample["root_position"]),
                        pelvis_location=tuple(sample["pelvis_location"]),
                        **feet,
                    )
                    result = bridge.execute_frame(command, keyframe=True)
                    if not result.success or bridge._last_frame != frame:
                        raise RuntimeError(f"Bridge returned an uncommitted frame: {result.unmet_constraints!r}")
                    scene_summary["committed"] += 1
                    stage = "evidence"
                    evidence = result.articulated_coordination or {}
                    motion = result.dynamics_motion_target
                    pose = result.body_motion_state.pose
                    target_h = evidence.get("target_average_angular_momentum")
                    finite_h = evidence.get("finite_candidate_angular_momentum")
                    actual_h = evidence.get("actual_angular_momentum_world")
                    measurements = {
                        "target_interval_H": target_h,
                        "finite_candidate_H": finite_h,
                        "actual_interval_H": actual_h,
                        "H_math_error": math.dist(finite_h, target_h) if finite_h is not None and target_h is not None else None,
                        "H_actual_error": math.dist(actual_h, target_h) if actual_h is not None and target_h is not None else None,
                        "H_execution_error": math.dist(actual_h, finite_h) if actual_h is not None and finite_h is not None else None,
                        "H_endpoint_error": evidence.get("actual_endpoint_angular_momentum_error"),
                        "com_position_error": math.dist(pose.com_world, motion.predicted_com_position_world) if motion else None,
                        "com_displacement_error": evidence.get("actual_com_displacement_error"),
                        "com_interval_velocity_error": evidence.get("actual_average_velocity_error"),
                        "com_endpoint_velocity_error": evidence.get("actual_endpoint_velocity_error"),
                        "root_position_error": math.dist(pose.root_position, motion.root_position_world) if motion else None,
                        "root_orientation_error_rad": (Vector(pose.root_orientation_quat).dot(Vector(motion.root_orientation_quat_world))) if motion else None,
                    }
                    if motion:
                        dot = abs(measurements["root_orientation_error_rad"])
                        measurements["root_orientation_error_rad"] = 2.0 * math.acos(min(1.0, dot))
                    lengths = {}
                    for side in ("L", "R"):
                        names = (f"thigh.{side}", f"shin.{side}", f"foot.{side}")
                        heads = [tuple(row[3] for row in pose.bone_world_matrices[bone][:3]) for bone in names]
                        lengths[side] = [math.dist(a, b) for a, b in zip(heads, heads[1:])]
                    row = {
                        "frame": frame, "committed": True, "metrics": measurements,
                        "math_and_execution": evidence, "motion_target": motion,
                        "pose": pose, "velocity": result.body_motion_state.velocity,
                        "inertia": result.inertia_state, "rom": result.rom_violations,
                        "actual_contacts": result.motion_state.contacts, "leg_lengths": lengths,
                        "actual_end_effectors": result.wbc_result.end_effectors,
                    }
                    log.write(json.dumps(json_value(row), allow_nan=False) + "\n")
                    log.flush()
                    scene_summary["final_valid_state"] = json_value(pose)
                    print(f"{label} {name} committed {frame}/{len(frames)}", flush=True)
            except Exception as exc:
                failure = {"frame": frame, "stage": stage, "reason": str(exc), "traceback": traceback.format_exc()}
                fault = exc.__traceback__
                while fault:
                    origin = fault.tb_frame.f_code.co_name
                    data = fault.tb_frame.f_locals
                    if origin in ("coordinate_articulated_planned_pose", "_prepare_frame_result", "execute_frame"):
                        diagnostics = {key: data[key] for key in
                                       ("residuals", "termination", "iterations", "coordination_evidence",
                                        "actual_displacement", "actual_velocity", "actual_momentum", "motion_target",
                                        "displacement_error", "interval_momentum_error", "hinge_error", "errors")
                                       if key in data}
                        if diagnostics:
                            failure.setdefault("production_diagnostics", {})[origin] = json_value(diagnostics)
                        failure["stage"] = origin
                    fault = fault.tb_next
                scene_summary["first_failure"] = failure
                log.write(json.dumps(failure, allow_nan=False) + "\n")
                print(f"{label} {name} failed at {frame}: {exc}", file=sys.stderr, flush=True)
        if scene_summary["committed"]:
            final_frame = scene_summary["committed"]
            scene.frame_end = final_frame
            scene.frame_set(final_frame)
            blend = output / f"{name}.blend"
            try:
                bpy.ops.wm.save_as_mainfile(filepath=str(blend))
                scene_summary["blend"] = str(blend.relative_to(HERE))
                scene_summary["blend_status"] = "partial" if scene_summary["first_failure"] else "complete"
            except Exception as exc:
                scene_summary["blend_status"] = f"save_failed: {exc}"
        write(output / "summary.json", summary)


def compare():
    config = json.loads((HERE / "experiment_config.json").read_text(encoding="utf-8"))
    groups = {label: HERE / f"group_{label}" for label in ("A", "B")}
    results = {label: json.loads((directory / "summary.json").read_text(encoding="utf-8"))
               for label, directory in groups.items()}
    output = {"config": config, "runs": results, "scenes": {}}
    metrics = ("H_math_error", "H_actual_error", "H_execution_error", "H_endpoint_error",
               "com_position_error", "com_displacement_error", "com_interval_velocity_error",
               "com_endpoint_velocity_error", "root_position_error", "root_orientation_error_rad")
    for scene in results["A"]:
        records = {}
        for label, directory in groups.items():
            with (directory / f"{scene}.jsonl").open(encoding="utf-8") as stream:
                records[label] = {row["frame"]: row["metrics"] for row in map(json.loads, stream) if row.get("committed")}
        scene_stats = {}
        for metric in metrics:
            measured = {label: {f: row[metric] for f, row in rows.items() if row[metric] is not None}
                        for label, rows in records.items()}
            intersection = sorted(measured["A"].keys() & measured["B"].keys())
            stats = {"all_valid": {}, "matched": {}, "matched_frames": intersection}
            for label in groups:
                for scope, frames in (("all_valid", sorted(measured[label])), ("matched", intersection)):
                    values = [measured[label][f] for f in frames]
                    stats[scope][label] = ({
                        "n": len(values), "mae": math.fsum(values)/len(values),
                        "rms": math.sqrt(math.fsum(x*x for x in values)/len(values)),
                        "max": max(values), "final": values[-1], "final_frame": frames[-1],
                    } if values else None)
            a, b = stats["matched"]["A"], stats["matched"]["B"]
            stats["matched_rms_improvement_ratio"] = ((a["rms"] - b["rms"])/a["rms"] if a and a["rms"] else None)
            scene_stats[metric] = stats
        output["scenes"][scene] = scene_stats
    write(HERE / "comparison.json", output)


if __name__ == "__main__":
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    if args == ["compare"]:
        compare()
    else:
        run_group(args[0], Path(args[1]).resolve(), args[2])