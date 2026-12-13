"""PARKOUR-03A motion intentions. All scene mutation belongs to the shared executor."""
from dataclasses import replace
from math import atan2, degrees, radians, sin, pi
import numpy as np
from mathutils import Matrix, Quaternion, Vector

from .body_kinematics import sample_body_pose_snapshot
from .contact_model import ContactType, compute_hand_target_from_surface
from .framework import MotionAction, MotionMode, ActionExecutionResult
from .joint_limits import compute_two_bone_reach_bounds
from .kinematic_bridge import KinematicPlannedPose, PlannedFootTarget, PlannedHandTarget
from .run_cycle import RunAction, compute_run_swing_point
from .sprint_brake import evaluate_brake_root_kinematics
from .upper_limb_trajectory import UpperLimbSegment, validate_upper_limb_segment_sequence

UP = Vector((0, 0, 1))


# [2026-12-12T23:40:43+08:00] PARKOUR-03A heading: recover horizontal travel from measured velocity so a rotating Root cannot reverse the route.
def heading(state):
    direction = Vector(state.velocity)
    direction.z = 0
    if direction.length < 1e-6:
        direction = Vector(state.forward_direction_world())
        direction.z = 0
    return direction.normalized()


class CarryRun(RunAction):
    # [2026-12-12T23:40:43+08:00] PARKOUR-03A can_start_from: admit moving sprint and roll exits that RunAction does not recognize.
    def can_start_from(self, state):
        return state.mode in (MotionMode.SPRINT, MotionMode.ROLL, MotionMode.RUN) and state.horizontal_speed_mps > 0

    # [2026-12-12T23:40:43+08:00] PARKOUR-03A execute: carry the preceding flight into the next touchdown because RunAction starts at phase zero.
    def execute(self, initial_state, context):
        cfg = context.config
        speed = initial_state.horizontal_speed_mps
        forward = heading(initial_state)
        if forward.dot(Vector((0, 1, 0))) < .99999:
            raise ValueError("RunAction requires its authored +Y corridor")
        if initial_state.contacts["foot_R"].is_locked or initial_state.gait_phase < .9:
            raise ValueError("RunAction requires the flight preceding left stance")
        origin = Vector(initial_state.position) + forward * (speed / cfg.fps)
        local = replace(cfg, run_step_length=speed * cfg.run_half_step_frames / cfg.fps)
        result = super().execute(initial_state.clone_with(position=tuple(origin)), replace(context, config=local))
        result.initial_state = initial_state
        return result


# [2026-12-12T23:40:43+08:00] PARKOUR-03A point: require real mesh hits because a missed ray must not become a placement.
def point(hit):
    if not hit.success:
        raise ValueError(hit.error_reason)
    return Vector(hit.contact_point_world)


# [2026-12-12T23:40:43+08:00] PARKOUR-03A arm_tracks: start action-local FK segments at observed joint angles to avoid a reset between actions.
def arm_tracks(pose, duration, keys):
    tracks = []
    for side in "LR":
        previous = tuple(tuple(map(degrees, pose.joint_rotations_rad[b + "." + side]))
                         for b in ("upper_arm", "forearm", "hand"))
        start = 0.
        segments = []
        for phase, left, right in keys:
            upper, elbow, wrist, spread = left if side == "L" else right
            goal = ((upper, 0., spread), (elbow, 0., 0.), (wrist, 0., 0.))
            stop = phase * duration
            segments.append(UpperLimbSegment("FK", start, stop-start, fk_start_deg=previous, fk_end_deg=goal))
            previous, start = goal, stop
        tracks.append(validate_upper_limb_segment_sequence(tuple(segments), side, max_time_sec=duration))
    return tracks


# [2026-12-12T23:40:43+08:00] PARKOUR-03A phase_value: sample normalized trunk and leg style independently of scene dimensions and absolute frames.
def phase_value(t, knots):
    return float(np.interp(t, *zip(*knots)))


# [2026-12-12T23:40:43+08:00] PARKOUR-03A free_stride: express free ankle arcs using sampled rest offsets, leaving actual joint solving to coordination.
def free_stride(pose, side, hip, orientation, flex, bend, fk):
    suffix = "." + side
    rest = pose.bone_rest_parent_matrices
    thigh, shin, foot = (b + suffix for b in ("thigh", "shin", "foot"))
    # Positive sagittal angle swings a hanging segment toward the direction of travel.
    shin_angle = flex - bend
    ankle_pitch = min(21., max(-34., -shin_angle))
    offset = (Quaternion((1,0,0), radians(flex)) @ Vector((0,0,-pose.bone_rest_lengths[thigh]))
              + Quaternion((1,0,0), radians(shin_angle)) @ Vector((0,0,-pose.bone_rest_lengths[shin])))
    ankle = hip + orientation @ (Matrix(rest[thigh]).translation + offset)
    fk[thigh], fk[shin], fk[foot] = (flex,0.,0.), (-bend,0.,0.), (ankle_pitch,0.,0.)
    rotation = orientation @ Quaternion((1,0,0), radians(shin_angle + ankle_pitch))
    return PlannedFootTarget(tuple(ankle), rotation_deg=tuple(map(degrees, rotation.to_euler())), contact_intent=False)


# [2026-12-12T23:40:43+08:00] PARKOUR-03A stance: query each landing through the environment because the sole anchor and ankle differ.
def stance(env, location, clearance):
    ground = env.query_ground_support_at(location.x, location.y)
    anchor = point(ground)
    ankle = anchor + Vector(ground.surface_normal_world) * clearance
    return PlannedFootTarget(tuple(ankle), is_locked=True, surface_id=ground.surface_id,
                             contact_anchor_reference_world_xyz=tuple(anchor))


class _ParkourAction(MotionAction):

    # [2026-12-12T23:40:43+08:00] PARKOUR-03A estimate_duration_frames: include recovery within one gait-aligned action to keep the next touchdown continuous.
    def estimate_duration_frames(self, initial_state, config, environment=None):
        return 2 * config.run_cycle_frames

    # [2026-12-12T23:40:43+08:00] PARKOUR-03A execute: plan from the committed body and compose local tracks before each shared Bridge dispatch.
    def execute(self, initial_state, context):
        cfg = context.config
        n = self.estimate_duration_frames(initial_state, cfg)
        dt = 1 / cfg.fps
        state = initial_state
        pose = sample_body_pose_snapshot(context.armature_obj, context.root_obj,
            time_sec=state.time_sec-dt, frame=state.frame-1, include_joint_space=True,
            joint_model=context.bridge_executor.controller.joint_model)
        forward = heading(state)
        yaw = Quaternion(UP, atan2(-forward.x, forward.y))
        lengths = pose.bone_rest_lengths
        model = context.bridge_executor.controller.joint_model
        _, leg = compute_two_bone_reach_bounds(lengths["thigh.L"], lengths["shin.L"], model.get_spec("shin.L"))
        _, reach = compute_two_bone_reach_bounds(lengths["upper_arm.L"], lengths["forearm.L"], model.get_spec("forearm.L"))
        base = Matrix(pose.root_to_armature_matrix) @ Matrix(pose.bone_rest_parent_matrices["root"]) @ Matrix(pose.bone_rest_parent_matrices["pelvis"])
        ankle_h = base.translation.z - lengths["thigh.L"] - lengths["shin.L"]
        setup, keys = self.prepare(context, pose, state, forward, leg, reach)
        tracks = arm_tracks(pose, (n-1)*dt, keys)
        states, rows = [], []
        for i in range(n):
            frame = initial_state.frame+i
            t = i/(n-1)
            root, hip, spin, pitch, spine, neck, mode, feet, fk, hands = self.intent(
                context, setup, state, pose, forward, yaw, leg, ankle_h, t, i)
            q = yaw @ Quaternion((1,0,0), radians(-spin))
            if q.dot(Quaternion(pose.root_orientation_quat)) < 0:
                q.negate()
            # Keep the intended hip pivot in world space while the assembly rotates about its own origin.
            displacement = base.inverted() @ (q.inverted() @ (hip-root))
            speed = (root-Vector(state.position)).dot(forward)/dt
            plan = KinematicPlannedPose(frame=frame, time_seconds=(frame-1)*dt, dt=dt,
                root_position=tuple(root), root_orientation_quat_world=tuple(q), root_yaw_deg=state.yaw_deg,
                pelvis_location=tuple(displacement), pelvis_rotation_deg=(-pitch,0.,0.),
                spine_rotation_deg=(-spine,0.,0.), neck_rotation_deg=(-neck,0.,0.), head_rotation_deg=(-.46*neck,0.,0.),
                speed_mps=speed, accel_mps2=(speed-state.horizontal_speed_mps)/dt, motion_mode=mode,
                gait_phase=(initial_state.gait_phase+(i+1)/cfg.run_cycle_frames)%1.,
                foot_L=feet[0], foot_R=feet[1], fk_joint_rotations_deg=fk,
                is_flight=not (hands or any(foot.is_locked for foot in feet)))
            plan, _ = context.compose_planned_pose(plan, tracks[0], tracks[1], action_time_sec=i*dt)
            # FK tracks clear both hand fields. Attach the real mesh contact after composition without enabling native arm IK.
            plan = replace(plan, hand_L=hands.get("L", PlannedHandTarget(None)), hand_R=hands.get("R", PlannedHandTarget(None)))
            result = context.bridge_executor.execute_frame(plan, keyframe=True, dt=dt)
            if not result.success or result.motion_state is None or result.body_motion_state is None:
                raise RuntimeError((frame, result.unmet_constraints))
            state, pose = result.motion_state, result.body_motion_state.pose
            states.append(state)
            rows.append(dict(frame=frame, root_y=state.position[1], speed_mps=state.horizontal_speed_mps,
                             com_world=pose.com_world, mode=state.mode.value))
        return ActionExecutionResult(self.name, initial_state, states[-1], states, rows)


class ForwardRollAction(_ParkourAction):
    name = "forward_roll"

    # [2026-12-12T23:41:57+08:00] PARKOUR-03A prepare: derive tuck scale and arm timing from the running body rather than a saved recovery frame.
    def prepare(self, ctx, pose, state, forward, leg, reach):
        hip = Matrix(pose.bone_world_matrices["pelvis"]).translation
        height = hip.z - state.position[2]
        keys = [
            (.10, (26,44,0,-6), (32,44,0,6)),
            (.25, (103,28,0,-10), (106,32,0,10)),
            (.36, (122,60,0,-10), (117,64,0,10)),
            (.53, (65,96,0,-9), (71,93,0,9)),
            (.66, (43,72,0,-8), (47,70,0,8)),
            (.80, (59,42,0,-6), (53,45,0,6)),
            (.92, (-37,65,0,-5), (39,83,0,5)),
            (1., (-15,65,0,-5), (15,72,0,5))]
        return (height, state.horizontal_speed_mps, pose.com_world[2]-hip.z), keys

    # [2026-12-12T23:41:57+08:00] PARKOUR-03A intent: separate forward roll, pelvic pitch and limb tuck, then regain stance within the same gait.
    def intent(self, ctx, setup, state, pose, forward, yaw, leg, clearance, t, i):
        cfg = ctx.config
        height, speed, balance = setup
        root = Vector(state.position) + forward * (state.horizontal_speed_mps / cfg.fps)
        root.z = point(ctx.environment.query_ground_support_at(root.x, root.y)).z
        phase = (state.gait_phase + 1/cfg.run_cycle_frames) % 1.
        spin = phase_value(t, [(0,0),(.1,2),(.2,22),(.35,87),(.50,180),(.65,270),(.75,328),(.85,358),(.92,360),(1,360)])
        pitch = phase_value(t, [(0,3.4),(.1,11),(.24,21),(.35,20),(.5,5),(.65,-5),(.75,-7),(.85,-3),(.94,1),(1,3.4)])
        spine = phase_value(t, [(0,12),(.2,39),(.37,56),(.52,56),(.72,42),(.90,21),(1,12)])
        neck = phase_value(t, [(0,-7),(.2,25),(.35,44),(.55,44),(.75,22),(.93,0),(1,-7)])
        bulk = pose.bone_rest_lengths["pelvis"] + pose.bone_rest_lengths["spine"]
        h = phase_value(t, [(0,height),(.1,.87*leg),(.2,.65*leg),(.275,.75*leg),
            (.35,1.26*bulk),(.425,1.34*bulk),(.5,1.05*bulk),(.575,.54*bulk),
            (.65,.225*leg),(.72,.33*leg),(.8,.56*leg),(.9,.83*leg),(1,height)])
        hip = root + UP*h
        orientation = yaw @ Quaternion((1,0,0), radians(-spin-pitch))
        feet, fk = [], {}
        for side, sign in (("L",-1),("R",1)):
            swing = (phase + (0 if side=="L" else .5)) % 1.
            prior = state.contacts["foot_"+side]
            lateral = yaw @ Matrix(pose.bone_rest_parent_matrices["thigh."+side]).translation
            if t < .095:
                # Continue the inherited landing and contralateral swing before push-off.
                local = round(swing*cfg.run_cycle_frames)
                lead = (cfg.run_stance_frames-1)/2
                center = root + lateral + forward*((lead-local)*speed/cfg.fps)
                if local < cfg.run_stance_frames:
                    anchor = Vector(prior.contact_world_xyz) if prior.is_locked else center
                    feet.append(stance(ctx.environment, anchor, clearance))
                    continue
                u = (local-2*lead)/(cfg.run_cycle_frames-2*lead)
                travel, lift = compute_run_swing_point(0., speed*cfg.run_cycle_frames/cfg.fps, u, cfg.run_step_height)
                target = center + forward*travel + UP*(lift+clearance)
                feet.append(PlannedFootTarget(tuple(target), rotation_deg=(-38*sin(pi*u),0.,0.), contact_intent=False))
                continue
            if side == "R" and .835 <= t <= .91:
                offset = (balance - (pose.com_world[2]-Matrix(pose.bone_world_matrices["pelvis"]).translation.z))
                anchor = Vector(prior.contact_world_xyz) if prior.is_locked else root+lateral+forward*(speed/cfg.fps+offset*.2)
                feet.append(stance(ctx.environment, anchor, clearance))
                continue
            flex = phase_value(t, [(0,30),(.1,54),(.2,91),(.35,110),(.46,116),(.68,116),
                (.76,110 if sign<0 else 98),(.84,91 if sign<0 else 59),(.92,72 if sign<0 else 26),(1,34 if sign<0 else 39)])
            bend = phase_value(t, [(0,50),(.10,85),(.20,110),(.35,125),(.46,135),(.70,135),
                (.8,129 if sign<0 else 122),(.9,105 if sign<0 else 69),(1,44 if sign<0 else 100)])
            asym = sign*2*sin(pi*t)
            feet.append(free_stride(pose,side,hip,orientation,flex+asym,bend+asym,fk))
        return root, hip, spin, pitch, spine, neck, MotionMode.ROLL, feet, fk, {}


class WallTraverseAction(_ParkourAction):
    name = "wall_traverse"

    # [2026-12-12T23:41:57+08:00] PARKOUR-03A estimate_duration_frames: scale takeoff, pull, clearance and settling with playback rate.
    def estimate_duration_frames(self, initial_state, config, environment=None):
        return round(2.42*config.fps)

    # [2026-12-12T23:41:57+08:00] PARKOUR-03A prepare: sense both wall faces, support depth and grasp patches to replace scene-specific coordinates.
    def prepare(self, ctx, pose, state, forward, leg, reach):
        env = ctx.environment
        mesh = env.mesh_adapter
        origin = Vector(state.position)
        face = env.query_spatial_surface(tuple(pose.com_world), tuple(forward), max_distance=leg*6)
        front = point(face)
        normal = Vector(face.surface_normal_world)
        inward = -normal
        right = inward.cross(UP).normalized()
        hand = pose.bone_rest_lengths["hand.L"]
        above = front + UP*(leg*4) + inward*(hand*.4)
        cap = mesh.ray_cast(tuple(above), tuple(-UP), distance=leg*5)
        top = point(cap)
        edge = top - inward*((top-front).dot(inward))
        back = point(mesh.ray_cast(tuple(front + inward*leg*4),tuple(normal),distance=leg*5))
        depth = (back-front).dot(inward)
        floor = point(env.query_ground_support_at(origin.x, origin.y))
        rise = top.z-floor.z
        torso = pose.bone_rest_lengths["pelvis"] + pose.bone_rest_lengths["spine"]
        grips = {}
        for side, sign in (("L",-1), ("R",1)):
            shoulder = Matrix(pose.bone_world_matrices["upper_arm."+side]).translation
            width = abs((shoulder-origin).dot(right))
            sample = edge + inward*min(depth*.25,hand*.4) + right*sign*width
            surface = mesh.find_nearest(tuple(sample), max_distance=hand*.5)
            wrist, rotation = compute_hand_target_from_surface(side, surface, tuple(inward))
            grips[side] = PlannedHandTarget(wrist, enabled=False, rotation_deg=rotation,
                is_locked=True, contact_intent=True, surface_id=surface.surface_id,
                contact_type=ContactType.GRASP, normal_world=surface.surface_normal_world)
        print("WALL", tuple(edge), tuple(normal), rise, depth, grips, flush=True)
        keys = [
            (.06, (-39,36,0,-4),(-36,40,0,4)), (.12, (32,62,0,-3),(45,54,0,3)),
            (.19, (74,73,-23,0),(78,69,-23,0)), (.25, (88,87,-62,0),(88,87,-62,0)),
            (.31, (47,114,-53,0),(47,114,-53,0)), (.36,(30,120,-35,0),(30,120,-35,0)),
            (.43,(12,101,15,0),(12,101,15,0)), (.49,(26,62,53,0),(26,62,53,0)),
            (.56,(6,39,28,0),(7,41,28,0)), (.65,(10,50,4,0),(29,51,4,0)),
            (.74,(58,45,0,-4),(80,38,0,4)), (.81,(76,25,0,-6),(52,42,0,6)),
            (.87,(24,28,0,-6),(8,32,0,6)), (.93,(-11,19,0,-5),(-14,18,0,5)),
            (1.,(0,13,0,-5),(0,13,0,5))]
        return (origin, edge, inward, depth, rise, grips, torso, reach, state.horizontal_speed_mps), keys


    # [2026-12-12T23:42:45+08:00] PARKOUR-03A intent: turn measured approach speed into upward motion and clear the sensed cap before sitting.
    def intent(self, ctx, setup, state, pose, forward, yaw, leg, clearance, t, i):
        origin, edge, inward, depth, rise, grips, torso, reach, speed = setup
        cfg = ctx.config
        n = self.estimate_duration_frames(state, cfg)
        brake = round(.25*n)
        travel = (edge-origin).dot(inward)
        step = i+1
        disp = evaluate_brake_root_kinematics(step, speed, brake, cfg.fps)[0]
        full = evaluate_brake_root_kinematics(brake, speed, brake, cfg.fps)[0]
        seat = min(depth*.55, depth-.55*pose.bone_rest_lengths["thigh.L"])
        if step <= brake:
            u = step/brake
            gap = travel - disp - (travel-full-.93*reach)*u*u*(3-2*u)
        else:
            gap = phase_value(t, [(.24,.93*reach),(.31,.84*reach),(.49,.82*reach),
                (.56,.77*reach),(.62,.60*reach),(.70,.12*reach),(.79,-.52*seat),(.89,-seat),(1,-seat)])
        root = edge - inward*gap - UP*rise
        h = phase_value(t, [(0,leg+clearance+cfg.run_pelvis_base_z),(.045,.88*leg),(.075,leg),
            (.12,.52*rise),(.18,.60*rise),(.25,rise-torso-.07*reach),(.31,rise-.96*reach),
            (.36,rise-.75*reach),(.43,rise-.34*reach),(.49,rise+.05*reach),
            (.56,rise+.43*reach),(.62,rise+.70*leg),(.70,rise+.72*leg),
            (.78,rise+.52*leg),(.84,rise+.27*leg),(.88,rise+.13*leg),
            (.91,rise+clearance),(.96,rise+.10*leg),(1,rise+.10*leg)])
        hip = root + UP*h
        pitch = phase_value(t, [(0,3.4),(.07,6),(.25,4),(.36,9),(.5,19),(.56,20),(.64,4),
                                (.74,-14),(.84,-10),(.91,1),(.96,-2),(1,-2)])
        spine = phase_value(t, [(0,12),(.05,18),(.18,9),(.25,10),(.36,17),(.5,32),(.56,35),
                                (.64,23),(.74,8),(.84,8),(.91,12),(.96,5),(1,5)])
        orientation = yaw @ Quaternion((1,0,0),radians(-pitch))
        hands = grips if .25 <= t <= .49 else {}
        feet, fk = [], {}
        for side in "LR":
            suffix = "."+side
            lateral = yaw @ Matrix(pose.bone_rest_parent_matrices["thigh"+suffix]).translation
            if side=="L" and t<=.07:
                prior = state.contacts["foot_L"]
                anchor = Vector(prior.contact_world_xyz) if prior.is_locked else origin + lateral + forward*(speed*2.5/cfg.fps)
                feet.append(stance(ctx.environment,anchor,clearance))
            elif side=="R" and .18<=t<=.31:
                # The free foot aims its toe at the face. Vertical ground locking is not a wall contact.
                toe = edge + lateral - UP*(.55*rise)
                ankle = toe - inward*pose.bone_rest_lengths["foot.R"]
                feet.append(PlannedFootTarget(tuple(ankle), contact_intent=False))
            else:
                if side=="L":
                    flex = phase_value(t,[(0,34),(.07,15),(.12,14),(.25,58),(.36,79),(.49,78),
                        (.56,88),(.62,108),(.65,116),(.74,104),(.84,91),(.90,88),(.96,89),(1,89)])
                    bend = phase_value(t,[(0,44),(.07,36),(.12,44),(.25,105),(.49,114),(.62,130),
                        (.70,94),(.78,65),(.86,78),(.91,102),(.96,90),(1,90)])
                else:
                    flex = phase_value(t,[(0,39),(.07,85),(.12,101),(.18,108),(.31,69),(.43,39),
                        (.49,45),(.56,61),(.62,92),(.7,116),(.79,106),(.87,87),(.96,88),(1,88)])
                    bend = phase_value(t,[(0,100),(.05,113),(.12,88),(.31,68),(.43,65),(.49,92),
                        (.56,115),(.62,129),(.70,113),(.79,77),(.91,98),(.96,93),(1,93)])
                feet.append(free_stride(pose,side,hip,orientation,flex,bend,fk))
        mode = (MotionMode.JUMP if t<.18 else MotionMode.WALL_RUN if t<.25 else
                MotionMode.CLIMB if t<.5 else MotionMode.VAULT if t<.91 else MotionMode.STOP)
        return root, hip, 0., pitch, spine, -min(17.,(pitch+spine)*.48), mode, feet, fk, hands


