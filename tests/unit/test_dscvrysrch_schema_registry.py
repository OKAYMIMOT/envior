"""Contract and unit tests for Canonical Schema Registry (PR 1.3)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from packages.discovery_contracts.api_contracts import APIErrorCode
from packages.dscvrysrch.app import create_app
from packages.dscvrysrch.errors import DiscoveryServiceError
from packages.dscvrysrch.schema_registry import (
    CompatibilityPolicy,
    SchemaRegistry,
    is_version_compatible,
)


def _canonical_examples() -> dict[str, dict]:
    return {
        "SourceRecord": {
            "schema_version": "1.0.0",
            "source_uri": "https://example.org/paper.pdf",
            "source_type": "pdf",
            "content_hash": "abc12345def67890",
        },
        "EvidenceItem": {
            "schema_version": "1.0.0",
            "source_id": "src-001",
            "excerpt": "Recovery efficiency reached 92%.",
            "citation_locator": "page:4,table:1",
            "quality_score": 0.9,
        },
        "Claim": {
            "schema_version": "1.0.0",
            "statement": "Membrane separation improves recovery efficiency.",
            "evidence_ids": ["ev-001"],
            "confidence": 0.85,
            "uncertainty_note": "Tested only at lab scale.",
        },
        "ProblemCandidate": {
            "schema_version": "1.0.0",
            "title": "High energy loss in brine concentration",
            "description": "Thermal evaporation consumes excessive energy in high-salinity streams.",
            "evidence_ids": ["ev-001"],
        },
        "Hypothesis": {
            "schema_version": "1.0.0",
            "problem_id": "prob-001",
            "statement": "Two-stage RO reduces specific energy by 25%.",
            "assumptions": ["Feed TDS < 70,000 ppm"],
            "predictions": ["Energy < 3.2 kWh/m3"],
            "confidence": 0.75,
        },
        "ExperimentProtocol": {
            "schema_version": "1.0.0",
            "hypothesis_id": "hyp-001",
            "baseline_metric": "kWh per m3",
            "success_criteria": ["Specific energy <= 3.2 kWh/m3"],
        },
    }


def test_all_canonical_examples_validate() -> None:
    registry = SchemaRegistry()
    examples = _canonical_examples()
    for name, payload in examples.items():
        validated = registry.validate_payload(name, payload)
        assert validated.model_dump(mode="json")["schema_version"] == "1.0.0"

    exported = registry.export_json_schemas()
    for name in examples:
        assert f"{name}@1.0.0" in exported
        assert "properties" in exported[f"{name}@1.0.0"]


def test_rejects_unknown_and_incompatible_versions() -> None:
    registry = SchemaRegistry()
    payload = _canonical_examples()["SourceRecord"]

    with pytest.raises(DiscoveryServiceError) as exc_unknown:
        registry.get("NonExistentObject")
    assert exc_unknown.value.code == APIErrorCode.NOT_FOUND

    with pytest.raises(DiscoveryServiceError) as exc_ver:
        registry.get("SourceRecord", version="9.9.9")
    assert exc_ver.value.code == APIErrorCode.INVALID_REQUEST

    incompatible_payload = {**payload, "schema_version": "2.0.0"}
    with pytest.raises(DiscoveryServiceError) as exc_incompat:
        registry.validate_payload("SourceRecord", incompatible_payload, version="1.0.0")
    assert exc_incompat.value.code == APIErrorCode.INVALID_REQUEST

    malformed_payload = {**payload, "schema_version": "v1"}
    with pytest.raises(DiscoveryServiceError) as exc_invalid:
        registry.validate_payload("SourceRecord", malformed_payload, version="1.0.0")
    assert exc_invalid.value.code == APIErrorCode.INVALID_REQUEST


def test_compatibility_policies() -> None:
    assert is_version_compatible("1.0.0", "1.2.0", CompatibilityPolicy.BACKWARD) is True
    assert is_version_compatible("1.3.0", "1.2.0", CompatibilityPolicy.BACKWARD) is False
    assert is_version_compatible("1.3.0", "1.2.0", CompatibilityPolicy.FORWARD) is True
    assert is_version_compatible("1.0.0", "1.2.0", CompatibilityPolicy.FORWARD) is False
    assert is_version_compatible("1.0.0", "1.2.0", CompatibilityPolicy.FULL) is True
    assert is_version_compatible("1.0.0", "1.0.0", CompatibilityPolicy.STRICT) is True
    assert is_version_compatible("1.0.0", "1.1.0", CompatibilityPolicy.STRICT) is False
    assert is_version_compatible("2.0.0", "1.0.0", CompatibilityPolicy.FULL) is False


def test_schema_migration_hook() -> None:
    class SourceV2(BaseModel):
        schema_version: str = "1.1.0"
        source_uri: str
        source_type: str
        content_hash: str
        region: str = "global"

    registry = SchemaRegistry()
    registry.register(
        "SourceRecord", SourceV2, version="1.1.0", policy=CompatibilityPolicy.BACKWARD
    )
    registry.register_migration(
        "SourceRecord",
        from_version="1.0.0",
        to_version="1.1.0",
        fn=lambda d: {**d, "region": "us-west"},
    )

    migrated = registry.migrate_payload(
        "SourceRecord",
        _canonical_examples()["SourceRecord"],
        from_version="1.0.0",
        to_version="1.1.0",
    )
    assert migrated["schema_version"] == "1.1.0"
    assert migrated["region"] == "us-west"

    with pytest.raises(DiscoveryServiceError) as exc_mig:
        registry.migrate_payload(
            "SourceRecord", _canonical_examples()["SourceRecord"], "1.0.0", "2.0.0"
        )
    assert exc_mig.value.code == APIErrorCode.INVALID_REQUEST


def test_schema_registry_http_endpoints() -> None:
    client = TestClient(create_app())

    resp_list = client.get("/api/v1/schemas")
    assert resp_list.status_code == 200
    names = {item["name"] for item in resp_list.json()["schemas"]}
    assert {
        "SourceRecord",
        "EvidenceItem",
        "Claim",
        "ProblemCandidate",
        "Hypothesis",
        "ExperimentProtocol",
    } <= names

    resp_get = client.get("/api/v1/schemas/Claim")
    assert resp_get.status_code == 200
    assert resp_get.json()["version"] == "1.0.0"

    resp_val = client.post(
        "/api/v1/schemas/Claim/validate",
        json={"version": "1.0.0", "payload": _canonical_examples()["Claim"]},
    )
    assert resp_val.status_code == 200
    assert resp_val.json()["valid"] is True

    resp_bad = client.post(
        "/api/v1/schemas/Claim/validate",
        json={
            "version": "1.0.0",
            "payload": {**_canonical_examples()["Claim"], "schema_version": "2.0.0"},
        },
    )
    assert resp_bad.status_code == 422
    assert resp_bad.json()["code"] == APIErrorCode.INVALID_REQUEST.value
