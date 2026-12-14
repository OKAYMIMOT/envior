"""Integrated 7-Specialist Discovery Research Orchestrator (PR 4).

Connects FRONTIER, EVIDENCE, FAILURE_LAB, PATTERN, AFTERMATH, HUMANITY_ATLAS,
and GHOST into one coherent research pipeline that manages tasks, inputs,
outputs, evidence references, disagreements, and confidence scores.
"""

from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class SpecialistSystem(StrEnum):
    FRONTIER = "FRONTIER"
    EVIDENCE = "EVIDENCE"
    FAILURE_LAB = "FAILURE_LAB"
    PATTERN = "PATTERN"
    AFTERMATH = "AFTERMATH"
    HUMANITY_ATLAS = "HUMANITY_ATLAS"
    GHOST = "GHOST"


class SpecialistContribution(BaseModel):
    model_config = ConfigDict(frozen=True)

    system: SpecialistSystem
    responsibility: str
    findings: list[str] = Field(min_length=1)
    evidence_refs: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    stance: str = "support"  # support | caution | oppose
    metadata: dict[str, Any] = Field(default_factory=dict)


class SpecialistDisagreement(BaseModel):
    model_config = ConfigDict(frozen=True)

    topic: str
    supporting_systems: list[SpecialistSystem]
    opposing_systems: list[SpecialistSystem]
    resolution_note: str


class IntegratedResearchDossier(BaseModel):
    model_config = ConfigDict(frozen=True)

    investigation_id: str
    topic: str
    contributions: list[SpecialistContribution]
    all_evidence_refs: list[str]
    disagreements: list[SpecialistDisagreement]
    aggregate_confidence: float = Field(ge=0.0, le=1.0)
    consensus_summary: str


SpecialistHandler = Callable[[str, dict[str, Any]], SpecialistContribution]

_DEFAULT_RESPONSIBILITIES: dict[SpecialistSystem, str] = {
    SpecialistSystem.FRONTIER: "Explore emerging opportunities, technologies, and unresolved questions",
    SpecialistSystem.EVIDENCE: "Collect, rank, cross-check, and preserve supporting evidence",
    SpecialistSystem.FAILURE_LAB: "Identify failed approaches, bottlenecks, and recurring operational problems",
    SpecialistSystem.PATTERN: "Find repeated structures, inefficiencies, and reusable solution patterns",
    SpecialistSystem.AFTERMATH: "Examine consequences, downstream effects, and long-term implications",
    SpecialistSystem.HUMANITY_ATLAS: "Understand human needs, affected populations, and real-world impact",
    SpecialistSystem.GHOST: "Investigate hidden dependencies, overlooked constraints, and systemic failure points",
}


def _default_handler(system: SpecialistSystem) -> SpecialistHandler:
    resp = _DEFAULT_RESPONSIBILITIES[system]

    def _run(topic: str, context: dict[str, Any]) -> SpecialistContribution:
        ev_refs = list(context.get("seed_evidence_refs", [f"ev-{system.value.lower()}-1"]))
        return SpecialistContribution(
            system=system,
            responsibility=resp,
            findings=[f"{system.value} analysis completed for '{topic}' ({resp})."],
            evidence_refs=ev_refs,
            confidence=0.78,
            stance="support",
        )

    return _run


class IntegratedSpecialistOrchestrator:
    """Runs an investigation through all 7 Discovery specialists and synthesizes a dossier."""

    def __init__(
        self,
        handlers: dict[SpecialistSystem, SpecialistHandler] | None = None,
    ) -> None:
        self._handlers: dict[SpecialistSystem, SpecialistHandler] = {
            sys_id: (handlers or {}).get(sys_id, _default_handler(sys_id))
            for sys_id in SpecialistSystem
        }

    def run_investigation(
        self,
        investigation_id: str,
        topic: str,
        *,
        context: dict[str, Any] | None = None,
    ) -> IntegratedResearchDossier:
        shared_ctx: dict[str, Any] = dict(context or {})
        contributions: list[SpecialistContribution] = []
        evidence_set: list[str] = []

        for sys_id in SpecialistSystem:
            contrib = self._handlers[sys_id](topic, shared_ctx)
            contributions.append(contrib)
            for ref in contrib.evidence_refs:
                if ref not in evidence_set:
                    evidence_set.append(ref)
            shared_ctx[f"{sys_id.value.lower()}_findings"] = contrib.findings

        supporters = [c.system for c in contributions if c.stance == "support"]
        opposers = [c.system for c in contributions if c.stance in {"oppose", "caution"}]
        disagreements: list[SpecialistDisagreement] = []
        if supporters and opposers:
            disagreements.append(
                SpecialistDisagreement(
                    topic=topic,
                    supporting_systems=supporters,
                    opposing_systems=opposers,
                    resolution_note=(
                        "Disagreement preserved for human review and downstream opportunity validation."
                    ),
                )
            )

        avg_conf = round(sum(c.confidence for c in contributions) / len(contributions), 4)
        summary = (
            f"Synthesized {len(contributions)} specialist contributions across "
            f"{len(evidence_set)} evidence reference(s) with {len(disagreements)} disagreement(s)."
        )
        return IntegratedResearchDossier(
            investigation_id=investigation_id,
            topic=topic,
            contributions=contributions,
            all_evidence_refs=evidence_set,
            disagreements=disagreements,
            aggregate_confidence=avg_conf,
            consensus_summary=summary,
        )
