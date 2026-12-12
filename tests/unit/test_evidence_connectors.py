"""Unit tests for EVIDENCE literature and public-record connectors (PR 3.2)."""

from __future__ import annotations

from typing import Any

import pytest

from packages.evidence import (
    AccessPolicy,
    ArxivConnector,
    ConnectorRegistry,
    EvidenceService,
    FederalRegisterConnector,
    PubMedConnector,
    SecEdgarConnector,
)


def _fixture_transport(connector_name: str, query: str, limit: int) -> list[dict[str, Any]]:
    fixtures: dict[str, list[dict[str, Any]]] = {
        "arxiv": [
            {
                "raw_id": "2501.00001",
                "title": "Reproducible Evidence Synthesis",
                "authors": ["A. Researcher"],
                "published_year": 2025,
                "abstract": f"Study on {query}",
                "source_url": "https://arxiv.org/abs/2501.00001",
                "license": "CC-BY-4.0",
            }
        ],
        "pubmed": [
            {
                "raw_id": "PMID12345",
                "title": "Clinical Trial Outcomes",
                "authors": ["B. Clinician"],
                "published_year": 2024,
                "abstract": f"Biomedical evidence for {query}",
                "source_url": "https://pubmed.ncbi.nlm.nih.gov/12345/",
                "license": "Public Domain",
            }
        ],
        "federal_register": [
            {
                "raw_id": "FR-2025-001",
                "title": "Federal AI Safety Notice",
                "authors": ["NIST"],
                "published_year": 2025,
                "abstract": f"Public record on {query}",
                "source_url": "https://www.federalregister.gov/d/2025-001",
                "license": "US-Gov-Public-Domain",
            }
        ],
        "sec_edgar": [
            {
                "raw_id": "0000320193-25-000001",
                "title": "10-K Risk Disclosures",
                "authors": ["SEC"],
                "published_year": 2025,
                "abstract": f"Filing for {query}",
                "source_url": "https://www.sec.gov/Archives/edgar/data/320193",
                "license": "US-Gov-Public-Domain",
            }
        ],
    }
    return fixtures.get(connector_name, [])[:limit]


def test_connectors_fetch_with_provenance_and_bridge_to_review() -> None:
    registry = ConnectorRegistry()
    registry.register(ArxivConnector(transport=_fixture_transport))
    registry.register(PubMedConnector(transport=_fixture_transport))
    registry.register(FederalRegisterConnector(transport=_fixture_transport))
    registry.register(SecEdgarConnector(transport=_fixture_transport))

    assert registry.list_connectors() == [
        "arxiv",
        "federal_register",
        "pubmed",
        "sec_edgar",
    ]

    results = registry.search_all(query="evidence grading", limit=5)
    assert len(results) == 4
    assert all(r.success for r in results)

    candidates = []
    for res in results:
        assert len(res.records) == 1
        rec = res.records[0]
        assert rec.provenance.connector_name == res.connector_name
        assert rec.provenance.content_hash
        assert rec.provenance.fetched_at
        assert rec.provenance.terms_url
        candidates.append(rec.to_candidate_source())

    service = EvidenceService()
    protocol = service.create_protocol(
        protocol_id="proto-3-2",
        title="Connector Bridge Review",
        research_question="Can connectors feed EVIDENCE review?",
    )
    review = service.run_review(protocol=protocol, sources=candidates)
    assert review.total_screened == 4
    assert len(review.included_sources) == 4


def test_policy_enforces_terms_robots_rate_limit_and_licensing() -> None:
    # 1. Terms not accepted
    c_terms = ArxivConnector(
        policy=AccessPolicy(terms_accepted=False),
        transport=_fixture_transport,
    )
    res_terms = c_terms.fetch("test")
    assert not res_terms.success
    assert res_terms.failures[0].error_code == "terms_not_accepted"

    # 2. Robots disallowed path
    c_robots = ArxivConnector(
        policy=AccessPolicy(disallowed_paths=["/api"]),
        transport=_fixture_transport,
    )
    res_robots = c_robots.fetch("test")
    assert not res_robots.success
    assert res_robots.failures[0].error_code == "robots_disallowed"

    # 3. Rate limit exceeded
    c_rate = PubMedConnector(
        policy=AccessPolicy(max_requests_per_run=1),
        transport=_fixture_transport,
    )
    assert c_rate.fetch("first").success
    res_rate = c_rate.fetch("second")
    assert not res_rate.success
    assert res_rate.failures[0].error_code == "rate_limit_exceeded"
    assert res_rate.failures[0].retryable is True

    # 4. License restriction
    def proprietary_transport(_name: str, _q: str, _l: int) -> list[dict[str, Any]]:
        return [{"raw_id": "1", "title": "Closed Paper", "license": "All-Rights-Reserved"}]

    c_lic = ArxivConnector(
        policy=AccessPolicy(require_open_license=True),
        transport=proprietary_transport,
    )
    res_lic = c_lic.fetch("test")
    assert not res_lic.success
    assert res_lic.records == []
    assert res_lic.failures[0].error_code == "license_restricted"


def test_connector_failure_reporting_for_access_and_timeout() -> None:
    def denied_transport(_name: str, _q: str, _l: int) -> list[dict[str, Any]]:
        raise PermissionError("403 Forbidden")

    def timeout_transport(_name: str, _q: str, _l: int) -> list[dict[str, Any]]:
        raise TimeoutError("Read timed out")

    c_denied = SecEdgarConnector(transport=denied_transport)
    res_denied = c_denied.fetch("10-K")
    assert not res_denied.success
    assert res_denied.failures[0].error_code == "access_restricted"
    assert res_denied.failures[0].retryable is False

    c_timeout = FederalRegisterConnector(transport=timeout_transport)
    res_timeout = c_timeout.fetch("AI")
    assert not res_timeout.success
    assert res_timeout.failures[0].error_code == "network_timeout"
    assert res_timeout.failures[0].retryable is True

    with pytest.raises(KeyError):
        ConnectorRegistry().get("missing")
