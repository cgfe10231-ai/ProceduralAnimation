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
    outer_rows = np.vstack((rows, residual_map, -residual_map))
    outer_margin = np.r_[margin, 1.0 - offset, 1.0 + offset]
    lp = linprog(np.zeros(size), A_ub=outer_rows, b_ub=outer_margin, bounds=bounds, method="highs")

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
    if lp.success:
        x0 = lp.x if checked(lp.x) else np.zeros(size)
        if checked(np.zeros(size)) and not np.any(target):
            return {"status": "linearized_feasible", "direction": np.zeros(size).tolist()}
        exact = minimize(
            lambda x: 0.5 * np.linalg.norm(preference @ x - target) ** 2,
            x0,
            jac=lambda x: preference.T @ (preference @ x - target),
            constraints=[{"type": "ineq", "fun": values, "jac": derivative}],
            method="SLSQP",
        )
        if exact.success and checked(exact.x):
            return {"status": "linearized_feasible", "direction": exact.x.tolist()}
        if checked(x0):
            return {"status": "optimizer_not_converged", "direction": x0.tolist()}
    status = "linearized_infeasible" if lp.status == 2 else "optimizer_not_converged"
    if not problem["recover"]:
        return {"status": status, "direction": None}

    # Phase I permits a common *maximum* normalized violation only for search.
    # Each row/block remains independent. BOX and ROM have zero slack.
    relax = np.r_[recovery_gain, np.ones(2 * len(offset))]
    slack_row = np.r_[np.zeros(size), 1.0]
    relaxed_lp = linprog(
        slack_row, A_ub=np.column_stack((outer_rows, -relax.astype(float))),
        b_ub=outer_margin, bounds=[*bounds, (0.0, None)], method="highs",
    )
    if not relaxed_lp.success:
        return {"status": status, "direction": None}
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
        bounds=[*bounds, (0.0, None)], method="SLSQP",
    )
    # Compare independently checked proposals; no unconstrained least squares.
    proposals = [z for z in (x0, recovered.x) if z[-1] >= 0.0 and checked(z[:-1], z[-1])]
    if proposals:
        proposal = min(proposals, key=lambda z: z[-1])
        return {"status": status, "direction": proposal[:-1].tolist()}
    return {"status": status, "direction": None}


if __name__ == "__main__":
    # Optional stand-alone transport for sandboxes whose Blender ABI lacks SciPy.
    for line in sys.stdin:
        print(json.dumps(solve_linearized(json.loads(line)), allow_nan=False), flush=True)
