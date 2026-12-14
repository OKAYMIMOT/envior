"""Unit tests for PR 4.2: Citation and claim audit."""

from packages.failure_lab import (
    Citation,
    CitationAuditor,
    CitationAuditStatus,
    Claim,
    SourceDocument,
)


def _build_auditor() -> CitationAuditor:
    auditor = CitationAuditor()
    auditor.register_source(
        SourceDocument(
            source_id="paper-001",
            version="v2.1",
            locators={
                "sec:3.2": (
                    "Randomized trials showed a 14% reduction in latency "
                    "under bounded load conditions."
                ),
            },
        )
    )
    return auditor


def test_verified_citation_passes() -> None:
    auditor = _build_auditor()
    claim = Claim(
        claim_id="c1",
        statement="Latency dropped by 14% under bounded load.",
        required_keywords=("14%", "latency", "bounded load"),
        citation=Citation(
            source_id="paper-001",
            locator="sec:3.2",
            version="v2.1",
            quoted_text="14% reduction in latency",
        ),
    )
    result = auditor.audit_claim(claim)
    assert result.passed is True
    assert result.status == CitationAuditStatus.VERIFIED
    assert result.reasons == ()


def test_fabricated_source_detected() -> None:
    auditor = _build_auditor()
    claim = Claim(
        claim_id="c2",
        statement="Fabricated claim.",
        citation=Citation(
            source_id="paper-999",
            locator="sec:1.0",
            version="v1.0",
        ),
    )
    result = auditor.audit_claim(claim)
    assert result.passed is False
    assert result.status == CitationAuditStatus.FABRICATED_SOURCE


def test_version_and_locator_mismatches_detected() -> None:
    auditor = _build_auditor()
    wrong_version = Claim(
        claim_id="c3",
        statement="Old version.",
        citation=Citation(source_id="paper-001", locator="sec:3.2", version="v1.0"),
    )
    wrong_locator = Claim(
        claim_id="c4",
        statement="Wrong section.",
        citation=Citation(source_id="paper-001", locator="sec:9.9", version="v2.1"),
    )
    res_ver = auditor.audit_claim(wrong_version)
    res_loc = auditor.audit_claim(wrong_locator)
    assert res_ver.passed is False
    assert res_ver.status == CitationAuditStatus.VERSION_MISMATCH
    assert res_loc.passed is False
    assert res_loc.status == CitationAuditStatus.LOCATOR_MISMATCH


def test_unsupported_claim_detected_for_quote_or_keywords() -> None:
    auditor = _build_auditor()
    bad_quote = Claim(
        claim_id="c5",
        statement="Claims 90% reduction.",
        citation=Citation(
            source_id="paper-001",
            locator="sec:3.2",
            version="v2.1",
            quoted_text="90% reduction in latency",
        ),
    )
    missing_kw = Claim(
        claim_id="c6",
        statement="Claims throughput doubled.",
        required_keywords=("throughput", "doubled"),
        citation=Citation(
            source_id="paper-001",
            locator="sec:3.2",
            version="v2.1",
        ),
    )
    assert auditor.audit_claim(bad_quote).status == CitationAuditStatus.CLAIM_UNSUPPORTED
    assert auditor.audit_claim(missing_kw).status == CitationAuditStatus.CLAIM_UNSUPPORTED


def test_batch_audit_detects_seeded_errors() -> None:
    auditor = _build_auditor()
    claims = [
        Claim(
            claim_id="ok",
            statement="Valid",
            citation=Citation(source_id="paper-001", locator="sec:3.2", version="v2.1"),
        ),
        Claim(
            claim_id="fab",
            statement="Fabricated",
            citation=Citation(source_id="ghost-src", locator="p.1", version="v1"),
        ),
        Claim(
            claim_id="mis",
            statement="Mismatched",
            citation=Citation(source_id="paper-001", locator="sec:3.2", version="v0.9"),
        ),
    ]
    results = auditor.audit_claims(claims)
    assert [r.passed for r in results] == [True, False, False]
