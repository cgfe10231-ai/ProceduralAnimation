"""Opt-in third-item constraints. Inputs and evidence are owned by the sandbox."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
import math

import numpy as np
from mathutils import Euler, Quaternion, Vector

from src.motion.body_inertia import map_velocity_to_columns
from src.motion.body_kinematics import relative_angular_velocity
from src.motion.contact_model import LIMB_TO_BONE_NAME
from src.motion.joint_limits import ROM_CANDIDATE_TOLERANCE_RAD


# [INTRODUCED 2026-12-07T21:42:23+08:00] TASK third-joint
# TYPE: ExperimentalConstraints
# PURPOSE: Carry read-only frame inputs without acquiring any human state.
# SOURCE: FIX3 directional limits and FIX-1 sequence BOX, supplied by the sandbox.
@dataclass(frozen=True)
class ExperimentalConstraints:
    root_box: tuple[tuple[float, float, float], tuple[float, float, float]]
    velocity_bounds: Mapping
    numerical_backend: Callable
    emd_attribution: tuple[tuple[str, str, float, Mapping[str, tuple[float, ...]], float], ...] = ()
    # EMD records: bone, local Euler axis, attributed increment, scaled local
    # residual blocks keyed by existing residual name, and experimental weight.
    # None-sided velocity limits are unobserved.
    # [INTRODUCED 2026-12-10T17:25:39+08:00] TASK FB-F13/14-2
    # TYPE: ExperimentalConstraints
    # PURPOSE: Opt into VB with caller-supplied research calibration, without production defaults.
    vb_reference_capacity: Mapping[str, float] | None = None
    vb_epsilon: float = 0.0


def skew(v):
    x, y, z = v
    return np.array([[0.0, -z, y], [z, 0.0, -x], [-y, x, 0.0]])

def jl(v):
    K = skew(v)
    t2 = float(v @ v)
    if t2 < 1e-08:
        a = 0.5 - t2 / 24 + t2 * t2 / 720
        b = 1 / 6 - t2 / 120 + t2 * t2 / 5040
    else:
        t = math.sqrt(t2)
        a = (1 - math.cos(t)) / t2
        b = (t - math.sin(t)) / (t2 * t)
    return np.eye(3) + a * K + b * (K @ K)

def jli(v):
    K = skew(v)
    t2 = float(v @ v)
    if t2 < 1e-08:
        a = 1 / 12 + t2 / 720 + t2 * t2 / 30240
    else:
        t = math.sqrt(t2)
        if abs(t - math.pi) < 1e-10:
            raise ValueError('SO(3) shortest-arc Log branch boundary')
        a = (1 - 0.5 * t / math.tan(0.5 * t)) / t2
    return np.eye(3) - 0.5 * K + a * (K @ K)

def log_rate_derivative(phi, mapping, right=False):
    return jli(-phi if right else phi) @ mapping

# [INTRODUCED 2026-12-07T21:42:23+08:00] TASK third-joint
# FUNCTION: analytic
# SOURCE: FIX3 analytic finite chart, momentum and SO(3) differentiation.
# PURPOSE: Re-linearize the same residual evaluator at the current finite pose.
# REASON: Keep left/world and right/local rotation-rate derivatives distinct.
def analytic(L, *, soft=False):
    u = L['u']
    ev = L['evaluated']
    pose = ev[1]
    mats = {k: np.asarray(v, dtype=float) for k, v in ev[4].items()}
    parents = L['parents']
    cols = L['columns']
    n = len(u)
    m = len(cols)
    B = L['basis'].copy()
    B[3:6, 3:6] = jl(u[3:6])
    idx = {c: i for i, c in enumerate(cols)}
    for bone, axes in L['variable_axes'].items():
        x, y, _ = ev[5][bone]
        sx, cx = (math.sin(x), math.cos(x))
        sy, cy = (math.sin(y), math.cos(y))
        E = np.array([[1.0, 0.0, -sy], [0.0, cx, sx * cy], [0.0, -sx, cx * cy]])
        row = idx['JOINT_ROTATION', bone, 'X']
        for a, j in axes:
            B[row:row + 3, j] = E[:, a]
    root = np.asarray(pose.root_position)
    pelvis_basis = (mats[parents['pelvis']] @ np.asarray(L['rest_matrices']['pelvis'], dtype=float))[:3, :3]
    axes = np.zeros((m, 3))
    origins = np.zeros((m, 3))
    rot = np.zeros(m, dtype=bool)
    owner = []
    for j, (kind, bone, axis) in enumerate(cols):
        a = 'XYZ'.index(axis)
        if kind == 'ROOT_TRANSLATION':
            axes[j] = np.eye(3)[a]
            owner.append(None)
        elif kind == 'ROOT_ROTATION':
            axes[j] = np.eye(3)[a]
            origins[j] = root
            rot[j] = True
            owner.append(None)
        elif kind == 'PELVIS_TRANSLATION':
            axes[j] = pelvis_basis[:, a]
            owner.append('pelvis')
        elif kind == 'JOINT_ROTATION':
            axes[j] = mats[bone][:3, a]
            origins[j] = mats[bone][:3, 3]
            rot[j] = True
            owner.append(bone)
        else:
            raise ValueError('Unknown geometric coordinate ' + repr(cols[j]))
    ancestor = {}
    for bone in parents:
        a = set()
        k = bone
        while k is not None:
            a.add(k)
            k = parents[k]
        ancestor[bone] = a

    def geo(bone, p):
        mask = np.array([o is None or o in ancestor[bone] for o in owner])
        v = axes.copy()
        v[rot] = np.cross(axes[rot], p - origins[rot])
        v *= mask[:, None]
        w = axes * (mask & rot)[:, None]
        return (v, w, mask)
    boneJ = {}
    boneW = {}
    for bone, T in mats.items():
        v, w, _ = geo(bone, T[:3, 3])
        boneJ[bone] = v.T @ B
        boneW[bone] = w.T @ B

    def point(bone, p):
        return geo(bone, p)[0].T @ B

    def error_rotation(bone, goal):
        e = np.asarray(tuple(relative_angular_velocity(ev[4][bone].to_quaternion(), goal, 1.0, frame='world')))
        return -log_rate_derivative(e, boneW[bone], right=True)

    def root_local(p):
        q = Quaternion(pose.root_orientation_quat)
        offset = np.asarray(tuple(q @ (L['q_plan'].conjugated() @ (Vector(p) - Vector(L['plan_root'])))))
        return (root + offset, B[:3] - skew(offset) @ B[3:6])
    segs = L['segments']
    mass = np.array([s.mass_ratio * L['mass_distribution'].total_mass_kg for s in segs])
    M = mass.sum()
    positions = np.array([pose.segment_positions[s.segment_id] for s in segs])
    geom = [geo(s.bone_name, p) for s, p in zip(segs, positions)]
    V = np.array([g[0] for g in geom])
    W = np.array([g[1] for g in geom])
    Jc = np.einsum('i,imk->mk', mass, V) / M
    J = np.zeros((len(ev[0]), n))
    rows = {}
    soft_maps = []
    if L['constrained_interval']:
        rows['com_displacement'] = Jc.T @ B
        nu = np.array(map_velocity_to_columns(cols, ev[2]))
        dt = L['dt']
        dnu = np.zeros((m, n))
        dnu[:3] = B[:3] / dt
        dnu[6:9] = B[6:9] / dt
        dnu[3:6] = log_rate_derivative(nu[3:6] * dt, B[3:6]) / dt
        for bone in L['variable_axes']:
            j = idx['JOINT_ROTATION', bone, 'X']
            sl = slice(j, j + 3)
            dnu[sl] = log_rate_derivative(nu[sl] * dt, B[sl], right=True) / dt
        da = np.zeros((m, n, 3))
        do = np.zeros_like(da)
        do[3:6] = B[:3].T
        for j, (kind, bone, axis) in enumerate(cols):
            if kind == 'PELVIS_TRANSLATION':
                da[j] = np.cross(boneW[parents['pelvis']].T, axes[j])
            elif kind == 'JOINT_ROTATION':
                da[j] = np.cross(boneW[bone].T, axes[j])
                do[j] = boneJ[bone].T
        dV = []
        dW = []
        for p, (v, w, mask) in zip(positions, geom):
            dp = (v.T @ B).T
            dv = da.copy()
            dv[rot] = np.cross(da[rot], (p - origins[rot])[:, None, :]) + np.cross(axes[rot, None, :], dp[None, :, :] - do[rot])
            dV.append(dv * mask[:, None, None])
            dW.append(da * (mask & rot)[:, None, None])
        dV = np.asarray(dV)
        dW = np.asarray(dW)
        dJc = np.einsum('i,imnk->mnk', mass, dV) / M
        com = np.asarray(pose.com_world)
        dc = (Jc.T @ B).T
        A = np.zeros((3, m))
        dAnu = np.zeros((3, n))
        for i, s in enumerate(segs):
            I = np.asarray(ev[3].segments[s.segment_id].world_inertia_com.to_tuple())
            r = positions[i] - com
            w = W[i].T @ nu
            v = (V[i] - Jc).T @ nu
            dw = np.einsum('m,mnk->nk', nu, dW[i])
            dv = np.einsum('m,mnk->nk', nu, dV[i] - dJc)
            omega = (W[i].T @ B).T
            dIw = np.cross(omega, I @ w) - np.cross(omega, w) @ I.T
            A += I @ W[i].T + mass[i] * np.cross(r, V[i] - Jc).T
            dAnu += (dIw + dw @ I.T + mass[i] * (np.cross((V[i].T @ B).T - dc, v) + np.cross(r, dv))).T
        A0 = np.asarray(L['source_momentum_matrix'][2]).T
        rows['angular_momentum_integral'] = 0.5 * dt * (dAnu + (A0 + A) @ dnu)
    for hinge in L['native_hinges']:
        h = np.zeros((3, n))
        for a, j in L['variable_axes'][hinge]:
            if a in (1, 2):
                h[a, j] = 1.0
        rows[hinge + '_native_axis'] = h
    for limb, target in L['targets'].items():
        if limb not in L['anchor_targets'] and target is None:
            continue
        endpoint = LIMB_TO_BONE_NAME[limb]
        hinge = parents[endpoint]
        upper = parents[hinge]
        hand = limb.startswith('hand')
        p = mats[endpoint][:3, 3]
        h = mats[hinge][:3, 3]
        s = mats[upper][:3, 3]
        dp = boneJ[endpoint]
        dh = boneJ[hinge]
        ds = boneJ[upper]
        if limb in L['anchor_targets']:
            _, offset = L['anchor_targets'][limb]
            q = p + mats[endpoint][:3, :3] @ np.asarray(offset)
            rows[limb + '_anchor'] = point(endpoint, q)
            if soft and target is not None and (target.world_xyz is not None):
                soft_maps.append(dp)
        elif target is not None and target.world_xyz is not None:
            rows[limb + '_endpoint'] = dp - (root_local(target.world_xyz)[1] if hand and target.position_space == 'ROOT_LOCAL' else 0.0)
        if target is not None and target.rotation_deg is not None:
            goal = Euler(tuple((math.radians(v) for v in target.rotation_deg)), 'XYZ').to_quaternion()
            if not hand:
                goal = goal @ L['neutral_arm_rotation'] @ L['rest_absolute'][endpoint].to_quaternion()
            Jr = error_rotation(endpoint, goal)
            if hand or limb not in L['anchor_targets']:
                rows[limb + '_rotation'] = Jr
            elif soft:
                soft_maps.append(-L['inertia_scale'] * Jr)
        if target is not None and target.pole_hint_world_xyz is not None:
            pole = np.asarray(target.pole_hint_world_xyz)
            dpol = np.zeros((3, n))
            if hand and target.position_space == 'ROOT_LOCAL':
                pole, dpol = root_local(pole)
            a = p - s
            b = pole - s
            N = np.cross(a, b)
            length = np.linalg.norm(N)
            if length <= 1e-08:
                raise ValueError('Undefined Pole plane')
            unit = N / length
            dN = np.cross((dp - ds).T, b).T + np.cross(a, (dpol - ds).T).T
            dn = (np.eye(3) - np.outer(unit, unit)) @ dN / length
            rows[limb + '_pole_plane'] = (unit @ (dh - ds) + (h - s) @ dn)[None, :]
    for i, (name, _, _) in enumerate(L['specs']):
        a, b = L['boundaries'][i:i + 2]
        J[a:b] = rows[name]
    if not np.isfinite(J).all():
        raise ValueError('Nonfinite analytic Jacobian')
    if not soft:
        return (J, pelvis_basis, None, rate_maps(L, B, Jc, idx))
    head_map = -error_rotation('head', L['authored_head'])
    head_error = np.asarray(tuple(relative_angular_velocity(ev[4]['head'].to_quaternion(), L['authored_head'], 1.0, frame='world')))
    anchor_map = np.vstack(soft_maps) if soft_maps else np.zeros((0, n))
    if anchor_map.shape[0] != len(ev[7]):
        raise ValueError('Anchor preference shape mismatch')
    return (J, pelvis_basis, (head_map, head_error, anchor_map), rate_maps(L, B, Jc, idx))

def rates(v):
    out = {'root/linear_relative_com': np.asarray(v.root_linear_velocity) - np.asarray(v.com_linear_velocity), 'root/angular_world': np.asarray(v.root_angular_velocity), 'pelvis/linear_local': np.asarray(v.pelvis_local_linear_velocity)}
    out.update({f'joint/{b}/angular_local': np.asarray(w) for b, w in v.joint_angular_velocities.items()})
    return out

def rate_maps(L, B, Jc, idx):
    if L['initializing'] or L['reference_only']:
        return {}
    dt = L['dt']
    v = L['evaluated'][2]
    rr = rates(v)
    maps = {'root/linear_relative_com': (B[:3] - Jc.T @ B) / dt, 'root/angular_world': log_rate_derivative(rr['root/angular_world'] * dt, B[3:6]) / dt, 'pelvis/linear_local': B[6:9] / dt}
    for bone in L['variable_axes']:
        j = idx['JOINT_ROTATION', bone, 'X']
        key = f'joint/{bone}/angular_local'
        maps[key] = log_rate_derivative(np.asarray(v.joint_angular_velocities[bone]) * dt, B[j:j + 3], right=True) / dt
    return maps

def rom_rows(L):
    q = L['evaluated'][5]
    n = len(L['u'])
    rows = []
    margins = []
    tolerance = ROM_CANDIDATE_TOLERANCE_RAD

    def add(row, occupied, capacity, label):
        rows.append(row)
        margins.append((label, float(occupied), float(capacity)))
    for bone, coords in L['variable_axes'].items():
        spec = L['limits'].get(bone)
        if spec is None:
            continue
        v = np.array(q[bone])
        B = np.zeros((3, n))
        for a, j in coords:
            B[a, j] = 1.0
            lo, hi = (spec.min_rad[a], spec.max_rad[a])
            if a == 0 and bone in L['native_hinges'] and (L['native_hinge_limits'] is not None) and (bone in L['native_hinge_limits']):
                l, r = L['native_hinge_limits'][bone]
                lo = max(lo, l)
                hi = min(hi, r)
            add(B[a], v[a], hi + tolerance, (bone, a, 1))
            add(-B[a], -v[a], -lo + tolerance, (bone, a, -1))
        limit = spec.compound_cone_max_rad
        if limit is None:
            continue
        if spec.constraint_mode.name == 'ELLIPTICAL_CONE':
            a = v[[0, 2]]
            C = B[[0, 2]]
            mag = float(np.linalg.norm(a))
            magnitude_map = a @ C / mag if mag else np.zeros(n)
            add(magnitude_map, mag, limit + tolerance, (bone, 'cone', 1))
            radii = np.array([spec.max_rad[i] if v[i] > 0 else -spec.min_rad[i] for i in (0, 2)])
            inv = np.divide(1.0, radii, out=np.zeros(2), where=radii > 0)
            scaled = a * inv
            ratio = np.linalg.norm(scaled)
            if ratio:
                ratio_map = (scaled * inv) @ C / ratio
                # Same angular excess as the existing directional ellipse limit.
                ellipse_map = (1 - 1 / ratio) * magnitude_map + mag / ratio**2 * ratio_map
                add(ellipse_map, mag * (1 - 1 / ratio), tolerance, (bone, 'ellipse', 1))
        else:
            quat = Euler(tuple(v), 'XYZ').to_quaternion().normalized()
            xyz = np.array([quat.x, quat.y, quat.z])
            xyz *= 1 if quat.w >= 0 else -1
            mag = float(np.linalg.norm(xyz))
            angle = 2 * math.atan2(mag, abs(quat.w))
            x, y, _ = v
            sx, cx = (math.sin(x), math.cos(x))
            sy, cy = (math.sin(y), math.cos(y))
            E = np.array([[1.0, 0.0, -sy], [0.0, cx, sx * cy], [0.0, -sx, cx * cy]])
            add(xyz @ E @ B / mag if mag else np.zeros(n), angle, limit + tolerance, (bone, 'compound', 1))
    return np.asarray(rows).reshape(-1, n), margins


# [INTRODUCED 2026-12-07T21:42:23+08:00] TASK third-joint
# FUNCTION: speed_margins
# PURPOSE: Read each channel in its original world, CoM-relative, or local space.
# REASON: Candidate and committed interval measurements use this same mapping.
def speed_margins(velocity, bounds):
    if velocity is None:
        return {}
    measured = rates(velocity)
    margins = {}
    for channel, limit in bounds.items():
        value = measured[channel]
        for axis, component in enumerate(value):
            for side, key in ((1, "upper"), (-1, "lower")):
                capacity = limit[key][axis]
                if capacity is not None:
                    margins[channel, axis, side] = (float(side * component), float(side * capacity))
    return margins


def final_margins(L, residuals):
    # Physical residual and ROM margins are in the original units.
    root = L["evaluated"][1].root_position
    lower, upper = L["experiment"].root_box
    _, rom = rom_rows(L)
    return {
        "physical_residual": tuple(
            (name, residuals[name], capacity, capacity - residuals[name])
            for name, capacity, _ in L["specs"]
        ),
        "rom": tuple((key, occupied, capacity, capacity - occupied) for key, occupied, capacity in rom),
        "root_box": tuple(
            (axis, side, side * value, side * bound, side * (bound - value))
            for axis, value in enumerate(root)
            for side, bound in ((1, upper[axis]), (-1, lower[axis]))
        ),
    }


# [INTRODUCED 2026-12-07T21:50:59+08:00] TASK third-joint final correction
# FUNCTION: speed_recovery_scale
# PURPOSE: Normalize signed speed excess by the same-axis frozen capacity.
# REASON: Compare only dimensionless violations; preserve unknown sides and
# explicitly zero-only capacities without inventing a physical tolerance.
def speed_recovery_scale(limit, axis):
    return max(
        (abs(limit[side][axis]) for side in ("lower", "upper") if limit[side][axis] is not None),
        default=0.0,
    )


def finite_metrics(L, candidate):
    experiment = L["experiment"]
    block_excess = np.maximum(0.0, L["residual_norms"](candidate[0]) / L["tolerances"] - 1.0)
    measured = None if L["initializing"] or L["reference_only"] else candidate[2]
    margins = speed_margins(measured, experiment.velocity_bounds)
    violations = []
    for (channel, axis, _), (occupied, capacity) in margins.items():
        excess = occupied - capacity
        if not math.isfinite(excess):
            violations.append(math.inf)
        elif excess > 0.0:
            unit = speed_recovery_scale(experiment.velocity_bounds[channel], axis)
            violations.append(excess / unit if unit else math.inf)
    # An explicitly zero-only range is strict. BOX and ROM are independently
    # checked by finite evaluation and never enter this restoration metric.
    return not np.any(block_excess) and not violations, max(
        np.max(block_excess, initial=0.0), max(violations, default=0.0),
    ), margins


def inside_box(position, box):
    lower, upper = np.asarray(box, dtype=float)
    return bool(np.all((lower <= position) & (position <= upper)))


def clip_root_seed(values, source_root, box):
    result = values.copy()
    result[:3] = np.clip(source_root + result[:3], *box) - source_root
    return result


def emd_targets(L, jacobian, baseline, *, suggestions=None):
    # Fit the attributed local residual to the one annotated axis; the source
    # sandbox also supplies the signed anomalous displacement.
    spans = {
        name: slice(a, b)
        for (name, _, _), a, b in zip(L["specs"], L["boundaries"], L["boundaries"][1:])
    }
    for attribution_index, attribution in enumerate(L["experiment"].emd_attribution):
        bone, axis, displacement, local_residuals, weight = attribution
        # [INTRODUCED 2026-12-10T17:25:39+08:00] TASK FB-F13/14-2
        # FUNCTION: emd_targets local ownership
        # PURPOSE: Reserve Root/Pelvis for the whole-body coordinator.
        if bone in ("root", "pelvis"):
            continue
        index = next(
            (j for a, j in L["variable_axes"].get(bone, ()) if "XYZ"[a] == axis), None,
        )
        if (
            index is None or not math.isfinite(weight) or weight <= 0
            or not math.isfinite(displacement) or displacement == 0
            or not local_residuals or not local_residuals.keys() <= spans.keys()
        ):
            continue
        column = jacobian[:, index] / L["scales"]
        rows = []
        residuals = []
        for name, values in local_residuals.items():
            rows.append(column[spans[name]])
            residuals.append(np.asarray(values, dtype=float))
        if any(r.shape != a.shape or not np.all(np.isfinite(r)) for r, a in zip(residuals, rows)):
            continue
        Aj, residual = np.concatenate(rows), np.concatenate(residuals)
        denominator = Aj @ Aj
        if not np.isfinite(denominator) or denominator <= 0:
            continue
        correction = -(Aj @ residual) / denominator
        if math.isfinite(correction):
            # [INTRODUCED 2026-12-10T17:14:08+08:00]
            # FUNCTION: emd_targets suggestion feedback
            # PURPOSE: Associate each emitted target with its original local attribution.
            # REASON: FB-F14-1 traces existing suggestions without changing their calculation.
            target = float(baseline[index] + correction)
            target_weight = math.sqrt(weight)
            if suggestions is not None:
                suggestions.append({
                    "attribution_index": attribution_index,
                    "bone": bone,
                    "axis": axis,
                    "attributed_displacement": displacement,
                    "local_residuals": dict(local_residuals),
                    "input_weight": weight,
                    "coordinate_index": index,
                    "baseline_coordinate": float(baseline[index]),
                    "suggested_correction": float(correction),
                    "target_coordinate": target,
                    "target_weight": target_weight,
                })
            yield index, target, target_weight


def soft_distance(L, values, candidate, emd):
    head = relative_angular_velocity(
        candidate[4]["head"].to_quaternion(), L["authored_head"], 1.0, frame="world",
    )
    return float(np.linalg.norm(np.r_[
        L["weights"] * (values - L["reference"]),
        L["inertia_scale"] * np.asarray(tuple(head)), candidate[7],
        [weight * L["weights"][j] * (values[j] - target) for j, target, weight in emd],
    ]))


# [INTRODUCED 2026-12-07T23:01:17+08:00] TASK third-joint B-4
# FUNCTION: mixed_residual
# SOURCE: Root-Pelvis FIX1 and Third-Joint FIX3.
# PURPOSE: Form the existing mixed second-order residual in the current chart.
# REASON: Rotating the world basis of Pelvis-local translation affects
# the same position rows as before, with no changes to BOX or acceptance.
def mixed_residual(L, pelvis_basis, first):
    columns = L["columns"]
    root_rotation = [columns.index(("ROOT_ROTATION", "CharacterRoot", axis)) for axis in "XYZ"]
    pelvis_translation = [columns.index(("PELVIS_TRANSLATION", "pelvis", axis)) for axis in "XYZ"]
    mixed = np.cross(
        jl(L["u"][root_rotation]) @ first[root_rotation],
        pelvis_basis @ first[pelvis_translation],
    )
    curvature = np.zeros_like(L["f"])
    for a, b, (name, _, _) in zip(L["boundaries"], L["boundaries"][1:], L["specs"]):
        if name == "com_displacement" or name.endswith(("_anchor", "_endpoint")):
            curvature[a:b] = mixed
    return curvature


# [INTRODUCED 2026-12-07T23:01:17+08:00] TASK third-joint B-4/B-6
# FUNCTION: reference_direction
# SOURCE: Root-Pelvis FIX1 and the FIX3 initializing/reference-only split.
# PURPOSE: Restore analytical stage-local first and second order proposals.
# REASON: Initialization and reference math retain their original objectives
# and share finite validation without consuming actual speed or EMD inputs.
def reference_direction(L, feasible, J, pelvis_basis, soft):
    u, f, scales, weights = (L[key] for key in ("u", "f", "scales", "weights"))
    first, second = np.zeros_like(u), np.zeros_like(u)
    rank = 0
    allow_negative = np.ones(len(u), dtype=bool)
    allow_positive = np.ones(len(u), dtype=bool)
    _, rom = rom_rows(L)
    for (bone, axis, side), occupied, capacity in rom:
        if not isinstance(axis, int):
            continue
        index = next(index for coordinate, index in L["variable_axes"][bone] if coordinate == axis)
        allowed = allow_positive if side == 1 else allow_negative
        # Historical FIX1 directional stencil, applied only to the permitted
        # single-axis interval. The full compound ROM is checked on the trial.
        allowed[index] = capacity - occupied >= 1e-4
    free = allow_negative | allow_positive
    if feasible:
        head_map, head_error, anchor_map = soft
        target = np.r_[
            weights * (L["reference"] - u), L["inertia_scale"] * head_error, L["anchored_error"],
        ]
    else:
        # Recover the radial excess above each original Euclidean ball.
        # Rows already in the domain request zero CHANGE, not zero residual.
        correction = np.zeros_like(f)
        for (a, b), epsilon in zip(zip(L["boundaries"], L["boundaries"][1:]), L["tolerances"]):
            residual = f[a:b]
            magnitude = np.linalg.norm(residual)
            if magnitude > epsilon:
                correction[a:b] = -(1.0 - epsilon / magnitude) * residual
    for _ in range(len(u)):
        if not np.any(free):
            break
        A = J[:, free] / scales[:, None] / weights[free]
        left, singular, right = np.linalg.svd(A, full_matrices=feasible)
        rank = int(np.count_nonzero(singular > singular[0] * 1e-10)) if singular.size else 0
        if feasible:
            null_basis = right[rank:].T
            if not null_basis.shape[1]:
                break
            preference = np.vstack((
                np.eye(len(u))[:, free], L["inertia_scale"] * head_map[:, free] / weights[free],
                anchor_map[:, free] / weights[free],
            ))
            first[free] = (null_basis @ np.linalg.lstsq(
                preference @ null_basis, target, rcond=1e-10,
            )[0]) / weights[free]
        else:
            inverse = (right[:rank].T / singular[:rank]) @ left[:, :rank].T
            first[free] = (inverse @ (correction / scales)) / weights[free]
        outward = (~allow_negative & (first < 0.0)) | (~allow_positive & (first > 0.0))
        if np.any(outward):
            free[outward] = False
            first[:] = 0.0
            continue
        if not feasible:
            curvature = mixed_residual(L, pelvis_basis, first)
            second[free] = (inverse @ (-curvature / scales)) / weights[free]
        break
    return first, second, rank


# [INTRODUCED 2026-12-07T21:42:23+08:00] TASK third-joint
# FUNCTION: search_direction
# PURPOSE: Jointly constrain V_r and Z in weighted SVD coordinates.
# REASON: Restore excess only, then use the original reference and attributed EMD
# terms within the independently verified hard domains.
def search_direction(L, feasible, emd, *, emd_feedback=None, vb_state=None, vb_feedback=None):
    J, pelvis_basis, soft, velocity_maps = analytic(L, soft=feasible)
    if L["initializing"] or L["reference_only"]:
        first, second, rank = reference_direction(L, feasible, J, pelvis_basis, soft)
        return first, second, rank, "reference_analytic", (), None
    weights, u, f = (L[key] for key in ("weights", "u", "f"))
    experiment = L["experiment"]
    A = J / L["scales"][:, None] / weights
    _, singular, transpose = np.linalg.svd(A, full_matrices=True)
    rank = int(np.count_nonzero(singular > singular[0] * 1e-10)) if singular.size else 0
    basis = np.column_stack((transpose[:rank].T, transpose[rank:].T))
    chart = basis / weights[:, None]
    size = len(u)
    if emd is None:
        suggestions = emd_feedback["suggestions"] if emd_feedback is not None else None
        emd = tuple(emd_targets(L, J, u, suggestions=suggestions))
    if feasible:
        head_map, head_error, anchor_map = soft
        fixed = np.r_[weights * (L["reference"] - u), L["inertia_scale"] * head_error, L["anchored_error"]]
        preference = np.vstack((basis, L["inertia_scale"] * head_map @ chart, anchor_map @ chart))
        base_preference, base_target = preference, fixed
        for j, target, weight in emd:
            preference = np.vstack((preference, weight * basis[j]))
            fixed = np.r_[fixed, weight * weights[j] * (target - u[j])]
        if not np.any(fixed):
            return np.zeros(size), None, rank, "finite_constraints_satisfied", emd, None
    else:
        preference, fixed = basis, np.zeros(size)
        base_preference, base_target = preference, fixed

    speed_rows, speed_limit, speed_units = [], [], []
    measured = None if L["initializing"] or L["reference_only"] else L["evaluated"][2]
    for (key, axis, side), (occupied, capacity) in speed_margins(measured, experiment.velocity_bounds).items():
        speed_rows.append(side * velocity_maps[key][axis])
        speed_limit.append(capacity - occupied)
        speed_units.append(speed_recovery_scale(experiment.velocity_bounds[key], axis))
    rom_map, rom = rom_rows(L)
    rom_margin = [capacity - occupied for _, occupied, capacity in rom]
    lower, upper = np.asarray(experiment.root_box, dtype=float)
    root = L["source_root"] + u[:3]
    root_map = np.eye(size)[:3]
    rows = np.vstack((np.asarray(speed_rows).reshape((-1, size)), rom_map, root_map, -root_map)) @ chart
    margin = np.r_[speed_limit, rom_margin, upper - root, root - lower]
    # [UPDATED 2026-12-07T21:50:59+08:00] TASK third-joint final correction
    # FUNCTION: search_direction
    # PURPOSE: Write a^T y <= M as n^T y <= M / ||a|| in the joint solve.
    # REASON: n^T y is signed normal consumption; tangents contribute zero.
    # Scale each row, margin and recovery unit together. A zero normal keeps
    # its constant constraint; no sequential projection removes any DOF.
    row_norms = np.linalg.norm(rows, axis=1)
    divisor = np.where(row_norms > 0.0, row_norms, 1.0)
    row_normals = rows / divisor[:, None]
    recovery_gain = np.r_[speed_units, np.zeros(len(rom_margin) + 6)] / divisor
    blocks = [(int(a), int(b)) for a, b in zip(L["boundaries"], L["boundaries"][1:])]
    epsilon = np.repeat(L["tolerances"], [b - a for a, b in blocks])

    residual_map = (J @ chart) / epsilon[:, None]
    problem = {
        "size": size, "rows": row_normals.tolist(), "margin": (margin / divisor).tolist(),
        "recovery_gain": recovery_gain.tolist(),
        "residual_map": residual_map.tolist(), "blocks": blocks,
        "preference": preference.tolist(), "target": fixed.tolist(), "recover": not feasible,
        # [INTRODUCED 2026-12-10T22:17:14+08:00] TASK third-joint H recovery integration
        # FUNCTION: search_direction local preference request
        # PURPOSE: Identify EMD rows actually present in this original request.
        # REASON: The backend refines a null-space candidate only for a real local preference.
        "has_local_recovery_preference": bool(feasible and emd),
    }

    # [UPDATED 2026-12-07T23:01:17+08:00] TASK third-joint B-5
    # FUNCTION: search_direction
    # SOURCE: FIX3 retained the first direction when the mixed re-solve failed.
    # PURPOSE: Independently check each complete response against every row.
    # REASON: A failed or incompatible second order model cannot erase the
    # first checked direction. Positive slack is recovery evidence only.
    normalized_margin = margin / divisor

    # [UPDATED 2026-12-10T17:02:26+08:00]
    # TASK: FB-F10-2
    # FUNCTION: search_direction.solve
    # PURPOSE: Independently admit each delivered direction under the same linearized problem.
    # REASON: Only the first solve's ranked alternatives may enter first-order finite trials.
    def solve(offset, *, feedback_request=None, request_id="original"):
        normalized = offset / epsilon
        # [INTRODUCED 2026-12-10T17:14:08+08:00]
        # FUNCTION: search_direction.solve EMD delivery feedback
        # PURPOSE: Record when the live joint request contains the existing EMD preference rows.
        # REASON: FB-F14-1 distinguishes a sent preference from a candidate's actual adoption.
        if feedback_request is None and emd_feedback is not None and feasible and emd:
            emd_feedback["included_in_joint_request"] = True
        request = problem if feedback_request is None else feedback_request
        result = experiment.numerical_backend({**request, "offset": normalized.tolist()})

        def admit(delivery, status):
            # [INTRODUCED 2026-12-10T17:08:33+08:00]
            # FUNCTION: search_direction.solve.admit
            # PURPOSE: Identify the scope of the existing linear admission evidence.
            # REASON: FB-F11-1 keeps linear recovery slack separate from finite feasibility.
            info = {
                "evaluation_stage": "linear_search",
                "direction": None,
                "joint_constraints_checked": False,
            }
            if delivery["direction"] is None:
                info["linear_outcome"] = "no_direction_returned"
                return None, status, info
            values = np.asarray(delivery["direction"], dtype=float)
            slack = float(delivery.get("recovery_slack", 0.0))
            if values.shape != (size,) or not np.all(np.isfinite(values)) or not math.isfinite(slack):
                info["linear_outcome"] = "invalid_direction_or_slack"
                return None, "optimizer_not_converged", info
            predicted = normalized + residual_map @ values
            checked = (
                slack >= 0.0 and (not feasible or slack == 0.0)
                and np.all(normalized_margin - row_normals @ values + recovery_gain * slack >= 0.0)
                and all(np.linalg.norm(predicted[a:b]) <= 1.0 + slack for a, b in blocks)
            )
            info.update(
                joint_constraints_checked=bool(checked),
                linear_outcome="accepted" if checked else "linear_candidate_rejected",
                recovery_slack=slack,
                direction=tuple(float(value) for value in chart @ values),
            )
            return (values, status, info) if checked else (None, "linear_candidate_rejected", info)

        try:
            backend_status = result["status"]
            coordinates, status, info = admit(result, backend_status)
            selected_id = result.get("selected_candidate_id")
            candidate_order = result.get("candidate_order", ())
            candidate_checks = {}
            for candidate_id, delivery in result.get("candidate_directions", {}).items():
                if candidate_id == selected_id:
                    candidate_checks[candidate_id] = dict(info)
                else:
                    _, _, candidate_checks[candidate_id] = admit(delivery, backend_status)
                candidate_checks[candidate_id]["ranked_for_selection"] = candidate_id in candidate_order
            info.update(
                backend_result=result,
                backend_status=backend_status,
                request_id=request_id,
                linearization="mixed_second_order" if request_id == "mixed_second" else "first_order",
                candidates=result.get("candidates"),
                selected_candidate_id=selected_id,
                candidate_checks=candidate_checks,
                alternative_directions=tuple(
                    (candidate_id, candidate_checks[candidate_id]["direction"])
                    for candidate_id in candidate_order
                    if candidate_id != selected_id
                    and candidate_id in candidate_checks
                    and candidate_checks[candidate_id]["joint_constraints_checked"]
                ),
            )
            return coordinates, status, info
        except Exception as failure:
            failure.backend_result = result
            raise

    coordinates, status, first_info = solve(f)
    direction = None if coordinates is None else chart @ coordinates
    # [UPDATED 2026-12-10T20:18:53+08:00] TASK FB-F13/14-4
    # FUNCTION: search_direction VB exchange
    # SOURCE: Existing VB exchange and Phase I secondary preference interface.
    # PURPOSE: Submit buffered EMD rows in both actual phases through the existing VB response request.
    # REASON: Preserve the original request and recover flag while allowing Phase I to consume the secondary target.
    if vb_state is not None and vb_feedback is not None:
        from src.motion.bidirectional_elastic_buffer import exchange

        source_id = first_info["selected_candidate_id"] or "preferred"
        source_direction = direction
        if source_direction is None or not np.any(source_direction):
            source_id, source_direction = next(
                ((key, values) for key, values in first_info["alternative_directions"] if np.any(values)),
                (None, None),
            )
        if source_direction is not None:
            raw_coordinates = u + np.asarray(source_direction, dtype=float)
            vb_feedback["source_candidate_id"] = source_id
            vb_feedback["source_request_id"] = first_info["request_id"]
            vb_feedback["source_linear_feedback"] = first_info
            raw_candidate = L["evaluate_candidate"](raw_coordinates)
            if raw_candidate is None:
                vb_feedback["status"] = "RAW_GEOMETRY_UNAVAILABLE"
            else:
                vb_feedback.update(exchange(L, vb_state, raw_coordinates, raw_candidate, analytic, emd_targets))
                targets = vb_feedback["buffered_emd"]
                vb_feedback["reverse_delivered"] = targets
                if not targets:
                    vb_feedback["status"] = "NO_VALID_EMD_MESSAGE"
                else:
                    message_preference, message_target = base_preference, base_target
                    for j, target, weight in targets:
                        message_preference = np.vstack((message_preference, weight * basis[j]))
                        message_target = np.r_[message_target, weight * weights[j] * (target - u[j])]
                    request = {
                        **problem, "preference": message_preference.tolist(), "target": message_target.tolist(),
                        "has_local_recovery_preference": True,
                    }
                    vb_feedback["status"] = "REVERSE_MESSAGE_DELIVERED"
                    vb_feedback["included_in_joint_request"] = True
                    for row in vb_feedback["joints"].values():
                        adoption = row.get("adoption_evidence")
                        if adoption is not None:
                            adoption["included_in_joint_request"] = bool(adoption["emd_axes"])
                    _, response_status, response_info = solve(f, feedback_request=request, request_id="vb_response")
                    response_info["status"] = response_status
                    vb_feedback["response_linear_feedback"] = response_info
    if coordinates is None:
        return None, None, rank, status, emd, {"first": first_info, "second": None}
    second_info = None
    if not feasible:
        curvature = mixed_residual(L, pelvis_basis, direction)
        if np.any(curvature):
            try:
                _, second_status, second_info = solve(f + curvature, request_id="mixed_second")
            except (ArithmeticError, OSError, RuntimeError, ValueError) as error:
                second_status = "optional_second_solve_failed"
                second_info = {
                    "direction": None,
                    "joint_constraints_checked": False,
                    "backend_error": f"{type(error).__name__}: {error}",
                    "linear_outcome": "solve_exception",
                }
                if hasattr(error, "backend_result"):
                    second_info["backend_result"] = error.backend_result
            second_info["status"] = second_status
            # This solve uses curvature frozen at the first direction. Using
            # the changed direction as a second coefficient is the open C-2
            # combination, so only the checked first enters dynamic trials.
            second_info["used"] = False

    # Each constraint has a signed normal in weighted SVD coordinates.
    # These projections describe consumption; the solve above handles
    # simultaneous saturation without sequentially modifying the candidate.
    normalized_residual = f / epsilon
    physical_normals = []
    for a, b in blocks:
        start = normalized_residual[a:b]
        magnitude = np.linalg.norm(start)
        physical_normals.append(
            start @ residual_map[a:b] / magnitude if magnitude else np.zeros(size)
        )
    normals_by_constraint = np.vstack((row_normals, np.asarray(physical_normals).reshape((-1, size))))
    lengths = np.linalg.norm(normals_by_constraint, axis=1, keepdims=True)
    unit = np.divide(
        normals_by_constraint, lengths, out=np.zeros_like(normals_by_constraint), where=lengths != 0,
    )
    normal_motion = unit @ coordinates
    parallel = normal_motion[:, None] * unit
    perpendicular = coordinates - parallel
    directional = {
        "consuming_rows": int(np.count_nonzero(normal_motion > 0.0)),
        "releasing_rows": int(np.count_nonzero(normal_motion < 0.0)),
        "tangent_rows": int(np.count_nonzero(normal_motion == 0.0)),
        "max_tangent_normal_component": float(np.max(np.abs(np.sum(unit * perpendicular, axis=1)), initial=0.0)),
    }
    directional.update(first=first_info, second=second_info)
    return direction, None, rank, status, emd, directional
