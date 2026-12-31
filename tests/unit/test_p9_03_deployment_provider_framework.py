"""Unit and API tests for P9-03 — Deployment Provider Framework."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from packages.common_models.deployment_provider import (
    L3_VERIFIED_CAPABILITIES,
    DeploymentStatus,
    EnvironmentContract,
    IaCFormat,
    SecretContract,
)
from workers.deployment.environment_profiles import EnvironmentName
from workers.deployment.provider_framework import (
    DeploymentOptInError,
    DeploymentOrchestrator,
    EnvironmentContractError,
    ProviderNotFoundError,
    RollbackError,
)
from workers.security.approval_gates import (
    ApprovalBypassError,
    ApprovalDeniedError,
    ApprovalRequiredError,
)
from workers.security.secrets_management import (
    SecretAccessDeniedError,
    SecretLeakageError,
    SecretScope,
)

# Make apps/control-plane importable for route tests
_CONTROL_PLANE_DIR = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
if _CONTROL_PLANE_DIR not in sys.path:
    sys.path.insert(0, _CONTROL_PLANE_DIR)

from app.deployment_provider_routes import reset_deployment_orchestrator  # noqa: E402
from app.deployment_provider_routes import router as deployment_provider_router  # noqa: E402


def _sample_contract(
    *,
    project_id: str = "atlasdesk",
    environment: EnvironmentName = EnvironmentName.SANDBOX,
    opt_in_enabled: bool = True,
    secrets: list[SecretContract] | None = None,
    env_vars: dict[str, str] | None = None,
) -> EnvironmentContract:
    return EnvironmentContract(
        project_id=project_id,
        environment=environment,
        image_ref="ghcr.io/envior/atlasdesk:1.0.0",
        port=8080,
        cpu_units=512,
        memory_mb=1024,
        replicas=2,
        health_check_path="/health",
        smoke_paths=["/health", "/api/v1/status"],
        env_vars=env_vars or {"APP_ENV": environment.value, "LOG_LEVEL": "INFO"},
        secrets=secrets
        if secrets is not None
        else [
            SecretContract(
                name="DATABASE_URL",
                required=True,
                allowed_scopes=[SecretScope.EXECUTION],
                target_env_var="DATABASE_URL",
            )
        ],
        opt_in_enabled=opt_in_enabled,
        region="us-west-2",
        preview_ttl_minutes=60,
    )


def _approve_action(
    orch: DeploymentOrchestrator,
    *,
    provider_id: str,
    contract: EnvironmentContract,
    action: str,
    actor_id: str = "builder-agent",
    approver_id: str = "human-reviewer",
) -> str:
    resource = f"{provider_id}:{contract.project_id}:{contract.environment.value}"
    req = orch.request_deployment_approval(
        action=action,
        actor_id=actor_id,
        resource=resource,
        environment=contract.environment,
        reason=f"Approve {action} for {contract.project_id}",
    )
    orch.approve_request(req.request_id, approver_id=approver_id, approver_role="reviewer")
    return req.request_id


# ---------------------------------------------------------------------------
# 1. Provider interface & capability matrix
# ---------------------------------------------------------------------------


def test_capability_matrix_supports_multiple_providers_and_l3_reuse() -> None:
    orch = DeploymentOrchestrator()
    matrix = orch.capability_matrix()

    provider_ids = {p.provider_id for p in matrix.providers}
    assert len(provider_ids) >= 2
    assert {"aws_ecs_fargate", "docker_compose", "gcp_cloud_run"}.issubset(provider_ids)
    assert set(L3_VERIFIED_CAPABILITIES.keys()) == set(matrix.l3_capabilities_reused)

    by_id = {p.provider_id: p for p in matrix.providers}
    assert by_id["aws_ecs_fargate"].iac_formats == [IaCFormat.TERRAFORM_HCL]
    assert by_id["docker_compose"].iac_formats == [IaCFormat.DOCKER_COMPOSE]
    assert by_id["gcp_cloud_run"].iac_formats == [IaCFormat.KNATIVE_YAML]
    assert all(p.supports_preview and p.supports_rollback for p in matrix.providers)


def test_same_interface_deploys_across_at_least_two_providers() -> None:
    orch = DeploymentOrchestrator()
    orch.register_secret("DATABASE_URL", "postgresql://user:supersecretpass@db.internal:5432/app")

    for provider_id in ("aws_ecs_fargate", "docker_compose", "gcp_cloud_run"):
        contract = _sample_contract(environment=EnvironmentName.SANDBOX, opt_in_enabled=True)
        approval_id = _approve_action(
            orch,
            provider_id=provider_id,
            contract=contract,
            action="deploy",
        )
        record = orch.deploy(
            provider_id=provider_id,
            contract=contract,
            release_version="1.0.0",
            actor_id="builder-agent",
            approval_id=approval_id,
        )
        assert record.provider_id == provider_id
        assert record.status == DeploymentStatus.VERIFIED
        assert record.secret_names_bound == ["DATABASE_URL"]
        assert len(record.verification_evidence) == 1
        assert record.verification_evidence[0].overall_passed is True


def test_environment_and_provider_validation() -> None:
    orch = DeploymentOrchestrator()
    with pytest.raises(ProviderNotFoundError):
        orch.get_provider("nonexistent_cloud")

    prod_contract = _sample_contract(environment=EnvironmentName.PRODUCTION)
    with pytest.raises(EnvironmentContractError):
        orch.generate_iac("docker_compose", prod_contract)

    local_contract = _sample_contract(environment=EnvironmentName.LOCAL)
    with pytest.raises(EnvironmentContractError):
        orch.generate_iac("aws_ecs_fargate", local_contract)


# ---------------------------------------------------------------------------
# 2. Secret contracts, scoping, and zero-logging guarantees
# ---------------------------------------------------------------------------


def test_secret_contract_rejects_log_or_export_scopes() -> None:
    for forbidden in (
        SecretScope.LOG,
        SecretScope.PROMPT,
        SecretScope.ARTIFACT,
        SecretScope.EXPORT,
    ):
        with pytest.raises(ValidationError):
            SecretContract(name="API_KEY", allowed_scopes=[forbidden])


def test_credentials_are_scoped_and_never_logged_or_in_iac() -> None:
    secret_val = "sk-liveSecretValue9876543210abcdef"

    def leaky_probe(endpoint_url: str, path: str, revision_id: str) -> tuple[bool, int, float, str]:
        return True, 200, 9.0, f"OK {endpoint_url}{path} token={secret_val}"

    orch = DeploymentOrchestrator(probe_fn=leaky_probe)
    orch.register_secret("API_TOKEN", secret_val)

    contract = _sample_contract(
        environment=EnvironmentName.SANDBOX,
        secrets=[SecretContract(name="API_TOKEN", required=True)],
    )
    approval_id = _approve_action(
        orch,
        provider_id="aws_ecs_fargate",
        contract=contract,
        action="deploy",
    )
    record = orch.deploy(
        provider_id="aws_ecs_fargate",
        contract=contract,
        release_version="1.2.0",
        actor_id="builder-agent",
        approval_id=approval_id,
    )

    serialized = json.dumps(record.model_dump(mode="json"))
    assert secret_val not in serialized
    assert secret_val not in record.iac_artifact.content
    assert "[REDACTED]" in record.verification_evidence[0].health_check.detail


def test_missing_required_secret_or_secret_in_env_vars_blocks_deploy() -> None:
    orch = DeploymentOrchestrator()
    contract = _sample_contract(environment=EnvironmentName.SANDBOX)
    approval_id = _approve_action(
        orch,
        provider_id="aws_ecs_fargate",
        contract=contract,
        action="deploy",
    )

    with pytest.raises(SecretAccessDeniedError):
        orch.deploy(
            provider_id="aws_ecs_fargate",
            contract=contract,
            release_version="1.0.0",
            actor_id="builder-agent",
            approval_id=approval_id,
        )

    orch.register_secret("DATABASE_URL", "postgresql://u:p@db:5432/app")
    leaking_contract = _sample_contract(
        environment=EnvironmentName.SANDBOX,
        env_vars={"LEAKED": "sk-1234567890abcdefghij"},
    )
    with pytest.raises(SecretLeakageError):
        orch.deploy(
            provider_id="aws_ecs_fargate",
            contract=leaking_contract,
            release_version="1.0.0",
            actor_id="builder-agent",
            approval_id=approval_id,
        )


# ---------------------------------------------------------------------------
# 3. IaC generation & cost estimation
# ---------------------------------------------------------------------------


def test_iac_templates_and_cost_estimates_per_provider() -> None:
    orch = DeploymentOrchestrator()
    sandbox = _sample_contract(environment=EnvironmentName.SANDBOX)

    tf = orch.generate_iac("aws_ecs_fargate", sandbox, release_version="2.0.0")
    assert tf.iac_format == IaCFormat.TERRAFORM_HCL
    assert 'resource "aws_ecs_task_definition"' in tf.content
    assert "readonlyRootFilesystem = true" in tf.content
    assert "arn:aws:secretsmanager" in tf.content

    compose = orch.generate_iac("docker_compose", sandbox, release_version="2.0.0")
    assert compose.iac_format == IaCFormat.DOCKER_COMPOSE
    assert "read_only: true" in compose.content
    assert "no-new-privileges:true" in compose.content
    assert "external: true" in compose.content

    knative = orch.generate_iac("gcp_cloud_run", sandbox, release_version="2.0.0")
    assert knative.iac_format == IaCFormat.KNATIVE_YAML
    assert "kind: Service" in knative.content
    assert "secretKeyRef:" in knative.content

    aws_cost = orch.estimate_cost("aws_ecs_fargate", sandbox)
    gcp_cost = orch.estimate_cost("gcp_cloud_run", sandbox)
    local_cost = orch.estimate_cost(
        "docker_compose",
        _sample_contract(environment=EnvironmentName.LOCAL),
    )
    assert aws_cost.monthly_usd > 0
    assert gcp_cost.monthly_usd > 0
    assert local_cost.monthly_usd == 0.0
    assert len(aws_cost.line_items) >= 2


# ---------------------------------------------------------------------------
# 4. Opt-in & human approval gates
# ---------------------------------------------------------------------------


def test_deployment_requires_opt_in_and_human_approval() -> None:
    orch = DeploymentOrchestrator()
    orch.register_secret("DATABASE_URL", "postgresql://u:p@db:5432/app")

    opt_out_contract = _sample_contract(opt_in_enabled=False)
    with pytest.raises(DeploymentOptInError):
        orch.deploy(
            provider_id="aws_ecs_fargate",
            contract=opt_out_contract,
            release_version="1.0.0",
            actor_id="builder-agent",
            approval_id=None,
        )

    opt_in_contract = _sample_contract(opt_in_enabled=True)
    with pytest.raises(ApprovalRequiredError):
        orch.deploy(
            provider_id="aws_ecs_fargate",
            contract=opt_in_contract,
            release_version="1.0.0",
            actor_id="builder-agent",
            approval_id=None,
        )

    # Self-approval must be blocked
    req = orch.request_deployment_approval(
        action="deploy",
        actor_id="builder-agent",
        resource="aws_ecs_fargate:atlasdesk:sandbox",
        environment=EnvironmentName.SANDBOX,
    )
    with pytest.raises(ApprovalBypassError):
        orch.approve_request(req.request_id, approver_id="builder-agent", approver_role="reviewer")

    # Denied approval must block deployment
    orch.deny_request(req.request_id, approver_id="human-reviewer", approver_role="reviewer")
    with pytest.raises(ApprovalDeniedError):
        orch.deploy(
            provider_id="aws_ecs_fargate",
            contract=opt_in_contract,
            release_version="1.0.0",
            actor_id="builder-agent",
            approval_id=req.request_id,
        )


# ---------------------------------------------------------------------------
# 5. Preview deployment, rollback, and retained smoke/rollback evidence
# ---------------------------------------------------------------------------


def test_preview_deployment_and_rollback_retain_evidence() -> None:
    orch = DeploymentOrchestrator()
    orch.register_secret("DATABASE_URL", "postgresql://u:p@db:5432/app")
    contract = _sample_contract(environment=EnvironmentName.SANDBOX, opt_in_enabled=True)

    # Preview deployment
    preview_approval = _approve_action(
        orch,
        provider_id="gcp_cloud_run",
        contract=contract,
        action="deploy_preview",
    )
    preview = orch.deploy_preview(
        provider_id="gcp_cloud_run",
        contract=contract,
        release_version="1.0.0-rc1",
        actor_id="builder-agent",
        approval_id=preview_approval,
    )
    assert preview.is_preview is True
    assert preview.status == DeploymentStatus.PREVIEW
    assert ".a.run.app" in preview.endpoint_url
    assert len(preview.verification_evidence) == 1

    # Deploy v1 then v2 on the same deployment_id
    deploy_approval = _approve_action(
        orch,
        provider_id="aws_ecs_fargate",
        contract=contract,
        action="deploy",
    )
    v1 = orch.deploy(
        provider_id="aws_ecs_fargate",
        contract=contract,
        release_version="1.0.0",
        actor_id="builder-agent",
        approval_id=deploy_approval,
    )
    rev1 = v1.revision_id

    v2 = orch.deploy(
        provider_id="aws_ecs_fargate",
        contract=contract,
        release_version="1.1.0",
        actor_id="builder-agent",
        approval_id=deploy_approval,
        existing_deployment_id=v1.deployment_id,
    )
    rev2 = v2.revision_id
    assert rev1 != rev2

    # Rollback without approval must fail
    with pytest.raises(ApprovalRequiredError):
        orch.rollback(
            deployment_id=v1.deployment_id,
            target_revision=rev1,
            actor_id="builder-agent",
            approval_id=None,
        )

    # Rollback to unknown revision fails
    rollback_approval = _approve_action(
        orch,
        provider_id="aws_ecs_fargate",
        contract=contract,
        action="rollback",
    )
    with pytest.raises(RollbackError):
        orch.rollback(
            deployment_id=v1.deployment_id,
            target_revision="rev_unknown",
            actor_id="builder-agent",
            approval_id=rollback_approval,
        )

    # Approved rollback succeeds and retains both rollback and post-rollback smoke evidence
    rb = orch.rollback(
        deployment_id=v1.deployment_id,
        target_revision=rev1,
        actor_id="builder-agent",
        approval_id=rollback_approval,
        reason="Latency regression in 1.1.0",
    )
    assert rb.succeeded is True
    assert rb.from_revision == rev2
    assert rb.to_revision == rev1
    assert rb.post_rollback_verification is not None
    assert rb.post_rollback_verification.overall_passed is True

    bundle = orch.get_evidence_bundle(v1.deployment_id)
    assert bundle.current_revision == rev1
    assert bundle.status == DeploymentStatus.ROLLED_BACK
    assert len(bundle.smoke_evidence) == 3  # v1 deploy + v2 deploy + post-rollback
    assert len(bundle.rollback_evidence) == 1
    assert bundle.rollback_evidence[0].rollback_id == rb.rollback_id


def test_failed_smoke_check_marks_deployment_failed_and_retains_evidence() -> None:
    def failing_probe(
        endpoint_url: str, path: str, revision_id: str
    ) -> tuple[bool, int, float, str]:
        if path == "/api/v1/status":
            return False, 503, 45.0, "Service unavailable"
        return True, 200, 10.0, "Healthy"

    orch = DeploymentOrchestrator(probe_fn=failing_probe)
    orch.register_secret("DATABASE_URL", "postgresql://u:p@db:5432/app")
    contract = _sample_contract(environment=EnvironmentName.SANDBOX, opt_in_enabled=True)
    approval_id = _approve_action(
        orch,
        provider_id="docker_compose",
        contract=contract,
        action="deploy",
    )
    record = orch.deploy(
        provider_id="docker_compose",
        contract=contract,
        release_version="1.0.0",
        actor_id="builder-agent",
        approval_id=approval_id,
    )
    assert record.status == DeploymentStatus.FAILED
    assert len(record.verification_evidence) == 1
    assert record.verification_evidence[0].overall_passed is False


# ---------------------------------------------------------------------------
# 6. FastAPI Control Plane API routes
# ---------------------------------------------------------------------------


def test_control_plane_api_end_to_end() -> None:
    reset_deployment_orchestrator()
    app = FastAPI()
    app.include_router(deployment_provider_router)
    client = TestClient(app)

    # Matrix & L3 capabilities
    r = client.get("/api/v1/deployments/providers/matrix")
    assert r.status_code == 200
    assert len(r.json()["providers"]) >= 2

    r = client.get("/api/v1/deployments/providers/capabilities/l3")
    assert r.status_code == 200
    assert "instructor-container-blueprint" in r.json()

    # Register secret — value must never be echoed
    secret_value = "ghp_secretTokenValue1234567890abcd"
    r = client.post(
        "/api/v1/deployments/providers/secrets",
        json={"name": "DATABASE_URL", "value": secret_value},
    )
    assert r.status_code == 201
    assert secret_value not in r.text

    contract_payload = _sample_contract(
        environment=EnvironmentName.SANDBOX,
        opt_in_enabled=True,
    ).model_dump(mode="json")

    # IaC & cost estimate
    r = client.post(
        "/api/v1/deployments/providers/iac",
        json={
            "provider_id": "aws_ecs_fargate",
            "contract": contract_payload,
            "release_version": "1.0.0",
        },
    )
    assert r.status_code == 200
    assert r.json()["iac_format"] == "terraform_hcl"
    assert secret_value not in r.text

    r = client.post(
        "/api/v1/deployments/providers/cost-estimate",
        json={"provider_id": "aws_ecs_fargate", "contract": contract_payload},
    )
    assert r.status_code == 200
    assert r.json()["monthly_usd"] > 0

    # Unapproved deploy must return 403
    r = client.post(
        "/api/v1/deployments/providers/deploy",
        json={
            "provider_id": "aws_ecs_fargate",
            "contract": contract_payload,
            "release_version": "1.0.0",
            "actor_id": "builder-agent",
        },
    )
    assert r.status_code == 403

    # Create + approve request, then deploy
    r = client.post(
        "/api/v1/deployments/providers/approvals",
        json={
            "action": "deploy",
            "actor_id": "builder-agent",
            "resource": "aws_ecs_fargate:atlasdesk:sandbox",
            "environment": "sandbox",
            "reason": "Deploy sandbox release",
        },
    )
    assert r.status_code == 201
    approval_id = r.json()["request_id"]

    r = client.post(
        f"/api/v1/deployments/providers/approvals/{approval_id}/approve",
        json={"approver_id": "human-reviewer", "approver_role": "reviewer", "note": "LGTM"},
    )
    assert r.status_code == 200
    assert r.json()["status"] == "approved"

    r = client.post(
        "/api/v1/deployments/providers/deploy",
        json={
            "provider_id": "aws_ecs_fargate",
            "contract": contract_payload,
            "release_version": "1.0.0",
            "actor_id": "builder-agent",
            "approval_id": approval_id,
        },
    )
    assert r.status_code == 201
    dep_id = r.json()["deployment_id"]
    assert r.json()["status"] == "verified"
    assert secret_value not in r.text

    # Run additional smoke check & fetch evidence bundle
    r = client.post(
        f"/api/v1/deployments/providers/records/{dep_id}/smoke-check",
        json={"extra_endpoints": ["/ready"]},
    )
    assert r.status_code == 200
    assert r.json()["overall_passed"] is True

    r = client.get(f"/api/v1/deployments/providers/records/{dep_id}/evidence")
    assert r.status_code == 200
    assert len(r.json()["smoke_evidence"]) == 2
