"""Stepping two-handed strike. Only planning references are authored here."""
from dataclasses import replace
from math import degrees, radians
from mathutils import Euler, Matrix, Quaternion, Vector
from .wbcp_02_actions import HeavyHammerAction
from .upper_limb_trajectory import _evaluate_upper_limb_progress as ease
from .kinematic_bridge import PlannedHandTarget


# [2026-12-23T16:24:30.2764715+08:00] WBCP-02R SteppingHammerAction reuses the rigid swing and replaces the stationary stance with one planted stride.
class SteppingHammerAction(HeavyHammerAction):
    name = "stepping_hammer"
    duration, entry = 86/30, .14
    stages = ((0., "entry"), (.14, "ready"), (.20, "load"), (.32, "raise"),
              (.46, "step"), (.62, "plant"), (.66, "strike"), (.76, "follow"), (.84, "recover"))
    arc = ((.14, 58), (.20, 58), (.32, 32), (.47, 109), (.59, 125),
           (.66, 119), (.76, 22), (.80, 17), (.85, 24), (1., 58))
    # Forward travel here is relative to the moving midpoint of the stance.
    body = ((.20, HeavyHammerAction.ready), (.32, (-14, -.055, -.063, .139, 12, 17)),
            (.46, (-10, -.12, -.018, .051, -2, -4)),
            (.56, (-7, -.086, .005, .071, -4, -7)),
            (.62, (-5, -.022, .018, .095, 1, -4)),
            (.66, (-3, .005, .035, .102, 3, -2)),
            (.76, (10, .064, .145, .176, 17, 32)),
            (.80, (12, .078, .157, .193, 19, 35)),
            (.85, (8, .059, .115, .143, 12, 23)),
            (.97, (1, .006, .01, .055, 3, 5)))
    ready = (0, 0, 0, .052, 3, 4)

    # [2026-12-23T16:24:30.2764715+08:00] WBCP-02R intent releases the lead foot before translating its goal and requests a fresh environment anchor at touchdown.
    def intent(self, setup, state, frame, seconds, dt, t):
        plan = super().intent(setup, state, frame, seconds, dt, t)
        origin, right, forward, leg, feet, initial, _ = setup
        stride = .43*leg*forward
        lead = feet[1]
        if t > .46:
            advance = ease(t, .46, .16)[1]
            lift = ease(t, .46, .075)[1] - ease(t, .535, .085)[1]
            travel = advance*stride + .135*leg*lift*right.cross(forward)
            planted = t >= .62
            lead = replace(lead, world_xyz=tuple(Vector(lead.world_xyz)+travel),
                           pole_hint_world_xyz=tuple(Vector(lead.pole_hint_world_xyz)+travel),
                           is_locked=planted, contact_intent=planted,
                           contact_anchor_reference_world_xyz=(
                               tuple(Vector(lead.contact_anchor_reference_world_xyz)+stride) if planted else None))
        root = Vector(plan.root_position)+.5*ease(t,.46,.16)[1]*stride
        speed = (root-Vector(state.position)).dot(forward)/dt
        return replace(plan, root_position=tuple(root), foot_R=lead, speed_mps=speed,
                       accel_mps2=(speed-state.horizontal_speed_mps)/dt)

    # [2026-12-23T16:24:30.2764715+08:00] WBCP-02R support_intent converts committed stance advice to a phase-dependent weight shift and yield without changing either anchor.
    def support_intent(self, plan, contacts, report, stage, row):
        applied = {}
        row["consumed_support"] = applied
        if not report or not contacts:
            return plan
        pelvis = Vector(plan.pelvis_location)
        # Blend toward the authored yielding posture, never write the knee angle.
        depth = {"load":.025, "raise":.015, "step":.018, "plant":.03,
                 "strike":.04, "follow":.035, "recover":.015}.get(stage, 0.)
        for limb, advice in report["support_advice"].items():
            foot = getattr(plan, limb)
            if not (limb in contacts.effective_contacts and foot.contact_intent and foot.is_locked):
                continue
            weight = min(1., advice["additional_flexion_deg"]/18.)
            shift = Vector((.12*advice["lateral_bias_m"], -depth, -.12*advice["forward_bias_m"]))
            applied[limb] = tuple(weight*shift)
        if applied:
            pelvis += sum(map(Vector, applied.values()), Vector((0,0,0)))/len(applied)
        return replace(plan, pelvis_location=tuple(pelvis))

    # [2026-12-23T16:24:30.2764715+08:00] WBCP-02R grip_intent uses Blender's bone space conversion to express both nominal grips as spatial goals while leaving shoulder references adjustable.
    def grip_intent(self, plan, armature, pose):
        bones = armature.data.bones
        world = (Matrix.Translation(Vector(plan.root_position)) @
                 Quaternion(plan.root_orientation_quat_world).to_matrix().to_4x4() @
                 Matrix(pose.root_to_armature_matrix))
        goals = {}
        for side in "LR":
            parent = bones["root"].matrix_local
            for key in ("pelvis", "spine", "shoulder."+side, "upper_arm."+side,
                        "forearm."+side, "hand."+side):
                bone = bones[key]
                if key in ("pelvis", "spine"):
                    angles = getattr(plan, key+"_rotation_deg")
                elif key.startswith("shoulder."):
                    # Only the weapon reference uses the rest clavicle. The coordinator receives both compensated shoulders.
                    angles = (0.,0.,0.)
                else:
                    angles = plan.fk_joint_rotations_deg[key]
                basis = Euler(tuple(map(radians, angles)), "XYZ").to_matrix().to_4x4()
                if key == "pelvis":
                    basis.translation = Vector(plan.pelvis_location)
                parent = bone.convert_local_to_pose(basis, bone.matrix_local, parent_matrix=parent,
                                                    parent_matrix_local=bone.parent.matrix_local)
            wrist = world @ parent
            goals["hand_"+side] = PlannedHandTarget(tuple(wrist.translation),
                rotation_deg=tuple(map(degrees, wrist.to_euler("XYZ"))), enabled=False)
        return replace(plan, **goals)
