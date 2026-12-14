"""Unit tests for Problem Explorer (PR 19.3)."""

import pytest

from packages.foundry_ui.problem_explorer import (
    AffectedGroup,
    EvidenceStatus,
    ExistingSolution,
    ProblemDossier,
    ProblemExplorerService,
    SeverityLevel,
    ValidationState,
)


def _sample_dossier(problem_id: str = "prob-1", domain: str = "healthcare") -> ProblemDossier:
    return ProblemDossier(
        problem_id=problem_id,
        title="Delayed Rural Triage",
        summary="Rural clinics lack rapid triage tooling for acute respiratory cases.",
        domain=domain,
        uncertainty_notes=["Sample size limited to 3 regional clinics"],
        evidence_refs=["ev-101"],
    )


def test_register_get_and_list_dossiers() -> None:
    svc = ProblemExplorerService()
    d1 = _sample_dossier("prob-1", "healthcare")
    d2 = ProblemDossier(
        problem_id="prob-2",
        title="Grid Voltage Sag",
        summary="Distribution feeders experience sag during peak EV charging.",
        domain="energy",
        validation_state=ValidationState.VALIDATED,
        confidence_score=0.9,
    )
    svc.register_dossier(d1)
    svc.register_dossier(d2)

    assert svc.get_dossier("prob-1") is not None
    assert svc.get_dossier("missing") is None
    assert len(svc.list_dossiers()) == 2
    assert [d.problem_id for d in svc.list_dossiers(domain="energy")] == ["prob-2"]
    assert [
        d.problem_id for d in svc.list_dossiers(validation_state=ValidationState.UNVALIDATED)
    ] == ["prob-1"]


def test_add_affected_group_and_existing_solution() -> None:
    svc = ProblemExplorerService()
    svc.register_dossier(_sample_dossier())

    group = AffectedGroup(
        group_id="grp-1",
        name="Rural Clinic Nurses",
        estimated_size=1200,
        impact_severity=SeverityLevel.HIGH,
        evidence_status=EvidenceStatus.OBSERVED,
        geographic_scope="Appalachia",
    )
    solution = ExistingSolution(
        solution_id="sol-1",
        name="Manual Paper Triage",
        maturity_level="L3",
        effectiveness_score=0.45,
        limitations=["Slow handoff", "No offline sync"],
        evidence_status=EvidenceStatus.OBSERVED,
    )

    svc.add_affected_group("prob-1", group)
    updated = svc.add_existing_solution("prob-1", solution)

    assert len(updated.affected_groups) == 1
    assert updated.affected_groups[0].impact_severity == SeverityLevel.HIGH
    assert len(updated.existing_solutions) == 1
    assert updated.existing_solutions[0].effectiveness_score == 0.45


def test_update_validation_state_and_summarize() -> None:
    svc = ProblemExplorerService()
    svc.register_dossier(_sample_dossier())

    updated = svc.update_validation_state(
        "prob-1",
        ValidationState.PARTIALLY_VALIDATED,
        0.65,
        uncertainty_notes=["Awaiting Q3 clinic audit"],
    )
    assert updated.validation_state == ValidationState.PARTIALLY_VALIDATED
    assert updated.confidence_score == 0.65
    assert updated.uncertainty_notes == ["Awaiting Q3 clinic audit"]

    summary = svc.summarize_dossier("prob-1")
    assert summary["validation_state"] == "partially_validated"
    assert summary["has_evidence"] is True
    assert summary["uncertainty_count"] == 1


def test_error_handling_for_missing_dossier_and_invalid_confidence() -> None:
    svc = ProblemExplorerService()
    with pytest.raises(KeyError):
        svc.summarize_dossier("does-not-exist")

    svc.register_dossier(_sample_dossier())
    with pytest.raises(ValueError):
        svc.update_validation_state("prob-1", ValidationState.VALIDATED, 1.5)
