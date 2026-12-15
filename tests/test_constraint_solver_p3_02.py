"""P3-02 — Constraint and compatibility solver unit & API tests."""

from __future__ import annotations

import copy
from datetime import UTC, datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.common_models.capability_contract import (
    CapabilityContract,
    CapabilityProvenance,
    DependencySpec,
    InterfaceContract,
    PerformanceProfile,
    RuntimeConstraints,
    TrustProfile,
    VerificationProfile,
)
from packages.common_models.rbac import Role
from workers.foundry.architecture_alternatives import L3_VERIFIED_CAPABILITIES
from workers.foundry.constraint_solver import (
    SolverOutcome,
    TargetConstraints,
    ViolationSeverity,
    solve_constraints,
    specs_are_compatible,
)


def _l3_by_name(name: str) -> dict:
    for item in L3_VERIFIED_CAPABILITIES:
        if item["name"] == name:
            return copy.deepcopy(item)
    raise KeyError(name)


# ---------------------------------------------------------------------------
# 1. Version & Runtime Constraints
# ---------------------------------------------------------------------------


def test_version_spec_intersection_edge_cases() -> None:
    assert specs_are_compatible([">=2.0,<3.0", ">=2.5,<4.0"])
    assert specs_are_compatible(["~=2.5.0", ">=2.5.2,<2.6.0"])
    assert specs_are_compatible(["^1.2.0", ">=1.4.0,<2.0.0"])
    assert not specs_are_compatible([">=2.0,<3.0", ">=1.10,<2.0"])
    assert not specs_are_compatible(["==2.0.0", "!=2.0.0"])
    assert not specs_are_compatible([">2.0.0", "<=2.0.0"])


def test_rejects_runtime_and_version_incompatibilities() -> None:
    components = [
        {
            "name": "legacy-worker",
            "version": "1.0.0",
            "languages": ["python"],
            "runtime": "python>=3.8,<3.11",
            "license": "MIT",
        },
        {
            "name": "modern-api",
            "version": "2.0.0",
            "languages": ["python"],
            "runtime": "python>=3.12",
            "version_constraints": {"legacy-worker": ">=2.0.0"},
            "license": "Apache-2.0",
        },
    ]
    result = solve_constraints(
        components=components,
        target=TargetConstraints(language="python", runtime="python3.12"),
    )
    assert not result.feasible
    assert result.outcome == SolverOutcome.INFEASIBLE
    codes = {v.code for v in result.blocking_violations}
    assert "RUNTIME_VERSION_CONFLICT" in codes
    assert "CROSS_COMPONENT_RUNTIME_CONFLICT" in codes
    assert "COMPONENT_VERSION_MISMATCH" in codes
    assert result.dimension_status["version_runtime"] == "infeasible"
    assert all(v.explanation and v.resolutions for v in result.blocking_violations)


# ---------------------------------------------------------------------------
# 2. Naming Normalization (Compatible combinations NOT rejected for naming)
# ---------------------------------------------------------------------------


def test_compatible_combinations_not_rejected_due_to_naming_differences() -> None:
    components = [
        {
            "name": "instructor-data-models",
            "version": "1.2.0",
            "languages": ["Python3"],
            "runtime": "Python >=3.11",
            "framework": "Fast-API",
            "database": "Postgres",
            "api_style": "RESTful",
            "auth_model": "Bearer-JWT",
            "license": "MIT License",
            "permissions": ["read_users"],
            "dependencies": {"pydantic_core": ">=2.0,<3.0"},
            "produces_schemas": {
                "UserProfile": {
                    "version": "1.0.0",
                    "fields": {
                        "userId": "str",
                        "emailAddress": "string",
                        "loginCount": "int",
                        "isActive": "bool",
                    },
                }
            },
        },
        {
            "name": "instructor-api-subsystem",
            "version": "1.2.0",
            "languages": ["py"],
            "runtime": "cpython-3.12",
            "framework": "fast_api",
            "database": "postgresql",
            "api_style": "http-json",
            "auth_model": "jwt",
            "license": "Apache 2.0",
            "permissions": ["users:read"],
            "capability_dependencies": ["instructor_data_models"],
            "dependencies": {"pydantic-core": ">=2.1,<3.0"},
            "consumes_schemas": {
                "user_profile": {
                    "version": "1.0.0",
                    "fields": {
                        "user_id": "string",
                        "email_address": "varchar",
                        "login_count": "integer",
                        "is_active": "boolean",
                    },
                    "required": ["user_id", "email_address"],
                }
            },
        },
    ]
    target = TargetConstraints(
        language="python",
        runtime="python3.12",
        framework="FastAPI",
        database="pg",
        api_style="openapi",
        auth_model="bearer",
        allowed_permissions=["users.read"],
        dependencies={"pydantic.core": ">=2.2,<3.0"},
    )
    result = solve_constraints(components=components, target=target)
    assert result.feasible
    assert result.outcome == SolverOutcome.FEASIBLE
    assert result.violations == []
    assert result.adapters == []
    assert all(status == "satisfied" for status in result.dimension_status.values())


# ---------------------------------------------------------------------------
# 3. API / Schema Compatibility & Dependency Conflicts
# ---------------------------------------------------------------------------


def test_rejects_incompatible_schema_and_table_collision() -> None:
    components = [
        {
            "name": "producer-svc",
            "languages": ["python"],
            "license": "MIT",
            "tables": ["audit_logs"],
            "produces_schemas": {
                "OrderEvent": {
                    "version": "1.0.0",
                    "fields": {"order_id": "string", "amount": "string"},
                }
            },
        },
        {
            "name": "consumer-svc",
            "languages": ["python"],
            "license": "MIT",
            "tables": ["audit-logs"],
            "consumes_schemas": {
                "order_event": {
                    "version": "1.0.0",
                    "fields": {
                        "order_id": "string",
                        "amount": "number",
                        "currency": "string",
                    },
                    "required": ["order_id", "amount", "currency"],
                }
            },
        },
    ]
    result = solve_constraints(components=components, target=TargetConstraints())
    assert not result.feasible
    codes = {v.code for v in result.blocking_violations}
    assert "SCHEMA_TABLE_COLLISION" in codes
    assert "SCHEMA_INCOMPATIBLE" in codes
    schema_viol = next(v for v in result.blocking_violations if v.code == "SCHEMA_INCOMPATIBLE")
    assert "currency" in schema_viol.evidence["missing_fields"]
    assert schema_viol.evidence["type_mismatches"][0]["field"] == "amount"


def test_rejects_dependency_version_conflict_missing_dep_and_explicit_conflict() -> None:
    components = [
        {
            "name": "instructor-api-subsystem",
            "languages": ["python"],
            "license": "MIT",
            "capability_dependencies": ["instructor-data-models"],
            "dependencies": {"pydantic": ">=2.0,<3.0"},
            "conflicts": ["legacy-validator"],
        },
        {
            "name": "legacy-validator",
            "languages": ["python"],
            "license": "MIT",
            "dependencies": {"Pydantic": ">=1.10,<2.0"},
        },
    ]
    result = solve_constraints(components=components, target=TargetConstraints())
    assert not result.feasible
    codes = {v.code for v in result.blocking_violations}
    assert "DEPENDENCY_VERSION_CONFLICT" in codes
    assert "MISSING_CAPABILITY_DEPENDENCY" in codes
    assert "EXPLICIT_COMPONENT_CONFLICT" in codes
    assert result.resolutions  # Provides candidate resolutions


# ---------------------------------------------------------------------------
# 4. License Compatibility
# ---------------------------------------------------------------------------


def test_rejects_blocked_and_pairwise_incompatible_licenses() -> None:
    components = [
        {"name": "cap-apache", "languages": ["python"], "license": "Apache-2.0"},
        {"name": "cap-gpl2", "languages": ["python"], "license": "GPL-2.0-only"},
        {"name": "cap-agpl", "languages": ["python"], "license": "AGPL-3.0"},
    ]
    result = solve_constraints(
        components=components,
        target=TargetConstraints(license_policy="permissive_only"),
    )
    assert not result.feasible
    codes = {v.code for v in result.blocking_violations}
    assert "BLOCKED_LICENSE" in codes
    assert "PAIRWISE_LICENSE_INCOMPATIBILITY" in codes
    assert result.dimension_status["license"] == "infeasible"


# ---------------------------------------------------------------------------
# 5. Security & Permission Constraints
# ---------------------------------------------------------------------------


def test_rejects_security_and_permission_violations() -> None:
    components = [
        {
            "name": "unsafe-agent",
            "languages": ["python"],
            "license": "MIT",
            "quarantined": True,
            "critical_findings": 2,
            "permissions": ["host:shell", "billing:write"],
            "external_services": ["unapproved-saas"],
            "data_access": ["pii"],
            "requires_outbound_network": True,
            "auth_model": "api_key",
        }
    ]
    target = TargetConstraints(
        allowed_permissions=["billing:read"],
        disallowed_services=["unapproved-saas"],
        disallowed_data_access=["pii"],
        airgapped=True,
        auth_model="oidc",
        strict_auth=True,
    )
    result = solve_constraints(components=components, target=target)
    assert not result.feasible
    codes = {v.code for v in result.blocking_violations}
    assert {
        "QUARANTINED_COMPONENT",
        "CRITICAL_SECURITY_FINDINGS",
        "FORBIDDEN_PERMISSION",
        "UNGRANTED_PERMISSION",
        "DISALLOWED_EXTERNAL_SERVICE",
        "DISALLOWED_DATA_ACCESS",
        "AIRGAP_NETWORK_VIOLATION",
        "AUTH_MODEL_INCOMPATIBLE",
    }.issubset(codes)


# ---------------------------------------------------------------------------
# 6. Resource & Deployment Constraints
# ---------------------------------------------------------------------------


def test_rejects_resource_budget_and_deployment_violations() -> None:
    components = [
        {
            "name": "qdrant-client-data-models",
            "languages": ["python"],
            "license": "Apache-2.0",
            "memory_mb": 1024,
            "cpu_cores": 2.0,
            "latency_ms_p95": 180.0,
            "monthly_cost_usd": 120.0,
            "stateful": True,
            "requires_gpu": True,
            "requires_root": True,
        },
        {
            "name": "stripe-python-api-subsystem",
            "languages": ["python"],
            "license": "MIT",
            "memory_mb": 512,
            "cpu_cores": 1.0,
            "latency_ms_p95": 90.0,
            "monthly_cost_usd": 50.0,
        },
    ]
    target = TargetConstraints(
        deployment_target="serverless",
        require_non_root=True,
        gpu_available=False,
        max_memory_mb=1024,
        max_cpu_cores=2.0,
        max_latency_ms_p95=200.0,
        max_monthly_cost_usd=100.0,
    )
    result = solve_constraints(components=components, target=target)
    assert not result.feasible
    codes = {v.code for v in result.blocking_violations}
    assert {
        "MEMORY_BUDGET_EXCEEDED",
        "CPU_BUDGET_EXCEEDED",
        "LATENCY_BUDGET_EXCEEDED",
        "COST_BUDGET_EXCEEDED",
        "ROOT_CONTAINER_DISALLOWED",
        "GPU_UNAVAILABLE",
        "STATEFUL_ON_STATELESS_TARGET",
    }.issubset(codes)
    assert result.resource_summary["total_memory_mb"] == 1536


# ---------------------------------------------------------------------------
# 7. Adapter Feasibility & Cost
# ---------------------------------------------------------------------------


def test_adapter_feasibility_within_and_over_budget() -> None:
    components = [
        {
            "name": "grpc-billing",
            "languages": ["python"],
            "license": "MIT",
            "api_style": "grpc",
            "database": "mongodb",
            "auth_model": "api_key",
        }
    ]
    # Within adapter budget -> feasible_with_adapters
    ok_result = solve_constraints(
        components=components,
        target=TargetConstraints(
            api_style="rest",
            database="postgresql",
            auth_model="oidc",
            allow_adapters=True,
            max_adapters=5,
            max_adapter_cost=20.0,
        ),
    )
    assert ok_result.feasible
    assert ok_result.outcome == SolverOutcome.FEASIBLE_WITH_ADAPTERS
    assert len(ok_result.adapters) == 3
    assert ok_result.total_adapter_cost == 11.5
    assert all(v.severity == ViolationSeverity.ADAPTABLE for v in ok_result.violations)

    # Exceeds adapter cost budget -> infeasible
    over_budget = solve_constraints(
        components=components,
        target=TargetConstraints(
            api_style="rest",
            database="postgresql",
            auth_model="oidc",
            allow_adapters=True,
            max_adapter_cost=5.0,
        ),
    )
    assert not over_budget.feasible
    assert any(v.code == "ADAPTER_COST_EXCEEDED" for v in over_budget.blocking_violations)

    # Adapters disallowed -> infeasible
    disallowed = solve_constraints(
        components=components,
        target=TargetConstraints(
            api_style="rest",
            database="postgresql",
            auth_model="oidc",
            allow_adapters=False,
        ),
    )
    assert not disallowed.feasible
    assert any(v.code == "ADAPTERS_DISALLOWED" for v in disallowed.blocking_violations)
    assert all(not a.feasible for a in disallowed.adapters)


# ---------------------------------------------------------------------------
# 8. Reuse of L3_VERIFIED_CAPABILITIES, CapabilityContract, & Determinism
# ---------------------------------------------------------------------------


def test_reuses_l3_verified_capabilities_and_is_deterministic() -> None:
    l3_subset = [
        _l3_by_name("instructor-data-models"),
        _l3_by_name("instructor-api-subsystem"),
        _l3_by_name("instructor-container-blueprint"),
        _l3_by_name("resend-python-container-blueprint"),
        _l3_by_name("openai-swarm-data-models"),
        _l3_by_name("qdrant-client-data-models"),
        _l3_by_name("unleash-client-python-container-blueprint"),
        _l3_by_name("stripe-python-api-subsystem"),
    ]
    target = TargetConstraints(language="python", runtime="python3.12")
    r1 = solve_constraints(components=l3_subset, target=target)
    r2 = solve_constraints(components=list(reversed(l3_subset)), target=target)

    assert r1.feasible
    assert r1.outcome == SolverOutcome.FEASIBLE
    assert r1.determinism_hash == r2.determinism_hash
    assert r1.model_dump() == r2.model_dump()


def test_accepts_canonical_capability_contract_models() -> None:
    contract = CapabilityContract(
        name="instructor-data-models",
        version="2.1.0",
        level="component",
        purpose="Structured Pydantic extraction models",
        interface_contract=InterfaceContract(api_contracts=["REST /extract"]),
        runtime_constraints=RuntimeConstraints(
            runtime="python>=3.11",
            languages=["python"],
            frameworks=["fastapi"],
        ),
        dependencies=[DependencySpec(name="pydantic", version_spec=">=2.0,<3.0")],
        trust_profile=TrustProfile(permissions=["models:read"]),
        provenance=CapabilityProvenance(
            source_repo="https://github.com/jxnl/instructor",
            source_commit="abcdef1",
            license="MIT",
        ),
        performance=PerformanceProfile(memory_mb=128, cpu_profile="500m", latency_ms_p95=25.0),
        verification=VerificationProfile(
            tests_passed=True,
            maturity="L3",
            confidence=0.95,
            validation_date=datetime.now(UTC),
        ),
    )
    res = solve_constraints(
        components=[contract],
        target=TargetConstraints(
            language="python",
            runtime="python3.12",
            max_memory_mb=512,
            max_cpu_cores=1.0,
        ),
    )
    assert res.feasible
    assert res.resource_summary["total_memory_mb"] == 128
    assert res.resource_summary["total_cpu_cores"] == 0.5


# ---------------------------------------------------------------------------
# 9. Control Plane API Endpoint Test
# ---------------------------------------------------------------------------


def test_control_plane_solve_constraints_endpoint() -> None:
    import sys
    from pathlib import Path

    cp_root = str(Path(__file__).resolve().parents[1] / "apps" / "control-plane")
    if cp_root not in sys.path:
        sys.path.insert(0, cp_root)

    from app.foundry_routes import _REQUIRE_COMPOSITION_AUTH, router

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[_REQUIRE_COMPOSITION_AUTH.dependency] = lambda: Role.PLATFORM_ADMIN

    client = TestClient(app)
    resp = client.post(
        "/api/v1/compositions/solve-constraints",
        json={
            "components": [
                {
                    "name": "instructor-api-subsystem",
                    "languages": ["python"],
                    "license": "MIT",
                    "dependencies": {"pydantic": ">=2.0,<3.0"},
                },
                {
                    "name": "legacy-lib",
                    "languages": ["python"],
                    "license": "MIT",
                    "dependencies": {"pydantic": ">=1.10,<2.0"},
                },
            ],
            "target": {"language": "python", "runtime": "python3.12"},
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["feasible"] is False
    assert body["outcome"] == "infeasible"
    assert any(v["code"] == "DEPENDENCY_VERSION_CONFLICT" for v in body["blocking_violations"])
    assert len(body["determinism_hash"]) == 64
