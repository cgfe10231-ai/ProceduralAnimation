"""Unified Whole-Body Control Interface and Minimal Coordinator (Task 6F-D).

Physics-constraint-assisted procedural animation: establishes a unified, extensible
whole-body controller coordinating:
- Independent bilateral Hand IK (world position & 3D orientation targets, reach clamping).
- Independent bilateral Foot IK (world position, foot roll/pitch rotation, stance locks).
- Base floating frame targets (CharacterRoot world position & yaw, pelvis offset & tilt).
- Trunk FK targets (spine, neck, head).
- End-effector weights and enabled/disabled states.
- Non-destructive ROM validation via JointModel and evaluated IK rotation checks.
- Real-time Center of Mass (CoM) evaluation via rigid_link.
- Explicit detection and truthful reporting of reachability, ROM violations, and ROM-vs-target conflicts.
- 100% backward-compatible with existing MotionPlanner, MotionAction, and rig hierarchies.
"""

from __future__ import annotations

import math
import copy
from dataclasses import dataclass, field
from enum import Enum
from functools import partial
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple, Union

import bpy
from mathutils import Euler, Matrix, Quaternion, Vector

from src.config import PipelineConfig
from src.motion.joint_limits import (
    DEFAULT_HUMANOID_ROM_MODEL,
    ROM_MEASUREMENT_TOLERANCE_DEG,
    JointClampResult,
    JointModel,
    JointValidationResult,
    compute_two_bone_reach_bounds,
    extract_evaluated_bone_rotation_rad,
)
from src.motion.rigid_link import (
    DEMPSTER_WINTER_15_SEGMENT_MODEL,
    BodyMassDistribution,
    WholeBodyCoMResult,
    compute_whole_body_com,
)
from src.rig.arm_ik import (
    ARM_IK_CONSTRAINT_NAMES,
    ARM_IK_TARGET_NAMES,
    ARM_POLE_TARGET_NAMES,
    HAND_ROT_CONSTRAINT_NAMES,
    _REQUIRED_ARM_IK_BONE_NAMES,
    _resolve_arm_controls,
    get_arm_ik_state,
    reset_arm_ik,
    set_arm_ik_influence,
    set_hand_ik_target,
    setup_arm_ik,
)
from src.scene_transaction_integrity import (
    _ACTIVE_TRANSACTION_STACK,
    _arm_rig_transaction,
    _require_existing_arm_ik_controller_ownership,
    ensure_armature_session_identity,
    query_admission_gate_status,
)
from src.rig.foot_contact import (
    evaluate_foot_support,
    lock_foot_contact,
    unlock_foot_contact,
)
from src.rig.ik import (
    FOOT_ROT_CONSTRAINT_NAMES,
    IK_CONSTRAINT_NAMES,
    IK_TARGET_NAMES,
    POLE_TARGET_NAMES,
    _resolve_leg_controls,
    get_leg_ik_state,
    reset_leg_ik,
    set_foot_ik_target,
    setup_leg_ik,
)
from src.rig.pose import _resolve_bound_body_part, _resolve_rig_root, reset_pose

if TYPE_CHECKING:
    from src.motion.body_kinematics import BodyPoseSnapshot
    from src.motion.framework import MotionState


# =============================================================================
# Target Specifications
# =============================================================================

@dataclass
class EndEffectorTarget:
    """Independent spatial target specification for a single limb end effector (Hand or Foot)."""
    effector_id: str                                                  # "hand_L", "hand_R", "foot_L", "foot_R"
    target_world_xyz: Tuple[float, float, float]                      # World-space position in meters
    target_rotation_deg: Optional[Tuple[float, float, float]] = None  # World-space Euler rotation in degrees (roll, pitch, yaw)
    pole_hint_world_xyz: Optional[Tuple[float, float, float]] = None  # Optional pole vector guidance position
    enabled: bool = True                                              # True to activate IK; False to leave in FK mode
    weight: float = 1.0                                               # Blend weight / influence in [0.0, 1.0]
    is_locked: bool = False                                           # Foot ground support lock flag
    clamp_reach: bool = True                                          # Foot reach clamping; legacy no-op for hands
    clamp_ground: bool = True                                         # Clamp Z to prevent ground penetration when flat
    # [INTRODUCED 2026-11-30T16:22:37+08:00]
    # TASK: 7D-5
    # FUNCTION: EndEffectorTarget
    # PURPOSE: Carry an optional environment support point.
    # REASON: Keep it independent of the per-frame ankle and FootRotation commands.
    contact_anchor_world_xyz: Optional[Tuple[float, float, float]] = None


@dataclass
class WholeBodyControlTargets:
    """Unified container for all whole-body kinematic and posture targets at a discrete frame."""
    # End effectors
    hand_L: Optional[EndEffectorTarget] = None
    hand_R: Optional[EndEffectorTarget] = None
    foot_L: Optional[EndEffectorTarget] = None
    foot_R: Optional[EndEffectorTarget] = None

    # Base / Floating frame targets
    root_position: Optional[Tuple[float, float, float]] = None        # CharacterRoot world coordinates (x, y, z)
    root_yaw_deg: Optional[float] = None                              # CharacterRoot world heading yaw angle (deg)
    pelvis_location: Optional[Tuple[float, float, float]] = None      # Pelvis bone local translation offset (m)
    pelvis_rotation_deg: Optional[Tuple[float, float, float]] = None  # Pelvis bone local Euler rotation (deg)

    # Axial / Trunk FK posture targets
    spine_rotation_deg: Optional[Tuple[float, float, float]] = None   # spine bone local Euler rotation (deg)
    neck_rotation_deg: Optional[Tuple[float, float, float]] = None    # neck bone local Euler rotation (deg)
    head_rotation_deg: Optional[Tuple[float, float, float]] = None    # head bone local Euler rotation (deg)

    # Generic FK overrides for any bone
    fk_joint_rotations_deg: Dict[str, Tuple[float, float, float]] = field(default_factory=dict)

    root_orientation_quat_world: Optional[Tuple[float, float, float, float]] = None

    # [INTRODUCED 2026-11-30T00:34:12+08:00]
    # TASK: 7D-5 FIX-4
    # FUNCTION: WholeBodyControlTargets.leg_ik_seed_rotations_deg
    # PURPOSE: Carry optional candidate thigh and shin Euler seeds in degrees.
    # REASON: Keep native IK input separate from generic FK and preserve positional construction.
    leg_ik_seed_rotations_deg: Optional[Dict[str, Tuple[float, float, float]]] = None

    # [INTRODUCED 2026-11-30T18:55:51+08:00] TASK 7D-4. WholeBodyControlTargets.arm_ik_seed_rotations_deg carries coordinated upper-arm and forearm seeds separately from FK targets for native IK dispatch.
    arm_ik_seed_rotations_deg: Optional[Dict[str, Tuple[float, float, float]]] = None

    # Fluent Builder Helpers
    def set_hand(
        self,
        side: str,
        target_world_xyz: Tuple[float, float, float],
        rotation_deg: Optional[Tuple[float, float, float]] = None,
        pole_hint_xyz: Optional[Tuple[float, float, float]] = None,
        weight: float = 1.0,
        enabled: bool = True,
        clamp_reach: bool = True,
    ) -> WholeBodyControlTargets:
        """Set a complete world-space command for active hand IK.

        The legacy clamp_reach flag carries no hand projection authority.
        """
        from src.motion.upper_limb_trajectory import _validate_upper_limb_vector

        side_upper = side.upper()
        eff_id = f"hand_{side_upper}"
        if enabled:
            if isinstance(weight, bool) or not isinstance(weight, (int, float)):
                raise TypeError(f"{eff_id}.weight must be a finite int or float, got {type(weight).__name__}")
            if weight < 0.0 or weight > 1.0 or not math.isfinite(float(weight)):
                raise ValueError(f"{eff_id}.weight must be finite and within [0.0, 1.0], got {weight!r}")
            if weight > 0.0:
                target_world_xyz = _validate_upper_limb_vector(target_world_xyz, "target_world_xyz")
                rotation_deg = _validate_upper_limb_vector(rotation_deg, "rotation_deg")
                pole_hint_xyz = _validate_upper_limb_vector(pole_hint_xyz, "pole_hint_xyz")
        target = EndEffectorTarget(
            effector_id=eff_id,
            target_world_xyz=target_world_xyz,
            target_rotation_deg=rotation_deg,
            pole_hint_world_xyz=pole_hint_xyz,
            enabled=enabled,
            weight=weight,
            clamp_reach=clamp_reach,
        )
        if side_upper == "L":
            self.hand_L = target
        elif side_upper == "R":
            self.hand_R = target
        else:
            raise ValueError(f"Invalid hand side: {side}")
        return self

    def set_foot(
        self,
        side: str,
        target_world_xyz: Tuple[float, float, float],
        rotation_deg: Optional[Tuple[float, float, float]] = None,
        pole_hint_xyz: Optional[Tuple[float, float, float]] = None,
        weight: float = 1.0,
        is_locked: bool = False,
        enabled: bool = True,
        clamp_reach: bool = True,
        clamp_ground: bool = True,
        *,
        contact_anchor_world_xyz: Optional[Tuple[float, float, float]] = None,
    ) -> WholeBodyControlTargets:
        side_upper = side.upper()
        eff_id = f"foot_{side_upper}"
        target = EndEffectorTarget(
            effector_id=eff_id,
            target_world_xyz=target_world_xyz,
            target_rotation_deg=rotation_deg,
            pole_hint_world_xyz=pole_hint_xyz,
            enabled=enabled,
            weight=weight,
            is_locked=is_locked,
            clamp_reach=clamp_reach,
            clamp_ground=clamp_ground,
            contact_anchor_world_xyz=contact_anchor_world_xyz,
        )
        if side_upper == "L":
            self.foot_L = target
        elif side_upper == "R":
            self.foot_R = target
        else:
            raise ValueError(f"Invalid foot side: {side}")
        return self

    def set_root(
        self,
        position: Optional[Tuple[float, float, float]] = None,
        yaw_deg: Optional[float] = None,
        root_orientation_quat_world: Optional[Tuple[float, float, float, float]] = None,
    ) -> WholeBodyControlTargets:
        self.root_position = position
        self.root_yaw_deg = yaw_deg
        self.root_orientation_quat_world = root_orientation_quat_world
        return self

    def set_pelvis(
        self,
        location: Optional[Tuple[float, float, float]] = None,
        rotation_deg: Optional[Tuple[float, float, float]] = None,
    ) -> WholeBodyControlTargets:
        self.pelvis_location = location
        self.pelvis_rotation_deg = rotation_deg
        return self

    def set_trunk_posture(
        self,
        spine_deg: Optional[Tuple[float, float, float]] = None,
        neck_deg: Optional[Tuple[float, float, float]] = None,
        head_deg: Optional[Tuple[float, float, float]] = None,
    ) -> WholeBodyControlTargets:
        self.spine_rotation_deg = spine_deg
        self.neck_rotation_deg = neck_deg
        self.head_rotation_deg = head_deg
        return self


# =============================================================================
# Feedback and Reporting Structures
# =============================================================================

@dataclass(frozen=True)
class UnmetConstraint:
    """Detailed record of an unsatisfied physical or kinematic constraint."""
    category: str        # "REACHABILITY", "ROM_VIOLATION", "ROM_CONFLICT", "DISALLOWED_DOF"
    target_name: str     # e.g., "hand_L", "shin.R", "spine"
    description: str     # Human-readable explanation of why the constraint failed
    error_amount: float  # Quantitative metric of violation (meters or degrees)
    details: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class EndEffectorFeedback:
    """Evaluated execution metrics for a single end effector."""
    effector_id: str
    enabled: bool
    weight: float
    requested_world_xyz: Optional[Tuple[float, float, float]]
    actual_world_xyz: Optional[Tuple[float, float, float]]
    position_error_m: Optional[float]
    requested_rotation_deg: Optional[Tuple[float, float, float]] = None
    actual_rotation_deg: Optional[Tuple[float, float, float]] = None
    orientation_error_deg: Optional[float] = None
    is_reachable: Optional[bool] = None
    strictly_in_reach: Optional[bool] = None
    reach_distance_m: Optional[float] = None
    max_reach_m: float = 0.0
    requested_reach_distance_m: Optional[float] = None
    contact_anchor_world_xyz: Optional[Tuple[float, float, float]] = None
    knee_pole_world_xyz: Optional[Tuple[float, float, float]] = None


@dataclass
class WholeBodyControlResult:
    """Comprehensive output produced by WholeBodyController for a single execution frame."""
    success: bool                                         # True ONLY if all enabled targets are met without ROM violations
    end_effectors: Dict[str, EndEffectorFeedback]         # Per-effector tracking feedback
    rom_validation: JointValidationResult                 # Evaluated ROM check result across all joints
    com_result: WholeBodyCoMResult                        # Evaluated whole-body CoM
    unmet_constraints: List[UnmetConstraint]              # Explicit list of unmet constraints with failure reasons
    root_world_position: Tuple[float, float, float]       # Actual evaluated root position
    pelvis_world_position: Tuple[float, float, float]     # Actual evaluated pelvis position
    max_end_effector_error_m: float                       # Maximum position error among active effectors
    has_rom_violation: bool                               # True if any joint exceeds anatomical ROM
    is_all_reachable: bool                                # True if all requested targets are within kinematic reach

    def summary(self) -> str:
        status_str = "SUCCESS" if self.success else "FAILED / UNMET CONSTRAINTS"
        lines = [
            f"[WholeBodyControlResult: {status_str}]",
            f"  Root: ({self.root_world_position[0]:.3f}, {self.root_world_position[1]:.3f}, {self.root_world_position[2]:.3f}) | Pelvis: ({self.pelvis_world_position[0]:.3f}, {self.pelvis_world_position[1]:.3f}, {self.pelvis_world_position[2]:.3f})",
            f"  CoM World: ({self.com_result.com_world.x:.4f}, {self.com_result.com_world.y:.4f}, {self.com_result.com_world.z:.4f}) m",
            f"  Max End-Effector Error: {self.max_end_effector_error_m * 1000:.3f} mm | ROM Valid: {not self.has_rom_violation} | All Reachable: {self.is_all_reachable}",
        ]
        for eff_id, fb in self.end_effectors.items():
            if fb.enabled:
                rot_info = f", rot_err={fb.orientation_error_deg:.2f} deg" if fb.orientation_error_deg is not None else ""
                lines.append(
                    f"  - {eff_id:8s}: err={fb.position_error_m * 1000:.3f} mm (dist={fb.reach_distance_m:.3f}/{fb.max_reach_m:.3f}m, reachable={fb.is_reachable}{rot_info})"
                )
        if self.unmet_constraints:
            lines.append(f"  Unmet Constraints ({len(self.unmet_constraints)}):")
            for uc in self.unmet_constraints:
                lines.append(f"    * [{uc.category}] {uc.target_name}: {uc.description} (metric={uc.error_amount:.4f})")
        return "\n".join(lines)


# =============================================================================
# WholeBodyController Class
# =============================================================================

class WholeBodyController:
    """Minimal unified whole-body coordinator integrating FK, IK, ROM, and CoM.

    Reuses existing Blender constraints, Arm IK, Leg IK, rigid_link CoM, and JointModel ROM.
    Does NOT construct a secondary IK solver or alter rig hierarchies.
    """

    def __init__(
        self,
        armature_obj: Optional[bpy.types.Object] = None,
        root_obj: Optional[bpy.types.Object] = None,
        joint_model: Optional[JointModel] = None,
        mass_distribution: Optional[BodyMassDistribution] = None,
        config: Optional[PipelineConfig] = None,
        *,
        sequence_initial_state: Optional["MotionState"] = None,
    ) -> None:
        self.config = config or PipelineConfig()
        if armature_obj is None:
            armature_obj = bpy.data.objects.get("CharacterArmature")
        if armature_obj is None or armature_obj.type != "ARMATURE":
            raise RuntimeError("Valid CharacterArmature object not found in scene")
        self.armature_obj = armature_obj

        # [UPDATED 2026-12-03T15:38:02+08:00] TASK: 全身统一架构收敛 / 6-1
        # WholeBodyController.__init__ resolves the assembly Root before initialization can write.
        self.root_obj = _resolve_rig_root(
            self.armature_obj, root_obj,
            allow_unparented=sequence_initial_state is None and root_obj is None,
        )

        self.joint_model = DEFAULT_HUMANOID_ROM_MODEL if joint_model is None else joint_model
        self.mass_distribution = mass_distribution or DEMPSTER_WINTER_15_SEGMENT_MODEL

        # The WBC constructor must not mutate Leg IK before discovering an
        # Armature-wide Arm IK admission failure (CLEANUP_PENDING / FAILED).
        self._require_arm_ik_frame_admission()
        # [UPDATED 2026-12-03T14:56:51+08:00] TASK: 全身统一架构收敛 / 6-1
        # WholeBodyController.__init__ verifies lower-limb ownership before cleanup or pose writes.
        _resolve_leg_controls(
            self.armature_obj,
            allow_missing=True,
        )

        # [UPDATED 2026-12-02T21:44:51+08:00]
        # TASK: 全身统一架构收敛 / 4-2
        # FUNCTION: WholeBodyController.__init__
        # PURPOSE: Initialize the sequence Root and bones after resource admission.
        # REASON: Keep initial pose writes and native IK setup in the same controller.
        if sequence_initial_state is not None:
            # [UPDATED 2026-12-02T23:30:55+08:00]
            # TASK: 全身统一架构收敛 / 4-5
            # FUNCTION: WholeBodyController.__init__
            # PURPOSE: Clear the sequence's old animation before initializing the pose.
            # REASON: Keep cleanup and initialization under the existing resource admission.
            from src.motion.framework import _set_runtime_scene_time
            from src.animation.initialization import _clear_existing_animation_data

            # [UPDATED 2026-12-04T14:58:56+08:00] TASK: 动画专项 / 3-1
            # FUNCTION: WholeBodyController.__init__
            # SOURCE: src/animation/sequence.py:_clear_existing_animation_data
            # PURPOSE: Confirm the existing rig and bound controller resources before animation cleanup.
            # REASON: Keep human resource ownership and selection in WBC.
            # [UPDATED 2026-12-02T23:30:55+08:00]
            # TASK: 全身统一架构收敛 / 4-5
            # FUNCTION: _clear_existing_animation_data
            # PURPOSE: Resolve bound controllers and clear each rig object once.
            # REASON: Use current constraint bindings and preserve upper-limb ownership admission.

            arm_obj = self.armature_obj
            root_obj = self.root_obj
            # [UPDATED 2026-12-03T15:38:02+08:00] TASK: 全身统一架构收敛 / 6-1
            # _clear_existing_animation_data selects only the assembly Root and verified controls.
            if root_obj is not None or arm_obj.parent is not None:
                root_obj = _resolve_rig_root(arm_obj, root_obj)
            targets = [arm_obj]
            if root_obj is not None:
                targets.append(root_obj)

            _require_existing_arm_ik_controller_ownership(
                arm_obj,
                scope="sequence_animation_cleanup",
            )

            # [UPDATED 2026-12-03T14:56:51+08:00] TASK: 全身统一架构收敛 / 6-1
            # _clear_existing_animation_data verifies lower-limb bindings before clearing any animation.
            targets.extend(
                _resolve_leg_controls(
                    arm_obj, allow_missing=True
                ).values()
            )

            targets.extend(_resolve_arm_controls(arm_obj, allow_missing=True).values())
            _clear_existing_animation_data(targets)
            # [UPDATED 2026-12-03T18:46:03+08:00] TASK: 全身统一架构收敛 / 6-2
            # WholeBodyController.__init__ establishes the initial scene time after admission and cleanup.
            _set_runtime_scene_time(bpy.context.scene, sequence_initial_state.frame, 0.0)
            self.root_obj.location = Vector(sequence_initial_state.position)
            if sequence_initial_state.root_orientation_quat_world is not None:
                self.root_obj.rotation_mode = "QUATERNION"
                self.root_obj.rotation_quaternion = Quaternion(
                    sequence_initial_state.root_orientation_quat_world
                )
            else:
                self.root_obj.rotation_mode = "XYZ"
                self.root_obj.rotation_euler = tuple(
                    math.radians(a) for a in sequence_initial_state.orientation_deg
                )
            reset_pose(self.armature_obj)

        # Ensure IK constraints exist on the rig
        # [INTRODUCED 2026-12-02T20:48:47+08:00]
        # TASK: 全身统一架构收敛 / 3-9
        # FUNCTION: WholeBodyController.__init__
        # PURPOSE: Initialize both native IK chains with the controller's joint model.
        # REASON: Use the same anatomical specifications for setup and frame execution.
        setup_leg_ik(self.armature_obj, joint_model=self.joint_model)
        setup_arm_ik(self.armature_obj, initial_influence=0.0, joint_model=self.joint_model)
        # [UPDATED 2026-12-02T21:44:51+08:00]
        # TASK: 全身统一架构收敛 / 4-2
        # FUNCTION: WholeBodyController.__init__
        # PURPOSE: Reset both arms through the existing transaction entrypoint for a new sequence.
        # REASON: Existing Arm IK controls and influences can outlive setup.
        if sequence_initial_state is not None:
            self._require_arm_ik_frame_admission()
            _resolve_arm_controls(self.armature_obj)
            reset_arm_ik(self.armature_obj)

    def _require_arm_ik_frame_admission(self) -> None:
        """Fail closed before any WBC-controlled Blender scene mutation.

        Registration resolves the current live Armature identity. The existing
        Arm IK public gate determines whether that identity is writable.
        This method never repairs, clears, or bypasses isolation records.
        """
        session = ensure_armature_session_identity(self.armature_obj)
        gate = query_admission_gate_status(
            arm=self.armature_obj,
            session_id=session.registry_session_id,
        )
        if gate.get("can_admit") is True:
            # Shared Arm IK ownership admission, before Leg IK initialization
            # and before any WholeBodyController frame writes.
            _require_existing_arm_ik_controller_ownership(
                self.armature_obj, scope='WholeBodyController',
            )
            return
        raise RuntimeError(
            "WBC_FRAME_ADMISSION_REJECTED: Arm IK admission denied before scene writes "
            f"(session_id={session.registry_session_id}, "
            f"cleanup_pending={gate.get('cleanup_pending_blocked')}, "
            f"failed_isolation={gate.get('failed_isolation_blocked')}, "
            f"identity_valid={gate.get('identity_valid')}, "
            f"pending_transactions={gate.get('pending_cleanup_transaction_ids')}, "
            f"identity_reasons={gate.get('identity_reasons')})"
        )

    # WBC-02: A frame is one failure domain across Root, pose/FK, Leg and Arm IK.
    # This is a logical boundary only; physical six-layer extraction comes later.
    _WBC_FOOT_METADATA_KEYS = (
        "is_locked",
        "contact_world_xyz",
        "locked_ankle_world_xyz",
        "target_rotation_deg",
        "locked_foot_head_xyz",
        "locked_foot_tail_xyz",
        "locked_foot_center_xyz",
        "locked_foot_min_z",
    )

    @staticmethod
    def _wbc_clone_idprop(value: Any) -> Any:
        """Copy Blender IDProperty values to detached Python-native snapshots."""
        if isinstance(value, (str, bool, int, float, type(None))):
            return value
        if hasattr(value, "to_list"):
            return [WholeBodyController._wbc_clone_idprop(v) for v in value.to_list()]
        if isinstance(value, Mapping) or hasattr(value, "items"):
            return {str(k): WholeBodyController._wbc_clone_idprop(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [WholeBodyController._wbc_clone_idprop(v) for v in value]
        return copy.deepcopy(value)

    @staticmethod
    def _wbc_verify_live_object(obj: bpy.types.Object, expected_ptr: int, label: str) -> None:
        """A same-named replacement is never the original Blender resource."""
        try:
            actual_ptr = int(obj.as_pointer())
            is_registered = any(
                candidate == obj and int(candidate.as_pointer()) == expected_ptr
                for candidate in bpy.data.objects
            )
        except BaseException as exc:
            raise RuntimeError(f"WBC_FRAME_IDENTITY_UNVERIFIED: {label}: {exc}") from exc
        if actual_ptr != expected_ptr or not is_registered:
            raise RuntimeError(
                f"WBC_FRAME_IDENTITY_UNVERIFIED: {label}: live pointer changed "
                f"({actual_ptr} != {expected_ptr}) or original object is absent"
            )

    @staticmethod
    def _wbc_object_snapshot(obj: bpy.types.Object, label: str, foot: bool = False) -> Dict[str, Any]:
        ptr = int(obj.as_pointer())
        WholeBodyController._wbc_verify_live_object(obj, ptr, label)
        parent = obj.parent
        parent_ptr = int(parent.as_pointer()) if parent is not None else None
        if parent is not None:
            WholeBodyController._wbc_verify_live_object(parent, parent_ptr, f"{label}.parent")
        meta = {}
        if foot:
            meta = {
                key: WholeBodyController._wbc_clone_idprop(obj[key])
                for key in WholeBodyController._WBC_FOOT_METADATA_KEYS
                if key in obj
            }
        return {
            "ref": obj,
            "ptr": ptr,
            "parent": parent,
            "parent_ptr": parent_ptr,
            "matrix_parent_inverse": obj.matrix_parent_inverse.copy(),
            "matrix_world": obj.matrix_world.copy(),
            "rotation_mode": str(obj.rotation_mode),
            "location": obj.location.copy(),
            "rotation_euler": obj.rotation_euler.copy(),
            "rotation_quaternion": obj.rotation_quaternion.copy(),
            "rotation_axis_angle": tuple(obj.rotation_axis_angle),
            "scale": obj.scale.copy(),
            "delta_location": obj.delta_location.copy(),
            "delta_rotation_euler": obj.delta_rotation_euler.copy(),
            "delta_rotation_quaternion": obj.delta_rotation_quaternion.copy(),
            "delta_scale": obj.delta_scale.copy(),
            "foot": foot,
            "metadata": meta,
        }

    # [INTRODUCED 2026-12-03T15:38:02+08:00] TASK: 全身统一架构收敛 / 6-1
    # _resolve_frame_resources records original bindings so every frame stage uses the same objects.
    def _resolve_frame_resources(self) -> Dict[str, Any]:
        arm = self.armature_obj
        root = _resolve_rig_root(arm, self.root_obj)
        bones = {bone.name: bone for bone in arm.pose.bones}
        leg_controls = _resolve_leg_controls(arm)
        arm_controls = _resolve_arm_controls(arm)
        foot_meshes = {side: _resolve_bound_body_part(arm, f"Foot_{side}") for side in ("L", "R")}
        constraints = {
            (bone_name, names[side]): bones[bone_name].constraints[names[side]]
            for side in ("L", "R")
            for bone_name, names in (
                (f"shin.{side}", IK_CONSTRAINT_NAMES),
                (f"foot.{side}", FOOT_ROT_CONSTRAINT_NAMES),
                (f"forearm.{side}", ARM_IK_CONSTRAINT_NAMES),
                (f"hand.{side}", HAND_ROT_CONSTRAINT_NAMES),
            )
        }
        resources = {
            "arm": arm, "root": root, "bones": bones, "constraints": constraints,
            "leg_controls": leg_controls, "arm_controls": arm_controls, "foot_meshes": foot_meshes,
        }
        resources["pointers"] = {
            group: {key: int(obj.as_pointer()) for key, obj in resources[group].items()}
            for group in ("bones", "constraints", "leg_controls", "arm_controls", "foot_meshes")
        }
        resources["arm_ptr"] = int(arm.as_pointer())
        resources["root_ptr"] = int(root.as_pointer())
        return resources

    # [INTRODUCED 2026-12-03T15:38:02+08:00] TASK: 全身统一架构收敛 / 6-1
    # _verify_frame_resource_identity checks the recorded references and bindings
    # so later stages reject replacements instead of selecting them.
    # [UPDATED 2026-12-03T17:47:29+08:00] TASK: 全身统一架构收敛 / 6-1
    # _verify_frame_resource_identity shares the WBC-owned checks between execution
    # and restore so resources outside WBC recovery do not block compensation.
    def _verify_frame_resource_identity(
        self, resources: Dict[str, Any], *, restore_only: bool = False,
    ) -> None:
        arm, root = resources["arm"], resources["root"]
        if arm != self.armature_obj or root != self.root_obj:
            raise RuntimeError("WBC_FRAME_IDENTITY_UNVERIFIED: frame rig differs from the controller rig")
        self._wbc_verify_live_object(arm, resources["arm_ptr"], "armature")
        self._wbc_verify_live_object(root, resources["root_ptr"], "root")
        pointers = resources["pointers"]
        bones = resources["bones"]
        if {bone.name for bone in arm.pose.bones} != bones.keys():
            raise RuntimeError("WBC_FRAME_IDENTITY_UNVERIFIED: pose bone set changed")
        for name, bone in bones.items():
            current = arm.pose.bones.get(name)
            if current is None or current != bone or int(current.as_pointer()) != pointers["bones"][name]:
                raise RuntimeError(f"WBC_FRAME_IDENTITY_UNVERIFIED: PoseBone {name}")
        _resolve_leg_controls(arm, frame_resources=resources)
        if restore_only:
            return

        from src.scene_transaction_integrity.layer3 import _controller_is_borrowed_by_other_armature

        _resolve_rig_root(arm, root)
        constraints = resources["constraints"]
        for side in ("L", "R"):
            ik_key = (f"forearm.{side}", ARM_IK_CONSTRAINT_NAMES[side])
            rotation_key = (f"hand.{side}", HAND_ROT_CONSTRAINT_NAMES[side])
            for key in (ik_key, rotation_key):
                bone_name, name = key
                current = bones[bone_name].constraints.get(name)
                if (
                    current is None
                    or current != constraints[key]
                    or int(current.as_pointer()) != pointers["constraints"][key]
                ):
                    raise RuntimeError(f"WBC_FRAME_IDENTITY_UNVERIFIED: constraint {bone_name}/{name}")
            ik = constraints[ik_key]
            rotation = constraints[rotation_key]
            for field, name in (
                ("target", ARM_IK_TARGET_NAMES[side]), ("pole_target", ARM_POLE_TARGET_NAMES[side]),
            ):
                original = resources["arm_controls"][name]
                ptr = pointers["arm_controls"][name]
                current = getattr(ik, field)
                self._wbc_verify_live_object(original, ptr, name)
                if (
                    current is None or current != original or int(current.as_pointer()) != ptr
                    or original.name != name
                    or _controller_is_borrowed_by_other_armature(arm, original, (side, field))
                ):
                    raise RuntimeError(f"WBC_FRAME_IDENTITY_UNVERIFIED: binding for {name}")
            target = rotation.target
            target_name = ARM_IK_TARGET_NAMES[side]
            if (target is None or target != resources["arm_controls"][target_name]
                    or int(target.as_pointer()) != pointers["arm_controls"][target_name]):
                raise RuntimeError(f"WBC_FRAME_IDENTITY_UNVERIFIED: rotation target for {side}")
            mesh = resources["foot_meshes"][side]
            self._wbc_verify_live_object(mesh, pointers["foot_meshes"][side], f"Foot_{side}")
            _resolve_bound_body_part(arm, f"Foot_{side}", original=mesh)

    # [INTRODUCED 2026-12-02T14:48:54+08:00]
    # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
    # FUNCTION: KinematicBridgeExecutor.execute_frame
    # PURPOSE: Read the configured native hinge ranges for this frame.
    # REASON: The actuator domain consumes rig limits without defining anatomical coordinates.
    # [INTRODUCED 2026-12-03T23:22:49+08:00] TASK: Bridge拆分 / 4
    # FUNCTION: _read_native_hinge_limits
    # SOURCE: KinematicBridgeExecutor.execute_frame
    # PURPOSE: Read the native hinge ranges of the selected frame resources.
    # REASON: Keep read-only actuator configuration access with WBC.
    def _read_native_hinge_limits(
        self, observed_pose: BodyPoseSnapshot, frame_resources: Dict[str, Any],
    ) -> Dict[str, Tuple[float, float]]:
        from src.motion.contact_model import LIMB_TO_BONE_NAME

        native_hinge_limits = {}
        for limb in observed_pose.limb_constraint_influences:
            hinge_name = observed_pose.bone_parent_names[LIMB_TO_BONE_NAME[limb]]
            hinge = frame_resources["bones"][hinge_name]
            if hinge.use_ik_limit_x:
                native_hinge_limits[hinge_name] = (hinge.ik_min_x, hinge.ik_max_x)
        return native_hinge_limits


    # [INTRODUCED 2026-12-02T13:39:21+08:00]
    # TASK: 全身统一架构收敛 / Bridge 多重生产路径与控制权收敛
    # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
    # PURPOSE: Verify native IK feedback for every production candidate.
    # REASON: The articulated posture checks also apply when no physical interval was integrated.
    # [INTRODUCED 2026-11-29T22:04:51+08:00]
    # TASK: 7D-5 FIX-2
    # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
    # PURPOSE: Sample the controller transforms and joint orientations after production IK evaluation.
    # REASON: Distinguish finite candidates from actual controller writes and evaluated feedback in precommit.
    # [INTRODUCED 2026-12-02T14:47:49+08:00]
    # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
    # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
    # PURPOSE: Verify the whole candidate against evaluated geometry inside the existing precommit callback.
    # REASON: Native controller checks alone do not validate the Root, axial joints, shoulders and direct limb execution.
    # [INTRODUCED 2026-12-03T23:22:49+08:00] TASK: Bridge拆分 / 4
    # FUNCTION: _verify_coordinated_pose
    # SOURCE: KinematicBridgeExecutor._prepare_frame_result
    # PURPOSE: Compare measured execution with the candidate and update frame-local evidence.
    # REASON: Keep native execution feedback verification with WBC.
    def _verify_coordinated_pose(
        self, pose: BodyPoseSnapshot, coordination_evidence: Dict[str, Any], frame_resources: Dict[str, Any],
    ) -> None:
        from src.motion.body_kinematics import relative_angular_velocity

        candidate_pose = coordination_evidence.pop("candidate_pose")
        position_limit = 0.005
        rotation_limit = math.radians(1.0)
        if set(candidate_pose.bone_world_matrices) != set(pose.bone_world_matrices):
            raise ValueError("ARTICULATED_TRACKING_FAILURE: actual and candidate bone topology differ")
        configuration_errors = {}
        for bone, candidate_matrix in candidate_pose.bone_world_matrices.items():
            actual_matrix = Matrix(pose.bone_world_matrices[bone])
            expected_matrix = Matrix(candidate_matrix)
            position_error = math.dist(actual_matrix.translation, expected_matrix.translation)
            rotation_error = relative_angular_velocity(
                expected_matrix.to_quaternion(), actual_matrix.to_quaternion(), 1.0, frame="world",
            ).length
            if (not math.isfinite(position_error) or position_error > position_limit
                    or not math.isfinite(rotation_error) or rotation_error > rotation_limit):
                # [INTRODUCED 2026-12-10T20:52:39+08:00] TASK FB-F16-2
                # FUNCTION: WholeBodyController._verify_coordinated_pose
                # PURPOSE: Identify a finite tracking rejection at its producer.
                # REASON: Bridge must distinguish candidate mismatch from invalid measurements and rig failures.
                failure = ValueError(
                    f"ARTICULATED_TRACKING_FAILURE: {bone} candidate pose error "
                    f"{position_error:.9g} m, {math.degrees(rotation_error):.9g} deg"
                )
                if math.isfinite(position_error) and math.isfinite(rotation_error):
                    failure.execution_candidate_rejection = {
                        "kind": "finite_configuration_mismatch",
                        "part": bone,
                        "position_error_m": position_error,
                        "rotation_error_rad": rotation_error,
                    }
                raise failure
            configuration_errors[bone] = (position_error, rotation_error)
        root_position_error = math.dist(candidate_pose.root_position, pose.root_position)
        root_rotation_error = relative_angular_velocity(
            Quaternion(candidate_pose.root_orientation_quat), Quaternion(pose.root_orientation_quat),
            1.0, frame="world",
        ).length
        if (not math.isfinite(root_position_error) or root_position_error > position_limit
                or not math.isfinite(root_rotation_error) or root_rotation_error > rotation_limit):
            failure = ValueError(
                f"ARTICULATED_TRACKING_FAILURE: CharacterRoot candidate pose error "
                f"{root_position_error:.9g} m, {math.degrees(root_rotation_error):.9g} deg"
            )
            if math.isfinite(root_position_error) and math.isfinite(root_rotation_error):
                failure.execution_candidate_rejection = {
                    "kind": "finite_configuration_mismatch",
                    "part": "CharacterRoot",
                    "position_error_m": root_position_error,
                    "rotation_error_rad": root_rotation_error,
                }
            raise failure
        configuration_errors["CharacterRoot"] = (root_position_error, root_rotation_error)

        # [INTRODUCED 2026-12-02T14:49:16+08:00]
        # TASK: 全身统一架构收敛 / 唯一全身构型底座与接触驱动控制权收敛
        # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
        # PURPOSE: Compare commanded native participation with measured actuator weights.
        # REASON: An aligned endpoint alone cannot prove that the rig executed the admitted configuration.
        native_commands = coordination_evidence["ik_controller_targets"]
        for limb, measured_influences in pose.limb_constraint_influences.items():
            expected_influence = 1.0 if limb in native_commands else 0.0
            if any(value != expected_influence for value in measured_influences.values()):
                raise ValueError(f"ARTICULATED_TRACKING_FAILURE: {limb} actual actuator influence differs from command")
        actual_ik_controls = {}
        actual_world = pose.bone_world_matrices
        for limb, command in native_commands.items():
            side = limb[-1]
            is_foot = limb.startswith("foot")
            # [UPDATED 2026-12-03T14:56:51+08:00] TASK: 全身统一架构收敛 / 6-1
            # _prepare_frame_result reads the executing armature's bound controls for actual feedback.
            if is_foot:
                controls = frame_resources["leg_controls"]
                ik_obj = controls[IK_TARGET_NAMES[side]]
                pole_obj = controls[POLE_TARGET_NAMES[side]]
            else:
                controls = frame_resources["arm_controls"]
                ik_obj = controls[ARM_IK_TARGET_NAMES[side]]
                pole_obj = controls[ARM_POLE_TARGET_NAMES[side]]

            ik_matrix = ik_obj.matrix_world
            pole_world = tuple(pole_obj.matrix_world.translation)
            if (not all(math.isfinite(v) for v in (*ik_matrix.translation, *pole_world))
                    or (command["pole_world_xyz"] is not None
                        and math.dist(pole_world, command["pole_world_xyz"]) > 1e-5)):
                raise ValueError(f"ARTICULATED_TRACKING: {limb} executed Pole differs from command")
            rotations = {}
            errors = {}
            candidates = command["candidate_joint_rotations_rad"]
            for bone, candidate in candidates.items():
                parent = pose.bone_parent_names[bone]
                actual_local = (
                    Matrix(pose.bone_rest_parent_matrices[bone]).inverted()
                    @ Matrix(actual_world[parent]).inverted() @ Matrix(actual_world[bone])
                )
                actual_rotation = actual_local.to_quaternion()
                rotations[bone] = tuple(actual_rotation)
                errors[bone] = relative_angular_velocity(
                    Euler(candidate, "XYZ").to_quaternion(), actual_rotation,
                    1.0, frame="world",
                ).length

            # [INTRODUCED 2026-11-29T22:21:26+08:00]
            # TASK: 7D-5 FIX-2
            # FUNCTION: KinematicBridgeExecutor._prepare_frame_result
            # PURPOSE: Gate measured IK joint rotations and hinge positions in precommit.
            # REASON: Reject candidates that the native rig does not reproduce before frame state is published.
            for bone, error in errors.items():
                if not math.isfinite(error) or error > rotation_limit:
                    failure = ValueError(
                        f"ARTICULATED_TRACKING_FAILURE: {limb}/{bone} candidate joint error "
                        f"{math.degrees(error):.9g} deg"
                    )
                    if math.isfinite(error):
                        failure.execution_candidate_rejection = {
                            "kind": "finite_configuration_mismatch",
                            "part": f"{limb}/{bone}",
                            "rotation_error_rad": error,
                        }
                    raise failure

            hinge = f"shin.{side}" if is_foot else f"forearm.{side}"
            actual_hinge = tuple(Matrix(actual_world[hinge]).translation)
            candidate_hinge = command["candidate_hinge_world_xyz"]
            hinge_error = math.dist(actual_hinge, candidate_hinge)
            if not math.isfinite(hinge_error) or hinge_error > position_limit:
                failure = ValueError(
                    f"ARTICULATED_TRACKING_FAILURE: {limb} hinge tracking error {hinge_error:.9g} m"
                )
                if math.isfinite(hinge_error):
                    failure.execution_candidate_rejection = {
                        "kind": "finite_configuration_mismatch",
                        "part": f"{limb}/{hinge}",
                        "position_error_m": hinge_error,
                    }
                raise failure

            actual_ik_controls[limb] = {
                "controller_endpoint_world_xyz": tuple(ik_matrix.translation),
                "controller_orientation_quat_world": tuple(ik_matrix.to_quaternion()),
                "controller_pole_world_xyz": pole_world,
                "actual_endpoint_world_xyz": tuple(pose.end_effectors[limb]),
                "actual_joint_quaternions": rotations,
                "candidate_joint_rotation_error_rad": errors,
                "actual_hinge_world_xyz": actual_hinge,
                "candidate_hinge_error_m": hinge_error,
                "constraint_influences": dict(pose.limb_constraint_influences[limb]),
            }
        coordination_evidence.update(
            actual_ik_controls=actual_ik_controls,
            actual_configuration_errors=configuration_errors,
            actual_tracking_satisfied=True,
        )

    def _wbc_capture_frame_state(self, frame_resources: Dict[str, Any]) -> Dict[str, Any]:
        """Read-only pre-frame snapshot of every non-Arm-IK WBC-controlled write."""
        arm = frame_resources["arm"]
        entries: Dict[str, Dict[str, Any]] = {}
        entries["root"] = self._wbc_object_snapshot(frame_resources["root"], "root")
        entries["armature"] = self._wbc_object_snapshot(arm, "armature")
        # Foot controllers must already be initialized. Refuse before any frame
        # write rather than letting legacy leg code create untracked resources.
        # [UPDATED 2026-12-03T14:56:51+08:00] TASK: 全身统一架构收敛 / 6-1
        # _wbc_capture_frame_state snapshots the leg resources actually bound to the rig.
        leg_controls = frame_resources["leg_controls"]
        for label in ("FootIK.L", "FootIK.R", "KneePole.L", "KneePole.R"):
            obj = leg_controls[label]
            entries[label] = self._wbc_object_snapshot(obj, label, foot=True)
        # [UPDATED 2026-12-03T20:32:01+08:00] TASK: 全身统一架构收敛 / 6-3
        # _wbc_capture_frame_state records evaluated bone and managed leg-constraint evidence
        # so final verification can compare the whole rig after both restore participants finish.
        bones: Dict[str, Dict[str, Any]] = {}
        for pb in frame_resources["bones"].values():
            bones[pb.name] = {
                "ref": pb,
                "ptr": int(pb.as_pointer()),
                "location": pb.location.copy(),
                "rotation_mode": str(pb.rotation_mode),
                "rotation_euler": pb.rotation_euler.copy(),
                "rotation_quaternion": pb.rotation_quaternion.copy(),
                "rotation_axis_angle": tuple(pb.rotation_axis_angle),
                "scale": pb.scale.copy(),
                "matrix_basis": pb.matrix_basis.copy(),
                "matrix": pb.matrix.copy(),
            }
        leg_constraints = {}
        for side in ("L", "R"):
            for key in ((f"shin.{side}", IK_CONSTRAINT_NAMES[side]),
                        (f"foot.{side}", FOOT_ROT_CONSTRAINT_NAMES[side])):
                constraint = frame_resources["constraints"][key]
                leg_constraints[key] = (float(constraint.influence), bool(constraint.mute))
        return {"resources": frame_resources, "objects": entries, "bones": bones,
                "leg_constraints": leg_constraints}

    # [UPDATED 2026-12-03T20:32:01+08:00] TASK: 全身统一架构收敛 / 6-3
    # _wbc_max_difference rejects incomplete and non-finite evidence before comparing values.
    @staticmethod
    def _wbc_max_difference(actual: Any, expected: Any) -> float:
        actual_values = tuple(float(value) for value in actual)
        expected_values = tuple(float(value) for value in expected)
        if len(actual_values) != len(expected_values):
            raise ValueError("WBC recovery evidence has mismatched lengths")
        if not all(math.isfinite(value) for value in (*actual_values, *expected_values)):
            raise ValueError("WBC recovery evidence contains non-finite values")
        return max((abs(a - b) for a, b in zip(actual_values, expected_values)), default=0.0)

    # [INTRODUCED 2026-12-03T20:32:01+08:00] TASK: 全身统一架构收敛 / 6-3
    # _wbc_preflight_frame_restore moves the identity checks ahead of all coordinated recovery writes.
    def _wbc_preflight_frame_restore(self, snap: Dict[str, Any]) -> None:
        if not snap:
            return
        self._verify_frame_resource_identity(
            snap["resources"],
            restore_only=True,
        )
        # [UPDATED 2026-12-03T14:56:51+08:00] TASK: 全身统一架构收敛 / 6-1
        # _wbc_restore_frame_state checks current leg bindings before writing original resources.
        for label, data in snap["objects"].items():
            parent = data["parent"]
            if parent is not None:
                self._wbc_verify_live_object(parent, data["parent_ptr"], f"{label}.original_parent")

    # [UPDATED 2026-12-03T20:32:01+08:00] TASK: 全身统一架构收敛 / 6-3
    # _wbc_restore_frame_state writes WBC-owned state while Layer 5 restores its six arm pose bones.
    def _wbc_restore_frame_state(self, snap: Dict[str, Any]) -> None:
        """Restore original WBC-owned state after resource preflight."""
        if not snap:
            return
        for label, data in snap["objects"].items():
            obj = data["ref"]
            obj.parent = data["parent"]
            obj.matrix_parent_inverse = data["matrix_parent_inverse"].copy()
            obj.rotation_mode = data["rotation_mode"]
            obj.location = data["location"].copy()
            obj.rotation_euler = data["rotation_euler"].copy()
            obj.rotation_quaternion = data["rotation_quaternion"].copy()
            obj.rotation_axis_angle = data["rotation_axis_angle"]
            obj.scale = data["scale"].copy()
            obj.delta_location = data["delta_location"].copy()
            obj.delta_rotation_euler = data["delta_rotation_euler"].copy()
            obj.delta_rotation_quaternion = data["delta_rotation_quaternion"].copy()
            obj.delta_scale = data["delta_scale"].copy()
            if data["foot"]:
                for key in self._WBC_FOOT_METADATA_KEYS:
                    if key in data["metadata"]:
                        obj[key] = self._wbc_clone_idprop(data["metadata"][key])
                    elif key in obj:
                        del obj[key]

        for name, data in snap["bones"].items():
            if name in _REQUIRED_ARM_IK_BONE_NAMES:
                continue
            bone = data["ref"]
            bone.rotation_mode = data["rotation_mode"]
            bone.location = data["location"].copy()
            bone.rotation_euler = data["rotation_euler"].copy()
            bone.rotation_quaternion = data["rotation_quaternion"].copy()
            bone.rotation_axis_angle = data["rotation_axis_angle"]
            bone.scale = data["scale"].copy()
            bone.matrix_basis = data["matrix_basis"].copy()

    # [INTRODUCED 2026-12-03T20:32:01+08:00] TASK: 全身统一架构收敛 / 6-3
    # _wbc_verify_restored_frame_state proves the final evaluated rig and scene time
    # after Layer 5 recovery and the coordinator's dependency graph update.
    def _wbc_verify_restored_frame_state(
        self, snap: Dict[str, Any], *, verify_scene_time: Optional[Callable[[], None]] = None,
    ) -> None:
        if not snap:
            raise RuntimeError("WBC_FRAME_ROLLBACK_UNVERIFIED: missing WBC recovery snapshot")
        self._wbc_preflight_frame_restore(snap)
        tol = 1e-5
        for label, data in snap["objects"].items():
            obj = data["ref"]
            cur_parent = obj.parent
            if cur_parent != data["parent"]:
                raise RuntimeError(f"WBC_FRAME_ROLLBACK_UNVERIFIED: {label}.parent")
            if cur_parent is not None and int(cur_parent.as_pointer()) != data["parent_ptr"]:
                raise RuntimeError(f"WBC_FRAME_ROLLBACK_UNVERIFIED: {label}.parent_ptr")
            if str(obj.rotation_mode) != data["rotation_mode"]:
                raise RuntimeError(f"WBC_FRAME_ROLLBACK_UNVERIFIED: {label}.rotation_mode")
            for field in (
                "location", "rotation_euler", "rotation_quaternion", "rotation_axis_angle",
                "scale", "delta_location", "delta_rotation_euler",
                "delta_rotation_quaternion", "delta_scale",
            ):
                if self._wbc_max_difference(getattr(obj, field), data[field]) > tol:
                    raise RuntimeError(f"WBC_FRAME_ROLLBACK_UNVERIFIED: {label}.{field}")
            for matrix_field in ("matrix_parent_inverse", "matrix_world"):
                now_mat = getattr(obj, matrix_field)
                saved_mat = data[matrix_field]
                max_diff = self._wbc_max_difference(
                    (value for row in now_mat for value in row),
                    (value for row in saved_mat for value in row),
                )
                if max_diff > 1e-4:
                    raise RuntimeError(
                        f"WBC_FRAME_ROLLBACK_UNVERIFIED: {label}.{matrix_field} diff={max_diff}"
                    )
            if data["foot"]:
                for key in self._WBC_FOOT_METADATA_KEYS:
                    if (key in obj) != (key in data["metadata"]):
                        raise RuntimeError(f"WBC_FRAME_ROLLBACK_UNVERIFIED: {label}[{key}] presence")
                    if key in data["metadata"]:
                        if self._wbc_clone_idprop(obj[key]) != data["metadata"][key]:
                            raise RuntimeError(f"WBC_FRAME_ROLLBACK_UNVERIFIED: {label}[{key}] value")
        for name, data in snap["bones"].items():
            bone = data["ref"]
            if name not in _REQUIRED_ARM_IK_BONE_NAMES:
                if str(bone.rotation_mode) != data["rotation_mode"]:
                    raise RuntimeError(f"WBC_FRAME_ROLLBACK_UNVERIFIED: {name}.rotation_mode")
                for field in ("location", "rotation_euler", "rotation_quaternion", "rotation_axis_angle", "scale"):
                    if self._wbc_max_difference(getattr(bone, field), data[field]) > tol:
                        raise RuntimeError(f"WBC_FRAME_ROLLBACK_UNVERIFIED: {name}.{field}")
            for field in ("matrix_basis", "matrix"):
                if self._wbc_max_difference(
                    (value for row in getattr(bone, field) for value in row),
                    (value for row in data[field] for value in row),
                ) > 1e-4:
                    raise RuntimeError(f"WBC_FRAME_ROLLBACK_UNVERIFIED: {name}.{field}")

        for key, (influence, mute) in snap["leg_constraints"].items():
            constraint = snap["resources"]["constraints"][key]
            if self._wbc_max_difference((constraint.influence,), (influence,)) > tol:
                raise RuntimeError(f"WBC_FRAME_ROLLBACK_UNVERIFIED: {key}.influence")
            if bool(constraint.mute) != mute:
                raise RuntimeError(f"WBC_FRAME_ROLLBACK_UNVERIFIED: {key}.mute")
        if verify_scene_time is not None:
            verify_scene_time()

    def execute_frame(
        self,
        targets: WholeBodyControlTargets,
        update_scene: bool = True,
        enforce_rom_clamping: bool = False,
        tolerance_position_m: float = 0.005,
        tolerance_rotation_deg: float = 1.0,
        precommit_validate: Optional[Callable[[WholeBodyControlResult], None]] = None,
        *,
        frame_resources: Optional[Dict[str, Any]] = None,
        advance_scene_time: Optional[Callable[[], None]] = None,
        restore_scene_time: Optional[Callable[[], None]] = None,
        verify_scene_time: Optional[Callable[[], None]] = None,
        publish_external_state: Optional[Callable[[], None]] = None,
        restore_external_history: Optional[Callable[[], None]] = None,
        restore_external_output: Optional[Callable[[], None]] = None,
        verify_external_output: Optional[Callable[[], None]] = None,
        transaction_outcome: Optional[Dict[str, Any]] = None,
    ) -> WholeBodyControlResult:
        """Atomic WBC failure domain; preserves genuine negative reachability feedback.

        All hand target writes share ONE Arm IK transaction. Failure in either
        hand rolls back both; WBC first compensates Root/Leg/FK changes so that
        the Arm IK rollback sees exactly its original outer scene transforms.
        No cleanup-state decisions or resource deletion authority are added.
        The legacy enforce_rom_clamping argument is accepted for compatibility
        and has no effect on the executed pose.
        """
        self._require_arm_ik_frame_admission()
        # A WBC frame must own the outermost arm transaction. Entering while
        # another caller owns one would leave Root/Leg writes outside that
        # caller's rollback responsibilities if it aborts later.
        if _ACTIVE_TRANSACTION_STACK:
            raise RuntimeError(
                "WBC_FRAME_NESTED_TRANSACTION_REJECTED: another Arm IK transaction is active"
            )
        # [UPDATED 2026-12-03T15:38:02+08:00] TASK: 全身统一架构收敛 / 6-1
        # WholeBodyController.execute_frame shares the selected frame identities with snapshot and dispatch.
        if frame_resources is None:
            frame_resources = self._resolve_frame_resources()
        self._verify_frame_resource_identity(frame_resources)
        frame_snapshot: Dict[str, Any] = {}
        # Existing Arm IK coordinator is the only owner of Arm IK transaction
        # state. Never implement another competing Arm IK state machine here.
        # [UPDATED 2026-12-03T18:46:03+08:00] TASK: 全身统一架构收敛 / 6-2
        # WholeBodyController.execute_frame captures WBC state after the Arm snapshot
        # so both recovery baselines precede the first target-time evaluation.
        # [UPDATED 2026-12-03T20:32:01+08:00] TASK: 全身统一架构收敛 / 6-3
        # WholeBodyController.execute_frame binds its original frame snapshot to the coordinator's
        # recovery callbacks so execution and commit preparation use one recovery order.
        with _arm_rig_transaction(
            self.armature_obj,
            # [UPDATED 2026-12-03T21:07:54+08:00] TASK6-5
            # WholeBodyController.execute_frame binds call-local publication and recovery to the existing transaction.
            restore_scene_time=restore_scene_time,
            publish_external_state=publish_external_state,
            restore_external_history=restore_external_history,
            restore_external_output=restore_external_output,
            verify_external_output=verify_external_output,
            transaction_outcome=transaction_outcome,
            preflight_external_restore=partial(self._wbc_preflight_frame_restore, frame_snapshot),
            restore_external_state=partial(self._wbc_restore_frame_state, frame_snapshot),
            verify_external_state=partial(
                self._wbc_verify_restored_frame_state, frame_snapshot, verify_scene_time=verify_scene_time,
            ),
        ):
            frame_snapshot.update(self._wbc_capture_frame_state(frame_resources))
            if advance_scene_time is not None:
                advance_scene_time()
            self._verify_frame_resource_identity(frame_resources)
            outcome = self._execute_frame_dispatch(
                targets,
                update_scene=update_scene,
                enforce_rom_clamping=enforce_rom_clamping,
                tolerance_position_m=tolerance_position_m,
                tolerance_rotation_deg=tolerance_rotation_deg,
                frame_resources=frame_resources,
            )
            # [INTRODUCED 2026-11-28T21:33:34+08:00]
            # TASK: 7C-4
            # FUNCTION: WholeBodyController.execute_frame.precommit_validate
            # PURPOSE: Prepare and validate read-only frame feedback inside the current WBC transaction.
            # REASON: Reuse existing compensation for failed frame preparation.
            if precommit_validate is not None:
                precommit_validate(outcome)
        # Success or a truthful nonexception 'unreachable target' result.
        return outcome

    def _execute_frame_dispatch(
        self,
        targets: WholeBodyControlTargets,
        update_scene: bool = True,
        enforce_rom_clamping: bool = False,
        tolerance_position_m: float = 0.005,
        tolerance_rotation_deg: float = 1.0,
        *,
        frame_resources: Dict[str, Any],
    ) -> WholeBodyControlResult:
        """Execute a single-frame whole-body posture and tracking dispatch.

        Workflow:
            ControlTargets -> Existing IK/FK -> Scene Update -> ROM Validation
            -> End-Effector Tracking -> CoM Evaluation -> Result

        Args:
            targets: Coordinated whole-body targets.
            update_scene: If True, calls view_layer.update() after applying transforms.
            enforce_rom_clamping: Legacy compatibility argument with no effect on the executed pose.
            tolerance_position_m: Acceptable reach error in meters (default 5mm).
            tolerance_rotation_deg: Acceptable orientation error in degrees (default 1.0 deg).

        Returns:
            WholeBodyControlResult with complete metrics, feedback, and constraint status.
        """
        arm = frame_resources["arm"]
        root = frame_resources["root"]
        bones = frame_resources["bones"]

        # Global frame-level admission comes BEFORE Root/Pelvis/FK/Leg dispatch.
        # Local Arm IK gates alone are too late for a WBC multi-system frame.
        self._require_arm_ik_frame_admission()
        # [UPDATED 2026-12-03T14:56:51+08:00] TASK: 全身统一架构收敛 / 6-1
        # _execute_frame_dispatch checks leg bindings before pose writes and uses them for lock state.
        self._verify_frame_resource_identity(frame_resources)
        leg_controls = frame_resources["leg_controls"]

        # ---------------------------------------------------------------------
        # 1. Base / Floating Frame Dispatch
        # ---------------------------------------------------------------------
        # [INTRODUCED 2026-11-28T21:33:34+08:00]
        # TASK: 7C-4
        # FUNCTION: WholeBodyController._execute_frame_dispatch.full_root_orientation
        # PURPOSE: Admit a writable CharacterRoot with identity parent, delta and scale before any pose writes.
        # REASON: Apply exactly one world rotation target and keep valid quaternion sign continuity.
        root_rotation = None
        if targets.root_orientation_quat_world is not None:
            from src.motion.framework import validate_root_orientation_quat_world

            if targets.root_yaw_deg is not None:
                raise ValueError("Conflicting Root orientation commands: quaternion and Yaw")
            root_rotation = Quaternion(validate_root_orientation_quat_world(targets.root_orientation_quat_world))
            if root is None:
                raise ValueError("World quaternion requires a valid CharacterRoot")
            if root.parent is not None:
                raise ValueError("World quaternion requires an unparented CharacterRoot")
            if any(not constraint.mute and constraint.influence != 0.0 for constraint in root.constraints):
                raise ValueError("World quaternion requires CharacterRoot without active constraints")
            if tuple(root.scale) != (1.0, 1.0, 1.0):
                raise ValueError("World quaternion requires unit positive CharacterRoot scale")
            delta_rotation = (
                root.delta_rotation_quaternion
                if root.rotation_mode == "QUATERNION" else root.delta_rotation_euler.to_quaternion()
            )
            if (tuple(root.delta_location) != (0.0, 0.0, 0.0)
                    or tuple(root.delta_scale) != (1.0, 1.0, 1.0)
                    or tuple(delta_rotation) not in ((1.0, 0.0, 0.0, 0.0), (-1.0, 0.0, 0.0, 0.0))
                    or tuple(root.delta_rotation_quaternion) not in ((1.0, 0.0, 0.0, 0.0), (-1.0, 0.0, 0.0, 0.0))):
                raise ValueError("World quaternion requires identity CharacterRoot delta transforms")
            if targets.root_position is not None and (
                    len(targets.root_position) != 3
                    or not all(isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
                               for value in targets.root_position)):
                raise ValueError("World quaternion requires a finite CharacterRoot position")
            previous_rotation = (
                root.rotation_quaternion if root.rotation_mode == "QUATERNION"
                else root.matrix_world.to_quaternion()
            )
            if previous_rotation.dot(root_rotation) < 0.0:
                root_rotation.negate()

        if targets.root_position is not None and root is not None:
            root.location = Vector(targets.root_position)

        if root_rotation is not None:
            root.rotation_mode = "QUATERNION"
            root.rotation_quaternion = root_rotation
        elif targets.root_yaw_deg is not None and root is not None:
            root.rotation_mode = "XYZ"
            root.rotation_euler.z = math.radians(targets.root_yaw_deg)

        p_pelvis = bones.get("pelvis")
        if p_pelvis is not None:
            if targets.pelvis_location is not None:
                p_pelvis.location = Vector(targets.pelvis_location)
            if targets.pelvis_rotation_deg is not None:
                p_pelvis.rotation_mode = "XYZ"
                rx, ry, rz = (math.radians(v) for v in targets.pelvis_rotation_deg)
                p_pelvis.rotation_euler = Euler((rx, ry, rz), "XYZ")

        # ---------------------------------------------------------------------
        # 2. Axial / Trunk Posture FK Dispatch
        # ---------------------------------------------------------------------
        if targets.spine_rotation_deg is not None:
            pb = bones.get("spine")
            if pb is not None:
                pb.rotation_mode = "XYZ"
                pb.rotation_euler = Euler(tuple(math.radians(v) for v in targets.spine_rotation_deg), "XYZ")

        if targets.neck_rotation_deg is not None:
            pb = bones.get("neck")
            if pb is not None:
                pb.rotation_mode = "XYZ"
                pb.rotation_euler = Euler(tuple(math.radians(v) for v in targets.neck_rotation_deg), "XYZ")

        if targets.head_rotation_deg is not None:
            pb = bones.get("head")
            if pb is not None:
                pb.rotation_mode = "XYZ"
                pb.rotation_euler = Euler(tuple(math.radians(v) for v in targets.head_rotation_deg), "XYZ")

        arm_targets = [("L", targets.hand_L), ("R", targets.hand_R)]
        ik_owned_bones = {
            f"{bone}.{side}"
            for side, hand in arm_targets if hand is not None and hand.enabled and hand.weight > 0.0
            for bone in ("upper_arm", "forearm", "hand")
        }
        leg_targets = [("L", targets.foot_L), ("R", targets.foot_R)]
        ik_owned_bones.update(
            f"{bone}.{side}"
            for side, foot in leg_targets if foot is not None and foot.enabled and foot.weight > 0.0
            for bone in ("thigh", "shin", "foot")
        )
        for b_name, rot_deg in targets.fk_joint_rotations_deg.items():
            if b_name in ik_owned_bones:
                continue
            pb = bones.get(b_name)
            if pb is not None:
                pb.rotation_mode = "XYZ"
                pb.rotation_euler = Euler(tuple(math.radians(v) for v in rot_deg), "XYZ")

        # ---------------------------------------------------------------------
        # 3. Leg IK Dispatch (Left and Right)
        # ---------------------------------------------------------------------
        # [INTRODUCED 2026-11-30T00:34:12+08:00]
        # TASK: 7D-5 FIX-4
        # FUNCTION: WholeBodyController._execute_frame_dispatch
        # PURPOSE: Seed both native leg chains before either leg dispatches.
        # REASON: Preserve the coordinated initial configuration for both native chains.
        seeds = targets.leg_ik_seed_rotations_deg
        if seeds is not None:
            for side in ("L", "R"):
                for bone in (f"thigh.{side}", f"shin.{side}"):
                    pose_bone = bones[bone]
                    pose_bone.rotation_mode = "XYZ"
                    pose_bone.rotation_euler = Euler(tuple(math.radians(v) for v in seeds[bone]), "XYZ")

        for side, foot_tgt in leg_targets:
            if foot_tgt is not None and foot_tgt.enabled and foot_tgt.weight > 0.0:
                ik_obj = leg_controls[IK_TARGET_NAMES[side]]
                was_locked = bool(ik_obj.get("is_locked", False))

                # [INTRODUCED 2026-12-01T13:04:38+08:00] TASK 7D-4. WholeBodyController._execute_frame_dispatch
                # Dispatch the same explicit actuator fields on contact entry and maintenance.
                if foot_tgt.is_locked:
                    anchor = foot_tgt.contact_anchor_world_xyz
                    if anchor is None:
                        raise ValueError(f"foot_{side} lock requires an explicit physical anchor")
                    if was_locked:
                        # [INTRODUCED 2026-12-01T13:31:56+08:00] TASK 7D-4. _execute_frame_dispatch
                        # Check anchor identity before applying the independent ankle command.
                        established_anchor = tuple(ik_obj.get("contact_world_xyz", ()))
                        if len(established_anchor) != 3 or not math.dist(anchor, established_anchor) <= 1e-5:
                            raise ValueError(f"ARTICULATED_LOCK_CONFLICT: foot_{side} command anchor differs from established lock")
                        # [INTRODUCED 2026-12-02T20:48:47+08:00]
                        # TASK: 全身统一架构收敛 / 3-9
                        # FUNCTION: WholeBodyController._execute_frame_dispatch
                        # PURPOSE: Pass the controller's model through support and IK commands.
                        # REASON: Keep reach feedback and target execution on the authority used by ROM validation.
                        evaluate_foot_support(
                            arm, side, ankle_target_world_xyz=foot_tgt.target_world_xyz,
                            target_rotation_deg=foot_tgt.target_rotation_deg,
                            pole_world_xyz=foot_tgt.pole_hint_world_xyz,
                            joint_model=self.joint_model,
                            frame_resources=frame_resources,
                        )
                    else:
                        lock_foot_contact(
                            arm, side, contact_world_xyz=anchor,
                            ankle_target_world_xyz=foot_tgt.target_world_xyz,
                            target_rotation_deg=foot_tgt.target_rotation_deg,
                            pole_world_xyz=foot_tgt.pole_hint_world_xyz,
                            joint_model=self.joint_model,
                            frame_resources=frame_resources,
                        )
                else:
                    if was_locked:
                        unlock_foot_contact(
                            arm, side, reparent_to_root=False, joint_model=self.joint_model,
                            frame_resources=frame_resources,
                        )
                    set_foot_ik_target(
                        arm,
                        side,
                        world_xyz=foot_tgt.target_world_xyz,
                        foot_rotation_deg=foot_tgt.target_rotation_deg,
                        clamp_reach=foot_tgt.clamp_reach,
                        clamp_ground=foot_tgt.clamp_ground,
                        pole_world_xyz=foot_tgt.pole_hint_world_xyz,
                        joint_model=self.joint_model,
                        frame_resources=frame_resources,
                    )

        # ---------------------------------------------------------------------
        # 4. Hand IK Dispatch (Left and Right)
        # ---------------------------------------------------------------------
        self._verify_frame_resource_identity(frame_resources)
        for side, hand_tgt in arm_targets:
            if hand_tgt is not None and hand_tgt.enabled and hand_tgt.weight > 0.0:
                arm_seeds = targets.arm_ik_seed_rotations_deg
                if arm_seeds is not None:
                    for bone in (f"upper_arm.{side}", f"forearm.{side}"):
                        pose_bone = bones[bone]
                        pose_bone.rotation_mode = "XYZ"
                        pose_bone.rotation_euler = Euler(tuple(math.radians(value) for value in arm_seeds[bone]), "XYZ")
                # [INTRODUCED 2026-12-02T20:48:47+08:00]
                # TASK: 全身统一架构收敛 / 3-9
                # FUNCTION: WholeBodyController._execute_frame_dispatch
                # PURPOSE: Pass the controller's model with each hand target.
                # REASON: Keep wrist reach feedback and native initialization on the same model.
                set_hand_ik_target(
                    arm,
                    side,
                    world_xyz=hand_tgt.target_world_xyz,
                    hand_rotation_deg=hand_tgt.target_rotation_deg,
                    pole_world_xyz=hand_tgt.pole_hint_world_xyz,
                    clamp_reach=hand_tgt.clamp_reach,
                    influence=hand_tgt.weight,
                    joint_model=self.joint_model,
                )
            else:
                set_arm_ik_influence(arm, side, influence=0.0)

        # Update scene to evaluate native Blender IK solvers
        if update_scene:
            bpy.context.view_layer.update()
        self._verify_frame_resource_identity(frame_resources)

        unmet_constraints: List[UnmetConstraint] = []

        # ---------------------------------------------------------------------
        # 5. Anatomical Joint ROM Validation (Evaluated Active Pose)
        # ---------------------------------------------------------------------
        # [INTRODUCED 2026-11-27T20:37:14+08:00]
        # FUNCTION: WholeBodyController._execute_frame_dispatch.post_rom_feedback_pipeline
        # PURPOSE: Validate anatomical ROM before unified limb feedback and CoM measurement.
        # REASON: TASK 12-A BUG-01
        rom_validation = self.joint_model.validate_armature_pose(
            arm,
            use_evaluated_ik=True,
            tolerance_deg=ROM_MEASUREMENT_TOLERANCE_DEG,
        )
        if not rom_validation.is_valid:
            for b_name, viol in rom_validation.violations.items():
                unmet_constraints.append(
                    UnmetConstraint(
                        category="ROM_VIOLATION",
                        target_name=b_name,
                        description=f"Joint '{b_name}' ({viol.joint_id}) violates anatomical ROM by max {viol.max_excess_deg:.2f} deg",
                        error_amount=viol.max_excess_deg,
                        details={"joint_id": viol.joint_id, "violations": viol.axis_violations},
                    )
                )

        # ---------------------------------------------------------------------
        # 6. End-Effector Tracking and Error Evaluation
        # ---------------------------------------------------------------------
        # [INTRODUCED 2026-12-02T21:02:35+08:00]
        # TASK: 全身统一架构收敛 / 3-10
        # FUNCTION: WholeBodyController.execute_frame / WholeBodyController._execute_frame_dispatch
        # PURPOSE: Keep ROM validation and limb feedback on the pose produced by IK/FK.
        # REASON: Remove post-execution ROM writes while preserving the frame API and measured feedback.
        effectors_feedback: Dict[str, EndEffectorFeedback] = {}
        max_effector_error = 0.0
        all_reachable = True

        # [INTRODUCED 2026-12-02T16:25:12+08:00]
        # TASK: 全身统一架构收敛 / 3-3
        # FUNCTION: WholeBodyController._execute_frame_dispatch
        # PURPOSE: Use the current world scale and real rest bone lengths in reach feedback.
        # REASON: The active JointModel and live native hinges share the radial interval calculation.
        world_basis = arm.matrix_world.to_3x3()

        # Evaluate Foot IK tracking
        for side, foot_tgt in leg_targets:
            eff_id = f"foot_{side}"
            # [UPDATED 2026-12-03T17:47:29+08:00] TASK: 全身统一架构收敛 / 6-1
            # _execute_frame_dispatch derives feedback from the original frame bones
            # so measurement uses the same resources as execution.
            proximal = bones.get(f"thigh.{side}")
            hinge = bones.get(f"shin.{side}")
            reach_bounds = None
            if proximal is not None and hinge is not None:
                proximal_rest = proximal.bone
                hinge_rest = hinge.bone
                native_x_limits = (hinge.ik_min_x, hinge.ik_max_x) if hinge.use_ik_limit_x else None
                reach_bounds = compute_two_bone_reach_bounds(
                    (world_basis @ (proximal_rest.tail_local - proximal_rest.head_local)).length,
                    (world_basis @ (hinge_rest.tail_local - hinge_rest.head_local)).length,
                    self.joint_model.get_spec(hinge.name),
                    native_x_limits,
                )
            # [INTRODUCED 2026-11-27T20:37:14+08:00]
            # FUNCTION: WholeBodyController._execute_frame_dispatch.leg_zero_weight_guard
            # PURPOSE: Treat zero or non-positive weight leg targets as inactive in EndEffectorFeedback and constraint checks, matching leg dispatch and hand feedback semantics.
            # REASON: TASK 12-A BUG-02
            if foot_tgt is None or not foot_tgt.enabled or foot_tgt.weight <= 0.0:
                actual_pos = (arm.matrix_world @ hinge.tail).to_tuple() if hinge is not None else None
                effectors_feedback[eff_id] = EndEffectorFeedback(
                    effector_id=eff_id,
                    enabled=False,
                    weight=0.0,
                    requested_world_xyz=None,
                    actual_world_xyz=actual_pos,
                    position_error_m=None,
                    max_reach_m=reach_bounds[1] if reach_bounds is not None else 0.0,
                )
                continue

            leg_state = get_leg_ik_state(arm, side, frame_resources=frame_resources)
            min_reach, max_reach = reach_bounds
            actual_pos = leg_state["ankle_world"].to_tuple()
            req_pos = foot_tgt.target_world_xyz
            pos_err = (Vector(actual_pos) - Vector(req_pos)).length
            hip_pos = leg_state["hip_world"]
            req_dist_from_hip = (Vector(req_pos) - hip_pos).length
            actual_dist_from_hip = (leg_state["ankle_world"] - hip_pos).length
            is_reach = min_reach <= req_dist_from_hip <= max_reach + 1e-4

            max_effector_error = max(max_effector_error, pos_err)
            if not is_reach or pos_err > tolerance_position_m:
                all_reachable = False
                unmet_constraints.append(
                    UnmetConstraint(
                        category="REACHABILITY",
                        target_name=eff_id,
                        description=f"Foot {side} reach {req_dist_from_hip:.3f}m outside [{min_reach:.3f}, {max_reach:.3f}]m or tracking error {pos_err*1000:.1f}mm exceeds {tolerance_position_m*1000:.1f}mm",
                        error_amount=pos_err,
                        details={"requested_reach": req_dist_from_hip, "applied_reach": actual_dist_from_hip, "max_reach": max_reach},
                    )
                )

            effectors_feedback[eff_id] = EndEffectorFeedback(
                effector_id=eff_id,
                enabled=True,
                weight=foot_tgt.weight,
                requested_world_xyz=req_pos,
                actual_world_xyz=actual_pos,
                position_error_m=pos_err,
                requested_rotation_deg=foot_tgt.target_rotation_deg,
                is_reachable=is_reach and pos_err <= tolerance_position_m,
                strictly_in_reach=is_reach,
                reach_distance_m=actual_dist_from_hip,
                max_reach_m=max_reach,
                requested_reach_distance_m=req_dist_from_hip,
                contact_anchor_world_xyz=foot_tgt.contact_anchor_world_xyz if foot_tgt.is_locked else None,
                knee_pole_world_xyz=foot_tgt.pole_hint_world_xyz,
            )

        # Evaluate Hand IK tracking
        for side, hand_tgt in arm_targets:
            eff_id = f"hand_{side}"
            proximal = bones.get(f"upper_arm.{side}")
            hinge = bones.get(f"forearm.{side}")
            reach_bounds = None
            if proximal is not None and hinge is not None:
                proximal_rest = proximal.bone
                hinge_rest = hinge.bone
                native_x_limits = (hinge.ik_min_x, hinge.ik_max_x) if hinge.use_ik_limit_x else None
                reach_bounds = compute_two_bone_reach_bounds(
                    (world_basis @ (proximal_rest.tail_local - proximal_rest.head_local)).length,
                    (world_basis @ (hinge_rest.tail_local - hinge_rest.head_local)).length,
                    self.joint_model.get_spec(hinge.name),
                    native_x_limits,
                )
            if hand_tgt is None or not hand_tgt.enabled or hand_tgt.weight <= 0.0:
                p_hand = bones.get(f"hand.{side}")
                actual_pos = (arm.matrix_world @ p_hand.head).to_tuple() if p_hand else (0.0, 0.0, 0.0)
                effectors_feedback[eff_id] = EndEffectorFeedback(
                    effector_id=eff_id,
                    enabled=False,
                    weight=0.0,
                    requested_world_xyz=(0.0, 0.0, 0.0),
                    actual_world_xyz=actual_pos,
                    position_error_m=0.0,
                    is_reachable=True,
                    strictly_in_reach=True,
                    reach_distance_m=0.0,
                    max_reach_m=reach_bounds[1] if reach_bounds is not None else 0.0,
                )
                continue

            arm_state = get_arm_ik_state(arm, side)
            min_reach, max_reach = reach_bounds
            actual_pos = arm_state["wrist_world"].to_tuple()
            req_pos = hand_tgt.target_world_xyz
            pos_err = (Vector(actual_pos) - Vector(req_pos)).length
            rot_err = float(arm_state["rotation_error_deg"]) if hand_tgt.target_rotation_deg is not None else None
            shoulder_pos = arm_state["shoulder_world"]
            req_dist_from_shoulder = (Vector(req_pos) - shoulder_pos).length
            actual_dist_from_shoulder = (arm_state["wrist_world"] - shoulder_pos).length
            is_reach = (min_reach <= req_dist_from_shoulder <= max_reach + 1e-4)

            max_effector_error = max(max_effector_error, pos_err)
            if not is_reach or pos_err > tolerance_position_m:
                all_reachable = False
                unmet_constraints.append(
                    UnmetConstraint(
                        category="REACHABILITY",
                        target_name=eff_id,
                        description=f"Hand {side} reach {req_dist_from_shoulder:.3f}m outside [{min_reach:.3f}, {max_reach:.3f}]m or tracking error {pos_err*1000:.1f}mm > {tolerance_position_m*1000:.1f}mm",
                        error_amount=pos_err,
                        details={"requested_reach": req_dist_from_shoulder, "applied_reach": actual_dist_from_shoulder, "max_reach": max_reach},
                    )
                )

            if rot_err is not None and rot_err > tolerance_rotation_deg:
                unmet_constraints.append(
                    UnmetConstraint(
                        category="ORIENTATION_ERROR",
                        target_name=eff_id,
                        description=f"Hand {side} 3D orientation alignment error {rot_err:.2f} deg > tolerance {tolerance_rotation_deg:.1f} deg",
                        error_amount=rot_err,
                    )
                )

            actual_rot_deg = tuple(arm_state["hand_world_euler_deg"]) if arm_state.get("hand_world_euler_deg") is not None else None
            effectors_feedback[eff_id] = EndEffectorFeedback(
                effector_id=eff_id,
                enabled=True,
                weight=hand_tgt.weight,
                requested_world_xyz=req_pos,
                actual_world_xyz=actual_pos,
                position_error_m=pos_err,
                requested_rotation_deg=hand_tgt.target_rotation_deg,
                actual_rotation_deg=actual_rot_deg,
                orientation_error_deg=rot_err,
                is_reachable=is_reach,
                strictly_in_reach=(min_reach <= req_dist_from_shoulder < max_reach - 1e-4),
                reach_distance_m=actual_dist_from_shoulder,
                max_reach_m=max_reach,
                requested_reach_distance_m=req_dist_from_shoulder,
            )

        # ---------------------------------------------------------------------
        # 7. Whole-Body Center of Mass (CoM) Evaluation
        # ---------------------------------------------------------------------
        com_result = compute_whole_body_com(arm, self.mass_distribution, update_scene=False)

        # Overall success strictly requires: zero unmet constraints, all reachable, zero ROM violations
        has_rom_viol = not rom_validation.is_valid
        overall_success = (len(unmet_constraints) == 0) and all_reachable and (not has_rom_viol)

        # Positions for telemetry
        root_pos = root.location.to_tuple() if root is not None else (0.0, 0.0, 0.0)
        p_pelvis = bones.get("pelvis")
        pelvis_pos = (arm.matrix_world @ p_pelvis.head).to_tuple() if p_pelvis is not None else (0.0, 0.0, 0.0)

        return WholeBodyControlResult(
            success=overall_success,
            end_effectors=effectors_feedback,
            rom_validation=rom_validation,
            com_result=com_result,
            unmet_constraints=unmet_constraints,
            root_world_position=root_pos,
            pelvis_world_position=pelvis_pos,
            max_end_effector_error_m=max_effector_error,
            has_rom_violation=has_rom_viol,
            is_all_reachable=all_reachable,
        )

    def reset_all_controls(self) -> None:
        """Explicitly reset native IK controls and pose bones to their neutral state.

        This operation resets the physical rig controls, not Bridge sequence history.
        It is not part of continuous action transitions or normal sequence completion,
        and does not replace the existing new-sequence initialization contract.
        """
        # [UPDATED 2026-12-03T14:56:51+08:00] TASK: 全身统一架构收敛 / 6-1
        # reset_all_controls verifies legs before mutating upper-limb controls.
        _resolve_leg_controls(self.armature_obj)
        reset_arm_ik(self.armature_obj)
        reset_leg_ik(self.armature_obj)
        reset_pose(self.armature_obj)
        bpy.context.view_layer.update()
