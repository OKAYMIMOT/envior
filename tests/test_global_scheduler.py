"""Unit tests for PR 17.7 — Global scheduler."""

from datetime import datetime, timedelta, timezone

import pytest

from packages.network_orchestration.global_scheduler import (
    GlobalScheduler,
    InvalidJobStateError,
    JobNotFoundError,
    JobPriority,
    JobStatus,
    SchedulerConfig,
)


def test_priority_ordering():
    scheduler = GlobalScheduler(SchedulerConfig(max_global_concurrency=4))
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)

    scheduler.enqueue("j-low", "t1", "scan", priority=JobPriority.LOW, created_at=now)
    scheduler.enqueue("j-norm", "t1", "scan", priority=JobPriority.NORMAL, created_at=now)
    scheduler.enqueue("j-crit", "t1", "scan", priority=JobPriority.CRITICAL, created_at=now)

    first = scheduler.dispatch_next(now=now)
    second = scheduler.dispatch_next(now=now)
    assert first is not None and first.job_id == "j-crit"
    assert second is not None and second.job_id == "j-norm"


def test_aging_prevents_starvation():
    scheduler = GlobalScheduler(
        SchedulerConfig(max_global_concurrency=2, aging_boost_per_second=1.0)
    )
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    t_later = t0 + timedelta(seconds=60)

    # Low priority (weight 5) + 60s * 1.0 = 65 > High priority (weight 50)
    scheduler.enqueue("j-old-low", "t1", "scan", priority=JobPriority.LOW, created_at=t0)
    scheduler.enqueue("j-new-high", "t2", "scan", priority=JobPriority.HIGH, created_at=t_later)

    dispatched = scheduler.dispatch_next(now=t_later)
    assert dispatched is not None
    assert dispatched.job_id == "j-old-low"


def test_global_and_tenant_concurrency_limits():
    scheduler = GlobalScheduler(
        SchedulerConfig(max_global_concurrency=2, default_tenant_concurrency=1)
    )
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)

    scheduler.enqueue("t1-a", "t1", "build", priority=JobPriority.HIGH, created_at=now)
    scheduler.enqueue("t1-b", "t1", "build", priority=JobPriority.HIGH, created_at=now)
    scheduler.enqueue("t2-a", "t2", "build", priority=JobPriority.NORMAL, created_at=now)

    first = scheduler.dispatch_next(now=now)
    second = scheduler.dispatch_next(now=now)
    third = scheduler.dispatch_next(now=now)

    assert first is not None and first.job_id == "t1-a"
    # t1-b is skipped because t1 max_concurrency=1, so t2-a runs
    assert second is not None and second.job_id == "t2-a"
    # global concurrency=2 is now full
    assert third is None


def test_budget_aware_scheduling_and_reconciliation():
    scheduler = GlobalScheduler()
    scheduler.set_tenant_quota("t1", max_concurrency=2, budget_limit=10.0)
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)

    scheduler.enqueue("expensive", "t1", "train", estimated_cost=15.0, created_at=now)
    scheduler.enqueue("cheap", "t1", "lint", estimated_cost=4.0, created_at=now)

    job = scheduler.dispatch_next(now=now)
    assert job is not None and job.job_id == "cheap"
    assert scheduler.get_tenant_quota("t1").budget_remaining == pytest.approx(6.0)

    scheduler.complete_job("cheap", actual_cost=2.5, now=now)
    assert scheduler.get_tenant_quota("t1").budget_remaining == pytest.approx(7.5)
    assert scheduler.get_job("cheap").status == JobStatus.COMPLETED


def test_interrupt_and_recover_with_checkpoint():
    scheduler = GlobalScheduler(SchedulerConfig(max_global_concurrency=2))
    scheduler.set_tenant_quota("t1", max_concurrency=2, budget_limit=20.0)
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)

    scheduler.enqueue("j1", "t1", "ingest", estimated_cost=5.0, max_attempts=2, created_at=now)
    scheduler.dispatch_next(now=now)

    scheduler.mark_interrupted("j1", checkpoint={"cursor": 42}, reason="node restart")
    assert scheduler.get_job("j1").status == JobStatus.INTERRUPTED
    assert scheduler.get_job("j1").checkpoint == {"cursor": 42}
    # Slot and budget refunded on interruption
    assert scheduler.get_tenant_quota("t1").active_jobs == 0
    assert scheduler.get_tenant_quota("t1").budget_remaining == pytest.approx(20.0)

    recovered = scheduler.recover_interrupted_jobs()
    assert len(recovered) == 1
    assert recovered[0].status == JobStatus.QUEUED

    # Second attempt
    re_dispatched = scheduler.dispatch_next(now=now)
    assert re_dispatched is not None and re_dispatched.attempts == 2
    scheduler.mark_interrupted("j1", reason="crashed again")

    # Exceeds max_attempts=2 -> marked FAILED
    recovered_again = scheduler.recover_interrupted_jobs()
    assert recovered_again == []
    assert scheduler.get_job("j1").status == JobStatus.FAILED


def test_observability_metrics_and_error_handling():
    scheduler = GlobalScheduler()
    with pytest.raises(JobNotFoundError):
        scheduler.get_job("missing")

    scheduler.enqueue("j1", "t1", "test")
    with pytest.raises(InvalidJobStateError):
        scheduler.complete_job("j1")

    scheduler.dispatch_next()
    scheduler.fail_job("j1", error="oom")

    metrics = scheduler.get_metrics()
    assert metrics["counts"]["failed"] == 1
    assert metrics["global_concurrency_used"] == 0
    assert metrics["event_count"] >= 3
