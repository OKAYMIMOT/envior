"""Unit tests for PR 17.4 — Result reconciliation."""

from packages.network_orchestration.result_reconciliation import (
    ReconciliationStatus,
    ResultReconciler,
    WorkerResult,
)


def _finding_validator(payload: dict) -> list[str]:
    errors: list[str] = []
    if "summary" not in payload or not isinstance(payload["summary"], str):
        errors.append("missing or invalid 'summary'")
    if "score" not in payload or not isinstance(payload["score"], (int, float)):
        errors.append("missing or invalid 'score'")
    return errors


def test_reconcile_empty_batch() -> None:
    reconciler = ResultReconciler()
    report = reconciler.reconcile([])
    assert report.status == ReconciliationStatus.CLEAN
    assert report.reconciled_results == ()
    assert report.conflicts == ()
    assert report.schema_errors == ()
    assert report.duplicate_count == 0
    assert report.requires_escalation is False


def test_deduplicates_exact_matches_with_provenance() -> None:
    reconciler = ResultReconciler({"finding": _finding_validator})
    results = [
        WorkerResult(
            result_id="r1",
            worker_id="w1",
            task_id="t1",
            schema_name="finding",
            payload={"summary": "ok", "score": 0.9},
            confidence=0.8,
            evidence_refs=("ev-1",),
        ),
        WorkerResult(
            result_id="r2",
            worker_id="w2",
            task_id="t1",
            schema_name="finding",
            payload={"score": 0.9, "summary": "ok"},
            confidence=0.95,
            evidence_refs=("ev-2", "ev-1"),
        ),
    ]
    report = reconciler.reconcile(results)
    assert report.status == ReconciliationStatus.CLEAN
    assert report.duplicate_count == 1
    assert report.requires_escalation is False
    assert len(report.reconciled_results) == 1
    rec = report.reconciled_results[0]
    assert rec.contributing_result_ids == ("r1", "r2")
    assert rec.contributing_worker_ids == ("w1", "w2")
    assert rec.evidence_refs == ("ev-1", "ev-2")
    assert rec.max_confidence == 0.95


def test_schema_errors_are_quarantined_and_escalated() -> None:
    reconciler = ResultReconciler({"finding": _finding_validator})
    results = [
        WorkerResult(
            result_id="r1",
            worker_id="w1",
            task_id="t1",
            schema_name="finding",
            payload={"summary": "missing score"},
        ),
        WorkerResult(
            result_id="r2",
            worker_id="w2",
            task_id="t2",
            schema_name="finding",
            payload={"summary": "valid", "score": 1.0},
        ),
    ]
    report = reconciler.reconcile(results)
    assert report.status == ReconciliationStatus.ESCALATED
    assert report.requires_escalation is True
    assert len(report.schema_errors) == 1
    assert report.schema_errors[0].result_id == "r1"
    assert "missing or invalid 'score'" in report.schema_errors[0].errors
    assert len(report.reconciled_results) == 1
    assert report.reconciled_results[0].task_id == "t2"


def test_conflicts_are_retained_and_escalated_not_merged() -> None:
    reconciler = ResultReconciler({"finding": _finding_validator})
    results = [
        WorkerResult(
            result_id="r1",
            worker_id="w1",
            task_id="t1",
            schema_name="finding",
            payload={"summary": "safe", "score": 0.9},
        ),
        WorkerResult(
            result_id="r2",
            worker_id="w2",
            task_id="t1",
            schema_name="finding",
            payload={"summary": "unsafe", "score": 0.2},
        ),
    ]
    report = reconciler.reconcile(results)
    assert report.status == ReconciliationStatus.ESCALATED
    assert report.requires_escalation is True
    assert report.reconciled_results == ()
    assert len(report.conflicts) == 1
    conflict = report.conflicts[0]
    assert conflict.task_id == "t1"
    assert conflict.escalated is True
    assert len(conflict.variants) == 2
    assert conflict.disagreement_keys == ("score", "summary")
