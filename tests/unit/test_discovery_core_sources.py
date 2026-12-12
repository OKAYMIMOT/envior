"""Unit and API tests for PR 1.4 — Source registry and connector framework."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from packages.discovery_core.app import create_app
from packages.discovery_core.sources import (
    ConnectorError,
    ConnectorQuota,
    ConnectorRegistry,
    ProvenanceMetadata,
    PublicDatasetConnector,
    PublicWebDocumentConnector,
    QuotaExceededError,
    SourceRegistry,
)


def test_connector_uri_validation() -> None:
    web = PublicWebDocumentConnector()
    web.validate_uri("https://example.org/paper.pdf")
    with pytest.raises(ConnectorError):
        web.validate_uri("ftp://example.org/paper.pdf")

    dataset = PublicDatasetConnector()
    dataset.validate_uri("s3://open-data/corpus/v1.parquet")
    dataset.validate_uri("hf://datasets/allenai/c4")
    with pytest.raises(ConnectorError):
        dataset.validate_uri("file:///etc/passwd")


def test_connector_retry_and_provenance() -> None:
    attempts = {"count": 0}

    def flaky_transport(uri: str, timeout: float) -> tuple[str, str]:
        attempts["count"] += 1
        if attempts["count"] < 2:
            raise RuntimeError("transient network error")
        return "text/markdown", "# Discovery Paper\nContent"

    connector = PublicWebDocumentConnector(
        quota=ConnectorQuota(max_bytes=1024, max_retries=2, backoff_base_seconds=0.0),
        transport=flaky_transport,
    )
    result = connector.fetch(
        "https://example.org/doc.md",
        source_owner="research-org",
        license_id="CC-BY-4.0",
        source_version="2026.12.1",
    )

    assert result.attempts == 2
    assert result.size_bytes > 0
    assert result.provenance.source_owner == "research-org"
    assert result.provenance.license == "CC-BY-4.0"
    assert result.provenance.source_version == "2026.12.1"
    assert result.provenance.access_level == "public"
    assert result.provenance.checksum_sha256 is not None
    assert result.provenance.retrieved_at is not None


def test_connector_retry_exhausted() -> None:
    def always_fail(uri: str, timeout: float) -> tuple[str, str]:
        raise RuntimeError("upstream 503")

    connector = PublicDatasetConnector(
        quota=ConnectorQuota(max_retries=1, backoff_base_seconds=0.0),
        transport=always_fail,
    )
    with pytest.raises(ConnectorError, match="failed after 2 attempt"):
        connector.fetch(
            "https://example.org/data.csv",
            source_owner="data-team",
            license_id="MIT",
            source_version="v1.0",
        )


def test_connector_quota_exceeded() -> None:
    def large_payload(uri: str, timeout: float) -> tuple[str, str]:
        return "text/plain", "x" * 200

    connector = PublicWebDocumentConnector(
        quota=ConnectorQuota(max_bytes=50, max_retries=0),
        transport=large_payload,
    )
    with pytest.raises(QuotaExceededError, match="exceeds quota 50 bytes"):
        connector.fetch(
            "https://example.org/huge.txt",
            source_owner="owner",
            license_id="Apache-2.0",
            source_version="v1",
        )


def test_source_registry_and_api_routes() -> None:
    def ok_transport(uri: str, timeout: float) -> tuple[str, str]:
        return "application/json", '{"rows": 42}'

    connectors = ConnectorRegistry(
        connectors=[
            PublicWebDocumentConnector(transport=ok_transport),
            PublicDatasetConnector(transport=ok_transport),
        ]
    )
    src_registry = SourceRegistry(connector_registry=connectors)
    app = create_app(source_registry=src_registry)
    client = TestClient(app)

    # List connectors
    conn_resp = client.get("/api/v1/sources/connectors")
    assert conn_resp.status_code == 200
    types = {c["connector_type"] for c in conn_resp.json()["connectors"]}
    assert types == {"web_document", "public_dataset"}

    # Ingest via connector
    ingest_resp = client.post(
        "/api/v1/sources/ingest",
        json={
            "connector_type": "public_dataset",
            "uri": "https://example.org/dataset.json",
            "name": "Example Dataset",
            "source_owner": "open-science",
            "license_id": "CC0-1.0",
            "source_version": "v2.1",
            "access_level": "public",
        },
    )
    assert ingest_resp.status_code == 201
    created = ingest_resp.json()
    source_id = created["source_id"]
    assert created["provenance"]["source_owner"] == "open-science"
    assert created["provenance"]["license"] == "CC0-1.0"
    assert created["provenance"]["source_version"] == "v2.1"
    assert created["provenance"]["checksum_sha256"]

    # Retrieve source with complete provenance
    get_resp = client.get(f"/api/v1/sources/{source_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["source_id"] == source_id
    assert get_resp.json()["provenance"]["source_version"] == "v2.1"

    # Direct registration
    reg_resp = client.post(
        "/api/v1/sources",
        json={
            "name": "Manual Spec",
            "connector_type": "web_document",
            "uri": "https://example.org/spec.html",
            "provenance": ProvenanceMetadata(
                license="MIT",
                source_owner="spec-author",
                source_version="1.0.0",
            ).model_dump(mode="json"),
        },
    )
    assert reg_resp.status_code == 201

    # List filtered
    list_resp = client.get("/api/v1/sources?connector_type=public_dataset")
    assert list_resp.status_code == 200
    assert len(list_resp.json()["sources"]) == 1
