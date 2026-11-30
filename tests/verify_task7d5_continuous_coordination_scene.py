"""Generate and verify a single production-driven 7D-5 acceptance scene in Blender."""
from dataclasses import asdict, is_dataclass
import json
import math
from pathlib import Path
import sys
import traceback
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import bpy
from mathutils import Matrix, Quaternion, Vector

from src.motion import kinematic_bridge as bridge_module
from src.motion.body_kinematics import relative_rotation_vector
from src.motion.closed_loop_dynamics import ClosedLoopControllerConfig
from src.motion.kinematic_bridge import KinematicBridgeExecutor, KinematicPlannedPose, PlannedFootTarget
from src.motion.walk_cycle import _clear_existing_animation_data
from src.rig.arm_ik import ARM_IK_CONSTRAINT_NAMES, HAND_ROT_CONSTRAINT_NAMES
from src.rig.foot_contact import get_foot_support_state
from src.rig.ik import ANKLE_REST_Z, HIP_X_OFFSET, IK_TARGET_NAMES, POLE_TARGET_NAMES
from tests.verify_task7d1_joint_space_contract import (
    PLAYGROUND_BLEND, _prepare_controlled_playground_scene, _sha256_file,
)

EVIDENCE = REPO_ROOT / "docs/evidence/7d-5/scene_acceptance"
SCENE_PATH = REPO_ROOT / "output/task7d5_continuous_coordination.blend"
SCENE_RELATIVE = SCENE_PATH.relative_to(REPO_ROOT).as_posix()
SOURCE_SHA = "c6d7a1f4c3b3535a177bf8d2544ba594e6a08bb2f69aeee9b3226d4dd11ae632"
FPS = 24
DT = 1.0 / FPS
FRAMES = tuple(range(1, 98))
REOPEN_FRAMES = (1, 25, 49, 73, 97)
MOTION_BONES = ("shin.L", "shin.R", "spine", "upper_arm.L", "upper_arm.R")
REOPEN_BONES = ("pelvis", *MOTION_BONES, "foot.L", "foot.R")
REOPEN_POSITION_TOLERANCE_M = 1e-5
REOPEN_ANGLE_TOLERANCE_RAD = 1e-5
AUTOMATED_PASS = "AUTOMATED_PASS — PENDING OWNER VISUAL ACCEPTANCE"


# [INTRODUCED 2026-11-29T20:43:42+08:00]
# TASK: 7D-5
# FUNCTION: require
# PURPOSE: Stop at the first failed acceptance condition.
# REASON: Preserve the stage and frame at the point of failure.
def require(gate, condition, message):
    if not condition:
        raise RuntimeError(f"{gate}: {message}")


# [INTRODUCED 2026-11-29T20:43:42+08:00]
# TASK: 7D-5
# FUNCTION: json_value
# PURPOSE: Detach runtime values for evidence.
# REASON: Preserve non-finite diagnostic tokens without invalid JSON.
def json_value(value):
    """Convert evaluated values to detached JSON data and preserve non-finite fault tokens."""
    if is_dataclass(value):
        return json_value(asdict(value))
    if isinstance(value, dict):
        return {str(key): json_value(element) for key, element in value.items()}
    if isinstance(value, (tuple, list, Matrix, Quaternion, Vector)):
        return [json_value(element) for element in value]
    if isinstance(value, float) and not math.isfinite(value):
        return {"non_finite": str(value)}
    return value


# [INTRODUCED 2026-11-29T20:43:42+08:00]
# TASK: 7D-5
# FUNCTION: write_json
# PURPOSE: Write one acceptance evidence record.
# REASON: Keep the isolated run and generated scene traceable.
def write_json(name, value):
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / name).write_text(
        json.dumps(json_value(value), indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8",
    )


# [INTRODUCED 2026-11-29T20:43:42+08:00]
# TASK: 7D-5
# FUNCTION: planned_frame
# PURPOSE: Evaluate the frozen analytic motion intent.
# REASON: Provide each frame to the single production entry unchanged.
def planned_frame(frame):
    t = (frame - 1) / 24.0
    u = t / 4.0
    a = math.sin(math.pi * u) ** 2
    b = a * math.sin(2.0 * math.pi * u)
    return KinematicPlannedPose(
        frame=frame,
        time_seconds=t,
        dt=DT,
        root_position=(0.0, -8.0, -0.04 * a),
        pelvis_location=(0.0, -0.03 - 0.04 * a, 0.0),
        spine_rotation_deg=(4.0 * a, 3.0 * b, 2.0 * b),
        fk_joint_rotations_deg={
            "upper_arm.L": (8.0 * a + 4.0 * b, 0.0, 0.0),
            "upper_arm.R": (8.0 * a - 4.0 * b, 0.0, 0.0),
        },
        foot_L=PlannedFootTarget(
            (-HIP_X_OFFSET, -8.0, ANKLE_REST_Z), is_locked=True, contact_intent=True,
        ),
        foot_R=PlannedFootTarget(
            (HIP_X_OFFSET, -8.0, ANKLE_REST_Z), is_locked=True, contact_intent=True,
        ),
    )


# [INTRODUCED 2026-11-29T20:43:42+08:00]
# TASK: 7D-5
# FUNCTION: observe_call
# PURPOSE: Wrap an existing production call with read-only observations.
# REASON: Prove call counts and measured feedback causality.
def observe_call(name, function, observations):
    # [INTRODUCED 2026-11-29T20:43:42+08:00]
    # TASK: 7D-5
    # FUNCTION: observed
    # PURPOSE: Record the call and exact returned object.
    # REASON: Preserve the original production behavior.
    def observed(*args, **kwargs):
        observations[name]["count"] += 1
        if name == "prediction":
            observations[name]["source"] = kwargs["state_curr"]
        result = function(*args, **kwargs)
        observations[name]["result"] = result
        return result

    return observed


# [INTRODUCED 2026-11-29T20:43:42+08:00]
# TASK: 7D-5
# FUNCTION: feedback_json
# PURPOSE: Serialize published actual dynamics feedback.
# REASON: Keep measured state separate from prediction.
def feedback_json(state):
    if state is None:
        return None
    return {
        "timestamp": state.timestamp,
        "com_position_world": state.com_position_world,
        "com_velocity_world": state.com_velocity_world,
        "orientation_quat_world": state.orientation_quat_world,
        "angular_momentum_about_com_world": state.angular_momentum_about_com_world,
    }


# [INTRODUCED 2026-11-29T20:43:42+08:00]
# TASK: 7D-5
# FUNCTION: rotation_distance
# PURPOSE: Measure shortest-arc rotation distance.
# REASON: Avoid Euler wrapping in motion and reopen checks.
def rotation_distance(a, b):
    return math.hypot(*relative_rotation_vector(Quaternion(a), Quaternion(b)))


# [INTRODUCED 2026-11-29T20:43:42+08:00]
# TASK: 7D-5
# FUNCTION: trajectory_spans
# PURPOSE: Measure actual rotations and positions over the submitted sequence.
# REASON: Verify observable whole-body movement from measured snapshots.
def trajectory_spans(frames):
    poses = [row["actual_pose"] for row in frames]
    spans = {}
    for name in MOTION_BONES:
        rotations = [pose.joint_quats[name] for pose in poses]
        spans[name] = math.degrees(max(
            (rotation_distance(left, right)
             for i, left in enumerate(rotations) for right in rotations[i + 1:]),
            default=0.0,
        ))
    pelvis = [pose.pelvis_position for pose in poses]
    com = [pose.com_world for pose in poses]
    return {
        "local_rotation_spans_deg": spans,
        "pelvis_displacement_span_m": max(
            (math.dist(a, b) for i, a in enumerate(pelvis) for b in pelvis[i + 1:]), default=0.0,
        ),
        "com_displacement_span_m": max(
            (math.dist(a, b) for i, a in enumerate(com) for b in com[i + 1:]), default=0.0,
        ),
        "com_vertical_span_m": (max(p[2] for p in com) - min(p[2] for p in com)) if com else 0.0,
    }


# [INTRODUCED 2026-11-29T20:43:42+08:00]
# TASK: 7D-5
# FUNCTION: record_contacts
# PURPOSE: Record effective dual support and real lock identities.
# REASON: Detect sustained-lock drift or geometry failure.
def record_contacts(armature, result, expected):
    contacts = result.multi_contact
    frame = result.frame
    require("V03", set(contacts.effective_contacts) == {"foot_L", "foot_R"},
            f"Unexpected effective contact identities at frame {frame}")
    recorded = {}
    for side in ("L", "R"):
        limb = f"foot_{side}"
        contact = contacts.effective_contacts[limb]
        lock = get_foot_support_state(armature, side)
        compliance = contact.last_compliance_result
        require("V03", lock["is_locked"] and compliance is not None and compliance.is_valid,
                f"{limb} lost its lock or geometry compliance at frame {frame}")
        identity = {
            "contact_id": contact.contact_id,
            "surface_id": contact.surface_id,
            "contact_type": contact.contact_type.value,
            "contact_anchor_world": tuple(contact.world_position),
            "rig_locked_anchor_world": tuple(lock["contact_world"]),
        }
        if limb not in expected:
            expected[limb] = identity
        require("V03", identity == expected[limb], f"{limb} changed lock anchor or identity at frame {frame}")
        recorded[limb] = {
            **identity,
            "lifecycle": contact.lifecycle.value,
            "normal_world": contact.world_normal,
            "body_local_anchor": contact.body_local_anchor,
            "geometry": compliance,
            "friction_static": contact.friction_coeff_static,
            "friction_dynamic": contact.friction_coeff_dynamic,
        }
    return recorded


# [INTRODUCED 2026-11-29T20:43:42+08:00]
# TASK: 7D-5
# FUNCTION: validate_progress
# PURPOSE: Verify causal publication, timestep, and call counts.
# REASON: Distinguish bootstrap and production feedback frames.
def validate_progress(bridge, result, planned, previous, observations):
    pose = result.body_motion_state.pose
    frame = planned.frame
    time = planned.time_seconds
    require("V01", result.success and result.frame == frame and pose.frame == frame
            and bridge._last_frame == frame and pose.time_sec == time
            and bridge._last_time_sec == time,
            f"Frame {frame} did not publish the planned time and measured pose")
    require("V01", planned.dt == DT and ((previous is None and frame == 1) or (
        previous is not None and frame == previous.frame + 1
        and math.isclose(time - previous.body_motion_state.pose.time_sec, DT, rel_tol=0, abs_tol=1e-9)
    )), f"Frame {frame} violated the fixed timestep or commit order")
    # [INTRODUCED 2026-11-29T21:44:58+08:00]
    # TASK: 7D-5 FIX-1
    # FUNCTION: validate_progress
    # PURPOSE: Verify that the committed source retains its original interval telemetry.
    # REASON: Keep the scene acceptance check aligned with the existing source owner.
    body, state, _, inertia, interval = bridge._last_dynamics_source
    require("V01", body is result.body_motion_state and state is result.dynamics_feedback_state
            and inertia is result.inertia_state and interval is result.dynamics_telemetry
            and bridge.kinematics_tracker._history[-1] is body
            and state.timestamp == time,
            f"Frame {frame} did not publish the same actual Tracker, inertia and dynamics source")
    bootstrap = previous is None
    require("V01", result.dynamics_bootstrap is bootstrap, f"Unexpected bootstrap at frame {frame}")
    trace = result.dynamics_telemetry
    if bootstrap:
        require("V01", trace is None and result.articulated_coordination is None,
                "Bootstrap must publish actual measurements without a prediction")
    else:
        require("V01", trace is not None and trace.state_current is previous.dynamics_feedback_state
                and observations["prediction"]["source"] is previous.dynamics_feedback_state
                and state is not trace.state_next and trace.state_advanced,
                f"Frame {frame} did not advance from the previous actual feedback")
    counts = {name: row["count"] for name, row in observations.items()}
    require("V02", counts == {"WBC": 1, "prediction": int(not bootstrap), "coordination": int(not bootstrap)},
            f"Unexpected calls at frame {frame}: {counts}")
    return counts


# [INTRODUCED 2026-11-29T20:43:42+08:00]
# TASK: 7D-5
# FUNCTION: validate_tracking
# PURPOSE: Check actual endpoint, ROM and dynamic tracking.
# REASON: Reuse the established acceptance limits.
def validate_tracking(result):
    wbc = result.wbc_result
    frame = result.frame
    require("V05", wbc.rom_validation.is_valid and not result.rom_violations and not wbc.has_rom_violation,
            f"Measured ROM failed at frame {frame}")
    errors = {}
    for limb, endpoint in wbc.end_effectors.items():
        if endpoint.enabled:
            errors[limb] = endpoint.position_error_m
            require("V05", math.isfinite(endpoint.position_error_m) and endpoint.position_error_m <= 0.005,
                    f"{limb} exceeded the WBC position contract at frame {frame}")
    if not result.dynamics_bootstrap:
        evidence = result.articulated_coordination
        require("V05", evidence is not None and evidence["candidate_rom_valid"]
                and evidence["actual_tracking_satisfied"], f"Coordination was not admitted at frame {frame}")
        # [INTRODUCED 2026-11-29T22:07:08+08:00]
        # TASK: 7D-5 FIX-2
        # FUNCTION: validate_tracking
        # PURPOSE: Check executed feet and measured joint evidence for each coordinated frame.
        # REASON: Preserve the existing scene, motion waveform and physical acceptance criteria.
        for limb in ("foot_L", "foot_R"):
            command = evidence["ik_controller_targets"][limb]
            actual = evidence["actual_ik_controls"][limb]
            pose = result.body_motion_state.pose
            require("V05", command["mode"] == "NATIVE_TWO_BONE_IK"
                    and command["pole_world_xyz"] is not None
                    and math.dist(actual["controller_pole_world_xyz"], command["pole_world_xyz"]) <= 1e-5
                    and actual["actual_endpoint_world_xyz"] == tuple(pose.end_effectors[limb]),
                    f"{limb} did not execute its admitted native controls at frame {frame}")
            joints = command["candidate_joint_rotations_rad"]
            require("V05", set(joints) == set(actual["actual_joint_quaternions"])
                    == set(actual["candidate_joint_rotation_error_rad"])
                    and len(joints) == 3
                    and all(math.isfinite(value) for value in actual["candidate_joint_rotation_error_rad"].values()),
                    f"{limb} lacks evaluated candidate-to-actual joint evidence at frame {frame}")
        # [INTRODUCED 2026-11-29T22:23:51+08:00]
        # TASK: 7D-5 FIX-2
        # FUNCTION: validate_tracking
        # PURPOSE: Verify finite measured joint and hinge errors meet articulated precommit limits.
        # REASON: Check every active native IK limb without altering the scene or its trajectory.
        for limb, actual in evidence["actual_ik_controls"].items():
            require("V05", all(math.isfinite(error) and error <= math.radians(1.0)
                               for error in actual["candidate_joint_rotation_error_rad"].values()),
                    f"{limb} exceeded the joint rotation contract at frame {frame}")
            hinge_error = actual["candidate_hinge_error_m"]
            require("V05", math.isfinite(hinge_error) and hinge_error <= 0.005,
                    f"{limb} exceeded the hinge position contract at frame {frame}")
        displacement = evidence["actual_com_displacement_error"]
        momentum = evidence["actual_angular_momentum_interval_error"]
        limit = max(0.1, 0.1 * math.hypot(*evidence["target_average_angular_momentum"]))
        require("V05", math.isfinite(displacement) and displacement <= 0.005
                and math.isfinite(momentum) and momentum <= limit,
                f"Measured CoM or midpoint angular momentum failed at frame {frame}")
    return errors


# [INTRODUCED 2026-11-29T20:43:42+08:00]
# TASK: 7D-5
# FUNCTION: verify_curves
# PURPOSE: Audit the required production FCurve channels.
# REASON: Verify exact keyed coverage of all committed frames.
def verify_curves(armature, root, frames):
    targets = [(root, "location", 3), (root, "rotation_quaternion", 4)]
    for name in ("pelvis", "spine", "upper_arm.L", "upper_arm.R"):
        bone = armature.pose.bones[name]
        targets.extend((armature, bone.path_from_id(prop), 3) for prop in ("location", "rotation_euler"))
    for side in ("L", "R"):
        for name in (IK_TARGET_NAMES[side], POLE_TARGET_NAMES[side]):
            controller = bpy.data.objects.get(name)
            require("V06", controller is not None, f"Missing production controller {name}")
            targets.extend((controller, prop, 3) for prop in ("location", "rotation_euler"))
        for name, constraint in ((f"forearm.{side}", ARM_IK_CONSTRAINT_NAMES[side]),
                                 (f"hand.{side}", HAND_ROT_CONSTRAINT_NAMES[side])):
            owner = armature.pose.bones[name].constraints[constraint]
            targets.append((armature, owner.path_from_id("influence"), 1))

    by_object = {}
    for obj, _, _ in targets:
        if obj.name in by_object:
            continue
        animation = obj.animation_data
        require("V06", animation is not None and animation.action is not None and animation.action_slot is not None,
                f"Missing animation slot for {obj.name}")
        curves = {}
        for layer in animation.action.layers:
            for strip in layer.strips:
                channelbag = strip.channelbag(animation.action_slot)
                if channelbag is not None:
                    for curve in channelbag.fcurves:
                        channel = (curve.data_path, curve.array_index)
                        require("V06", channel not in curves, f"Duplicate {obj.name} channel {channel}")
                        curves[channel] = tuple(sorted(float(key.co.x) for key in curve.keyframe_points))
        by_object[obj.name] = curves

    root_curves = by_object[root.name]
    require("V06", not any(path == "rotation_euler" for path, _ in root_curves),
            "Root must retain only quaternion rotation animation")
    audited = {}
    for obj, path, size in targets:
        curves = by_object[obj.name]
        for i in range(size):
            actual = curves.get((path, i))
            require("V06", actual == frames, f"{obj.name}:{path}[{i}] has unexpected keyframes: {actual}")
        audited[f"{obj.name}:{path}"] = {
            "components": size, "frame_count_per_component": len(frames),
            "first_frame": frames[0], "last_frame": frames[-1],
        }
    return audited


# [INTRODUCED 2026-11-29T20:43:42+08:00]
# TASK: 7D-5
# FUNCTION: animation_range
# PURPOSE: Measure the recorded Root animation frame range.
# REASON: Report partial keyframe writes separately from committed frames.
def animation_range(root):
    if root is None or root.animation_data is None:
        return None
    animation = root.animation_data
    if animation.action is None or animation.action_slot is None:
        return None
    keyed_frames = []
    for layer in animation.action.layers:
        for strip in layer.strips:
            channelbag = strip.channelbag(animation.action_slot)
            if channelbag is not None:
                keyed_frames.extend(float(key.co.x) for curve in channelbag.fcurves for key in curve.keyframe_points)
    return [min(keyed_frames), max(keyed_frames)] if keyed_frames else None


# [INTRODUCED 2026-11-29T20:43:42+08:00]
# TASK: 7D-5
# FUNCTION: compare_reopened_pose
# PURPOSE: Compare reopened scene transforms to generation snapshots.
# REASON: Prove keyframe reevaluation reproduces the actual animation.
def compare_reopened_pose(armature, root, snapshot, frame):
    checks = {
        "root_position_m": math.dist(root.matrix_world.translation, snapshot.root_position),
        "root_rotation_rad": rotation_distance(root.matrix_world.to_quaternion(), snapshot.root_orientation_quat),
    }
    for name in REOPEN_BONES:
        actual = armature.matrix_world @ armature.pose.bones[name].matrix
        earlier = Matrix(snapshot.bone_world_matrices[name])
        checks[f"{name}_position_m"] = math.dist(actual.translation, earlier.translation)
        checks[f"{name}_rotation_rad"] = rotation_distance(actual.to_quaternion(), earlier.to_quaternion())
    for side in ("L", "R"):
        actual = armature.matrix_world @ armature.pose.bones[f"shin.{side}"].tail
        checks[f"foot_{side}_ankle_position_m"] = math.dist(actual, snapshot.end_effectors[f"foot_{side}"])
    for name, value in checks.items():
        limit = REOPEN_ANGLE_TOLERANCE_RAD if name.endswith("_rad") else REOPEN_POSITION_TOLERANCE_M
        require("V06", math.isfinite(value) and value <= limit, f"Reopened frame {frame} differs at {name}: {value}")
    return checks


# [INTRODUCED 2026-11-29T20:43:42+08:00]
# TASK: 7D-5
# FUNCTION: verify
# PURPOSE: Run one fixed scene sequence and preserve actual evidence.
# REASON: Perform independent 7D-5 acceptance without another control path.
# [INTRODUCED 2026-11-30T14:58:43+08:00]
# TASK: 7D-5
# FUNCTION: verify
# PURPOSE: Expose opt-in friction for the existing scene experiment.
# REASON: Keep the historical verification mode as the default.
def verify(*, enable_environment_friction: bool = False):
    outcomes = {f"V{i:02}": {"status": "NOT_COMPLETED"} for i in range(1, 7)}
    telemetry = []
    committed = []
    reopened = {"status": "NOT_RUN", "frames": {}}
    status = "FAIL"
    details = None
    frame = None
    attempted = None
    bridge = None
    observations = None
    scene_range = None
    root = None
    try:
        require("SETUP", bpy.app.version_string == "5.1.1" and bpy.app.build_hash == b"b70da489d7f4",
                f"Unexpected Blender build: {bpy.app.version_string}, {bpy.app.build_hash!r}")
        require("SETUP", Path(PLAYGROUND_BLEND).stat().st_size == 234436 and _sha256_file(PLAYGROUND_BLEND) == SOURCE_SHA,
                "Frozen playground source differs")
        require("SETUP", not SCENE_PATH.exists(), "The new scene output path already exists")
        rig = _prepare_controlled_playground_scene()
        # [INTRODUCED 2026-11-30T14:58:43+08:00]
        # TASK: 7D-5
        # FUNCTION: verify
        # PURPOSE: Initialize queried floor friction in memory and refresh the adapter.
        # REASON: Keep the frozen source blend intact.
        if enable_environment_friction:
            bpy.data.objects["Surface_FlatGround"]["friction_coeff"] = 0.65
            bpy.context.view_layer.update()
            rig["query"].mesh_adapter.refresh(force=True)
        arm, root, cfg = rig["armature"], rig["root"], rig["config"]
        require("SETUP", sum(obj.type == "ARMATURE" for obj in bpy.context.scene.objects) == 1,
                "The source scene must contain exactly one actual armature")
        require("SETUP", cfg.fps == FPS, f"Unexpected production frame rate {cfg.fps}")
        root.location = (0.0, -8.0, 0.0)
        bpy.context.view_layer.update()
        _clear_existing_animation_data(arm)
        dynamics = ClosedLoopControllerConfig()
        require("SETUP", dynamics.gravity_acceleration_world == (0.0, 0.0, -9.81), "Unexpected default gravity")
        bridge = KinematicBridgeExecutor(
            armature_obj=arm, root_obj=root, environment=rig["query"], default_fps=cfg.fps,
            dynamics_config=dynamics, enable_articulated_coordination=True,
            enable_environment_friction=enable_environment_friction,
        )
        scene = bpy.context.scene
        scene.render.fps = FPS
        scene.render.fps_base = 1.0
        scene.frame_start, scene.frame_end = FRAMES[0], FRAMES[-1]
        previous = None
        anchors = {}
        observations = {name: {"count": 0} for name in ("WBC", "prediction", "coordination")}
        with (
            patch.object(bridge.controller, "execute_frame",
                         side_effect=observe_call("WBC", bridge.controller.execute_frame, observations)),
            patch.object(bridge_module, "step_closed_loop_dynamics",
                         side_effect=observe_call("prediction", bridge_module.step_closed_loop_dynamics, observations)),
            patch.object(bridge_module, "coordinate_articulated_planned_pose",
                         side_effect=observe_call("coordination", bridge_module.coordinate_articulated_planned_pose, observations)),
        ):
            for frame in FRAMES:
                for observation in observations.values():
                    observation.clear()
                    observation["count"] = 0
                planned = planned_frame(frame)
                attempted = {"frame": frame, "planned": planned, "committed": False,
                             "gravity_world_mps2": dynamics.gravity_acceleration_world}
                telemetry.append(attempted)
                result = bridge.execute_frame(planned, keyframe=True)
                if bridge._last_frame == frame:
                    committed.append(frame)
                    attempted["committed"] = True
                attempted.update(
                    actual_pose=result.body_motion_state.pose,
                    actual_kinematics=result.body_motion_state.velocity,
                    actual_inertia=result.inertia_state,
                    actual_dynamics_feedback=feedback_json(result.dynamics_feedback_state),
                    dynamics_prediction=result.dynamics_telemetry.to_dict() if result.dynamics_telemetry else None,
                    dynamics_motion_target=result.dynamics_motion_target,
                    articulated_coordination=result.articulated_coordination,
                    actual_end_effectors=result.wbc_result.end_effectors,
                    actual_rom_violations=result.rom_violations,
                    bootstrap=result.dynamics_bootstrap,
                )
                attempted["calls"] = validate_progress(bridge, result, planned, previous, observations)
                attempted["effective_contacts"] = record_contacts(arm, result, anchors)
                attempted["actual_endpoint_errors_m"] = validate_tracking(result)
                previous = result
                print(f"7D-5: committed frame {frame}/{FRAMES[-1]}", flush=True)
            attempted = None
        require("V01", tuple(committed) == FRAMES, "Incomplete frame sequence")
        outcomes["V01"] = {"status": "PASS", "committed_frames": len(committed), "bootstrap": 1,
                           "actual_feedback_steps": len(committed) - 1, "dt": DT, "duration_s": 4.0}
        outcomes["V02"] = {"status": "PASS", "WBC": 97, "prediction": 96, "coordination": 96}
        outcomes["V03"] = {"status": "PASS", "initial_and_final_locks": anchors, "validated_frames": 97}
        outcomes["V05"] = {"status": "PASS", "validated_coordination_frames": 96,
                           "contact_force_semantics": "Actual forces reported by the existing dynamics-step solver."}
        spans = trajectory_spans(telemetry)
        outcomes["V04"]["measurements"] = spans
        s = spans["local_rotation_spans_deg"]
        require("V04", all(s[name] >= 1.0 for name in ("shin.L", "shin.R", "spine"))
                and all(s[name] >= 3.0 for name in ("upper_arm.L", "upper_arm.R"))
                and spans["com_vertical_span_m"] >= 0.02 and spans["pelvis_displacement_span_m"] > 0.0,
                f"Measured participation below minimum: {spans}")
        outcomes["V04"]["status"] = "PASS"

        keyframes = verify_curves(arm, root, FRAMES)
        outcomes["V06"]["generated_channels"] = keyframes
        expected = {frame: telemetry[frame - 1]["actual_pose"] for frame in REOPEN_FRAMES}
        arm_name, root_name = arm.name, root.name
        scene_range = [scene.frame_start, scene.frame_end]
        scene.frame_set(1)
        focus = Vector((0.0, -8.0, 0.8))
        for screen in bpy.data.screens:
            for area in screen.areas:
                if area.type == "VIEW_3D":
                    viewport = area.spaces.active.region_3d
                    if viewport is not None:
                        viewport.view_location = focus
                        viewport.view_rotation = Vector((-3.0, 5.5, -2.2)).to_track_quat("-Z", "Y")
                        viewport.view_distance = 4.0

        SCENE_PATH.parent.mkdir(parents=True, exist_ok=True)
        require("V06", "FINISHED" in bpy.ops.wm.save_as_mainfile(filepath=str(SCENE_PATH)), "Could not save scene")
        require("V06", "FINISHED" in bpy.ops.wm.open_mainfile(filepath=str(SCENE_PATH)), "Could not reopen scene")
        reopened["status"] = "IN_PROGRESS"
        scene = bpy.context.scene
        require("V06", (scene.frame_start, scene.frame_end, scene.frame_current) == (1, 97, 1),
                "The reopened file must default to frame 1 on timeline 1–97")
        arm, root = bpy.data.objects[arm_name], bpy.data.objects[root_name]
        reopened["channels"] = verify_curves(arm, root, FRAMES)
        reopened["position_tolerance_m"] = REOPEN_POSITION_TOLERANCE_M
        reopened["rotation_tolerance_rad"] = REOPEN_ANGLE_TOLERANCE_RAD
        for marker in REOPEN_FRAMES:
            scene.frame_set(marker)
            bpy.context.view_layer.update()
            reopened["frames"][marker] = compare_reopened_pose(arm, root, expected[marker], marker)
        scene.frame_set(1)
        reopened["status"] = "PASS"
        outcomes["V06"]["status"] = "PASS"
        status = AUTOMATED_PASS
    except Exception as exc:
        trace = traceback.format_exc()
        gate = str(exc).split(":", 1)[0]
        if gate not in outcomes and attempted is not None:
            gate = "V01"
        if gate in outcomes:
            outcomes[gate].update(status="FAIL", reason=str(exc), frame=frame if attempted is not None else None)
        if reopened["status"] == "IN_PROGRESS":
            reopened["status"] = "FAIL"
        details = {"gate": gate, "frame": frame if attempted is not None else None,
                   "exception": str(exc), "traceback": trace}
        if attempted is not None:
            attempted["failure"] = details
            attempted["calls"] = {name: value["count"] for name, value in observations.items()}
            prediction = observations["prediction"].get("result")
            if prediction is not None:
                attempted["dynamics_prediction"] = prediction.to_dict()
            coordination = observations["coordination"].get("result")
            if coordination is not None and attempted.get("articulated_coordination") is None:
                attempted["candidate_coordination_before_failure"] = coordination[1]
        print(trace, file=sys.stderr, flush=True)
        raise
    finally:
        if telemetry and "measurements" not in outcomes["V04"]:
            available = [row for row in telemetry if row["committed"] and "actual_pose" in row]
            outcomes["V04"]["partial_measurements"] = trajectory_spans(available)
        last_committed = bridge._last_frame if bridge is not None else None
        actual_range = [committed[0], committed[-1]] if committed else None
        artifact_exists = SCENE_PATH.is_file()
        write_json("frame_telemetry.json", {"attempted_frames": len(telemetry), "frames": telemetry})
        write_json("acceptance_results.json", {
            "status": status, "checks": outcomes, "attempted_frames": len(telemetry),
            "committed_frames": len(committed), "last_committed_frame": last_committed,
            "failure": details, "reopen": reopened,
        })
        write_json("scene_manifest.json", {
            "status": status,
            "scene_path": SCENE_RELATIVE if artifact_exists else None,
            "isolated_scene_path": str(SCENE_PATH) if artifact_exists else None,
            "size_bytes": SCENE_PATH.stat().st_size if artifact_exists else None,
            "sha256": _sha256_file(str(SCENE_PATH)) if artifact_exists else None,
            "generated": artifact_exists, "actual_committed_frames": len(committed),
            "actual_animation_range": animation_range(root), "committed_frame_range": actual_range,
            "saved_scene_frame_range": scene_range,
            "checks": outcomes, "reopen": reopened,
        })


# [INTRODUCED 2026-11-30T14:58:43+08:00]
# TASK: 7D-5
# FUNCTION: verify
# PURPOSE: Allow explicit --environment-friction in Blender script arguments.
# REASON: Preserve existing invocation behavior without the flag.
if __name__ == "__main__":
    script_args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    verify(enable_environment_friction="--environment-friction" in script_args)
