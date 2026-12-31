"""Unit and API tests for P3-01 Architecture Option Generator."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.common_models.architecture_options import (
    ArchitectureStyle,
    OptionApprovalStatus,
)
from packages.common_models.project_contract import (
    DataEntity,
    DataSensitivity,
    ExternalIntegration,
    OperationalConstraints,
    ProblemStatement,
    ProjectContract,
    Requirement,
    RequirementPriority,
    SecurityAndCompliance,
)
from workers.foundry.architecture_option_generator import (
    approve_architecture_option,
    compare_architecture_options,
    generate_architecture_options,
)


def _load_architecture_routes():
    routes_path = (
        Path(__file__).resolve().parents[2]
        / "apps"
        / "control-plane"
        / "app"
        / "architecture_routes.py"
    )
    spec = importlib.util.spec_from_file_location("architecture_routes", routes_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _sample_project_contract() -> ProjectContract:
    return ProjectContract(
        project_id="proj-ai-saas-01",
        slug="ai-saas-billing-platform",
        name="AI SaaS Billing & Knowledge Platform",
        problem=ProblemStatement(
            summary="Provide structured LLM workflows with billing, vector search, email alerts, and rollout flags.",
            desired_outcome="Production-ready multi-tenant AI SaaS platform.",
            target_domain="b2b-saas",
        ),
        requirements=[
            Requirement(
                id="req-llm",
                title="LLM structured-output API",
                description="Expose FastAPI endpoints returning validated structured LLM outputs.",
                priority=RequirementPriority.MUST,
            ),
            Requirement(
                id="req-billing",
                title="Stripe billing and subscriptions",
                description="Handle customer billing, payments, and subscription lifecycle.",
                priority=RequirementPriority.MUST,
            ),
            Requirement(
                id="req-vector",
                title="Vector-db semantic search",
                description="Store embeddings and run semantic retrieval.",
                priority=RequirementPriority.MUST,
            ),
            Requirement(
                id="req-email",
                title="Transactional email notifications",
                description="Send onboarding and billing email alerts.",
                priority=RequirementPriority.MUST,
            ),
            Requirement(
                id="req-flags",
                title="Feature-flags rollout",
                description="Progressive rollout via feature flags.",
                priority=RequirementPriority.SHOULD,
            ),
            Requirement(
                id="req-agents",
                title="Multi-agent orchestration",
                description="Coordinate specialist agents for complex tasks.",
                priority=RequirementPriority.SHOULD,
            ),
            Requirement(
                id="req-custom",
                title="quantum-ledger-reconciler",
                description="Proprietary reconciliation workflow.",
                priority=RequirementPriority.SHOULD,
            ),
        ],
        data_entities=[
            DataEntity(name="CustomerAccount", sensitivity=DataSensitivity.PII),
            DataEntity(name="KnowledgeDocument", sensitivity=DataSensitivity.CONFIDENTIAL),
        ],
        integrations=[
            ExternalIntegration(name="Stripe", provider="stripe", kind="billing"),
            ExternalIntegration(name="Resend", provider="resend", kind="email"),
        ],
        constraints=OperationalConstraints(
            hosting_target="aws_ecs_fargate",
            budget_usd_monthly=400.0,
            latency_slo_ms=180,
            availability_slo_pct=99.5,
        ),
        security_compliance=SecurityAndCompliance(
            security_requirements=["RBAC", "TLS 1.3"],
            compliance_frameworks=["SOC2"],
        ),
    )


def test_generates_multiple_viable_options_reusing_all_l3_capabilities() -> None:
    contract = _sample_project_contract()
    option_set = generate_architecture_options(contract)

    assert option_set.project_id == contract.project_id
    assert option_set.verified_pool_size == 8
    assert len(option_set.options) == 3
    assert option_set.viable_count >= 2
    assert option_set.no_viable_explanation is None
    assert option_set.recommended_option_id is not None
    assert option_set.approval_status == OptionApprovalStatus.PENDING

    modular = next(o for o in option_set.options if o.style == ArchitectureStyle.MODULAR_REUSE)
    reused_names = {c["name"] for c in modular.reused_capabilities}
    expected_l3 = {
        "instructor-container-blueprint",
        "instructor-data-models",
        "instructor-api-subsystem",
        "resend-python-container-blueprint",
        "openai-swarm-data-models",
        "qdrant-client-data-models",
        "unleash-client-python-container-blueprint",
        "stripe-python-api-subsystem",
    }
    assert expected_l3.issubset(reused_names)
    assert any("quantum-ledger-reconciler" in item for item in modular.custom_work)

    # Every option must include all P3-01 required architecture artifacts.
    for opt in option_set.options:
        assert opt.diagram.nodes and opt.diagram.edges
        assert opt.diagram.mermaid.startswith("flowchart LR")
        assert opt.stack.language == "python" and opt.stack.runtime_version
        assert opt.stack.packages
        assert len(opt.trust_boundaries) >= 1
        assert all(len(tb.controls) >= 2 for tb in opt.trust_boundaries)
        assert opt.persistence.primary_store
        assert "CustomerAccount" in opt.persistence.entities
        assert opt.deployment.model and opt.deployment.units
        assert opt.reliability.target_availability_pct >= 99.0
        assert opt.reliability.health_checks
        assert opt.cost_complexity.monthly_cost_usd_max >= opt.cost_complexity.monthly_cost_usd_min
        assert 1 <= opt.cost_complexity.complexity_score <= 10
        assert opt.trade_off_risk.pros and opt.trade_off_risk.cons and opt.trade_off_risk.risks

    # ADRs and comparison matrix are automatically produced.
    assert len(option_set.adrs) >= 2
    assert any(adr.adr_id == "adr-001-architecture-style" for adr in option_set.adrs)
    assert any(adr.adr_id == "adr-002-catalog-reuse-boundary" for adr in option_set.adrs)
    assert len(option_set.comparison.rows) == 3
    assert sum(1 for r in option_set.comparison.rows if r.recommended) == 1


def test_mandatory_availability_and_budget_constraints_filter_options() -> None:
    option_set = generate_architecture_options(
        {
            "project_id": "proj-ha-budget",
            "project_name": "High Availability Moderate Budget App",
            "requirements": ["billing", "email", "llm structured-output"],
            "constraints": {
                "budget_usd_monthly": 150.0,
                "availability_slo_pct": 99.9,
            },
        }
    )

    by_style = {o.style: o for o in option_set.options}
    # Monolith has 99.5% availability -> fails mandatory 99.9% SLO.
    assert by_style[ArchitectureStyle.MONOLITH_FIRST].viable is False
    # Service-oriented costs >= $220/mo -> fails mandatory $150/mo budget.
    assert by_style[ArchitectureStyle.SERVICE_ORIENTED].viable is False
    # Modular reuse meets both 99.9% availability and <= $150/mo baseline cost.
    assert by_style[ArchitectureStyle.MODULAR_REUSE].viable is True
    assert option_set.viable_count == 1
    assert option_set.recommended_option_id == by_style[ArchitectureStyle.MODULAR_REUSE].option_id


def test_explains_when_no_option_satisfies_mandatory_constraints() -> None:
    option_set = generate_architecture_options(
        {
            "project_id": "proj-impossible",
            "project_name": "Impossible Constraints App",
            "requirements": ["billing", "vector-db"],
            "constraints": {
                "budget_usd_monthly": 5.0,
                "forbidden_stack": ["python"],
            },
        }
    )

    assert option_set.viable_count == 0
    assert option_set.recommended_option_id is None
    assert option_set.no_viable_explanation is not None
    assert (
        "No architecture option satisfied all mandatory constraints"
        in option_set.no_viable_explanation
    )
    assert "budget" in option_set.no_viable_explanation.lower()
    assert "forbidden" in option_set.no_viable_explanation.lower()
    assert all(not opt.viable for opt in option_set.options)
    assert any("Blocked architecture selection" in adr.title for adr in option_set.adrs)


def test_user_can_compare_and_approve_option_with_adr_recording() -> None:
    option_set = generate_architecture_options(_sample_project_contract())
    matrix = compare_architecture_options(option_set)
    assert len(matrix.rows) == 3

    chosen_id = "alt-monolith-minimal"
    updated = approve_architecture_option(
        option_set,
        chosen_id,
        approver="architect@envior.dev",
        notes="Start simple for MVP, migrate to modular later.",
    )

    assert updated.approval_status == OptionApprovalStatus.APPROVED
    assert updated.approved_option_id == chosen_id
    assert updated.approved_by == "architect@envior.dev"
    assert updated.approved_at is not None

    style_adr = next(a for a in updated.adrs if a.adr_id == "adr-001-architecture-style")
    assert style_adr.status == "superseded"
    approval_adrs = [a for a in updated.adrs if a.adr_id.startswith("adr-approval-")]
    assert len(approval_adrs) == 1
    assert approval_adrs[0].status == "accepted"
    assert approval_adrs[0].linked_option_id == chosen_id
    assert approval_adrs[0].decided_by == "architect@envior.dev"


def test_cannot_approve_non_viable_option_without_explicit_override() -> None:
    option_set = generate_architecture_options(
        {
            "project_id": "proj-strict",
            "project_name": "Strict Budget",
            "requirements": ["billing"],
            "constraints": {"budget_usd_monthly": 1.0},
        }
    )

    with pytest.raises(ValueError, match="Cannot approve non-viable option"):
        approve_architecture_option(
            option_set,
            "alt-modular-reuse",
            approver="lead@envior.dev",
        )

    overridden = approve_architecture_option(
        option_set,
        "alt-modular-reuse",
        approver="lead@envior.dev",
        notes="Executive budget waiver granted.",
        allow_non_viable_override=True,
    )
    assert overridden.approval_status == OptionApprovalStatus.APPROVED
    assert any("override" in a.title.lower() for a in overridden.adrs)


def test_control_plane_architecture_options_api_end_to_end() -> None:
    routes = _load_architecture_routes()
    routes.reset_architecture_option_store()

    app = FastAPI()
    app.include_router(routes.router)
    client = TestClient(app)

    gen_resp = client.post(
        "/api/v1/architecture/options/generate",
        json={
            "project_id": "proj-api-01",
            "project_name": "API Generated Platform",
            "requirements": ["llm structured-output", "billing", "vector-db", "email"],
            "constraints": {"budget_usd_monthly": 500.0, "availability_slo_pct": 99.5},
        },
    )
    assert gen_resp.status_code == 201
    data = gen_resp.json()
    option_set_id = data["option_set_id"]
    assert data["viable_count"] >= 2
    assert len(data["options"]) == 3

    get_resp = client.get(f"/api/v1/architecture/options/{option_set_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["option_set_id"] == option_set_id

    cmp_resp = client.get(f"/api/v1/architecture/options/{option_set_id}/compare")
    assert cmp_resp.status_code == 200
    assert len(cmp_resp.json()["rows"]) == 3

    approve_resp = client.post(
        f"/api/v1/architecture/options/{option_set_id}/approve",
        json={
            "option_id": data["recommended_option_id"],
            "approver": "owner@envior.dev",
            "notes": "Approved recommended modular reuse architecture.",
        },
    )
    assert approve_resp.status_code == 200
    assert approve_resp.json()["approval_status"] == "approved"

    adrs_resp = client.get(f"/api/v1/architecture/options/{option_set_id}/adrs")
    assert adrs_resp.status_code == 200
    assert any(
        a["status"] == "accepted" and a["adr_id"].startswith("adr-approval-")
        for a in adrs_resp.json()
    )

    missing_resp = client.get("/api/v1/architecture/options/nonexistent-id")
    assert missing_resp.status_code == 404
