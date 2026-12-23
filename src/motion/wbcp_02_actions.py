"""Large motion clips using the standing action's measured entry and foot contacts."""
from dataclasses import replace
from math import degrees, radians
from mathutils import Matrix, Vector
from .unarmed_actions import _UnarmedAction
from .combat_actions import LightAttackAction
from .kinematic_bridge import PlannedFootTarget
from .upper_limb_trajectory import UpperLimbSegment, _evaluate_upper_limb_progress as ease


# [2026-12-23T15:57:14.9151297+08:00] WBCP-02 HeavyHammerAction shares one swing timing across both FK arms to retain the grip.
class HeavyHammerAction(_UnarmedAction):
    name = "heavy_hammer"
    duration, entry = 2.4, .16
    body = ((.21, _UnarmedAction.ready), (.36, (-9, .025, -.042, .115, 10, 14)),
            (.55, (-6, .012, -.025, .034, -3, -6)), (.60, (-4, 0, 0, .035, -2, -4)),
            (.73, (5, -.018, .056, .132, 17, 26)), (.79, (7, -.02, .066, .155, 19, 30)),
            (.86, (4, -.013, .04, .112, 13, 20)))
    arc = ((.16, 56), (.21, 56), (.36, 42), (.55, 116), (.60, 119),
           (.73, 31), (.79, 16), (.86, 27), (1., 56))

    # [2026-12-23T15:57:14.9151297+08:00] WBCP-02 prepare samples the common swing in bone coordinates so independent Euler interpolation cannot open the grip.
    def prepare(self, ctx, pose, duration):
        setup, _ = LightAttackAction.prepare(self, ctx, pose, duration)
        tracks = []
        count = round(duration*ctx.config.fps)
        for side, sign in (("L", 1), ("R", -1)):
            start = tuple(tuple(map(degrees, pose.joint_rotations_rad[k+"."+side]))
                          for k in ("upper_arm", "forearm", "hand"))
            segments = []
            previous = 0.
            for i in range(round(count*self.entry), count+1):
                t = i/count
                for (a, low), (b, high) in zip(self.arc, self.arc[1:]):
                    if t <= b:
                        pitch = low + (high-low)*ease(t, a, b-a)[1]
                        break
                swing = Matrix.Rotation(radians(pitch+sign*10), 3, "X")
                inward = Matrix.Rotation(radians(-sign*25.24), 3, "Z")
                goal = (tuple(map(degrees, (swing @ inward).to_euler("XYZ"))),
                        (32., 0., 0.), (0., 0., 0.))
                end = i/ctx.config.fps
                segments.append(UpperLimbSegment("FK", previous, end-previous,
                                                 fk_start_deg=start, fk_end_deg=goal))
                start, previous = goal, end
            tracks.append(tuple(segments))
        return setup, tracks


# [2026-12-23T15:57:14.9151297+08:00] WBCP-02 HighSideKickAction separates the free leg's chamber and extension from the planted leg.
class HighSideKickAction(_UnarmedAction):
    name = "high_side_kick"
    duration, entry = 2., .15
    arms = ((.23, *_UnarmedAction.guard), (.36, (41, 80, -5, 24), (38, 85, -6, -22)),
            (.52, (20, 48, -3, 58), (36, 92, -8, -22)),
            (.62, (-8, 26, 0, 82), (19, 63, -5, -43)),
            (.74, (24, 56, -5, 46), (40, 84, -8, -19)), (.89, *_UnarmedAction.guard))
    body = ((.23, _UnarmedAction.ready), (.35, (-4, -.115, 0, .054, 4, 6)),
            (.49, (-14, -.15, -.02, .065, 1, 3)), (.61, (-24, -.173, -.034, .064, -3, -5)),
            (.65, (-24, -.173, -.034, .064, -3, -5)), (.76, (-12, -.14, -.02, .061, 2, 5)),
            (.88, (0, -.091, 0, .04, 4, 6)))
    # Lateral, forward and vertical travel in leg lengths, pelvis bank and spine counterbalance.
    path = ((.35, (0,0,0,0,0)), (.49, (.23,.32,.55,8,10)),
            (.61, (.62,.30,1.10,17,20)), (.65, (.62,.30,1.10,17,20)),
            (.76, (.25,.31,.56,8,11)), (.88, (0,0,0,0,0)))

    # [2026-12-23T15:57:14.9151297+08:00] WBCP-02 intent releases the right ankle for the kick and restores its measured anchor for landing.
    def intent(self, setup, state, frame, seconds, dt, t):
        plan = super().intent(setup, state, frame, seconds, dt, t)
        if t <= .35 or t >= .88:
            return plan
        origin, right, forward, leg, feet, initial, _ = setup
        for (a, start), (b, end) in zip(self.path, self.path[1:]):
            if t <= b:
                u = ease(t, a, b-a)[1]
                x,y,z,bank,lean = (p+(q-p)*u for p,q in zip(start,end))
                break
        up = right.cross(forward)
        travel = leg*(x*right+y*forward+z*up)
        ankle = Vector(feet[1].world_xyz)+travel
        pole = Vector(feet[1].pole_hint_world_xyz)+.5*travel
        swing = PlannedFootTarget(tuple(ankle), contact_intent=False, is_locked=False,
                                  rotation_deg=(0., -65*x, -bank), pole_hint_world_xyz=tuple(pole))
        return replace(plan, foot_R=swing, pelvis_rotation_deg=(*plan.pelvis_rotation_deg[:2], bank),
                       spine_rotation_deg=(*plan.spine_rotation_deg[:2], lean))

