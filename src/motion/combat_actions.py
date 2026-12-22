"""Independent standing sword attack for the common motion planner."""
from math import degrees
from mathutils import Matrix, Quaternion, Vector
from src.rig.ik import get_leg_ik_state
from .contact_model import DEFAULT_LIMB_LOCAL_ANCHORS, LIMB_TO_BONE_NAME
from .body_kinematics import sample_body_pose_snapshot
from .framework import ActionExecutionResult, MotionAction, MotionMode, MotionRuntimeContext
from .joint_limits import compute_two_bone_reach_bounds
from .kinematic_bridge import KinematicPlannedPose, PlannedFootTarget
from .upper_limb_trajectory import (
    UpperLimbSegment, _evaluate_upper_limb_progress, validate_upper_limb_segment_sequence,
)


# [2026-12-23T00:00:05.4911704+08:00] COMBAT-01 LightAttackAction owns sword phases directly so a stationary attack can open a sequence.
class LightAttackAction(MotionAction):
    name = "light_attack"
    duration = 1.0
    entry = .15  # let the production rig settle into guard before the visible clip

    # [2026-12-22T23:42:21.7550785+08:00] COMBAT-01 estimate_duration_frames includes entry so the planner allocates the complete clip.
    def estimate_duration_frames(self, initial_state, config, environment=None):
        return round(config.fps * self.duration / (1 - self.entry)) + 1

    # [2026-12-23T00:00:05.4911704+08:00] COMBAT-01 prepare anchors the stance and builds arm segments from the initialized joints to avoid a pose jump.
    def prepare(self, ctx, pose, duration):
        origin = Vector(pose.root_position)
        basis = Quaternion(pose.root_orientation_quat)
        forward = basis @ Vector((0, 1, 0))
        right = basis @ Vector((1, 0, 0))
        lengths = pose.bone_rest_lengths
        model = ctx.bridge_executor.controller.joint_model
        _, leg = compute_two_bone_reach_bounds(lengths["thigh.L"], lengths["shin.L"], model.get_spec("shin.L"))
        # [2026-12-23T00:08:20.7596583+08:00] COMBAT-01 prepare preserves the evaluated support footprint instead of imposing a stagger.
        world = pose.bone_world_matrices
        pelvis_base = Matrix(world[pose.bone_parent_names["pelvis"]]) @ Matrix(pose.bone_rest_parent_matrices["pelvis"])
        pelvis_local = pelvis_base.inverted() @ Matrix(world["pelvis"])
        feet = []
        for limb in ("foot_L", "foot_R"):
            bone = LIMB_TO_BONE_NAME[limb]
            foot = Matrix(world[bone])
            local = Vector(DEFAULT_LIMB_LOCAL_ANCHORS[limb])
            site = foot @ local
            hit = ctx.environment.query_ground_support_at(site.x, site.y)
            if not hit.success:
                raise ValueError(hit.error_reason)
            neutral = Matrix(pose.root_to_armature_matrix) @ ctx.armature_obj.data.bones[bone].matrix_local
            rotation = foot.to_quaternion() @ neutral.to_quaternion().inverted()
            # [2026-12-23T00:21:29.8043662+08:00] COMBAT-01 prepare reads the native pole to disambiguate flexion near full extension.
            pole = get_leg_ik_state(ctx.armature_obj, limb[-1], update_scene=False)["pole_world"]
            feet.append(PlannedFootTarget(
                tuple(foot.translation), is_locked=True, surface_id=hit.surface_id,
                rotation_deg=tuple(map(degrees, rotation.to_euler("XYZ"))),
                normal_world=tuple(hit.surface_normal_world), pole_hint_world_xyz=tuple(pole),
                contact_anchor_reference_world_xyz=tuple(hit.contact_point_world)))

        guard = ((12, 36, 0, 12), (21, 55, -14, -12))
        keys = [(self.entry, *guard), (.23, *guard),
                (.44, (38, 52, -6, 18), (77, 52, -13, -38)),
                (.51, (24, 59, 0, 26), (74, 28, -17, -17)),
                (.62, (-10, 37, 6, 32), (39, 18, -34, 21)),
                (.71, (-16, 32, 4, 28), (28, 27, -32, 25)),
                (.84, (2, 40, 0, 17), (20, 45, -25, 5)),
                (1., *guard)]
        tracks = []
        for index, side in enumerate(("L", "R"), start=1):
            start = tuple(tuple(map(degrees, pose.joint_rotations_rad[f"{bone}.{side}"]))
                          for bone in ("upper_arm", "forearm", "hand"))
            segments = []
            begin = 0.
            for key in keys:
                end = key[0] * duration
                swing, flex, wrist, spread = key[index]
                goal = ((swing, 0., spread), (flex, 0., 0.), (wrist, 0., 0.))
                segments.append(UpperLimbSegment("FK", begin, end-begin, fk_start_deg=start, fk_end_deg=goal))
                start, begin = goal, end
            tracks.append(validate_upper_limb_segment_sequence(tuple(segments), side, max_time_sec=duration))
        return (origin, right, forward, leg, feet, pose, pelvis_local.translation), tracks

    # [2026-12-23T00:00:05.4911704+08:00] COMBAT-01 intent coordinates weight transfer and torso rotation with the cut while keeping support sites fixed.
    def intent(self, setup, state, frame, seconds, dt, t):
        origin, right, forward, leg, feet, initial, pelvis_start = setup
        phases = (0., .21, .41, .59, .70, 1.)
        k = next(i for i, end in enumerate(phases[1:]) if t <= end)
        _, blend = _evaluate_upper_limb_progress(t, phases[k], phases[k+1]-phases[k])
        turn, side, advance, drop, pitch, lean = (
            values[k] + blend * (values[k+1]-values[k]) for values in (
                (0, 0, -8, 10, 7, 0), (0, 0, .018, -.016, -.018, 0),
                (0, 0, -.012, .022, .018, 0), (.024, .024, .038, .043, .038, .024),
                (2, 2, 1, 6, 5, 2), (2, 2, -3, 6, 7, 2)))
        # [2026-12-23T00:08:20.7596583+08:00] COMBAT-01 intent eases all axial references from the actual sequence seed into guard.
        _, ready = _evaluate_upper_limb_progress(t, 0., self.entry)
        axial = {}
        for bone, target in (("pelvis", (-pitch, turn, 0.)), ("spine", (-lean, .48*turn, 0.)),
                             ("neck", (.6*(pitch+lean), -.7*turn, 0.)), ("head", (.25*(pitch+lean), -.35*turn, 0.))):
            start = Vector(tuple(map(degrees, initial.joint_rotations_rad[bone])))
            axial[bone] = tuple(start.lerp(Vector(target), ready))
        pelvis = pelvis_start.lerp(Vector((0., -leg*drop, 0.)), ready)
        root = origin + leg * (side*right + advance*forward)
        speed = (root-Vector(state.position)).dot(forward)/dt
        return KinematicPlannedPose(
            frame=frame, time_seconds=seconds, dt=dt, motion_mode=MotionMode.IDLE,
            root_position=tuple(root), root_orientation_quat_world=initial.root_orientation_quat, root_yaw_deg=state.yaw_deg,
            speed_mps=speed, accel_mps2=(speed-state.horizontal_speed_mps)/dt,
            pelvis_location=tuple(pelvis), pelvis_rotation_deg=axial["pelvis"],
            spine_rotation_deg=axial["spine"], neck_rotation_deg=axial["neck"],
            head_rotation_deg=axial["head"], foot_L=feet[0], foot_R=feet[1])

    # [2026-12-23T00:00:05.4911704+08:00] COMBAT-01 execute samples the real sequence entry and feeds back committed results without assuming a predecessor.
    def execute(self, initial_state, context: MotionRuntimeContext):
        bridge = context.bridge_executor
        fps = context.config.fps
        count = self.estimate_duration_frames(initial_state, context.config)
        pose = sample_body_pose_snapshot(
            context.armature_obj, context.root_obj, frame=initial_state.frame, time_sec=initial_state.time_sec,
            include_joint_space=True, joint_model=bridge.controller.joint_model)
        setup, tracks = self.prepare(context, pose, (count-1)/fps)
        state = initial_state
        states, records = [], []
        for index in range(count):
            elapsed = index/fps
            plan = self.intent(setup, state, initial_state.frame+index, initial_state.time_sec+elapsed,
                               1/fps, index/(count-1))
            composed, _ = context.compose_planned_pose(plan, *tracks, action_time_sec=elapsed)
            result = bridge.execute_frame(composed, keyframe=True, dt=1/fps)
            if not result.success or result.motion_state is None or result.body_motion_state is None:
                raise RuntimeError((plan.frame, result.unmet_constraints))
            state = result.motion_state
            states.append(state)
            records.append(dict(frame=state.frame, root_y=state.position[1], speed_mps=state.horizontal_speed_mps,
                                com_world=result.body_motion_state.pose.com_world, mode=state.mode.value))
        return ActionExecutionResult(self.name, initial_state, state, states, records)
