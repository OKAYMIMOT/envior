"""Unit tests for PR 5.2 — Pattern library."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from packages.pattern import (
    EvidenceRecord,
    MechanismRepresentation,
    PatternCondition,
    PatternExample,
    PatternLibrary,
    PatternLibraryEntry,
    ProcessStep,
    ProvenanceLink,
)


def _sample_mechanism(mechanism_id: str = "mech-1") -> MechanismRepresentation:
    return MechanismRepresentation(
        mechanism_id=mechanism_id,
        name="Circuit Breaker",
        domain="distributed_systems",
        summary="Trip fast on repeated downstream failures to prevent cascading overload.",
        processes=[
            ProcessStep(
                step_id="step-1",
                name="Monitor failures",
                description="Count consecutive downstream failures.",
            )
        ],
    )


def _sample_provenance(source_id: str = "src-1") -> ProvenanceLink:
    return ProvenanceLink(
        source_id=source_id,
        source_type="paper",
        reference_uri="https://example.org/circuit-breaker",
        commit_or_hash="abc1234",
    )


def test_add_and_retrieve_pattern_entry() -> None:
    library = PatternLibrary()
    entry = PatternLibraryEntry(
        entry_id="pat-cb-1",
        mechanism=_sample_mechanism(),
        examples=[
            PatternExample(
                example_id="ex-1",
                domain="microservices",
                summary="API gateway trips after 5 consecutive 5xx responses.",
                conditions_met=["cond-1"],
            )
        ],
        counterexamples=[
            PatternExample(
                example_id="cex-1",
                domain="batch_etl",
                summary="Circuit breaker caused unnecessary job aborts on transient bursts.",
                is_counterexample=True,
                conditions_violated=["cond-1"],
            )
        ],
        conditions=[
            PatternCondition(
                condition_id="cond-1",
                description="Downstream failures are correlated and sustained.",
                required=True,
                evidence_ids=["ev-1"],
            )
        ],
        evidence=[
            EvidenceRecord(
                record_id="ev-1",
                source_type="paper",
                domain="distributed_systems",
                title="Circuit Breaker Outage Study",
                citation_ref="https://example.org/circuit-breaker",
                observed_facts=["Tripping reduced tail latency by 80% during outage."],
                process_observations=[
                    ProcessStep(
                        step_id="obs-1",
                        name="Gateway trip",
                        description="Gateway tripped after 5 consecutive 5xx responses.",
                    )
                ],
                confidence_limitations=["Single production cluster observation."],
            )
        ],
        provenance=[_sample_provenance()],
    )

    stored = library.add_entry(entry)
    assert stored.version == 1
    assert stored.parent_version is None
    assert library.get_entry("pat-cb-1") == stored
    assert len(library.list_entries()) == 1


def test_versioning_on_update() -> None:
    library = PatternLibrary()
    entry = PatternLibraryEntry(
        entry_id="pat-cb-2",
        mechanism=_sample_mechanism("mech-2"),
        provenance=[_sample_provenance("src-2")],
    )
    v1 = library.add_entry(entry)
    v2 = library.update_entry(
        "pat-cb-2",
        conditions=[
            PatternCondition(
                condition_id="cond-2",
                description="Fallback response is available.",
                required=True,
            )
        ],
    )

    assert v1.version == 1
    assert v2.version == 2
    assert v2.parent_version == 1
    assert library.list_versions("pat-cb-2") == [1, 2]
    assert library.get_entry("pat-cb-2", version=1).conditions == []
    assert len(library.get_entry("pat-cb-2").conditions) == 1


def test_provenance_required() -> None:
    with pytest.raises(ValidationError):
        PatternLibraryEntry(
            entry_id="pat-no-prov",
            mechanism=_sample_mechanism(),
            provenance=[],
        )


def test_find_by_domain_and_errors() -> None:
    library = PatternLibrary()
    entry = PatternLibraryEntry(
        entry_id="pat-cb-3",
        mechanism=_sample_mechanism("mech-3"),
        examples=[
            PatternExample(
                example_id="ex-3",
                domain="fintech",
                summary="Payment gateway circuit breaker.",
            )
        ],
        provenance=[_sample_provenance("src-3")],
    )
    library.add_entry(entry)

    assert len(library.find_by_domain("fintech")) == 1
    assert library.find_by_domain("healthcare") == []

    with pytest.raises(ValueError):
        library.add_entry(entry)

    with pytest.raises(KeyError):
        library.get_entry("missing")

    with pytest.raises(KeyError):
        library.get_entry("pat-cb-3", version=99)
