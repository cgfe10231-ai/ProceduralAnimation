"""Complete Arm Rig transaction coordinator entrypoint migrated from `src/rig/arm_ik.py` (Task 10-B Layer 1 L1-09)."""

from typing import Any, Callable, Dict, Generator, List, Optional

from src.scene_transaction_integrity.layer1.admission_helpers import (
    _assert_nested_transaction_admission,
    _identity_failure_is_uncertain,
    _safe_object_name,
)
from src.scene_transaction_integrity.layer1.outermost_admission import (
    _admit_outermost_arm_rig_transaction,
    _assert_admission_identity_valid,
)
from src.scene_transaction_integrity.layer1.transaction_establishment import (
    _establish_outermost_arm_rig_transaction,
    _capture_transaction_entry_fingerprint,
    _snapshot_and_activate_transaction,
)
from src.scene_transaction_integrity.layer1.transaction_commit import (
    _commit_arm_rig_transaction,
    _release_active_arm_rig_transaction,
)
from src.scene_transaction_integrity.layer1.post_commit_cleanup import (
    _dispatch_initial_post_commit_cleanup,
)


# [INTRODUCED 2026-11-24T20:58:00+08:00]
# NODE: 10-B / L1-09
# FUNCTION: _arm_rig_transaction
# PURPOSE: 持有完整事务生命周期调度及原异常传播控制流
# REASON: 将事务总入口实际控制权归入 Layer 1，保留兼容入口和既有下游实现
# [UPDATED 2026-12-03T18:46:03+08:00] TASK: 全身统一架构收敛 / 6-2
# _arm_rig_transaction restores the external scene time before an authorized commit-preparation rollback
# so the original arm snapshot is applied at its capture time.
# [UPDATED 2026-12-03T20:32:01+08:00] TASK: 全身统一架构收敛 / 6-3
# _arm_rig_transaction orders external and arm recovery in one pre-commit path
# and publishes rollback success only after both recovery scopes are verified.
# [UPDATED 2026-12-03T21:07:54+08:00] TASK6-5: _arm_rig_transaction coordinates call-local history recovery
# before scene recovery and reports the actual terminal state after cleanup or failure.
def _arm_rig_transaction(
    arm: Any,
    *,
    active_transaction_stack: List[Any],
    transaction_context_cls: type,
    transaction_context_factory: Callable[..., Any],
    transaction_state_cls: Any,
    failed_transaction_class_cls: Any,
    relationship_operation_state_cls: Any,
    ensure_armature_session_identity: Callable[..., Any],
    assert_arm_rig_cleanup_gate: Callable[..., None],
    assert_arm_rig_failed_isolation_gate: Callable[..., None],
    verify_armature_session_identity_record: Callable[..., Any],
    record_armature_failure_isolation_by_coordinator: Callable[..., Any],
    trigger_fault_injection: Callable[..., None],
    capture_pre_snapshot_structural_fingerprint: Callable[..., Any],
    snapshot_arm_rig_state: Callable[..., Any],
    depsgraph_update: Callable[..., None],
    rollback_arm_rig_state: Callable[..., Any],
    verify_arm_rig_state_restored: Callable[..., Any],
    verify_pre_write_zero_mutation_and_integrity: Callable[..., Any],
    coordinator_validate_cleanup_preflight: Callable[..., None],
    coordinator_preserve_cleanup_pending: Callable[..., None],
    coordinator_apply_cleanup_result: Callable[..., None],
    restore_scene_time: Optional[Callable[[], None]] = None,
    preflight_external_restore: Optional[Callable[[], None]] = None,
    restore_external_state: Optional[Callable[[], None]] = None,
    verify_external_state: Optional[Callable[[], None]] = None,
    publish_external_state: Optional[Callable[[], None]] = None,
    restore_external_history: Optional[Callable[[], None]] = None,
    restore_external_output: Optional[Callable[[], None]] = None,
    verify_external_output: Optional[Callable[[], None]] = None,
    transaction_outcome: Optional[Dict[str, Any]] = None,
) -> Generator[Any, None, None]:
    """Context manager executing Arm IK mutations under atomic transaction protection."""
    if active_transaction_stack:
        outer_tx = active_transaction_stack[-1]
        _assert_nested_transaction_admission(
            arm,
            outer_tx,
            transaction_state_cls=transaction_state_cls,
            safe_object_name=_safe_object_name,
        )
        # Re-entrant invocation on same armature: outer transaction retains exclusive ownership
        try:
            yield outer_tx
        except BaseException as nested_exc:
            outer_tx.mark_rollback_only(f"{type(nested_exc).__name__}: {nested_exc}")
            raise
        return

    # -----------------------------------------------------------------
    # Unified Admission Gate (Section 7):
    # 1. Cleanup Pending Gate -> 2. FAILED Isolation Gate -> 3. Armature Identity Check
    # -----------------------------------------------------------------
    session_rec, admission_id_check = (
        _admit_outermost_arm_rig_transaction(
            arm,
            ensure_armature_session_identity=ensure_armature_session_identity,
            assert_arm_rig_cleanup_gate=assert_arm_rig_cleanup_gate,
            assert_arm_rig_failed_isolation_gate=assert_arm_rig_failed_isolation_gate,
            verify_armature_session_identity_record=verify_armature_session_identity_record,
        )
    )
    _assert_admission_identity_valid(
        arm,
        session_rec,
        admission_id_check,
        identity_failure_is_uncertain=_identity_failure_is_uncertain,
        transaction_context_cls=transaction_context_cls,
        transaction_context_factory=transaction_context_factory,
        transaction_state_cls=transaction_state_cls,
        failed_transaction_class_cls=failed_transaction_class_cls,
        record_armature_failure_isolation_by_coordinator=(
            record_armature_failure_isolation_by_coordinator
        ),
    )

    tx = _establish_outermost_arm_rig_transaction(
        arm,
        session_rec,
        transaction_context_cls=transaction_context_cls,
        transaction_context_factory=transaction_context_factory,
        active_transaction_stack=active_transaction_stack,
    )
    pre_snap_fp = None
    has_external_restore = any(
        callback is not None
        for callback in (
            preflight_external_restore, restore_external_state, verify_external_state, restore_external_history,
            restore_external_output, verify_external_output,
        )
    )

    try:
        try:
            pre_snap_fp = _capture_transaction_entry_fingerprint(
                arm,
                tx,
                trigger_fault_injection=trigger_fault_injection,
                capture_pre_snapshot_structural_fingerprint=(
                    capture_pre_snapshot_structural_fingerprint
                ),
            )

            _snapshot_and_activate_transaction(
                arm,
                tx,
                pre_snap_fp,
                transaction_state_cls=transaction_state_cls,
                snapshot_arm_rig_state=snapshot_arm_rig_state,
            )

            yield tx

            _commit_arm_rig_transaction(
                arm,
                tx,
                session_rec,
                publish_external_state=publish_external_state,
                transaction_state_cls=transaction_state_cls,
                trigger_fault_injection=trigger_fault_injection,
                depsgraph_update=depsgraph_update,
                verify_armature_session_identity_record=(
                    verify_armature_session_identity_record
                ),
            )

        except BaseException as orig_exc:
            # If failure occurred before Phase 2 (Logical Commit), execute classification & rollback!
            if tx.state not in (transaction_state_cls.COMMITTED, transaction_state_cls.CLEANUP_PENDING):
                if tx.snapshot is not None:
                    history_error: Optional[BaseException] = None
                    history_evidence = []
                    if restore_external_history is not None:
                        try:
                            restore_external_history()
                        except BaseException as exc:
                            history_error = exc
                            history_evidence = [f"External history recovery unverified: {exc!r}"]

                    tx.state = transaction_state_cls.ROLLING_BACK
                    rollback_err: Optional[BaseException] = None
                    pre_rb_id = verify_armature_session_identity_record(session_rec, candidate_arm=arm)

                    if not pre_rb_id["is_valid"]:
                        # An unverified identity is not a proven-dead Armature.
                        # Never roll back through an uncertain or substituted RNA reference.
                        uncertain = _identity_failure_is_uncertain(pre_rb_id)
                        tx.state = transaction_state_cls.FAILED
                        rollback_err = RuntimeError(
                            "Armature session identity invalidated before rollback "
                            f"(registry_session_id={session_rec.registry_session_id}): "
                            + "; ".join(pre_rb_id["reasons"])
                        )
                        ev_status = ("ARMATURE_IDENTITY_UNVERIFIED_BEFORE_ROLLBACK" if uncertain
                                     else "ARMATURE_DESTROYED_DURING_TRANSACTION")
                        ev_reasons = [*pre_rb_id["reasons"], *history_evidence]
                        if has_external_restore and uncertain:
                            ev_status = "FULL_FRAME_RECOVERY_UNVERIFIED"
                            ev_reasons = ["Full frame recovery blocked by unverified pre-rollback Armature identity",
                                          *ev_reasons]
                        record_armature_failure_isolation_by_coordinator(
                            session_rec=session_rec,
                            tx=tx,
                            failure_class=(failed_transaction_class_cls.FAILED_C if uncertain
                                           else failed_transaction_class_cls.FAILED_D),
                            primary_exception=orig_exc,
                            secondary_exception=rollback_err,
                            evidence_status=ev_status,
                            missing_evidence_reasons=ev_reasons,
                        )
                    else:
                        rollback_stage = "external restore preflight"
                        after_time_id = None
                        try:
                            if preflight_external_restore is not None:
                                preflight_external_restore()
                            # [INTRODUCED 2026-12-03T21:30:04+08:00] TASK6-6
                            # FUNCTION: _arm_rig_transaction external output recovery
                            # PURPOSE: Restore external output before evaluating the original scene time.
                            # REASON: Prevent failed output from affecting the restored scene evaluation.
                            rollback_stage = "external output restore"
                            if restore_external_output is not None:
                                restore_external_output()
                            rollback_stage = "scene time restore"
                            if restore_scene_time is not None:
                                restore_scene_time()
                                rollback_stage = "post-time restore identity"
                                after_time_id = verify_armature_session_identity_record(session_rec, candidate_arm=arm)
                                if not after_time_id["is_valid"]:
                                    raise RuntimeError(
                                        "Armature session identity invalidated after scene time restoration: "
                                        + "; ".join(after_time_id["reasons"])
                                    )
                                if preflight_external_restore is not None:
                                    preflight_external_restore()
                            rollback_stage = "external state restore"
                            if restore_external_state is not None:
                                restore_external_state()
                            rollback_stage = "arm rig restore"
                            rollback_arm_rig_state(arm, tx.snapshot, tx)
                            depsgraph_update()
                            rollback_stage = "arm rig verification"
                            trigger_fault_injection("during_rollback_verification", {"arm": arm, "tx": tx})
                            verify_arm_rig_state_restored(arm, tx.snapshot, active_tx=tx)
                            rollback_stage = "external state verification"
                            if verify_external_state is not None:
                                verify_external_state()
                            rollback_stage = "external output verification"
                            if verify_external_output is not None:
                                verify_external_output()
                            if history_error is not None:
                                rollback_stage = "external history verification"
                                raise history_error
                            tx.state = transaction_state_cls.ROLLED_BACK
                            session_rec.lifecycle_stage = "NORMAL_TERMINAL"
                        except BaseException as rb_exc:
                            tx.state = transaction_state_cls.FAILED
                            rollback_err = rb_exc
                            if rb_exc is history_error:
                                post_rb_id = pre_rb_id
                            elif after_time_id is not None and not after_time_id["is_valid"]:
                                post_rb_id = after_time_id
                            else:
                                post_rb_id = verify_armature_session_identity_record(session_rec, candidate_arm=arm)
                            if not post_rb_id["is_valid"]:
                                uncertain = _identity_failure_is_uncertain(post_rb_id)
                                f_class = (failed_transaction_class_cls.FAILED_C if uncertain
                                           else failed_transaction_class_cls.FAILED_D)
                                ev_status = ("ARMATURE_IDENTITY_UNVERIFIED_DURING_ROLLBACK" if uncertain
                                             else "ARMATURE_DESTROYED_DURING_ROLLBACK")
                                ev_reasons = post_rb_id["reasons"]
                            # [INTRODUCED 2026-11-11T22:38:48+08:00]
                            # FUNCTION: _arm_rig_transaction
                            # PURPOSE: Propagate RECOVERY_UNCERTAIN evidence or classify FAILED-C from verified relationship state
                            # REASON: Task 10-B fix-2, TEST-127 / TEST-149
                            elif any(
                                r.get("operation_state") == relationship_operation_state_cls.RECOVERY_UNCERTAIN
                                for r in getattr(tx, "prepared_relationship_mutations", [])
                            ):
                                f_class = failed_transaction_class_cls.FAILED_C
                                ev_status = "SNAPSHOT_AVAILABLE"
                                ev_reasons = []
                            elif rollback_stage == "external output restore" and isinstance(rb_exc, ReferenceError):
                                f_class = failed_transaction_class_cls.FAILED_C
                                ev_status = "SNAPSHOT_AVAILABLE"
                                ev_reasons = []
                            elif rollback_stage in (
                                "external output restore", "scene time restore", "external state restore", "arm rig restore",
                            ):
                                f_class = failed_transaction_class_cls.FAILED_B
                                ev_status = "SNAPSHOT_AVAILABLE"
                                ev_reasons = []
                            else:
                                f_class = failed_transaction_class_cls.FAILED_C
                                ev_status = "SNAPSHOT_AVAILABLE"
                                ev_reasons = []
                            if has_external_restore and f_class != failed_transaction_class_cls.FAILED_D:
                                ev_status = "FULL_FRAME_RECOVERY_UNVERIFIED"
                                ev_reasons = [
                                    f"Full frame recovery unverified during {rollback_stage}: {type(rb_exc).__name__}: {rb_exc}",
                                    *ev_reasons,
                                ]
                            record_armature_failure_isolation_by_coordinator(
                                session_rec=session_rec,
                                tx=tx,
                                failure_class=f_class,
                                primary_exception=orig_exc,
                                secondary_exception=rb_exc,
                                evidence_status=ev_status,
                                missing_evidence_reasons=[*ev_reasons, *history_evidence],
                            )

                    if history_error is not None:
                        failures = [orig_exc, history_error]
                        if rollback_err is not None and rollback_err is not history_error:
                            failures.append(rollback_err)
                        raise BaseExceptionGroup("Logical frame recovery failed", failures) from None
                    if rollback_err is not None:
                        raise RuntimeError(
                            f"Arm rig transaction failed with {type(orig_exc).__name__}: {orig_exc}, "
                            f"AND rollback verification failed with {type(rollback_err).__name__}: {rollback_err}"
                        ) from orig_exc
                    else:
                        raise
                else:
                    # Pre-ACTIVE failure (during CREATED or SNAPSHOTTING before snapshot completion)
                    tx.state = transaction_state_cls.FAILED
                    pre_active_id = verify_armature_session_identity_record(session_rec, candidate_arm=arm)
                    if not pre_active_id["is_valid"]:
                        uncertain = _identity_failure_is_uncertain(pre_active_id)
                        f_class = (failed_transaction_class_cls.FAILED_C if uncertain
                                   else failed_transaction_class_cls.FAILED_D)
                        ev_status = ("RECOVERY_EVIDENCE_INSUFFICIENT" if uncertain
                                     else "ARMATURE_DESTROYED_DURING_SNAPSHOTTING")
                        ev_reasons = pre_active_id["reasons"]
                        if has_external_restore and uncertain:
                            ev_status = "FULL_FRAME_RECOVERY_UNVERIFIED"
                            ev_reasons = ["Full frame recovery has no verified pre-write baseline",
                                          *ev_reasons]
                        record_armature_failure_isolation_by_coordinator(
                            session_rec=session_rec,
                            tx=tx,
                            failure_class=f_class,
                            primary_exception=orig_exc,
                            evidence_status=ev_status,
                            missing_evidence_reasons=ev_reasons,
                        )
                        raise RuntimeError(
                            f"Arm rig transaction failed during SNAPSHOTTING with {type(orig_exc).__name__}: {orig_exc}, "
                            f"AND Armature session identity was invalidated ({f_class.value}, "
                            f"registry_session_id={session_rec.registry_session_id})"
                        ) from orig_exc

                    integrity_check = verify_pre_write_zero_mutation_and_integrity(
                        arm=arm,
                        pre_fp=pre_snap_fp,
                        tx=tx,
                    )
                    if integrity_check["is_verified"]:
                        # FAILED-A: Pre-write abort with 100% verified zero mutation and intact structure.
                        # Do NOT isolate the healthy Armature!
                        record_armature_failure_isolation_by_coordinator(
                            session_rec=session_rec,
                            tx=tx,
                            failure_class=failed_transaction_class_cls.FAILED_A,
                            primary_exception=orig_exc,
                            evidence_status="PRE_WRITE_ZERO_MUTATION_VERIFIED",
                        )
                        raise
                    else:
                        # Insufficient evidence to prove zero mutation without a trusted snapshot ->
                        # escalate and isolate as FAILED-C (Section 5.1 & Section 8.2 Case 2).
                        record_armature_failure_isolation_by_coordinator(
                            session_rec=session_rec,
                            tx=tx,
                            failure_class=failed_transaction_class_cls.FAILED_C,
                            primary_exception=orig_exc,
                            evidence_status="RECOVERY_EVIDENCE_INSUFFICIENT",
                            missing_evidence_reasons=integrity_check["reasons"],
                        )
                        raise RuntimeError(
                            f"Arm rig transaction failed before ACTIVE with {type(orig_exc).__name__}: {orig_exc}, "
                            "AND pre-write zero-mutation verification failed without a trusted snapshot "
                            f"(classified as FAILED-C, registry_session_id={session_rec.registry_session_id}): "
                            + "; ".join(integrity_check["reasons"])
                        ) from orig_exc
            else:
                raise
        finally:
            _release_active_arm_rig_transaction(
                tx,
                active_transaction_stack=active_transaction_stack,
            )

        # -----------------------------------------------------------------
        # Phase 3: Irreversible Resource Cleanup (runs only after logical commit)
        # -----------------------------------------------------------------
        _dispatch_initial_post_commit_cleanup(
            tx,
            transaction_state_cls=transaction_state_cls,
            trigger_fault_injection=trigger_fault_injection,
            coordinator_validate_cleanup_preflight=(
                coordinator_validate_cleanup_preflight
            ),
            coordinator_preserve_cleanup_pending=(
                coordinator_preserve_cleanup_pending
            ),
            coordinator_apply_cleanup_result=(
                coordinator_apply_cleanup_result
            ),
        )
    finally:
        if transaction_outcome is not None:
            transaction_outcome.update(state=tx.state.value, failure_class=tx.failure_class)
