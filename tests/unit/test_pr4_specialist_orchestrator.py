"""PR 4: Integrated 7-Specialist Discovery Orchestrator tests."""

from __future__ import annotations

from packages.network_orchestration.specialist_orchestrator import (
    IntegratedSpecialistOrchestrator,
    SpecialistContribution,
    SpecialistSystem,
)


def test_orchestrator_runs_all_seven_specialists_and_preserves_disagreements() -> None:
    def ghost_caution(topic: str, _ctx: dict[str, object]) -> SpecialistContribution:
        return SpecialistContribution(
            system=SpecialistSystem.GHOST,
            responsibility="Investigate hidden dependencies and systemic failure points",
            findings=[f"Hidden regulatory dependency detected for {topic}"],
            evidence_refs=["ev-ghost-reg-01"],
            confidence=0.62,
            stance="caution",
        )

    orch = IntegratedSpecialistOrchestrator(handlers={SpecialistSystem.GHOST: ghost_caution})
    dossier = orch.run_investigation(
        "inv-pr4-001",
        "Regional Cold-Chain Telemetry",
        context={"seed_evidence_refs": ["ev-usda-2026"]},
    )

    assert len(dossier.contributions) == 7
    assert {c.system for c in dossier.contributions} == set(SpecialistSystem)
    assert "ev-usda-2026" in dossier.all_evidence_refs
    assert "ev-ghost-reg-01" in dossier.all_evidence_refs
    assert len(dossier.disagreements) == 1
    assert SpecialistSystem.GHOST in dossier.disagreements[0].opposing_systems
    assert 0.0 < dossier.aggregate_confidence <= 1.0
