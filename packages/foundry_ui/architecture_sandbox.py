"""P6-05 Architecture Sandbox & Assembly Floor service and UI renderer.

Reuses P3-01 Architecture Option Generator (`generate_architecture_options`)
and `AssemblyFloorService` seeded with ENVIOR's 8 L3-verified capabilities to
expose architecture alternatives, editable component diagrams, dependency and
data-flow views, compatibility warnings, reuse/adapted/generated breakdowns,
source/generated file links, and preview-vs-commit impact analysis.
"""

from __future__ import annotations

import copy
import html
import re
from datetime import UTC, datetime
from typing import Any

from packages.common_models.architecture_options import (
    ArchitectureOption,
    ArchitectureOptionSet,
    ComponentDataFlowDiagram,
    ComponentNode,
    DataFlowEdge,
)
from packages.common_models.architecture_sandbox import (
    ArchitectureAlternativeSummary,
    AssemblyFileLink,
    CodeOrigin,
    CodeOriginBreakdown,
    CompatibilityWarning,
    DataFlowView,
    DependencyView,
    DiagramEditOperation,
    DiagramEditRequest,
    EditMode,
    ImpactPreview,
    SandboxSession,
)
from packages.common_models.project_contract import ProjectContract
from packages.foundry_ui.assembly_floor import (
    AssemblyFloorService,
    AssemblySlot,
    CapabilityMaturity,
    CapabilitySpec,
    CompatibilityStatus,
)
from workers.foundry.architecture_option_generator import generate_architecture_options

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, Any]] = {
    "instructor-container-blueprint": {
        "name": "Instructor Container Blueprint",
        "maturity": "L3",
        "provides": ["container.runtime", "llm.structured_runtime"],
        "requires": [],
        "source_files": ["catalog/instructor/Dockerfile", "catalog/instructor/docker-compose.yml"],
        "role": "container-blueprint",
    },
    "instructor-data-models": {
        "name": "Instructor Data Models",
        "maturity": "L3",
        "provides": ["schema.validation", "structured.output"],
        "requires": [],
        "source_files": ["catalog/instructor/models/schemas.py"],
        "role": "data-models",
    },
    "instructor-api-subsystem": {
        "name": "Instructor API Subsystem",
        "maturity": "L3",
        "provides": ["api.extraction", "api.structured_llm"],
        "requires": ["schema.validation"],
        "source_files": ["catalog/instructor/api/routes.py", "catalog/instructor/api/client.py"],
        "role": "api-subsystem",
    },
    "resend-python-container-blueprint": {
        "name": "Resend Python Container Blueprint",
        "maturity": "L3",
        "provides": ["container.email_worker", "email.delivery"],
        "requires": [],
        "source_files": ["catalog/resend-python/Dockerfile", "catalog/resend-python/worker.py"],
        "role": "email-container",
    },
    "openai-swarm-data-models": {
        "name": "OpenAI Swarm Data Models",
        "maturity": "L3",
        "provides": ["agent.handoff_schema", "agent.context_models"],
        "requires": [],
        "source_files": ["catalog/openai-swarm/models/agent_models.py"],
        "role": "agent-models",
    },
    "qdrant-client-data-models": {
        "name": "Qdrant Client Data Models",
        "maturity": "L3",
        "provides": ["vector.schema", "vector.search_models"],
        "requires": [],
        "source_files": ["catalog/qdrant-client/models/vector_models.py"],
        "role": "vector-models",
    },
    "unleash-client-python-container-blueprint": {
        "name": "Unleash Client Python Container Blueprint",
        "maturity": "L3",
        "provides": ["feature.flags", "container.feature_toggle"],
        "requires": [],
        "source_files": [
            "catalog/unleash-client-python/Dockerfile",
            "catalog/unleash-client-python/flags.py",
        ],
        "role": "feature-flags",
    },
    "stripe-python-api-subsystem": {
        "name": "Stripe Python API Subsystem",
        "maturity": "L3",
        "provides": ["billing.api", "billing.webhooks"],
        "requires": [],
        "source_files": [
            "catalog/stripe-python/api/billing.py",
            "catalog/stripe-python/api/webhooks.py",
        ],
        "role": "billing-api",
    },
}


def _slug(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_]+", "_", value).strip("_").lower() or "node"


def _build_mermaid(nodes: list[ComponentNode], edges: list[DataFlowEdge]) -> str:
    lines = ["flowchart LR"]
    for node in nodes:
        safe_id = _slug(node.id)
        label = f"{node.name} [{node.source} | {node.maturity}]".replace('"', "'")
        lines.append(f'    {safe_id}["{label}"]')
    for edge in edges:
        src = _slug(edge.source)
        tgt = _slug(edge.target)
        edge_label = f"{edge.relation} ({edge.protocol})".replace('"', "'")
        if edge.crosses_trust_boundary:
            lines.append(f'    {src} -. "{edge_label} [boundary]" .-> {tgt}')
        else:
            lines.append(f'    {src} -- "{edge_label}" --> {tgt}')
    return "\n".join(lines)


def _detect_cycles(nodes: list[ComponentNode], edges: list[DataFlowEdge]) -> list[list[str]]:
    adjacency: dict[str, list[str]] = {n.id: [] for n in nodes}
    for edge in edges:
        if edge.source in adjacency and edge.target in adjacency:
            adjacency[edge.source].append(edge.target)

    visited: set[str] = set()
    in_stack: set[str] = set()
    stack: list[str] = []
    cycles: list[list[str]] = []
    seen_cycle_keys: set[tuple[str, ...]] = set()

    def _dfs(node_id: str) -> None:
        visited.add(node_id)
        in_stack.add(node_id)
        stack.append(node_id)
        for neighbor in adjacency.get(node_id, []):
            if neighbor not in visited:
                _dfs(neighbor)
            elif neighbor in in_stack:
                idx = stack.index(neighbor)
                cycle = stack[idx:] + [neighbor]
                key = tuple(cycle)
                if key not in seen_cycle_keys:
                    seen_cycle_keys.add(key)
                    cycles.append(cycle)
        stack.pop()
        in_stack.remove(node_id)

    for node in nodes:
        if node.id not in visited:
            _dfs(node.id)
    return cycles


def _build_dependency_view(
    nodes: list[ComponentNode],
    edges: list[DataFlowEdge],
) -> DependencyView:
    adjacency: dict[str, list[str]] = {n.id: [] for n in nodes}
    reverse_adjacency: dict[str, list[str]] = {n.id: [] for n in nodes}
    for edge in edges:
        if edge.source in adjacency and edge.target in adjacency:
            if edge.target not in adjacency[edge.source]:
                adjacency[edge.source].append(edge.target)
            if edge.source not in reverse_adjacency[edge.target]:
                reverse_adjacency[edge.target].append(edge.source)

    orphans = [
        n.id
        for n in nodes
        if not adjacency[n.id] and not reverse_adjacency[n.id]
    ]
    cycles = _detect_cycles(nodes, edges)

    lines = ["graph TD"]
    for node in nodes:
        lines.append(f'    {_slug(node.id)}["{node.name}"]')
    for src, targets in adjacency.items():
        for tgt in targets:
            lines.append(f"    {_slug(src)} --> {_slug(tgt)}")

    return DependencyView(
        adjacency=adjacency,
        reverse_adjacency=reverse_adjacency,
        cycles=cycles,
        orphan_components=orphans,
        mermaid="\n".join(lines),
    )


def _build_data_flow_view(
    nodes: list[ComponentNode],
    edges: list[DataFlowEdge],
) -> DataFlowView:
    node_zones = {n.id: n.trust_zone for n in nodes}
    normalized_edges: list[DataFlowEdge] = []
    crossings: list[DataFlowEdge] = []
    classifications: dict[str, int] = {}

    for edge in edges:
        src_zone = node_zones.get(edge.source, "internal")
        tgt_zone = node_zones.get(edge.target, "internal")
        crosses = edge.crosses_trust_boundary or (src_zone != tgt_zone)
        normalized = edge.model_copy(update={"crosses_trust_boundary": crosses})
        normalized_edges.append(normalized)
        if crosses:
            crossings.append(normalized)
        classifications[normalized.data_classification] = (
            classifications.get(normalized.data_classification, 0) + 1
        )

    lines = ["flowchart LR"]
    for edge in normalized_edges:
        label = f"{edge.protocol}:{edge.data_classification}"
        arrow = "-.->" if edge.crosses_trust_boundary else "-->"
        lines.append(f'    {_slug(edge.source)} {arrow}|"{label}"| {_slug(edge.target)}')

    return DataFlowView(
        edges=normalized_edges,
        trust_boundary_crossings=crossings,
        classifications=classifications,
        mermaid="\n".join(lines),
    )


def _classify_component_origin(node: ComponentNode) -> CodeOrigin:
    if node.source == "catalog_reuse" and node.capability_name:
        if node.capability_name in L3_VERIFIED_CAPABILITIES:
            return CodeOrigin.REUSED
        return CodeOrigin.ADAPTED
    if node.source == "adapted" or (node.capability_name and node.source != "catalog_reuse"):
        return CodeOrigin.ADAPTED
    return CodeOrigin.GENERATED


def _build_code_breakdown_and_links(
    project_id: str,
    nodes: list[ComponentNode],
) -> tuple[CodeOriginBreakdown, list[AssemblyFileLink]]:
    links: list[AssemblyFileLink] = []
    reused = 0
    adapted = 0
    generated = 0
    ws_slug = _slug(project_id)

    for node in nodes:
        origin = _classify_component_origin(node)
        cap_meta = L3_VERIFIED_CAPABILITIES.get(node.capability_name or "")
        comp_slug = _slug(node.id)

        if origin == CodeOrigin.REUSED:
            reused += 1
            source_files = list(cap_meta["source_files"]) if cap_meta else []
            generated_files = [f"workspaces/{ws_slug}/adapters/{comp_slug}_wire.py"]
        elif origin == CodeOrigin.ADAPTED:
            adapted += 1
            source_files = (
                list(cap_meta["source_files"])
                if cap_meta
                else [f"catalog/custom/{node.capability_name or comp_slug}.py"]
            )
            generated_files = [
                f"workspaces/{ws_slug}/adapted/{comp_slug}.py",
                f"workspaces/{ws_slug}/tests/test_{comp_slug}.py",
            ]
        else:
            generated += 1
            source_files = []
            generated_files = [
                f"workspaces/{ws_slug}/app/{comp_slug}.py",
                f"workspaces/{ws_slug}/tests/test_{comp_slug}.py",
            ]

        links.append(
            AssemblyFileLink(
                component_id=node.id,
                component_name=node.name,
                origin=origin,
                capability_id=node.capability_name,
                maturity=node.maturity,
                source_files=source_files,
                generated_files=generated_files,
            )
        )

    total = len(nodes)
    breakdown = CodeOriginBreakdown(
        total_components=total,
        reused_count=reused,
        adapted_count=adapted,
        generated_count=generated,
        reused_pct=round((reused / total) * 100.0, 1) if total else 0.0,
        adapted_pct=round((adapted / total) * 100.0, 1) if total else 0.0,
        generated_pct=round((generated / total) * 100.0, 1) if total else 0.0,
        items=links,
    )
    return breakdown, links


class ArchitectureSandboxService:
    """Manages Architecture Sandbox & Assembly Floor sessions."""

    def __init__(self) -> None:
        self._assembly_floor = AssemblyFloorService()
        for cap_id, meta in L3_VERIFIED_CAPABILITIES.items():
            self._assembly_floor.register_capability(
                CapabilitySpec(
                    capability_id=cap_id,
                    name=meta["name"],
                    maturity=CapabilityMaturity(meta["maturity"]),
                    provides=list(meta["provides"]),
                    requires=list(meta["requires"]),
                    verified=True,
                )
            )
        self._option_sets: dict[str, ArchitectureOptionSet] = {}
        self._sessions: dict[str, SandboxSession] = {}

    @property
    def assembly_floor(self) -> AssemblyFloorService:
        """Expose underlying AssemblyFloorService seeded with L3 capabilities."""
        return self._assembly_floor

    def list_l3_capabilities(self) -> dict[str, dict[str, Any]]:
        """Return the 8 L3-verified ENVIOR capabilities reused by P6-05."""
        return copy.deepcopy(L3_VERIFIED_CAPABILITIES)

    def create_session(
        self,
        *,
        project_id: str,
        project_name: str,
        requirements: list[str] | None = None,
        constraints: dict[str, Any] | None = None,
        integrations: list[dict[str, Any]] | None = None,
        contract: ProjectContract | None = None,
        option_set: ArchitectureOptionSet | None = None,
        min_maturity: str = "L3",
    ) -> SandboxSession:
        """Create an Architecture Sandbox session from structured architecture options."""
        if option_set is None:
            source: ProjectContract | dict[str, Any]
            if contract is not None:
                source = contract
            else:
                source = {
                    "project_id": project_id,
                    "project_name": project_name,
                    "requirements": requirements or [
                        "structured llm extraction api",
                        "vector search models",
                        "billing webhooks",
                    ],
                    "constraints": constraints or {},
                    "integrations": integrations or [],
                }
            option_set = generate_architecture_options(source, min_maturity=min_maturity)

        active_id = (
            option_set.recommended_option_id
            or (option_set.options[0].option_id if option_set.options else "")
        )
        if not active_id:
            raise ValueError("ArchitectureOptionSet contains no architecture alternatives.")

        session = self._materialize_session(
            sandbox_id=None,
            option_set=option_set,
            active_option_id=active_id,
            plan_revision=1,
            edit_history=[],
        )
        self._option_sets[session.sandbox_id] = option_set
        self._sessions[session.sandbox_id] = session
        return session

    def get_session(self, sandbox_id: str) -> SandboxSession | None:
        return self._sessions.get(sandbox_id)

    def list_sessions(self) -> list[SandboxSession]:
        return list(self._sessions.values())

    def select_alternative(self, sandbox_id: str, option_id: str) -> SandboxSession:
        """Switch the active architecture alternative and recompute all derived views."""
        session = self._sessions.get(sandbox_id)
        option_set = self._option_sets.get(sandbox_id)
        if session is None or option_set is None:
            raise KeyError(f"Sandbox session '{sandbox_id}' not found.")

        if not any(opt.option_id == option_id for opt in option_set.options):
            raise KeyError(
                f"Architecture alternative '{option_id}' not found in sandbox '{sandbox_id}'."
            )

        updated = self._materialize_session(
            sandbox_id=sandbox_id,
            option_set=option_set,
            active_option_id=option_id,
            plan_revision=session.plan_revision + 1,
            edit_history=[
                *session.edit_history,
                {
                    "revision": session.plan_revision + 1,
                    "action": "select_alternative",
                    "option_id": option_id,
                    "timestamp": datetime.now(UTC).isoformat(),
                },
            ],
        )
        self._sessions[sandbox_id] = updated
        return updated

    def apply_edit(self, sandbox_id: str, edit: DiagramEditRequest) -> ImpactPreview:
        """Validate, preview, or commit a structured component diagram edit."""
        session = self._sessions.get(sandbox_id)
        option_set = self._option_sets.get(sandbox_id)
        if session is None or option_set is None:
            raise KeyError(f"Sandbox session '{sandbox_id}' not found.")

        active_opt = self._get_active_option(option_set, session.active_option_id)
        nodes = [n.model_copy(deep=True) for n in active_opt.diagram.nodes]
        edges = [e.model_copy(deep=True) for e in active_opt.diagram.edges]

        errors, affected_components, affected_edges = self._simulate_edit(nodes, edges, edit)

        if errors:
            return ImpactPreview(
                valid=False,
                applied_to_plan=False,
                mode=edit.mode,
                plan_revision=session.plan_revision,
                explanation=f"Invalid change rejected: {'; '.join(errors)}",
                validation_errors=errors,
                affected_components=affected_components,
                affected_edges=affected_edges,
                added_warnings=[],
                resolved_warnings=[],
                reuse_pct_delta=0.0,
                resulting_diagram=None,
            )

        new_diagram = ComponentDataFlowDiagram(
            nodes=nodes,
            edges=edges,
            mermaid=_build_mermaid(nodes, edges),
        )
        new_warnings = self._evaluate_compatibility_warnings(sandbox_id, nodes, edges)
        new_breakdown, _ = _build_code_breakdown_and_links(session.project_id, nodes)

        old_warn_ids = {w.warning_id for w in session.compatibility_warnings}
        new_warn_ids = {w.warning_id for w in new_warnings}
        added_warnings = [w for w in new_warnings if w.warning_id not in old_warn_ids]
        resolved_warnings = [
            w for w in session.compatibility_warnings if w.warning_id not in new_warn_ids
        ]
        reuse_delta = round(new_breakdown.reused_pct - session.code_breakdown.reused_pct, 1)

        if edit.mode == EditMode.COMMIT_TO_PLAN:
            active_opt.diagram = new_diagram
            next_revision = session.plan_revision + 1
            updated_session = self._materialize_session(
                sandbox_id=sandbox_id,
                option_set=option_set,
                active_option_id=session.active_option_id,
                plan_revision=next_revision,
                edit_history=[
                    *session.edit_history,
                    {
                        "revision": next_revision,
                        "operation": edit.operation.value,
                        "mode": edit.mode.value,
                        "affected_components": affected_components,
                        "affected_edges": affected_edges,
                        "timestamp": datetime.now(UTC).isoformat(),
                    },
                ],
            )
            self._sessions[sandbox_id] = updated_session
            return ImpactPreview(
                valid=True,
                applied_to_plan=True,
                mode=edit.mode,
                plan_revision=next_revision,
                explanation=(
                    f"Committed '{edit.operation.value}' to project plan "
                    f"(revision {next_revision})."
                ),
                validation_errors=[],
                affected_components=affected_components,
                affected_edges=affected_edges,
                added_warnings=added_warnings,
                resolved_warnings=resolved_warnings,
                reuse_pct_delta=reuse_delta,
                resulting_diagram=new_diagram,
            )

        return ImpactPreview(
            valid=True,
            applied_to_plan=False,
            mode=edit.mode,
            plan_revision=session.plan_revision,
            explanation=(
                f"Preview-only simulation of '{edit.operation.value}'; "
                f"project plan remains at revision {session.plan_revision}."
            ),
            validation_errors=[],
            affected_components=affected_components,
            affected_edges=affected_edges,
            added_warnings=added_warnings,
            resolved_warnings=resolved_warnings,
            reuse_pct_delta=reuse_delta,
            resulting_diagram=new_diagram,
        )

    def _get_active_option(
        self,
        option_set: ArchitectureOptionSet,
        option_id: str,
    ) -> ArchitectureOption:
        for opt in option_set.options:
            if opt.option_id == option_id:
                return opt
        raise KeyError(f"Active option '{option_id}' not found.")

    def _evaluate_compatibility_warnings(
        self,
        sandbox_id: str,
        nodes: list[ComponentNode],
        edges: list[DataFlowEdge],
    ) -> list[CompatibilityWarning]:
        warnings: list[CompatibilityWarning] = []
        slots: list[AssemblySlot] = []

        for node in nodes:
            if node.capability_name:
                cap_meta = L3_VERIFIED_CAPABILITIES.get(node.capability_name)
                req_ifaces = list(cap_meta["provides"]) if cap_meta else []
                slots.append(
                    AssemblySlot(
                        slot_id=node.id,
                        role=node.node_type,
                        required_interfaces=req_ifaces,
                        assigned_capability_id=node.capability_name,
                    )
                )
            elif node.maturity in {"L0", "L1"}:
                warnings.append(
                    CompatibilityWarning(
                        warning_id=f"unverified:{node.id}",
                        severity="warning",
                        status=CompatibilityStatus.PARTIAL.value,
                        source_id=node.id,
                        target_id="assembly",
                        reason=(
                            f"Component '{node.name}' ({node.id}) is custom/unverified "
                            f"({node.maturity})."
                        ),
                        remediation="Swap to an L3-verified ENVIOR capability or run lab verification.",
                    )
                )

        if slots:
            comp = self._assembly_floor.compose(
                composition_id=f"{sandbox_id}-check",
                name="Sandbox Compatibility Check",
                slots=slots,
            )
            for issue in comp.compatibility_issues:
                severity = (
                    "error" if issue.status == CompatibilityStatus.INCOMPATIBLE else "warning"
                )
                warnings.append(
                    CompatibilityWarning(
                        warning_id=f"compat:{issue.source_id}:{issue.target_id}:{issue.status.value}",
                        severity=severity,
                        status=issue.status.value,
                        source_id=issue.source_id,
                        target_id=issue.target_id,
                        reason=issue.reason,
                        remediation=(
                            "Add the missing capability provider to the architecture diagram "
                            "or select an alternative L3 capability."
                        ),
                    )
                )
            for missing in comp.missing_pieces:
                warnings.append(
                    CompatibilityWarning(
                        warning_id=f"missing:{missing.slot_id}",
                        severity="error",
                        status=CompatibilityStatus.INCOMPATIBLE.value,
                        source_id=missing.slot_id,
                        target_id="catalog",
                        reason=missing.reason,
                        remediation="Assign a verified catalog capability that provides the required interfaces.",
                    )
                )

        node_zones = {n.id: n.trust_zone for n in nodes}
        for edge in edges:
            src_zone = node_zones.get(edge.source, "internal")
            tgt_zone = node_zones.get(edge.target, "internal")
            crosses = edge.crosses_trust_boundary or (src_zone != tgt_zone)
            if crosses and edge.protocol.lower() == "http":
                warnings.append(
                    CompatibilityWarning(
                        warning_id=f"insecure_boundary:{edge.source}:{edge.target}",
                        severity="error",
                        status=CompatibilityStatus.INCOMPATIBLE.value,
                        source_id=edge.source,
                        target_id=edge.target,
                        reason=(
                            f"Data flow '{edge.source} -> {edge.target}' crosses trust boundary "
                            f"({src_zone} -> {tgt_zone}) over plaintext HTTP."
                        ),
                        remediation="Use HTTPS/TLS or mTLS for edges crossing trust boundaries.",
                    )
                )

        return warnings

    def _simulate_edit(
        self,
        nodes: list[ComponentNode],
        edges: list[DataFlowEdge],
        edit: DiagramEditRequest,
    ) -> tuple[list[str], list[str], list[str]]:
        errors: list[str] = []
        affected_components: list[str] = []
        affected_edges: list[str] = []
        node_by_id = {n.id: n for n in nodes}

        if edit.operation == DiagramEditOperation.ADD_COMPONENT:
            comp_id = (edit.component_id or "").strip()
            name = (edit.name or "").strip()
            if not comp_id:
                errors.append("component_id is required to add a component.")
            elif comp_id in node_by_id:
                errors.append(f"Component '{comp_id}' already exists in the diagram.")
            if not name:
                errors.append("name is required to add a component.")
            if edit.capability_id and edit.capability_id not in L3_VERIFIED_CAPABILITIES:
                errors.append(
                    f"Capability '{edit.capability_id}' is not in the verified L3 catalog."
                )
            if not errors:
                cap_id = edit.capability_id
                source = edit.source or ("catalog_reuse" if cap_id else "custom")
                maturity = "L3" if cap_id in L3_VERIFIED_CAPABILITIES else "L0"
                nodes.append(
                    ComponentNode(
                        id=comp_id,
                        name=name,
                        node_type=edit.node_type or "module",
                        trust_zone=edit.trust_zone or "internal",
                        source=source,
                        capability_name=cap_id,
                        maturity=maturity,
                    )
                )
                affected_components.append(comp_id)

        elif edit.operation == DiagramEditOperation.REMOVE_COMPONENT:
            comp_id = (edit.component_id or "").strip()
            if not comp_id or comp_id not in node_by_id:
                errors.append(f"Component '{comp_id}' does not exist in the diagram.")
            else:
                dependent_edges = [
                    f"{e.source}->{e.target}"
                    for e in edges
                    if e.source == comp_id or e.target == comp_id
                ]
                if dependent_edges:
                    errors.append(
                        f"Cannot remove component '{comp_id}' while referenced by active edges: "
                        f"{', '.join(dependent_edges)}. Remove dependent edges first."
                    )
                else:
                    nodes[:] = [n for n in nodes if n.id != comp_id]
                    affected_components.append(comp_id)

        elif edit.operation == DiagramEditOperation.UPDATE_COMPONENT:
            comp_id = (edit.component_id or "").strip()
            target = node_by_id.get(comp_id)
            if target is None:
                errors.append(f"Component '{comp_id}' does not exist in the diagram.")
            else:
                if edit.name:
                    target.name = edit.name
                if edit.node_type:
                    target.node_type = edit.node_type
                if edit.trust_zone:
                    target.trust_zone = edit.trust_zone
                if edit.source:
                    target.source = edit.source
                affected_components.append(comp_id)

        elif edit.operation == DiagramEditOperation.SWAP_CAPABILITY:
            comp_id = (edit.component_id or "").strip()
            cap_id = (edit.capability_id or "").strip()
            target = node_by_id.get(comp_id)
            if target is None:
                errors.append(f"Component '{comp_id}' does not exist in the diagram.")
            if not cap_id or cap_id not in L3_VERIFIED_CAPABILITIES:
                errors.append(
                    f"Capability '{cap_id}' is not an L3-verified ENVIOR capability."
                )
            if not errors and target is not None:
                target.capability_name = cap_id
                target.source = "catalog_reuse"
                target.maturity = L3_VERIFIED_CAPABILITIES[cap_id]["maturity"]
                affected_components.append(comp_id)

        elif edit.operation == DiagramEditOperation.ADD_EDGE:
            src = (edit.source_id or "").strip()
            tgt = (edit.target_id or "").strip()
            if src not in node_by_id:
                errors.append(f"Edge source component '{src}' does not exist.")
            if tgt not in node_by_id:
                errors.append(f"Edge target component '{tgt}' does not exist.")
            if src and tgt and src == tgt:
                errors.append(f"Self-loop edge '{src} -> {tgt}' is not permitted.")
            if any(e.source == src and e.target == tgt for e in edges):
                errors.append(f"Edge '{src} -> {tgt}' already exists.")
            if not errors:
                src_zone = node_by_id[src].trust_zone
                tgt_zone = node_by_id[tgt].trust_zone
                crosses = (
                    edit.crosses_trust_boundary
                    if edit.crosses_trust_boundary is not None
                    else (src_zone != tgt_zone)
                )
                candidate = DataFlowEdge(
                    source=src,
                    target=tgt,
                    relation=edit.relation or "depends_on",
                    protocol=edit.protocol or "https",
                    crosses_trust_boundary=crosses,
                    data_classification=edit.data_classification or "internal",
                )
                edges.append(candidate)
                cycles = _detect_cycles(nodes, edges)
                if cycles:
                    edges.pop()
                    cycle_str = " -> ".join(cycles[0])
                    errors.append(
                        f"Adding edge '{src} -> {tgt}' introduces a dependency cycle: {cycle_str}."
                    )
                else:
                    affected_components.extend([src, tgt])
                    affected_edges.append(f"{src}->{tgt}")

        elif edit.operation == DiagramEditOperation.REMOVE_EDGE:
            src = (edit.source_id or "").strip()
            tgt = (edit.target_id or "").strip()
            match_idx = next(
                (i for i, e in enumerate(edges) if e.source == src and e.target == tgt),
                None,
            )
            if match_idx is None:
                errors.append(f"Edge '{src} -> {tgt}' does not exist in the diagram.")
            else:
                edges.pop(match_idx)
                affected_components.extend([src, tgt])
                affected_edges.append(f"{src}->{tgt}")

        return errors, affected_components, affected_edges

    def _materialize_session(
        self,
        *,
        sandbox_id: str | None,
        option_set: ArchitectureOptionSet,
        active_option_id: str,
        plan_revision: int,
        edit_history: list[dict[str, Any]],
    ) -> SandboxSession:
        active_opt = self._get_active_option(option_set, active_option_id)
        nodes = [n.model_copy(deep=True) for n in active_opt.diagram.nodes]
        edges = [e.model_copy(deep=True) for e in active_opt.diagram.edges]

        derived_diagram = ComponentDataFlowDiagram(
            nodes=nodes,
            edges=edges,
            mermaid=_build_mermaid(nodes, edges),
        )
        dep_view = _build_dependency_view(nodes, edges)
        flow_view = _build_data_flow_view(nodes, edges)
        resolved_sandbox_id = sandbox_id or f"sandbox-{option_set.option_set_id}"
        warnings = self._evaluate_compatibility_warnings(resolved_sandbox_id, nodes, edges)
        breakdown, file_links = _build_code_breakdown_and_links(option_set.project_id, nodes)

        alternatives = [
            ArchitectureAlternativeSummary(
                option_id=opt.option_id,
                name=opt.name,
                style=opt.style,
                summary=opt.summary,
                viable=opt.viable,
                score=opt.score,
                reuse_ratio=opt.trade_off_risk.reuse_ratio,
                component_count=len(opt.diagram.nodes),
                edge_count=len(opt.diagram.edges),
                recommended=(opt.option_id == option_set.recommended_option_id),
            )
            for opt in option_set.options
        ]

        return SandboxSession(
            sandbox_id=resolved_sandbox_id,
            project_id=option_set.project_id,
            project_name=option_set.project_name,
            option_set_id=option_set.option_set_id,
            active_option_id=active_option_id,
            plan_revision=plan_revision,
            alternatives=alternatives,
            diagram=derived_diagram,
            dependency_view=dep_view,
            data_flow_view=flow_view,
            compatibility_warnings=warnings,
            code_breakdown=breakdown,
            file_links=file_links,
            edit_history=edit_history,
        )


def render_architecture_sandbox_html(session: SandboxSession) -> str:
    """Render a Stitch-aligned HTML view for the Architecture Sandbox & Assembly Floor."""
    alt_cards = "".join(
        f"""
        <div class="alt-card {'active' if alt.option_id == session.active_option_id else ''}">
          <div class="alt-title">{html.escape(alt.name)}</div>
          <div class="alt-meta">{html.escape(alt.style.value)} · score {alt.score:.1f} · {alt.component_count} components</div>
        </div>"""
        for alt in session.alternatives
    )
    warning_rows = "".join(
        f"""
        <li class="warn-{html.escape(w.severity)}">
          <strong>{html.escape(w.severity.upper())}</strong> [{html.escape(w.source_id)} → {html.escape(w.target_id)}]:
          {html.escape(w.reason)}
        </li>"""
        for w in session.compatibility_warnings
    ) or '<li class="warn-ok">No compatibility warnings detected.</li>'

    link_rows = "".join(
        f"""
        <tr>
          <td><code>{html.escape(link.component_id)}</code></td>
          <td><span class="badge badge-{html.escape(link.origin.value)}">{html.escape(link.origin.value)}</span></td>
          <td><code>{html.escape(', '.join(link.source_files) or '—')}</code></td>
          <td><code>{html.escape(', '.join(link.generated_files) or '—')}</code></td>
        </tr>"""
        for link in session.file_links
    )

    return f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="utf-8" />
  <title>ENVIOR — Architecture Sandbox &amp; Assembly Floor ({html.escape(session.project_name)})</title>
  <style>
    :root {{
      --bg-canvas: #0b0c0e;
      --bg-surface: #14161a;
      --bg-elevated: #22262e;
      --border-subtle: #262a32;
      --text-primary: #f1f3f5;
      --text-secondary: #a1a8b3;
      --accent: #315c4b;
      --emerald: #10b981;
      --amber: #d97706;
      --rose: #f43f5e;
      --sky: #06b6d4;
    }}
    body {{
      margin: 0;
      padding: 24px;
      background: var(--bg-canvas);
      color: var(--text-primary);
      font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    }}
    code, pre {{
      font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 12px;
    }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
      gap: 16px;
      margin-top: 16px;
    }}
    .card {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: 12px;
      padding: 18px;
    }}
    .alt-card {{
      background: var(--bg-elevated);
      border: 1px solid var(--border-subtle);
      border-radius: 8px;
      padding: 12px;
      margin-bottom: 8px;
    }}
    .alt-card.active {{
      border-color: var(--accent);
    }}
    .badge {{
      padding: 2px 8px;
      border-radius: 6px;
      font-size: 11px;
      font-weight: 600;
      text-transform: uppercase;
    }}
    .badge-reused {{ background: rgba(16, 185, 129, 0.18); color: var(--emerald); }}
    .badge-adapted {{ background: rgba(217, 119, 6, 0.18); color: var(--amber); }}
    .badge-generated {{ background: rgba(6, 182, 212, 0.18); color: var(--sky); }}
    .warn-error {{ color: var(--rose); }}
    .warn-warning {{ color: var(--amber); }}
    .warn-ok {{ color: var(--emerald); }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 8px; }}
    th, td {{ text-align: left; padding: 8px; border-bottom: 1px solid var(--border-subtle); }}
  </style>
</head>
<body>
  <header>
    <h1>Architecture Sandbox &amp; Assembly Floor</h1>
    <p>Project: <strong>{html.escape(session.project_name)}</strong> · Plan Revision: <code>r{session.plan_revision}</code> · Active Alternative: <code>{html.escape(session.active_option_id)}</code></p>
  </header>
  <section class="grid">
    <article class="card">
      <h2>Architecture Alternatives</h2>
      {alt_cards}
    </article>
    <article class="card">
      <h2>Reuse / Adapted / Generated Breakdown</h2>
      <p>Reused: <strong>{session.code_breakdown.reused_pct}%</strong> · Adapted: <strong>{session.code_breakdown.adapted_pct}%</strong> · Generated: <strong>{session.code_breakdown.generated_pct}%</strong></p>
      <h3>Compatibility Warnings</h3>
      <ul>{warning_rows}</ul>
    </article>
  </section>
  <section class="card" style="margin-top: 16px;">
    <h2>Structured Component &amp; Data-Flow Diagram (Mermaid)</h2>
    <pre>{html.escape(session.diagram.mermaid)}</pre>
  </section>
  <section class="card" style="margin-top: 16px;">
    <h2>Assembly Floor File Links</h2>
    <table>
      <thead><tr><th>Component</th><th>Origin</th><th>Source Files</th><th>Generated Files</th></tr></thead>
      <tbody>{link_rows}</tbody>
    </table>
  </section>
</body>
</html>"""
