"""Unit tests for PR 20.8 — Budget enforcement."""

import pytest

from workers.intelligence.budget_enforcement import (
    BudgetEnforcer,
    BudgetLimit,
    BudgetScope,
)


def test_task_limit_triggers_safe_stop():
    enforcer = BudgetEnforcer()
    enforcer.set_limit(
        BudgetScope.TASK,
        BudgetLimit(max_spend_usd=1.0, max_tokens=1000, max_requests=2),
        scope_id="task-1",
    )

    ok = enforcer.check_budget("task-1", "proj-1", estimated_spend_usd=0.5, estimated_tokens=400)
    assert ok.allowed is True
    assert ok.safe_stop is False

    enforcer.record_usage("task-1", "proj-1", spend_usd=0.6, tokens=500, requests=1)

    blocked = enforcer.check_budget(
        "task-1", "proj-1", estimated_spend_usd=0.5, estimated_tokens=200
    )
    assert blocked.allowed is False
    assert blocked.safe_stop is True
    assert blocked.violated_scope == BudgetScope.TASK
    assert "spend" in blocked.reason


def test_project_limit_enforced_across_tasks():
    enforcer = BudgetEnforcer()
    enforcer.set_limit(
        BudgetScope.PROJECT,
        BudgetLimit(max_tokens=1000),
        scope_id="proj-1",
    )

    enforcer.record_usage("task-1", "proj-1", tokens=700, requests=1)
    blocked = enforcer.check_budget("task-2", "proj-1", estimated_tokens=400)

    assert blocked.allowed is False
    assert blocked.safe_stop is True
    assert blocked.violated_scope == BudgetScope.PROJECT
    assert "token" in blocked.reason


def test_global_limit_enforced_across_projects():
    enforcer = BudgetEnforcer(global_limit=BudgetLimit(max_requests=2))

    enforcer.record_usage("task-1", "proj-1", requests=1)
    enforcer.record_usage("task-2", "proj-2", requests=1)

    blocked = enforcer.check_budget("task-3", "proj-3", estimated_requests=1)
    assert blocked.allowed is False
    assert blocked.safe_stop is True
    assert blocked.violated_scope == BudgetScope.GLOBAL
    assert "request" in blocked.reason


def test_reset_scope_clears_usage():
    enforcer = BudgetEnforcer()
    enforcer.set_limit(BudgetScope.TASK, BudgetLimit(max_requests=1), scope_id="task-1")
    enforcer.record_usage("task-1", "proj-1", requests=1)

    assert enforcer.check_budget("task-1", "proj-1", estimated_requests=1).allowed is False

    enforcer.reset_scope(BudgetScope.TASK, scope_id="task-1")
    assert enforcer.check_budget("task-1", "proj-1", estimated_requests=1).allowed is True


def test_missing_scope_id_raises_value_error():
    enforcer = BudgetEnforcer()
    with pytest.raises(ValueError):
        enforcer.set_limit(BudgetScope.TASK, BudgetLimit(max_requests=1))
    with pytest.raises(ValueError):
        enforcer.get_usage(BudgetScope.PROJECT)
    with pytest.raises(ValueError):
        enforcer.reset_scope(BudgetScope.TASK)
