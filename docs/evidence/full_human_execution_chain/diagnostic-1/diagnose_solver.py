# Read-only mathematical diagnostics.
# No replacement or modification of production solver functions.

import sys
sys.dont_write_bytecode = True

import json
import math
import traceback
import subprocess
import importlib.util
from pathlib import Path
from dataclasses import replace

ROOT = Path.cwd()
OUT = ROOT / "docs/evidence/full_human_execution_chain/diagnostic-1"

EXPECTED_SHA = "587ae8bc360412644f547861cc31d6b78b21b073"

actual_sha = subprocess.check_output(
    ["git", "rev-parse", "HEAD"], text=True
).strip()

if actual_sha != EXPECTED_SHA:
    raise RuntimeError("Unexpected diagnostic source SHA")

sys.path.insert(0, str(ROOT))

import bpy
import numpy as np

if bpy.app.version[:3] != (5, 1, 1):
    raise RuntimeError("Unexpected Blender version")

from src.motion.whole_body_coordinator import (
    coordinate_articulated_planned_pose
)

runner_path = ROOT / "tests/verify_full_human_execution_chain.py"

spec = importlib.util.spec_from_file_location(
    "existing_chain_runner", runner_path
)

runner = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = runner
spec.loader.exec_module(runner)

config = runner.PipelineConfig()

cases = [
    c for c in runner.prepare_cases(config, "quick")
    if c["id"] in ("Q01", "Q04", "Q07", "Q08")
]

for case in cases:
    if case["id"] in ("Q01", "Q04"):
        plans = list(case["segments"][0])
        last = plans[-1]

        while len(plans) < 6:
            offset = len(plans) - (last.frame - plans[0].frame)

            plans.append(
                replace(
                    last,
                    frame=last.frame + offset,
                    time_seconds=last.time_seconds + offset / config.fps,
                )
            )

        case["segments"] = (plans,)

with (OUT / "input.json").open("x", encoding="utf-8") as stream:
    runner.emit(stream, {
        "source_sha": actual_sha,
        "fps": config.fps,
        "cases": cases,
        "production_tolerances": runner.PRODUCTION_TOLERANCES,
    })

target_code = coordinate_articulated_planned_pose.__code__

source_lines = Path(target_code.co_filename).read_text(
    encoding="utf-8"
).splitlines()

anchors = {
    1065: "outward = free",
    1070: "error = np.linalg.norm",
    1109: "u, evaluated = trial, candidate",
    1115: "raw_residual, candidate_pose",
}

for line, expected in anchors.items():
    if expected not in source_lines[line - 1]:
        raise RuntimeError(
            f"Diagnostic source anchor mismatch: {line}"
        )

current_case = None
call_counter = 0
diagnostic_errors = []
trace_stream = (OUT / "solver_trace.jsonl").open(
    "x", encoding="utf-8"
)


def emit(row):
    runner.emit(trace_stream, row)


def residual_blocks(values, local):
    return {
        name: {
            "vector": values[a:b].tolist(),
            "norm": float(np.linalg.norm(values[a:b])),
            "tolerance": float(tol),
            "ratio": float(np.linalg.norm(values[a:b]) / tol),
        }
        for (name, tol, _), a, b in zip(
            local["specs"],
            local["boundaries"][:-1],
            local["boundaries"][1:],
        )
    }


def gauge_basis(local):
    matrices = local["evaluated"][4]

    transform = (
        matrices["root"] @ local["rest_matrices"]["pelvis"]
    ).to_3x3()

    transform = np.asarray(
        tuple(map(tuple, transform)), dtype=float
    )

    G = np.zeros((len(local["u"]), 3))

    G[:3, :] = np.eye(3)
    G[6:9, :] = -np.linalg.solve(transform, np.eye(3))

    return G


def gauge_projection(vector, local):
    weights = local["weights"]
    G = gauge_basis(local)

    weighted_basis = weights[:, None] * G

    Q, _ = np.linalg.qr(weighted_basis, mode="reduced")

    z = weights * vector
    projected = Q @ (Q.T @ z)

    denominator = np.linalg.norm(z)

    return {
        "weighted_total_norm": float(denominator),
        "weighted_gauge_norm": float(np.linalg.norm(projected)),
        "gauge_fraction": (
            float(np.linalg.norm(projected) / denominator)
            if denominator > 0 else 0.0
        ),
        "gauge_coordinate_increment": projected / weights,
    }


def trace_call(frame, event, arg):
    global call_counter

    if event != "call" or frame.f_code is not target_code:
        return None

    call_counter += 1
    call_id = call_counter

    def trace_line(frame, event, arg):
        if event != "line":
            return trace_line

        line = frame.f_lineno

        if line not in anchors:
            return trace_line

        L = frame.f_locals

        try:
            phase = (
                "initialization" if L["initializing"]
                else "reference" if L["reference_only"]
                else "production"
            )

            common = {
                "case": current_case,
                "frame": L["planned"].frame,
                "solve_id": call_id,
                "phase": phase,
                "iteration": L.get("iteration"),
            }

            if line == 1065:
                free = L["free"].copy()

                A = (
                    L["matrix"] / L["weights"][free]
                )

                b = -L["f"] / L["scales"]

                if L["feasible"]:
                    b = b - L["matrix"] @ L["reference_step"]

                U, sigma, Vt = np.linalg.svd(
                    A, full_matrices=False
                )

                rank = int(L["rank"])
                rhs_projection = U.T @ b

                modal_coefficients = np.zeros_like(sigma)

                modal_coefficients[:rank] = (
                    rhs_projection[:rank] / sigma[:rank]
                )

                correction = L["correction"].copy()

                full_correction = np.zeros_like(L["u"])

                full_correction[free] = (
                    correction / L["weights"][free]
                )

                G = gauge_basis(L)

                emit({
                    **common,
                    "event": "least_squares",
                    "feasible_before": bool(L["feasible"]),
                    "rank": rank,
                    "singular_values": sigma,
                    "rhs_projection": rhs_projection,
                    "modal_coefficients": modal_coefficients,
                    "right_singular_vectors": Vt,
                    "free_indices": np.flatnonzero(free),
                    "weights": L["weights"],
                    "scales": L["scales"],
                    "scaled_matrix": A,
                    "rhs": b,
                    "weighted_correction": correction,
                    "reconstructed_correction_error": float(
                        np.linalg.norm(
                            Vt.T @ modal_coefficients - correction
                        )
                    ),
                    "correction": full_correction,
                    "correction_gauge": gauge_projection(
                        full_correction, L
                    ),
                    "jacobian_gauge_product": L["jacobian"] @ G,
                    "residual_before": residual_blocks(L["f"], L),
                })

            elif line == 1070:
                emit({
                    **common,
                    "event": "search_direction",
                    "feasible_before": bool(L["feasible"]),
                    "current_coordinates": L["u"],
                    "reference_coordinates": L["reference"],
                    "step": L["step"],
                    "step_gauge": gauge_projection(L["step"], L),
                    "free_indices": np.flatnonzero(L["free"]),
                })

            elif line == 1109:
                accepted_step = L["trial"] - L["u"]

                emit({
                    **common,
                    "event": "accepted_trial",
                    "halving": L["halving"],
                    "feasible_before": bool(L["feasible"]),
                    "feasible_after": bool(L["trial_feasible"]),
                    "accepted_step": accepted_step,
                    "accepted_step_gauge": gauge_projection(
                        accepted_step, L
                    ),
                    "residual_before": residual_blocks(
                        L["f"], L
                    ),
                    "residual_after": residual_blocks(
                        L["candidate"][0], L
                    ),
                    "projected": bool(L["projected"]),
                    "soft_distance_before": (
                        float(L["distance"])
                        if L["feasible"] else None
                    ),
                    "soft_distance_after": (
                        float(L["trial_distance"])
                        if L["feasible"] else None
                    ),
                })

            elif line == 1115:
                final = L["evaluated"]
                G = gauge_basis(L)

                emit({
                    **common,
                    "event": "final_candidate",
                    "coordinates": L["u"],
                    "reference": L["reference"],
                    "residual": residual_blocks(final[0], L),
                    "reference_deviation_gauge": gauge_projection(
                        L["u"] - L["reference"], L
                    ),
                })

                # Counterfactual finite geometry probes.
                # Never assigned to u/evaluated or sent to WBC.
                if not L["reference_only"]:
                    for axis in range(3):
                        delta = np.zeros(3)
                        delta[axis] = 0.01

                        probe = L["evaluate_candidate"](
                            L["u"] + G @ delta
                        )

                        if probe is None:
                            emit({
                                **common,
                                "event": "gauge_probe",
                                "axis": axis,
                                "status": "INVALID_CANDIDATE",
                            })
                            continue

                        p0 = final[1]
                        p1 = probe[1]

                        max_segment_change = max(
                            math.dist(
                                p0.segment_positions[key],
                                p1.segment_positions[key],
                            )
                            for key in p0.segment_positions
                        )

                        emit({
                            **common,
                            "event": "gauge_probe",
                            "axis": axis,
                            "root_perturbation_m": delta,
                            "max_segment_change_m": max_segment_change,
                            "com_change_m": math.dist(
                                p0.com_world, p1.com_world
                            ),
                            "residual_before": residual_blocks(
                                final[0], L
                            ),
                            "residual_after": residual_blocks(
                                probe[0], L
                            ),
                        })

        except Exception as exc:
            diagnostic_errors.append({
                "case": current_case,
                "line": line,
                "solve_id": call_id,
                "error": repr(exc),
            })

        return trace_line

    return trace_line


report = {
    "source_sha": actual_sha,
    "cases": [],
    "diagnostic_errors": diagnostic_errors,
}

prior_trace = sys.gettrace()

try:
    sys.settrace(trace_call)

    with (OUT / "frames.jsonl").open(
        "x", encoding="utf-8"
    ) as stream:

        for case in cases:
            current_case = case["id"]

            print("BEGIN DIAGNOSTIC", current_case, flush=True)

            try:
                runner.run_case(config, case, report, stream)
            except Exception:
                traceback.print_exc()

            print(
                "END DIAGNOSTIC",
                current_case,
                report["cases"][-1]["status"],
                flush=True,
            )

finally:
    sys.settrace(prior_trace)
    trace_stream.close()

report["diagnostic_status"] = (
    "INCOMPLETE" if diagnostic_errors else "RECORDED"
)

report["execution_status"] = (
    "PASS"
    if len(report["cases"]) == len(cases)
    and all(c["status"] == "PASS" for c in report["cases"])
    else "FAIL"
)

with (OUT / "report.json").open(
    "x", encoding="utf-8"
) as stream:
    json.dump(
        runner.serialize(report),
        stream,
        ensure_ascii=False,
        indent=2,
        allow_nan=False,
    )

print("DIAGNOSTIC STATUS:", report["diagnostic_status"], flush=True)
print("EXECUTION STATUS:", report["execution_status"], flush=True)

if diagnostic_errors or report["execution_status"] != "PASS":
    raise RuntimeError("Diagnostic or execution failures recorded")