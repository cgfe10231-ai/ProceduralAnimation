"""Offline numerical backend for the opt-in whole-body constraint solve."""

from __future__ import annotations

import json
import math
import sys

import numpy as np


# [INTRODUCED 2026-12-07T21:42:23+08:00] TASK third-joint
# FUNCTION: solve_linearized
# PURPOSE: Screen the joint linearization by LP, then enforce each original
# Euclidean residual region in the same complete weighted coordinate space.
# REASON: Separate proven outer-envelope infeasibility from numerical failure.
def solve_linearized(problem):
    """Solve one serialized linearization; consume no scene or frame state."""
    from scipy.optimize import LinearConstraint, linprog, minimize

    rows = np.asarray(problem["rows"], dtype=float).reshape((-1, problem["size"]))
    margin = np.asarray(problem["margin"], dtype=float)
    # [UPDATED 2026-12-07T21:50:59+08:00] TASK third-joint final correction
    # FUNCTION: solve_linearized
    # PURPOSE: Apply one dimensionless Phase I excess to each independently
    # normalized bound using its own unit. BOX and ROM have zero gain.
    # REASON: A common search metric must never compare unlike physical units.
    recovery_gain = np.asarray(problem["recovery_gain"], dtype=float)
    offset = np.asarray(problem["offset"], dtype=float)
    residual_map = np.asarray(problem["residual_map"], dtype=float).reshape((-1, problem["size"]))
    blocks = [slice(a, b) for a, b in problem["blocks"]]
    preference = np.asarray(problem["preference"], dtype=float).reshape((-1, problem["size"]))
    target = np.asarray(problem["target"], dtype=float)
    size = problem["size"]
    bounds = [(None, None)] * size
    # [UPDATED 2026-12-07T22:59:54+08:00] TASK third-joint B-1/B-2
    # FUNCTION: solve_linearized
    # SOURCE: Third-Joint preflight numerical settings and F2 NumericFix.
    # PURPOSE: Normalize LP rows and search with an optional residual-only inset.
    # REASON: Improve optimizer conditioning independently of physical acceptance.
    lp_options = {"primal_feasibility_tolerance": 1e-9, "dual_feasibility_tolerance": 1e-9}
    nonlinear_options = {"ftol": 1e-11, "maxiter": 120}
    outer_rows = np.vstack((rows, residual_map, -residual_map))
    outer_margin = np.r_[margin, 1.0 - offset, 1.0 + offset]
    lengths = np.hypot.reduce(outer_rows, axis=1, initial=0.0)
    divisor = np.where(lengths > 0.0, lengths, 1.0)
    outer_rows = outer_rows / divisor[:, None]
    outer_margin = outer_margin / divisor
    lp = linprog(
        np.zeros(size), A_ub=outer_rows, b_ub=outer_margin,
        bounds=bounds, method="highs", options=lp_options,
    )

    def values(x):
        residual = offset + residual_map @ x
        return np.r_[margin - rows @ x, [1.0 - np.linalg.norm(residual[block]) for block in blocks]]

    def derivative(x):
        residual = offset + residual_map @ x
        result = []
        for block in blocks:
            r = residual[block]
            norm = np.linalg.norm(r)
            result.append(-(r @ residual_map[block]) / norm if norm else np.zeros(size))
        return np.vstack((-rows, np.asarray(result).reshape((-1, size))))

    elastic_gain = np.r_[recovery_gain, np.ones(len(blocks))]

    def checked(x, slack=0.0):
        # An optimizer's status flag never grants permission to use its result.
        return bool(
            np.all(np.isfinite(x)) and math.isfinite(slack)
            and np.all(values(x) + slack * elastic_gain >= 0.0)
        )
    # [UPDATED 2026-12-07T22:59:54+08:00] TASK third-joint B-3
    # FUNCTION: solve_linearized
    # SOURCE: F2 NumericFix checked seeds and original reference objective.
    # PURPOSE: Rank only checked candidates by the existing motion objective.
    # REASON: A zero-objective LP vertex supplies no motion preference.
    def objective(x):
        residual = preference @ x - target
        return float(0.5 * (residual @ residual))

    def candidate(x, converged):
        legal = checked(x)
        loss = objective(x) if np.all(np.isfinite(x)) else math.inf
        return {"legal": legal, "converged": converged, "objective": loss if math.isfinite(loss) else None}

    # [INTRODUCED 2026-12-10T17:01:18+08:00]
    # TASK: FB-F10-2
    # FUNCTION: solve_linearized candidate delivery
    # PURPOSE: Serialize existing candidate coordinates and their original evaluations.
    # REASON: The candidates diagnostic mapping has no coordinates and must stay compatible.
    candidate_directions = {}
    candidate_ids_by_record = {}
    def record_direction(candidate_id, x, evaluation, slack=0.0):
        candidate_directions[candidate_id] = {
            "direction": [float(v) if math.isfinite(v) else str(float(v)) for v in x],
            "evaluation": evaluation,
            "recovery_slack": float(slack) if math.isfinite(slack) else str(float(slack)),
        }
        candidate_ids_by_record[id(evaluation)] = candidate_id

    # [UPDATED 2026-12-10T23:01:30+08:00] TASK third-joint H numerical consistency
    # FUNCTION: solve_linearized.refine_local_preference
    # SOURCE: CF-REC H refine.
    # PURPOSE: Compare each linear row's excess using the historical subtraction order.
    # REASON: Residual blocks continue through the original strict check at the given slack.
    def refine_local_preference(x, slack):
        if not problem.get("has_local_recovery_preference", False):
            return None
        from scipy.linalg import null_space

        try:
            null_basis = null_space(residual_map, rcond=1e-12)
            if not null_basis.shape[1]:
                return None
            reduced_rows = rows @ null_basis
            limit = np.maximum(margin - rows @ x, 0.0)
            row_norm = np.linalg.norm(reduced_rows, axis=1)
            scale = np.where(row_norm > 1e-12, row_norm, 1.0)
            limit -= np.where(row_norm > 1e-12, 1e-9, 0.0)
            projection = preference @ null_basis
            error = preference @ x - target
            refined = minimize(
                lambda z: 0.5 * np.linalg.norm(projection @ z + error) ** 2,
                np.zeros(null_basis.shape[1]),
                jac=lambda z: projection.T @ (projection @ z + error),
                constraints=[LinearConstraint(reduced_rows / scale[:, None], -np.inf, limit / scale)],
                method="SLSQP", options={"ftol": 1e-12, "maxiter": 300},
            )
            direction = x + null_basis @ refined.x
            if (refined.success and checked(direction, slack)
                    and np.all(np.maximum(0.0, rows @ direction - margin) <= np.maximum(0.0, rows @ x - margin))
                    and objective(direction) < objective(x) and np.any(direction != x)):
                return direction
        except (ArithmeticError, ValueError, RuntimeError, np.linalg.LinAlgError):
            pass
        return None

    zero = np.zeros(size)
    zero_record = candidate(zero, None)
    diagnostics = {"zero": zero_record}
    record_direction("zero", zero, zero_record)
    if zero_record["legal"] and zero_record["objective"] == 0.0:
        return {
            "status": "linearized_feasible", "direction": zero.tolist(), "candidates": diagnostics,
            "candidate_directions": candidate_directions, "candidate_order": ["zero"], "selected_candidate_id": "zero",
        }
    goal = np.linalg.lstsq(preference, target, rcond=1e-10)[0]
    goal_record = candidate(goal, None)
    diagnostics["objective_seed"] = goal_record
    record_direction("objective_seed", goal, goal_record)
    proposals = [(x, info) for x, info in ((zero, zero_record), (goal, goal_record))
                 if info["legal"] and info["objective"] is not None]
    # [UPDATED 2026-12-07T23:30:56+08:00] TASK third-joint B-3
    # FUNCTION: solve_linearized
    # SOURCE: F2 NumericFix checked LP initialization.
    # PURPOSE: Include a fully feasible LP seed in the motion objective ranking.
    # REASON: The LP outer envelope alone does not enforce the residual balls.
    if lp.success:
        lp_record = candidate(lp.x, None)
        diagnostics["lp_seed"] = lp_record
        record_direction("lp_seed", lp.x, lp_record)
        if lp_record["legal"] and lp_record["objective"] is not None:
            proposals.append((lp.x, lp_record))
    if lp.success or proposals:
        seed = min(proposals, key=lambda item: item[1]["objective"])[0] if proposals else (
            goal if goal_record["objective"] is not None else zero
        )
        # Preserve numerical insets from preflight and NumericFix in normalized
        # residual units only. Keep signed speed, ROM, BOX and equality rows
        # unchanged both here and in the final check. Always retain raw-domain search.
        for eta in (1e-8, 1e-6, 0.0):
            inset = np.r_[np.zeros(len(rows)), np.full(len(blocks), eta)]
            exact = minimize(
                objective, seed,
                jac=lambda x: preference.T @ (preference @ x - target),
                constraints=[{"type": "ineq", "fun": lambda x: values(x) - inset, "jac": derivative}],
                method="SLSQP", options=nonlinear_options,
            )
            info = candidate(exact.x, bool(exact.success))
            candidate_id = f"optimize_eta_{eta:g}"
            diagnostics[candidate_id] = info
            record_direction(candidate_id, exact.x, info)
            if info["legal"] and info["objective"] is not None:
                if info["objective"] < objective(seed) or not checked(seed):
                    seed = exact.x
                proposals.append((exact.x, info))
                if exact.success and (eta == 0.0 or info["objective"] < objective(zero)):
                    break
        if proposals:
            ranked = sorted(proposals, key=lambda item: (item[1]["objective"], item[1]["converged"] is not True))
            x, info = ranked[0]
            refined = refine_local_preference(x, 0.0)
            if refined is not None:
                x, info = refined, candidate(refined, True)
                diagnostics["local_preference_nullspace"] = info
                record_direction("local_preference_nullspace", x, info)
                ranked.insert(0, (x, info))
            return {
                # Previous status treated a seed (converged=None) as converged.
                # "status": "optimizer_not_converged" if info["converged"] is False else "linearized_feasible",
                "status": "linearized_feasible" if info["converged"] is True else "optimizer_not_converged",
                "direction": x.tolist(), "candidates": diagnostics,
                "candidate_directions": candidate_directions,
                "candidate_order": [candidate_ids_by_record[id(record)] for _, record in ranked],
                "selected_candidate_id": candidate_ids_by_record[id(info)],
            }
    status = "linearized_infeasible" if lp.status == 2 else "optimizer_not_converged"
    if not problem["recover"]:
        return {"status": status, "direction": None, "candidates": diagnostics, "candidate_directions": candidate_directions}

    elastic = elastic_gain > 0.0

    # [INTRODUCED 2026-12-10T22:17:14+08:00] TASK third-joint H recovery integration
    # FUNCTION: solve_linearized.recovery_caps
    # PURPOSE: Measure each row or residual ball's own required normalized slack.
    # REASON: Optimizer slack can differ from the slack required by its returned coordinates.
    def recovery_caps(x):
        caps = np.zeros(len(elastic_gain))
        caps[elastic] = np.maximum(0.0, -values(x)[elastic] / elastic_gain[elastic])
        return caps

    # [INTRODUCED 2026-12-10T22:17:14+08:00] TASK third-joint H recovery integration
    # FUNCTION: solve_linearized.record_recovery
    # PURPOSE: Deliver measured slack and preserve the original strict candidate check.
    # REASON: Zero-gain rows must still pass independently of any recoverable excess.
    def record_recovery(candidate_id, x, converged):
        required = float(np.max(recovery_caps(x), initial=0.0))
        info = candidate(x, converged)
        info["recovery_feasible"] = checked(x, required)
        diagnostics[candidate_id] = info
        record_direction(candidate_id, x, info, required)
        return candidate_id, x, required

    recovery_proposals = []
    # [INTRODUCED 2026-12-10T23:01:30+08:00] TASK third-joint H numerical consistency
    # FUNCTION: solve_linearized Phase I constraint search
    # SOURCE: CF-REC H row scales and reduced-space search inset.
    # PURPOSE: Condition Phase I and inset its zero-gain linear search rows.
    # REASON: Candidate admission and recovery slack use the original unscaled constraints.
    linear_scale = np.linalg.norm(rows, axis=1)
    phase_scale = np.r_[linear_scale, [np.linalg.norm(residual_map[block], ord=2) for block in blocks]]
    phase_scale = np.where(phase_scale > 0.0, phase_scale, 1.0)
    hard_search_inset = np.r_[np.where(recovery_gain == 0.0, 1e-9 * linear_scale, 0.0), np.zeros(len(blocks))]

    # Phase I permits a common maximum normalized violation only for search.
    # Each row/block remains independent. BOX and ROM have zero gain.
    relax = np.r_[recovery_gain, np.ones(2 * len(offset))] / divisor
    slack_row = np.r_[np.zeros(size), 1.0]
    relaxed_lp = linprog(
        slack_row, A_ub=np.column_stack((outer_rows, -relax.astype(float))),
        b_ub=outer_margin, bounds=[*bounds, (0.0, None)], method="highs", options=lp_options,
    )
    if relaxed_lp.success:
        x0 = relaxed_lp.x
        x0[-1] = max(x0[-1], float(np.max(recovery_caps(x0[:-1]), initial=0.0)))
        recovered = minimize(
            lambda z: z[-1], x0, jac=lambda z: slack_row,
            constraints=[{
                "type": "ineq",
                "fun": lambda z: (values(z[:-1]) + elastic_gain * z[-1] - hard_search_inset) / phase_scale,
                "jac": lambda z: np.column_stack((derivative(z[:-1]), elastic_gain)) / phase_scale[:, None],
            }],
            bounds=[*bounds, (0.0, None)], method="SLSQP", options=nonlinear_options,
        )
        for key, z, converged in (
            ("recovery_seed", x0, None), ("recovery_min_slack", recovered.x, bool(recovered.success)),
        ):
            proposal = record_recovery(key, z[:-1], converged)
            if diagnostics[key]["recovery_feasible"]:
                recovery_proposals.append(proposal)
    recovery_proposals.sort(key=lambda proposal: proposal[2])
    phase_one_converged = False
    if recovery_proposals:
        key, direction, slack = recovery_proposals[0]
        phase_one_converged = key == "recovery_min_slack" and diagnostics[key]["converged"]
        # [UPDATED 2026-12-10T22:17:14+08:00] TASK third-joint C-1 and H recovery integration
        # FUNCTION: solve_linearized Phase I secondary preference
        # SOURCE: FIX2 and FIX3 target-preserving projection and minimum-norm preference.
        # PURPOSE: Optimize the existing motion objective at the independently checked slack.
        # REASON: Motion preference may not increase the established recovery slack.
        recovery_target = minimize(
            objective, direction,
            jac=lambda x: preference.T @ (preference @ x - target),
            constraints=[{
                "type": "ineq",
                "fun": lambda x: values(x) + elastic_gain * slack,
                "jac": derivative,
            }],
            bounds=bounds, method="SLSQP", options=nonlinear_options,
        )
        target_proposal = record_recovery("recovery_target", recovery_target.x, bool(recovery_target.success))
        target_record = diagnostics["recovery_target"]
        target_record["used"] = (
            bool(recovery_target.success) and target_record["recovery_feasible"]
            and target_proposal[2] <= slack and checked(recovery_target.x, slack)
            and target_record["objective"] is not None
            and target_record["objective"] <= objective(direction)
        )
        if target_record["used"]:
            recovery_proposals.insert(0, target_proposal)

    # [INTRODUCED 2026-12-10T22:17:14+08:00] TASK third-joint H recovery integration
    # FUNCTION: solve_linearized independent recovery
    # SOURCE: CF-REC BACKEND_EXTENSION H independent_excess and cf_rec_scaled_recovery.
    # PURPOSE: Reduce normalized excess under independent ceilings in the same search domain.
    # REASON: Positive slack remains search evidence and cannot transfer capacity between rows.
    baseline = recovery_proposals[0] if recovery_proposals else None
    seed = baseline[1] if baseline is not None else zero
    has_base_direction = baseline is not None and np.any(seed)
    seed_caps = recovery_caps(seed)
    source_caps = recovery_caps(zero)
    source_slack = float(np.max(source_caps, initial=0.0))
    h_proposals = []
    if (np.any(seed_caps) and np.all(np.isfinite(seed_caps)) and math.isfinite(source_slack)
            and checked(seed, float(np.max(seed_caps)))):
        excess_scale = max(1.0, float(np.max(seed_caps)))

        # [INTRODUCED 2026-12-10T22:18:03+08:00] TASK third-joint H recovery integration
        # FUNCTION: solve_linearized.excess_loss
        # PURPOSE: Evaluate the frozen normalized H excess objective.
        # REASON: Keep the capacity scale fixed across H candidate comparisons.
        def excess_loss(x):
            excess = recovery_caps(x)[elastic] / excess_scale
            return 0.5 * float(excess @ excess)

        # [INTRODUCED 2026-12-10T22:18:03+08:00] TASK third-joint H recovery integration
        # FUNCTION: solve_linearized.excess_gradient
        # PURPOSE: Differentiate the H objective using the existing residual Jacobian.
        # REASON: Reuse the unchanged constraint derivatives.
        def excess_gradient(x):
            excess = recovery_caps(x)[elastic] / excess_scale
            return -excess @ (derivative(x)[elastic] / elastic_gain[elastic, None] / excess_scale)

        # [UPDATED 2026-12-10T23:01:30+08:00] TASK third-joint H numerical consistency
        # FUNCTION: solve_linearized.within_caps
        # SOURCE: CF-REC H check(x, cap) and _pressure_eval at zero common slack.
        # PURPOSE: Restore the historical arithmetic envelope for each elastic owner.
        # REASON: Zero-gain rows and final candidate admission remain strict.
        def within_caps(x, caps):
            machine_epsilon = np.finfo(float).eps
            unit = machine_epsilon / 2
            gamma = (size + 8) * unit / (1 - (size + 8) * unit)
            abs_x = np.abs(x)
            linear_error = gamma * (np.abs(margin) + np.abs(rows) @ abs_x)
            residual = offset + residual_map @ x
            err = gamma * (np.abs(offset) + np.abs(residual_map) @ abs_x)
            envelope = np.r_[linear_error, [
                np.linalg.norm(err[block]) + gamma * (1 + np.linalg.norm(residual[block]))
                for block in blocks
            ]]
            v = values(x)
            shift = elastic_gain * caps
            return bool(
                np.all(np.isfinite(x)) and np.all(np.isfinite(v))
                and np.all(np.isfinite(envelope)) and np.all(np.isfinite(shift))
                and np.all(v[~elastic] >= 0.0)
                and np.all(
                    v[elastic] + shift[elastic]
                    >= -(envelope[elastic] + machine_epsilon * np.abs(shift[elastic]))
                )
            )

        independent = minimize(
            excess_loss, seed, jac=excess_gradient,
            constraints=[{
                "type": "ineq", "fun": lambda x: values(x) + elastic_gain * seed_caps, "jac": derivative,
            }],
            bounds=bounds, method="SLSQP", options=nonlinear_options,
        )
        measured = record_recovery("independent_excess", independent.x, bool(independent.success))
        x = seed
        if (diagnostics[measured[0]]["recovery_feasible"] and within_caps(independent.x, seed_caps)
                and excess_loss(independent.x) < excess_loss(seed)):
            x = independent.x
            if np.any(x) and measured[2] < source_slack:
                h_proposals.append(measured)
        caps = recovery_caps(x)
        if not has_base_direction and (
            not np.any(x) or not within_caps(x, source_caps) or float(np.max(caps, initial=0.0)) >= source_slack
        ):
            # [INTRODUCED 2026-12-10T22:17:14+08:00] TASK third-joint H recovery integration
            # FUNCTION: solve_linearized scaled recovery rows
            # SOURCE: CF-REC H scaled recovery.
            # PURPOSE: Condition the same independent inequalities when common Phase I has no direction.
            # REASON: Admission still uses unscaled constraints and recomputed slack.
            for index, start in enumerate((zero, independent.x)):
                if not np.all(np.isfinite(start)):
                    continue
                scaled = minimize(
                    excess_loss, start, jac=excess_gradient,
                    constraints=[{
                        "type": "ineq",
                        "fun": lambda y: (values(y) + elastic_gain * source_caps) / phase_scale,
                        "jac": lambda y: derivative(y) / phase_scale[:, None],
                    }],
                    bounds=bounds, method="SLSQP", options=nonlinear_options,
                )
                measured = record_recovery(f"scaled_recovery_{index}", scaled.x, bool(scaled.success))
                if (diagnostics[measured[0]]["recovery_feasible"] and np.any(scaled.x)
                        and within_caps(scaled.x, source_caps) and measured[2] < source_slack
                        and excess_loss(scaled.x) < excess_loss(zero)):
                    h_proposals.append(measured)
                    break
        else:
            motion = minimize(
                objective, x, jac=lambda y: preference.T @ (preference @ y - target),
                constraints=[{
                    "type": "ineq", "fun": lambda y: values(y) + elastic_gain * caps, "jac": derivative,
                }],
                bounds=bounds, method="SLSQP", options=nonlinear_options,
            )
            measured = record_recovery("independent_margin_motion", motion.x, bool(motion.success))
            if (diagnostics[measured[0]]["recovery_feasible"] and np.any(motion.x)
                    and within_caps(motion.x, caps) and measured[2] < source_slack
                    and objective(motion.x) <= objective(x)):
                h_proposals.insert(0, measured)

    recovery_proposals.extend(h_proposals)
    recovery_proposals.sort(key=lambda proposal: proposal[2])
    if not recovery_proposals:
        return {"status": status, "direction": None, "candidates": diagnostics, "candidate_directions": candidate_directions}

    selected_candidate_id, direction, recovery_slack = recovery_proposals[0]
    if selected_candidate_id == "independent_excess" or selected_candidate_id == "independent_margin_motion":
        status = "recovery_direction" if recovery_slack else "optimizer_not_converged"
    elif selected_candidate_id.startswith("scaled_recovery_"):
        status = "recovery_direction" if recovery_slack else "linearized_feasible"
    refined = refine_local_preference(direction, recovery_slack)
    if refined is not None:
        refined_proposal = record_recovery("local_preference_nullspace", refined, True)
        if diagnostics[refined_proposal[0]]["recovery_feasible"] and refined_proposal[2] <= recovery_slack:
            selected_candidate_id, direction, recovery_slack = refined_proposal
            recovery_proposals.insert(0, refined_proposal)
    diagnostics["recovery"] = {
        "legal": checked(direction), "converged": phase_one_converged,
        "objective": candidate(direction, None)["objective"],
    }
    return {
        "status": status, "direction": direction.tolist(),
        "recovery_slack": recovery_slack, "candidates": diagnostics,
        "candidate_directions": candidate_directions,
        "candidate_order": [key for key, _, _ in recovery_proposals],
        "selected_candidate_id": selected_candidate_id,
    }


if __name__ == "__main__":
    # Optional stand-alone transport for sandboxes whose Blender ABI lacks SciPy.
    for line in sys.stdin:
        print(json.dumps(solve_linearized(json.loads(line)), allow_nan=False), flush=True)
