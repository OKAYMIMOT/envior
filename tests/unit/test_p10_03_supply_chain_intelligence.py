"""Unit and Control Plane API tests for P10-03 — Software Supply-Chain Intelligence."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
CONTROL_PLANE_DIR = ROOT / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))

from app.supply_chain_intelligence_routes import (  # noqa: E402
    reset_supply_chain_engine,
)
from app.supply_chain_intelligence_routes import (  # noqa: E402
    router as supply_chain_router,
)

from packages.common_models.security_verification import SeverityLevel  # noqa: E402
from packages.common_models.supply_chain_intelligence import (  # noqa: E402
    L3_VERIFIED_CAPABILITIES,
    AttestationStatus,
    CatalogStatus,
    DependencyRef,
    GenerateSBOMRequest,
    IngestVulnerabilityRequest,
    LicenseRisk,
    RecordLicenseChangeRequest,
    RecordMaintainerActivityRequest,
    RecordProvenanceRequest,
    RecordReleaseEventRequest,
    RecordReproducibleBuildRequest,
    RegisterCapabilityRequest,
    ResolveReviewRequest,
    ReviewStatus,
    SBOMFormat,
    SignalType,
)
from workers.intelligence.supply_chain_intelligence import (  # noqa: E402
    SupplyChainConflictError,
    SupplyChainIntelligenceEngine,
    SupplyChainNotFoundError,
    SupplyChainValidationError,
    classify_license,
)

VALID_SHA256 = "a" * 64
VALID_COMMIT = "1234567890abcdef1234567890abcdef12345678"


def _sample_capability_request(
    capability_id: str = "cap-instructor-api",
    name: str = "instructor-api-subsystem",
    license_id: str = "MIT",
) -> RegisterCapabilityRequest:
    return RegisterCapabilityRequest(
        capability_id=capability_id,
        name=name,
        version="1.4.0",
        ecosystem="pypi",
        license_id=license_id,
        source_repo="https://github.com/envior/instructor-api",
        source_commit=VALID_COMMIT,
        maturity_level="L3",
        base_confidence=0.90,
        dependencies=[
            DependencyRef(
                name="httpx",
                version="0.27.0",
                ecosystem="pypi",
                license_id="BSD-3-Clause",
                sha256=VALID_SHA256,
            ),
            DependencyRef(
                name="pydantic",
                version="2.8.2",
                ecosystem="pypi",
                license_id="MIT",
            ),
        ],
    )


@pytest.fixture
def engine() -> SupplyChainIntelligenceEngine:
    return SupplyChainIntelligenceEngine()


@pytest.fixture
def client() -> TestClient:
    reset_supply_chain_engine()
    app = FastAPI()
    app.include_router(supply_chain_router)
    return TestClient(app)


# ------------------------------------------------------------------
# L3 capability reuse & license classification
# ------------------------------------------------------------------
def test_l3_verified_capabilities_registry_complete() -> None:
    expected = {
        "instructor-container-blueprint",
        "instructor-data-models",
        "instructor-api-subsystem",
        "resend-python-container-blueprint",
        "openai-swarm-data-models",
        "qdrant-client-data-models",
        "unleash-client-python-container-blueprint",
        "stripe-python-api-subsystem",
    }
    assert expected.issubset(set(L3_VERIFIED_CAPABILITIES.keys()))
    for cap_id in expected:
        assert L3_VERIFIED_CAPABILITIES[cap_id]["maturity"] == "L3"


def test_classify_license_uses_envior_policy() -> None:
    assert classify_license("MIT") == LicenseRisk.PERMISSIVE
    assert classify_license("Apache-2.0") == LicenseRisk.PERMISSIVE
    assert classify_license("AGPL-3.0") == LicenseRisk.RESTRICTED_BLOCKED
    assert classify_license("SSPL-1.0") == LicenseRisk.RESTRICTED_BLOCKED
    assert classify_license("MPL-2.0") == LicenseRisk.WEAK_COPYLEFT
    assert classify_license("Custom-Proprietary") == LicenseRisk.UNKNOWN


# ------------------------------------------------------------------
# Capability registration
# ------------------------------------------------------------------
def test_register_capability_and_duplicate_conflict(
    engine: SupplyChainIntelligenceEngine,
) -> None:
    cap = engine.register_capability(_sample_capability_request())
    assert cap.status == CatalogStatus.HEALTHY
    assert cap.current_confidence == 0.90

    with pytest.raises(SupplyChainConflictError):
        engine.register_capability(_sample_capability_request())


def test_register_capability_with_blocked_license_starts_blocked(
    engine: SupplyChainIntelligenceEngine,
) -> None:
    cap = engine.register_capability(
        _sample_capability_request(capability_id="cap-agpl", license_id="AGPL-3.0")
    )
    assert cap.status == CatalogStatus.BLOCKED
    assert cap.current_confidence == pytest.approx(0.40)
    assert cap.blocked_reasons


# ------------------------------------------------------------------
# Vulnerability ingestion & acceptance criteria
# ------------------------------------------------------------------
def test_critical_vulnerability_blocks_capability_and_triggers_review(
    engine: SupplyChainIntelligenceEngine,
) -> None:
    engine.register_capability(_sample_capability_request())
    report = engine.ingest_vulnerability(
        IngestVulnerabilityRequest(
            advisory_id="CVE-2026-99991",
            package_name="httpx",
            ecosystem="pypi",
            affected_version_spec="<0.27.2",
            severity=SeverityLevel.CRITICAL,
            title="Remote code execution in HTTP header parser",
            summary="Crafted headers allow arbitrary execution.",
        )
    )

    assert report.affected_capability_ids == ["cap-instructor-api"]
    assert report.blocked_capability_ids == ["cap-instructor-api"]
    assert len(report.review_ids) == 1
    assert report.confidence_deltas["cap-instructor-api"] == pytest.approx(-0.45)

    cap = engine.get_capability("cap-instructor-api")
    assert cap.status == CatalogStatus.BLOCKED
    assert cap.current_confidence == pytest.approx(0.45)
    assert len(cap.open_review_ids) == 1


def test_low_vulnerability_degrades_slightly_without_blocking_or_review(
    engine: SupplyChainIntelligenceEngine,
) -> None:
    engine.register_capability(_sample_capability_request())
    report = engine.ingest_vulnerability(
        IngestVulnerabilityRequest(
            advisory_id="GHSA-low-001",
            package_name="pydantic",
            ecosystem="pypi",
            severity=SeverityLevel.LOW,
            title="Minor log formatting edge case",
        )
    )
    assert report.signal.material is False
    assert report.blocked_capability_ids == []
    assert report.review_ids == []

    cap = engine.get_capability("cap-instructor-api")
    assert cap.status == CatalogStatus.DEGRADED
    assert cap.current_confidence == pytest.approx(0.85)


# ------------------------------------------------------------------
# License changes
# ------------------------------------------------------------------
def test_license_change_to_blocked_license_blocks_capability_and_triggers_review(
    engine: SupplyChainIntelligenceEngine,
) -> None:
    engine.register_capability(_sample_capability_request())
    report = engine.record_license_change(
        RecordLicenseChangeRequest(
            package_name="pydantic",
            ecosystem="pypi",
            old_license="MIT",
            new_license="SSPL-1.0",
        )
    )
    assert report.signal.material is True
    assert report.blocked_capability_ids == ["cap-instructor-api"]
    assert len(report.review_ids) == 1

    cap = engine.get_capability("cap-instructor-api")
    assert cap.status == CatalogStatus.BLOCKED
    assert cap.current_confidence == pytest.approx(0.40)


def test_permissive_to_permissive_license_change_is_non_material(
    engine: SupplyChainIntelligenceEngine,
) -> None:
    engine.register_capability(_sample_capability_request())
    report = engine.record_license_change(
        RecordLicenseChangeRequest(
            package_name="pydantic",
            ecosystem="pypi",
            old_license="MIT",
            new_license="Apache-2.0",
        )
    )
    assert report.signal.material is False
    assert report.review_ids == []
    assert engine.get_capability("cap-instructor-api").status == CatalogStatus.HEALTHY


# ------------------------------------------------------------------
# Releases, breaking changes, suspicious releases & compromised packages
# ------------------------------------------------------------------
def test_breaking_release_lowers_confidence_and_triggers_review(
    engine: SupplyChainIntelligenceEngine,
) -> None:
    engine.register_capability(_sample_capability_request())
    report = engine.record_release_event(
        RecordReleaseEventRequest(
            package_name="pydantic",
            ecosystem="pypi",
            old_version="2.8.2",
            new_version="3.0.0",
            summary="Removed v2 model_dump compatibility layer.",
        )
    )
    assert report.signal.signal_type == SignalType.BREAKING_CHANGE
    assert report.signal.material is True
    assert len(report.review_ids) == 1

    cap = engine.get_capability("cap-instructor-api")
    assert cap.status == CatalogStatus.REVIEW_REQUIRED
    assert cap.current_confidence == pytest.approx(0.70)


def test_suspicious_release_with_multiple_indicators_blocks_capability(
    engine: SupplyChainIntelligenceEngine,
) -> None:
    engine.register_capability(_sample_capability_request())
    report = engine.record_release_event(
        RecordReleaseEventRequest(
            package_name="httpx",
            ecosystem="pypi",
            old_version="0.27.0",
            new_version="0.27.1",
            suspicious_indicators=[
                "unexpected-maintainer-transfer",
                "obfuscated-setup-hook",
            ],
        )
    )
    assert report.signal.signal_type == SignalType.SUSPICIOUS_RELEASE
    assert report.blocked_capability_ids == ["cap-instructor-api"]
    assert engine.get_capability("cap-instructor-api").status == CatalogStatus.BLOCKED


def test_compromised_package_zeros_confidence_and_blocks(
    engine: SupplyChainIntelligenceEngine,
) -> None:
    engine.register_capability(_sample_capability_request())
    report = engine.record_release_event(
        RecordReleaseEventRequest(
            package_name="httpx",
            ecosystem="pypi",
            old_version="0.27.0",
            new_version="0.27.9",
            is_compromised=True,
            summary="Credential stealer injected into wheel.",
        )
    )
    assert report.signal.signal_type == SignalType.COMPROMISED_PACKAGE
    assert report.blocked_capability_ids == ["cap-instructor-api"]
    cap = engine.get_capability("cap-instructor-api")
    assert cap.current_confidence == 0.0
    assert cap.status == CatalogStatus.BLOCKED


def test_normal_patch_release_is_non_material(
    engine: SupplyChainIntelligenceEngine,
) -> None:
    engine.register_capability(_sample_capability_request())
    report = engine.record_release_event(
        RecordReleaseEventRequest(
            package_name="pydantic",
            ecosystem="pypi",
            old_version="2.8.2",
            new_version="2.8.3",
        )
    )
    assert report.signal.signal_type == SignalType.RELEASE
    assert report.signal.material is False
    assert report.review_ids == []
    assert engine.get_capability("cap-instructor-api").status == CatalogStatus.HEALTHY


# ------------------------------------------------------------------
# Maintainer activity, abandoned projects & dependency health
# ------------------------------------------------------------------
def test_abandoned_project_detection_and_health_score(
    engine: SupplyChainIntelligenceEngine,
) -> None:
    engine.register_capability(_sample_capability_request())
    health, report = engine.record_maintainer_activity(
        RecordMaintainerActivityRequest(
            package_name="httpx",
            ecosystem="pypi",
            active_maintainers=0,
            commits_last_90d=0,
            days_since_last_release=420,
            days_since_last_commit=400,
            archived=True,
            bus_factor=0,
        )
    )
    assert health.abandoned is True
    assert health.health_score < 0.30
    assert report is not None
    assert report.signal.signal_type == SignalType.ABANDONED_PROJECT
    assert len(report.review_ids) == 1

    cap = engine.get_capability("cap-instructor-api")
    assert cap.status == CatalogStatus.REVIEW_REQUIRED
    assert cap.current_confidence == pytest.approx(0.65)


# ------------------------------------------------------------------
# SBOM, Provenance & Reproducible Build Metadata
# ------------------------------------------------------------------
def test_deterministic_sbom_generation_cyclonedx_and_spdx(
    engine: SupplyChainIntelligenceEngine,
) -> None:
    engine.register_capability(_sample_capability_request())
    sbom_1 = engine.generate_sbom("cap-instructor-api", GenerateSBOMRequest())
    sbom_2 = engine.generate_sbom("cap-instructor-api", GenerateSBOMRequest())
    spdx = engine.generate_sbom(
        "cap-instructor-api", GenerateSBOMRequest(format=SBOMFormat.SPDX_JSON)
    )

    assert sbom_1.format == SBOMFormat.CYCLONEDX_JSON
    assert sbom_1.spec_version == "1.5"
    assert sbom_1.content_sha256 == sbom_2.content_sha256
    assert len(sbom_1.components) == 2
    assert sbom_1.components[0].purl == "pkg:pypi/httpx@0.27.0"
    assert spdx.format == SBOMFormat.SPDX_JSON
    assert spdx.spec_version == "2.3"
    assert len(engine.list_sboms("cap-instructor-api")) == 3


def test_provenance_verified_vs_invalid_triggers_review_and_block(
    engine: SupplyChainIntelligenceEngine,
) -> None:
    engine.register_capability(_sample_capability_request())
    att_ok, rep_ok = engine.record_provenance(
        "cap-instructor-api",
        RecordProvenanceRequest(
            subject_name="instructor-api-subsystem",
            subject_version="1.4.0",
            subject_digest=f"sha256:{VALID_SHA256}",
            builder_id="https://github.com/actions/runner",
            source_repo="https://github.com/envior/instructor-api",
            source_commit=VALID_COMMIT,
            signature_verified=True,
        ),
    )
    assert att_ok.status == AttestationStatus.VERIFIED
    assert rep_ok is None

    att_bad, rep_bad = engine.record_provenance(
        "cap-instructor-api",
        RecordProvenanceRequest(
            subject_name="instructor-api-subsystem",
            subject_version="1.4.0",
            subject_digest="not-a-valid-sha256",
            builder_id="https://github.com/actions/runner",
            source_repo="https://github.com/envior/instructor-api",
            source_commit=VALID_COMMIT,
            signature_verified=False,
        ),
    )
    assert att_bad.status == AttestationStatus.INVALID
    assert rep_bad is not None
    assert rep_bad.blocked_capability_ids == ["cap-instructor-api"]
    assert engine.get_capability("cap-instructor-api").status == CatalogStatus.BLOCKED


def test_reproducible_build_metadata_flags_non_reproducible(
    engine: SupplyChainIntelligenceEngine,
) -> None:
    engine.register_capability(_sample_capability_request())
    meta, report = engine.record_reproducible_build(
        "cap-instructor-api",
        RecordReproducibleBuildRequest(
            source_commit=VALID_COMMIT,
            builder_image_digest=f"sha256:{VALID_SHA256}",
            lockfile_digest=f"sha256:{VALID_SHA256}",
            output_digest=f"sha256:{VALID_SHA256}",
            hermetic=True,
            verified_reproducible=False,
        ),
    )
    assert meta.verified_reproducible is False
    assert report is not None
    assert report.signal.signal_type == SignalType.REPRODUCIBILITY_FAILURE
    assert engine.get_capability("cap-instructor-api").status == CatalogStatus.REVIEW_REQUIRED


# ------------------------------------------------------------------
# Review resolution workflow
# ------------------------------------------------------------------
def test_resolve_review_restores_confidence_and_clears_block(
    engine: SupplyChainIntelligenceEngine,
) -> None:
    engine.register_capability(_sample_capability_request())
    report = engine.ingest_vulnerability(
        IngestVulnerabilityRequest(
            advisory_id="CVE-2026-55555",
            package_name="httpx",
            ecosystem="pypi",
            severity=SeverityLevel.CRITICAL,
            title="Critical TLS bypass",
        )
    )
    review_id = report.review_ids[0]
    assert engine.get_capability("cap-instructor-api").status == CatalogStatus.BLOCKED

    resolved = engine.resolve_review(
        review_id,
        ResolveReviewRequest(
            reviewer="security-lead@envior.dev",
            resolution=ReviewStatus.RESOLVED,
            resolution_note="Upgraded httpx to patched 0.27.2 and re-verified.",
            restore_confidence=True,
        ),
    )
    assert resolved.review_status == ReviewStatus.RESOLVED
    cap = engine.get_capability("cap-instructor-api")
    assert cap.status == CatalogStatus.HEALTHY
    assert cap.current_confidence == pytest.approx(0.90)
    assert cap.open_review_ids == []

    with pytest.raises(SupplyChainNotFoundError):
        engine.resolve_review(
            "rev-missing",
            ResolveReviewRequest(
                reviewer="sec",
                resolution=ReviewStatus.RESOLVED,
                resolution_note="Does not exist",
            ),
        )

    with pytest.raises(SupplyChainValidationError):
        engine.resolve_review(
            review_id,
            ResolveReviewRequest(
                reviewer="sec",
                resolution=ReviewStatus.OPEN,
                resolution_note="Cannot resolve to OPEN",
            ),
        )


# ------------------------------------------------------------------
# Control Plane FastAPI route integration
# ------------------------------------------------------------------
def test_control_plane_supply_chain_api_end_to_end(client: TestClient) -> None:
    l3_resp = client.get("/api/v1/supply-chain/capabilities/l3")
    assert l3_resp.status_code == 200
    assert "instructor-api-subsystem" in l3_resp.json()

    reg_resp = client.post(
        "/api/v1/supply-chain/capabilities",
        json=_sample_capability_request().model_dump(mode="json"),
    )
    assert reg_resp.status_code == 201
    assert reg_resp.json()["status"] == "healthy"

    # Duplicate returns 409
    dup_resp = client.post(
        "/api/v1/supply-chain/capabilities",
        json=_sample_capability_request().model_dump(mode="json"),
    )
    assert dup_resp.status_code == 409

    # Generate SBOM
    sbom_resp = client.post(
        "/api/v1/supply-chain/capabilities/cap-instructor-api/sbom",
        json={"format": "cyclonedx-json"},
    )
    assert sbom_resp.status_code == 201
    assert len(sbom_resp.json()["components"]) == 2

    # Record verified provenance
    prov_resp = client.post(
        "/api/v1/supply-chain/capabilities/cap-instructor-api/provenance",
        json={
            "subject_name": "instructor-api-subsystem",
            "subject_version": "1.4.0",
            "subject_digest": f"sha256:{VALID_SHA256}",
            "builder_id": "https://github.com/actions/runner",
            "source_repo": "https://github.com/envior/instructor-api",
            "source_commit": VALID_COMMIT,
            "signature_verified": True,
        },
    )
    assert prov_resp.status_code == 200
    assert prov_resp.json()["attestation"]["status"] == "verified"

    # Ingest HIGH vulnerability -> lowers confidence & triggers review
    vuln_resp = client.post(
        "/api/v1/supply-chain/signals/vulnerability",
        json={
            "advisory_id": "GHSA-high-2026",
            "package_name": "httpx",
            "ecosystem": "pypi",
            "severity": "HIGH",
            "title": "HTTP request smuggling",
        },
    )
    assert vuln_resp.status_code == 201
    vuln_data = vuln_resp.json()
    assert vuln_data["affected_capability_ids"] == ["cap-instructor-api"]
    assert len(vuln_data["review_ids"]) == 1

    # Check open reviews & resolve
    reviews_resp = client.get("/api/v1/supply-chain/reviews?status=open")
    assert reviews_resp.status_code == 200
    assert len(reviews_resp.json()) == 1
    review_id = reviews_resp.json()[0]["review_id"]

    resolve_resp = client.post(
        f"/api/v1/supply-chain/reviews/{review_id}/resolve",
        json={
            "reviewer": "maintainer@envior.dev",
            "resolution": "resolved",
            "resolution_note": "Patched dependency and verified tests.",
            "restore_confidence": True,
        },
    )
    assert resolve_resp.status_code == 200
    assert resolve_resp.json()["review_status"] == "resolved"

    # Check dependency health & summary endpoints
    health_resp = client.get("/api/v1/supply-chain/dependencies/httpx/health")
    assert health_resp.status_code == 200
    assert health_resp.json()["active_vulnerabilities"] == 1

    summary_resp = client.get("/api/v1/supply-chain/summary")
    assert summary_resp.status_code == 200
    summary = summary_resp.json()
    assert summary["total_capabilities"] == 1
    assert summary["sbom_covered_capabilities"] == 1
    assert summary["verified_provenance_capabilities"] == 1
    assert summary["open_reviews"] == 0
