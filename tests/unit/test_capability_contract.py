"""Unit & API tests for P2-01 Capability Contract standard."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from packages.common_models.capability_contract import (
    CAPABILITY_CONTRACT_SCHEMA_VERSION,
    CapabilityContract,
    CompletenessStatus,
    export_capability_contract_json_schema,
    migrate_legacy_capability_record,
    validate_capability_contract,
)
from workers.intelligence.capability_search import search_capabilities


def _complete_contract_payload() -> dict[str, Any]:
    return {
        "schema_version": CAPABILITY_CONTRACT_SCHEMA_VERSION,
        "name": "stripe-python-api-subsystem",
        "version": "1.2.0",
        "level": "subsystem",
        "purpose": "Typed Stripe billing and webhook API subsystem.",
        "use_cases": ["subscription-billing", "checkout-sessions"],
        "exclusions": ["offline-pos-terminals"],
        "interface_contract": {
            "inputs": ["CheckoutSessionRequest"],
            "outputs": ["CheckoutSessionResponse"],
            "api_contracts": ["POST /api/v1/billing/checkout"],
            "event_contracts": ["stripe.invoice.paid"],
            "schema_contracts": ["BillingPlanSchema"],
        },
        "runtime_constraints": {
            "runtime": "python>=3.11",
            "languages": ["python"],
            "frameworks": ["fastapi", "pydantic"],
            "version_constraints": {"pydantic": ">=2.0,<3.0"},
            "supported_stacks": ["python-fastapi"],
        },
        "dependencies": [{"name": "stripe", "version_spec": ">=8.0.0", "optional": False}],
        "conflicts": ["legacy-billing-v1"],
        "trust_profile": {
            "permissions": ["network:outbound:api.stripe.com", "secrets:STRIPE_API_KEY"],
            "data_access": ["billing_customers", "invoices"],
            "trust_assumptions": ["TLS verified webhook signatures"],
        },
        "provenance": {
            "source_repo": "https://github.com/stripe/stripe-python",
            "source_commit": "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678",
            "source_files": [
                {
                    "file_path": "stripe/_checkout_service.py",
                    "symbols": ["CheckoutService", "SessionService.create"],
                    "start_line": 12,
                    "end_line": 84,
                }
            ],
            "license": "MIT",
            "attribution": "Stripe, Inc.",
        },
        "setup": {
            "configuration": {"api_version": "2024-06-20"},
            "env_vars": ["STRIPE_API_KEY", "STRIPE_WEBHOOK_SECRET"],
            "install_steps": ["pip install stripe"],
        },
        "operations": {
            "failure_modes": ["rate_limit_429", "webhook_signature_mismatch"],
            "operational_burden": "low",
        },
        "performance": {
            "latency_ms_p95": 180.0,
            "memory_mb": 48,
            "cpu_profile": "io-bound",
            "resource_notes": "Keep HTTP connection pool warm.",
        },
        "verification": {
            "tests_passed": True,
            "test_refs": ["tests/test_stripe_checkout.py"],
            "benchmarks": ["bench_checkout_latency"],
            "maturity": "L3",
            "confidence": 0.92,
            "validation_date": datetime(2026, 12, 1, tzinfo=UTC).isoformat(),
            "evidence_refs": ["ci/run/1042"],
        },
        "adaptation": {
            "adaptation_points": ["webhook_event_router"],
            "required_adapters": ["fastapi-router-adapter"],
        },
    }


def test_complete_capability_contract_validates_and_exports_schema() -> None:
    payload = _complete_contract_payload()
    report = validate_capability_contract(payload, strict=True)

    assert report.valid is True
    assert report.completeness_status == CompletenessStatus.COMPLETE
    assert report.missing_fields == []
    assert report.contract is not None
    assert report.contract.provenance.source_files[0].symbols == [
        "CheckoutService",
        "SessionService.create",
    ]

    schema = export_capability_contract_json_schema()
    assert schema["x-envior-schema-version"] == CAPABILITY_CONTRACT_SCHEMA_VERSION
    assert "provenance" in schema["properties"]
    assert "interface_contract" in schema["properties"]


def test_invalid_commit_sha_and_line_range_rejected() -> None:
    bad_commit = _complete_contract_payload()
    bad_commit["provenance"]["source_commit"] = "not-a-sha!"
    report = validate_capability_contract(bad_commit)
    assert report.valid is False
    assert any("source_commit" in err for err in report.errors)

    bad_lines = _complete_contract_payload()
    bad_lines["provenance"]["source_files"][0]["start_line"] = 50
    bad_lines["provenance"]["source_files"][0]["end_line"] = 10
    report_lines = validate_capability_contract(bad_lines)
    assert report_lines.valid is False
    assert any("end_line" in err for err in report_lines.errors)


def test_l3_maturity_requires_tests_passed() -> None:
    payload = _complete_contract_payload()
    payload["verification"]["maturity"] = "L3"
    payload["verification"]["tests_passed"] = False
    report = validate_capability_contract(payload)
    assert report.valid is False
    assert any("tests_passed" in err for err in report.errors)


def test_legacy_record_migration_marks_incomplete_with_missing_fields() -> None:
    legacy = {
        "name": "legacy-email-sender",
        "version": "0.1.0",
        "level": "component",
        "summary": "Sends transactional email.",
        "source_repo": "https://github.com/example/email",
        "source_commit": "",
        "license": "unknown",
        "maturity": "L1",
        "languages": ["python"],
        "dependency_closure": ["httpx"],
    }
    migrated = migrate_legacy_capability_record(legacy)
    assert migrated.migrated_from_legacy is True
    assert migrated.completeness_status == CompletenessStatus.INCOMPLETE
    assert "provenance.source_commit" in migrated.missing_fields
    assert "provenance.source_files" in migrated.missing_fields
    assert "provenance.license" in migrated.missing_fields
    assert "verification.validation_date" in migrated.missing_fields

    strict_report = validate_capability_contract(migrated, strict=True)
    assert strict_report.valid is False


def test_capability_search_filters_on_p2_01_contract_fields() -> None:
    complete = CapabilityContract.model_validate(_complete_contract_payload())
    incomplete = migrate_legacy_capability_record(
        {
            "name": "legacy-worker",
            "level": "component",
            "summary": "Old worker",
            "languages": ["python"],
            "maturity": "L1",
        }
    )

    catalog = [
        {
            "name": complete.name,
            "level": complete.level,
            "summary": complete.purpose,
            "contract": complete.model_dump(mode="json"),
        },
        {
            "name": incomplete.name,
            "level": incomplete.level,
            "summary": incomplete.purpose,
            "contract": incomplete.model_dump(mode="json"),
        },
    ]

    result = search_capabilities(
        catalog,
        runtime="python>=3.11",
        permission="secrets:STRIPE_API_KEY",
        maturity="L3",
        completeness="complete",
        adapter="fastapi-router-adapter",
        exclude_conflicts_with="other-pkg",
        has_immutable_commit=True,
    )
    assert len(result["selected"]) == 1
    assert result["selected"][0]["name"] == "stripe-python-api-subsystem"
    assert len(result["rejected"]) == 1
    assert result["rejected"][0]["name"] == "legacy-worker"

    conflict_filtered = search_capabilities(
        catalog,
        exclude_conflicts_with="legacy-billing-v1",
    )
    assert all(r["name"] != "stripe-python-api-subsystem" for r in conflict_filtered["selected"])


def test_control_plane_capability_routes_validate_on_write_and_filter_on_read() -> None:
    import sys
    from pathlib import Path

    cp_dir = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
    if cp_dir not in sys.path:
        sys.path.insert(0, cp_dir)

    from app.capability_routes import router

    from app.db import Base, get_db

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    app = FastAPI()
    app.include_router(router)

    def _override_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db

    client = TestClient(app, headers={"X-User-Role": "platform_admin"})

    # 1. Invalid commit SHA is rejected on write with 422.
    bad_resp = client.post(
        "/api/v1/capabilities",
        json={
            "name": "bad-commit-cap",
            "source_commit": "not-hex!!!",
        },
    )
    assert bad_resp.status_code == 422

    # 2. Strict mode rejects incomplete contract with 422.
    incomplete_strict = client.post(
        "/api/v1/capabilities",
        json={
            "name": "incomplete-strict-cap",
            "summary": "Missing required fields",
            "strict_contract": True,
        },
    )
    assert incomplete_strict.status_code == 422

    # 3. Complete P2-01 contract succeeds with completeness_status == complete.
    complete_payload = _complete_contract_payload()
    ok_resp = client.post(
        "/api/v1/capabilities",
        json={
            "name": complete_payload["name"],
            "version": complete_payload["version"],
            "level": complete_payload["level"],
            "summary": complete_payload["purpose"],
            "source_repo": complete_payload["provenance"]["source_repo"],
            "source_commit": complete_payload["provenance"]["source_commit"],
            "license": complete_payload["provenance"]["license"],
            "maturity": "L3",
            "tests_passed": True,
            "contract": complete_payload,
            "strict_contract": True,
        },
    )
    assert ok_resp.status_code == 201, ok_resp.text
    body = ok_resp.json()
    assert body["completeness_status"] == "complete"
    assert body["missing_fields"] == []

    # 4. Legacy non-strict write succeeds and is explicitly marked incomplete.
    legacy_resp = client.post(
        "/api/v1/capabilities",
        json={
            "name": "legacy-cap-record",
            "summary": "Legacy record without full contract",
        },
    )
    assert legacy_resp.status_code == 201
    assert legacy_resp.json()["completeness_status"] == "incomplete"
    assert "provenance.source_commit" in legacy_resp.json()["missing_fields"]

    # 5. GET /api/v1/capabilities filters on contract fields.
    filtered = client.get(
        "/api/v1/capabilities",
        params={
            "completeness": "complete",
            "runtime": "python>=3.11",
            "language": "python",
            "framework": "fastapi",
            "permission": "secrets:STRIPE_API_KEY",
            "adapter": "fastapi-router-adapter",
        },
    )
    assert filtered.status_code == 200
    items = filtered.json()
    assert len(items) == 1
    assert items[0]["name"] == "stripe-python-api-subsystem"
