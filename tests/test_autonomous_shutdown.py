"""Tests for global and per-job autonomous shutdown (PR 21.8)."""

import pytest

from workers.security.autonomous_shutdown import (
    GlobalShutdownActiveError,
    JobShutdownActiveError,
    ShutdownAuthorizationError,
    ShutdownManager,
    ShutdownScope,
)


def test_global_shutdown_blocks_all_jobs_and_can_be_cleared() -> None:
    mgr = ShutdownManager()
    mgr.assert_can_execute("job-1")

    record = mgr.trigger_global_shutdown("sec-1", "security_officer", "Emergency halt")
    assert record.scope == ShutdownScope.GLOBAL
    assert record.active is True
    assert mgr.is_global_shutdown_active() is True
    assert mgr.is_job_shutdown_active("job-1") is True

    with pytest.raises(GlobalShutdownActiveError, match="Emergency halt"):
        mgr.assert_can_execute("job-1")

    with pytest.raises(GlobalShutdownActiveError):
        mgr.assert_can_execute()

    cleared = mgr.clear_global_shutdown("admin-1", "admin")
    assert cleared.active is False
    assert cleared.cleared_by == "admin-1"
    assert mgr.is_global_shutdown_active() is False
    mgr.assert_can_execute("job-1")


def test_per_job_shutdown_isolates_target_job() -> None:
    mgr = ShutdownManager()
    record = mgr.trigger_job_shutdown("job-bad", "op-1", "operator", "Runaway loop")
    assert record.scope == ShutdownScope.JOB
    assert record.job_id == "job-bad"
    assert mgr.is_job_shutdown_active("job-bad") is True
    assert mgr.is_job_shutdown_active("job-good") is False

    with pytest.raises(JobShutdownActiveError, match="Runaway loop"):
        mgr.assert_can_execute("job-bad")

    # Unrelated job continues normally
    mgr.assert_can_execute("job-good")

    mgr.clear_job_shutdown("job-bad", "op-1", "operator")
    assert mgr.is_job_shutdown_active("job-bad") is False
    mgr.assert_can_execute("job-bad")


def test_unauthorized_actor_cannot_trigger_or_clear_shutdown() -> None:
    mgr = ShutdownManager()

    with pytest.raises(ShutdownAuthorizationError):
        mgr.trigger_global_shutdown("agent-1", "agent", "Trying to self-halt")

    with pytest.raises(ShutdownAuthorizationError):
        mgr.trigger_job_shutdown("job-1", "", "admin", "Missing actor")

    mgr.trigger_global_shutdown("owner-1", "owner", "Incident")
    with pytest.raises(ShutdownAuthorizationError):
        mgr.clear_global_shutdown("worker-1", "worker")

    assert mgr.is_global_shutdown_active() is True


def test_active_list_and_history_tracking() -> None:
    mgr = ShutdownManager()
    mgr.trigger_job_shutdown("job-1", "op-1", "operator", "Reason 1")
    mgr.trigger_global_shutdown("admin-1", "admin", "Reason 2")

    active = mgr.list_active_shutdowns()
    assert len(active) == 2

    mgr.clear_job_shutdown("job-1", "op-1", "operator")
    assert len(mgr.list_active_shutdowns()) == 1
    assert len(mgr.get_history()) == 2
