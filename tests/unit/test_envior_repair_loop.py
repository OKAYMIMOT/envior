"""Unit tests for PR 9.7 — Repair and iteration loop."""

import pytest

from packages.envior_integration import (
    ApprovalAction,
    RepairError,
    RepairLoopManager,
    RepairStatus,
)


def test_bounded_repair_attempts_and_exhaustion() -> None:
    manager = RepairLoopManager()
    session = manager.start_session(
        request_id="req_001",
        workspace_id="ws_001",
        max_attempts=2,
    )

    it1 = manager.record_iteration(
        session_id=session.session_id,
        diff_summary="Fix null check in parser",
        changed_files=["src/parser.py"],
        test_evidence={"passed": 4, "failed": 1},
        passed=False,
        failure_reason="AssertionError on empty input",
        reproducible_seed="seed-101",
    )
    assert it1.iteration_number == 1
    assert it1.status == RepairStatus.FAILED
    assert session.status == RepairStatus.IN_PROGRESS

    it2 = manager.record_iteration(
        session_id=session.session_id,
        diff_summary="Handle empty input in parser",
        changed_files=["src/parser.py"],
        test_evidence={"passed": 4, "failed": 1},
        passed=False,
        failure_reason="Timeout on large payload",
        workspace_snapshot_ref="snap_abc123",
    )
    assert it2.iteration_number == 2
    assert session.status == RepairStatus.EXHAUSTED

    with pytest.raises(RepairError, match="exhausted max_attempts"):
        manager.record_iteration(
            session_id=session.session_id,
            diff_summary="Third attempt",
            changed_files=["src/parser.py"],
            test_evidence={"passed": 5, "failed": 0},
            passed=True,
        )


def test_previous_failures_remain_available_and_reproducible() -> None:
    manager = RepairLoopManager()
    session = manager.start_session(
        request_id="req_002",
        workspace_id="ws_002",
        max_attempts=3,
    )

    manager.record_iteration(
        session_id=session.session_id,
        diff_summary="Attempt 1 diff",
        changed_files=["app.py"],
        test_evidence={"passed": 2, "failed": 1},
        passed=False,
        failure_reason="ImportError",
        reproducible_seed="seed-1",
    )
    it2 = manager.record_iteration(
        session_id=session.session_id,
        diff_summary="Attempt 2 diff",
        changed_files=["app.py", "utils.py"],
        test_evidence={"passed": 3, "failed": 0},
        passed=True,
        workspace_snapshot_ref="snap_2",
    )

    assert session.status == RepairStatus.SUCCEEDED
    failures = manager.list_failures(session.session_id)
    assert len(failures) == 1
    assert failures[0].failure_reason == "ImportError"
    assert manager.is_reproducible(failures[0]) is True
    assert manager.is_reproducible(it2) is True


def test_approval_required_for_broad_permissions_and_production_deployment() -> None:
    manager = RepairLoopManager()
    session = manager.start_session(
        request_id="req_003",
        workspace_id="ws_003",
        max_attempts=3,
    )

    with pytest.raises(RepairError, match="broad_permissions"):
        manager.record_iteration(
            session_id=session.session_id,
            diff_summary="Expand IAM role",
            changed_files=["infra/iam.tf"],
            test_evidence={"passed": 1, "failed": 0},
            passed=True,
            requires_broad_permissions=True,
        )
    assert session.status == RepairStatus.APPROVAL_REQUIRED

    manager.grant_approval(
        session_id=session.session_id,
        action=ApprovalAction.BROAD_PERMISSIONS,
        approved_by="sec-reviewer",
    )

    with pytest.raises(RepairError, match="production_deployment"):
        manager.record_iteration(
            session_id=session.session_id,
            diff_summary="Deploy to prod",
            changed_files=["deploy.yaml"],
            test_evidence={"passed": 1, "failed": 0},
            passed=True,
            requires_broad_permissions=True,
            requires_production_deployment=True,
        )

    manager.grant_approval(
        session_id=session.session_id,
        action=ApprovalAction.PRODUCTION_DEPLOYMENT,
        approved_by="release-lead",
    )

    it = manager.record_iteration(
        session_id=session.session_id,
        diff_summary="Deploy to prod with approved permissions",
        changed_files=["deploy.yaml"],
        test_evidence={"passed": 1, "failed": 0},
        passed=True,
        reproducible_seed="seed-prod",
        requires_broad_permissions=True,
        requires_production_deployment=True,
    )
    assert it.status == RepairStatus.SUCCEEDED
    assert session.status == RepairStatus.SUCCEEDED


def test_validation_errors() -> None:
    manager = RepairLoopManager()
    with pytest.raises(RepairError, match="max_attempts"):
        manager.start_session(request_id="r", workspace_id="w", max_attempts=0)

    session = manager.start_session(request_id="r", workspace_id="w", max_attempts=2)
    with pytest.raises(RepairError, match="diff_summary"):
        manager.record_iteration(
            session_id=session.session_id,
            diff_summary="   ",
            changed_files=["a.py"],
            test_evidence={"passed": 1},
            passed=True,
        )

    with pytest.raises(RepairError, match="test_evidence"):
        manager.record_iteration(
            session_id=session.session_id,
            diff_summary="Valid diff",
            changed_files=["a.py"],
            test_evidence={},
            passed=True,
        )
