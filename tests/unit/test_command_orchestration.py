"""Unit tests for PR 4.0 — Unified Command & Job Orchestration."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from packages.command_orchestration import (
    CommandOrchestrator,
    CommandValidationError,
    InvalidStateTransitionError,
    JobState,
    validate_transition,
)
from packages.command_orchestration.client import UnifiedCommandClient
from packages.common_models.rbac import Role


def test_same_command_from_dashboard_cli_mcp() -> None:
    orch = CommandOrchestrator()
    dashboard = UnifiedCommandClient(orch, client_source="dashboard")
    cli = UnifiedCommandClient(orch, client_source="cli")
    mcp = UnifiedCommandClient(orch, client_source="mcp")

    j1 = dashboard.execute("system.health", {}, requester="u1", role=Role.PLATFORM_ADMIN)
    j2 = cli.execute("system.health", {}, requester="u2", role=Role.PLATFORM_ADMIN)
    j3 = mcp.execute("system.health", {}, requester="u3", role=Role.PLATFORM_ADMIN)

    assert len({j1.id, j2.id, j3.id}) == 3
    assert [j.client_source for j in (j1, j2, j3)] == ["dashboard", "cli", "mcp"]
    assert all(j.state == JobState.QUEUED for j in (j1, j2, j3))


def test_invalid_command_and_invalid_parameters() -> None:
    orch = CommandOrchestrator()
    with pytest.raises(CommandValidationError, match="Unknown command"):
        orch.submit_command("nonexistent.cmd", {}, requester="u1", role=Role.PLATFORM_ADMIN)

    with pytest.raises(CommandValidationError, match="Missing required parameter"):
        orch.submit_command("lab.run_tests", {}, requester="u1", role=Role.PLATFORM_ADMIN)

    with pytest.raises(CommandValidationError, match="must be string"):
        orch.submit_command(
            "lab.run_tests", {"target": 123}, requester="u1", role=Role.PLATFORM_ADMIN
        )

    with pytest.raises(CommandValidationError, match="Unexpected parameters"):
        orch.submit_command(
            "lab.run_tests",
            {"target": "unit", "extra": "bad"},
            requester="u1",
            role=Role.PLATFORM_ADMIN,
        )


def test_unauthorized_command_rejected() -> None:
    orch = CommandOrchestrator()
    with pytest.raises(PermissionError, match="lacks permission"):
        orch.submit_command(
            "deploy.promote_prod",
            {"artifact_id": "art-1", "environment": "prod"},
            requester="viewer-user",
            role=Role.READ_ONLY_VIEWER,
        )


def test_approval_required_approved_and_denied() -> None:
    orch = CommandOrchestrator()
    job = orch.submit_command(
        "deploy.promote_prod",
        {"artifact_id": "art-42", "environment": "prod"},
        requester="dev-1",
        role=Role.PLATFORM_ADMIN,
        client_source="cli",
    )
    assert job.state == JobState.AWAITING_APPROVAL
    assert job.execution_preview == "Promote artifact art-42 to prod"

    # Cannot claim an unapproved job
    with pytest.raises(InvalidStateTransitionError):
        orch.claim_job(job.id, worker_id="w-1")

    # Approve -> queued
    approved = orch.approve_job(
        job.id, approver="admin-1", approver_role=Role.PLATFORM_ADMIN, approved=True
    )
    assert approved.state == JobState.QUEUED
    assert approved.approver == "admin-1"

    # Denied -> cancelled
    job2 = orch.submit_command(
        "deploy.promote_prod",
        {"artifact_id": "art-43", "environment": "prod"},
        requester="dev-1",
        role=Role.PLATFORM_ADMIN,
    )
    denied = orch.approve_job(
        job2.id,
        approver="admin-1",
        approver_role=Role.PLATFORM_ADMIN,
        approved=False,
        reason="unsafe",
    )
    assert denied.state == JobState.CANCELLED


def test_duplicate_command_idempotency() -> None:
    orch = CommandOrchestrator()
    j1 = orch.submit_command(
        "lab.run_tests",
        {"target": "tests/unit"},
        requester="u1",
        role=Role.PLATFORM_ADMIN,
        idempotency_key="idem-123",
    )
    j2 = orch.submit_command(
        "lab.run_tests",
        {"target": "tests/unit"},
        requester="u1",
        role=Role.PLATFORM_ADMIN,
        idempotency_key="idem-123",
    )
    assert j1.id == j2.id

    # Content-hash idempotency for foundry.build_plan
    p1 = orch.submit_command(
        "foundry.build_plan", {"goal": "add auth"}, requester="u1", role=Role.PLATFORM_ADMIN
    )
    p2 = orch.submit_command(
        "foundry.build_plan", {"goal": "add auth"}, requester="u1", role=Role.PLATFORM_ADMIN
    )
    assert p1.id == p2.id


def test_concurrent_jobs_and_log_redaction() -> None:
    orch = CommandOrchestrator()
    j1 = orch.submit_command(
        "lab.run_tests", {"target": "a"}, requester="u1", role=Role.PLATFORM_ADMIN
    )
    j2 = orch.submit_command(
        "lab.run_tests", {"target": "b"}, requester="u2", role=Role.PLATFORM_ADMIN
    )

    orch.claim_job(j1.id, worker_id="w1")
    orch.claim_job(j2.id, worker_id="w2")

    orch.append_log(j1.id, "Using Bearer supersecret12345 and AKIAIOSFODNN7EXAMPLE")
    assert "supersecret12345" not in j1.logs[0]
    assert "AKIAIOSFODNN7EXAMPLE" not in j1.logs[0]
    assert "[REDACTED]" in j1.logs[0]

    orch.complete_job(j1.id, output_refs=["s3://bucket/out1.json"])
    orch.complete_job(j2.id, output_refs=["s3://bucket/out2.json"])
    assert j1.state == JobState.SUCCEEDED
    assert j2.state == JobState.SUCCEEDED


def test_worker_interruption_timeout_and_cancellation() -> None:
    orch = CommandOrchestrator()
    j_lease = orch.submit_command(
        "lab.run_tests", {"target": "x"}, requester="u1", role=Role.PLATFORM_ADMIN
    )
    orch.claim_job(j_lease.id, worker_id="w1", lease_seconds=5)
    recovered = orch.recover_abandoned_jobs(now=datetime.now(UTC) + timedelta(seconds=10))
    assert len(recovered) == 1
    assert recovered[0].state == JobState.INTERRUPTED

    j_cancel = orch.submit_command(
        "lab.run_tests", {"target": "y"}, requester="u1", role=Role.PLATFORM_ADMIN
    )
    orch.claim_job(j_cancel.id, worker_id="w2")
    orch.cancel_job(j_cancel.id, actor="u1")
    assert j_cancel.state == JobState.CANCELLED


def test_restart_recovery_and_event_stream_reconnect() -> None:
    orch = CommandOrchestrator()
    j = orch.submit_command(
        "lab.run_tests", {"target": "z"}, requester="u1", role=Role.PLATFORM_ADMIN
    )
    orch.claim_job(j.id, worker_id="w1")

    interrupted = orch.mark_interrupted_on_restart()
    assert len(interrupted) == 1
    assert interrupted[0].state == JobState.INTERRUPTED

    # Duplicate event handling
    ev1 = orch.record_event(j.id, "custom.ping", event_id="ev-fixed-1")
    ev2 = orch.record_event(j.id, "custom.ping", event_id="ev-fixed-1")
    assert ev1 is not None
    assert ev2 is None

    # Event stream reconnect with after_seq
    all_events = orch.list_events(j.id)
    assert len(all_events) >= 4
    replayed = orch.list_events(j.id, after_seq=2)
    assert all(e.seq > 2 for e in replayed)
    assert len(replayed) == len(all_events) - 2


def test_state_transition_table_enforced() -> None:
    with pytest.raises(InvalidStateTransitionError):
        validate_transition(JobState.SUCCEEDED, JobState.RUNNING)
    with pytest.raises(InvalidStateTransitionError):
        validate_transition(JobState.CREATED, JobState.SUCCEEDED)
