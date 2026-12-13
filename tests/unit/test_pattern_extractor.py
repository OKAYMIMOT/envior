"""Unit tests for PR 5.2 — Mechanism extraction."""

import pytest
from pydantic import ValidationError

from packages.pattern import (
    Constraint,
    ConstraintType,
    EvidenceRecord,
    FeedbackLoop,
    FeedbackPolarity,
    MechanismExtractor,
    ProcessStep,
)


def _research_record() -> EvidenceRecord:
    return EvidenceRecord(
        record_id="rec-res-001",
        source_type="Research",
        domain="epidemiology",
        title="Contact Tracing Delay Attenuation",
        citation_ref="doi:10.1000/trace-2025",
        observed_facts=[
            "Tracing delays above 48 hours reduced secondary case isolation by 42%.",
            "Digital exposure notifications cut median notification lag from 36h to 4h.",
        ],
        process_observations=[
            ProcessStep(
                step_id="p1",
                name="Detect Index Case",
                description="Diagnostic test confirms positive case.",
                actors=["clinic"],
                inputs=["sample"],
                outputs=["positive_report"],
            ),
            ProcessStep(
                step_id="p2",
                name="Notify Contacts",
                description="System alerts exposed contacts to quarantine.",
                actors=["health_agency"],
                inputs=["positive_report"],
                outputs=["quarantine_action"],
            ),
        ],
        constraint_observations=[
            Constraint(
                constraint_id="c1",
                name="Serial Interval Window",
                constraint_type=ConstraintType.PHYSICAL,
                rule="notification_delay < serial_interval",
            )
        ],
        feedback_observations=[
            FeedbackLoop(
                loop_id="f1",
                name="Transmission Suppression Loop",
                polarity=FeedbackPolarity.BALANCING,
                variables=["notification_delay", "secondary_infections"],
                description="Faster notification reduces onward transmission.",
            )
        ],
        confidence_limitations=[
            "Observational cohort from urban clinics only; rural adherence not measured.",
            "Self-reported quarantine compliance may overestimate actual isolation.",
        ],
    )


def _operational_record() -> EvidenceRecord:
    return EvidenceRecord(
        record_id="rec-ops-002",
        source_type="operational",
        domain="distributed_systems",
        title="Queue Backpressure Shedding",
        citation_ref="incident://2026-04-11/outage-77",
        observed_facts=[
            "Unbounded retry storms tripled p99 latency within 90 seconds.",
            "Enabling token-bucket admission control stabilized p99 latency under 120ms.",
        ],
        process_observations=[
            ProcessStep(
                step_id="p1",
                name="Admit Request",
                description="Ingress gateway checks token bucket before forwarding.",
                actors=["gateway"],
                inputs=["request", "tokens"],
                outputs=["admitted_request"],
            )
        ],
        confidence_limitations=[
            "Single-region incident telemetry; multi-region failover not tested.",
        ],
    )


def test_extract_separates_observed_from_inferred_and_links_evidence() -> None:
    extractor = MechanismExtractor()
    record = _research_record()

    extracted = extractor.extract(
        record,
        abstraction_name="Delay-bounded balancing control",
        inferred_assumptions=["Contact graph is observable within 24h"],
        boundary_conditions=["Serial interval > 2 days"],
        confidence_score=0.78,
    )

    # Observed mechanism is grounded in the evidence record
    assert extracted.observed.evidence_record_id == "rec-res-001"
    assert extracted.observed.citation_ref == "doi:10.1000/trace-2025"
    assert extracted.observed.source_type == "research"
    assert len(extracted.observed.observed_facts) == 2
    assert extracted.observed.mechanism.domain == "epidemiology"
    assert len(extracted.observed.mechanism.processes) == 2

    # Inferred abstraction is separated from observed mechanism
    assert extracted.inferred.structural_pattern == "Delay-bounded balancing control"
    assert extracted.inferred.structural_signature["process_count"] == 2
    assert extracted.inferred.structural_signature["feedback_polarities"] == ["balancing"]
    assert extracted.inferred.inferred_assumptions == ["Contact graph is observable within 24h"]
    assert extracted.inferred.boundary_conditions == ["Serial interval > 2 days"]
    assert extracted.inferred.confidence_score == pytest.approx(0.78)

    # Acceptance: every extracted mechanism links to evidence and confidence limitations
    assert extracted.evidence_links == ["doi:10.1000/trace-2025"]
    assert len(extracted.confidence_limitations) == 2
    assert extracted.inferred.confidence_limitations == extracted.confidence_limitations


def test_extract_batch_processes_research_and_operational_records() -> None:
    extractor = MechanismExtractor()
    results = extractor.extract_batch([_research_record(), _operational_record()])

    assert len(results) == 2
    assert results[0].observed.source_type == "research"
    assert results[1].observed.source_type == "operational"
    assert all(len(item.evidence_links) >= 1 for item in results)
    assert all(len(item.confidence_limitations) >= 1 for item in results)


def test_evidence_record_requires_citation_and_confidence_limitations() -> None:
    with pytest.raises(ValidationError):
        EvidenceRecord(
            record_id="rec-bad-1",
            source_type="operational",
            domain="ops",
            title="Missing limitations",
            citation_ref="incident://1",
            observed_facts=["Something happened"],
            process_observations=[
                ProcessStep(
                    step_id="p1",
                    name="Step",
                    description="Desc",
                )
            ],
            confidence_limitations=[],
        )

    with pytest.raises(ValidationError):
        EvidenceRecord(
            record_id="rec-bad-2",
            source_type="operational",
            domain="ops",
            title="Missing citation",
            citation_ref="",
            observed_facts=["Something happened"],
            process_observations=[
                ProcessStep(
                    step_id="p1",
                    name="Step",
                    description="Desc",
                )
            ],
            confidence_limitations=["Limited sample"],
        )
