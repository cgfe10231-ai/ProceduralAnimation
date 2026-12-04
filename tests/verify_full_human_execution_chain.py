"""Run the production human chain in a fresh background Blender process.

blender --background --factory-startup --python-exit-code 1 --python
tests/verify_full_human_execution_chain.py -- --mode <quick|full> --output <new-evidence-directory>
"""
from __future__ import annotations

import argparse
import ast
from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import fields, is_dataclass
from enum import Enum
import json
import math
from pathlib import Path
import subprocess
import sys
import traceback

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import bpy
from mathutils import Euler, Matrix, Quaternion
import numpy as np

from src.character.builder import build_character, character_start_location
from src.config import PipelineConfig
from src.motion import kinematic_bridge as bridge
from src.motion.body_kinematics import relative_angular_velocity
from src.motion.closed_loop_dynamics import ClosedLoopControllerConfig
from src.motion.contact_model import ContactType
from src.motion.framework import (
    ActionExecutionResult, MotionAction, MotionMode, MotionPlanner, MotionRuntimeContext,
    MotionState, create_initial_motion_state,
)
from src.motion.joint_limits import (
    ROM_CANDIDATE_TOLERANCE_RAD,
    ROM_MEASUREMENT_TOLERANCE_DEG,
    ROM_NONINDEPENDENT_MEASUREMENT_SLACK_DEG,
)
from src.motion.kinematic_bridge import BridgeExecutionResult, KinematicPlannedPose, PlannedFootTarget, PlannedHandTarget
from src.motion.whole_body_controller import WholeBodyController
from src.rig.builder import bind_character_to_rig, build_rig
from src.rig.ik import ANKLE_REST_Z
from src.scene.blender_mesh_query_adapter import BlenderMeshEnvironmentAdapter
from src.scene.environment_query import DynamicsEnvironmentQuery


FROZEN_SHA = "3aeeaa79cb9d5b674ac2805dad4f11887c506abd"
TASK = "人体完整执行链通用一致性验证"
PRODUCTION_TOLERANCES = {
    "coordinator_com_displacement_m": 1e-6,
    "coordinator_angular_momentum_integral_kg_m2": 1e-5,
    "coordinator_native_hinge_axis_rad": 1e-7,
    "coordinator_limb_anchor_or_endpoint_m": 1e-5,
    "coordinator_limb_rotation_rad": 1e-5,
    "coordinator_limb_pole_plane_m": 1e-5,
    "rom_candidate_tolerance_rad": ROM_CANDIDATE_TOLERANCE_RAD,
    "rom_measurement_tolerance_deg": ROM_MEASUREMENT_TOLERANCE_DEG,
    "rom_nonindependent_slack_deg": ROM_NONINDEPENDENT_MEASUREMENT_SLACK_DEG,
    "wbc_end_effector_position_m": 0.005,
    "wbc_end_effector_rotation_deg": 1.0,
    "candidate_vs_measured_pose_position_m": 0.005,
    "candidate_vs_measured_pose_rotation_deg": 1.0,
    "sustained_contact_anchor_m": 1e-5,
    "dynamics_com_displacement_m": 0.005,
    "dynamics_interval_angular_momentum_min_kg_m2_s": 0.1,
}


# [INTRODUCED 2026-12-04T16:48:59+08:00] TASK: 人体完整执行链通用一致性验证 / serialize: detach telemetry to preserve the actual evidence.
def serialize(value):
    if isinstance(value, Enum):
        return serialize(value.value)
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if is_dataclass(value):
        return {field.name: serialize(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, Mapping):
        return {str(key): serialize(item) for key, item in value.items()}
    if isinstance(value, np.generic):
        return serialize(value.item())
    if isinstance(value, (list, tuple, set, np.ndarray, Matrix, Quaternion)):
        return [serialize(item) for item in value]
    if isinstance(value, bpy.types.bpy_struct):
        return {"name": getattr(value, "name", None), "type": type(value).__name__, "pointer": value.as_pointer()}
    if hasattr(value, "__iter__"):
        return [serialize(item) for item in value]
    return {"type": type(value).__name__, "representation": repr(value)}


# [INTRODUCED 2026-12-04T16:48:59+08:00] TASK: 人体完整执行链通用一致性验证 / emit: retain incremental evidence without obscuring failures.
def emit(stream, value):
    stream.write(json.dumps(serialize(value), ensure_ascii=False, allow_nan=False) + "\n")
    stream.flush()


# [INTRODUCED 2026-12-04T16:48:59+08:00] TASK: 人体完整执行链通用一致性验证 / prepare_cases: keep numerical inputs separate from generic execution and checks.
def prepare_cases(config, mode="full"):
    x, y, z = character_start_location(config)
    fps = config.fps
    # Each row declares Root forward/vertical offsets, three Euler angles, an axial
    # amplitude, a foot lift and actual contact *intent* for each side.
    supported = (
        (0, 0, (0, 0, 0), 0, 0, True, True),
        (0.001, 0, (0.08, 0.04, 0.08), 0.20, 0, True, True),
        (0.003, 0, (0.12, 0.05, 0.12), 0.30, 0, True, True),
        (0.004, 0, (0.15, 0.07, 0.15), 0.40, 0.004, True, False),
        (0.005, 0, (0.15, 0.08, 0.20), 0.45, 0.010, True, False),
        (0.005, 0, (0.11, 0.06, 0.15), 0.30, 0.004, True, False),
        (0.004, 0, (0.08, 0.04, 0.10), 0.20, 0, True, True),
        (0.003, 0, (0, 0, 0), 0, 0, True, True),
    )
    # Separate suspended initial configuration with stationary initial velocity.
    # The small subsequent descent is free-fall intent. Actual contacts and load
    # are exclusively established by the production chain.
    suspended = tuple((0, -0.5 * 9.81 * (n / fps) ** 2, (0, 0, 0), 0.12 * n, 0, False, False)
                      for n in range(4))
    cases = []
    for name, rows, split, height, width_slope in (
        ("parameter_set_1", supported, 4, 0, 0.008),
        ("parameter_set_2", suspended, 2, 0.095, 0),
    ):
        surface = {
            "name": f"{name}_surface",
            "vertices": [(x + dx, y + dy, z + width_slope * max(dx, 0))
                         for dx, dy in ((-2, -2), (0, -2), (2, -2), (-2, 2), (0, 2), (2, 2))],
            "faces": [(0, 1, 4, 3), (1, 2, 5, 4)],
        }
        initial = create_initial_motion_state(config, position=(x, y, z + height))
        plans = []
        for i, (advance, dz, euler_deg, bend, lift, left, right) in enumerate(rows):
            targets = []
            for signed_x, enabled, foot_lift in ((-0.11, left, 0), (0.11, right, lift)):
                ground = z + width_slope * max(signed_x, 0)
                ankle_z = (ground if enabled else z + height + dz) + ANKLE_REST_Z + foot_lift
                targets.append(PlannedFootTarget(
                    (x + signed_x, y, ankle_z),
                    contact_intent=enabled,
                    is_locked=enabled,
                    surface_id=surface["name"],
                    contact_type=ContactType.UNILATERAL if enabled else ContactType.FREE,
                    contact_anchor_reference_world_xyz=(x + signed_x, y, ground) if enabled else None,
                ))
            # With FK the hands may leave endpoint position unspecified. The
            # supported input also requests a legal native hand target on later
            # frames using a small offset from neutral limb geometry.
            hand = (
                PlannedHandTarget((x + 0.24, y + 0.02, z + height + 0.98), enabled=True)
                if i >= split and height == 0 else PlannedHandTarget(None)
            )
            plans.append(KinematicPlannedPose(
                initial.frame + i, initial.time_sec + i / fps, (x, y + advance, z + height + dz),
                motion_mode=MotionMode.IDLE, dt=1 / fps,
                root_orientation_quat_world=tuple(Euler(tuple(math.radians(a) for a in euler_deg)).to_quaternion()),
                pelvis_location=(0, 0, -0.001 * bend),
                pelvis_rotation_deg=(bend, 0, 0), spine_rotation_deg=(bend, 0, 0),
                neck_rotation_deg=(0, bend, 0), head_rotation_deg=(0, 0, bend),
                foot_L=targets[0], foot_R=targets[1],
                hand_L=PlannedHandTarget(None), hand_R=hand,
                fk_joint_rotations_deg={"upper_arm.L": (bend, 0, 0), "upper_arm.R": (-bend, 0, 0)},
                is_flight=not (left or right),
            ))
        cases.append({
            "id": name, "initial": initial, "surface": surface, "segments": (plans[:split], plans[split:]),
            "dynamics": ClosedLoopControllerConfig(dt=1 / fps),
        })
    if mode == "full":
        return cases
    if mode != "quick":
        raise ValueError(f"Unsupported verification mode: {mode!r}")

    param1, param2 = cases
    flat_vertices = [(x + dx, y + dy, z) for dx, dy in ((-2, -2), (0, -2), (2, -2), (-2, 2), (0, 2), (2, 2))]
    flat_faces = [(0, 1, 4, 3), (1, 2, 5, 4)]
    identity_quat = tuple(Euler((0.0, 0.0, 0.0)).to_quaternion())

    q01_surface = {"name": "Q01_surface", "vertices": list(flat_vertices), "faces": list(flat_faces)}
    q01_initial = create_initial_motion_state(config, position=(x, y, z))
    q01_plans = [
        KinematicPlannedPose(
            q01_initial.frame + i, q01_initial.time_sec + i / fps, (x, y, z),
            motion_mode=MotionMode.IDLE, dt=1 / fps,
            root_orientation_quat_world=identity_quat,
            pelvis_location=(0.0, 0.0, 0.0),
            pelvis_rotation_deg=(0.0, 0.0, 0.0), spine_rotation_deg=(0.0, 0.0, 0.0),
            neck_rotation_deg=(0.0, 0.0, 0.0), head_rotation_deg=(0.0, 0.0, 0.0),
            foot_L=PlannedFootTarget(
                (x - 0.11, y, z + ANKLE_REST_Z), contact_intent=True, is_locked=True,
                surface_id=q01_surface["name"], contact_type=ContactType.UNILATERAL,
                contact_anchor_reference_world_xyz=(x - 0.11, y, z),
            ),
            foot_R=PlannedFootTarget(
                (x + 0.11, y, z + ANKLE_REST_Z), contact_intent=True, is_locked=True,
                surface_id=q01_surface["name"], contact_type=ContactType.UNILATERAL,
                contact_anchor_reference_world_xyz=(x + 0.11, y, z),
            ),
            hand_L=PlannedHandTarget(None), hand_R=PlannedHandTarget(None),
            fk_joint_rotations_deg={"upper_arm.L": (0.0, 0.0, 0.0), "upper_arm.R": (0.0, 0.0, 0.0)},
            is_flight=False,
        )
        for i in range(2)
    ]

    q04_surface = {"name": "Q04_surface", "vertices": list(flat_vertices), "faces": list(flat_faces)}
    q04_initial = create_initial_motion_state(config, position=(x, y, z))
    q04_plans = [
        KinematicPlannedPose(
            q04_initial.frame + i, q04_initial.time_sec + i / fps,
            (x - 0.02, y, z - 0.015 - 0.001 * i),
            motion_mode=MotionMode.IDLE, dt=1 / fps,
            root_orientation_quat_world=tuple(Euler((0.0, math.radians(-0.2 * (i + 1)), 0.0)).to_quaternion()),
            pelvis_location=(0.0, 0.0, -0.001 * (i + 1)),
            pelvis_rotation_deg=(0.2 * (i + 1), 0.0, 0.0), spine_rotation_deg=(0.2 * (i + 1), 0.0, 0.0),
            neck_rotation_deg=(0.0, 0.2 * (i + 1), 0.0), head_rotation_deg=(0.0, 0.0, 0.2 * (i + 1)),
            foot_L=PlannedFootTarget(
                (x - 0.11, y, z + ANKLE_REST_Z), contact_intent=True, is_locked=True,
                surface_id=q04_surface["name"], contact_type=ContactType.UNILATERAL,
                contact_anchor_reference_world_xyz=(x - 0.11, y, z),
            ),
            foot_R=PlannedFootTarget(
                (x + 0.11, y + 0.01 * (i + 1), z + ANKLE_REST_Z + 0.02 + 0.01 * i),
                contact_intent=False, is_locked=False,
                surface_id=q04_surface["name"], contact_type=ContactType.FREE,
                contact_anchor_reference_world_xyz=None,
            ),
            hand_L=PlannedHandTarget(None), hand_R=PlannedHandTarget(None),
            fk_joint_rotations_deg={
                "upper_arm.L": (3.0 * (i + 1), 0.0, 2.0),
                "upper_arm.R": (-3.0 * (i + 1), 0.0, -2.0),
            },
            is_flight=False,
        )
        for i in range(3)
    ]

    q06_surface = {"name": "Q06_surface", "vertices": list(flat_vertices), "faces": list(flat_faces)}
    q06_initial = create_initial_motion_state(config, position=(x, y, z))
    q06_plans = [
        KinematicPlannedPose(
            q06_initial.frame + i, q06_initial.time_sec + i / fps,
            (x, y, z - 0.005 * (i + 1)),
            motion_mode=MotionMode.IDLE, dt=1 / fps,
            root_orientation_quat_world=identity_quat,
            pelvis_location=(0.0, 0.0, 0.0),
            pelvis_rotation_deg=(0.0, 0.0, 0.0), spine_rotation_deg=(0.0, 0.0, 0.0),
            neck_rotation_deg=(0.0, 0.0, 0.0), head_rotation_deg=(0.0, 0.0, 0.0),
            foot_L=PlannedFootTarget(
                (x - 0.11, y, z + ANKLE_REST_Z), contact_intent=True, is_locked=True,
                surface_id=q06_surface["name"], contact_type=ContactType.UNILATERAL,
                contact_anchor_reference_world_xyz=(x - 0.11, y, z),
            ),
            foot_R=PlannedFootTarget(
                (x + 0.11, y, z + ANKLE_REST_Z), contact_intent=True, is_locked=True,
                surface_id=q06_surface["name"], contact_type=ContactType.UNILATERAL,
                contact_anchor_reference_world_xyz=(x + 0.11, y, z),
            ),
            hand_L=PlannedHandTarget(None), hand_R=PlannedHandTarget(None),
            fk_joint_rotations_deg={
                "shoulder.L": (2.0 * (i + 1), 0.0, -2.0 * (i + 1)),
                "upper_arm.L": (8.0 * (i + 1), 4.0 * (i + 1), 5.0 * (i + 1)),
                "forearm.L": (10.0 * (i + 1), 5.0 * (i + 1), 0.0),
                "hand.L": (4.0 * (i + 1), 2.0 * (i + 1), 3.0 * (i + 1)),
                "shoulder.R": (2.0 * (i + 1), 0.0, 2.0 * (i + 1)),
                "upper_arm.R": (-6.0 * (i + 1), -4.0 * (i + 1), -5.0 * (i + 1)),
                "forearm.R": (8.0 * (i + 1), -5.0 * (i + 1), 0.0),
                "hand.R": (-4.0 * (i + 1), -2.0 * (i + 1), -3.0 * (i + 1)),
            },
            is_flight=False,
        )
        for i in range(3)
    ]

    q07_surface = {"name": "Q07_surface", "vertices": list(flat_vertices), "faces": list(flat_faces)}
    q07_initial = create_initial_motion_state(config, position=(x, y, z))
    q07_plans = [
        KinematicPlannedPose(
            q07_initial.frame + i, q07_initial.time_sec + i / fps,
            (x, y, z - 0.005 * (i + 1)),
            motion_mode=MotionMode.IDLE, dt=1 / fps,
            root_orientation_quat_world=identity_quat,
            pelvis_location=(0.0, 0.0, 0.0),
            pelvis_rotation_deg=(0.0, 0.0, 0.0), spine_rotation_deg=(0.0, 0.0, 0.0),
            neck_rotation_deg=(0.0, 0.0, 0.0), head_rotation_deg=(0.0, 0.0, 0.0),
            foot_L=PlannedFootTarget(
                (x - 0.11, y, z + ANKLE_REST_Z), contact_intent=True, is_locked=True,
                surface_id=q07_surface["name"], contact_type=ContactType.UNILATERAL,
                contact_anchor_reference_world_xyz=(x - 0.11, y, z),
            ),
            foot_R=PlannedFootTarget(
                (x + 0.11, y, z + ANKLE_REST_Z), contact_intent=True, is_locked=True,
                surface_id=q07_surface["name"], contact_type=ContactType.UNILATERAL,
                contact_anchor_reference_world_xyz=(x + 0.11, y, z),
            ),
            hand_L=PlannedHandTarget(None),
            hand_R=PlannedHandTarget((x + 0.24, y + 0.05 + 0.03 * i, z + 1.00 + 0.02 * i), enabled=True),
            fk_joint_rotations_deg={
                "upper_arm.L": (5.0 * (i + 1), 0.0, 2.0 * (i + 1)),
                "forearm.L": (6.0 * (i + 1), 0.0, 0.0),
            },
            is_flight=False,
        )
        for i in range(3)
    ]

    q08_surface = {"name": "Q08_surface", "vertices": list(flat_vertices), "faces": list(flat_faces)}
    q08_initial = create_initial_motion_state(config, position=(x, y, z))
    q08_plans = [
        KinematicPlannedPose(
            q08_initial.frame + i, q08_initial.time_sec + i / fps,
            (x, y + 0.001 * i, z - 0.004 * i),
            motion_mode=MotionMode.IDLE, dt=1 / fps,
            root_orientation_quat_world=tuple(
                Euler((math.radians(0.06 * i), math.radians(0.03 * i), math.radians(0.06 * i))).to_quaternion()
            ),
            pelvis_location=(0.0, 0.0, -0.0002 * i),
            pelvis_rotation_deg=(0.20 * i, 0.0, 0.0), spine_rotation_deg=(0.20 * i, 0.0, 0.0),
            neck_rotation_deg=(0.0, 0.20 * i, 0.0), head_rotation_deg=(0.0, 0.0, 0.20 * i),
            foot_L=PlannedFootTarget(
                (x - 0.11, y, z + ANKLE_REST_Z), contact_intent=True, is_locked=True,
                surface_id=q08_surface["name"], contact_type=ContactType.UNILATERAL,
                contact_anchor_reference_world_xyz=(x - 0.11, y, z),
            ),
            foot_R=PlannedFootTarget(
                (x + 0.11, y, z + ANKLE_REST_Z), contact_intent=True, is_locked=True,
                surface_id=q08_surface["name"], contact_type=ContactType.UNILATERAL,
                contact_anchor_reference_world_xyz=(x + 0.11, y, z),
            ),
            hand_L=PlannedHandTarget(None), hand_R=PlannedHandTarget(None),
            fk_joint_rotations_deg={
                "upper_arm.L": (4.0 * (i + 1), 0.0, 0.0),
                "upper_arm.R": (-4.0 * (i + 1), 0.0, 0.0),
            },
            is_flight=False,
        )
        for i in range(3)
    ]

    return [
        {
            "id": "Q01", "description": "基础连续反馈", "initial": q01_initial, "surface": q01_surface,
            "segments": (q01_plans,), "dynamics": ClosedLoopControllerConfig(dt=1 / fps),
        },
        {
            "id": "Q02", "description": "全身构型变化", "initial": param1["initial"], "surface": param1["surface"],
            "segments": (param1["segments"][0][:3],), "dynamics": param1["dynamics"],
        },
        {
            "id": "Q03", "description": "接触释放复现", "initial": param1["initial"], "surface": param1["surface"],
            "segments": (param1["segments"][0][:4],), "dynamics": param1["dynamics"],
        },
        {
            "id": "Q04", "description": "单足支撑", "initial": q04_initial, "surface": q04_surface,
            "segments": (q04_plans,), "dynamics": ClosedLoopControllerConfig(dt=1 / fps),
        },
        {
            "id": "Q05", "description": "无接触状态", "initial": param2["initial"], "surface": param2["surface"],
            "segments": param2["segments"], "dynamics": param2["dynamics"],
        },
        {
            "id": "Q06", "description": "上肢FK", "initial": q06_initial, "surface": q06_surface,
            "segments": (q06_plans,), "dynamics": ClosedLoopControllerConfig(dt=1 / fps),
        },
        {
            "id": "Q07", "description": "上肢IK", "initial": q07_initial, "surface": q07_surface,
            "segments": (q07_plans,), "dynamics": ClosedLoopControllerConfig(dt=1 / fps),
        },
        {
            "id": "Q08", "description": "输入片段衔接", "initial": q08_initial, "surface": q08_surface,
            "segments": (q08_plans[:2], q08_plans[2:]), "dynamics": ClosedLoopControllerConfig(dt=1 / fps),
        },
    ]


# [INTRODUCED 2026-12-04T16:48:59+08:00] TASK: 人体完整执行链通用一致性验证 / observe: sample execution without replaceable production functions or callback changes.
@contextmanager
def observe(record):
    def qualified(fn):
        return fn.__code__

    observed = {
        qualified(WholeBodyController.__init__): "initialize",
        qualified(WholeBodyController.execute_frame): "wbc",
        qualified(WholeBodyController._execute_frame_dispatch): "native_dispatch",
        qualified(WholeBodyController._verify_coordinated_pose): "measured_configuration_check",
        qualified(bridge.KinematicBridgeExecutor._prepare_frame_result): "feedback",
        qualified(bridge.KinematicBridgeExecutor._publish_frame_history): "publication",
        qualified(bridge.coordinate_articulated_planned_pose): "coordination",
        qualified(bridge.step_closed_loop_dynamics): "dynamics",
        qualified(bridge.confirm_frame_contacts): "contact_confirmation",
        qualified(bridge._write_frame_keyframes): "animation",
        qualified(bridge._restore_frame_animation_state): "animation_restore",
        qualified(bridge.KinematicBridgeExecutor._restore_frame_history): "history_restore",
    }
    prior = sys.getprofile()

    def observe_call(frame, event, result):
        if prior:
            prior(frame, event, result)
        if event not in ("call", "return"):
            return
        name = observed.get(frame.f_code)
        if name is None:
            if event == "call" and frame.f_globals.get("__name__", "").startswith(("src.camera.", "src.animation.visual.")):
                record.setdefault("presentation_calls", set()).add(frame.f_code.co_name)
            return
        local = frame.f_locals
        record.setdefault("events", []).append((name, event))
        if name == "wbc" and event == "return":
            record["transaction"] = dict(local.get("transaction_outcome") or {})
        elif name == "native_dispatch" and event == "call":
            resources = local.get("frame_resources") or {}
            record["bindings"] = resources
        elif name == "coordination" and event == "return" and result is not None:
            if not local.get("reference_only"):
                record["candidate"] = result[1].get("candidate_pose")
        elif name == "dynamics" and event == "call":
            record["force_input"] = (local["state_curr"], local["contacts"])
        elif name == "animation" and event == "call":
            record["animation"] = local["animation"]

    sys.setprofile(observe_call)
    try:
        yield
    finally:
        sys.setprofile(prior)


# [INTRODUCED 2026-12-04T16:48:59+08:00] TASK: 人体完整执行链通用一致性验证 / animation_channels: read committed RNA bindings and exact new frame keys.
def animation_channels(snapshot, frame):
    rows = []
    for entry in (snapshot or {}).get("owners", {}).values():
        owner = entry["owner"]
        adt = owner.animation_data
        action = adt.action if adt else None
        slot = adt.action_slot if action else None
        curves = {}
        if slot is not None:
            for layer in action.layers:
                for strip in layer.strips:
                    bag = strip.channelbag(slot)
                    if bag is not None:
                        curves.update({(c.data_path, c.array_index): c for c in bag.fcurves})
        for (path, index), requested in entry["attempted"].items():
            curve = curves.get((path, index))
            points = [] if curve is None else [
                point for point in curve.keyframe_points
                if adt.nla_tweak_strip_time_to_scene(point.co.x, invert=False) == frame
            ]
            rows.append({
                "owner": owner.name, "action": action.name if action else None,
                "slot": slot.handle if slot else None, "path": path, "index": index,
                "requested": requested, "exact_frame_keys": [(key.co.y, key.interpolation) for key in points],
            })
    return rows


# [INTRODUCED 2026-12-04T16:48:59+08:00] TASK: 人体完整执行链通用一致性验证 / scene_sample: measure world pose and length directly from Blender's evaluated rig.
def scene_sample(arm, root):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    evaluated_arm = arm.evaluated_get(depsgraph)
    evaluated_root = root.evaluated_get(depsgraph)
    return {
        "scene_frame": bpy.context.scene.frame_current,
        "scene_subframe": bpy.context.scene.frame_subframe,
        "root": tuple(tuple(row) for row in evaluated_root.matrix_world),
        "bones": {
            bone.name: {
                "world": tuple(tuple(row) for row in evaluated_arm.matrix_world @ bone.matrix),
                "length_m": math.dist(evaluated_arm.matrix_world @ bone.head, evaluated_arm.matrix_world @ bone.tail),
                "rest_length_m": arm.data.bones[bone.name].length,
                "parent": bone.parent.name if bone.parent else None,
                "actuators": {
                    con.name: (con.type, con.influence, con.target.name if con.target else None)
                    for con in bone.constraints if hasattr(con, "target")
                },
            }
            for bone in evaluated_arm.pose.bones
        },
    }


# [INTRODUCED 2026-12-04T16:48:59+08:00] TASK: 人体完整执行链通用一致性验证 / checks_for_frame: pair actual observations with production contracts and dimensioned residuals.
def checks_for_frame(result, executor, pre, previous, observed, sample, channels):
    checks = {}
    errors = {}

    def check(name, value):
        checks[name] = "PASS" if value else "FAIL"

    def residual(name, left, right, unit):
        difference = np.asarray(left, dtype=float) - np.asarray(right, dtype=float)
        errors[name] = {"norm": float(np.linalg.norm(difference)), "unit": unit, "status": "NO_THRESHOLD"}

    body = result.body_motion_state
    inertia = result.inertia_state
    feedback = result.dynamics_feedback_state
    contacts = result.multi_contact
    pose, velocity = body.pose, body.velocity
    controller = executor.controller
    published = executor._last_dynamics_source
    stage_order = [
        stage for stage, event in observed["events"] if event == "call"
    ]
    required = ("coordination", "wbc", "native_dispatch", "feedback", "contact_confirmation",
                "measured_configuration_check", "publication", "animation")
    actual_resources = observed.get("bindings", {})
    check("production_stage_order", all(stage in stage_order for stage in required)
          and [stage_order.index(stage) for stage in required]
          == sorted(stage_order.index(stage) for stage in required))
    check("rig_owner", actual_resources.get("arm") == executor.armature_obj
          and actual_resources.get("root") == executor.root_obj
          and set(actual_resources.get("bones", {})) == set(sample["bones"])
          and bool(actual_resources.get("leg_controls"))
          and bool(actual_resources.get("arm_controls")))
    check("no_presentation_control_observed", not observed.get("presentation_calls"))
    check("logical_commit", result.success and observed.get("transaction", {}).get("state") == "COMMITTED")
    check("committed_identity", published is not None and published[0] is body and published[1] is feedback
          and published[3] is inertia and executor.last_multi_contact is contacts
          and executor.kinematics_tracker._prev_snapshot is pose
          and executor.kinematics_tracker._prev_velocity is velocity)
    check("frame_identity", result.frame == pose.frame == inertia.frame == contacts.frame == sample["scene_frame"]
          and sample["scene_subframe"] == 0.0 and pose.time_sec == velocity.time_sec == inertia.time_sec
          == contacts.time_sec == feedback.timestamp == result.motion_state.time_sec)
    check("pose_bone_model", sample["bones"].keys() == pose.bone_parent_names.keys()
          and all(b["parent"] == pose.bone_parent_names[name] for name, b in sample["bones"].items()))
    rom = controller.joint_model.validate_armature_pose(executor.armature_obj, use_evaluated_ik=True)
    check("actual_rom", rom.is_valid)
    check("actual_contact_flags", set(contacts.effective_contacts) == {limb for limb, active in pose.contacts.items() if active})
    check("effective_contact_geometry", all(
        item.last_compliance_result is not None and item.is_effective_support
        for item in contacts.effective_contacts.values()
    ))
    check("animation_binding_and_keys", bool(channels) and all(
        channel["action"] and channel["slot"] is not None and len(channel["exact_frame_keys"]) == 1
        and (not channel["path"].endswith(".influence") or channel["exact_frame_keys"][0][1] == "CONSTANT")
        for channel in channels
    ))
    for channel in channels:
        if len(channel["exact_frame_keys"]) == 1:
            residual(f"key/{channel['owner']}/{channel['path']}[{channel['index']}]",
                     channel["exact_frame_keys"][0][0], channel["requested"], "RNA native units")
    for name, bone in sample["bones"].items():
        residual(f"length/{name}", bone["length_m"], bone["rest_length_m"], "m")
    for limb, record in contacts.effective_contacts.items():
        old = previous.multi_contact.effective_contacts.get(limb) if previous else None
        if old is not None and old.contact_id == record.contact_id:
            check(f"sustained_anchor/{limb}", old.surface_id == record.surface_id
                  and math.dist(old.world_position, record.world_position) <= 1e-5)
        # Keep actual gap/slip evidence separate from authored intent and wrist/ankle positions.
    segments = list(inertia.segments.values())
    masses = np.array([seg.mass_kg for seg in segments])
    positions = np.array([pose.segment_positions[seg.segment_id] for seg in segments])
    com = np.average(positions, axis=0, weights=masses)
    for segment in controller.mass_distribution.segments:
        residual(f"segment_mass/{segment.segment_id}", inertia.segments[segment.segment_id].mass_kg,
                 controller.mass_distribution.total_mass_kg * segment.mass_ratio, "kg")
    residual("mass", masses.sum(), controller.mass_distribution.total_mass_kg, "kg")
    residual("mass_weighted_com", com, pose.com_world, "m")
    tensor = np.zeros((3, 3))
    for mass, position, segment in zip(masses, positions, segments):
        rotation = np.array(Quaternion(pose.segment_orientations[segment.segment_id]).to_matrix())
        offset = position - com
        tensor += rotation @ np.array(segment.local_inertia.to_matrix()) @ rotation.T
        tensor += mass * ((offset @ offset) * np.eye(3) - np.outer(offset, offset))
    residual("parallel_axis_inertia", tensor, inertia.inertia_tensor_body_com.to_matrix(), "kg*m^2")
    residual("endpoint_linear_momentum_vs_interval_measurement",
             feedback.linear_momentum_world, inertia.total_mass_kg * np.asarray(velocity.com_linear_velocity), "kg*m/s")
    if previous is None:
        check("initial_feedback", pre is None and result.dynamics_bootstrap and velocity.measurement_interval_sec is None
              and feedback.momentum_time_semantics == "INITIAL_CONDITION" and result.dynamics_telemetry is None)
    else:
        prior_pose = previous.body_motion_state.pose
        interval = pose.time_sec - prior_pose.time_sec
        check("measurement_interval", pose.frame > prior_pose.frame
              and velocity.measurement_interval_sec == (prior_pose.time_sec, pose.time_sec)
              and math.isclose(interval, velocity.dt, abs_tol=1e-9, rel_tol=0))
        residual("root_linear_velocity", (np.array(pose.root_position) - prior_pose.root_position) / interval,
                 velocity.root_linear_velocity, "m/s")
        residual("root_angular_velocity", relative_angular_velocity(
            Quaternion(prior_pose.root_orientation_quat), Quaternion(pose.root_orientation_quat), interval, frame="world",
        ), velocity.root_angular_velocity, "rad/s")
        if previous.body_motion_state.velocity.measurement_interval_sec is not None:
            residual("root_linear_acceleration",
                     (np.array(velocity.root_linear_velocity) - previous.body_motion_state.velocity.root_linear_velocity) / interval,
                     velocity.root_linear_acceleration, "m/s^2")
        telem = result.dynamics_telemetry
        source, constraints = observed.get("force_input", (None, ()))
        check("actual_dynamic_predecessor", pre is not None and pre[0] is previous.body_motion_state
              and pre[1] is source is previous.dynamics_feedback_state and pre[3] is previous.inertia_state
              and telem is not None and telem.state_current is source)
        if telem is not None:
            allowed_forces = {item.contact_id for item in constraints}
            check("contact_force_eligibility", set(telem.actual_contact_forces) <= allowed_forces)
            residual("prediction_linear_Newton",
                     np.array(telem.state_next.linear_momentum_world) - telem.state_current.linear_momentum_world,
                     interval * np.array(telem.actual_net_force_world), "kg*m/s")
            residual("prediction_angular_Euler",
                     np.array(telem.state_next.angular_momentum_about_com_world)
                     - telem.state_current.angular_momentum_about_com_world,
                     interval * np.array(telem.actual_net_torque_about_com_world), "kg*m^2/s")
            residual("prediction_vs_committed_angular_momentum",
                     telem.state_next.angular_momentum_about_com_world, feedback.angular_momentum_about_com_world, "kg*m^2/s")
    return checks, errors, rom

# [INTRODUCED 2026-12-04T16:48:59+08:00] TASK: 人体完整执行链通用一致性验证 / IntentAction: feed existing pose inputs through the standard motion lifecycle.
class IntentAction(MotionAction):
    def __init__(self, plans, collect):
        self.plans = plans
        self.collect = collect

    @property
    def name(self):
        return "execution_chain_intent"

    def estimate_duration_frames(self, initial_state, config, environment=None):
        return len(self.plans)

    def execute(self, initial_state: MotionState, context: MotionRuntimeContext) -> ActionExecutionResult:
        states, records = [], []
        for intent in self.plans:
            result = self.collect(context, initial_state, intent)
            state = result.motion_state
            states.append(state)
            records.append({"frame": state.frame, "root_y": state.position[1], "speed_mps": state.speed_mps})
        return ActionExecutionResult(self.name, initial_state, states[-1], states, records)


# [INTRODUCED 2026-12-04T16:48:59+08:00] TASK: 人体完整执行链通用一致性验证 / run_case: observe complete production execution and terminate on the first failure.
def run_case(config, case, report, stream):
    case_report = {
        "id": case["id"],
        "description": case.get("description"),
        "status": "NOT_EXECUTED",
        "planned_frames": sum(map(len, case["segments"])),
        "attempted_frames": [],
        "attempted_frame_count": 0,
        "committed_frames": [],
        "committed_frame_count": 0,
        "failed_frame": None,
        "failed_phase": None,
        "exception_type": None,
        "exception_message": None,
        "exception_origin": None,
        "unmet_constraints": {
            "wbc_unmet_constraints": [],
            "exceeded_coordinator_constraints": {},
            "failed_frame_checks": [],
        },
        "tolerances_and_errors": {
            "production_tolerances": dict(PRODUCTION_TOLERANCES),
            "committed_tracking_error_max_m": {},
            "committed_rom_max_excess_deg": None,
            "committed_dynamics_error_max": {},
            "committed_residual_max": {},
            "failure_errors": {},
        },
        "playback": [],
        "checks": {},
        "residual_max": {},
        "failure": None,
        "coverage": {dim: "NOT_COVERED" for dim in "ABCDEFGHIJKLM"},
    }
    report["cases"].append(case_report)
    committed = []
    identities = None
    context_pointer = None
    failure_emitted = False
    outer_phase = "setup"

    try:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        scene = bpy.context.scene
        profile = case["surface"]
        mesh = bpy.data.meshes.new(profile["name"])
        mesh.from_pydata(profile["vertices"], [], profile["faces"])
        mesh.update()
        surface = bpy.data.objects.new(profile["name"], mesh)
        scene.collection.objects.link(surface)

        character = build_character(config)
        root = character["root"]
        arm = build_rig(config, root)
        bind_character_to_rig(arm, character["parts"])
        environment = DynamicsEnvironmentQuery(
            mesh_adapter=BlenderMeshEnvironmentAdapter(scene, collection_names=None, object_names=[surface.name]),
            prefer_mesh=True,
        )
        planner = MotionPlanner(
            config, armature_obj=arm, environment=environment, dynamics_config=case["dynamics"],
            enable_articulated_coordination=True,
        )

        def collect(context, scheduled_entry, intent):
            nonlocal identities, context_pointer, failure_emitted
            case_report["attempted_frames"].append(intent.frame)
            case_report["attempted_frame_count"] = len(case_report["attempted_frames"])
            executor = context.bridge_executor
            source = executor._last_dynamics_source
            prior_contacts = executor.last_multi_contact
            previous = committed[-1][0] if committed else None
            before = scene_sample(arm, root)
            observed = {}
            stage = "compose"
            plan = None
            result = None
            try:
                plan, composition = context.compose_planned_pose(intent)
                stage = "execute_frame"
                with observe(observed):
                    result = executor.execute_frame(plan, keyframe=True)
                if not isinstance(result, BridgeExecutionResult) or not result.success:
                    raise RuntimeError("Bridge did not return a successful committed frame")
                stage = "postcommit_checks"
                actual = scene_sample(arm, root)
                channels = animation_channels(observed.get("animation"), result.frame)
                checks, residuals, rom = checks_for_frame(result, executor, source, previous, observed, actual, channels)
                bindings = observed.get("bindings", {})
                controller = executor.controller
                stable = (
                    root.as_pointer(), arm.as_pointer(), arm.data.as_pointer(), id(controller.joint_model),
                    id(controller.mass_distribution), id(executor.kinematics_tracker.mass_distribution),
                    id(executor.inertia_model.mass_distribution),
                    tuple(sorted((k, v.as_pointer()) for k, v in bindings.get("bones", {}).items())),
                    tuple(sorted((k, v.as_pointer()) for group in ("leg_controls", "arm_controls")
                                 for k, v in bindings.get(group, {}).items())),
                    tuple(sorted((str(k), v.as_pointer()) for k, v in bindings.get("constraints", {}).items())),
                )
                if identities is None:
                    identities = stable
                    context_pointer = id(context)
                checks["persistent_resource_identity"] = "PASS" if identities == stable and id(context) == context_pointer else "FAIL"
                if previous is not None:
                    checks["actual_contact_predecessor"] = "PASS" if prior_contacts is previous.multi_contact else "FAIL"
                    if scheduled_entry.frame == intent.frame:
                        inherited = (
                            scheduled_entry.position == previous.motion_state.position
                            and scheduled_entry.velocity == previous.motion_state.velocity
                            and scheduled_entry.root_orientation_quat_world == previous.motion_state.root_orientation_quat_world
                        )
                        checks["segment_entry_inherits_actual"] = "PASS" if inherited else "FAIL"
                        if inherited:
                            case_report["coverage"]["L"] = "OBSERVED"
                if observed.get("transaction", {}).get("state") == "COMMITTED":
                    committed.append((result, actual))
                    case_report["committed_frames"].append(result.frame)
                    case_report["committed_frame_count"] = len(case_report["committed_frames"])
                    tracking_max = case_report["tolerances_and_errors"]["committed_tracking_error_max_m"]
                    for eff_id, err_m in (result.tracking_errors or {}).items():
                        if isinstance(err_m, (int, float)) and not isinstance(err_m, bool) and math.isfinite(err_m):
                            if err_m > tracking_max.get(eff_id, -math.inf):
                                tracking_max[eff_id] = float(err_m)
                    if math.isfinite(rom.max_excess_deg):
                        prev_rom = case_report["tolerances_and_errors"]["committed_rom_max_excess_deg"]
                        if prev_rom is None or rom.max_excess_deg > prev_rom:
                            case_report["tolerances_and_errors"]["committed_rom_max_excess_deg"] = float(rom.max_excess_deg)
                    coord = result.articulated_coordination or {}
                    dyn_max = case_report["tolerances_and_errors"]["committed_dynamics_error_max"]
                    for key in (
                        "actual_com_displacement_error",
                        "actual_angular_momentum_interval_error",
                        "actual_endpoint_velocity_error",
                        "actual_endpoint_angular_momentum_error",
                    ):
                        val = coord.get(key)
                        if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
                            if val > dyn_max.get(key, -math.inf):
                                dyn_max[key] = float(val)
                for name, outcome in checks.items():
                    counts = case_report["checks"].setdefault(name, {})
                    counts[outcome] = counts.get(outcome, 0) + 1
                for name, row in residuals.items():
                    if math.isfinite(row["norm"]):
                        previous_max = case_report["residual_max"].get(name, {}).get("norm", -math.inf)
                        if row["norm"] > previous_max:
                            case_report["residual_max"][name] = row
                coverage = case_report["coverage"]
                if result.dynamics_bootstrap:
                    coverage["A"] = "OBSERVED"
                active = result.multi_contact.effective_contacts
                supports = sum(limb.startswith("foot_") for limb in active)
                counts = case_report.setdefault("observed_foot_support_counts", [])
                if supports not in counts:
                    counts.append(supports)
                if 1 in counts and 2 in counts:
                    coverage["H"] = "OBSERVED"
                if not active:
                    coverage["J"] = "OBSERVED"
                normals = case_report.setdefault("observed_support_normals", [])
                for c in active.values():
                    if list(c.world_normal) not in normals:
                        normals.append(list(c.world_normal))
                if len(normals) > 1:
                    coverage["K"] = "OBSERVED"
                if previous:
                    old = previous.body_motion_state.pose
                    new = result.body_motion_state.pose
                    changed = {
                        name for name, rotation in new.joint_quats.items()
                        if old.joint_quats.get(name) != rotation
                    }
                    if changed:
                        coverage["B"] = "OBSERVED"
                    if old.root_position != new.root_position and old.root_orientation_quat != new.root_orientation_quat:
                        coverage["C"] = "OBSERVED"
                    if all(any(name.startswith(zone) for name in changed) for zone in ("pelvis", "spine", "neck", "head")):
                        coverage["D"] = "OBSERVED"
                    for dim, prefixes in (("E", ("thigh", "shin", "foot")), ("F", ("upper_arm", "forearm", "hand"))):
                        if all(any(name.startswith(prefixes) and name.endswith(suffix) for name in changed)
                               for suffix in (".L", ".R")):
                            coverage[dim] = "OBSERVED"
                    if old.limb_constraint_influences != new.limb_constraint_influences:
                        coverage["G"] = "OBSERVED"
                    old_contacts = previous.multi_contact.effective_contacts
                    transitions = case_report.setdefault("observed_contact_transitions", [])
                    for label, limbs in (
                        ("established", active.keys() - old_contacts.keys()),
                        ("released", old_contacts.keys() - active.keys()),
                        ("sustained", {limb for limb in active.keys() & old_contacts.keys()
                                       if active[limb].contact_id == old_contacts[limb].contact_id}),
                    ):
                        if limbs and label not in transitions:
                            transitions.append(label)
                    if len(transitions) == 3:
                        coverage["I"] = "OBSERVED"
                    if result.dynamics_telemetry is not None:
                        coverage["M"] = "OBSERVED"
                emit(stream, {
                    "case": case["id"], "frame": intent.frame, "input": intent, "composed": plan,
                    "composition": composition, "scheduled_segment_entry": scheduled_entry,
                    "previous_actual": source, "candidate": observed.get("candidate"),
                    "result": result, "blender_actual": actual, "rom": rom,
                    "checks": checks, "residuals": residuals, "animation_channels": channels,
                    "force_input": observed.get("force_input"), "transaction": observed.get("transaction"),
                    "events": observed.get("events"), "rig_identities": stable,
                    "presentation_calls": sorted(observed.get("presentation_calls", ())),
                })
                failed = [name for name, outcome in checks.items() if outcome == "FAIL"]
                if failed:
                    case_report["unmet_constraints"]["failed_frame_checks"] = list(failed)
                    raise AssertionError(f"Frame {intent.frame}: " + ", ".join(failed))
                return result
            except Exception as exc:
                tb_text = traceback.format_exc()
                tb_frames = traceback.extract_tb(exc.__traceback__)
                origin = None
                if tb_frames:
                    last_tb = tb_frames[-1]
                    resolved_path = Path(last_tb.filename).resolve()
                    origin = {
                        "file": str(resolved_path.relative_to(ROOT)).replace("\\", "/")
                        if resolved_path.is_relative_to(ROOT) else last_tb.filename,
                        "line": last_tb.lineno,
                        "function": last_tb.name,
                    }
                msg = str(exc)
                failure_errors = {}
                if "finite residuals=" in msg:
                    try:
                        parsed_res = ast.literal_eval(msg.split("finite residuals=", 1)[1].strip())
                        if isinstance(parsed_res, dict):
                            failure_errors["coordinator_finite_residuals"] = parsed_res
                            exceeded = {}
                            for r_name, r_val in parsed_res.items():
                                tol = (
                                    1e-6 if r_name == "com_displacement"
                                    else 1e-5 if r_name == "angular_momentum_integral"
                                    else 1e-7 if r_name.endswith("_native_axis")
                                    else 1e-5
                                )
                                if isinstance(r_val, (int, float)) and not isinstance(r_val, bool) and r_val > tol:
                                    exceeded[r_name] = {"actual": float(r_val), "tolerance": tol}
                            case_report["unmet_constraints"]["exceeded_coordinator_constraints"] = exceeded
                    except Exception:
                        pass
                if result is not None:
                    case_report["unmet_constraints"]["wbc_unmet_constraints"] = result.unmet_constraints
                    failure_errors["wbc_tracking_errors_m"] = result.tracking_errors
                    failure_errors["wbc_rom_violations"] = result.rom_violations
                    failure_errors["contact_geometry_errors"] = result.contact_geometry_errors
                case_report["tolerances_and_errors"]["failure_errors"] = failure_errors
                stage_evidence = {
                    "frame": intent.frame, "phase": stage, "error": msg, "exception": type(exc).__name__,
                    "origin": origin,
                    "input": intent, "composed": plan, "candidate": observed.get("candidate"),
                    "previous_actual": source, "events": observed.get("events", []),
                    "transaction": observed.get("transaction") or {"status": "MISSING_EVIDENCE"},
                    "feedback": result, "before_scene": before,
                    "unmet_constraints": None if result is None else result.unmet_constraints,
                    "traceback": tb_text,
                }
                case_report["failed_frame"] = intent.frame
                case_report["failed_phase"] = stage
                case_report["exception_type"] = type(exc).__name__
                case_report["exception_message"] = msg
                case_report["exception_origin"] = origin
                case_report["failure"] = {
                    "frame": intent.frame,
                    "phase": stage,
                    "exception_type": type(exc).__name__,
                    "error": msg,
                    "origin": origin,
                    "input_summary": {
                        "root_position": intent.root_position,
                        "is_flight": intent.is_flight,
                        "foot_L": {
                            "world_xyz": intent.foot_L.world_xyz,
                            "contact_intent": intent.foot_L.contact_intent,
                            "is_locked": intent.foot_L.is_locked,
                            "surface_id": intent.foot_L.surface_id,
                        },
                        "foot_R": {
                            "world_xyz": intent.foot_R.world_xyz,
                            "contact_intent": intent.foot_R.contact_intent,
                            "is_locked": intent.foot_R.is_locked,
                            "surface_id": intent.foot_R.surface_id,
                        },
                        "hand_L": None if intent.hand_L is None else {
                            "world_xyz": intent.hand_L.world_xyz,
                            "enabled": intent.hand_L.enabled,
                        },
                        "hand_R": None if intent.hand_R is None else {
                            "world_xyz": intent.hand_R.world_xyz,
                            "enabled": intent.hand_R.enabled,
                        },
                    },
                    "traceback": tb_text,
                }
                # Read back independent before/after scene and history evidence.
                # Any diagnostic failure is retained without replacing the first exception.
                try:
                    after = scene_sample(arm, root)
                    stage_evidence["after_scene"] = after
                    stage_evidence["scene_equals_source"] = after == before
                    stage_evidence["history_equals_source"] = (
                        executor._last_dynamics_source is source and executor.last_multi_contact is prior_contacts
                        and ((previous is None and executor.kinematics_tracker._prev_snapshot is None)
                             or (previous is not None
                                 and executor.kinematics_tracker._prev_snapshot is previous.body_motion_state.pose))
                    )
                except Exception as diagnostic_error:
                    stage_evidence["readback_error"] = str(diagnostic_error)
                emit(stream, {"case": case["id"], "failure": stage_evidence})
                failure_emitted = True
                raise

        for plans in case["segments"]:
            planner.add_action(IntentAction(plans, collect))
        outer_phase = "sequence_execution"
        initialization = {}
        try:
            with observe(initialization):
                result = planner.execute(case["initial"])
        finally:
            case_report["initializations"] = initialization.get("events", []).count(("initialize", "call"))
        outer_phase = "sequence_verification"
        if case_report["initializations"] != 1 or len(committed) != result["total_frames"]:
            raise AssertionError("Sequence initialization or planner frame count disagrees with committed evidence")

        # Independent readback after the production sequence. Use the current rig
        # and existing time evaluation, with no additional keyframe writes.
        outer_phase = "playback"
        for frame_result, original in committed:
            scene.frame_set(frame_result.frame)
            replay = scene_sample(arm, root)
            rows = {
                name: {
                    "position_residual_m": math.dist(Matrix(record["world"]).translation, Matrix(replay["bones"][name]["world"]).translation),
                    "rotation_residual_rad": relative_angular_velocity(
                        Matrix(record["world"]).to_quaternion(), Matrix(replay["bones"][name]["world"]).to_quaternion(),
                        1.0, frame="world",
                    ).length,
                    "actuators_match": record["actuators"] == replay["bones"][name]["actuators"],
                }
                for name, record in original["bones"].items()
            }
            replay_record = {
                "frame": frame_result.frame, "bones": rows,
                "root_position_residual_m": math.dist(Matrix(original["root"]).translation, Matrix(replay["root"]).translation),
                "root_rotation_residual_rad": relative_angular_velocity(
                    Matrix(original["root"]).to_quaternion(), Matrix(replay["root"]).to_quaternion(), 1.0, frame="world",
                ).length,
                "numeric_status": "NO_THRESHOLD",
                "actuator_status": "PASS" if all(row["actuators_match"] for row in rows.values()) else "FAIL",
            }
            case_report["playback"].append(replay_record)
            emit(stream, {"case": case["id"], "playback": replay_record})
            if replay_record["actuator_status"] == "FAIL":
                case_report["failure"] = {"frame": frame_result.frame, "phase": "playback", "error": "Actuator channels differ"}
                raise AssertionError(f"Frame {frame_result.frame}: playback actuator mismatch")
        case_report["status"] = "PASS"
        return case_report
    except Exception as exc:
        case_report["status"] = "FAIL"
        if case_report["failure"] is None or "traceback" not in case_report["failure"]:
            tb_text = traceback.format_exc()
            tb_frames = traceback.extract_tb(exc.__traceback__)
            origin = None
            if tb_frames:
                last_tb = tb_frames[-1]
                resolved_path = Path(last_tb.filename).resolve()
                origin = {
                    "file": str(resolved_path.relative_to(ROOT)).replace("\\", "/")
                    if resolved_path.is_relative_to(ROOT) else last_tb.filename,
                    "line": last_tb.lineno,
                    "function": last_tb.name,
                }
            f_frame = case_report["failure"]["frame"] if case_report["failure"] else None
            f_phase = case_report["failure"]["phase"] if case_report["failure"] else outer_phase
            case_report["failed_frame"] = f_frame
            case_report["failed_phase"] = f_phase
            case_report["exception_type"] = type(exc).__name__
            case_report["exception_message"] = str(exc)
            case_report["exception_origin"] = origin
            case_report["failure"] = {
                "frame": f_frame,
                "phase": f_phase,
                "exception_type": type(exc).__name__,
                "error": str(exc),
                "origin": origin,
                "traceback": tb_text,
            }
        if not failure_emitted:
            emit(stream, {"case": case["id"], "failure": case_report["failure"]})
        raise


# [INTRODUCED 2026-12-04T16:48:59+08:00] TASK: 人体完整执行链通用一致性验证 / main: publish one manifest, streaming frame records, and a fail-fast report.
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("quick", "full"), default="full")
    parser.add_argument("--output", required=True, type=Path)
    options = parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    actual_sha = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
    config = PipelineConfig()
    cases = prepare_cases(config, options.mode)
    report = {
        "task": TASK, "mode": options.mode, "frozen_source_sha": FROZEN_SHA, "actual_source_sha": actual_sha,
        "blender_version": bpy.app.version_string, "blender_build": bpy.app.build_hash.decode(),
        "production_tolerances": dict(PRODUCTION_TOLERANCES),
        "cases": [], "case_summaries": [], "repeated_failures": [],
        "status": "NOT_EXECUTED", "error": None,
        "input_cases": [case["id"] for case in cases],
    }
    with (options.output / "input.json").open("x", encoding="utf-8") as stream:
        emit(stream, {"mode": options.mode, "fps": config.fps, "cases": cases, "source": actual_sha})
    try:
        if actual_sha != FROZEN_SHA or bpy.app.version[:3] != (5, 1, 1):
            raise RuntimeError("Frozen source SHA or Blender 5.1.1 does not match the admitted run")
        with (options.output / "frames.jsonl").open("x", encoding="utf-8") as stream:
            if options.mode == "quick":
                for case in cases:
                    print(f"BEGIN {case['id']}", flush=True)
                    try:
                        run_case(config, case, report, stream)
                        print(f"END {case['id']} PASS", flush=True)
                    except Exception as exc:
                        print(f"END {case['id']} FAIL {type(exc).__name__}: {exc}", flush=True)
                        traceback.print_exc()
                failed_cases = [c for c in report["cases"] if c["status"] != "PASS"]
                if failed_cases:
                    summary = ", ".join(
                        f"{c['id']}(frame={c['failed_frame']}, {c['exception_type']})"
                        for c in failed_cases
                    )
                    raise RuntimeError(
                        f"Quick verification completed with {len(failed_cases)}/{len(cases)} failed cases: {summary}"
                    )
            else:
                for case in cases:
                    print(f"BEGIN {case['id']}", flush=True)
                    run_case(config, case, report, stream)
        report["status"] = "EXECUTED"
    except Exception as exc:
        report["status"] = "FAIL"
        report["error"] = {"type": type(exc).__name__, "message": str(exc), "traceback": traceback.format_exc()}
        raise
    finally:
        report["cases_not_started"] = report["input_cases"][len(report["cases"]):]
        report["coverage"] = {
            dim: "OBSERVED" if any(c["coverage"][dim] == "OBSERVED" for c in report["cases"]) else "NOT_COVERED"
            for dim in "ABCDEFGHIJKLM"
        }
        grouped_failures = {}
        for case in report["cases"]:
            case["attempted_frame_count"] = len(case["attempted_frames"])
            case["committed_frame_count"] = len(case["committed_frames"])
            case["tolerances_and_errors"]["committed_residual_max"] = case["residual_max"]
            case["uncovered_dimensions"] = [
                dim for dim, state in case["coverage"].items() if state != "OBSERVED"
            ]
            case["remaining_frames_not_executed"] = (
                case["planned_frames"] - len(case["committed_frames"])
                - (1 if case["failure"] and case["failure"]["frame"] not in case["committed_frames"] else 0)
            )
            case["playback_status"] = "NOT_EXECUTED" if not case["playback"] else (
                "INCOMPLETE" if len(case["playback"]) != len(case["committed_frames"]) else "RECORDED"
            )
            report["case_summaries"].append({
                "id": case["id"],
                "description": case.get("description"),
                "status": case["status"],
                "planned_frames": case["planned_frames"],
                "attempted_frame_count": case["attempted_frame_count"],
                "attempted_frames": case["attempted_frames"],
                "committed_frame_count": case["committed_frame_count"],
                "committed_frames": case["committed_frames"],
                "failed_frame": case["failed_frame"],
                "failed_phase": case["failed_phase"],
                "exception_type": case["exception_type"],
                "exception_message": case["exception_message"],
                "exception_origin": case["exception_origin"],
                "unmet_constraints": case["unmet_constraints"],
                "tolerances_and_errors": case["tolerances_and_errors"],
                "coverage": case["coverage"],
                "uncovered_dimensions": case["uncovered_dimensions"],
            })
            if case["status"] == "FAIL":
                origin = case.get("exception_origin") or {}
                pattern = (case.get("exception_message") or "").split(";", 1)[0].strip()
                key = (case.get("exception_type"), origin.get("file"), origin.get("line"), pattern)
                grouped_failures.setdefault(key, []).append(case)
        for (exc_type, origin_file, origin_line, pattern), items in grouped_failures.items():
            if len(items) > 1:
                report["repeated_failures"].append({
                    "exception_type": exc_type,
                    "error_pattern": pattern,
                    "exception_origin": items[0].get("exception_origin"),
                    "count": len(items),
                    "case_ids": [item["id"] for item in items],
                    "disclaimer": (
                        "Phenomenon-level summary of exception source and trigger conditions only; "
                        "identical exception text does not imply identical mathematical root cause."
                    ),
                    "occurrences": [
                        {
                            "case_id": item["id"],
                            "failed_frame": item["failed_frame"],
                            "failed_phase": item["failed_phase"],
                            "planned_frames": item["planned_frames"],
                            "committed_frames": item["committed_frames"],
                            "trigger_condition": (item.get("failure") or {}).get("input_summary"),
                            "exception_message": item["exception_message"],
                        }
                        for item in items
                    ],
                })
        with (options.output / "report.json").open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(serialize(report), ensure_ascii=False, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()

