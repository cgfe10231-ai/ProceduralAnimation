"""Task 7D-5 FIX-3 FIND-01 contact wrench feasibility checks."""

from dataclasses import replace
import math
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.motion import closed_loop_dynamics as closed_loop
from src.motion.closed_loop_dynamics import (
    ClosedLoopAdmissibilityPolicy,
    ClosedLoopControllerConfig,
    ClosedLoopStepStatus,
    DesiredMotionReference,
)
from src.motion.contact_force_solver import (
    ContactConstraintSpec,
    ContactSolverConfig,
    ContactSolverStatus,
    ContactWrenchTarget,
    _check_a_priori_infeasibility,
    solve_contact_forces,
)
from src.motion.forward_dynamics import ForwardDynamicsState, InertiaTensor3x3


# [INTRODUCED 2026-11-29T22:40:18+08:00]
# TASK: 7D-5 FIX-3 FIND-01
# FUNCTION: TestTask7D5ContactWrenchFeasibility
# PURPOSE: Verify horizontal frictionless wrench feasibility and closed-loop behavior.
# REASON: Exercise the existing solver and integrator with known contact geometry.
class TestTask7D5ContactWrenchFeasibility(unittest.TestCase):
    # [INTRODUCED 2026-11-29T22:40:18+08:00]
    # TASK: 7D-5 FIX-3 FIND-01
    # FUNCTION: setUp
    # PURPOSE: Build an offset CoM and two frictionless feet on one support line.
    # REASON: Use the same geometry for the pitch sign conflict and consistent allocations.
    def setUp(self):
        self.com = (0.0, 0.1, 1.0)
        self.contacts = (
            ContactConstraintSpec("foot_L", (-0.2, 0.0, 0.0), (0.0, 0.0, 1.0), friction_coeff=0.0),
            ContactConstraintSpec("foot_R", (0.2, 0.0, 0.0), (0.0, 0.0, 1.0), friction_coeff=0.0),
        )
        self.force = (0.0, 0.0, 100.0)
        self.solver_config = ContactSolverConfig(force_tolerance_n=0.04, torque_tolerance_nm=0.02, method="spg")

    # [INTRODUCED 2026-11-29T22:40:18+08:00]
    # TASK: 7D-5 FIX-3 FIND-01
    # FUNCTION: _sum_wrench
    # PURPOSE: Independently sum the force and moment of the reported contact forces.
    # REASON: Check the actual wrench against geometry without using the production mapping matrix.
    def _sum_wrench(self, forces):
        force_terms = []
        torque_terms = []
        for contact in self.contacts:
            fx, fy, fz = forces[contact.contact_id]
            rx, ry, rz = (p - c for p, c in zip(contact.contact_point_world, self.com))
            force_terms.append((fx, fy, fz))
            torque_terms.append((ry * fz - rz * fy, rz * fx - rx * fz, rx * fy - ry * fx))
        return (
            tuple(math.fsum(axis) for axis in zip(*force_terms)),
            tuple(math.fsum(axis) for axis in zip(*torque_terms)),
        )

    # [INTRODUCED 2026-11-29T22:40:18+08:00]
    # TASK: 7D-5 FIX-3 FIND-01
    # FUNCTION: test_t01_opposite_pitch_moment_is_provably_infeasible
    # PURPOSE: Reject the sixth-frame sign conflict while retaining actual contact forces.
    # REASON: The common support line fixes the sign and magnitude of the pitch moment for any positive Fz.
    def test_t01_opposite_pitch_moment_is_provably_infeasible(self):
        target = ContactWrenchTarget(self.force, (1.0, 0.0, 0.0), self.com)
        solution = solve_contact_forces(target, self.contacts, self.solver_config)
        self.assertIs(solution.status, ContactSolverStatus.INFEASIBLE)
        self.assertIn("CONTACT_WRENCH_GEOMETRY_INFEASIBLE", solution.message)
        self.assertTrue(solution.is_physically_valid)
        force, torque = self._sum_wrench(solution.contact_forces)
        self.assertGreater(force[2], 0.0)
        self.assertLess(torque[0], 0.0)
        self.assertGreater(target.target_torque_world[0], 0.0)
        self.assertAlmostEqual(torque[0], (self.contacts[0].contact_point_world[1] - self.com[1]) * force[2])
        self.assertEqual(solution.total_contact_torque_about_com, torque)

    # [INTRODUCED 2026-11-29T22:40:18+08:00]
    # TASK: 7D-5 FIX-3 FIND-01
    # FUNCTION: test_t02_consistent_target_reaches_the_original_solver
    # PURPOSE: Check a known feasible force and torque and reconstruct the physical wrench.
    # REASON: The necessary-condition check must leave feasible cases to the existing optimizer.
    def test_t02_consistent_target_reaches_the_original_solver(self):
        torque_target = (-10.0, 4.0, 0.0)
        target = ContactWrenchTarget(self.force, torque_target, self.com)
        self.assertIsNone(_check_a_priori_infeasibility(target, self.contacts, tol=0.04, torque_tol=0.02))
        solution = solve_contact_forces(target, self.contacts, self.solver_config)
        self.assertIn(solution.status, (ContactSolverStatus.SOLVED, ContactSolverStatus.APPROXIMATE))
        self.assertTrue(solution.is_physically_valid)
        force, torque = self._sum_wrench(solution.contact_forces)
        self.assertLessEqual(math.dist(force, solution.total_contact_force), 1e-10)
        self.assertLessEqual(math.dist(torque, solution.total_contact_torque_about_com), 1e-10)
        self.assertLessEqual(math.dist(force, self.force), self.solver_config.force_tolerance_n)
        self.assertLessEqual(math.dist(torque, torque_target), self.solver_config.torque_tolerance_nm)

    # [INTRODUCED 2026-11-29T22:40:18+08:00]
    # TASK: 7D-5 FIX-3 FIND-01
    # FUNCTION: test_t03_redistribution_changes_only_the_other_moment
    # PURPOSE: Vary the requested left and right load split at fixed total support.
    # REASON: The moment fixed by the support line must stay constant across both physical allocations.
    def test_t03_redistribution_changes_only_the_other_moment(self):
        measured = []
        for ty in (-12.0, 12.0):
            with self.subTest(ty=ty):
                target = ContactWrenchTarget(self.force, (-10.0, ty, 0.0), self.com)
                solution = solve_contact_forces(target, self.contacts, self.solver_config)
                self.assertIn(solution.status, (ContactSolverStatus.SOLVED, ContactSolverStatus.APPROXIMATE))
                self.assertTrue(solution.is_physically_valid)
                force, torque = self._sum_wrench(solution.contact_forces)
                self.assertLessEqual(abs(force[2] - self.force[2]), self.solver_config.force_tolerance_n)
                self.assertAlmostEqual(torque[0], -0.1 * force[2])
                self.assertLessEqual(abs(torque[1] - ty), self.solver_config.torque_tolerance_nm)
                measured.append((torque, solution.contact_forces["foot_L"][2], solution.contact_forces["foot_R"][2]))
        self.assertAlmostEqual(measured[0][0][0], measured[1][0][0], delta=0.01)
        self.assertLess(measured[0][0][1], measured[1][0][1])
        self.assertLess(measured[0][1], measured[0][2])
        self.assertGreater(measured[1][1], measured[1][2])

    # [INTRODUCED 2026-11-29T22:40:18+08:00]
    # TASK: 7D-5 FIX-3 FIND-01
    # FUNCTION: test_t04_rotated_and_translated_support_line
    # PURPOSE: Check rigidly transformed targets in both contact orders.
    # REASON: A support line rotated away from either world axis still bounds the same physical moment.
    def test_t04_rotated_and_translated_support_line(self):
        cosine = math.cos(math.pi / 4.0)
        sine = math.sin(math.pi / 4.0)
        shift = (3.4, -5.6, 2.1)

        # [INTRODUCED 2026-11-29T22:40:18+08:00]
        # TASK: 7D-5 FIX-3 FIND-01
        # FUNCTION: test_t04_rotated_and_translated_support_line.rotate
        # PURPOSE: Rotate a vector about the vertical axis.
        # REASON: Apply translation only to positions and keep torque as a vector.
        def rotate(vector):
            x, y, z = vector
            return (cosine * x - sine * y, sine * x + cosine * y, z)

        contacts = tuple(
            replace(contact, contact_point_world=tuple(v + d for v, d in zip(rotate(contact.contact_point_world), shift)))
            for contact in self.contacts
        )
        com = tuple(v + d for v, d in zip(rotate(self.com), shift))
        possible = ContactWrenchTarget(rotate(self.force), rotate((-10.0, 0.0, 0.0)), com)
        impossible = replace(possible, target_torque_world=rotate((-9.9, 0.0, 0.0)))
        self.assertIsNotNone(_check_a_priori_infeasibility(
            replace(impossible, target_torque_world=(-9.9, 0.0, 0.0), com_world=self.com),
            self.contacts, tol=0.04, torque_tol=0.02,
        ))
        for ordered in (contacts, contacts[::-1]):
            self.assertIsNone(_check_a_priori_infeasibility(possible, ordered, tol=0.04, torque_tol=0.02))
            reason = _check_a_priori_infeasibility(impossible, ordered, tol=0.04, torque_tol=0.02)
            self.assertIsNotNone(reason)
            self.assertIs(reason[0], ContactSolverStatus.INFEASIBLE)
            self.assertIn("CONTACT_WRENCH_GEOMETRY_INFEASIBLE", reason[1])
            self.assertNotIn("direction=(1, 0)", reason[1])
            self.assertNotIn("direction=(0, 1)", reason[1])
            solution = solve_contact_forces(impossible, ordered, self.solver_config)
            self.assertIs(solution.status, ContactSolverStatus.INFEASIBLE)
            self.assertIn("CONTACT_WRENCH_GEOMETRY_INFEASIBLE", solution.message)

    # [INTRODUCED 2026-11-29T22:40:18+08:00]
    # TASK: 7D-5 FIX-3 FIND-01
    # FUNCTION: test_t05_geometry_degeneracies_tolerances_and_scope
    # PURPOSE: Exercise coincident, zero-force, polygon, tolerance and deferred cases.
    # REASON: Protect the exact horizontal frictionless boundary and keep N separate from N*m.
    def test_t05_geometry_degeneracies_tolerances_and_scope(self):
        zero = ContactWrenchTarget((0.0, 0.0, 0.0), (0.0, 0.0, 0.0), self.com)
        coincident = (self.contacts[0], replace(self.contacts[1],
                                              contact_point_world=self.contacts[0].contact_point_world))
        triangle = (*self.contacts, ContactConstraintSpec(
            "third", (0.0, 0.2, 0.0), (0.0, 0.0, 1.0), friction_coeff=0.0,
        ))
        force_tol = self.solver_config.force_tolerance_n
        torque_tol = self.solver_config.torque_tolerance_nm
        edge = -0.1 * (self.force[2] - force_tol) + torque_tol
        for contacts, force, torque, expected in (
            ((), zero.target_force_world, zero.target_torque_world, None),
            ((), zero.target_force_world, (0.0, 0.0, 0.03), "Zero active contacts"),
            (coincident, self.force, (-10.0, 20.0, 0.0), None),
            (coincident, self.force, (-10.0, 20.1, 0.0), "CONTACT_WRENCH_GEOMETRY_INFEASIBLE"),
            (coincident, zero.target_force_world, zero.target_torque_world, None),
            (coincident, zero.target_force_world, (0.03, 0.0, 0.0), "CONTACT_WRENCH_GEOMETRY_INFEASIBLE"),
            (triangle, self.force, (0.0, 0.0, 0.0), None),
            (triangle, self.force, (11.0, 0.0, 0.0), "CONTACT_WRENCH_GEOMETRY_INFEASIBLE"),
            (self.contacts, (force_tol, 0.0, 100.0), (-10.0, 0.0, torque_tol), None),
            (self.contacts, (0.03, 0.03, 100.0), (-10.0, 0.0, 0.0), "FRICTIONLESS_HORIZONTAL_FORCE_UNREACHABLE"),
            (self.contacts, self.force, (-10.0, 0.0, 0.03), "FRICTIONLESS_YAW_TORQUE_UNREACHABLE"),
            (self.contacts, self.force, (edge, 0.0, 0.0), None),
            (self.contacts, self.force, (edge + 0.001, 0.0, 0.0), "CONTACT_WRENCH_GEOMETRY_INFEASIBLE"),
            (self.contacts, (0.0, 0.0, -0.05), (0.0, 0.0, 0.0), "Tensile pull violation"),
        ):
            with self.subTest(force=force, torque=torque, contacts=contacts):
                target = ContactWrenchTarget(force, torque, self.com)
                result = _check_a_priori_infeasibility(target, contacts, tol=force_tol, torque_tol=torque_tol)
                if expected is None:
                    self.assertIsNone(result)
                else:
                    self.assertIsNotNone(result)
                    self.assertIs(result[0], ContactSolverStatus.INFEASIBLE)
                    self.assertIn(expected, result[1])

        yaw = ContactWrenchTarget(self.force, (-10.0, 0.0, 0.03), self.com)
        solution = solve_contact_forces(yaw, self.contacts, self.solver_config)
        self.assertIs(solution.status, ContactSolverStatus.INFEASIBLE)
        self.assertIn("FRICTIONLESS_YAW_TORQUE_UNREACHABLE", solution.message)

        outside = ContactWrenchTarget((4.0, 0.0, 100.0), (1.0, 0.0, 1.0), self.com)
        for contacts in (
            tuple(replace(c, friction_coeff=0.5) for c in self.contacts),
            tuple(replace(c, surface_normal_world=(0.125, 0.0, 1.0)) for c in self.contacts),
            tuple(replace(c, surface_normal_world=(1.0, 0.0, 0.0)) for c in self.contacts),
            (self.contacts[0], replace(self.contacts[1], surface_normal_world=(0.0, 0.125, 1.0))),
        ):
            with self.subTest(contacts=contacts):
                self.assertIsNone(_check_a_priori_infeasibility(outside, contacts, tol=force_tol, torque_tol=torque_tol))

    # [INTRODUCED 2026-11-29T22:40:18+08:00]
    # TASK: 7D-5 FIX-3 FIND-01
    # FUNCTION: test_t06_closed_loop_advances_once_with_actual_wrench_or_freezes
    # PURPOSE: Pass genuine solver forces through the production integrator and verify angular impulse.
    # REASON: Separate mathematical infeasibility from policy-controlled physical advancement.
    def test_t06_closed_loop_advances_once_with_actual_wrench_or_freezes(self):
        state = ForwardDynamicsState(
            timestamp=2.0,
            mass=20.0,
            com_position_world=self.com,
            angular_momentum_about_com_world=(0.2, 0.0, 0.0),
            inertia_tensor_body=InertiaTensor3x3.from_diagonal(3.0, 4.0, 5.0),
        )
        reference = DesiredMotionReference(target_angular_momentum_rate_world=(1.0, 0.0, 0.0))
        config = ClosedLoopControllerConfig(dt=0.025, solver_config=self.solver_config)
        for strict in (False, True):
            with self.subTest(strict=strict):
                policy = ClosedLoopAdmissibilityPolicy(strict_freeze_on_infeasible=strict)
                cfg = replace(config, admissibility_policy=policy)
                with (
                    patch.object(closed_loop, "integrate_forward_dynamics_single_step",
                                 wraps=closed_loop.integrate_forward_dynamics_single_step) as integrate,
                    patch.object(closed_loop, "solve_contact_forces",
                                 wraps=closed_loop.solve_contact_forces) as solve,
                ):
                    frame = closed_loop.step_closed_loop_dynamics(state, reference, self.contacts, cfg)

                solve.assert_called_once()
                self.assertIs(frame.state_current, state)
                self.assertIs(frame.solver_status, ContactSolverStatus.INFEASIBLE)
                self.assertFalse(frame.is_control_feasible)
                self.assertFalse(frame.is_target_satisfied)
                self.assertTrue(frame.is_contact_solution_physically_valid)
                self.assertIn("CONTACT_WRENCH_GEOMETRY_INFEASIBLE", frame.message)
                self.assertEqual(frame.target_contact_wrench_torque_world, (1.0, 0.0, 0.0))
                expected_force = tuple(-state.mass * value for value in cfg.gravity_acceleration_world)
                self.assertEqual(frame.target_contact_wrench_force_world, expected_force)

                if strict:
                    integrate.assert_not_called()
                    self.assertIs(frame.step_status, ClosedLoopStepStatus.REJECTED_INFEASIBLE)
                    self.assertFalse(frame.state_advanced)
                    self.assertFalse(frame.is_policy_admitted)
                    self.assertIs(frame.state_next, state)
                    self.assertEqual(frame.state_next.timestamp, state.timestamp)
                    continue

                integrate.assert_called_once()
                self.assertIs(frame.step_status, ClosedLoopStepStatus.CONTROL_INFEASIBLE_PHYSICS_ADVANCED)
                self.assertTrue(frame.state_advanced)
                self.assertTrue(frame.is_policy_admitted)
                self.assertAlmostEqual(frame.state_next.timestamp, state.timestamp + cfg.dt)
                self.assertIs(integrate.call_args.args[0], state)
                step_input = integrate.call_args.args[1]
                self.assertEqual(step_input.dt, cfg.dt)
                self.assertEqual(
                    {point.contact_id: point.contact_force_world for point in step_input.contact_forces},
                    frame.actual_contact_forces,
                )
                force, torque = self._sum_wrench(frame.actual_contact_forces)
                self.assertGreater(force[2], 0.0)
                self.assertLess(torque[0], 0.0)
                net_force = (force[0], force[1], force[2] + state.mass * cfg.gravity_acceleration_world[2])
                self.assertLessEqual(math.dist(frame.actual_net_force_world, net_force), 1e-10)
                self.assertLessEqual(math.dist(frame.actual_net_torque_about_com_world, torque), 1e-10)
                for current, following, actual_torque in zip(
                    state.angular_momentum_about_com_world,
                    frame.state_next.angular_momentum_about_com_world,
                    torque,
                ):
                    self.assertAlmostEqual(following - current, actual_torque * cfg.dt, places=10)



if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    unittest.main(argv=[sys.argv[0], *argv], verbosity=2)
