"""Unit tests for PR 1.4 — Evidence ledger."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from packages.discovery_contracts.models import ClaimStatus
from packages.evidence.ledger import (
    EvidenceLedger,
    EvidenceLedgerEntry,
    MissingProvenanceError,
    ReviewStatus,
)


def _make_entry(**overrides) -> EvidenceLedgerEntry:
    defaults = {
        "source_id": "src_001",
        "source_link": "https://example.org/paper.pdf",
        "excerpt": "Recovery efficiency reached 92% under controlled pH.",
        "location": "p.4, para 2",
        "extraction_method": "deterministic_parser",
        "confidence": 0.88,
        "limitations": ["Small sample size (n=12)"],
    }
    defaults.update(overrides)
    return EvidenceLedgerEntry(**defaults)


def test_record_and_trace_supporting_and_contradicting_evidence() -> None:
    ledger = EvidenceLedger()
    supporting = ledger.record_evidence(_make_entry(evidence_id="ev_sup"))
    contradicting = ledger.record_evidence(
        _make_entry(
            evidence_id="ev_con",
            source_id="src_002",
            source_link="https://example.org/replication.pdf",
            excerpt="Replication achieved only 64% recovery efficiency.",
            location="Table 1, row 3",
            confidence=0.75,
        )
    )

    claim = ledger.record_claim(
        statement="Controlled pH improves recovery efficiency above 85%.",
        supporting_evidence_ids=[supporting.evidence_id],
        contradicting_evidence_ids=[contradicting.evidence_id],
        confidence=0.72,
        uncertainty_note="Replication study reported lower yield.",
        status=ClaimStatus.CONTESTED,
    )

    trace = ledger.trace_claim(claim.claim_id)
    assert trace.claim.claim_id == claim.claim_id
    assert [e.evidence_id for e in trace.supporting_evidence] == ["ev_sup"]
    assert [e.evidence_id for e in trace.contradicting_evidence] == ["ev_con"]
    assert trace.claim.to_claim().evidence_ids == ["ev_sup"]


@pytest.mark.parametrize(
    "field",
    ["source_id", "source_link", "excerpt", "location", "extraction_method"],
)
def test_missing_provenance_is_rejected(field: str) -> None:
    with pytest.raises(ValidationError, match="Missing required provenance field"):
        _make_entry(**{field: "   "})


def test_claim_without_supporting_or_unknown_evidence_is_rejected() -> None:
    ledger = EvidenceLedger()
    with pytest.raises(MissingProvenanceError):
        ledger.record_claim(
            statement="Unsupported claim should fail.",
            supporting_evidence_ids=[],
        )

    with pytest.raises(MissingProvenanceError):
        ledger.record_claim(
            statement="Claim with unknown evidence should fail.",
            supporting_evidence_ids=["ev_missing"],
        )


def test_review_status_update_and_filtering() -> None:
    ledger = EvidenceLedger()
    ev1 = ledger.record_evidence(_make_entry(evidence_id="ev_1", source_id="src_a"))
    ledger.record_evidence(_make_entry(evidence_id="ev_2", source_id="src_b"))

    updated = ledger.update_review_status(ev1.evidence_id, ReviewStatus.APPROVED)
    assert updated.review_status == ReviewStatus.APPROVED

    approved = ledger.list_evidence(review_status=ReviewStatus.APPROVED)
    assert [e.evidence_id for e in approved] == ["ev_1"]

    by_source = ledger.list_evidence(source_id="src_b")
    assert [e.evidence_id for e in by_source] == ["ev_2"]


def test_evidence_item_round_trip() -> None:
    entry = _make_entry(evidence_id="ev_rt")
    item = entry.to_evidence_item()
    restored = EvidenceLedgerEntry.from_evidence_item(
        item,
        source_link=entry.source_link,
        review_status=ReviewStatus.APPROVED,
    )
    assert restored.evidence_id == entry.evidence_id
    assert restored.source_link == entry.source_link
    assert restored.location == entry.location
    assert restored.review_status == ReviewStatus.APPROVED
