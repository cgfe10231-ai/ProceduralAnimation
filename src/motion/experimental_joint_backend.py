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
    from scipy.optimize import linprog, minimize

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

    # Phase I permits a common *maximum* normalized violation only for search.
    # Each row/block remains independent. BOX and ROM have zero slack.
    relax = np.r_[recovery_gain, np.ones(2 * len(offset))] / divisor
    slack_row = np.r_[np.zeros(size), 1.0]
    relaxed_lp = linprog(
        slack_row, A_ub=np.column_stack((outer_rows, -relax.astype(float))),
        b_ub=outer_margin, bounds=[*bounds, (0.0, None)], method="highs", options=lp_options,
    )
    if not relaxed_lp.success:
        return {"status": status, "direction": None, "candidates": diagnostics, "candidate_directions": candidate_directions}
    x0 = relaxed_lp.x
    elastic = elastic_gain > 0.0
    x0[-1] = max(
        x0[-1], float(np.max(-values(x0[:-1])[elastic] / elastic_gain[elastic], initial=0.0)),
    )
    recovered = minimize(
        lambda z: z[-1], x0, jac=lambda z: slack_row,
        constraints=[{
            "type": "ineq",
            "fun": lambda z: values(z[:-1]) + elastic_gain * z[-1],
            "jac": lambda z: np.column_stack((derivative(z[:-1]), elastic_gain)),
        }],
        bounds=[*bounds, (0.0, None)], method="SLSQP", options=nonlinear_options,
    )
    # Compare independently checked proposals; no unconstrained least squares.
    recovery_proposals = []
    for candidate_id, z, converged in (
        ("recovery_seed", x0, None), ("recovery_min_slack", recovered.x, bool(recovered.success)),
    ):
        legal = z[-1] >= 0.0 and checked(z[:-1], z[-1])
        record_direction(candidate_id, z[:-1], {"recovery_feasible": bool(legal), "converged": converged}, z[-1])
        if legal:
            recovery_proposals.append((candidate_id, z))
    if recovery_proposals:
        ranked = sorted(recovery_proposals, key=lambda item: item[1][-1])
        selected_candidate_id, proposal = ranked[0]
        # [UPDATED 2026-12-07T23:30:56+08:00] TASK third-joint C-1
        # FUNCTION: solve_linearized
        # SOURCE: FIX2 and FIX3 target-preserving projection and minimum-norm preference.
        # PURPOSE: Optimize the existing motion objective with Phase I slack fixed.
        # REASON: Improve the recovery direction without giving up checked feasibility.
        recovery_slack = float(proposal[-1])
        phase_one_converged = bool(recovered.success) and proposal is recovered.x
        direction = proposal[:-1]
        recovery_target = minimize(
            objective, direction,
            jac=lambda x: preference.T @ (preference @ x - target),
            constraints=[{
                "type": "ineq",
                "fun": lambda x: values(x) + elastic_gain * recovery_slack,
                "jac": derivative,
            }],
            bounds=bounds, method="SLSQP", options=nonlinear_options,
        )
        target_record = candidate(recovery_target.x, bool(recovery_target.success))
        target_record["recovery_feasible"] = checked(recovery_target.x, recovery_slack)
        target_record["used"] = (
            bool(recovery_target.success) and target_record["recovery_feasible"]
            and target_record["objective"] is not None
            and target_record["objective"] <= objective(direction)
        )
        diagnostics["recovery_target"] = target_record
        record_direction("recovery_target", recovery_target.x, target_record, recovery_slack)
        if target_record["used"]:
            proposal = np.r_[recovery_target.x, recovery_slack]
            selected_candidate_id = "recovery_target"
        diagnostics["recovery"] = {
            # "legal": checked(proposal[:-1]), "converged": bool(recovered.success),
            "legal": checked(proposal[:-1]), "converged": phase_one_converged,
            "objective": candidate(proposal[:-1], None)["objective"],
        }
        return {
            "status": status, "direction": proposal[:-1].tolist(),
            "recovery_slack": float(proposal[-1]), "candidates": diagnostics,
            "candidate_directions": candidate_directions,
            "candidate_order": [selected_candidate_id, *(key for key, _ in ranked if key != selected_candidate_id)],
            "selected_candidate_id": selected_candidate_id,
        }
    return {"status": status, "direction": None, "candidates": diagnostics, "candidate_directions": candidate_directions}


if __name__ == "__main__":
    # Optional stand-alone transport for sandboxes whose Blender ABI lacks SciPy.
    for line in sys.stdin:
        print(json.dumps(solve_linearized(json.loads(line)), allow_nan=False), flush=True)
