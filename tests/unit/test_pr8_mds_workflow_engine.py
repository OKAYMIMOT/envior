"""PR 8: Unified 7-Stage Durable MDS Workflow Engine tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from packages.network_orchestration.mds_workflow_engine import (
    UnifiedMDSWorkflowEngine,
    WorkflowJobStatus,
    WorkflowStage,
)


def test_workflow_survives_restart_and_completes_all_7_stages(tmp_path: Path) -> None:
    db_path = tmp_path / "mds_workflow.db"
    engine1 = UnifiedMDSWorkflowEngine(db_path)

    job = engine1.start_project("proj-e2e-1", idempotency_key="idem-e2e-1", budget_usd=50.0)
    assert job.stage == WorkflowStage.BOOTSTRAP

    # Idempotent re-start returns same job
    dup = engine1.start_project("proj-e2e-1", idempotency_key="idem-e2e-1")
    assert dup.project_id == job.project_id

    engine1.advance("proj-e2e-1", cost_usd=1.0)  # -> DISCOVERY
    engine1.advance("proj-e2e-1", cost_usd=2.0)  # -> INTAKE
    held = engine1.advance("proj-e2e-1", require_approval=True)
    assert held.status == WorkflowJobStatus.AWAITING_APPROVAL

    # Simulate service kill & restart
    engine2 = UnifiedMDSWorkflowEngine(db_path)
    restored = engine2.get_job("proj-e2e-1")
    assert restored.stage == WorkflowStage.INTAKE
    assert restored.status == WorkflowJobStatus.AWAITING_APPROVAL

    engine2.approve("proj-e2e-1", actor="miles")
    for _ in range(5):
        restored = engine2.advance("proj-e2e-1", cost_usd=1.0)
    assert restored.status == WorkflowJobStatus.COMPLETED
    assert len(restored.completed_stages) == 7
    assert len(engine2.get_events("proj-e2e-1")) >= 8


def test_workflow_dead_letter_and_budget_guard(tmp_path: Path) -> None:
    engine = UnifiedMDSWorkflowEngine(tmp_path / "dlq.db")
    engine.start_project("proj-dlq", idempotency_key="idem-dlq", budget_usd=5.0, max_attempts=2)

    with pytest.raises(ValueError, match="budget"):
        engine.advance("proj-dlq", cost_usd=10.0)

    engine.record_failure("proj-dlq", "build failed #1")
    dlq = engine.record_failure("proj-dlq", "build failed #2")
    assert dlq.status == WorkflowJobStatus.DEAD_LETTER
