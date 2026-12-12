"""Unit tests for EVIDENCE synthesis and contradiction mapping (PR 3.4)."""

from packages.evidence import (
    CorroborationStatus,
    EvidenceStance,
    SourceEvidenceRecord,
    synthesize_evidence,
)


def test_independent_corroboration_distinguished_from_repeated_reporting() -> None:
    records = [
        SourceEvidenceRecord(
            source_id="src-1",
            claim_id="c1",
            claim_text="Intervention A reduces latency by 20%.",
            topic="latency-reduction",
            stance=EvidenceStance.SUPPORTS,
            dataset_ids=["ds-alpha"],
        ),
        SourceEvidenceRecord(
            source_id="src-2",
            claim_id="c2",
            claim_text="Intervention A lowers latency by 18% in independent cohort.",
            topic="latency-reduction",
            stance=EvidenceStance.SUPPORTS,
            dataset_ids=["ds-beta"],
        ),
    ]

    result = synthesize_evidence(records)
    assert result.total_claims == 2
    assert result.independent_corroboration_topics == 1
    assert result.repeated_reporting_only_topics == 0

    topic = result.topics[0]
    assert topic.corroboration_status == CorroborationStatus.INDEPENDENTLY_CORROBORATED
    assert topic.independent_supporting_groups == 2
    assert topic.repeated_reporting_count == 0
    assert topic.duplicated_datasets == []
    assert topic.dependent_citations == []


def test_duplicated_dataset_detected_as_repeated_reporting() -> None:
    records = [
        SourceEvidenceRecord(
            source_id="src-1",
            claim_id="c1",
            claim_text="Dataset X shows 15% improvement.",
            topic="accuracy-gain",
            stance=EvidenceStance.SUPPORTS,
            dataset_ids=["ds-shared"],
        ),
        SourceEvidenceRecord(
            source_id="src-2",
            claim_id="c2",
            claim_text="Re-analysis of Dataset X confirms 15% improvement.",
            topic="accuracy-gain",
            stance=EvidenceStance.SUPPORTS,
            dataset_ids=["ds-shared"],
        ),
    ]

    result = synthesize_evidence(records)
    assert result.independent_corroboration_topics == 0
    assert result.repeated_reporting_only_topics == 1

    topic = result.topics[0]
    assert topic.corroboration_status == CorroborationStatus.REPEATED_REPORTING_ONLY
    assert topic.independent_supporting_groups == 1
    assert topic.repeated_reporting_count == 1
    assert len(topic.duplicated_datasets) == 1
    assert topic.duplicated_datasets[0].dataset_id == "ds-shared"
    assert topic.duplicated_datasets[0].source_ids == ["src-1", "src-2"]


def test_dependent_citations_collapse_into_single_group() -> None:
    records = [
        SourceEvidenceRecord(
            source_id="src-primary",
            claim_id="c1",
            claim_text="Primary study finds effect E.",
            topic="effect-e",
            stance=EvidenceStance.SUPPORTS,
        ),
        SourceEvidenceRecord(
            source_id="src-review",
            claim_id="c2",
            claim_text="Review article reports effect E.",
            topic="effect-e",
            stance=EvidenceStance.SUPPORTS,
            cited_source_ids=["src-primary"],
        ),
        SourceEvidenceRecord(
            source_id="src-blog",
            claim_id="c3",
            claim_text="Summary cites review article on effect E.",
            topic="effect-e",
            stance=EvidenceStance.SUPPORTS,
            cited_source_ids=["src-review"],
        ),
    ]

    result = synthesize_evidence(records)
    topic = result.topics[0]
    assert topic.corroboration_status == CorroborationStatus.REPEATED_REPORTING_ONLY
    assert topic.independent_supporting_groups == 1
    assert topic.repeated_reporting_count == 2
    assert len(topic.dependent_citations) == 2


def test_contradictory_findings_are_preserved() -> None:
    records = [
        SourceEvidenceRecord(
            source_id="src-1",
            claim_id="c1",
            claim_text="Treatment T improves survival.",
            topic="treatment-t",
            stance=EvidenceStance.SUPPORTS,
            dataset_ids=["ds-1"],
        ),
        SourceEvidenceRecord(
            source_id="src-2",
            claim_id="c2",
            claim_text="Treatment T shows no survival benefit and higher toxicity.",
            topic="treatment-t",
            stance=EvidenceStance.REFUTES,
            dataset_ids=["ds-2"],
        ),
    ]

    result = synthesize_evidence(records)
    assert result.total_contradictions == 1
    topic = result.topics[0]
    assert topic.corroboration_status == CorroborationStatus.CONTRADICTED
    assert topic.independent_supporting_groups == 1
    assert topic.independent_refuting_groups == 1
    assert len(topic.contradictions) == 1
    contradiction = topic.contradictions[0]
    assert contradiction.supporting_claim_ids == ["c1"]
    assert contradiction.refuting_claim_ids == ["c2"]
    assert contradiction.supporting_source_ids == ["src-1"]
    assert contradiction.refuting_source_ids == ["src-2"]
