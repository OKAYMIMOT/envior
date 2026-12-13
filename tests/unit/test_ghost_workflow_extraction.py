"""Unit tests for PR 4.1: Workflow extraction from evidence."""

import pytest
from pydantic import ValidationError

from packages.ghost.workflow_extraction import (
    EvidenceReference,
    ExtractedStep,
    UncertaintyNote,
    extract_workflow_from_evidence,
)


def test_extract_workflow_full_elements() -> None:
    evidence = [
        {
            "evidence_id": "ev-1",
            "source_id": "doc-intake",
            "excerpt": "Support agent logs ticket in Zendesk and routes to engineering.",
            "confidence": 0.9,
            "step": "Triage Ticket",
            "actor": "Support Agent",
            "inputs": ["Customer Email"],
            "outputs": ["Triaged Ticket"],
            "systems": ["Zendesk"],
            "decision": {
                "condition": "Is bug reproducible?",
                "outcomes": ["Escalate to Engineering", "Request Info"],
            },
            "handoff_to": "Investigate Bug",
            "handoff_artifact": "Triaged Ticket",
        },
        {
            "evidence_id": "ev-2",
            "source_id": "doc-eng",
            "excerpt": "Engineer reproduces issue in GitHub Issues.",
            "confidence": 0.85,
            "step": "Investigate Bug",
            "actor": "Backend Engineer",
            "inputs": ["Triaged Ticket"],
            "outputs": ["Root Cause Note"],
            "systems": ["GitHub Issues"],
        },
    ]

    result = extract_workflow_from_evidence("Bug Triage", evidence)

    assert result.workflow_name == "Bug Triage"
    assert len(result.actors) == 2
    assert len(result.systems) == 2
    assert len(result.steps) == 2
    assert len(result.handoffs) == 1
    assert len(result.decision_points) == 1
    assert result.unlinked_evidence_ids == []

    first_step = result.steps[0]
    assert first_step.evidence_refs[0].evidence_id == "ev-1"
    assert first_step.uncertainty.level == "low"
    assert first_step.inputs == ["Customer Email"]
    assert first_step.outputs == ["Triaged Ticket"]

    handoff = result.handoffs[0]
    assert handoff.from_step_id == "step_triage_ticket"
    assert handoff.to_step_id == "step_investigate_bug"
    assert handoff.artifact == "Triaged Ticket"
    assert handoff.uncertainty.level == "low"


def test_extract_workflow_uncertainty_and_unlinked_evidence() -> None:
    evidence = [
        {
            "evidence_id": "ev-10",
            "source_id": "notes",
            "excerpt": "Someone approves the request.",
            "confidence": 0.4,
            "step": "Approve Request",
        },
        {
            "evidence_id": "ev-11",
            "source_id": "notes",
            "excerpt": "General background note without a step.",
        },
    ]

    result = extract_workflow_from_evidence("Approval Flow", evidence)

    assert len(result.steps) == 1
    step = result.steps[0]
    assert step.uncertainty.level == "high"
    assert set(step.uncertainty.missing_details) == {"actor", "inputs", "outputs", "systems"}
    assert result.unlinked_evidence_ids == ["ev-11"]


def test_extracted_step_requires_evidence_ref() -> None:
    with pytest.raises(ValidationError):
        ExtractedStep(
            step_id="step_1",
            name="Orphan Step",
            evidence_refs=[],
            uncertainty=UncertaintyNote(level="high", reason="No evidence"),
        )


def test_evidence_reference_confidence_bounds() -> None:
    with pytest.raises(ValidationError):
        EvidenceReference(
            evidence_id="ev-bad",
            source_id="src-1",
            excerpt="bad",
            confidence=1.5,
        )
