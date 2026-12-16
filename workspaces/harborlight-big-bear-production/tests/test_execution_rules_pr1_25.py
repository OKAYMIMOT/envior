"""Unit and API tests for PR 1.25 — Mandatory execution rules & PR compliance governance."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.execution_rules import CANONICAL_EXECUTION_RULES, execution_rules_service
from app.main import create_app


@pytest.fixture(autouse=True)
def reset_execution_rules_state() -> None:
    execution_rules_service.reset()


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def _compliant_payload() -> dict:
    return {
        "pr_code": "PR 1.25",
        "branch_name": "feat/pr-1-25-execution-rules",
        "target_branch": "main",
        "commit_sha": "abc1234def5678",
        "baseline_inspected": True,
        "reconciled_existing_work": True,
        "preserves_functioning_code": True,
        "objective": "Enforce the 10 mandatory execution rules for Harborlight PRs.",
        "acceptance_criteria": [
            "All 10 canonical execution rules are listed and evaluated deterministically.",
            "Non-compliant PR submissions return explicit blocking violations.",
        ],
        "rollback_notes": "Revert PR 1.25 commit and unmount execution_rules routers in app/main.py.",
        "contains_real_beneficiary_data": False,
        "live_pilot_approved": False,
        "ai_autonomous_actions_attempted": [],
        "introduces_paid_infra": False,
        "paid_infra_approved": False,
        "suppressed_tests_or_weakened_gates": False,
        "tests_passed": True,
        "ci_passed": True,
        "evidence_ref": "ci/runs/pr-1-25-green",
    }


def test_list_canonical_execution_rules_returns_all_10(client: TestClient) -> None:
    resp = client.get("/api/v1/execution-rules")
    assert resp.status_code == 200
    rules = resp.json()
    assert len(rules) == 10
    assert [r["number"] for r in rules] == list(range(1, 11))
    assert {r["rule_id"] for r in rules} == {r.rule_id for r in CANONICAL_EXECUTION_RULES}


def test_fully_compliant_pr_passes_all_10_rules(client: TestClient) -> None:
    resp = client.post("/api/v1/execution-rules/evaluate", json=_compliant_payload())
    assert resp.status_code == 200
    data = resp.json()
    assert data["compliant"] is True
    assert data["passed_count"] == 10
    assert data["total_rules"] == 10
    assert data["violations"] == []
    assert data["readiness_label"] == "production-ready"

    # Verify persistence and lookup
    list_resp = client.get("/api/v1/execution-rules/evaluations")
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1

    get_resp = client.get(f"/api/v1/execution-rules/evaluations/{data['evaluation_id']}")
    assert get_resp.status_code == 200
    assert get_resp.json()["pr_code"] == "PR 1.25"


def test_direct_push_to_main_violates_rule_4(client: TestClient) -> None:
    payload = _compliant_payload()
    payload["branch_name"] = "main"
    resp = client.post("/api/v1/execution-rules/evaluate", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["compliant"] is False
    assert any("isolated_branch_pr" in v for v in data["violations"])


def test_real_beneficiary_data_without_pilot_approval_violates_rule_6(client: TestClient) -> None:
    payload = _compliant_payload()
    payload["contains_real_beneficiary_data"] = True
    payload["live_pilot_approved"] = False
    resp = client.post("/api/v1/execution-rules/evaluate", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["compliant"] is False
    assert data["readiness_label"] == "not ready"
    assert any("no_real_beneficiary_data" in v for v in data["violations"])


def test_autonomous_ai_actions_violate_rule_7(client: TestClient) -> None:
    payload = _compliant_payload()
    payload["ai_autonomous_actions_attempted"] = ["deny_service", "mutate_stock"]
    resp = client.post("/api/v1/execution-rules/evaluate", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["compliant"] is False
    assert data["readiness_label"] == "not ready"
    assert any("ai_advisory_only" in v for v in data["violations"])


def test_unapproved_paid_infra_and_suppressed_tests_violate_rules_8_and_9(
    client: TestClient,
) -> None:
    payload = _compliant_payload()
    payload["introduces_paid_infra"] = True
    payload["paid_infra_approved"] = False
    payload["suppressed_tests_or_weakened_gates"] = True
    resp = client.post("/api/v1/execution-rules/evaluate", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["compliant"] is False
    assert data["passed_count"] == 8
    assert any("no_unapproved_paid_infra" in v for v in data["violations"])
    assert any("no_suppressed_tests_or_gates" in v for v in data["violations"])


def test_missing_scope_rollback_and_commit_evidence_violate_rules_5_and_10(
    client: TestClient,
) -> None:
    payload = _compliant_payload()
    payload["rollback_notes"] = ""
    payload["ci_passed"] = False
    payload["evidence_ref"] = ""
    resp = client.post("/api/v1/execution-rules/evaluate", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["compliant"] is False
    assert any("bounded_pr_scope" in v for v in data["violations"])
    assert any("verified_commit_evidence" in v for v in data["violations"])


def test_get_unknown_evaluation_returns_404(client: TestClient) -> None:
    resp = client.get("/api/v1/execution-rules/evaluations/eval-does-not-exist")
    assert resp.status_code == 404


def test_execution_rules_ui_renders_rules_and_evaluations(client: TestClient) -> None:
    client.post("/api/v1/execution-rules/evaluate", json=_compliant_payload())
    resp = client.get("/ui/execution-rules")
    assert resp.status_code == 200
    assert "PR 1.25 Mandatory Execution Rules" in resp.text
    assert "baseline_inspection" in resp.text
    assert "verified_commit_evidence" in resp.text
    assert "COMPLIANT" in resp.text
