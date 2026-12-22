"""Unarmed combat intentions. The inherited combat loop owns sequence timing and feedback."""
from dataclasses import replace
from math import atan2, cos, degrees, radians, sin

from mathutils import Vector
from .combat_actions import LightAttackAction
from .kinematic_bridge import KinematicPlannedPose, PlannedFootTarget
from .framework import MotionMode
from .upper_limb_trajectory import (UpperLimbSegment, _evaluate_upper_limb_progress,
                                    validate_upper_limb_segment_sequence)


# [2026-12-23T00:36:36.0424582+08:00] COMBAT-02/03 _UnarmedAction reuses the combat entry and frame dispatch while replacing sword style with empty-hand intent.
class _UnarmedAction(LightAttackAction):
    entry = .20
    guard = ((27, 103, -8, -9), (18, 113, -9, 11))
    # Hip yaw, lateral and forward travel, squat depth, pelvic and spinal lean.
    ready = (0, 0, 0, .028, 3, 4)

    # [2026-12-23T00:36:36.0424582+08:00] COMBAT-02/03 prepare retains measured feet and poles but supplies separate bilateral guard segments.
    def prepare(self, ctx, pose, duration):
        setup, _ = super().prepare(ctx, pose, duration)
        tracks = []
        for index, side in enumerate("LR", 1):
            start = tuple(tuple(map(degrees, pose.joint_rotations_rad[part+"."+side]))
                          for part in ("upper_arm", "forearm", "hand"))
            segments = []
            previous = 0.
            for row in ((self.entry, *self.guard), *self.arms, (1., *self.guard)):
                shoulder, elbow, wrist, spread = row[index]
                target = ((shoulder, 0., spread), (elbow, 0., 0.), (wrist, 0., 0.))
                end = row[0]*duration
                segments.append(UpperLimbSegment("FK", previous, end-previous,
                                                 fk_start_deg=start, fk_end_deg=target))
                start, previous = target, end
            tracks.append(validate_upper_limb_segment_sequence(tuple(segments), side, max_time_sec=duration))
        return setup, tracks

    # [2026-12-23T00:36:36.0424582+08:00] COMBAT-02/03 intent shares the observed entry pose and times the stance change with forearm interception.
    def intent(self, setup, state, frame, seconds, dt, t):
        origin, right, forward, leg, feet, initial, pelvis_start = setup
        _, ready = _evaluate_upper_limb_progress(t, 0., self.entry)
        phases = ((0., self.ready), *self.body, (1., self.ready))
        for (begin, a), (end, b) in zip(phases, phases[1:]):
            if t <= end:
                _, u = _evaluate_upper_limb_progress(t, begin, end-begin)
                turn, side, travel, depth, pitch, lean = (x+(y-x)*u for x,y in zip(a,b))
                break
        root = origin + leg*(side*right + travel*forward)
        speed = (root-Vector(state.position)).dot(forward)/dt
        rotations = {}
        for bone, goal in (("pelvis", (-pitch, turn, 0.)), ("spine", (-lean, .56*turn, 0.)),
                           ("neck", (.52*(pitch+lean), -.7*turn, 0.)), ("head", (.23*(pitch+lean), -.33*turn, 0.))):
            start = Vector(tuple(map(degrees, initial.joint_rotations_rad[bone])))
            rotations[bone+"_rotation_deg"] = tuple(start.lerp(Vector(goal), ready))
        return KinematicPlannedPose(frame=frame, time_seconds=seconds, dt=dt, motion_mode=MotionMode.IDLE,
                       root_orientation_quat_world=initial.root_orientation_quat, root_yaw_deg=state.yaw_deg,
                       foot_L=feet[0], foot_R=feet[1], root_position=tuple(root), speed_mps=speed,
                       accel_mps2=(speed-state.horizontal_speed_mps)/dt,
                       pelvis_location=tuple(pelvis_start.lerp(Vector((0., -leg*depth, 0.)), ready)), **rotations)


# [2026-12-23T00:36:36.0424582+08:00] COMBAT-02 HighGuardAction raises one forearm above the brow while the other shields the cheek.
class HighGuardAction(_UnarmedAction):
    name = "high_guard"
    duration = .72
    raised = ((89, 79, -12, -20), (55, 106, -5, 15))
    arms = ((.30, *_UnarmedAction.guard), (.48, *raised), (.66, (84, 80, -10, -19), (51, 108, -8, 14)))
    body = ((.28, _UnarmedAction.ready), (.48, (-8, .016, -.019, .037, 2, -2)),
            (.68, (-6, .012, -.01, .033, 3, 1)))


# [2026-12-23T00:36:36.0424582+08:00] COMBAT-02 LowGuardAction lowers the center of mass behind a descending forearm with a high checking hand.
class LowGuardAction(_UnarmedAction):
    name = "low_guard"
    duration = .84
    arms = ((.28, *_UnarmedAction.guard), (.39, (32, 98, -5, -13), (41, 66, -8, 22)),
            (.51, (28, 110, -6, -14), (22, 23, 7, -12)),
            (.67, (26, 108, -4, -12), (19, 29, 5, -15)))
    body = ((.27, _UnarmedAction.ready), (.51, (10, .035, .025, .071, 9, 15)),
            (.67, (8, .03, .02, .064, 8, 13)))


# [2026-12-23T00:36:36.0424582+08:00] COMBAT-03 SweepAction transfers support left so the right ankle can trace a low arc before replanting.
class SweepAction(_UnarmedAction):
    name = "sweep"
    duration = 1.36
    entry = .14
    arms = ((.22, *_UnarmedAction.guard), (.39, (48, 72, -4, -9), (-16, 46, -5, -36)),
            (.61, (-13, 42, 5, 43), (50, 64, -9, 16)), (.73, (-6, 50, 3, 36), (40, 72, -6, 12)))
    body = ((.21, _UnarmedAction.ready), (.34, (-6, -.099, -.008, .043, 5, 9)),
            (.43, (-9, -.114, -.012, .047, 4, 10)), (.65, (9, -.117, -.009, .044, 5, 11)),
            (.76, (7, -.11, -.006, .044, 5, 9)), (.88, (0, -.081, 0, .037, 4, 6)))

    # [2026-12-23T00:36:36.0424582+08:00] COMBAT-03 intent releases only the sweeping foot and uses measured reach and the original ground site for return.
    def intent(self, setup, state, frame, seconds, dt, t):
        plan = super().intent(setup, state, frame, seconds, dt, t)
        if t <= .34 or t >= .88:
            return plan
        origin, right, forward, leg, feet, initial, _ = setup
        _, extend = _evaluate_upper_limb_progress(t, .34, .15)
        _, cross = _evaluate_upper_limb_progress(t, .43, .25)
        _, retract = _evaluate_upper_limb_progress(t, .69, .19)
        weight = extend*(1-retract)
        angle = radians(18+99*cross)
        lateral = .46*weight*cos(angle)
        reach = .46*weight*sin(angle)
        up = right.cross(forward)
        travel = leg*(lateral*right + reach*forward + (.143*weight)*up)
        start = Vector(feet[1].world_xyz)
        ankle = start + travel + weight*(Vector(plan.root_position)-origin)
        pole = Vector(feet[1].pole_hint_world_xyz) + .5*(ankle-start)
        tilt = -degrees(atan2(lateral, .82))
        swing = PlannedFootTarget(tuple(ankle), contact_intent=False, is_locked=False,
                                  rotation_deg=(0., tilt, 0.), pole_hint_world_xyz=tuple(pole))
        return replace(plan, foot_R=swing)
