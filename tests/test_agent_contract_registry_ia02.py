"""PR IA-02 — Unit and Control-Plane API tests for Standardized Agent Contract System."""

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.agent_orchestration import (
    L3_VERIFIED_CAPABILITIES,
    AgentContractEngine,
    AgentContractRegistry,
    ContractValidationError,
    ScopeViolationError,
    build_core_agent_contracts,
    build_default_agent_registry,
    build_discovery_specialist_contracts,
    validate_specialist_contribution,
)
from packages.common_models.agent_contracts import (
    CoreAgentRole,
    FieldType,
    ModelExecutionPolicy,
    QualityCriteria,
    StandardAgentContract,
    TimeoutPolicy,
    ToolPermissionScope,
    TypedContractSchema,
    TypedFieldSpec,
)
from packages.common_models.permission_boundaries import Capability, PermissionBoundaryError
from packages.network_orchestration.specialist_orchestrator import (
    IntegratedSpecialistOrchestrator,
    SpecialistSystem,
)

_REQUIRED_CONTRACT_FIELDS = {
    "agent_id",
    "name",
    "role",
    "description",
    "objectives",
    "input_schema",
    "output_schema",
    "allowed_tools",
    "permissions",
    "memory_scope",
    "model_policy",
    "budget_policy",
    "timeout_policy",
    "quality_criteria",
    "failure_policy",
    "version",
}

_REQUIRED_L3_CAPS = {
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
}


def _load_routes_module() -> Any:
    route_path = (
        Path(__file__).resolve().parents[1]
        / "apps"
        / "control-plane"
        / "app"
        / "agent_contracts_routes.py"
    )
    spec = importlib.util.spec_from_file_location("agent_contracts_routes_ia02", route_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _make_valid_contract(
    *,
    agent_id: str = "custom.analyst",
    role: CoreAgentRole = CoreAgentRole.RESEARCHER,
    version: str = "1.0.0",
) -> StandardAgentContract:
    return StandardAgentContract(
        agent_id=agent_id,
        name="Custom Analyst",
        role=role,
        description="Analyzes domain data under strict contracts.",
        objectives=["Produce verified structured analysis"],
        input_schema=TypedContractSchema(
            schema_name="custom_input",
            fields=[
                TypedFieldSpec(
                    name="query", field_type=FieldType.STRING, required=True, min_length=1
                )
            ],
        ),
        output_schema=TypedContractSchema(
            schema_name="custom_output",
            fields=[
                TypedFieldSpec(name="status", field_type=FieldType.STRING, required=True),
                TypedFieldSpec(
                    name="answer", field_type=FieldType.STRING, required=True, min_length=1
                ),
                TypedFieldSpec(
                    name="confidence",
                    field_type=FieldType.FLOAT,
                    required=True,
                    min_value=0.0,
                    max_value=1.0,
                ),
            ],
        ),
        allowed_tools=["read_file", "search_repo"],
        permissions=ToolPermissionScope(
            allowed_tools=["read_file", "search_repo"],
            denied_tools=["shell_exec", "write_file"],
            allowed_actions=["read", "analyze"],
            allowed_capabilities=[Capability.READ_REPO],
            allow_write=False,
            allow_network=False,
        ),
        version=version,
    )


def test_l3_capabilities_reused() -> None:
    assert _REQUIRED_L3_CAPS.issubset(set(L3_VERIFIED_CAPABILITIES.keys()))
    for cap in _REQUIRED_L3_CAPS:
        assert L3_VERIFIED_CAPABILITIES[cap]["maturity"] == "L3"


def test_default_registry_contains_11_core_and_7_discovery_agents() -> None:
    registry = build_default_agent_registry()
    all_agents = registry.list_agents()
    assert len(all_agents) == 18

    core_contracts = build_core_agent_contracts()
    assert len(core_contracts) == 11
    assert {c.role for c in core_contracts} == set(CoreAgentRole)

    discovery_contracts = build_discovery_specialist_contracts()
    assert len(discovery_contracts) == 7
    assert {c.discovery_system for c in discovery_contracts} == {s.value for s in SpecialistSystem}

    for contract in all_agents:
        dumped = contract.model_dump()
        assert _REQUIRED_CONTRACT_FIELDS.issubset(dumped.keys())
        assert contract.model_policy.local_model_family == "qwen"


def test_discovery_specialist_outputs_validate_against_standardized_contracts() -> None:
    registry = build_default_agent_registry()
    orchestrator = IntegratedSpecialistOrchestrator()
    dossier = orchestrator.run_investigation(
        "inv-ia02-1",
        "Automated supply-chain verification",
        context={"seed_evidence_refs": ["ev-1", "ev-2"]},
    )

    assert len(dossier.contributions) == 7
    for contrib in dossier.contributions:
        contract = registry.get_by_discovery_system(contrib.system)
        assert contract.discovery_system == contrib.system.value
        assert validate_specialist_contribution(contrib, registry=registry) == []

        input_errors = registry.validate_input(
            contract.agent_id,
            {"investigation_id": dossier.investigation_id, "topic": dossier.topic},
        )
        assert input_errors == []


def test_invalid_contracts_are_rejected() -> None:
    # 1. Invalid semver
    with pytest.raises(ValueError, match="semantic version"):
        _make_valid_contract(version="1.0")

    # 2. Non-Qwen local model family
    with pytest.raises(ValueError, match="Only 'qwen'"):
        ModelExecutionPolicy(local_model_family="llama")

    # 3. Unapproved remote model
    with pytest.raises(ValueError, match="not allowed"):
        ModelExecutionPolicy(
            allow_remote_escalation=True,
            allowed_remote_models=["gpt-4o"],
        )

    # 4. Timeout soft > hard
    with pytest.raises(ValueError, match="soft_timeout_seconds"):
        TimeoutPolicy(soft_timeout_seconds=400.0, hard_timeout_seconds=300.0)

    # 5. Prohibited capability
    bad = _make_valid_contract().model_dump()
    bad["permissions"]["allowed_capabilities"] = [Capability.EXECUTE_HOST_SHELL.value]
    with pytest.raises(ContractValidationError):
        AgentContractRegistry().register(bad)

    # 6. Allowed tool conflicts with denied_tools
    bad_tool = _make_valid_contract().model_dump()
    bad_tool["allowed_tools"] = ["read_file", "shell_exec"]
    with pytest.raises(ContractValidationError):
        AgentContractRegistry().register(bad_tool)

    # 7. Non-verifier role cannot hold can_independently_verify=True
    bad_verifier = _make_valid_contract(role=CoreAgentRole.ENGINEER).model_dump()
    bad_verifier["quality_criteria"] = QualityCriteria(can_independently_verify=True).model_dump()
    with pytest.raises(ContractValidationError):
        AgentContractRegistry().register(bad_verifier)


def test_version_tracking_and_duplicate_rejection() -> None:
    registry = AgentContractRegistry()
    v1 = _make_valid_contract(version="1.0.0")
    v1_1 = _make_valid_contract(version="1.1.0")
    v2 = _make_valid_contract(version="2.0.0")

    registry.register(v1)
    registry.register(v2)
    registry.register(v1_1)

    assert registry.list_versions("custom.analyst") == ["1.0.0", "1.1.0", "2.0.0"]
    assert registry.get("custom.analyst").version == "2.0.0"
    assert registry.get("custom.analyst", version="1.1.0").version == "1.1.0"
    assert len(registry.list_agents(include_all_versions=False)) == 1
    assert len(registry.list_agents(include_all_versions=True)) == 3

    with pytest.raises(ContractValidationError, match="already registered"):
        registry.register(v1_1)


def test_input_and_output_schema_and_confidence_validation() -> None:
    registry = build_default_agent_registry()

    assert (
        registry.validate_input(
            "core.engineer",
            {"task_id": "t-1", "objective": "Add unit tests"},
        )
        == []
    )

    # Missing required field + unexpected field
    in_errs = registry.validate_input("core.engineer", {"extra": 123})
    assert len(in_errs) >= 2

    # Valid output
    out_ok = registry.validate_output(
        "core.engineer",
        {
            "status": "completed",
            "summary": "Implemented feature with tests.",
            "evidence_refs": ["pytest:14-passed"],
            "confidence": 0.9,
            "modified_files": ["packages/agent_orchestration/agent_registry.py"],
        },
    )
    assert out_ok == []

    # Below confidence threshold for completed status
    out_low_conf = registry.validate_output(
        "core.engineer",
        {
            "status": "completed",
            "summary": "Uncertain change.",
            "evidence_refs": ["pytest:1-passed"],
            "confidence": 0.4,
            "modified_files": ["packages/agent_orchestration/agent_registry.py"],
        },
    )
    assert any("below minimum threshold" in err for err in out_low_conf)


def test_tool_permission_and_protected_path_enforcement() -> None:
    registry = build_default_agent_registry()

    # Engineer allowed to edit under packages/
    assert registry.authorize_tool(
        "core.engineer",
        tool="edit_file",
        action="write",
        capability=Capability.WRITE_REPO,
        target_path="packages/agent_orchestration/agent_registry.py",
        is_write=True,
    )

    # Engineer blocked from protected path workers/intelligence/model_routing.py
    with pytest.raises(PermissionBoundaryError, match="protected path"):
        registry.authorize_tool(
            "core.engineer",
            tool="edit_file",
            action="write",
            target_path="workers/intelligence/model_routing.py",
            is_write=True,
        )

    # Read-only architect blocked from write
    with pytest.raises(ScopeViolationError, match="Write operations are disabled"):
        registry.authorize_tool(
            "core.architect",
            tool="read_file",
            action="read",
            is_write=True,
        )

    # Offline debugger blocked from network
    with pytest.raises(ScopeViolationError, match="Network access is disabled"):
        registry.authorize_tool(
            "core.debugger",
            tool="read_file",
            action="read",
            uses_network=True,
        )

    # Denied tool rejected
    with pytest.raises(ScopeViolationError, match="explicitly denied"):
        registry.authorize_tool("core.engineer", tool="shell_exec", action="write")


def test_bridge_to_legacy_agent_contract_engine() -> None:
    registry = build_default_agent_registry()
    engine = AgentContractEngine()

    spec = registry.to_role_specification("core.quality_reviewer")
    assert spec.can_independently_verify is True
    assert spec.requires_independent_review is False

    task_contract, conflicts = registry.create_task_contract(
        engine,
        agent_id="core.engineer",
        task_id="task-bridge-1",
        input_payload={"task_id": "task-bridge-1", "objective": "Bridge test"},
        deadline=datetime.now(UTC) + timedelta(hours=1),
        owned_paths=["packages/agent_orchestration/agent_registry.py"],
    )
    assert conflicts == []
    assert task_contract.task_id == "task-bridge-1"
    assert task_contract.agent_id == "core.engineer"
    assert engine.get_contract("task-bridge-1") is not None


def test_control_plane_registry_api_routes() -> None:
    routes = _load_routes_module()
    routes.reset_agent_contract_registry()

    app = FastAPI()
    app.include_router(routes.router)
    client = TestClient(app)

    # List all 18 agents
    resp = client.get("/api/v1/agent-contracts/registry")
    assert resp.status_code == 200
    assert len(resp.json()) == 18

    # Filter Discovery specialists
    resp_disc = client.get("/api/v1/agent-contracts/registry?discovery_only=true")
    assert resp_disc.status_code == 200
    assert len(resp_disc.json()) == 7

    # Get single agent & versions
    resp_get = client.get("/api/v1/agent-contracts/registry/core.orchestrator")
    assert resp_get.status_code == 200
    assert resp_get.json()["version"] == "1.0.0"

    resp_vers = client.get("/api/v1/agent-contracts/registry/core.orchestrator/versions")
    assert resp_vers.status_code == 200
    assert resp_vers.json()["versions"] == ["1.0.0"]

    # Register new version 1.1.0 of custom agent
    new_contract = _make_valid_contract(agent_id="custom.verifier_helper", version="1.0.0")
    resp_create = client.post(
        "/api/v1/agent-contracts/registry",
        json=new_contract.model_dump(mode="json"),
    )
    assert resp_create.status_code == 201

    # Duplicate version returns 409
    resp_dup = client.post(
        "/api/v1/agent-contracts/registry",
        json=new_contract.model_dump(mode="json"),
    )
    assert resp_dup.status_code == 409

    # Validate input (valid -> 200, invalid -> 422)
    resp_in_ok = client.post(
        "/api/v1/agent-contracts/registry/custom.verifier_helper/validate-input",
        json={"payload": {"query": "inspect contract"}},
    )
    assert resp_in_ok.status_code == 200
    assert resp_in_ok.json()["valid"] is True

    resp_in_bad = client.post(
        "/api/v1/agent-contracts/registry/custom.verifier_helper/validate-input",
        json={"payload": {}},
    )
    assert resp_in_bad.status_code == 422

    # Validate output (valid -> 200, invalid -> 422)
    resp_out_ok = client.post(
        "/api/v1/agent-contracts/registry/custom.verifier_helper/validate-output",
        json={"payload": {"status": "completed", "answer": "ok", "confidence": 0.9}},
    )
    assert resp_out_ok.status_code == 200

    # Authorize tool (allowed -> 200, denied -> 403)
    resp_auth_ok = client.post(
        "/api/v1/agent-contracts/registry/custom.verifier_helper/authorize-tool",
        json={"tool": "read_file", "action": "read"},
    )
    assert resp_auth_ok.status_code == 200
    assert resp_auth_ok.json()["authorized"] is True

    resp_auth_deny = client.post(
        "/api/v1/agent-contracts/registry/custom.verifier_helper/authorize-tool",
        json={"tool": "shell_exec", "action": "read"},
    )
    assert resp_auth_deny.status_code == 403
