"""Unit tests for PR IA-15 — Shared Intelligence Service Integration."""

from __future__ import annotations

import pytest

from packages.common_models.context_assembly_engine import (
    ContextDomain,
    ContextSourceRecord,
)
from packages.common_models.shared_intelligence_memory import (
    MemoryDomain,
    ProductScope,
)
from packages.common_models.shared_intelligence_service import (
    ComponentHealthStatus,
    ProductTaskMetadata,
)
from workers.intelligence.model_gateway import ModelGateway
from workers.intelligence.shared_intelligence_memory import MemoryAccessDeniedError
from workers.intelligence.shared_intelligence_service import (
    DuplicateModelRuntimeError,
    ProductPermissionDeniedError,
    SharedIntelligenceService,
    get_shared_intelligence_service,
)


def _make_service() -> SharedIntelligenceService:
    gateway = ModelGateway(
        local_provider=lambda prompt: f"[local-qwen] {prompt[:60]}",
        remote_provider=None,
    )
    return SharedIntelligenceService(model_gateway=gateway)


def test_both_products_share_same_model_gateway_no_duplicate_runtime() -> None:
    service = _make_service()
    envior_client = service.connect_product(ProductScope.ENVIOR)
    dscvry_client = service.connect_product(ProductScope.DSCVRYSRCH)

    assert envior_client.model_gateway is dscvry_client.model_gateway
    assert envior_client.model_gateway_instance_id == dscvry_client.model_gateway_instance_id

    # Attempting to attach a second ModelGateway must be rejected
    second_gateway = ModelGateway(local_provider=lambda p: "dup")
    with pytest.raises(DuplicateModelRuntimeError):
        service.connect_product(ProductScope.DSCVRYSRCH, gateway_override=second_gateway)


def test_singleton_accessor_returns_shared_instance() -> None:
    gw = ModelGateway(local_provider=lambda p: "ok")
    s1 = get_shared_intelligence_service(model_gateway=gw, reset=True)
    s2 = get_shared_intelligence_service()
    assert s1 is s2
    assert s1.model_gateway is gw


def test_both_products_execute_specialist_workflows_with_tracing() -> None:
    service = _make_service()
    envior = service.connect_product(ProductScope.ENVIOR)
    dscvry = service.connect_product(ProductScope.DSCVRYSRCH)

    service.register_specialist_workflow(
        ProductScope.ENVIOR,
        "architecture_planning",
        lambda req, raw, ctx: f"ENVIOR_ARCH::{raw}",
    )
    service.register_specialist_workflow(
        ProductScope.DSCVRYSRCH,
        "market_discovery",
        lambda req, raw, ctx: f"DSCVRY_MARKET::{raw}",
    )

    envior_res = envior.execute_workflow(
        workflow_name="architecture_planning",
        prompt="Design a FastAPI control plane for capability verification.",
        project_id="proj-envior-1",
        specialist_role="architect",
        persist_output_domain=MemoryDomain.SOFTWARE,
    )
    dscvry_res = dscvry.execute_workflow(
        workflow_name="market_discovery",
        prompt="Identify underserved workflows in vertical SaaS compliance.",
        project_id="proj-dscvry-1",
        specialist_role="researcher",
        persist_output_domain=MemoryDomain.RESEARCH,
    )

    assert envior_res.status == "completed"
    assert envior_res.output_text.startswith("ENVIOR_ARCH::[local-qwen]")
    assert envior_res.persisted_memory_id is not None

    assert dscvry_res.status == "completed"
    assert dscvry_res.output_text.startswith("DSCVRY_MARKET::[local-qwen]")
    assert dscvry_res.persisted_memory_id is not None

    # Both executed on the exact same model gateway
    assert envior_res.gateway_instance_id == dscvry_res.gateway_instance_id

    # Common workflow tracing recorded spans for both products
    envior_trace = service.get_trace(envior_res.trace_id)
    assert envior_trace is not None
    assert envior_trace.product == ProductScope.ENVIOR
    assert envior_trace.status == "completed"
    components = {span.component for span in envior_trace.spans}
    assert {"model_gateway", "memory_store", "agent_runtime"}.issubset(components)

    assert len(service.list_traces(product=ProductScope.ENVIOR)) == 1
    assert len(service.list_traces(product=ProductScope.DSCVRYSRCH)) == 1
    assert len(service.list_traces()) == 2


def test_product_permission_boundaries_enforced_for_workflows_and_tools() -> None:
    service = _make_service()
    dscvry = service.connect_product(ProductScope.DSCVRYSRCH)
    envior = service.connect_product(ProductScope.ENVIOR)

    with pytest.raises(ProductPermissionDeniedError):
        dscvry.execute_workflow(
            workflow_name="code_generation",
            prompt="Generate production code",
        )

    with pytest.raises(ProductPermissionDeniedError):
        envior.execute_workflow(
            workflow_name="market_discovery",
            prompt="Run discovery",
        )

    # Tool permissions
    service.check_tool_permission(ProductScope.ENVIOR, "sandbox_exec")
    service.check_tool_permission(ProductScope.DSCVRYSRCH, "web_search")
    with pytest.raises(ProductPermissionDeniedError):
        service.check_tool_permission(ProductScope.DSCVRYSRCH, "sandbox_exec")


def test_shared_memory_permissions_enforced() -> None:
    service = _make_service()
    envior_meta = ProductTaskMetadata(
        product=ProductScope.ENVIOR,
        workflow_name="repo_analysis",
        specialist_role="analyzer",
    )
    dscvry_meta = ProductTaskMetadata(
        product=ProductScope.DSCVRYSRCH,
        workflow_name="evidence_synthesis",
        specialist_role="analyst",
    )

    # DscvrySrch cannot write to SOFTWARE domain
    with pytest.raises(ProductPermissionDeniedError):
        service.store_memory(
            metadata=dscvry_meta,
            domain=MemoryDomain.SOFTWARE,
            title="Unauthorized write",
            content="Should fail",
        )

    # DscvrySrch cannot read SOFTWARE domain
    with pytest.raises(ProductPermissionDeniedError):
        service.query_memory(
            metadata=dscvry_meta,
            domain=MemoryDomain.SOFTWARE,
        )

    # ENVIOR writes private SOFTWARE record
    stored_envior = service.store_memory(
        metadata=envior_meta,
        domain=MemoryDomain.SOFTWARE,
        title="Internal blueprint",
        content="Verified FastAPI capability blueprint",
        read_scopes=[ProductScope.ENVIOR],
    )
    assert stored_envior.duplicate_detected is False

    # DscvrySrch cannot fetch ENVIOR's private record directly
    with pytest.raises(MemoryAccessDeniedError):
        service.get_memory_record(
            metadata=dscvry_meta,
            record_id=stored_envior.record.record_id,
        )

    # DscvrySrch writes RESEARCH record readable by both products
    stored_research = service.store_memory(
        metadata=dscvry_meta,
        domain=MemoryDomain.RESEARCH,
        title="Compliance market signal",
        content="High demand for automated SOC2 evidence pipelines",
        read_scopes=[ProductScope.DSCVRYSRCH, ProductScope.ENVIOR],
    )
    assert stored_research.duplicate_detected is False

    # ENVIOR can read shared RESEARCH record
    fetched = service.get_memory_record(
        metadata=envior_meta,
        record_id=stored_research.record.record_id,
    )
    assert fetched.title == "Compliance market signal"
    assert fetched.metadata["trace_id"] == dscvry_meta.trace_id

    # Cross-product write grant is blocked
    with pytest.raises(ProductPermissionDeniedError):
        service.store_memory(
            metadata=dscvry_meta,
            domain=MemoryDomain.RESEARCH,
            title="Bad write scope",
            content="Should not grant ENVIOR write scope",
            write_scopes=[ProductScope.DSCVRYSRCH, ProductScope.ENVIOR],
        )


def test_shared_context_assembly_and_workflow_memory_integration() -> None:
    service = _make_service()
    dscvry = service.connect_product(ProductScope.DSCVRYSRCH)

    meta = dscvry.build_metadata(workflow_name="evidence_synthesis")
    service.store_memory(
        metadata=meta,
        domain=MemoryDomain.RESEARCH,
        title="FinTech latency pain point",
        content="Payment reconciliation pipelines suffer from manual CSV exports.",
    )

    # Direct context assembly
    package = service.assemble_context(
        metadata=meta,
        query="payment reconciliation",
        records=[
            ContextSourceRecord(
                record_id="ctx-1",
                domain=ContextDomain.RESEARCH_EVIDENCE,
                title="FinTech latency pain point",
                content="Payment reconciliation pipelines suffer from manual CSV exports.",
                source_ref="research://ctx-1",
                confidence=0.95,
            )
        ],
    )
    assert len(package.retrieved_records) == 1

    # End-to-end specialist workflow pulling memory + assembling context
    result = dscvry.execute_workflow(
        workflow_name="evidence_synthesis",
        prompt="Summarize top payment reconciliation opportunities.",
        context_query="payment reconciliation",
        memory_domains=[MemoryDomain.RESEARCH],
    )
    assert result.memory_records_read == 1
    assert result.context_items_used >= 1


def test_configuration_and_health_reporting() -> None:
    service = _make_service()
    service.connect_product(ProductScope.ENVIOR)
    service.connect_product(ProductScope.DSCVRYSRCH)

    cfg = service.get_config()
    assert cfg.enforce_single_model_runtime is True
    assert ProductScope.ENVIOR in cfg.product_boundaries
    assert ProductScope.DSCVRYSRCH in cfg.product_boundaries

    report = service.health_report()
    assert report.overall_status == ComponentHealthStatus.HEALTHY
    assert report.single_model_runtime_enforced is True
    assert report.connected_products == [ProductScope.DSCVRYSRCH, ProductScope.ENVIOR]
    assert len(report.components) == 4
    assert all(c.status == ComponentHealthStatus.HEALTHY for c in report.components)

    # Degraded report when no model provider is configured
    degraded_service = SharedIntelligenceService(model_gateway=ModelGateway())
    degraded_report = degraded_service.health_report()
    assert degraded_report.overall_status == ComponentHealthStatus.DEGRADED
