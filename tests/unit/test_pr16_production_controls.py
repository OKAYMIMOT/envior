"""PR 16: Production Reliability, Security, Backup/Restore, and Cost Controls tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from packages.network_orchestration.production_controls import (
    ApprovalRequiredError,
    ConsequentialActionType,
    ModelPolicyViolationError,
    ProductionControlPlane,
)


def test_production_controls_enforce_models_budgets_approvals_backups_and_rollback(
    tmp_path: Path,
) -> None:
    ctrl = ProductionControlPlane(max_project_budget_usd=10.0)

    # Approved model within budget succeeds
    assert (
        ctrl.enforce_model_and_budget(
            project_id="p1", model_name="local-ollama", estimated_cost_usd=0.0, trace_id="tr-1"
        )
        == 0.0
    )

    # Unapproved remote model is blocked
    with pytest.raises(ModelPolicyViolationError, match="allowlist"):
        ctrl.enforce_model_and_budget(
            project_id="p1", model_name="unapproved-gpt-99", estimated_cost_usd=1.0, trace_id="tr-2"
        )

    # Budget overflow is blocked
    with pytest.raises(ModelPolicyViolationError, match="budget exceeded"):
        ctrl.enforce_model_and_budget(
            project_id="p1", model_name="gemini-neon-low", estimated_cost_usd=15.0, trace_id="tr-3"
        )

    # Billable / public / destructive actions require human approval
    with pytest.raises(ApprovalRequiredError):
        ctrl.authorize_consequential_action(
            action=ConsequentialActionType.PUBLIC_DEPLOYMENT, approved_by=None, trace_id="tr-4"
        )
    ok = ctrl.authorize_consequential_action(
        action=ConsequentialActionType.PUBLIC_DEPLOYMENT, approved_by="miles", trace_id="tr-5"
    )
    assert ok["status"] == "approved"

    # Backup & restore SHA-256 verification
    db_file = tmp_path / "state.db"
    db_file.write_bytes(b"sqlite-durable-payload")
    bak = ctrl.backup_and_verify_restore(db_file, tmp_path / "backups")
    assert bak.restored_verified is True

    # Deployment rollback
    ctrl.record_deployment("rel-1", "aaa111")
    ctrl.record_deployment("rel-2", "bbb222")
    rolled = ctrl.rollback_last_deployment()
    assert rolled.release_id == "rel-1"
    assert rolled.status == "rolled_back_active"
