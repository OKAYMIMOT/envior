"""Tests for LM-08 — Agent-to-Specialist Binding."""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from packages.common_models.agent_specialist_binding import (
    AgentSpecialistBindingContract,
    AgentStageResolutionRequest,
)
from packages.common_models.qwen_model_registry import (
    CapabilitySupport,
    CapabilityVerificationStatus,
    HardwareCompatibility,
    MemoryEstimate,
    QwenModelProfile,
    RuntimeAvailability,
    RuntimeAvailabilityStatus,
)
from packages.common_models.specialist_profiles import (
    ModelQualificationRecord,
    QualificationStatus,
    ResourceClass,
    SpecialistProfileContract,
    SpecialistProfileId,
)
from packages.common_models.specialist_router import RoutingStatus
from workers.intelligence.agent_specialist_binding import AgentSpecialistBindingEngine
from workers.intelligence.qwen_model_registry import QwenModelRegistry
from workers.intelligence.specialist_profile_registry import SpecialistProfileRegistry
from workers.intelligence.specialist_router import SpecialistModelRouter

CONTROL_PLANE_DIR = str(Path(__file__).resolve().parents[1] / "apps" / "control-plane")
if CONTROL_PLANE_DIR not in sys.path:
    sys.path.insert(0, CONTROL_PLANE_DIR)


def _make_model(model_id: str, *, ram_gb: float = 6.0) -> QwenModelProfile:
    return QwenModelProfile(
        model_id=model_id,
        qwen_family="qwen2.5-coder",
        qwen_version="2.5",
        parameter_size_b=14.0 if ram_gb > 8 else 7.0,
        quantization="Q4_K_M",
        context_capacity=32768,
        tool_calling=CapabilitySupport(
            advertised=True,
            status=CapabilityVerificationStatus.VERIFIED,
        ),
        structured_output=CapabilitySupport(
            advertised=True,
            status=CapabilityVerificationStatus.VERIFIED,
        ),
        memory_estimate=MemoryEstimate(
            weights_ram_gb=ram_gb,
            kv_cache_gb_per_8k_ctx=0.5,
            recommended_system_ram_gb=ram_gb * 2.0,
            recommended_vram_gb=ram_gb * 0.6,
        ),
        hardware_compatibility=HardwareCompatibility(min_system_ram_gb=ram_gb),
        availability=RuntimeAvailability(
            registered=True,
            runtime_reachable=True,
            installed=True,
            status=RuntimeAvailabilityStatus.AVAILABLE,
        ),
    )


def _build_qualified_engine() -> AgentSpecialistBindingEngine:
    qwen_reg = QwenModelRegistry()
    qwen_reg.register(_make_model("qwen2.5-coder:14b", ram_gb=10.0))
    qwen_reg.register(_make_model("qwen2.5:7b", ram_gb=5.5))

    profile_reg = SpecialistProfileRegistry(qwen_registry=qwen_reg)
    profiles = [
        (
            SpecialistProfileId.REPO_ARCHITECTURE_ANALYSIS.value,
            "Repository & Architecture Analysis",
            ["repo_analysis", "architecture_analysis"],
            "qwen2.5-coder:14b",
        ),
        (
            SpecialistProfileId.STRUCTURED_EXTRACTION.value,
            "Structured Extraction",
            ["structured_extraction", "test_design"],
            "qwen2.5:7b",
        ),
        (
            SpecialistProfileId.DEBUGGING_REPAIR.value,
            "Debugging & Repair",
            ["debugging", "repair", "failure_interpretation"],
            "qwen2.5-coder:14b",
        ),
        (
            SpecialistProfileId.REVIEW_CRITIQUE.value,
            "Review & Critique",
            ["review", "code_review", "critique"],
            "qwen2.5-coder:14b",
        ),
    ]
    for pid, name, cats, model_id in profiles:
        profile_reg.register_profile(
            SpecialistProfileContract(
                profile_id=pid,
                display_name=name,
                description=f"Qualified profile for {name}",
                task_categories=cats,
                required_capabilities=[],
                input_schema={"type": "object"},
                output_schema={"type": "object"},
                evaluation_suite_id=f"suite-{pid}",
                minimum_quality_threshold=0.75,
                maximum_context_requirement=8192,
                resource_class=ResourceClass.STANDARD,
                primary_model_id=model_id,
                fallback_model_ids=[],
                qualification_status=QualificationStatus.QUALIFIED,
                qualification_version="1.0.0",
                enabled=True,
            )
        )
        profile_reg.record_qualification(
            ModelQualificationRecord(
                model_id=model_id,
                model_version_tag=f"{model_id}-q4",
                profile_id=pid,
                qualification_status=QualificationStatus.QUALIFIED,
                benchmark_run_id=f"bench-{pid}-01",
                quality_score=0.90,
                latency_ms=450.0,
                evaluated_at=datetime.now(UTC),
            )
        )
        profile_reg.assign_models(
            pid,
            primary_model_id=model_id,
            fallback_model_ids=[],
            reason="LM-08 test qualification",
            benchmark_run_id=f"bench-{pid}-01",
        )

    router = SpecialistModelRouter(profile_reg, available_ram_gb=32.0)
    return AgentSpecialistBindingEngine(router=router, profile_registry=profile_reg)


def test_default_bindings_loaded_without_hardcoded_endpoints() -> None:
    engine = AgentSpecialistBindingEngine()
    bindings = engine.list_bindings()
    ids = {b.agent_id for b in bindings}
    assert {
        "coordinator",
        "repository_analyst",
        "researcher",
        "engineer",
        "debugger",
        "tester",
        "quality_reviewer",
    }.issubset(ids)


def test_rejects_hardcoded_model_endpoints_in_binding() -> None:
    with pytest.raises(ValidationError, match="Hardcoded model endpoint"):
        AgentSpecialistBindingContract(
            agent_id="bad_agent",
            agent_role="engineer",
            display_name="Bad Agent",
            supported_task_categories=["coding"],
            allowed_specialist_profiles=["http://localhost:11434/api/generate"],
        )

    with pytest.raises(ValidationError, match="Hardcoded model endpoint"):
        AgentSpecialistBindingContract(
            agent_id="bad_stage_agent",
            agent_role="engineer",
            display_name="Bad Stage Agent",
            supported_task_categories=["coding"],
            allowed_specialist_profiles=["coding_implementation"],
            stage_profile_map={"implement": ["ollama://qwen2.5-coder:14b"]},
        )


def test_rejects_stage_profile_not_in_allowed_profiles() -> None:
    engine = AgentSpecialistBindingEngine(load_defaults=False)
    contract = AgentSpecialistBindingContract(
        agent_id="custom_eng",
        agent_role="engineer",
        display_name="Custom Engineer",
        supported_task_categories=["coding"],
        allowed_specialist_profiles=["coding_implementation"],
        stage_profile_map={"implement": ["review_critique"]},
    )
    with pytest.raises(ValueError, match="not in allowed_specialist_profiles"):
        engine.register_binding(contract)


def test_multi_stage_profile_switch_preserves_agent_contract_and_records_trace() -> None:
    engine = _build_qualified_engine()

    res_inspect = engine.resolve_stage(
        AgentStageResolutionRequest(
            agent_id="repository_analyst",
            workflow_id="wf-101",
            task_id="t-1",
            stage="inspect",
            task_category="repo_analysis",
            prompt="Inspect module boundaries",
        )
    )
    assert res_inspect.selected_profile_id == SpecialistProfileId.REPO_ARCHITECTURE_ANALYSIS.value
    assert res_inspect.selected_model_id == "qwen2.5-coder:14b"
    assert res_inspect.profile_switched is False
    assert res_inspect.preserved_tools == ["repo_reader", "ast_indexer", "code_search"]
    assert res_inspect.preserved_permissions == ["read:repository", "read:memory"]
    assert res_inspect.memory_scope == "repository"
    assert res_inspect.output_schema == {
        "type": "object",
        "required": ["findings", "evidence_refs"],
    }

    res_extract = engine.resolve_stage(
        AgentStageResolutionRequest(
            agent_id="repository_analyst",
            workflow_id="wf-101",
            task_id="t-2",
            stage="extract",
            task_category="structured_extraction",
            prompt="Extract findings JSON",
        )
    )
    assert res_extract.selected_profile_id == SpecialistProfileId.STRUCTURED_EXTRACTION.value
    assert res_extract.selected_model_id == "qwen2.5:7b"
    assert res_extract.profile_switched is True
    assert res_extract.previous_profile_id == SpecialistProfileId.REPO_ARCHITECTURE_ANALYSIS.value
    # Tools, permissions, memory_scope, and output_schema remain preserved across switch
    assert res_extract.preserved_tools == res_inspect.preserved_tools
    assert res_extract.preserved_permissions == res_inspect.preserved_permissions
    assert res_extract.memory_scope == res_inspect.memory_scope
    assert res_extract.output_schema == res_inspect.output_schema

    switches = engine.get_traces(workflow_id="wf-101", switches_only=True)
    assert len(switches) == 1
    assert switches[0].previous_profile_id == SpecialistProfileId.REPO_ARCHITECTURE_ANALYSIS.value
    assert switches[0].selected_profile_id == SpecialistProfileId.STRUCTURED_EXTRACTION.value


def test_tester_deterministic_first_and_failure_interpretation() -> None:
    engine = _build_qualified_engine()

    res_det = engine.resolve_stage(
        AgentStageResolutionRequest(
            agent_id="tester",
            workflow_id="wf-202",
            task_id="t-run",
            stage="execute_tests",
            task_category="run_tests",
        )
    )
    assert res_det.routing_status == RoutingStatus.DETERMINISTIC
    assert res_det.selected_model_id is None

    res_fail = engine.resolve_stage(
        AgentStageResolutionRequest(
            agent_id="tester",
            workflow_id="wf-202",
            task_id="t-interp",
            stage="interpret_failure",
            task_category="failure_interpretation",
            prompt="Analyze pytest traceback",
        )
    )
    assert res_fail.selected_profile_id == SpecialistProfileId.DEBUGGING_REPAIR.value
    assert res_fail.selected_model_id == "qwen2.5-coder:14b"


def test_quality_reviewer_blocks_independent_verifier_reuse() -> None:
    engine = _build_qualified_engine()
    with pytest.raises(PermissionError, match="isolated from independent verifier"):
        engine.resolve_stage(
            AgentStageResolutionRequest(
                agent_id="quality_reviewer",
                stage="review",
                task_category="review",
                requested_by_verifier=True,
            )
        )


def test_unsupported_task_category_raises() -> None:
    engine = _build_qualified_engine()
    with pytest.raises(ValueError, match="not supported by agent"):
        engine.resolve_stage(
            AgentStageResolutionRequest(
                agent_id="quality_reviewer",
                stage="review",
                task_category="coding",
            )
        )


def test_live_control_plane_routes_mounted() -> None:
    import importlib.util

    routes_path = (
        Path(__file__).resolve().parents[1]
        / "apps"
        / "control-plane"
        / "app"
        / "agent_specialist_binding_routes.py"
    )
    spec = importlib.util.spec_from_file_location("agent_specialist_binding_routes", routes_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    # Verify main.py wires agent_specialist_binding_router
    main_source = (
        Path(__file__).resolve().parents[1] / "apps" / "control-plane" / "app" / "main.py"
    ).read_text(encoding="utf-8")
    assert "agent_specialist_binding_router" in main_source
    assert "app.include_router(agent_specialist_binding_router)" in main_source

    mod.reset_agent_specialist_binding_engine(_build_qualified_engine())
    test_app = FastAPI()
    test_app.include_router(mod.router)
    client = TestClient(test_app)

    resp_list = client.get("/api/v1/agent-specialist-bindings")
    assert resp_list.status_code == 200
    assert len(resp_list.json()) >= 7

    resp_get = client.get("/api/v1/agent-specialist-bindings/repository_analyst")
    assert resp_get.status_code == 200
    assert resp_get.json()["agent_role"] == "repository_analyst"

    resp_resolve = client.post(
        "/api/v1/agent-specialist-bindings/resolve",
        json={
            "agent_id": "repository_analyst",
            "workflow_id": "wf-api-1",
            "task_id": "t-api-1",
            "stage": "inspect",
            "task_category": "repo_analysis",
            "prompt": "Inspect repo",
        },
    )
    assert resp_resolve.status_code == 200
    body = resp_resolve.json()
    assert body["selected_profile_id"] == SpecialistProfileId.REPO_ARCHITECTURE_ANALYSIS.value
    assert body["preserved_permissions"] == ["read:repository", "read:memory"]

    resp_traces = client.get("/api/v1/agent-specialist-bindings/traces/list?workflow_id=wf-api-1")
    assert resp_traces.status_code == 200
    assert len(resp_traces.json()) == 1

    resp_summary = client.get("/api/v1/agent-specialist-bindings/summary")
    assert resp_summary.status_code == 200
    assert resp_summary.json()["total_traces"] == 1
