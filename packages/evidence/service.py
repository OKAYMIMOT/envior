"""EVIDENCE standalone service for reproducible research reviews (PR 3.1)."""

from __future__ import annotations

import hashlib
import json

from packages.evidence.methodology import (
    DEFAULT_DOMAIN_GRADING_RULES,
    CandidateSource,
    DomainGradingRule,
    GradedEvidence,
    InclusionExclusionCriteria,
    ResearchProtocol,
    ReviewOutput,
    ReviewStage,
    ScreeningDecision,
    evaluate_source_inclusion,
    grade_source_evidence,
)


class EvidenceService:
    """Service executing reproducible literature/document review workflows."""

    def create_protocol(
        self,
        protocol_id: str,
        title: str,
        research_question: str,
        domain: str = "general",
        search_strategy: str = "",
        criteria: InclusionExclusionCriteria | None = None,
        grading_rules: dict[str, DomainGradingRule] | None = None,
        version: str = "1.0.0",
    ) -> ResearchProtocol:
        """Create a reproducible research protocol."""
        return ResearchProtocol(
            protocol_id=protocol_id,
            title=title,
            research_question=research_question,
            domain=domain,
            search_strategy=search_strategy,
            criteria=criteria or InclusionExclusionCriteria(),
            grading_rules=grading_rules or dict(DEFAULT_DOMAIN_GRADING_RULES),
            version=version,
        )

    def run_review(
        self,
        protocol: ResearchProtocol,
        sources: list[CandidateSource],
    ) -> ReviewOutput:
        """Execute screening, inclusion/exclusion, and evidence grading."""
        ordered_sources = sorted(sources, key=lambda s: s.source_id)
        included_decisions: list[ScreeningDecision] = []
        excluded_decisions: list[ScreeningDecision] = []
        graded_evidence: list[GradedEvidence] = []

        for source in ordered_sources:
            decision = evaluate_source_inclusion(source, protocol.criteria)
            if decision.included:
                included_decisions.append(decision)
                graded = grade_source_evidence(source, protocol.grading_rules)
                graded_evidence.append(graded)
            else:
                excluded_decisions.append(decision)

        hash_payload = {
            "protocol_id": protocol.protocol_id,
            "protocol_version": protocol.version,
            "included": [d.model_dump() for d in included_decisions],
            "excluded": [d.model_dump() for d in excluded_decisions],
            "graded": [g.model_dump() for g in graded_evidence],
        }
        reproducible_hash = hashlib.sha256(
            json.dumps(hash_payload, sort_keys=True).encode("utf-8")
        ).hexdigest()

        return ReviewOutput(
            protocol_id=protocol.protocol_id,
            protocol_version=protocol.version,
            stage=ReviewStage.EVIDENCE_GRADING,
            total_screened=len(ordered_sources),
            included_sources=included_decisions,
            excluded_sources=excluded_decisions,
            graded_evidence=graded_evidence,
            reproducible_hash=reproducible_hash,
        )
