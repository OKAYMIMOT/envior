"""PR 1.1 — Canonical research data models: validation, serialization, migration, and compatibility tests."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from packages.discovery_contracts.models import (
    SCHEMA_VERSION,
    SUPPORTED_SCHEMA_VERSIONS,
    Claim,
    ClaimStatus,
    EngineeringRequest,
    EngineeringRequestStatus,
    EvidenceItem,
    ExperimentProtocol,
    Hypothesis,
    HypothesisStatus,
    Investigation,
    InvestigationStatus,
    LearningRecord,
    Opportunity,
    OpportunityStatus,
    Outcome,
    OutcomeStatus,
    Pattern,
    ProblemCandidate,
    ProblemStatus,
    Scenario,
    SourceRecord,
    UnknownSchemaVersionError,
    Workflow,
    WorkflowStatus,
    is_supported_schema_version,
    migrate_research_record,
)


def _sample_models() -> list[tuple[type, dict]]:
    """Return (model_cls, valid_kwargs) for all canonical research models."""
    return [
        (
            SourceRecord,
            {
                "source_uri": "https://example.org/paper.pdf",
                "source_type": "pdf",
                "content_hash": "sha256:12345678",
            },
        ),
        (
            EvidenceItem,
            {
                "source_id": "src-1",
                "excerpt": "Observed 30% latency drop.",
                "citation_locator": "p.4",
                "quality_score": 0.9,
            },
        ),
        (
            Claim,
            {
                "statement": "Caching reduces latency.",
                "evidence_ids": ["ev-1"],
                "confidence": 0.85,
                "uncertainty_note": "Tested on synthetic load only.",
                "status": ClaimStatus.PROPOSED,
            },
        ),
        (
            ProblemCandidate,
            {
                "title": "High tail latency",
                "description": "p99 latency exceeds 500ms under peak load.",
                "evidence_ids": ["ev-1"],
                "status": ProblemStatus.CANDIDATE,
            },
        ),
        (
            Hypothesis,
            {
                "problem_id": "prob-1",
                "statement": "Adding Redis cuts p99.",
                "assumptions": ["Read-heavy workload"],
                "predictions": ["p99 drops below 100ms"],
                "confidence": 0.8,
                "status": HypothesisStatus.DRAFT,
            },
        ),
        (
            ExperimentProtocol,
            {
                "hypothesis_id": "hyp-1",
                "baseline_metric": "p99_latency_ms",
                "success_criteria": ["p99 < 100ms"],
            },
        ),
        (
            Investigation,
            {
                "title": "Latency study",
                "problem_id": "prob-1",
                "status": InvestigationStatus.PLANNED,
            },
        ),
        (
            Workflow,
            {
                "name": "ingest-pipeline",
                "steps": ["fetch", "parse", "store"],
                "status": WorkflowStatus.DRAFT,
            },
        ),
        (
            Pattern,
            {
                "name": "Circuit Breaker",
                "description": "Fail fast on downstream errors to prevent cascading failures.",
                "evidence_ids": ["ev-1"],
                "confidence": 0.9,
            },
        ),
        (
            Scenario,
            {
                "title": "Traffic spike",
                "description": "10x load for 5 minutes.",
            },
        ),
        (
            Opportunity,
            {
                "title": "Edge caching",
                "problem_id": "prob-1",
                "description": "Cache static responses at the edge.",
                "expected_impact": "50% latency reduction",
                "confidence": 0.75,
                "status": OpportunityStatus.IDENTIFIED,
            },
        ),
        (
            EngineeringRequest,
            {
                "opportunity_id": "opp-1",
                "title": "Add cache layer",
                "specification": "Deploy Redis cache in front of read API.",
                "acceptance_criteria": ["p99 < 100ms"],
                "status": EngineeringRequestStatus.DRAFT,
            },
        ),
        (
            Outcome,
            {
                "subject_id": "req-1",
                "subject_type": "engineering_request",
                "summary": "Cache deployed and verified.",
                "status": OutcomeStatus.VERIFIED,
            },
        ),
        (
            LearningRecord,
            {
                "outcome_id": "out-1",
                "lesson": "Edge caching reduced p99 by 40%.",
                "actionable_recommendation": "Enable edge caching for all read endpoints.",
            },
        ),
    ]


@pytest.mark.parametrize(("model_cls", "kwargs"), _sample_models())
def test_canonical_models_validate_and_roundtrip_json(model_cls, kwargs):
    """All canonical research models validate, serialize to JSON, and round-trip cleanly."""
    instance = model_cls(**kwargs)
    assert instance.schema_version == SCHEMA_VERSION

    dumped = instance.model_dump()
    assert dumped["schema_version"] == SCHEMA_VERSION
    assert model_cls.model_validate(dumped) == instance

    json_str = instance.model_dump_json()
    assert model_cls.model_validate_json(json_str) == instance


def test_unknown_schema_version_fails_safely():
    """Unknown or unsupported schema_version raises UnknownSchemaVersionError."""
    assert is_supported_schema_version(SCHEMA_VERSION) is True
    assert is_supported_schema_version("99.0.0") is False
    assert SCHEMA_VERSION in SUPPORTED_SCHEMA_VERSIONS

    with pytest.raises(ValidationError, match="Unsupported schema_version"):
        SourceRecord(
            source_uri="https://example.org/a",
            source_type="web",
            content_hash="sha256:12345678",
            schema_version="99.0.0",
        )

    with pytest.raises(UnknownSchemaVersionError, match="Unsupported source schema_version"):
        migrate_research_record(
            {
                "source_uri": "https://example.org/a",
                "source_type": "web",
                "content_hash": "sha256:12345678",
                "schema_version": "0.0.1",
            },
            SourceRecord,
        )

    with pytest.raises(UnknownSchemaVersionError, match="Unsupported target schema_version"):
        migrate_research_record(
            {
                "source_uri": "https://example.org/a",
                "source_type": "web",
                "content_hash": "sha256:12345678",
                "schema_version": SCHEMA_VERSION,
            },
            SourceRecord,
            target_version="2.0.0",
        )


def test_migrate_research_record_succeeds_for_supported_version():
    """migrate_research_record validates and returns a typed model for supported versions."""
    payload = {
        "source_uri": "https://example.org/b",
        "source_type": "web",
        "content_hash": "sha256:abcdef12",
    }
    migrated = migrate_research_record(payload, SourceRecord, target_version=SCHEMA_VERSION)
    assert isinstance(migrated, SourceRecord)
    assert migrated.schema_version == SCHEMA_VERSION
    assert migrated.source_uri == "https://example.org/b"


def test_validation_rejects_invalid_constraints():
    """Field constraints (e.g. min_length) are enforced."""
    with pytest.raises(ValidationError):
        SourceRecord(source_uri="ab", source_type="web", content_hash="sha256:12345678")
