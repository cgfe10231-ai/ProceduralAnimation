"""COMBAT-01. Guard, load, diagonal cut, follow-through and recovery."""
from mathutils import Vector
from .active_parkour import VaultContext
from .framework import MotionMode
from .parkour_actions import UP, _ParkourAction, phase_value, stance
from .terrain_walk import _smoothstep01


# [2026-12-22T23:42:21.7550785+08:00] COMBAT-01 LightAttackAction supplies sword intent absent from the locomotion library.
class LightAttackAction(_ParkourAction):
    name = "light_attack"
    duration = 1.0
    entry = .15  # let the production rig settle into guard before the visible clip

    # [2026-12-22T23:42:21.7550785+08:00] COMBAT-01 estimate_duration_frames includes entry so the planner allocates the complete clip.
    def estimate_duration_frames(self, initial_state, config, environment=None):
        return round(config.fps * self.duration / (1 - self.entry)) + 1

    # [2026-12-22T23:42:21.7550785+08:00] COMBAT-01 execute reuses the existing pelvic turn composer because the base intent only exposes pitch.
    def execute(self, initial_state, context):
        return super().execute(initial_state, VaultContext(**vars(context), action=self))

    # [2026-12-22T23:42:21.7550785+08:00] COMBAT-01 prepare fixes both support sites and defines arm phases to avoid per-frame pose writing.
    def prepare(self, ctx, pose, state, forward, leg, reach):
        origin = Vector(state.position)
        right = forward.cross(UP)
        offset = (.18 * right - .085 * forward) * leg
        guard = ((12, 36, 0, 12), (21, 55, -14, -12))
        keys = [(self.entry, *guard), (.23, *guard),
                (.44, (38, 52, -6, 18), (77, 52, -13, -38)),
                (.51, (24, 59, 0, 26), (74, 28, -17, -17)),
                (.62, (-10, 37, 6, 32), (39, 18, -34, 21)),
                (.71, (-16, 32, 4, 28), (28, 27, -32, 25)),
                (.84, (2, 40, 0, 17), (20, 45, -25, 5)),
                (1., *guard)]
        return (origin, right, (origin-offset, origin+offset)), keys

    # [2026-12-22T23:42:21.7550785+08:00] COMBAT-01 intent transfers weight between planted feet and leads the cut with the hips for balance.
    def intent(self, ctx, setup, state, pose, forward, yaw, leg, clearance, t, i):
        origin, right, anchors = setup
        phases = (0., .21, .41, .59, .70, 1.)
        u = phase_value(t, tuple(zip(phases, range(len(phases)))))
        k = min(int(u), len(phases)-2)
        u = k + _smoothstep01(u-k)
        self.turn, side, advance, drop, pitch, lean = (
            phase_value(u, tuple(enumerate(values))) for values in (
                (0, 0, -11, 13, 10, 0), (0, 0, .032, -.028, -.033, 0),
                (0, 0, -.022, .038, .031, 0), (.047, .047, .068, .079, .071, .047),
                (2, 2, 1, 6, 5, 2), (2, 2, -3, 6, 7, 2)))
        root = origin + leg * (side*right + advance*forward)
        hip = root + UP * (clearance + leg*(1-drop))
        feet = [stance(ctx.environment, p, clearance) for p in anchors]
        return root, hip, 0., pitch, lean, -.6*(pitch+lean), MotionMode.IDLE, feet, {}, {}
