"""Architecture Option Generator (P3-01).

Produces multiple viable project architectures before code generation by reusing
L3-verified ENVIOR capabilities, existing architecture alternative generation,
architecture graph construction, and policy-based selection modules.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from packages.common_models.architecture_options import (
    ArchitectureComparisonMatrix,
    ArchitectureComparisonRow,
    ArchitectureDecisionRecord,
    ArchitectureOption,
    ArchitectureOptionSet,
    ArchitectureStyle,
    ComponentDataFlowDiagram,
    ComponentNode,
    ConstraintCheckResult,
    CostComplexityEstimate,
    DataFlowEdge,
    DeploymentTopology,
    IntegrationPlanItem,
    OptionApprovalStatus,
    PersistencePlan,
    ReliabilityRecoveryDesign,
    RiskItem,
    StackSelection,
    TradeOffRiskReport,
    TrustBoundary,
)
from packages.common_models.project_contract import ProjectContract
from workers.foundry.architecture_alternatives import (
    L3_VERIFIED_CAPABILITIES,
    generate_architecture_alternatives,
)
from workers.foundry.architecture_graph import build_architecture_graph
from workers.foundry.architecture_selection import (
    ArchitectureAlternative,
    SelectionPolicy,
    select_architecture,
)

_STYLE_PROFILES: dict[ArchitectureStyle, dict[str, Any]] = {
    ArchitectureStyle.MODULAR_REUSE: {
        "deployment_model": "modular_containers",
        "scaling_strategy": "horizontal_service_autoscale",
        "multi_az": True,
        "availability_pct": 99.9,
        "rto_minutes": 15,
        "rpo_minutes": 5,
        "base_cost_min": 85.0,
        "base_cost_max": 240.0,
        "cost_tier": "low",
        "complexity_score": 5,
        "operational_overhead": "medium",
        "base_delivery_days": 8,
        "reversibility": "high",
        "lock_in_level": "low",
        "risk_level": "low",
        "pros": [
            "Maximizes reuse of L3-verified ENVIOR subsystems and data models",
            "Clear module boundaries isolate failures and speed up verification",
            "Supports multi-AZ deployment without full microservice operational cost",
        ],
        "cons": [
            "Requires contract alignment across reused modules and custom glue",
            "Moderate container configuration compared to a single-process app",
        ],
    },
    ArchitectureStyle.MONOLITH_FIRST: {
        "deployment_model": "single_container",
        "scaling_strategy": "vertical_then_horizontal_replicas",
        "multi_az": False,
        "availability_pct": 99.5,
        "rto_minutes": 30,
        "rpo_minutes": 15,
        "base_cost_min": 25.0,
        "base_cost_max": 95.0,
        "cost_tier": "low",
        "complexity_score": 3,
        "operational_overhead": "low",
        "base_delivery_days": 10,
        "reversibility": "medium",
        "lock_in_level": "low",
        "risk_level": "low",
        "pros": [
            "Lowest infrastructure cost and simplest deployment pipeline",
            "Reuses verified ENVIOR data models with zero cross-service latency",
            "Minimal operational overhead for small teams and early validation",
        ],
        "cons": [
            "Lower reuse of pre-built container/API subsystems",
            "Single deployable unit limits independent scaling and HA isolation",
        ],
    },
    ArchitectureStyle.SERVICE_ORIENTED: {
        "deployment_model": "multi_service_containers",
        "scaling_strategy": "independent_service_autoscale",
        "multi_az": True,
        "availability_pct": 99.95,
        "rto_minutes": 10,
        "rpo_minutes": 1,
        "base_cost_min": 220.0,
        "base_cost_max": 680.0,
        "cost_tier": "medium",
        "complexity_score": 8,
        "operational_overhead": "high",
        "base_delivery_days": 14,
        "reversibility": "low",
        "lock_in_level": "medium",
        "risk_level": "medium",
        "pros": [
            "Independently scalable containerized services with strict blast-radius isolation",
            "Highest target availability and fastest recovery objectives (RTO/RPO)",
            "Direct deployment of L3-verified container blueprints and API subsystems",
        ],
        "cons": [
            "Highest infrastructure cost and operational complexity",
            "Distributed tracing, service discovery, and network failure handling required",
        ],
    },
}

_CAPABILITY_PACKAGES: dict[str, tuple[str, str]] = {
    "instructor-container-blueprint": ("instructor", ">=1.7,<2.0"),
    "instructor-data-models": ("pydantic", ">=2.9,<3.0"),
    "instructor-api-subsystem": ("instructor", ">=1.7,<2.0"),
    "resend-python-container-blueprint": ("resend", ">=2.4,<3.0"),
    "openai-swarm-data-models": ("openai", ">=1.50,<2.0"),
    "qdrant-client-data-models": ("qdrant-client", ">=1.12,<2.0"),
    "unleash-client-python-container-blueprint": ("UnleashClient", ">=5.12,<6.0"),
    "stripe-python-api-subsystem": ("stripe", ">=11.0,<12.0"),
}

_CAPABILITY_INTEGRATION_HINTS: dict[str, dict[str, str]] = {
    "stripe-python-api-subsystem": {
        "name": "Stripe Billing API",
        "provider": "stripe",
        "kind": "payments_api",
        "auth_method": "api_key",
        "fallback_strategy": "idempotent webhook queue and retry with exponential backoff",
    },
    "resend-python-container-blueprint": {
        "name": "Resend Email Service",
        "provider": "resend",
        "kind": "email_notifications",
        "auth_method": "api_key",
        "fallback_strategy": "outbox table persistence with dead-letter retry worker",
    },
    "qdrant-client-data-models": {
        "name": "Qdrant Vector Store",
        "provider": "qdrant",
        "kind": "vector_database",
        "auth_method": "api_key_tls",
        "fallback_strategy": "fallback to relational full-text search when vector index unavailable",
    },
    "unleash-client-python-container-blueprint": {
        "name": "Unleash Feature Flags",
        "provider": "unleash",
        "kind": "feature_flags",
        "auth_method": "bearer_token",
        "fallback_strategy": "local cached flag snapshot with safe-default evaluation",
    },
    "instructor-api-subsystem": {
        "name": "Structured LLM Gateway",
        "provider": "model_gateway",
        "kind": "llm_inference",
        "auth_method": "scoped_api_key",
        "fallback_strategy": "schema validation retry then deterministic degraded response",
    },
    "openai-swarm-data-models": {
        "name": "Multi-Agent Orchestration",
        "provider": "agent_runtime",
        "kind": "agent_orchestration",
        "auth_method": "internal_token",
        "fallback_strategy": "bounded step budget with deterministic handoff fallback",
    },
}


def _safe_mermaid_id(raw: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_]", "_", raw)
    return f"n_{cleaned}" if cleaned and cleaned[0].isdigit() else (cleaned or "node")


def _normalize_input(contract_or_spec: ProjectContract | dict[str, Any]) -> dict[str, Any]:
    """Normalize either a P1-01 ProjectContract or a lightweight dict spec."""
    if isinstance(contract_or_spec, ProjectContract):
        req_texts: list[str] = []
        for req in contract_or_spec.requirements:
            text = f"{req.title} {req.description}".strip()
            if text:
                req_texts.append(text)
        for integ in contract_or_spec.integrations:
            hint = f"{integ.name} {integ.provider} {integ.kind}".strip()
            if hint:
                req_texts.append(hint)
        if not req_texts and contract_or_spec.problem.summary:
            req_texts.append(contract_or_spec.problem.summary)

        has_pii = any(
            ent.sensitivity.value in {"pii", "confidential", "restricted"}
            for ent in contract_or_spec.data_entities
        )
        return {
            "project_id": contract_or_spec.project_id,
            "project_name": contract_or_spec.name,
            "requirements": req_texts,
            "preferred_stack": list(contract_or_spec.constraints.preferred_stack),
            "forbidden_stack": list(contract_or_spec.constraints.forbidden_stack),
            "hosting_target": contract_or_spec.constraints.hosting_target or "container_platform",
            "budget_usd_monthly": contract_or_spec.constraints.budget_usd_monthly,
            "latency_slo_ms": contract_or_spec.constraints.latency_slo_ms,
            "availability_slo_pct": contract_or_spec.constraints.availability_slo_pct,
            "entities": [ent.name for ent in contract_or_spec.data_entities],
            "has_sensitive_data": has_pii,
            "integrations": [
                {
                    "name": i.name,
                    "provider": i.provider,
                    "kind": i.kind,
                    "auth_method": i.auth_method,
                    "fallback_strategy": i.fallback_strategy,
                }
                for i in contract_or_spec.integrations
            ],
            "security_requirements": list(
                contract_or_spec.security_compliance.security_requirements
            ),
            "compliance_frameworks": list(
                contract_or_spec.security_compliance.compliance_frameworks
            ),
        }

    constraints = contract_or_spec.get("constraints", {})
    sec = contract_or_spec.get("security_compliance", {})
    raw_entities = contract_or_spec.get("data_entities", [])
    entity_names: list[str] = []
    has_sensitive = bool(contract_or_spec.get("has_sensitive_data", False))
    for ent in raw_entities:
        if isinstance(ent, str):
            entity_names.append(ent)
        elif isinstance(ent, dict):
            if ent.get("name"):
                entity_names.append(str(ent["name"]))
            if str(ent.get("sensitivity", "")).lower() in {"pii", "confidential", "restricted"}:
                has_sensitive = True

    return {
        "project_id": str(contract_or_spec.get("project_id", "proj-default")),
        "project_name": str(
            contract_or_spec.get("name", contract_or_spec.get("project_name", "Untitled Project"))
        ),
        "requirements": [
            str(r) for r in contract_or_spec.get("requirements", []) if str(r).strip()
        ],
        "preferred_stack": [str(s) for s in constraints.get("preferred_stack", [])],
        "forbidden_stack": [str(s) for s in constraints.get("forbidden_stack", [])],
        "hosting_target": str(constraints.get("hosting_target") or "container_platform"),
        "budget_usd_monthly": constraints.get("budget_usd_monthly"),
        "latency_slo_ms": constraints.get("latency_slo_ms"),
        "availability_slo_pct": constraints.get("availability_slo_pct"),
        "entities": entity_names,
        "has_sensitive_data": has_sensitive,
        "integrations": list(contract_or_spec.get("integrations", [])),
        "security_requirements": [str(s) for s in sec.get("security_requirements", [])],
        "compliance_frameworks": [str(c) for c in sec.get("compliance_frameworks", [])],
    }


def _build_diagram_and_boundaries(
    *,
    style: ArchitectureStyle,
    reused: list[dict[str, Any]],
    custom_work: list[str],
    spec: dict[str, Any],
    verified_pool: list[dict[str, Any]],
) -> tuple[ComponentDataFlowDiagram, list[TrustBoundary]]:
    """Build component/data-flow diagram and trust boundaries using architecture_graph."""
    reused_names = [c["name"] for c in reused]
    data_stores: list[dict[str, Any]] = [
        {"name": "primary-db", "trust_zone": "data", "engine": "postgresql:16"}
    ]
    if any("qdrant" in n or "vector" in n for n in reused_names):
        data_stores.append({"name": "qdrant-vector-db", "trust_zone": "data", "engine": "qdrant"})
    if spec.get("latency_slo_ms") and int(spec["latency_slo_ms"]) <= 200:
        data_stores.append({"name": "redis-cache", "trust_zone": "data", "engine": "redis:7"})

    interfaces = [{"name": "api-gateway", "trust_zone": "edge"}]
    services = [{"name": "core-app-service", "trust_zone": "internal"}]
    modules = [{"name": f"custom:{item}", "trust_zone": "internal"} for item in custom_work]

    graph = build_architecture_graph(
        proposed_architecture={
            "selected_capabilities": reused_names,
            "interfaces": interfaces,
            "services": services,
            "modules": modules,
            "data_stores": data_stores,
            "dependencies": [
                {"source": "api-gateway", "target": "core-app-service", "relation": "routes_to"},
                {"source": "core-app-service", "target": "primary-db", "relation": "persists_to"},
                *[
                    {"source": "core-app-service", "target": cap_name, "relation": "invokes"}
                    for cap_name in reused_names
                ],
                *[
                    {"source": "core-app-service", "target": f"custom:{item}", "relation": "calls"}
                    for item in custom_work
                ],
            ],
        },
        capabilities=verified_pool,
    )

    reused_set = set(reused_names)
    nodes: list[ComponentNode] = []
    for raw_node in graph["nodes"]:
        nid = str(raw_node["id"])
        meta = raw_node.get("metadata", {})
        is_reused = nid in reused_set
        nodes.append(
            ComponentNode(
                id=nid,
                name=nid,
                node_type=str(raw_node.get("type", "module")),
                trust_zone=str(raw_node.get("trust_zone", "internal")),
                source="catalog_reuse" if is_reused else "custom",
                capability_name=nid if is_reused else None,
                maturity=str(meta.get("maturity", "L3" if is_reused else "L0")),
            )
        )

    data_class = "confidential" if spec.get("has_sensitive_data") else "internal"
    edges: list[DataFlowEdge] = []
    for raw_edge in graph["edges"]:
        crosses = bool(raw_edge.get("crosses_trust_boundary", False))
        protocol = (
            "https_tls"
            if crosses
            else ("http_internal" if style == ArchitectureStyle.SERVICE_ORIENTED else "in_process")
        )
        edges.append(
            DataFlowEdge(
                source=str(raw_edge["source"]),
                target=str(raw_edge["target"]),
                relation=str(raw_edge.get("relation", "depends_on")),
                protocol=protocol,
                crosses_trust_boundary=crosses,
                data_classification=data_class if crosses else "internal",
            )
        )

    # Render deterministic Mermaid flowchart grouped by trust zone.
    zones: dict[str, list[ComponentNode]] = {}
    for node in nodes:
        zones.setdefault(node.trust_zone, []).append(node)

    mermaid_lines = ["flowchart LR"]
    for zone_name in sorted(zones):
        mermaid_lines.append(
            f'    subgraph zone_{_safe_mermaid_id(zone_name)}["Trust Zone: {zone_name}"]'
        )
        for node in sorted(zones[zone_name], key=lambda n: n.id):
            tag = "L3" if node.source == "catalog_reuse" else "custom"
            mermaid_lines.append(f'        {_safe_mermaid_id(node.id)}["{node.name} ({tag})"]')
        mermaid_lines.append("    end")
    for edge in edges:
        mermaid_lines.append(
            f"    {_safe_mermaid_id(edge.source)} -->|{edge.relation}| {_safe_mermaid_id(edge.target)}"
        )

    diagram = ComponentDataFlowDiagram(
        nodes=nodes,
        edges=edges,
        mermaid="\n".join(mermaid_lines),
    )

    # Extract trust boundaries from zone-crossing edges.
    node_zone = {n.id: n.trust_zone for n in nodes}
    boundary_edges: dict[tuple[str, str], list[str]] = {}
    for edge in edges:
        if edge.crosses_trust_boundary:
            pair = (node_zone.get(edge.source, "internal"), node_zone.get(edge.target, "internal"))
            boundary_edges.setdefault(pair, []).append(
                f"{edge.source} -> {edge.target} ({edge.relation})"
            )

    trust_boundaries: list[TrustBoundary] = []
    for (src_z, tgt_z), crossing in sorted(boundary_edges.items()):
        controls = [
            "TLS 1.3 in transit",
            "Least-privilege IAM / scoped credentials",
            "Strict Pydantic schema validation on boundary ingress",
        ]
        if src_z == "edge" or tgt_z == "edge":
            controls.extend(["JWT/OAuth2 authentication & RBAC enforcement", "Rate limiting & WAF"])
        if src_z == "data" or tgt_z == "data":
            controls.append("Encryption at rest (AES-256) and parameterized queries")
        if spec.get("has_sensitive_data") or spec.get("compliance_frameworks"):
            controls.append("PII redaction in logs and immutable audit trail")

        trust_boundaries.append(
            TrustBoundary(
                name=f"{src_z}-to-{tgt_z}-boundary",
                source_zone=src_z,
                target_zone=tgt_z,
                controls=controls,
                crossing_edges=crossing,
            )
        )

    return diagram, trust_boundaries


def _select_stack(
    style: ArchitectureStyle,
    reused: list[dict[str, Any]],
    spec: dict[str, Any],
) -> StackSelection:
    packages: dict[str, str] = {
        "fastapi": ">=0.115,<0.116",
        "pydantic": ">=2.9,<3.0",
        "sqlalchemy": ">=2.0,<2.1",
        "uvicorn": ">=0.32,<0.33",
    }
    if style == ArchitectureStyle.SERVICE_ORIENTED:
        packages["opentelemetry-sdk"] = ">=1.28,<2.0"
        packages["httpx"] = ">=0.27,<0.28"
    for cap in reused:
        pkg = _CAPABILITY_PACKAGES.get(cap["name"])
        if pkg:
            packages[pkg[0]] = pkg[1]

    preferred = [p.lower() for p in spec.get("preferred_stack", [])]
    framework = "fastapi"
    framework_version = "0.115.x"
    if "django" in preferred:
        framework = "django"
        framework_version = "5.1.x"
        packages["django"] = ">=5.1,<5.2"

    return StackSelection(
        language="python",
        runtime_version="3.12",
        framework=framework,
        framework_version=framework_version,
        packages=dict(sorted(packages.items())),
        container_base="python:3.12-slim",
    )


def _build_persistence_plan(
    style: ArchitectureStyle,
    reused: list[dict[str, Any]],
    spec: dict[str, Any],
) -> PersistencePlan:
    reused_names = {c["name"] for c in reused}
    primary = (
        "sqlite:3 (dev) / postgresql:16 (prod)"
        if style == ArchitectureStyle.MONOLITH_FIRST
        else "postgresql:16 (managed multi-AZ)"
    )
    vector_store = (
        "qdrant:1.12 (via qdrant-client-data-models)"
        if "qdrant-client-data-models" in reused_names
        else None
    )
    cache_store = (
        "redis:7"
        if (spec.get("latency_slo_ms") and int(spec["latency_slo_ms"]) <= 200)
        or style == ArchitectureStyle.SERVICE_ORIENTED
        else None
    )
    backup = (
        "point-in-time recovery + daily encrypted snapshots (30-day retention)"
        if style != ArchitectureStyle.MONOLITH_FIRST
        else "daily automated database snapshots (14-day retention)"
    )
    return PersistencePlan(
        primary_store=primary,
        vector_store=vector_store,
        cache_store=cache_store,
        migration_strategy="alembic versioned migrations with forward/rollback verification",
        backup_policy=backup,
        entities=list(spec.get("entities", [])),
    )


def _build_integrations(
    reused: list[dict[str, Any]],
    spec: dict[str, Any],
) -> list[IntegrationPlanItem]:
    items: list[IntegrationPlanItem] = []
    seen_names: set[str] = set()

    reused_names = [c["name"] for c in reused]
    for raw in spec.get("integrations", []):
        name = str(raw.get("name", "")).strip()
        if not name:
            continue
        provider = str(raw.get("provider", "")).lower()
        matched_cap = next(
            (
                cap_name
                for cap_name in reused_names
                if (provider and provider in cap_name.lower())
                or any(tok in cap_name.lower() for tok in name.lower().split())
            ),
            None,
        )
        items.append(
            IntegrationPlanItem(
                name=name,
                provider=str(raw.get("provider", "")),
                kind=str(raw.get("kind", "api")),
                auth_method=str(raw.get("auth_method", "api_key")),
                capability_reused=matched_cap,
                fallback_strategy=str(
                    raw.get("fallback_strategy")
                    or "circuit breaker with exponential backoff and degraded response"
                ),
            )
        )
        seen_names.add(name.lower())

    for cap_name in reused_names:
        hint = _CAPABILITY_INTEGRATION_HINTS.get(cap_name)
        if hint and hint["name"].lower() not in seen_names:
            items.append(
                IntegrationPlanItem(
                    name=hint["name"],
                    provider=hint["provider"],
                    kind=hint["kind"],
                    auth_method=hint["auth_method"],
                    capability_reused=cap_name,
                    fallback_strategy=hint["fallback_strategy"],
                )
            )
            seen_names.add(hint["name"].lower())

    return items


def _build_deployment_topology(
    style: ArchitectureStyle,
    reused: list[dict[str, Any]],
    spec: dict[str, Any],
) -> DeploymentTopology:
    profile = _STYLE_PROFILES[style]
    hosting = spec.get("hosting_target") or "container_platform"
    if hosting == "unspecified":
        hosting = (
            "aws_ecs_fargate"
            if style != ArchitectureStyle.MONOLITH_FIRST
            else "single_container_vm"
        )

    if style == ArchitectureStyle.MONOLITH_FIRST:
        units = [{"name": "app-monolith", "replicas": 1, "kind": "container"}]
    elif style == ArchitectureStyle.MODULAR_REUSE:
        units = [
            {"name": "api-core", "replicas": 2, "kind": "container"},
            {"name": "background-worker", "replicas": 1, "kind": "container"},
        ]
    else:
        units = [{"name": "api-gateway", "replicas": 2, "kind": "container"}]
        for cap in reused:
            if cap.get("kind") in {"container_blueprint", "api_subsystem"}:
                units.append({"name": cap["name"], "replicas": 2, "kind": "service_container"})
        if len(units) == 1:
            units.append({"name": "core-service", "replicas": 2, "kind": "service_container"})

    return DeploymentTopology(
        model=profile["deployment_model"],
        hosting_target=hosting,
        environments=["dev", "staging", "prod"],
        scaling_strategy=profile["scaling_strategy"],
        multi_az=bool(profile["multi_az"]),
        units=units,
    )


def _build_reliability_design(
    style: ArchitectureStyle,
    spec: dict[str, Any],
) -> ReliabilityRecoveryDesign:
    profile = _STYLE_PROFILES[style]
    failure_modes = [
        "External integration timeout or rate-limit exhaustion",
        "Primary database connection saturation or failover",
    ]
    if style == ArchitectureStyle.SERVICE_ORIENTED:
        failure_modes.append("Inter-service network partition or cascading retry storm")
    elif style == ArchitectureStyle.MONOLITH_FIRST:
        failure_modes.append("Single-process crash causes brief full-service unavailability")

    retry_and_fallback = [
        "Bounded retries with jitter and circuit breakers on external APIs",
        "Graceful shutdown draining in-flight requests on container SIGTERM",
    ]
    if profile["multi_az"]:
        retry_and_fallback.append("Multi-AZ automatic failover with read/write health probing")

    return ReliabilityRecoveryDesign(
        target_availability_pct=float(profile["availability_pct"]),
        rto_minutes=int(profile["rto_minutes"]),
        rpo_minutes=int(profile["rpo_minutes"]),
        failure_modes=failure_modes,
        retry_and_fallback=retry_and_fallback,
        health_checks=["GET /healthz (liveness)", "GET /readyz (readiness + DB ping)"],
    )


def _estimate_cost_complexity(
    style: ArchitectureStyle,
    reused: list[dict[str, Any]],
    custom_work: list[str],
    persistence: PersistencePlan,
) -> CostComplexityEstimate:
    profile = _STYLE_PROFILES[style]
    extra_min = 0.0
    extra_max = 0.0
    if persistence.vector_store:
        extra_min += 25.0
        extra_max += 90.0
    if persistence.cache_store:
        extra_min += 15.0
        extra_max += 55.0

    cost_min = round(float(profile["base_cost_min"]) + extra_min, 2)
    cost_max = round(float(profile["base_cost_max"]) + extra_max, 2)
    cost_tier = "low" if cost_max <= 250 else ("medium" if cost_max <= 750 else "high")
    complexity = min(10, int(profile["complexity_score"]) + (1 if len(custom_work) >= 3 else 0))
    delivery_days = max(
        3, int(profile["base_delivery_days"]) + len(custom_work) * 2 - min(3, len(reused))
    )

    return CostComplexityEstimate(
        monthly_cost_usd_min=cost_min,
        monthly_cost_usd_max=cost_max,
        cost_tier=cost_tier,
        complexity_score=complexity,
        operational_overhead=str(profile["operational_overhead"]),
        estimated_delivery_days=delivery_days,
        uncertainty_notes=[
            "Cloud egress and LLM/API token volume scale with production traffic.",
            "Estimates assume baseline non-GPU container workloads.",
        ],
    )


def _evaluate_constraints(
    *,
    stack: StackSelection,
    cost: CostComplexityEstimate,
    reliability: ReliabilityRecoveryDesign,
    trust_boundaries: list[TrustBoundary],
    spec: dict[str, Any],
) -> list[ConstraintCheckResult]:
    checks: list[ConstraintCheckResult] = []

    # 1. Forbidden stack check (mandatory).
    forbidden = [f.strip().lower() for f in spec.get("forbidden_stack", []) if f.strip()]
    if forbidden:
        stack_tokens = {
            stack.language.lower(),
            stack.framework.lower(),
            stack.container_base.lower(),
            *(pkg.lower() for pkg in stack.packages),
        }
        violated = [f for f in forbidden if any(f in tok for tok in stack_tokens)]
        checks.append(
            ConstraintCheckResult(
                constraint_id="constraint-forbidden-stack",
                description=f"Must not use forbidden stack items: {', '.join(forbidden)}",
                mandatory=True,
                satisfied=len(violated) == 0,
                reason=(
                    "No forbidden stack technologies selected."
                    if not violated
                    else f"Selected stack uses forbidden items: {', '.join(violated)}."
                ),
            )
        )

    # 2. Monthly budget check (mandatory when specified).
    budget = spec.get("budget_usd_monthly")
    if budget is not None:
        budget_val = float(budget)
        within_budget = cost.monthly_cost_usd_min <= budget_val
        checks.append(
            ConstraintCheckResult(
                constraint_id="constraint-monthly-budget",
                description=f"Estimated baseline monthly cost must not exceed ${budget_val:.2f}/mo",
                mandatory=True,
                satisfied=within_budget,
                reason=(
                    f"Baseline cost ${cost.monthly_cost_usd_min:.2f}/mo is within ${budget_val:.2f}/mo budget."
                    if within_budget
                    else f"Minimum estimated cost ${cost.monthly_cost_usd_min:.2f}/mo exceeds ${budget_val:.2f}/mo budget."
                ),
            )
        )

    # 3. Availability SLO check (mandatory when specified).
    avail_slo = spec.get("availability_slo_pct")
    if avail_slo is not None:
        slo_val = float(avail_slo)
        meets_slo = reliability.target_availability_pct >= slo_val
        checks.append(
            ConstraintCheckResult(
                constraint_id="constraint-availability-slo",
                description=f"Architecture must meet >= {slo_val:.2f}% availability SLO",
                mandatory=True,
                satisfied=meets_slo,
                reason=(
                    f"Target availability {reliability.target_availability_pct:.2f}% meets {slo_val:.2f}% SLO."
                    if meets_slo
                    else f"Target availability {reliability.target_availability_pct:.2f}% is below required {slo_val:.2f}% SLO."
                ),
            )
        )

    # 4. Security / compliance trust-boundary isolation check (mandatory when sensitive/compliance present).
    if (
        spec.get("has_sensitive_data")
        or spec.get("compliance_frameworks")
        or spec.get("security_requirements")
    ):
        has_boundaries = len(trust_boundaries) >= 1 and all(
            len(tb.controls) >= 2 for tb in trust_boundaries
        )
        checks.append(
            ConstraintCheckResult(
                constraint_id="constraint-trust-boundaries",
                description="Sensitive or regulated workloads must define explicit trust boundaries and controls",
                mandatory=True,
                satisfied=has_boundaries,
                reason=(
                    f"Defined {len(trust_boundaries)} trust boundaries with explicit security controls."
                    if has_boundaries
                    else "Missing explicit trust boundaries or security controls."
                ),
            )
        )

    return checks


def compare_architecture_options(option_set: ArchitectureOptionSet) -> ArchitectureComparisonMatrix:
    """Build a side-by-side comparison matrix for an ArchitectureOptionSet."""
    rows = [
        ArchitectureComparisonRow(
            option_id=opt.option_id,
            name=opt.name,
            style=opt.style,
            viable=opt.viable,
            score=opt.score,
            reuse_ratio=opt.trade_off_risk.reuse_ratio,
            reused_capability_count=len(opt.reused_capabilities),
            custom_work_count=len(opt.custom_work),
            monthly_cost_usd_min=opt.cost_complexity.monthly_cost_usd_min,
            monthly_cost_usd_max=opt.cost_complexity.monthly_cost_usd_max,
            complexity_score=opt.cost_complexity.complexity_score,
            operational_overhead=opt.cost_complexity.operational_overhead,
            trust_boundary_count=len(opt.trust_boundaries),
            target_availability_pct=opt.reliability.target_availability_pct,
            recommended=(opt.option_id == option_set.recommended_option_id),
        )
        for opt in option_set.options
    ]
    return ArchitectureComparisonMatrix(
        option_set_id=option_set.option_set_id,
        recommended_option_id=option_set.recommended_option_id,
        viable_count=option_set.viable_count,
        rows=rows,
    )


def generate_architecture_options(
    contract_or_spec: ProjectContract | dict[str, Any],
    *,
    verified_capabilities: list[dict[str, Any]] | None = None,
    min_maturity: str = "L3",
    policy: SelectionPolicy | None = None,
) -> ArchitectureOptionSet:
    """Generate multiple viable project architectures with diagrams, constraints, and ADRs.

    Reuses ``generate_architecture_alternatives`` (L3-verified ENVIOR capability pool),
    ``build_architecture_graph``, and ``select_architecture``.
    """
    spec = _normalize_input(contract_or_spec)
    cap_pool = (
        verified_capabilities if verified_capabilities is not None else L3_VERIFIED_CAPABILITIES
    )
    base = generate_architecture_alternatives(
        requirements=spec["requirements"],
        verified_capabilities=cap_pool,
        min_maturity=min_maturity,
    )

    options: list[ArchitectureOption] = []
    selection_inputs: list[ArchitectureAlternative] = []
    req_list = spec["requirements"] or ["core-application"]

    for raw_alt in base["alternatives"]:
        style = ArchitectureStyle(raw_alt["style"])
        profile = _STYLE_PROFILES[style]
        reused = list(raw_alt["reuse_opportunities"])
        custom_work = list(raw_alt["custom_components"])

        diagram, trust_boundaries = _build_diagram_and_boundaries(
            style=style,
            reused=reused,
            custom_work=custom_work,
            spec=spec,
            verified_pool=cap_pool,
        )
        stack = _select_stack(style, reused, spec)
        persistence = _build_persistence_plan(style, reused, spec)
        integrations = _build_integrations(reused, spec)
        deployment = _build_deployment_topology(style, reused, spec)
        reliability = _build_reliability_design(style, spec)
        cost_complexity = _estimate_cost_complexity(style, reused, custom_work, persistence)
        constraint_checks = _evaluate_constraints(
            stack=stack,
            cost=cost_complexity,
            reliability=reliability,
            trust_boundaries=trust_boundaries,
            spec=spec,
        )
        mandatory_ok = all(c.satisfied for c in constraint_checks if c.mandatory)

        risks = [
            RiskItem(
                severity="medium" if style == ArchitectureStyle.SERVICE_ORIENTED else "low",
                description=r,
                mitigation="Verify with automated contract tests and staged rollout gates.",
            )
            for r in raw_alt.get("risks", [])
        ]
        for failed in (c for c in constraint_checks if c.mandatory and not c.satisfied):
            risks.append(
                RiskItem(
                    severity="critical",
                    description=f"Violates mandatory constraint ({failed.constraint_id}): {failed.reason}",
                    mitigation="Select a compliant alternative or revise project constraints.",
                )
            )

        trade_off_risk = TradeOffRiskReport(
            pros=list(profile["pros"]),
            cons=list(profile["cons"]),
            risks=risks,
            reversibility=str(profile["reversibility"]),
            lock_in_level=str(profile["lock_in_level"]),
            reuse_ratio=float(raw_alt["trade_offs"]["reuse_ratio"]),
        )

        opt = ArchitectureOption(
            option_id=str(raw_alt["id"]),
            name=str(raw_alt["name"]),
            style=style,
            summary=str(raw_alt["summary"]),
            viable=mandatory_ok,
            mandatory_constraints_satisfied=mandatory_ok,
            constraint_checks=constraint_checks,
            reused_capabilities=reused,
            custom_work=custom_work,
            dependencies=dict(raw_alt.get("dependencies", {})),
            diagram=diagram,
            stack=stack,
            trust_boundaries=trust_boundaries,
            persistence=persistence,
            integrations=integrations,
            deployment=deployment,
            reliability=reliability,
            cost_complexity=cost_complexity,
            trade_off_risk=trade_off_risk,
            score=0.0,
            assumptions=list(raw_alt.get("assumptions", [])),
        )
        options.append(opt)

        selection_inputs.append(
            ArchitectureAlternative(
                alternative_id=opt.option_id,
                name=opt.name,
                description=opt.summary,
                capabilities=[c["name"] for c in reused],
                satisfies_requirements=list(req_list) if mandatory_ok else [],
                estimated_cost_tier=cost_complexity.cost_tier,
                risk_level=str(profile["risk_level"]),
            )
        )

    # Rank viable options using existing workers/foundry/architecture_selection.py
    selection_result = select_architecture(
        requirements=req_list,
        alternatives=selection_inputs,
        policy=policy or SelectionPolicy(min_requirement_coverage=1.0),
    )
    eval_by_id = {ev.alternative_id: ev for ev in selection_result.evaluations}
    for opt in options:
        ev = eval_by_id.get(opt.option_id)
        if ev is not None:
            opt.score = ev.score if opt.viable else -1.0

    viable_options = [o for o in options if o.viable]
    recommended_id = selection_result.selected_alternative_id if viable_options else None

    no_viable_explanation: str | None = None
    if not viable_options:
        reasons = [
            f"{opt.option_id}: "
            + "; ".join(c.reason for c in opt.constraint_checks if c.mandatory and not c.satisfied)
            for opt in options
        ]
        no_viable_explanation = (
            "No architecture option satisfied all mandatory constraints. " + " | ".join(reasons)
        )

    # Record Architecture Decision Records (ADRs).
    adrs: list[ArchitectureDecisionRecord] = []
    if recommended_id:
        rec = next(o for o in options if o.option_id == recommended_id)
        adrs.append(
            ArchitectureDecisionRecord(
                adr_id="adr-001-architecture-style",
                title=f"Propose {rec.name} for {spec['project_name']}",
                status="proposed",
                context=(
                    f"Evaluated {len(options)} candidate architectures against "
                    f"{len(spec['requirements'])} requirements and mandatory constraints."
                ),
                decision=(
                    f"Recommend '{rec.name}' ({rec.option_id}) with score {rec.score:.2f} "
                    f"and {rec.trade_off_risk.reuse_ratio:.0%} catalog capability reuse."
                ),
                consequences=[
                    f"Estimated monthly cost: ${rec.cost_complexity.monthly_cost_usd_min:.0f}-${rec.cost_complexity.monthly_cost_usd_max:.0f}/mo.",
                    f"Operational overhead: {rec.cost_complexity.operational_overhead}; target availability: {rec.reliability.target_availability_pct:.2f}%.",
                    "Requires explicit user approval before code composition begins.",
                ],
                alternatives_considered=[
                    o.option_id for o in options if o.option_id != recommended_id
                ],
                linked_option_id=recommended_id,
            )
        )
    else:
        adrs.append(
            ArchitectureDecisionRecord(
                adr_id="adr-001-architecture-style",
                title=f"Blocked architecture selection for {spec['project_name']}",
                status="proposed",
                context="All generated architecture options violated one or more mandatory constraints.",
                decision=no_viable_explanation
                or "No viable option available; user must relax constraints.",
                consequences=[
                    "Code generation is blocked until constraints are adjusted or overridden."
                ],
                alternatives_considered=[o.option_id for o in options],
                linked_option_id=None,
            )
        )

    all_reused_names = sorted({c["name"] for o in options for c in o.reused_capabilities})
    all_custom = sorted({item for o in options for item in o.custom_work})
    adrs.append(
        ArchitectureDecisionRecord(
            adr_id="adr-002-catalog-reuse-boundary",
            title="Reuse L3-verified ENVIOR capabilities before custom implementation",
            status="accepted",
            context=f"Evaluated {base['verified_pool_size']} verified capabilities at maturity >= {min_maturity}.",
            decision=(
                f"Reuse {len(all_reused_names)} verified capabilities "
                f"({', '.join(all_reused_names) or 'none'}) and scope custom work to "
                f"{len(all_custom)} uncovered items."
            ),
            consequences=[
                "Reduces implementation time and inherits L3 verification evidence.",
                "Uncovered requirements require dedicated tests and security review.",
            ],
            alternatives_considered=["greenfield-custom-build"],
            linked_option_id=recommended_id,
        )
    )

    placeholder_matrix = ArchitectureComparisonMatrix(
        option_set_id="pending",
        recommended_option_id=recommended_id,
        viable_count=len(viable_options),
        rows=[],
    )
    option_set = ArchitectureOptionSet(
        project_id=spec["project_id"],
        project_name=spec["project_name"],
        verified_pool_size=int(base["verified_pool_size"]),
        viable_count=len(viable_options),
        options=options,
        no_viable_explanation=no_viable_explanation,
        recommended_option_id=recommended_id,
        comparison=placeholder_matrix,
        adrs=adrs,
    )
    option_set.comparison = compare_architecture_options(option_set)
    return option_set


def approve_architecture_option(
    option_set: ArchitectureOptionSet,
    option_id: str,
    *,
    approver: str,
    notes: str = "",
    allow_non_viable_override: bool = False,
) -> ArchitectureOptionSet:
    """Record user approval of a selected architecture option and emit an accepted ADR."""
    target = next((o for o in option_set.options if o.option_id == option_id), None)
    if target is None:
        raise KeyError(
            f"Architecture option {option_id!r} not found in option set {option_set.option_set_id!r}"
        )
    if not target.viable and not allow_non_viable_override:
        failed = [c.reason for c in target.constraint_checks if c.mandatory and not c.satisfied]
        raise ValueError(
            f"Cannot approve non-viable option {option_id!r} without allow_non_viable_override=True: "
            + "; ".join(failed)
        )

    now = datetime.now(UTC)
    option_set.approval_status = OptionApprovalStatus.APPROVED
    option_set.approved_option_id = option_id
    option_set.approved_by = approver
    option_set.approved_at = now
    option_set.approval_notes = notes

    for adr in option_set.adrs:
        if adr.adr_id == "adr-001-architecture-style" and adr.status == "proposed":
            adr.status = "superseded"

    override_note = " (with explicit non-viable constraint override)" if not target.viable else ""
    option_set.adrs.append(
        ArchitectureDecisionRecord(
            adr_id=f"adr-approval-{len(option_set.adrs) + 1:03d}",
            title=f"User approved {target.name}{override_note}",
            status="accepted",
            context=f"User '{approver}' compared {len(option_set.options)} architecture options.",
            decision=f"Approved option '{target.name}' ({target.option_id}){override_note}.",
            consequences=[
                f"Proceed to constraint solving and source-aware composition for {target.option_id}.",
                *(["Approval notes: " + notes] if notes else []),
            ],
            alternatives_considered=[
                o.option_id for o in option_set.options if o.option_id != option_id
            ],
            linked_option_id=target.option_id,
            decided_by=approver,
            decided_at=now,
        )
    )
    return option_set
