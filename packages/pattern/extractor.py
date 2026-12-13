"""Mechanism extraction from evidence-backed records (PR 5.2)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from packages.pattern.mechanism import (
    Constraint,
    FeedbackLoop,
    Incentive,
    MechanismRepresentation,
    ProcessStep,
    ResourceFlow,
    SystemDynamic,
)


class EvidenceRecord(BaseModel):
    """An evidence-backed research or operational record for mechanism extraction."""

    model_config = ConfigDict(extra="forbid")

    record_id: str = Field(..., min_length=1)
    source_type: str = Field(..., min_length=1)
    domain: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    citation_ref: str = Field(..., min_length=1)
    observed_facts: list[str] = Field(..., min_length=1)
    process_observations: list[ProcessStep] = Field(..., min_length=1)
    constraint_observations: list[Constraint] = Field(default_factory=list)
    feedback_observations: list[FeedbackLoop] = Field(default_factory=list)
    incentive_observations: list[Incentive] = Field(default_factory=list)
    resource_flow_observations: list[ResourceFlow] = Field(default_factory=list)
    system_dynamic_observations: list[SystemDynamic] = Field(default_factory=list)
    confidence_limitations: list[str] = Field(..., min_length=1)

    @field_validator("source_type")
    @classmethod
    def _normalize_source_type(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not normalized:
            raise ValueError("source_type must not be empty")
        return normalized


class ObservedMechanism(BaseModel):
    """Observed mechanism components directly grounded in an evidence record."""

    model_config = ConfigDict(extra="forbid")

    evidence_record_id: str = Field(..., min_length=1)
    citation_ref: str = Field(..., min_length=1)
    source_type: str = Field(..., min_length=1)
    observed_facts: list[str] = Field(..., min_length=1)
    mechanism: MechanismRepresentation


class InferredAbstraction(BaseModel):
    """Inferred domain-agnostic abstraction separated from observed mechanism."""

    model_config = ConfigDict(extra="forbid")

    abstraction_id: str = Field(..., min_length=1)
    structural_pattern: str = Field(..., min_length=1)
    structural_signature: dict[str, Any]
    inferred_assumptions: list[str] = Field(default_factory=list)
    boundary_conditions: list[str] = Field(default_factory=list)
    confidence_score: float = Field(..., ge=0.0, le=1.0)
    confidence_limitations: list[str] = Field(..., min_length=1)


class ExtractedMechanism(BaseModel):
    """Extracted mechanism with explicit observed/inferred separation and evidence links."""

    model_config = ConfigDict(extra="forbid")

    extraction_id: str = Field(..., min_length=1)
    observed: ObservedMechanism
    inferred: InferredAbstraction
    evidence_links: list[str] = Field(..., min_length=1)
    confidence_limitations: list[str] = Field(..., min_length=1)
    extracted_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class MechanismExtractor:
    """Extracts structured mechanisms from evidence-backed research and operational records."""

    def extract(
        self,
        record: EvidenceRecord,
        *,
        abstraction_name: str | None = None,
        inferred_assumptions: list[str] | None = None,
        boundary_conditions: list[str] | None = None,
        confidence_score: float = 0.7,
    ) -> ExtractedMechanism:
        """Extract an ObservedMechanism and InferredAbstraction from an EvidenceRecord."""
        mechanism = MechanismRepresentation(
            mechanism_id=f"mech-{record.record_id}",
            name=record.title,
            domain=record.domain,
            summary="; ".join(record.observed_facts),
            processes=record.process_observations,
            constraints=record.constraint_observations,
            feedback_loops=record.feedback_observations,
            incentives=record.incentive_observations,
            resource_flows=record.resource_flow_observations,
            system_dynamics=record.system_dynamic_observations,
            metadata={
                "source_type": record.source_type,
                "citation_ref": record.citation_ref,
                "record_id": record.record_id,
            },
        )

        observed = ObservedMechanism(
            evidence_record_id=record.record_id,
            citation_ref=record.citation_ref,
            source_type=record.source_type,
            observed_facts=list(record.observed_facts),
            mechanism=mechanism,
        )

        signature = mechanism.structural_signature()
        pattern_label = abstraction_name or (
            f"{signature['process_count']}-step / "
            f"{len(mechanism.feedback_loops)}-loop / "
            f"{len(mechanism.constraints)}-constraint mechanism"
        )

        inferred = InferredAbstraction(
            abstraction_id=f"abs-{record.record_id}",
            structural_pattern=pattern_label,
            structural_signature=signature,
            inferred_assumptions=list(inferred_assumptions or []),
            boundary_conditions=list(boundary_conditions or []),
            confidence_score=confidence_score,
            confidence_limitations=list(record.confidence_limitations),
        )

        return ExtractedMechanism(
            extraction_id=f"ext-{uuid4().hex[:12]}",
            observed=observed,
            inferred=inferred,
            evidence_links=[record.citation_ref],
            confidence_limitations=list(record.confidence_limitations),
        )

    def extract_batch(self, records: list[EvidenceRecord]) -> list[ExtractedMechanism]:
        """Extract mechanisms from a batch of evidence records."""
        return [self.extract(record) for record in records]
