"""Unit and Control Plane API tests for P10-05 Portfolio-Wide Capability Transfer."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from packages.common_models.capability_contract import (
    AdaptationProfile,
    CapabilityContract,
    CapabilityProvenance,
    DependencySpec,
    InterfaceContract,
    RuntimeConstraints,
    SetupProfile,
    SourceSymbolRef,
    TrustProfile,
    VerificationProfile,
)
from packages.common_models.portfolio_capability_transfer import (
    L3_VERIFIED_CAPABILITIES,
    CheckOutcome,
    EvaluateTransferRequest,
    ExecuteTransferRequest,
    LicenseCategory,
    LicensePolicyMode,
    RegisterProjectCapabilityRequest,
    RegisterProjectProfileRequest,
    RollbackTransferRequest,
    SchemaMigrationSpec,
    SecurityAdvisory,
    SecurityRiskLevel,
    TransferStatus,
    VerifyDestinationTransferRequest,
)
from workers.intelligence.portfolio_capability_transfer import (
    PortfolioCapabilityTransferEngine,
    TransferConflictError,
    TransferValidationError,
)

# Ensure `apps/control-plane` is importable as `app.*`
_CP_ROOT = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
if _CP_ROOT not in sys.path:
    sys.path.insert(0, _CP_ROOT)

from app.portfolio_capability_transfer_routes import (  # noqa: E402
    reset_portfolio_transfer_engine,
)

from app.main import app  # noqa: E402


def _sample_contract(
    *,
    name: str = "stripe-billing-webhook",
    version: str = "1.2.0",
    source_repo: str = "https://github.com/envior-org/project-alpha",
    source_commit: str = "a1b2c3d4e5f67890",
    license_name: str = "MIT",
    runtime: str = "python3.12",
    languages: list[str] | None = None,
    frameworks: list[str] | None = None,
    dependencies: list[DependencySpec] | None = None,
    conflicts: list[str] | None = None,
    permissions: list[str] | None = None,
    env_vars: list[str] | None = None,
    configuration: dict[str, str] | None = None,
) -> CapabilityContract:
    return CapabilityContract(
        name=name,
        version=version,
        level="subsystem",
        purpose="Verified Stripe webhook verification and idempotent billing ledger ingestion.",
        interface_contract=InterfaceContract(
            inputs=["stripe_webhook_event"],
            outputs=["billing_ledger_entry"],
            api_contracts=["POST /webhooks/stripe"],
            schema_contracts=["billing_events_v1"],
        ),
        runtime_constraints=RuntimeConstraints(
            runtime=runtime,
            languages=languages if languages is not None else ["python"],
            frameworks=frameworks if frameworks is not None else ["fastapi"],
        ),
        dependencies=dependencies
        if dependencies is not None
        else [DependencySpec(name="pydantic", version_spec=">=2.0.0")],
        conflicts=conflicts or [],
        trust_profile=TrustProfile(
            permissions=permissions
            if permissions is not None
            else ["billing:write", "webhook:verify"],
            data_access=["billing_events"],
            trust_assumptions=["webhook signing secret injected via secret manager"],
        ),
        provenance=CapabilityProvenance(
            source_repo=source_repo,
            source_commit=source_commit,
            source_files=[
                SourceSymbolRef(
                    file_path="src/billing/webhooks.py",
                    symbols=["verify_signature", "ingest_webhook"],
                    start_line=1,
                    end_line=120,
                )
            ],
            license=license_name,
            attribution="Envior Platform Team (MIT)",
        ),
        setup=SetupProfile(
            configuration=configuration
            if configuration is not None
            else {"webhook_tolerance_sec": "300", "idempotency_ttl_hours": "24"},
            env_vars=env_vars if env_vars is not None else ["STRIPE_WEBHOOK_SECRET"],
            install_steps=["pip install stripe>=10.0.0"],
        ),
        verification=VerificationProfile(
            tests_passed=True,
            test_refs=["tests/test_billing_webhooks.py"],
            maturity="L3",
            confidence=0.95,
            evidence_refs=["ci://project-alpha/run-4021"],
        ),
        adaptation=AdaptationProfile(
            adaptation_points=["ledger_repository"],
            required_adapters=[],
        ),
    )


def _setup_two_projects(
    engine: PortfolioCapabilityTransferEngine,
    *,
    dest_license_policy: LicensePolicyMode = LicensePolicyMode.PERMISSIVE_ONLY,
    dest_runtime: str = "python3.12",
    dest_dependencies: dict[str, str] | None = None,
    dest_installed: list[str] | None = None,
    dest_disallowed_permissions: list[str] | None = None,
    dest_allowed_permissions: list[str] | None = None,
    dest_env_vars: list[str] | None = None,
) -> None:
    engine.register_project(
        RegisterProjectProfileRequest(
            project_id="project-alpha",
            name="Project Alpha (Billing Core)",
            owner_team="billing",
            runtime="python3.12",
            languages=["python"],
            frameworks=["fastapi"],
            dependencies={"pydantic": "2.8.0"},
            env_vars=["STRIPE_WEBHOOK_SECRET"],
            configuration={"webhook_tolerance_sec": "300"},
            schema_tables=["billing_events"],
            license_policy=LicensePolicyMode.PERMISSIVE_ONLY,
        )
    )
    engine.register_project(
        RegisterProjectProfileRequest(
            project_id="project-beta",
            name="Project Beta (Marketplace)",
            owner_team="marketplace",
            runtime=dest_runtime,
            languages=["python"],
            frameworks=["fastapi"],
            dependencies=dest_dependencies
            if dest_dependencies is not None
            else {"pydantic": "2.9.0"},
            installed_capabilities=dest_installed or [],
            env_vars=dest_env_vars if dest_env_vars is not None else ["STRIPE_WEBHOOK_SECRET"],
            configuration={"webhook_tolerance_sec": "300"},
            schema_tables=["orders"],
            license_policy=dest_license_policy,
            allowed_permissions=dest_allowed_permissions or [],
            disallowed_permissions=dest_disallowed_permissions or [],
        )
    )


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
    assert set(L3_VERIFIED_CAPABILITIES.keys()) == expected
    assert all(entry["maturity"] == "L3" for entry in L3_VERIFIED_CAPABILITIES.values())


def test_end_to_end_transfer_and_independent_destination_verification() -> None:
    engine = PortfolioCapabilityTransferEngine()
    _setup_two_projects(engine)

    migration = SchemaMigrationSpec(
        migration_id="mig-001-billing-events",
        target_table="billing_events",
        operation="create_table",
        breaking=False,
        reversible=True,
        up_step="CREATE TABLE billing_events (id TEXT PRIMARY KEY, payload TEXT NOT NULL);",
        down_step="DROP TABLE IF EXISTS billing_events;",
    )
    engine.register_capability(
        "project-alpha",
        RegisterProjectCapabilityRequest(
            contract=_sample_contract(),
            schema_migrations=[migration],
        ),
    )

    transfer = engine.execute_transfer(
        ExecuteTransferRequest(
            source_project_id="project-alpha",
            destination_project_id="project-beta",
            capability_name="stripe-billing-webhook",
            config_overrides={"idempotency_ttl_hours": "48"},
            actor="alice",
        )
    )

    assert transfer.status == TransferStatus.TRANSFERRED
    assert transfer.evaluation.transferable is True
    assert transfer.evaluation.provenance.outcome == CheckOutcome.PASSED
    assert transfer.evaluation.license.category == LicenseCategory.PERMISSIVE
    assert transfer.evaluation.compatibility.outcome == CheckOutcome.PASSED
    assert transfer.evaluation.migration.all_reversible is True
    assert transfer.evaluation.security.outcome == CheckOutcome.PASSED
    assert transfer.applied_config_overrides["idempotency_ttl_hours"] == "48"
    assert transfer.applied_migration_ids == ["mig-001-billing-events"]

    # Destination capability must NOT be marked verified until independent verification runs
    dest_cap = engine.get_project_capability("project-beta", "stripe-billing-webhook")
    assert dest_cap.destination_verified is False
    assert dest_cap.origin_transfer_id == transfer.transfer_id
    assert dest_cap.lineage_projects == ["project-alpha", "project-beta"]

    # Independent verification in destination project
    verified = engine.verify_destination_transfer(
        transfer.transfer_id,
        VerifyDestinationTransferRequest(
            verifier_id="beta-ci-verifier",
            independent_from_source=True,
            tests_passed=True,
            test_command="pytest tests/integration/test_stripe_billing_webhook.py",
            test_summary="12 passed in 0.42s",
            checks_run=["unit_tests", "schema_migration_up_down", "security_policy"],
            evidence_refs=["ci://project-beta/run-8812"],
        ),
    )
    assert verified.status == TransferStatus.VERIFIED
    assert verified.destination_verification is not None
    assert verified.destination_verification.verdict == CheckOutcome.PASSED

    dest_cap_after = engine.get_project_capability("project-beta", "stripe-billing-webhook")
    assert dest_cap_after.destination_verified is True
    assert dest_cap_after.verification_evidence_refs == ["ci://project-beta/run-8812"]

    lineage = engine.get_capability_lineage("stripe-billing-webhook")
    assert lineage.origin_projects == ["project-alpha"]
    assert lineage.adopted_projects == ["project-beta"]
    assert lineage.verified_projects == ["project-beta"]


def test_provenance_and_same_project_blocks_transfer() -> None:
    engine = PortfolioCapabilityTransferEngine()
    _setup_two_projects(engine)

    engine.register_capability(
        "project-alpha",
        RegisterProjectCapabilityRequest(
            contract=_sample_contract(source_repo="", source_commit="")
        ),
    )

    report_missing = engine.evaluate_transfer(
        EvaluateTransferRequest(
            source_project_id="project-alpha",
            destination_project_id="project-beta",
            capability_name="stripe-billing-webhook",
        )
    )
    assert report_missing.transferable is False
    assert report_missing.provenance.outcome == CheckOutcome.FAILED
    assert any("source_repo" in reason for reason in report_missing.blocking_reasons)
    assert any("source_commit" in reason for reason in report_missing.blocking_reasons)

    report_same = engine.evaluate_transfer(
        EvaluateTransferRequest(
            source_project_id="project-alpha",
            destination_project_id="project-alpha",
            capability_name="stripe-billing-webhook",
        )
    )
    assert report_same.transferable is False
    assert any("distinct" in reason for reason in report_same.blocking_reasons)


def test_license_policy_blocks_copyleft_under_permissive_only() -> None:
    engine = PortfolioCapabilityTransferEngine()
    _setup_two_projects(engine, dest_license_policy=LicensePolicyMode.PERMISSIVE_ONLY)
    engine.register_capability(
        "project-alpha",
        RegisterProjectCapabilityRequest(contract=_sample_contract(license_name="GPL-3.0")),
    )

    transfer = engine.execute_transfer(
        ExecuteTransferRequest(
            source_project_id="project-alpha",
            destination_project_id="project-beta",
            capability_name="stripe-billing-webhook",
        )
    )
    assert transfer.status == TransferStatus.BLOCKED
    assert transfer.evaluation.license.outcome == CheckOutcome.FAILED
    assert transfer.evaluation.license.category == LicenseCategory.STRONG_COPYLEFT


def test_compatibility_detects_runtime_dependency_and_capability_conflicts() -> None:
    engine = PortfolioCapabilityTransferEngine()
    _setup_two_projects(
        engine,
        dest_runtime="node20",
        dest_dependencies={"pydantic": "1.10.15"},
        dest_installed=["legacy-billing-hook"],
    )
    engine.register_capability(
        "project-alpha",
        RegisterProjectCapabilityRequest(
            contract=_sample_contract(conflicts=["legacy-billing-hook"])
        ),
    )

    report = engine.evaluate_transfer(
        EvaluateTransferRequest(
            source_project_id="project-alpha",
            destination_project_id="project-beta",
            capability_name="stripe-billing-webhook",
        )
    )
    assert report.transferable is False
    assert report.compatibility.outcome == CheckOutcome.FAILED
    assert report.compatibility.runtime_match is False
    assert len(report.compatibility.dependency_conflicts) == 1
    assert report.compatibility.capability_conflicts == ["legacy-billing-hook"]


def test_migration_and_security_gates_enforce_breaking_and_permission_policies() -> None:
    engine = PortfolioCapabilityTransferEngine()
    _setup_two_projects(
        engine,
        dest_disallowed_permissions=["secrets:export"],
        dest_env_vars=[],
    )

    breaking_migration = SchemaMigrationSpec(
        migration_id="mig-break-01",
        target_table="orders",
        operation="drop_column",
        breaking=True,
        reversible=False,
        up_step="ALTER TABLE orders DROP COLUMN legacy_token;",
        down_step="",
    )
    advisory = SecurityAdvisory(
        advisory_id="CVE-2026-9999",
        severity=SecurityRiskLevel.CRITICAL,
        summary="Unauthenticated webhook replay bypass",
        mitigated=False,
    )
    engine.register_capability(
        "project-alpha",
        RegisterProjectCapabilityRequest(
            contract=_sample_contract(permissions=["billing:write", "secrets:export"]),
            schema_migrations=[breaking_migration],
            security_advisories=[advisory],
        ),
    )

    report = engine.evaluate_transfer(
        EvaluateTransferRequest(
            source_project_id="project-alpha",
            destination_project_id="project-beta",
            capability_name="stripe-billing-webhook",
        )
    )
    assert report.transferable is False
    assert report.migration.outcome == CheckOutcome.FAILED
    assert report.migration.breaking_migrations == ["mig-break-01"]
    assert report.migration.missing_env_vars == ["STRIPE_WEBHOOK_SECRET"]
    assert report.security.outcome == CheckOutcome.FAILED
    assert report.security.risk_level == SecurityRiskLevel.CRITICAL
    assert report.security.disallowed_permissions == ["secrets:export"]
    assert len(report.security.blocking_advisories) == 1


def test_independent_verification_rejects_non_independent_or_evidenceless_claims_and_supports_rollback() -> (
    None
):
    engine = PortfolioCapabilityTransferEngine()
    _setup_two_projects(engine)
    engine.register_capability(
        "project-alpha",
        RegisterProjectCapabilityRequest(contract=_sample_contract()),
    )

    transfer = engine.execute_transfer(
        ExecuteTransferRequest(
            source_project_id="project-alpha",
            destination_project_id="project-beta",
            capability_name="stripe-billing-webhook",
        )
    )

    with pytest.raises(TransferValidationError, match="independent"):
        engine.verify_destination_transfer(
            transfer.transfer_id,
            VerifyDestinationTransferRequest(
                verifier_id="beta-ci",
                independent_from_source=False,
                tests_passed=True,
                test_command="pytest",
                evidence_refs=["ci://beta/1"],
            ),
        )

    with pytest.raises(TransferValidationError, match="evidence_refs"):
        engine.verify_destination_transfer(
            transfer.transfer_id,
            VerifyDestinationTransferRequest(
                verifier_id="beta-ci",
                independent_from_source=True,
                tests_passed=True,
                test_command="pytest",
                evidence_refs=[],
            ),
        )

    failed = engine.verify_destination_transfer(
        transfer.transfer_id,
        VerifyDestinationTransferRequest(
            verifier_id="beta-ci",
            independent_from_source=True,
            tests_passed=False,
            test_command="pytest tests/test_webhook.py",
            test_summary="1 failed: signature header mismatch",
            evidence_refs=["ci://beta/fail-1"],
        ),
    )
    assert failed.status == TransferStatus.VERIFICATION_FAILED
    assert (
        engine.get_project_capability("project-beta", "stripe-billing-webhook").destination_verified
        is False
    )

    rolled_back = engine.rollback_transfer(
        transfer.transfer_id,
        RollbackTransferRequest(actor="alice", reason="Destination signature mismatch"),
    )
    assert rolled_back.status == TransferStatus.ROLLED_BACK
    assert "stripe-billing-webhook" not in engine.get_project("project-beta").installed_capabilities

    with pytest.raises(TransferConflictError):
        engine.verify_destination_transfer(
            transfer.transfer_id,
            VerifyDestinationTransferRequest(
                verifier_id="beta-ci",
                independent_from_source=True,
                tests_passed=True,
                test_command="pytest",
                evidence_refs=["ci://beta/2"],
            ),
        )


def test_control_plane_api_portfolio_transfer_workflow() -> None:
    reset_portfolio_transfer_engine()
    client = TestClient(app)

    l3_resp = client.get("/api/v1/portfolio-transfer/capabilities/l3")
    assert l3_resp.status_code == 200
    assert "instructor-api-subsystem" in l3_resp.json()

    r1 = client.post(
        "/api/v1/portfolio-transfer/projects",
        json={
            "project_id": "proj-src",
            "name": "Source Service",
            "runtime": "python3.12",
            "languages": ["python"],
            "frameworks": ["fastapi"],
            "dependencies": {"pydantic": "2.8.0"},
            "env_vars": ["STRIPE_WEBHOOK_SECRET"],
        },
    )
    assert r1.status_code == 201

    r2 = client.post(
        "/api/v1/portfolio-transfer/projects",
        json={
            "project_id": "proj-dst",
            "name": "Destination Service",
            "runtime": "python3.12",
            "languages": ["python"],
            "frameworks": ["fastapi"],
            "dependencies": {"pydantic": "2.9.0"},
            "env_vars": ["STRIPE_WEBHOOK_SECRET"],
        },
    )
    assert r2.status_code == 201

    cap_resp = client.post(
        "/api/v1/portfolio-transfer/projects/proj-src/capabilities",
        json={"contract": _sample_contract().model_dump(mode="json")},
    )
    assert cap_resp.status_code == 201

    eval_resp = client.post(
        "/api/v1/portfolio-transfer/evaluate",
        json={
            "source_project_id": "proj-src",
            "destination_project_id": "proj-dst",
            "capability_name": "stripe-billing-webhook",
        },
    )
    assert eval_resp.status_code == 200
    assert eval_resp.json()["transferable"] is True

    xfer_resp = client.post(
        "/api/v1/portfolio-transfer/transfers",
        json={
            "source_project_id": "proj-src",
            "destination_project_id": "proj-dst",
            "capability_name": "stripe-billing-webhook",
            "actor": "api-operator",
        },
    )
    assert xfer_resp.status_code == 201
    transfer_id = xfer_resp.json()["transfer_id"]
    assert xfer_resp.json()["status"] == "transferred"

    ver_resp = client.post(
        f"/api/v1/portfolio-transfer/transfers/{transfer_id}/verify",
        json={
            "verifier_id": "dst-ci-runner",
            "independent_from_source": True,
            "tests_passed": True,
            "test_command": "pytest tests/test_billing.py",
            "test_summary": "All 9 destination tests passed",
            "checks_run": ["unit_tests", "contract_smoke"],
            "evidence_refs": ["ci://proj-dst/build-101"],
        },
    )
    assert ver_resp.status_code == 200
    assert ver_resp.json()["status"] == "verified"

    lineage_resp = client.get("/api/v1/portfolio-transfer/lineage/stripe-billing-webhook")
    assert lineage_resp.status_code == 200
    assert lineage_resp.json()["verified_projects"] == ["proj-dst"]
