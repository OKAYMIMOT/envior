"""PR IA-15 — Shared Intelligence Service Integration.

Connects both ENVIOR and DscvrySrch to the same intelligence infrastructure:
- Single shared ModelGateway (no duplicate model runtime)
- Shared AgentLifecycleManager for product-specific specialist workflows
- Shared ContextAssemblyEngine for context packet assembly
- Shared SharedIntelligenceMemoryStore with enforced ProductScope & domain boundaries
- Product-specific permission boundaries and task metadata
- Common workflow tracing across all subsystems
- Configuration and health reporting
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from packages.agent_orchestration.agent_lifecycle import AgentLifecycleManager
from packages.common_models.context_assembly_engine import (
    ContextAssemblyPackage,
    ContextAssemblyRequest,
    ContextDomain,
    ContextSourceRecord,
)
from packages.common_models.shared_intelligence_memory import (
    AccessControlPolicy,
    KnowledgeClass,
    MemoryDomain,
    MemoryQuery,
    MemoryRecord,
    MemoryStoreResult,
    ProductScope,
    SourceReference,
)
from packages.common_models.shared_intelligence_service import (
    ComponentHealthStatus,
    ProductPermissionBoundary,
    ProductTaskMetadata,
    ServiceComponentHealth,
    SharedIntelligenceConfig,
    SharedIntelligenceHealthReport,
    SpecialistWorkflowRequest,
    SpecialistWorkflowResult,
    WorkflowTraceRecord,
    WorkflowTraceSpan,
)
from workers.intelligence.context_assembly_engine import ContextAssemblyEngine
from workers.intelligence.model_gateway import ModelGateway
from workers.intelligence.shared_intelligence_memory import (
    MemoryAccessDeniedError,
    SharedIntelligenceMemoryStore,
)


class ProductPermissionDeniedError(PermissionError):
    """Raised when a product violates its configured permission boundary."""


class DuplicateModelRuntimeError(RuntimeError):
    """Raised when attempting to attach a duplicate model gateway runtime."""


def _utc_now() -> datetime:
    return datetime.now(UTC)


def default_product_boundaries() -> dict[ProductScope, ProductPermissionBoundary]:
    """Return default permission boundaries for ENVIOR and DscvrySrch."""
    return {
        ProductScope.ENVIOR: ProductPermissionBoundary(
            product=ProductScope.ENVIOR,
            allowed_memory_read_domains=[
                MemoryDomain.SOFTWARE,
                MemoryDomain.PROJECT,
                MemoryDomain.AGENT,
                MemoryDomain.MODEL,
                MemoryDomain.EXECUTION,
                MemoryDomain.EVALUATION,
                MemoryDomain.RESEARCH,
            ],
            allowed_memory_write_domains=[
                MemoryDomain.SOFTWARE,
                MemoryDomain.PROJECT,
                MemoryDomain.AGENT,
                MemoryDomain.MODEL,
                MemoryDomain.EXECUTION,
                MemoryDomain.EVALUATION,
            ],
            allowed_workflows=[
                "architecture_planning",
                "code_generation",
                "capability_verification",
                "poc_execution",
                "repo_analysis",
            ],
            allowed_tools=["git", "pytest", "ruff", "sandbox_exec", "context_assemble"],
            allow_cross_product_read=True,
            allow_cross_product_write=False,
            max_context_tokens=16384,
        ),
        ProductScope.DSCVRYSRCH: ProductPermissionBoundary(
            product=ProductScope.DSCVRYSRCH,
            allowed_memory_read_domains=[
                MemoryDomain.RESEARCH,
                MemoryDomain.EVALUATION,
                MemoryDomain.MODEL,
            ],
            allowed_memory_write_domains=[
                MemoryDomain.RESEARCH,
                MemoryDomain.EVALUATION,
            ],
            allowed_workflows=[
                "market_discovery",
                "opportunity_validation",
                "competitor_research",
                "evidence_synthesis",
            ],
            allowed_tools=["web_search", "source_fetch", "evidence_compile", "context_assemble"],
            allow_cross_product_read=False,
            allow_cross_product_write=False,
            max_context_tokens=8192,
        ),
    }


SpecialistHandler = Callable[[SpecialistWorkflowRequest, str, ContextAssemblyPackage | None], str]


class SharedIntelligenceService:
    """Unified intelligence infrastructure shared by ENVIOR and DscvrySrch."""

    def __init__(
        self,
        *,
        model_gateway: ModelGateway | None = None,
        agent_runtime: AgentLifecycleManager | None = None,
        context_engine: ContextAssemblyEngine | None = None,
        memory_store: SharedIntelligenceMemoryStore | None = None,
        config: SharedIntelligenceConfig | None = None,
    ) -> None:
        self._config = config or SharedIntelligenceConfig(
            product_boundaries=default_product_boundaries()
        )
        if not self._config.product_boundaries:
            self._config.product_boundaries = default_product_boundaries()

        self._model_gateway = model_gateway or ModelGateway()
        self._model_gateway_id = f"gateway-{id(self._model_gateway):x}"
        self._agent_runtime = agent_runtime or AgentLifecycleManager()
        self._agent_runtime_id = f"agent-runtime-{id(self._agent_runtime):x}"
        self._context_engine = context_engine or ContextAssemblyEngine()
        self._context_engine_id = f"context-engine-{id(self._context_engine):x}"
        self._memory_store = memory_store or SharedIntelligenceMemoryStore()
        self._memory_store_id = f"memory-store-{id(self._memory_store):x}"

        self._connected_products: set[ProductScope] = set()
        self._specialist_handlers: dict[tuple[ProductScope, str], SpecialistHandler] = {}
        self._traces: dict[str, WorkflowTraceRecord] = {}
        self._trace_order: list[str] = []

    @property
    def model_gateway(self) -> ModelGateway:
        return self._model_gateway

    @property
    def model_gateway_instance_id(self) -> str:
        return self._model_gateway_id

    @property
    def agent_runtime(self) -> AgentLifecycleManager:
        return self._agent_runtime

    @property
    def context_engine(self) -> ContextAssemblyEngine:
        return self._context_engine

    @property
    def memory_store(self) -> SharedIntelligenceMemoryStore:
        return self._memory_store

    def get_config(self) -> SharedIntelligenceConfig:
        """Return the active service configuration."""
        return self._config.model_copy(deep=True)

    def get_boundary(self, product: ProductScope) -> ProductPermissionBoundary:
        """Return the configured permission boundary for a product."""
        boundary = self._config.product_boundaries.get(product)
        if boundary is None:
            raise ProductPermissionDeniedError(
                f"No permission boundary configured for product '{product.value}'."
            )
        return boundary

    def connect_product(
        self,
        product: ProductScope,
        *,
        gateway_override: ModelGateway | None = None,
    ) -> ProductIntelligenceClient:
        """Connect a product to the shared intelligence service.

        Enforces the single model runtime invariant: passing a different ModelGateway
        when enforce_single_model_runtime is True raises DuplicateModelRuntimeError.
        """
        if (
            gateway_override is not None
            and gateway_override is not self._model_gateway
            and self._config.enforce_single_model_runtime
        ):
            raise DuplicateModelRuntimeError(
                f"Product '{product.value}' attempted to register a duplicate ModelGateway; "
                "all products must share the single intelligence model gateway."
            )
        self.get_boundary(product)
        self._connected_products.add(product)
        return ProductIntelligenceClient(product=product, service=self)

    def register_specialist_workflow(
        self,
        product: ProductScope,
        workflow_name: str,
        handler: SpecialistHandler,
    ) -> None:
        """Register a product-specific specialist workflow handler."""
        boundary = self.get_boundary(product)
        if boundary.allowed_workflows and workflow_name not in boundary.allowed_workflows:
            raise ProductPermissionDeniedError(
                f"Workflow '{workflow_name}' is not permitted for product '{product.value}'."
            )
        self._specialist_handlers[(product, workflow_name)] = handler

    def check_tool_permission(self, product: ProductScope, tool_name: str) -> None:
        """Verify that a product is permitted to invoke a given tool."""
        boundary = self.get_boundary(product)
        if boundary.allowed_tools and tool_name not in boundary.allowed_tools:
            raise ProductPermissionDeniedError(
                f"Tool '{tool_name}' is not permitted for product '{product.value}'."
            )

    def _start_trace(self, metadata: ProductTaskMetadata) -> WorkflowTraceRecord:
        record = self._traces.get(metadata.trace_id)
        if record is None:
            record = WorkflowTraceRecord(
                trace_id=metadata.trace_id,
                product=metadata.product,
                workflow_name=metadata.workflow_name,
                task_id=metadata.task_id,
            )
            self._traces[metadata.trace_id] = record
            self._trace_order.append(metadata.trace_id)
            while len(self._trace_order) > self._config.max_trace_history:
                oldest = self._trace_order.pop(0)
                self._traces.pop(oldest, None)
        return record

    def _record_span(
        self,
        metadata: ProductTaskMetadata,
        *,
        component: str,
        operation: str,
        duration_ms: float,
        status: str = "ok",
        attributes: dict[str, Any] | None = None,
    ) -> None:
        if not self._config.enable_tracing:
            return
        trace = self._start_trace(metadata)
        trace.spans.append(
            WorkflowTraceSpan(
                trace_id=metadata.trace_id,
                product=metadata.product,
                component=component,
                operation=operation,
                status=status,
                duration_ms=round(max(duration_ms, 0.0), 3),
                attributes={
                    "task_id": metadata.task_id,
                    "workflow_name": metadata.workflow_name,
                    "specialist_role": metadata.specialist_role,
                    **(attributes or {}),
                },
            )
        )

    def invoke_model(
        self,
        *,
        metadata: ProductTaskMetadata,
        task_type: str,
        prompt: str,
        prefer_local: bool = True,
    ) -> dict[str, Any]:
        """Invoke the shared ModelGateway with product metadata and workflow tracing."""
        self.get_boundary(metadata.product)
        t0 = time.perf_counter()
        try:
            result = self._model_gateway.invoke(
                task_type=f"{metadata.product.value}:{task_type}",
                prompt=prompt,
                prefer_local=prefer_local,
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            self._record_span(
                metadata,
                component="model_gateway",
                operation="invoke",
                duration_ms=elapsed_ms,
                attributes={
                    "provider": result.get("provider", "unknown"),
                    "cached": result.get("cached", False),
                    "gateway_instance_id": self._model_gateway_id,
                },
            )
            return {**result, "gateway_instance_id": self._model_gateway_id}
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            self._record_span(
                metadata,
                component="model_gateway",
                operation="invoke",
                duration_ms=elapsed_ms,
                status="error",
                attributes={"error": str(exc)},
            )
            raise

    def assemble_context(
        self,
        *,
        metadata: ProductTaskMetadata,
        query: str,
        records: list[ContextSourceRecord],
        max_tokens: int | None = None,
    ) -> ContextAssemblyPackage:
        """Assemble a context package via the shared ContextAssemblyEngine."""
        boundary = self.get_boundary(metadata.product)
        token_budget = min(max_tokens or boundary.max_context_tokens, boundary.max_context_tokens)
        t0 = time.perf_counter()
        request = ContextAssemblyRequest(
            task_id=metadata.task_id,
            project_id=metadata.project_id or metadata.product.value,
            query=query,
            agent_role=metadata.specialist_role,
            max_tokens=token_budget,
            persist=False,
            records=records,
        )
        package = self._context_engine.assemble(request)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self._record_span(
            metadata,
            component="context_engine",
            operation="assemble",
            duration_ms=elapsed_ms,
            attributes={
                "included_count": len(package.retrieved_records),
                "total_tokens": package.total_tokens,
            },
        )
        return package

    def store_memory(
        self,
        *,
        metadata: ProductTaskMetadata,
        domain: MemoryDomain,
        title: str,
        content: str,
        knowledge_class: KnowledgeClass = KnowledgeClass.RETRIEVED_EXTERNAL,
        read_scopes: list[ProductScope] | None = None,
        write_scopes: list[ProductScope] | None = None,
        tags: list[str] | None = None,
    ) -> MemoryStoreResult:
        """Store a record in SharedIntelligenceMemoryStore enforcing product boundaries."""
        boundary = self.get_boundary(metadata.product)
        if domain not in boundary.allowed_memory_write_domains:
            raise ProductPermissionDeniedError(
                f"Product '{metadata.product.value}' is not permitted to write to memory domain '{domain.value}'."
            )
        effective_read_scopes = read_scopes or [metadata.product]
        effective_write_scopes = write_scopes or [metadata.product]
        if not boundary.allow_cross_product_write:
            disallowed_writers = [
                scope for scope in effective_write_scopes if scope != metadata.product
            ]
            if disallowed_writers:
                raise ProductPermissionDeniedError(
                    f"Product '{metadata.product.value}' cannot grant cross-product write scopes: "
                    f"{[s.value for s in disallowed_writers]}."
                )

        record = MemoryRecord(
            domain=domain,
            record_type=f"{metadata.product.value}:{metadata.workflow_name}",
            title=title,
            content=content,
            knowledge_class=knowledge_class,
            tags=list(
                {
                    *(tags or []),
                    f"product:{metadata.product.value}",
                    f"workflow:{metadata.workflow_name}",
                    f"trace:{metadata.trace_id}",
                }
            ),
            source_refs=[
                SourceReference(
                    source_type="workflow",
                    source_id=metadata.task_id,
                    uri=f"trace://{metadata.trace_id}",
                )
            ],
            access_control=AccessControlPolicy(
                owner_product=metadata.product,
                read_scopes=effective_read_scopes,
                write_scopes=effective_write_scopes,
            ),
            metadata={
                "product": metadata.product.value,
                "task_id": metadata.task_id,
                "trace_id": metadata.trace_id,
                "workflow_name": metadata.workflow_name,
                "project_id": metadata.project_id,
                "specialist_role": metadata.specialist_role,
            },
        )

        t0 = time.perf_counter()
        result = self._memory_store.store_record(
            record=record,
            requester_product=metadata.product,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self._record_span(
            metadata,
            component="memory_store",
            operation="store_record",
            duration_ms=elapsed_ms,
            attributes={"domain": domain.value, "record_id": result.record.record_id},
        )
        return result

    def query_memory(
        self,
        *,
        metadata: ProductTaskMetadata,
        domain: MemoryDomain | None = None,
        text_query: str | None = None,
        tags: list[str] | None = None,
        limit: int = 20,
    ) -> list[MemoryRecord]:
        """Query SharedIntelligenceMemoryStore enforcing product domain and scope permissions."""
        boundary = self.get_boundary(metadata.product)
        if domain is not None and domain not in boundary.allowed_memory_read_domains:
            raise ProductPermissionDeniedError(
                f"Product '{metadata.product.value}' is not permitted to read memory domain '{domain.value}'."
            )

        t0 = time.perf_counter()
        query = MemoryQuery(
            requester_product=metadata.product,
            domain=domain,
            text_query=text_query,
            tags=tags or [],
            limit=limit,
        )
        records = self._memory_store.query_records(query)
        filtered = [
            rec
            for rec in records
            if rec.domain in boundary.allowed_memory_read_domains
            and (
                boundary.allow_cross_product_read
                or rec.access_control.owner_product in (metadata.product, ProductScope.SHARED)
            )
        ]
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self._record_span(
            metadata,
            component="memory_store",
            operation="query_records",
            duration_ms=elapsed_ms,
            attributes={
                "domain": domain.value if domain else "all",
                "returned_count": len(filtered),
            },
        )
        return filtered

    def get_memory_record(
        self,
        *,
        metadata: ProductTaskMetadata,
        record_id: str,
    ) -> MemoryRecord:
        """Fetch a single memory record by ID, enforcing store and boundary permissions."""
        boundary = self.get_boundary(metadata.product)
        record = self._memory_store.get_record(
            record_id=record_id,
            requester_product=metadata.product,
        )
        if record.domain not in boundary.allowed_memory_read_domains:
            raise MemoryAccessDeniedError(
                f"Product '{metadata.product.value}' cannot read domain '{record.domain.value}'."
            )
        if not boundary.allow_cross_product_read and record.access_control.owner_product not in (
            metadata.product,
            ProductScope.SHARED,
        ):
            raise MemoryAccessDeniedError(
                f"Cross-product read denied for '{metadata.product.value}' on "
                f"'{record.access_control.owner_product.value}'."
            )
        return record

    def execute_specialist_workflow(
        self,
        request: SpecialistWorkflowRequest,
    ) -> SpecialistWorkflowResult:
        """Execute a product-specific specialist workflow on the shared runtime."""
        metadata = request.metadata
        boundary = self.get_boundary(metadata.product)
        if boundary.allowed_workflows and metadata.workflow_name not in boundary.allowed_workflows:
            raise ProductPermissionDeniedError(
                f"Workflow '{metadata.workflow_name}' is not permitted for product '{metadata.product.value}'."
            )

        self._connected_products.add(metadata.product)
        trace = self._start_trace(metadata)
        agent_execution_id = f"exec-{uuid4().hex[:12]}"
        t_workflow = time.perf_counter()

        # 1. Read permitted memory records if domains requested
        memory_records: list[MemoryRecord] = []
        for domain in request.memory_domains:
            memory_records.extend(
                self.query_memory(
                    metadata=metadata,
                    domain=domain,
                    text_query=request.context_query or request.prompt,
                    limit=10,
                )
            )

        # 2. Assemble context package if context query or memory records exist
        context_package: ContextAssemblyPackage | None = None
        if request.context_query or memory_records:
            source_records = [
                ContextSourceRecord(
                    record_id=rec.record_id,
                    domain=(
                        ContextDomain.RESEARCH_EVIDENCE
                        if rec.domain == MemoryDomain.RESEARCH
                        else ContextDomain.ENGINEERING_MEMORY
                    ),
                    title=rec.title,
                    content=rec.content,
                    project_id=metadata.project_id or metadata.product.value,
                    task_id=metadata.task_id,
                    source_ref=f"memory://{rec.domain.value}/{rec.record_id}",
                    confidence=0.9,
                    metadata={"product_scope": rec.access_control.owner_product.value},
                )
                for rec in memory_records
            ]
            context_package = self.assemble_context(
                metadata=metadata,
                query=request.context_query or request.prompt,
                records=source_records,
            )

        # 3. Invoke shared model gateway
        assembled_prompt = request.prompt
        if context_package and context_package.retrieved_records:
            ctx_snippets = "\n".join(r.content for r in context_package.retrieved_records)
            assembled_prompt = f"Context:\n{ctx_snippets}\n\nTask:\n{request.prompt}"

        model_response = self.invoke_model(
            metadata=metadata,
            task_type=request.task_class,
            prompt=assembled_prompt,
        )
        raw_output = str(model_response.get("output", ""))
        model_used = str(model_response.get("provider", "unknown"))

        # 4. Run optional product specialist post-processor
        handler = self._specialist_handlers.get((metadata.product, metadata.workflow_name))
        final_output = (
            handler(request, raw_output, context_package) if handler is not None else raw_output
        )

        # 5. Optionally persist output to shared memory
        persisted_memory_id: str | None = None
        if request.persist_output_domain is not None:
            store_res = self.store_memory(
                metadata=metadata,
                domain=request.persist_output_domain,
                title=f"{metadata.workflow_name}:{metadata.task_id}",
                content=final_output,
                knowledge_class=KnowledgeClass.MODEL_SUGGESTION,
            )
            persisted_memory_id = store_res.record.record_id

        elapsed_ms = (time.perf_counter() - t_workflow) * 1000.0
        self._record_span(
            metadata,
            component="agent_runtime",
            operation="execute_specialist_workflow",
            duration_ms=elapsed_ms,
            attributes={
                "agent_execution_id": agent_execution_id,
                "agent_runtime_id": self._agent_runtime_id,
            },
        )
        trace.completed_at = _utc_now()
        trace.status = "completed"

        return SpecialistWorkflowResult(
            task_id=metadata.task_id,
            trace_id=metadata.trace_id,
            product=metadata.product,
            workflow_name=metadata.workflow_name,
            agent_execution_id=agent_execution_id,
            model_used=model_used,
            gateway_instance_id=self._model_gateway_id,
            output_text=final_output,
            context_items_used=len(context_package.retrieved_records) if context_package else 0,
            memory_records_read=len(memory_records),
            persisted_memory_id=persisted_memory_id,
            status="completed",
        )

    def get_trace(self, trace_id: str) -> WorkflowTraceRecord | None:
        """Retrieve a workflow trace by trace_id."""
        return self._traces.get(trace_id)

    def list_traces(self, product: ProductScope | None = None) -> list[WorkflowTraceRecord]:
        """List recorded workflow traces, optionally filtered by product."""
        traces = [self._traces[tid] for tid in self._trace_order if tid in self._traces]
        if product is not None:
            return [t for t in traces if t.product == product]
        return traces

    def health_report(self) -> SharedIntelligenceHealthReport:
        """Return health and configuration status across all shared intelligence components."""
        has_provider = (
            self._model_gateway.local_provider is not None
            or self._model_gateway.remote_provider is not None
        )
        gateway_status = (
            ComponentHealthStatus.HEALTHY if has_provider else ComponentHealthStatus.DEGRADED
        )
        components = [
            ServiceComponentHealth(
                name="model_gateway",
                status=gateway_status,
                instance_id=self._model_gateway_id,
                details={
                    "has_local_provider": self._model_gateway.local_provider is not None,
                    "has_remote_provider": self._model_gateway.remote_provider is not None,
                },
            ),
            ServiceComponentHealth(
                name="agent_runtime",
                status=ComponentHealthStatus.HEALTHY,
                instance_id=self._agent_runtime_id,
                details={"registered_workflows": len(self._specialist_handlers)},
            ),
            ServiceComponentHealth(
                name="context_engine",
                status=ComponentHealthStatus.HEALTHY,
                instance_id=self._context_engine_id,
            ),
            ServiceComponentHealth(
                name="memory_store",
                status=ComponentHealthStatus.HEALTHY,
                instance_id=self._memory_store_id,
                details={"domain_stats": self._memory_store.get_domain_stats()},
            ),
        ]
        overall = (
            ComponentHealthStatus.HEALTHY
            if all(c.status == ComponentHealthStatus.HEALTHY for c in components)
            else ComponentHealthStatus.DEGRADED
        )
        return SharedIntelligenceHealthReport(
            service_name=self._config.service_name,
            overall_status=overall,
            single_model_runtime_enforced=self._config.enforce_single_model_runtime,
            model_gateway_instance_id=self._model_gateway_id,
            connected_products=sorted(self._connected_products, key=lambda p: p.value),
            components=components,
            total_traces_recorded=len(self._traces),
        )


class ProductIntelligenceClient:
    """Thin product-scoped client bound to the shared intelligence service."""

    def __init__(self, *, product: ProductScope, service: SharedIntelligenceService) -> None:
        self._product = product
        self._service = service

    @property
    def product(self) -> ProductScope:
        return self._product

    @property
    def model_gateway(self) -> ModelGateway:
        return self._service.model_gateway

    @property
    def model_gateway_instance_id(self) -> str:
        return self._service.model_gateway_instance_id

    def build_metadata(
        self,
        *,
        workflow_name: str,
        project_id: str | None = None,
        specialist_role: str = "general",
        tags: dict[str, str] | None = None,
    ) -> ProductTaskMetadata:
        return ProductTaskMetadata(
            product=self._product,
            workflow_name=workflow_name,
            project_id=project_id,
            specialist_role=specialist_role,
            tags=tags or {},
        )

    def execute_workflow(
        self,
        *,
        workflow_name: str,
        prompt: str,
        context_query: str | None = None,
        memory_domains: list[MemoryDomain] | None = None,
        persist_output_domain: MemoryDomain | None = None,
        project_id: str | None = None,
        specialist_role: str = "general",
        task_class: str = "general",
    ) -> SpecialistWorkflowResult:
        metadata = self.build_metadata(
            workflow_name=workflow_name,
            project_id=project_id,
            specialist_role=specialist_role,
        )
        request = SpecialistWorkflowRequest(
            metadata=metadata,
            prompt=prompt,
            context_query=context_query,
            memory_domains=memory_domains or [],
            persist_output_domain=persist_output_domain,
            task_class=task_class,
        )
        return self._service.execute_specialist_workflow(request)


_SHARED_SERVICE_INSTANCE: SharedIntelligenceService | None = None


def get_shared_intelligence_service(
    *,
    model_gateway: ModelGateway | None = None,
    reset: bool = False,
) -> SharedIntelligenceService:
    """Return the process-wide SharedIntelligenceService singleton."""
    global _SHARED_SERVICE_INSTANCE
    if reset or _SHARED_SERVICE_INSTANCE is None:
        _SHARED_SERVICE_INSTANCE = SharedIntelligenceService(model_gateway=model_gateway)
    return _SHARED_SERVICE_INSTANCE
