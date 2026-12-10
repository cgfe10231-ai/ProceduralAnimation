"""Opt-in VB finite rotation and immutable buffer state for joint coordination."""

from __future__ import annotations

from dataclasses import dataclass, replace
import math

import numpy as np


# [INTRODUCED 2026-12-10T17:23:52+08:00] TASK FB-F13/14-2
# SOURCE: Run-Third-Joint-VB-CF-REC.ps1, embedded run_crossframe.py.
# PURPOSE: Preserve the reference time scale of the frozen elastic model.
DT_REF = 1 / 24


# [INTRODUCED 2026-12-10T17:23:52+08:00] TASK FB-F13/14-2
# TYPE: VBState
# PURPOSE: Keep per-bone calibration and occupation together as an immutable frame payload.
# REASON: Candidate rejection and frame rollback must preserve the predecessor object.
@dataclass(frozen=True)
class VBState:
    epsilon: float
    reference_capacity: tuple[tuple[str, float], ...]
    occupation: tuple[tuple[str, float], ...] = ()


# [INTRODUCED 2026-12-10T17:23:52+08:00] TASK FB-F13/14-2
# FUNCTION: vb_step
# PURPOSE: Calculate the frozen elastic transition for one independent local reservoir.
# SOURCE: run_crossframe.py vb_step.
def vb_step(z, demand, reference_capacity, epsilon, dt):
    capacity = epsilon * reference_capacity
    rho = math.exp(-epsilon * dt / DT_REF)
    unloaded = rho * z
    absorption = min(demand, max(0.0, capacity - unloaded))
    return capacity, rho, unloaded, absorption, unloaded + absorption


# [INTRODUCED 2026-12-10T17:23:52+08:00] TASK FB-F13/14-2
# FUNCTION: vb_begin
# PURPOSE: Read committed occupation and attach the caller's research calibration.
# REASON: Frame-local requests may change without resetting previously committed occupation.
def vb_begin(previous, reference_capacity, epsilon):
    if reference_capacity is None or epsilon <= 0.0:
        return previous
    calibration = tuple(
        (bone, value) for bone, value in reference_capacity.items()
        if bone not in ("root", "pelvis")
    )
    return VBState(epsilon, calibration, () if previous is None else previous.occupation)


# [INTRODUCED 2026-12-10T17:23:52+08:00] TASK FB-F13/14-2
# FUNCTION: vb_finish
# PURPOSE: Prepare the elastic transition for the existing logical-frame publication.
# REASON: Only independently established demand may load the reservoir. This chain
# currently supplies no such evidence, so it prepares only the physical rebound.
def vb_finish(frame_state, dt, *, confirmed_demand=None):
    capacities = dict(frame_state.reference_capacity)
    previous = dict(frame_state.occupation)
    confirmed = {} if confirmed_demand is None else confirmed_demand
    occupation = dict(previous)
    for bone in sorted((previous.keys() | confirmed.keys()) & capacities.keys()):
        occupation[bone] = vb_step(
            previous.get(bone, 0.0), confirmed.get(bone, 0.0),
            capacities[bone], frame_state.epsilon, dt,
        )[-1]
    return replace(frame_state, occupation=tuple(sorted(occupation.items())))


# [INTRODUCED 2026-12-10T17:23:52+08:00] TASK FB-F13/14-2
# FUNCTION: xyz_matrix
# PURPOSE: Decode the native XYZ chart into the original double-precision SO(3) path.
# SOURCE: run_crossframe.py xyz_matrix.
def xyz_matrix(e):
    x, y, z = map(float, e)
    cx, sx = math.cos(x), math.sin(x)
    cy, sy = math.cos(y), math.sin(y)
    cz, sz = math.cos(z), math.sin(z)
    return np.array([
        [cz*cy, cz*sy*sx-sz*cx, cz*sy*cx+sz*sx],
        [sz*cy, sz*sy*sx+cz*cx, sz*sy*cx-cz*sx],
        [-sy, cy*sx, cy*cx],
    ])


# [INTRODUCED 2026-12-10T17:23:52+08:00] TASK FB-F13/14-2
# FUNCTION: so3_exp
# PURPOSE: Evaluate the frozen finite geodesic without Euler-component clipping.
# SOURCE: run_crossframe.py so3_exp and hat.
def so3_exp(v):
    v = np.asarray(v, float)
    a = float(np.linalg.norm(v))
    x, y, z = v
    K = np.array([[0., -z, y], [z, 0., -x], [-y, x, 0.]])
    return np.eye(3) + np.sinc(a/np.pi)*K + 0.5*np.sinc(a/(2*np.pi))**2*(K@K)


# [INTRODUCED 2026-12-10T17:23:52+08:00] TASK FB-F13/14-2
# FUNCTION: so3_log
# PURPOSE: Measure local rotations with the original small-angle and near-pi handling.
# SOURCE: run_crossframe.py so3_log.
def so3_log(R):
    skew = np.array([R[2, 1]-R[1, 2], R[0, 2]-R[2, 0], R[1, 0]-R[0, 1]]) * .5
    sn = float(np.linalg.norm(skew))
    cs = float(np.clip((np.trace(R)-1)*.5, -1., 1.))
    a = math.atan2(sn, cs)
    if cs < 0 and sn < 1e-7:
        _, V = np.linalg.eigh((R+R.T)*.5)
        axis = V[:, -1]
        if sn and axis @ skew < 0:
            axis = -axis
        return a * axis
    return (a/sn)*skew if sn else np.zeros(3)


# [INTRODUCED 2026-12-10T17:23:52+08:00] TASK FB-F13/14-2
# FUNCTION: xyz_encode
# PURPOSE: Encode the finite rotation in the closest unambiguous native chart.
# SOURCE: run_crossframe.py xyz_encode and wrap_near.
def xyz_encode(R, reference):
    cy = math.hypot(float(R[0, 0]), float(R[1, 0]))
    if cy < 1e-10:
        return None
    a = np.array([math.atan2(R[2, 1], R[2, 2]), math.atan2(-R[2, 0], cy), math.atan2(R[1, 0], R[0, 0])])
    b = np.array([a[0]+np.pi, np.pi-a[1], a[2]+np.pi])
    choices = [reference + (np.asarray(e, float)-reference+np.pi) % (2*np.pi)-np.pi for e in (a, b)]
    return min(choices, key=lambda e: np.linalg.norm(e-reference))


# [INTRODUCED 2026-12-10T17:23:52+08:00] TASK FB-F13/14-2
# FUNCTION: exchange
# PURPOSE: Obtain fresh EMD observations on the original finite path and return buffered EMD targets.
# SOURCE: run_crossframe.py exchange local attribution, native path and finite observations.
# REASON: The coordinator supplies one already-generated proposal. Geometry probes do not choose a search pose.
def exchange(L, frame_state, raw_coordinates, raw_candidate, analytic, emd_targets):
    base = L["u"]
    evaluate = L["evaluate_candidate"]
    spans = {
        name: slice(a, b)
        for (name, _, _), a, b in zip(L["specs"], L["boundaries"], L["boundaries"][1:])
    }
    tolerances = {name: float(tolerance) for name, tolerance, _ in L["specs"]}
    owners = {bone: limb for limb, bones in L["chains"].items() for bone in bones}
    eligible = {}
    for bone, axes in L["variable_axes"].items():
        if bone in ("root", "pelvis"):
            continue
        names = [name for name in spans if bone in owners and name.startswith(owners[bone] + "_")]
        names = names or list(spans)
        if names:
            for axis, index in axes:
                eligible[index] = (bone, axis, names)

    # [INTRODUCED 2026-12-10T17:23:52+08:00] TASK FB-F13/14-2
    # FUNCTION: exchange.emd_for
    # PURPOSE: Reuse the frozen per-coordinate finite counterfactual and existing EMD producer.
    def emd_for(coords, candidate, only_bone=None, *, suggestions=None):
        if candidate is None:
            return ()
        attr = []
        for index, (bone, axis, names) in eligible.items():
            if only_bone is not None and only_bone != bone:
                continue
            displacement = float(coords[index] - base[index])
            if displacement == 0.0:
                continue
            counter = coords.copy()
            counter[index] = base[index]
            other = evaluate(counter)
            if other is None:
                continue
            difference = (np.asarray(candidate[0], float) - np.asarray(other[0], float)) / L["scales"]
            residuals = {name: tuple(difference[spans[name]]) for name in names}
            if any(np.any(values) for values in residuals.values()):
                attr.append((bone, "XYZ"[axis], displacement, residuals, 1.0))
        state = {
            **L, "u": coords, "evaluated": candidate, "f": candidate[0], "anchored_error": candidate[7],
            "experiment": replace(L["experiment"], emd_attribution=tuple(attr)),
        }
        jacobian = analytic(state, soft=False)[0]
        return tuple(emd_targets(state, jacobian, coords, suggestions=suggestions))

    # [INTRODUCED 2026-12-10T17:23:52+08:00] TASK FB-F13/14-2
    # FUNCTION: exchange.local_error
    # PURPOSE: Preserve the original attributed finite residual observation.
    def local_error(candidate, counter, names):
        if candidate is None or counter is None:
            return None
        difference = np.asarray(candidate[0], float) - np.asarray(counter[0], float)
        return max((float(np.linalg.norm(difference[spans[name]]))/tolerances[name] for name in names), default=0.)

    capacities = dict(frame_state.reference_capacity)
    previous = dict(frame_state.occupation)
    buffered = raw_coordinates.copy()
    rows = {}
    for bone, axes in L["variable_axes"].items():
        if bone in ("root", "pelvis"):
            continue
        reference_capacity = capacities.get(bone)
        row = rows[bone] = {
            "Tref": reference_capacity,
            "calibration_status": "CAPACITY_UNCALIBRATED" if reference_capacity is None else "RESEARCH_CALIBRATION",
        }
        names = next((eligible[index][2] for _, index in axes if index in eligible), None)
        if names is None:
            row["status"] = "NO_LOCAL_RESIDUAL_ATTRIBUTION"
            continue
        e0 = np.asarray(L["evaluated"][5][bone], float)
        e1 = np.asarray(raw_candidate[5][bone], float)
        r0, r1 = xyz_matrix(e0), xyz_matrix(e1)
        phi = so3_log(r0.T @ r1)
        length = float(np.linalg.norm(phi))
        row.update(input_log=tuple(phi), input=length, T=None)
        if length == 0.:
            row["status"] = "ZERO_ROTATION"
            continue
        direction = phi/length
        native_axes = dict(axes)
        restricted = len(native_axes) < 3
        row.update(path_type="native_dof_finite_rotation_path" if restricted else "SO3_geodesic",
                   attributed_rows=tuple(names))

        # [INTRODUCED 2026-12-10T17:23:52+08:00] TASK FB-F13/14-2
        # FUNCTION: exchange.path_at
        # PURPOSE: Preserve the raw context and reach a sampled radius in the original rotation manifold.
        def path_at(template, radius):
            if not restricted:
                rotation = r0 @ so3_exp(direction*radius)
                e = xyz_encode(rotation, e1)
                if e is None or np.linalg.norm(so3_log(xyz_matrix(e).T@rotation)) > 1e-9:
                    return None
            elif radius == length:
                return template.copy()
            elif radius == 0.:
                e = e0.copy()
            else:
                # This finds a bracketed crossing in the SO(3) norm on the legal native path.
                lo, hi = 0., 1.
                for _ in range(40):
                    mid = (lo+hi)*.5
                    e = e0 + mid*(e1-e0)
                    size = float(np.linalg.norm(so3_log(r0.T@xyz_matrix(e))))
                    if size < radius:
                        lo = mid
                    else:
                        hi = mid
                e = e0 + ((lo+hi)*.5)*(e1-e0)
                size = float(np.linalg.norm(so3_log(r0.T@xyz_matrix(e))))
                if abs(size-radius) > 1e-9:
                    return None
            if any(abs(e[i]-e1[i]) > 1e-9 for i in range(3) if i not in native_axes):
                return None
            result = template.copy()
            for i, index in native_axes.items():
                result[index] += float(e[i]-e1[i])
            return result

        counter_coordinates = path_at(raw_coordinates, 0.)
        counter = evaluate(counter_coordinates) if counter_coordinates is not None else None
        if counter is None:
            row["status"] = "NO_FINITE_LOCAL_COUNTERFACTUAL"
            continue
        samples = {}

        # [INTRODUCED 2026-12-10T17:23:52+08:00] TASK FB-F13/14-2
        # FUNCTION: exchange.observe
        # PURPOSE: Reuse the original finite EMD probe and classify its sampled local residual.
        def observe(radius):
            if radius not in samples:
                coords = raw_coordinates if radius == length else path_at(raw_coordinates, radius)
                candidate = raw_candidate if radius == length else evaluate(coords) if coords is not None else None
                before = local_error(candidate, counter, names)
                targets = emd_for(coords, candidate, bone)
                corrected = coords.copy() if targets else None
                for index, target, _ in targets:
                    corrected[index] = target
                after = local_error(evaluate(corrected) if targets else candidate, counter, names)
                valid = after is not None and after <= 1.
                samples[radius] = {
                    "radius": radius, "before": before, "after": after, "emd_targets": targets, "ok": valid,
                    "status": "LOCAL_RECOVERABLE" if valid else
                    "LOCAL_UNRECOVERED" if before is not None else "GEOMETRY_UNAVAILABLE",
                }
            return samples[radius]

        raw = observe(length)
        row["samples"] = samples
        if raw["ok"]:
            row.update(status="EMD_ALREADY_RECOVERABLE", T_lower=length)
            continue
        if raw["status"] == "GEOMETRY_UNAVAILABLE":
            row["status"] = "RAW_GEOMETRY_UNAVAILABLE"
            continue
        upper, probe, lower = length, length*.5, None
        for _ in range(4):
            sample = observe(probe)
            if sample["ok"]:
                lower = probe
                break
            if sample["status"] == "LOCAL_UNRECOVERED":
                upper = min(upper, probe)
            probe *= .5
        if lower is None:
            row["status"] = "NO_POSITIVE_RECOVERABLE_SAMPLE"
            continue
        for _ in range(3):
            midpoint = (lower+upper)*.5
            sample = observe(midpoint)
            if sample["ok"]:
                lower = midpoint
            elif sample["status"] == "LOCAL_UNRECOVERED":
                upper = midpoint
            else:
                break
        boundary = max(sample["radius"] for sample in samples.values() if sample["ok"])
        demand = max(0., length-boundary)
        row.update(T=boundary, T_failure_sample=upper, demand=demand)
        if reference_capacity is None:
            row["status"] = "CAPACITY_UNCALIBRATED"
            continue
        z = previous.get(bone, 0.)
        capacity, rho, unloaded, absorption, next_z = vb_step(
            z, demand, reference_capacity, frame_state.epsilon, L["dt"],
        )
        output_length = length-absorption
        output = observe(output_length)
        coords = path_at(buffered, output_length) if absorption > 0. else buffered
        if coords is None:
            row["status"] = "CHART_ENCODING_UNAVAILABLE"
            continue
        buffered = coords
        row.update(
            status="FINITE_RAY_SAMPLED_NOT_CERTIFIED_MAXIMUM", capacity=capacity, rho=rho,
            previous_occupation=z, released=z-unloaded, proposed_absorption=absorption,
            proposed_occupation=next_z, remaining=capacity-next_z, unhandled=demand-absorption,
            output=output_length, local_recoverable_after=output["ok"],
        )

    changed = np.any(buffered != raw_coordinates)
    candidate = evaluate(buffered) if changed else raw_candidate
    suggestions = []
    targets = emd_for(buffered, candidate, suggestions=suggestions)
    raw_targets = emd_for(raw_coordinates, raw_candidate) if changed else targets
    if candidate is not None:
        for bone, row in rows.items():
            if row.get("proposed_absorption", 0.) <= 0.:
                continue
            indices = {index for _, index in L["variable_axes"][bone]}
            names = row["attributed_rows"]
            zero, corrected = buffered.copy(), buffered.copy()
            for index in indices:
                zero[index] = base[index]
            local_targets = [target for target in targets if target[0] in indices]
            for index, target, _ in local_targets:
                corrected[index] = target
            counter = evaluate(zero)
            before = local_error(candidate, counter, names)
            after = local_error(evaluate(corrected) if local_targets else candidate, counter, names)
            row.update(final_context_before=before, final_context_after=after,
                       final_context_recoverable=after is not None and after <= 1.)

    # [INTRODUCED 2026-12-10T17:35:36+08:00] TASK FB-F13/14-3
    # FUNCTION: exchange capacity proposal provenance
    # PURPOSE: Associate each locally proposed absorption with its frame, iteration and EMD axes.
    # REASON: run_crossframe.py vb_accept/vb_finish did not establish actual per-bone adoption.
    for bone, row in rows.items():
        if "samples" in row:
            row["samples"] = tuple(row["samples"].values())
        if row.get("proposed_absorption", 0.) > 0.:
            row["adoption_evidence"] = {
                "suggestion_id": (L["planned"].frame, L["iteration"], bone),
                "proposed_absorption": row["proposed_absorption"],
                "emd_axes": tuple(item["axis"] for item in suggestions if item["bone"] == bone),
                "included_in_joint_request": False,
                "status": "NOT_ADOPTED",
                "confirmed_demand": None,
            }
    return {
        "joints": rows, "raw_emd": raw_targets, "buffered_emd": targets, "suggestions": tuple(suggestions),
        "buffered_geometry_valid": candidate is not None,
        "reverse_absorption": "UNCALIBRATED_NO_ABSORPTION",
    }
