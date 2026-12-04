# ============================================================
# PERMANENT ARCHITECTURAL RULE — ANIMATION AUTHORITY
#
# 动画模块只拥有动画数据及表现资源的管理权。
# 动画模块绝对不拥有人体控制权。
#
# 禁止直接或间接修改人体、人体姿态、Root、骨骼、
# IK/FK 控制状态、关节约束、人体接触及动力学状态。
#
# 禁止绕过人体执行链自行计算、修正或决定人体姿态。
# 禁止通过动画曲线、Driver、回调或其他间接方式
# 反向操控正在运行的人体系统。
#
# 动画业务只能消费人体执行链已经产生的实际结果，
# 不得反向决定人体运动。
#
# 动画数据持久化及独立回放不构成人体控制授权。
#
# 本规则属于永久架构禁令，不存在例外或备用模式。
# ============================================================

# 本文件目前混合承载多种业务。
# 上述禁令适用于本文件中的全部动画业务。
# 现有人体执行职责仍受原有统一人体控制合同约束。

"""Dynamics Playground Real Dynamics State Integration & Visualization (Task 6G-D-C2-A).

Integrates verified numerical closed-loop dynamics simulation results into
Blender's `output/dynamics_playground.blend` training ground scene.

Features:
- Pure Python numerical scenario generator: 100% decoupled from bpy for headless verification.
- 5 Physical Verification Scenarios:
  1. Static Support Equilibrium: CoM height held rock-solid by ground reaction forces.
  2. Gravity Free-Fall: Unassisted gravitational drop under -9.81 m/s^2, zero contact forces.
  3. Horizontal Acceleration: Propulsion forces within Coulomb friction cone driving forward translation.
  4. Insufficient Friction Clamping: Forces clamped at friction limit (mu=0.08), showing visual slip & lag vs target ghost.
  5. Eccentric Contact Rotation: Off-center contact produces net roll torque, driving attitude tilt & angular momentum.
- Dedicated Visual Hierarchy in Blender:
  - Isolated collection: `Playground_Dynamics_Visualization` (in compliance with ACG Section 6).
  - CoM indicator spheres and oriented rigid-body proxy meshes.
  - Target ghost markers explicitly demonstrating tracking deviations.
  - Dynamic contact force arrows whose orientation and length are 100% bound to real physics outputs.
  - Dynamic angular momentum arrows and 3D trajectory path ribbons.
  - 3D Station text markers and dedicated `DynamicsInspectionCam`.
"""

from __future__ import annotations

from src.animation.presentation import inject_dynamics_visualization, quat_from_z_to_vector

import math
import os
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

from src.motion.contact_dynamics import Vec3, vec3_length
from src.motion.contact_force_solver import (
    ContactConstraintSpec,
    ContactSolverConfig,
    ContactSolverStatus,
)
from src.motion.forward_dynamics import (
    ForwardDynamicsConfig,
    ForwardDynamicsState,
    InertiaTensor3x3,
)
from src.motion.closed_loop_dynamics import (
    ClosedLoopAdmissibilityPolicy,
    ClosedLoopControllerConfig,
    ClosedLoopDynamicsCoordinator,
    ClosedLoopSimulationTrajectory,
    DesiredMotionReference,
)
from src.scene.environment_query import (
    DynamicsEnvironmentQuery,
    create_standard_dynamics_playground_query,
)


# =============================================================================
# 1. Pure Python Numerical Simulation Scenarios (100% Decoupled from bpy)
# =============================================================================



def run_dynamics_scenarios(
    num_steps: int = 72,
    dt: float = 1.0 / 24.0,
    env_query: Optional[DynamicsEnvironmentQuery] = None,
) -> Dict[str, Any]:
    """Execute all 5 core dynamics verification scenarios via numerical integration.

    Parameters:
        num_steps: Total frames to simulate (default 72 frames = 3.0 seconds at 24 fps).
        dt: Timestep (1/24s).
        env_query: Optional DynamicsEnvironmentQuery.

    Returns:
        Dictionary containing trajectory, telemetry, and numerical results for each scenario.
    """
    if env_query is None:
        env_query = create_standard_dynamics_playground_query()

    mass = 70.0
    default_inertia = InertiaTensor3x3.from_diagonal(10.0, 12.0, 15.0)
    coord = ClosedLoopDynamicsCoordinator(config=ClosedLoopControllerConfig(dt=dt))

    scenarios_data: Dict[str, Any] = {}

    # -------------------------------------------------------------------------
    # Scenario 1: Static Support Equilibrium
    # -------------------------------------------------------------------------
    s1_x, s1_y = -3.0, -4.0
    q_s1_L = env_query.query_spatial_surface((s1_x, s1_y + 0.15, 0.0))
    q_s1_R = env_query.query_spatial_surface((s1_x, s1_y - 0.15, 0.0))

    s1_contacts = [
        ContactConstraintSpec(
            contact_id="foot_L",
            contact_point_world=q_s1_L.contact_point_world,
            surface_normal_world=q_s1_L.surface_normal_world,
            friction_coeff=q_s1_L.friction_coeff,
        ),
        ContactConstraintSpec(
            contact_id="foot_R",
            contact_point_world=q_s1_R.contact_point_world,
            surface_normal_world=q_s1_R.surface_normal_world,
            friction_coeff=q_s1_R.friction_coeff,
        ),
    ]

    s1_init_state = ForwardDynamicsState(
        timestamp=0.0,
        mass=mass,
        com_position_world=(s1_x, s1_y, 1.0),
        com_velocity_world=(0.0, 0.0, 0.0),
        angular_momentum_about_com_world=(0.0, 0.0, 0.0),
        orientation_quat_world=(1.0, 0.0, 0.0, 0.0),
        inertia_tensor_body=default_inertia,
    )
    s1_ref = DesiredMotionReference(target_com_position_world=(s1_x, s1_y, 1.0))
    s1_traj = coord.simulate(s1_init_state, s1_ref, s1_contacts, num_steps=num_steps)

    scenarios_data["scenario_1_static_support"] = {
        "title": "Station 1: Static Support Equilibrium",
        "description": "Gravity balanced by normal ground reaction; zero sinkage (< 1e-5m)",
        "station_origin": (s1_x, s1_y, 0.0),
        "trajectory": s1_traj,
        "contacts": s1_contacts,
        "has_angular_momentum": False,
    }

    # -------------------------------------------------------------------------
    # Scenario 2: Gravity Free-Fall
    # -------------------------------------------------------------------------
    s2_x, s2_y = -3.0, -2.0
    s2_z0 = 3.5
    s2_init_state = ForwardDynamicsState(
        timestamp=0.0,
        mass=mass,
        com_position_world=(s2_x, s2_y, s2_z0),
        com_velocity_world=(0.0, 0.0, 0.0),
        angular_momentum_about_com_world=(0.0, 0.0, 0.0),
        orientation_quat_world=(1.0, 0.0, 0.0, 0.0),
        inertia_tensor_body=default_inertia,
    )
    # Demands holding at z=3.5 (hover demand) -> infeasible in mid-air
    s2_ref = DesiredMotionReference(target_com_position_world=(s2_x, s2_y, s2_z0))
    # Airborne for 20 frames, reaching z ~ 0.09m
    s2_traj = coord.simulate(s2_init_state, s2_ref, contact_schedule=[], num_steps=num_steps)

    scenarios_data["scenario_2_free_fall"] = {
        "title": "Station 2: Gravity Free-Fall",
        "description": "Unassisted gravitational drop under -9.81 m/s^2; zero contact forces",
        "station_origin": (s2_x, s2_y, 0.0),
        "trajectory": s2_traj,
        "contacts": [],
        "has_angular_momentum": False,
    }

    # -------------------------------------------------------------------------
    # Scenario 3: Horizontal Acceleration under Admissible Friction
    # -------------------------------------------------------------------------
    s3_x0, s3_y = -6.0, 0.0
    s3_init_state = ForwardDynamicsState(
        timestamp=0.0,
        mass=mass,
        com_position_world=(s3_x0, s3_y, 1.0),
        com_velocity_world=(0.0, 0.0, 0.0),
        angular_momentum_about_com_world=(0.0, 0.0, 0.0),
        orientation_quat_world=(1.0, 0.0, 0.0, 0.0),
        inertia_tensor_body=default_inertia,
    )

    def s3_ref_sched(k: int, t: float, s: ForwardDynamicsState) -> DesiredMotionReference:
        ax = 1.5 if k < 48 else 0.0
        # Analytical position target
        if t <= 2.0:
            target_x = s3_x0 + 0.5 * 1.5 * (t ** 2)
            target_vx = 1.5 * t
        else:
            target_x = s3_x0 + 3.0 + 3.0 * (t - 2.0)
            target_vx = 3.0
        return DesiredMotionReference(
            target_com_position_world=(target_x, s3_y, 1.0),
            target_com_velocity_world=(target_vx, 0.0, 0.0),
            target_linear_acceleration_world=(ax, 0.0, 0.0),
        )

    def s3_contacts_sched(k: int, t: float, s: ForwardDynamicsState) -> Sequence[ContactConstraintSpec]:
        curr_x = s.com_position_world[0]
        return [
            ContactConstraintSpec(
                contact_id="foot_L",
                contact_point_world=(curr_x, s3_y + 0.15, 0.0),
                surface_normal_world=(0.0, 0.0, 1.0),
                friction_coeff=0.65,
            ),
            ContactConstraintSpec(
                contact_id="foot_R",
                contact_point_world=(curr_x, s3_y - 0.15, 0.0),
                surface_normal_world=(0.0, 0.0, 1.0),
                friction_coeff=0.65,
            ),
        ]

    s3_traj = coord.simulate(s3_init_state, s3_ref_sched, s3_contacts_sched, num_steps=num_steps)

    scenarios_data["scenario_3_horizontal_acceleration"] = {
        "title": "Station 3: Horizontal Acceleration",
        "description": "Propulsion forces within friction cone; tracks target with zero lag",
        "station_origin": (s3_x0, s3_y, 0.0),
        "trajectory": s3_traj,
        "ref_sched": s3_ref_sched,
        "contacts_sched": s3_contacts_sched,
        "has_angular_momentum": False,
    }

    # -------------------------------------------------------------------------
    # Scenario 4: Insufficient Friction Clamping (Slip & Lag)
    # -------------------------------------------------------------------------
    s4_x0, s4_y = -6.0, 2.0
    s4_init_state = ForwardDynamicsState(
        timestamp=0.0,
        mass=mass,
        com_position_world=(s4_x0, s4_y, 1.0),
        com_velocity_world=(0.0, 0.0, 0.0),
        angular_momentum_about_com_world=(0.0, 0.0, 0.0),
        orientation_quat_world=(1.0, 0.0, 0.0, 0.0),
        inertia_tensor_body=default_inertia,
    )

    # Demands ax = 2.0 m/s^2 on low friction mu = 0.08 ice surface
    def s4_ref_sched(k: int, t: float, s: ForwardDynamicsState) -> DesiredMotionReference:
        target_x = s4_x0 + 1.0 * (t ** 2)
        target_vx = 2.0 * t
        return DesiredMotionReference(
            target_com_position_world=(target_x, s4_y, 1.0),
            target_com_velocity_world=(target_vx, 0.0, 0.0),
            target_linear_acceleration_world=(2.0, 0.0, 0.0),
        )

    def s4_contacts_sched(k: int, t: float, s: ForwardDynamicsState) -> Sequence[ContactConstraintSpec]:
        curr_x = s.com_position_world[0]
        return [
            ContactConstraintSpec(
                contact_id="foot_L",
                contact_point_world=(curr_x, s4_y + 0.15, 0.0),
                surface_normal_world=(0.0, 0.0, 1.0),
                friction_coeff=0.08,  # Ice patch
            ),
            ContactConstraintSpec(
                contact_id="foot_R",
                contact_point_world=(curr_x, s4_y - 0.15, 0.0),
                surface_normal_world=(0.0, 0.0, 1.0),
                friction_coeff=0.08,
            ),
        ]

    s4_traj = coord.simulate(s4_init_state, s4_ref_sched, s4_contacts_sched, num_steps=num_steps)

    scenarios_data["scenario_4_insufficient_friction"] = {
        "title": "Station 4: Insufficient Friction Clamping",
        "description": "Tangential forces clamped at mu*Fn; visual slip and lag vs target ghost",
        "station_origin": (s4_x0, s4_y, 0.0),
        "trajectory": s4_traj,
        "ref_sched": s4_ref_sched,
        "contacts_sched": s4_contacts_sched,
        "has_angular_momentum": False,
    }

    # -------------------------------------------------------------------------
    # Scenario 5: Eccentric Contact Causing Rotation
    # -------------------------------------------------------------------------
    s5_x, s5_y = -3.0, 4.0
    s5_init_state = ForwardDynamicsState(
        timestamp=0.0,
        mass=mass,
        com_position_world=(s5_x, s5_y, 1.0),
        com_velocity_world=(0.0, 0.0, 0.0),
        angular_momentum_about_com_world=(0.0, 0.0, 0.0),
        orientation_quat_world=(1.0, 0.0, 0.0, 0.0),
        inertia_tensor_body=default_inertia,
    )
    # Contact eccentrically offset by ry = -0.3m (creating roll torque tau_x = -0.3 * 686.7 ~ -206 N*m)
    s5_contact = ContactConstraintSpec(
        contact_id="eccentric_foot",
        contact_point_world=(s5_x, s5_y - 0.30, 0.0),
        surface_normal_world=(0.0, 0.0, 1.0),
        friction_coeff=0.65,
    )
    s5_ref = DesiredMotionReference(target_com_position_world=(s5_x, s5_y, 1.0))
    s5_traj = coord.simulate(s5_init_state, s5_ref, [s5_contact], num_steps=num_steps)

    scenarios_data["scenario_5_eccentric_rotation"] = {
        "title": "Station 5: Eccentric Contact Rotation",
        "description": "Eccentric lever arm creates net roll torque; rotates body attitude and builds L_x",
        "station_origin": (s5_x, s5_y, 0.0),
        "trajectory": s5_traj,
        "contacts": [s5_contact],
        "has_angular_momentum": True,
    }

    return scenarios_data


# =============================================================================
# 2. Blender 3D Scene Injection & Keyframing (Requires bpy)
# =============================================================================

def get_or_create_material(name: str, color_rgba: Tuple[float, float, float, float], roughness: float = 0.5, alpha: float = 1.0):
    """Retrieve or create Blender material with Principled BSDF shader."""
    import bpy
    mat = bpy.data.materials.get(name)
    if not mat:
        mat = bpy.data.materials.new(name=name)
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        if bsdf:
            bsdf.inputs["Base Color"].default_value = color_rgba
            if "Roughness" in bsdf.inputs:
                bsdf.inputs["Roughness"].default_value = roughness
            if alpha < 0.999 and "Alpha" in bsdf.inputs:
                bsdf.inputs["Alpha"].default_value = alpha
                mat.blend_method = "BLEND"
    return mat


def create_arrow_mesh_data(name: str, length: float = 1.0, stem_radius: float = 0.025, head_length: float = 0.15, head_radius: float = 0.065):
    """Generate reusable unit arrow mesh pointing along local +Z axis with base at (0, 0, 0)."""
    import bpy
    existing = bpy.data.meshes.get(name)
    if existing:
        return existing

    num_sides = 8
    stem_len = max(0.05, length - head_length)
    verts = []
    # Base ring 0
    for i in range(num_sides):
        ang = 2.0 * math.pi * i / num_sides
        verts.append((stem_radius * math.cos(ang), stem_radius * math.sin(ang), 0.0))
    # Stem top ring 1
    for i in range(num_sides):
        ang = 2.0 * math.pi * i / num_sides
        verts.append((stem_radius * math.cos(ang), stem_radius * math.sin(ang), stem_len))
    # Head base ring 2
    for i in range(num_sides):
        ang = 2.0 * math.pi * i / num_sides
        verts.append((head_radius * math.cos(ang), head_radius * math.sin(ang), stem_len))
    # Tip vertex
    tip_idx = len(verts)
    verts.append((0.0, 0.0, length))

    faces = []
    for i in range(num_sides):
        i_next = (i + 1) % num_sides
        # Stem quad
        faces.append((i, i_next, num_sides + i_next, num_sides + i))
        # Head cone triangle
        faces.append((2 * num_sides + i, 2 * num_sides + i_next, tip_idx))
        # Head collar
        faces.append((num_sides + i, num_sides + i_next, 2 * num_sides + i_next, 2 * num_sides + i))

    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    return mesh




def build_and_save_playground_with_dynamics(blend_path: str) -> Dict[str, Any]:
    """Load existing output/dynamics_playground.blend, inject dynamics, and save.

    Preserves 100% of existing surfaces, visuals, and lighting objects.
    """
    import bpy

    if not os.path.isfile(blend_path):
        raise FileNotFoundError(f"Target dynamics playground blend not found: {blend_path}")

    # 1. Open existing blend
    bpy.ops.wm.open_mainfile(filepath=blend_path)
    scene = bpy.context.scene

    # 2. Run numerical scenarios
    scenarios_data = run_dynamics_scenarios(num_steps=72, dt=1.0 / 24.0)

    # 3. Inject visual keyframes into dedicated collection
    inject_dynamics_visualization(scene, scenarios_data)

    # 4. Save file back to disk
    bpy.ops.wm.save_mainfile(filepath=blend_path)
    return scenarios_data
