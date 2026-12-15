"""Unit and API tests for P3-08 Blueprint and Product-Pattern Library."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from packages.common_models.pattern_library import (
    PatternCategory,
    TestEvidenceSpec,
    VerificationStatus,
)
from workers.foundry.pattern_library import (
    L3_VERIFIED_CAPABILITIES,
    PatternLibrary,
    reset_default_pattern_library,
)


def _control_plane_client() -> TestClient:
    control_plane_dir = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
    if control_plane_dir not in sys.path:
        sys.path.insert(0, control_plane_dir)
    from app.main import app

    return TestClient(app)


def test_builtin_patterns_include_all_nine_sections_and_l3_capabilities() -> None:
    lib = PatternLibrary(seed_defaults=True)
    patterns = lib.list_patterns()
    assert len(patterns) == 4

    all_reused: set[str] = set()
    for pat in patterns:
        assert pat.domain_model
        assert pat.user_journeys
        assert pat.contracts
        assert pat.ui_patterns
        assert pat.permission_model.roles
        assert pat.permission_model.rules
        assert pat.workflow.states
        assert pat.workflow.transitions
        assert pat.integration_points
        assert pat.tests_and_evidence
        assert pat.adaptation_points
        assert pat.production_ready_without_project_verification is False
        all_reused.update(pat.reused_capabilities)

    # All 8 L3-verified ENVIOR capabilities are reused across the seeded library
    for cap_id in L3_VERIFIED_CAPABILITIES:
        assert cap_id in all_reused


def test_pattern_versioning_and_immutable_versions() -> None:
    lib = PatternLibrary(seed_defaults=True)
    v1 = lib.get_pattern("approval-workflows", version="1.0.0")

    # Duplicate version registration must fail
    with pytest.raises(ValueError, match="already exists"):
        lib.register_pattern(v1)

    # Registering a bumped semantic version succeeds and becomes latest
    v1_1 = v1.model_copy(update={"version": "1.1.0", "summary": "Multi-stage approval workflows"})
    lib.register_pattern(v1_1)

    assert lib.list_versions("approval-workflows") == ["1.0.0", "1.1.0"]
    assert lib.get_pattern("approval-workflows").version == "1.1.0"
    assert lib.get_pattern("approval-workflows", version="1.0.0").version == "1.0.0"

    all_versions = lib.list_patterns(category=PatternCategory.APPROVAL_WORKFLOW, latest_only=False)
    assert [p.version for p in all_versions] == ["1.0.0", "1.1.0"]


def test_parameterized_instantiation_validation_and_blueprint_reuse() -> None:
    lib = PatternLibrary(seed_defaults=True)

    # Invalid enum value rejected
    with pytest.raises(ValueError, match="must be one of"):
        lib.instantiate_pattern(
            pattern_id="multi-tenant-onboarding",
            project_id="proj-a",
            project_name="Alpha SaaS",
            parameters={"isolation_mode": "shared_table_no_rls"},
        )

    # Unknown parameter key rejected
    with pytest.raises(ValueError, match="Unknown adaptation parameter"):
        lib.instantiate_pattern(
            pattern_id="multi-tenant-onboarding",
            project_id="proj-a",
            project_name="Alpha SaaS",
            parameters={"nonexistent_flag": True},
        )

    # Wrong parameter type rejected (bool is not int)
    with pytest.raises(ValueError, match="expects int"):
        lib.instantiate_pattern(
            pattern_id="multi-tenant-onboarding",
            project_id="proj-a",
            project_name="Alpha SaaS",
            parameters={"trial_days": True},
        )

    # Valid parameterized instantiation with blueprint synthesis
    inst = lib.instantiate_pattern(
        pattern_id="multi-tenant-onboarding",
        project_id="proj-a",
        project_name="Alpha SaaS",
        parameters={"isolation_mode": "schema_per_tenant", "trial_days": 30},
        synthesize_blueprint=True,
    )
    assert inst.parameters["isolation_mode"] == "schema_per_tenant"
    assert inst.parameters["trial_days"] == 30
    assert inst.parameters["require_sso"] is False  # default applied
    assert inst.verification_status == VerificationStatus.UNVERIFIED
    assert inst.production_ready is False
    assert inst.blueprint_id is not None

    blueprint = lib.get_blueprint(inst.blueprint_id)
    assert blueprint.app_name == "Alpha SaaS"
    assert "stripe-python-api-subsystem" in blueprint.reused_capabilities


def test_project_specific_assumptions_are_identified() -> None:
    lib = PatternLibrary(seed_defaults=True)
    inst = lib.instantiate_pattern(
        pattern_id="multi-tenant-onboarding",
        project_id="proj-med",
        project_name="MedPortal",
        parameters={"require_sso": True},
        project_context={
            "compliance_frameworks": ["HIPAA", "SOC2"],
            "auth_provider": "okta_saml",
            "expected_tenants": 2500,
        },
    )
    assumption_ids = {a.assumption_id for a in inst.resolved_assumptions}
    assert "asm-mto-single-currency" in assumption_ids
    assert "asm-mto-rls-db" in assumption_ids
    assert "asm-override-require_sso" in assumption_ids
    assert "asm-ctx-compliance" in assumption_ids
    assert "asm-ctx-auth-provider" in assumption_ids
    assert "asm-ctx-scale-tenants" in assumption_ids


def test_never_production_ready_without_project_specific_verification() -> None:
    lib = PatternLibrary(seed_defaults=True)
    inst = lib.instantiate_pattern(
        pattern_id="case-management",
        project_id="proj-cases",
        project_name="SupportDesk",
    )
    assert inst.production_ready is False
    assert inst.verification_status == VerificationStatus.UNVERIFIED
    assert any("No project-specific verification" in b for b in inst.readiness_blockers)

    # Passing test WITHOUT verifying required project assumptions -> still NOT production-ready
    partial = lib.record_project_verification(
        instantiation_id=inst.instantiation_id,
        evidence=[
            TestEvidenceSpec(
                test_id="proj-case-e2e",
                kind="e2e",
                description="Case triage end-to-end verification in SupportDesk",
                command_or_ref="pytest tests/e2e/test_cases.py",
                passed=True,
                evidence_hash="sha256:abc123",
            )
        ],
        verified_assumptions=[],
    )
    assert partial.production_ready is False
    assert partial.verification_status == VerificationStatus.UNVERIFIED
    assert any("Unverified project-specific assumptions" in b for b in partial.readiness_blockers)

    # Failing project test -> FAILED status and NOT production-ready
    failed = lib.record_project_verification(
        instantiation_id=inst.instantiation_id,
        evidence=[
            TestEvidenceSpec(
                test_id="proj-case-e2e",
                kind="e2e",
                description="Case triage end-to-end verification",
                command_or_ref="pytest tests/e2e/test_cases.py",
                passed=False,
                evidence_hash="sha256:fail001",
            )
        ],
        verified_assumptions=[a.assumption_id for a in inst.resolved_assumptions],
    )
    assert failed.production_ready is False
    assert failed.verification_status == VerificationStatus.FAILED

    # Passing project test with evidence_hash + all required assumptions verified -> production-ready
    verified = lib.record_project_verification(
        instantiation_id=inst.instantiation_id,
        evidence=[
            TestEvidenceSpec(
                test_id="proj-case-e2e",
                kind="e2e",
                description="Case triage end-to-end verification",
                command_or_ref="pytest tests/e2e/test_cases.py",
                passed=True,
                evidence_hash="sha256:pass999",
            )
        ],
        verified_assumptions=[a.assumption_id for a in inst.resolved_assumptions],
    )
    assert verified.production_ready is True
    assert verified.verification_status == VerificationStatus.PROJECT_VERIFIED
    assert verified.readiness_blockers == []
    assert verified.verified_at is not None


def test_cross_project_reuse_measurement() -> None:
    lib = PatternLibrary(seed_defaults=True)

    inst1 = lib.instantiate_pattern(
        pattern_id="inventory-resource-allocation",
        project_id="proj-warehouse",
        project_name="WarehouseOps",
        parameters={"reservation_ttl_seconds": 600},
    )
    lib.instantiate_pattern(
        pattern_id="inventory-resource-allocation",
        project_id="proj-cloud-gpu",
        project_name="GPUAllocator",
        parameters={"reservation_ttl_seconds": 300, "allow_backorder": True},
    )
    lib.record_project_verification(
        instantiation_id=inst1.instantiation_id,
        evidence=[
            TestEvidenceSpec(
                test_id="wh-concurrency",
                kind="integration",
                description="Warehouse concurrency lock check",
                command_or_ref="pytest tests/integration/test_lock.py",
                passed=True,
                evidence_hash="sha256:wh001",
            )
        ],
        verified_assumptions=[a.assumption_id for a in inst1.resolved_assumptions],
    )

    metrics = lib.measure_pattern_reuse("inventory-resource-allocation")
    assert metrics.total_instantiations == 2
    assert metrics.distinct_projects == 2
    assert metrics.project_ids == ["proj-cloud-gpu", "proj-warehouse"]
    assert metrics.verified_instantiations == 1
    assert metrics.unverified_instantiations == 1
    assert metrics.verification_rate == 0.5
    assert metrics.common_parameter_overrides["reservation_ttl_seconds"] == 2
    assert metrics.common_parameter_overrides["allow_backorder"] == 1

    summary = lib.get_library_reuse_summary()
    assert summary.total_patterns == 4
    assert summary.total_instantiations == 2
    assert summary.distinct_projects == 2
    assert summary.verified_instantiations == 1


def test_control_plane_pattern_library_routes() -> None:
    reset_default_pattern_library()
    client = _control_plane_client()

    # List patterns filtered by L3 capability
    resp = client.get("/api/v1/patterns", params={"capability_id": "stripe-python-api-subsystem"})
    assert resp.status_code == 200
    body = resp.json()
    assert len(body) == 1
    assert body[0]["pattern_id"] == "multi-tenant-onboarding"

    # Fetch specific pattern and its versions
    ver_resp = client.get("/api/v1/patterns/multi-tenant-onboarding/versions")
    assert ver_resp.status_code == 200
    assert ver_resp.json()["versions"] == ["1.0.0"]

    # Instantiate pattern via API
    inst_resp = client.post(
        "/api/v1/patterns/multi-tenant-onboarding/instantiate",
        json={
            "project_id": "proj-api-1",
            "project_name": "AcmeCloud",
            "parameters": {"trial_days": 21},
            "project_context": {"compliance_frameworks": ["SOC2"]},
            "synthesize_blueprint": True,
        },
    )
    assert inst_resp.status_code == 201
    inst_data = inst_resp.json()
    assert inst_data["production_ready"] is False
    assert inst_data["blueprint_id"] is not None
    inst_id = inst_data["instantiation_id"]
    assumption_ids = [a["assumption_id"] for a in inst_data["resolved_assumptions"]]
    assert "asm-ctx-compliance" in assumption_ids

    # Verify instantiation via API
    verify_resp = client.post(
        f"/api/v1/patterns/instantiations/{inst_id}/verify",
        json={
            "evidence": [
                {
                    "test_id": "acme-isolation-test",
                    "kind": "security",
                    "description": "Verified tenant isolation in AcmeCloud",
                    "command_or_ref": "pytest tests/security/test_rls.py",
                    "passed": True,
                    "evidence_hash": "sha256:acme-rls-ok",
                }
            ],
            "verified_assumptions": assumption_ids,
        },
    )
    assert verify_resp.status_code == 200
    verified_data = verify_resp.json()
    assert verified_data["production_ready"] is True
    assert verified_data["verification_status"] == "project_verified"

    # Check library-wide and per-pattern reuse metrics endpoints
    metrics_resp = client.get("/api/v1/patterns/multi-tenant-onboarding/metrics")
    assert metrics_resp.status_code == 200
    assert metrics_resp.json()["distinct_projects"] == 1
    assert metrics_resp.json()["verified_instantiations"] == 1

    summary_resp = client.get("/api/v1/patterns/metrics")
    assert summary_resp.status_code == 200
    assert summary_resp.json()["total_instantiations"] == 1
