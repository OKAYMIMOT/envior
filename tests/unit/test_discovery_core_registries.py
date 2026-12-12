"""Unit and API tests for PR 1.10 problem, question, and hypothesis registries."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from packages.discovery_core.app import create_app
from packages.discovery_core.registries import (
    HypothesisStatus,
    InvalidTransitionError,
    ProblemQuestionHypothesisStore,
    ProblemStatus,
    QuestionStatus,
    RegistryNotFoundError,
)


def test_problem_lifecycle_and_audit_trail() -> None:
    store = ProblemQuestionHypothesisStore()
    problem = store.create_problem(
        tenant_id="tenant-a",
        title="Delayed triage in rural clinics",
        statement="Patients wait >4 hours for initial triage.",
        actor="researcher-1",
        scope="Rural clinics in region X, 2024-2025",
        assumptions=["Clinic staffing logs are complete"],
        unknowns=["After-hours arrival rate"],
        evidence_refs=["ev-001"],
    )
    assert problem.status == ProblemStatus.CANDIDATE
    assert len(problem.audit_trail) == 1
    assert problem.audit_trail[0].to_state == "candidate"
    assert problem.evidence_refs == ["ev-001"]

    investigated = store.transition_problem(
        problem.problem_id,
        to_status=ProblemStatus.INVESTIGATED,
        actor="researcher-2",
        reason="Field logs reviewed",
        evidence_refs=["ev-002"],
    )
    assert investigated.status == ProblemStatus.INVESTIGATED
    assert investigated.evidence_refs == ["ev-001", "ev-002"]
    assert len(investigated.audit_trail) == 2

    validated = store.transition_problem(
        problem.problem_id,
        to_status=ProblemStatus.VALIDATED,
        actor="lead-1",
        reason="Confirmed across 12 clinics",
        evidence_refs=["ev-003"],
    )
    assert validated.status == ProblemStatus.VALIDATED
    assert [e.to_state for e in validated.audit_trail] == [
        "candidate",
        "investigated",
        "validated",
    ]

    with pytest.raises(InvalidTransitionError):
        store.transition_problem(
            problem.problem_id,
            to_status=ProblemStatus.CANDIDATE,
            actor="lead-1",
            reason="Invalid rollback",
        )


def test_question_and_hypothesis_alternatives() -> None:
    store = ProblemQuestionHypothesisStore()
    problem = store.create_problem(
        tenant_id="tenant-a",
        title="High readmission rate",
        statement="30-day readmissions exceed 18%.",
    )
    question = store.create_question(
        tenant_id="tenant-a",
        problem_id=problem.problem_id,
        question="What drives 30-day readmissions?",
        scope="Adult medical ward",
        assumptions=["EHR discharge codes are accurate"],
        unknowns=["Medication adherence post-discharge"],
        evidence_refs=["ev-010"],
    )
    assert question.status == QuestionStatus.OPEN

    h1 = store.create_hypothesis(
        tenant_id="tenant-a",
        question_id=question.question_id,
        statement="Lack of 48h follow-up call increases readmissions.",
        prediction="48h follow-up reduces readmissions by >=20%",
        assumptions=["Phone numbers are current"],
        unknowns=["Patient response rate"],
        evidence_refs=["ev-011"],
    )
    h_alt = store.create_hypothesis(
        tenant_id="tenant-a",
        question_id=question.question_id,
        statement="Discharge medication reconciliation errors drive readmissions.",
        is_alternative=True,
        parent_hypothesis_id=h1.hypothesis_id,
        prediction="Pharmacist review reduces readmissions by >=15%",
    )
    assert h_alt.is_alternative is True
    assert h_alt.parent_hypothesis_id == h1.hypothesis_id
    assert h_alt.problem_id == problem.problem_id

    h1_refuted = store.transition_hypothesis(
        h1.hypothesis_id,
        to_status=HypothesisStatus.REFUTED,
        actor="analyst-1",
        reason="No significant difference in pilot",
        evidence_refs=["ev-012"],
    )
    assert h1_refuted.status == HypothesisStatus.REFUTED
    assert len(h1_refuted.audit_trail) == 2

    with pytest.raises(RegistryNotFoundError):
        store.create_question(
            tenant_id="tenant-a",
            problem_id="prob-missing",
            question="Orphan question?",
        )


def test_registries_api_end_to_end() -> None:
    app = create_app()
    client = TestClient(app)

    prob_resp = client.post(
        "/api/v1/problems",
        json={
            "tenant_id": "t1",
            "title": "Cold-chain spoilage",
            "statement": "12% of vaccines spoil before clinic delivery.",
            "scope": "Districts A and B",
            "assumptions": ["Sensor logs are calibrated"],
            "unknowns": ["Ambient temp spikes during transit"],
            "evidence_refs": ["ev-100"],
        },
    )
    assert prob_resp.status_code == 201
    problem_id = prob_resp.json()["problem_id"]

    trans_resp = client.post(
        f"/api/v1/problems/{problem_id}/transition",
        json={
            "to_status": "rejected",
            "actor": "reviewer-1",
            "reason": "Duplicate of existing validated problem",
            "evidence_refs": ["ev-101"],
        },
    )
    assert trans_resp.status_code == 200
    assert trans_resp.json()["status"] == "rejected"
    assert len(trans_resp.json()["audit_trail"]) == 2

    q_resp = client.post(
        "/api/v1/questions",
        json={
            "tenant_id": "t1",
            "problem_id": problem_id,
            "question": "Which transit leg has the highest thermal excursion?",
        },
    )
    assert q_resp.status_code == 201
    question_id = q_resp.json()["question_id"]

    h_resp = client.post(
        "/api/v1/hypotheses",
        json={
            "tenant_id": "t1",
            "question_id": question_id,
            "statement": "Last-mile solarfridges fail during overcast weeks.",
        },
    )
    assert h_resp.status_code == 201
    assert h_resp.json()["problem_id"] == problem_id

    list_resp = client.get("/api/v1/problems", params={"tenant_id": "t1", "status": "rejected"})
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1
