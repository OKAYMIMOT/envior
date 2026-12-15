"""P10-01 — Engineering digital twin graph engine.

Maintains a live, continuously updated graph model of a project's architecture,
dependencies, data flows, permissions, deployment topology, tests, SLOs,
resource/cost profiles, failure modes, and operational telemetry.

Reuses `workers.foundry.architecture_graph.build_architecture_graph` for
architecture-to-twin synchronization and `packages.common_models.digital_twin`
for typed Pydantic v2 contracts and provenance-backed evidence links.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime

from packages.common_models.digital_twin import (
    BottleneckAnalysisResult,
    BottleneckCandidate,
    ChangeImpactResult,
    CreateTwinRequest,
    EvidenceKind,
    FailureMode,
    FreshnessStatus,
    MigrationPlanResult,
    MigrationStage,
    RecordRuntimeObservationRequest,
    ResourceCostProfile,
    RiskLevel,
    SLOProfile,
    StaleFactItem,
    StaleFactReport,
    SyncArchitectureRequest,
    TwinEdge,
    TwinEdgeKind,
    TwinEvidenceLink,
    TwinNode,
    TwinNodeKind,
    TwinSnapshot,
    UpsertEdgeRequest,
    UpsertNodeRequest,
)
from packages.common_models.knowledge_graph import ValidityInterval
from workers.foundry.architecture_graph import build_architecture_graph


def _utcnow() -> datetime:
    return datetime.now(UTC)


class DigitalTwinError(Exception):
    """Base error for engineering digital twin operations."""


class TwinNotFoundError(DigitalTwinError):
    """Raised when a project digital twin or node cannot be found."""


class TwinConflictError(DigitalTwinError):
    """Raised when creating a duplicate twin or conflicting entity."""


class TwinValidationError(DigitalTwinError):
    """Raised when graph invariants (e.g. missing edge endpoints) fail."""


_ARCH_NODE_TYPE_MAP: dict[str, TwinNodeKind] = {
    "service": TwinNodeKind.SERVICE,
    "module": TwinNodeKind.MODULE,
    "interface": TwinNodeKind.INTERFACE,
    "data_store": TwinNodeKind.DATA_STORE,
    "component": TwinNodeKind.COMPONENT,
}

_ARCH_RELATION_MAP: dict[str, TwinEdgeKind] = {
    "depends_on": TwinEdgeKind.DEPENDS_ON,
    "data_flow": TwinEdgeKind.DATA_FLOW,
    "exposes": TwinEdgeKind.EXPOSES,
    "requires_permission": TwinEdgeKind.REQUIRES_PERMISSION,
    "deployed_to": TwinEdgeKind.DEPLOYED_TO,
    "verified_by": TwinEdgeKind.VERIFIED_BY,
    "failover_to": TwinEdgeKind.FAILOVER_TO,
}

_OPERATIONAL_NODE_KINDS: frozenset[TwinNodeKind] = frozenset(
    {
        TwinNodeKind.COMPONENT,
        TwinNodeKind.SERVICE,
        TwinNodeKind.MODULE,
        TwinNodeKind.INTERFACE,
        TwinNodeKind.DATA_STORE,
    }
)


@dataclass
class _TwinState:
    project_id: str
    project_name: str
    version: int = 1
    created_at: datetime = field(default_factory=_utcnow)
    updated_at: datetime = field(default_factory=_utcnow)
    nodes: dict[str, TwinNode] = field(default_factory=dict)
    edges: dict[str, TwinEdge] = field(default_factory=dict)


def _normalize_evidence(links: list[TwinEvidenceLink]) -> list[TwinEvidenceLink]:
    normalized: list[TwinEvidenceLink] = []
    seen: set[str] = set()
    for link in links:
        if link.evidence_id in seen:
            continue
        seen.add(link.evidence_id)
        ev_hash = link.ensure_hash()
        prov = link.to_provenance()
        normalized.append(link.model_copy(update={"evidence_hash": ev_hash, "provenance": prov}))
    return normalized


def _merge_evidence(
    existing: list[TwinEvidenceLink], incoming: list[TwinEvidenceLink]
) -> list[TwinEvidenceLink]:
    by_id: dict[str, TwinEvidenceLink] = {e.evidence_id: e for e in existing}
    for item in _normalize_evidence(incoming):
        by_id[item.evidence_id] = item
    return list(by_id.values())


def _evaluate_freshness(
    *,
    fact_type: str,
    fact_id: str,
    kind: str,
    evidence_links: list[TwinEvidenceLink],
    last_verified_at: datetime | None,
    ttl_seconds: int,
    validity: ValidityInterval,
    as_of: datetime,
) -> tuple[FreshnessStatus, StaleFactItem | None]:
    if validity.valid_until is not None and as_of > validity.valid_until:
        return (
            FreshnessStatus.EXPIRED,
            StaleFactItem(
                fact_type=fact_type,
                fact_id=fact_id,
                kind=kind,
                status=FreshnessStatus.EXPIRED,
                reason="Validity interval has expired",
                last_verified_at=last_verified_at,
                age_seconds=(
                    max(0.0, (as_of - last_verified_at).total_seconds())
                    if last_verified_at is not None
                    else None
                ),
                ttl_seconds=ttl_seconds,
            ),
        )

    if not evidence_links and last_verified_at is None:
        return (
            FreshnessStatus.UNVERIFIED,
            StaleFactItem(
                fact_type=fact_type,
                fact_id=fact_id,
                kind=kind,
                status=FreshnessStatus.UNVERIFIED,
                reason="No linked source or runtime evidence",
                last_verified_at=None,
                age_seconds=None,
                ttl_seconds=ttl_seconds,
            ),
        )

    verified_ts = last_verified_at
    if verified_ts is None and evidence_links:
        verified_ts = max(link.observed_at for link in evidence_links)

    if verified_ts is not None:
        age = max(0.0, (as_of - verified_ts).total_seconds())
        if age > ttl_seconds:
            return (
                FreshnessStatus.STALE,
                StaleFactItem(
                    fact_type=fact_type,
                    fact_id=fact_id,
                    kind=kind,
                    status=FreshnessStatus.STALE,
                    reason=f"Fact age ({int(age)}s) exceeds TTL ({ttl_seconds}s)",
                    last_verified_at=verified_ts,
                    age_seconds=round(age, 2),
                    ttl_seconds=ttl_seconds,
                ),
            )

    return FreshnessStatus.FRESH, None


class EngineeringDigitalTwinEngine:
    """In-memory live engineering digital twin graph manager and query engine."""

    def __init__(self) -> None:
        self._twins: dict[str, _TwinState] = {}

    def _require_twin(self, project_id: str) -> _TwinState:
        state = self._twins.get(project_id)
        if state is None:
            raise TwinNotFoundError(f"Digital twin for project '{project_id}' not found")
        return state

    def create_twin(self, request: CreateTwinRequest) -> TwinSnapshot:
        """Create a new engineering digital twin for a project."""
        if request.project_id in self._twins:
            raise TwinConflictError(
                f"Digital twin for project '{request.project_id}' already exists"
            )
        state = _TwinState(project_id=request.project_id, project_name=request.project_name)
        self._twins[request.project_id] = state
        return self._to_snapshot(state)

    def get_twin(self, project_id: str, as_of: datetime | None = None) -> TwinSnapshot:
        """Return the current snapshot of a project's digital twin."""
        state = self._require_twin(project_id)
        return self._to_snapshot(state, as_of=as_of)

    def list_twins(self) -> list[TwinSnapshot]:
        """List snapshots for all registered project digital twins."""
        return [self._to_snapshot(state) for state in self._twins.values()]

    def upsert_node(self, project_id: str, request: UpsertNodeRequest) -> TwinNode:
        """Insert or continuously update a node in the project's digital twin."""
        state = self._require_twin(project_id)
        existing = state.nodes.get(request.node_id)
        incoming_evidence = _normalize_evidence(request.evidence_links)
        merged_evidence = (
            _merge_evidence(existing.evidence_links, incoming_evidence)
            if existing is not None
            else incoming_evidence
        )

        last_verified = request.last_verified_at
        if last_verified is None and incoming_evidence:
            last_verified = max(e.observed_at for e in incoming_evidence)
        elif last_verified is None and existing is not None:
            last_verified = existing.last_verified_at

        node = TwinNode(
            node_id=request.node_id,
            name=request.name,
            kind=request.kind,
            trust_zone=request.trust_zone,
            owner=request.owner,
            version=request.version,
            tags=list(dict.fromkeys(request.tags)),
            permissions=list(dict.fromkeys(request.permissions)),
            slo=request.slo if request.slo is not None else (existing.slo if existing else None),
            resource_cost=(
                request.resource_cost
                if request.resource_cost is not None
                else (existing.resource_cost if existing else None)
            ),
            failure_modes=(
                request.failure_modes
                if request.failure_modes
                else (existing.failure_modes if existing else [])
            ),
            evidence_links=merged_evidence,
            last_verified_at=last_verified,
            ttl_seconds=request.ttl_seconds,
            validity=(
                request.validity
                if request.validity is not None
                else (
                    existing.validity
                    if existing
                    else ValidityInterval(valid_from=last_verified or _utcnow())
                )
            ),
            metadata={**(existing.metadata if existing else {}), **request.metadata},
        )
        state.nodes[node.node_id] = node
        state.version += 1
        state.updated_at = _utcnow()
        return node

    def upsert_edge(self, project_id: str, request: UpsertEdgeRequest) -> TwinEdge:
        """Insert or continuously update a directed edge in the digital twin."""
        state = self._require_twin(project_id)
        if request.source_id not in state.nodes:
            raise TwinValidationError(
                f"Source node '{request.source_id}' does not exist in twin '{project_id}'"
            )
        if request.target_id not in state.nodes:
            raise TwinValidationError(
                f"Target node '{request.target_id}' does not exist in twin '{project_id}'"
            )

        edge_id = request.edge_id or f"{request.source_id}--{request.kind.value}-->{request.target_id}"
        existing = state.edges.get(edge_id)
        incoming_evidence = _normalize_evidence(request.evidence_links)
        merged_evidence = (
            _merge_evidence(existing.evidence_links, incoming_evidence)
            if existing is not None
            else incoming_evidence
        )

        last_verified = request.last_verified_at
        if last_verified is None and incoming_evidence:
            last_verified = max(e.observed_at for e in incoming_evidence)
        elif last_verified is None and existing is not None:
            last_verified = existing.last_verified_at

        src_zone = state.nodes[request.source_id].trust_zone
        tgt_zone = state.nodes[request.target_id].trust_zone

        edge = TwinEdge(
            edge_id=edge_id,
            source_id=request.source_id,
            target_id=request.target_id,
            kind=request.kind,
            protocol=request.protocol or (existing.protocol if existing else ""),
            data_classification=(
                request.data_classification
                or (existing.data_classification if existing else "")
            ),
            crosses_trust_boundary=src_zone != tgt_zone,
            weight=request.weight,
            evidence_links=merged_evidence,
            last_verified_at=last_verified,
            ttl_seconds=request.ttl_seconds,
            validity=(
                request.validity
                if request.validity is not None
                else (
                    existing.validity
                    if existing
                    else ValidityInterval(valid_from=last_verified or _utcnow())
                )
            ),
            metadata={**(existing.metadata if existing else {}), **request.metadata},
        )
        state.edges[edge.edge_id] = edge
        state.version += 1
        state.updated_at = _utcnow()
        return edge

    def sync_from_architecture(
        self, project_id: str, request: SyncArchitectureRequest
    ) -> TwinSnapshot:
        """Hydrate/synchronize the twin from an architecture spec via `build_architecture_graph`."""
        state = self._require_twin(project_id)
        arch_graph = build_architecture_graph(
            proposed_architecture=request.proposed_architecture,
            implementation_evidence=request.implementation_evidence,
        )
        now = _utcnow()

        for raw_node in arch_graph.get("nodes", []):
            node_id = str(raw_node["id"])
            node_kind = _ARCH_NODE_TYPE_MAP.get(
                str(raw_node.get("type", "component")).lower(), TwinNodeKind.COMPONENT
            )
            ev_info = raw_node.get("evidence", {})
            links: list[TwinEvidenceLink] = [
                TwinEvidenceLink(
                    evidence_id=f"arch-spec:{node_id}",
                    evidence_kind=EvidenceKind.ARCHITECTURE_SPEC,
                    source_uri=request.source_uri,
                    commit_sha=request.commit_sha,
                    observed_at=now,
                    summary=f"Synchronized from architecture graph ({node_kind.value})",
                )
            ]
            if ev_info.get("implemented"):
                links.append(
                    TwinEvidenceLink(
                        evidence_id=f"impl:{node_id}",
                        evidence_kind=EvidenceKind.SOURCE_CODE,
                        source_uri=request.source_uri,
                        commit_sha=request.commit_sha,
                        observed_at=now,
                        summary="Verified implemented component evidence",
                    )
                )

            self.upsert_node(
                project_id,
                UpsertNodeRequest(
                    node_id=node_id,
                    name=node_id,
                    kind=node_kind,
                    trust_zone=str(raw_node.get("trust_zone", "internal")),
                    owner=request.owner,
                    evidence_links=links,
                    last_verified_at=now,
                    metadata=dict(raw_node.get("metadata", {})),
                ),
            )

            # If implementation evidence reports tests for this node, materialize a TEST_SUITE node.
            if ev_info.get("tested"):
                test_node_id = f"test:{node_id}"
                test_link = TwinEvidenceLink(
                    evidence_id=f"test-exec:{node_id}",
                    evidence_kind=EvidenceKind.TEST_EXECUTION,
                    source_uri=request.source_uri,
                    commit_sha=request.commit_sha,
                    observed_at=now,
                    summary=f"Automated test suite verifying {node_id}",
                )
                self.upsert_node(
                    project_id,
                    UpsertNodeRequest(
                        node_id=test_node_id,
                        name=f"Tests for {node_id}",
                        kind=TwinNodeKind.TEST_SUITE,
                        trust_zone="ci",
                        owner=request.owner,
                        evidence_links=[test_link],
                        last_verified_at=now,
                    ),
                )
                self.upsert_edge(
                    project_id,
                    UpsertEdgeRequest(
                        source_id=node_id,
                        target_id=test_node_id,
                        kind=TwinEdgeKind.VERIFIED_BY,
                        evidence_links=[test_link],
                        last_verified_at=now,
                    ),
                )

        for raw_edge in arch_graph.get("edges", []):
            src = str(raw_edge["source"])
            tgt = str(raw_edge["target"])
            edge_kind = _ARCH_RELATION_MAP.get(
                str(raw_edge.get("relation", "depends_on")).lower(),
                TwinEdgeKind.DEPENDS_ON,
            )
            edge_link = TwinEvidenceLink(
                evidence_id=f"arch-edge:{src}:{edge_kind.value}:{tgt}",
                evidence_kind=EvidenceKind.ARCHITECTURE_SPEC,
                source_uri=request.source_uri,
                commit_sha=request.commit_sha,
                observed_at=now,
                summary=f"Architecture edge {src} -> {tgt} ({edge_kind.value})",
            )
            self.upsert_edge(
                project_id,
                UpsertEdgeRequest(
                    source_id=src,
                    target_id=tgt,
                    kind=edge_kind,
                    evidence_links=[edge_link],
                    last_verified_at=now,
                ),
            )

        return self._to_snapshot(state)

    def record_runtime_observation(
        self, project_id: str, request: RecordRuntimeObservationRequest
    ) -> TwinNode:
        """Record live operational telemetry for a node and refresh its runtime evidence."""
        state = self._require_twin(project_id)
        node = state.nodes.get(request.node_id)
        if node is None:
            raise TwinNotFoundError(
                f"Node '{request.node_id}' not found in twin '{project_id}'"
            )

        observed_at = request.observed_at or _utcnow()
        slo = node.slo.model_copy() if node.slo is not None else SLOProfile()
        if request.observed_p95_latency_ms is not None:
            slo.observed_p95_latency_ms = request.observed_p95_latency_ms
        if request.observed_error_rate_pct is not None:
            slo.observed_error_rate_pct = request.observed_error_rate_pct
        if request.saturation_pct is not None:
            slo.saturation_pct = request.saturation_pct

        rc = (
            node.resource_cost.model_copy()
            if node.resource_cost is not None
            else ResourceCostProfile()
        )
        if request.requests_per_second is not None:
            rc.requests_per_second = request.requests_per_second
        if request.monthly_cost_usd is not None:
            rc.monthly_cost_usd = request.monthly_cost_usd

        runtime_link = TwinEvidenceLink(
            evidence_id=f"runtime:{node.node_id}:{int(observed_at.timestamp())}",
            evidence_kind=EvidenceKind.RUNTIME_TELEMETRY,
            source_uri=request.source_uri,
            runtime_collector=request.runtime_collector,
            observed_at=observed_at,
            summary=(
                f"p95={slo.observed_p95_latency_ms}ms, "
                f"err={slo.observed_error_rate_pct}%, "
                f"sat={slo.saturation_pct}%"
            ),
        )

        updated = node.model_copy(
            update={
                "slo": slo,
                "resource_cost": rc,
                "evidence_links": _merge_evidence(node.evidence_links, [runtime_link]),
                "last_verified_at": observed_at,
            }
        )
        state.nodes[node.node_id] = updated
        state.version += 1
        state.updated_at = _utcnow()
        return updated

    def get_stale_relationships(
        self, project_id: str, as_of: datetime | None = None
    ) -> StaleFactReport:
        """Inspect all nodes and edges and report stale, expired, or unverified facts."""
        state = self._require_twin(project_id)
        now = as_of or _utcnow()

        stale_nodes: list[StaleFactItem] = []
        for node in state.nodes.values():
            _, item = _evaluate_freshness(
                fact_type="node",
                fact_id=node.node_id,
                kind=node.kind.value,
                evidence_links=node.evidence_links,
                last_verified_at=node.last_verified_at,
                ttl_seconds=node.ttl_seconds,
                validity=node.validity,
                as_of=now,
            )
            if item is not None:
                stale_nodes.append(item)

        stale_edges: list[StaleFactItem] = []
        for edge in state.edges.values():
            _, item = _evaluate_freshness(
                fact_type="edge",
                fact_id=edge.edge_id,
                kind=edge.kind.value,
                evidence_links=edge.evidence_links,
                last_verified_at=edge.last_verified_at,
                ttl_seconds=edge.ttl_seconds,
                validity=edge.validity,
                as_of=now,
            )
            if item is not None:
                stale_edges.append(item)

        total = len(state.nodes) + len(state.edges)
        stale_count = len(stale_nodes) + len(stale_edges)
        freshness_ratio = 1.0 if total == 0 else round(max(0.0, (total - stale_count) / total), 4)

        return StaleFactReport(
            project_id=project_id,
            evaluated_at=now,
            total_nodes=len(state.nodes),
            total_edges=len(state.edges),
            stale_nodes=stale_nodes,
            stale_edges=stale_edges,
            freshness_ratio=freshness_ratio,
        )

    def analyze_change_impact(
        self,
        project_id: str,
        target_node_id: str,
        max_depth: int = 6,
        as_of: datetime | None = None,
    ) -> ChangeImpactResult:
        """Answer 'What breaks if I change this dependency or feature?'."""
        state = self._require_twin(project_id)
        if target_node_id not in state.nodes:
            raise TwinNotFoundError(
                f"Node '{target_node_id}' not found in twin '{project_id}'"
            )
        now = as_of or _utcnow()

        # Build impact adjacency:
        # - If A DEPENDS_ON B, changing B impacts A.
        # - If A EXPOSES B (interface), changing B impacts A.
        # - If A FAILOVER_TO B, changing B impacts A.
        # - If A DATA_FLOW B, changing A impacts downstream consumer B.
        impact_adj: dict[str, list[tuple[str, TwinEdge]]] = {}
        for edge in state.edges.values():
            if edge.kind in {
                TwinEdgeKind.DEPENDS_ON,
                TwinEdgeKind.EXPOSES,
                TwinEdgeKind.FAILOVER_TO,
            }:
                impact_adj.setdefault(edge.target_id, []).append((edge.source_id, edge))
            elif edge.kind == TwinEdgeKind.DATA_FLOW:
                impact_adj.setdefault(edge.source_id, []).append((edge.target_id, edge))

        visited: dict[str, list[str]] = {target_node_id: [target_node_id]}
        traversed_edges: dict[str, TwinEdge] = {}
        queue: deque[tuple[str, int]] = deque([(target_node_id, 0)])

        while queue:
            current_id, depth = queue.popleft()
            if depth >= max_depth:
                continue
            for neighbor_id, edge in impact_adj.get(current_id, []):
                traversed_edges[edge.edge_id] = edge
                if neighbor_id not in visited:
                    visited[neighbor_id] = [*visited[current_id], neighbor_id]
                    queue.append((neighbor_id, depth + 1))

        in_scope_node_ids = set(visited.keys())
        affected_components: list[str] = []
        impact_paths: list[list[str]] = []
        for node_id, path in visited.items():
            if node_id == target_node_id:
                continue
            node = state.nodes[node_id]
            if node.kind not in {
                TwinNodeKind.TEST_SUITE,
                TwinNodeKind.PERMISSION,
                TwinNodeKind.DEPLOYMENT_TARGET,
            }:
                affected_components.append(node_id)
                impact_paths.append(path)

        affected_tests: set[str] = set()
        affected_permissions: set[str] = set()
        affected_deployments: set[str] = set()
        affected_data_flows: set[str] = set()
        in_scope_edges: dict[str, TwinEdge] = dict(traversed_edges)

        for nid in in_scope_node_ids:
            node = state.nodes[nid]
            affected_permissions.update(node.permissions)

        for edge in state.edges.values():
            src_in = edge.source_id in in_scope_node_ids
            tgt_in = edge.target_id in in_scope_node_ids
            if not (src_in or tgt_in):
                continue

            if edge.kind == TwinEdgeKind.VERIFIED_BY:
                in_scope_edges[edge.edge_id] = edge
                if state.nodes[edge.target_id].kind == TwinNodeKind.TEST_SUITE:
                    affected_tests.add(edge.target_id)
                elif state.nodes[edge.source_id].kind == TwinNodeKind.TEST_SUITE:
                    affected_tests.add(edge.source_id)
            elif edge.kind == TwinEdgeKind.REQUIRES_PERMISSION and src_in:
                in_scope_edges[edge.edge_id] = edge
                affected_permissions.add(edge.target_id)
            elif edge.kind == TwinEdgeKind.DEPLOYED_TO and src_in:
                in_scope_edges[edge.edge_id] = edge
                affected_deployments.add(edge.target_id)
            elif edge.kind == TwinEdgeKind.DATA_FLOW:
                in_scope_edges[edge.edge_id] = edge
                affected_data_flows.add(edge.edge_id)

        known_failure_modes: list[FailureMode] = []
        seen_modes: set[str] = set()
        for nid in sorted(in_scope_node_ids):
            for mode in state.nodes[nid].failure_modes:
                if mode.mode_id not in seen_modes:
                    seen_modes.add(mode.mode_id)
                    known_failure_modes.append(mode)

        # Evaluate staleness and evidence coverage for all facts in impact scope.
        stale_in_scope: list[StaleFactItem] = []
        evidenced_facts = 0
        total_facts = len(in_scope_node_ids) + len(in_scope_edges)

        for nid in sorted(in_scope_node_ids):
            node = state.nodes[nid]
            if node.evidence_links:
                evidenced_facts += 1
            _, stale_item = _evaluate_freshness(
                fact_type="node",
                fact_id=node.node_id,
                kind=node.kind.value,
                evidence_links=node.evidence_links,
                last_verified_at=node.last_verified_at,
                ttl_seconds=node.ttl_seconds,
                validity=node.validity,
                as_of=now,
            )
            if stale_item is not None:
                stale_in_scope.append(stale_item)

        for eid in sorted(in_scope_edges):
            edge = in_scope_edges[eid]
            if edge.evidence_links:
                evidenced_facts += 1
            _, stale_item = _evaluate_freshness(
                fact_type="edge",
                fact_id=edge.edge_id,
                kind=edge.kind.value,
                evidence_links=edge.evidence_links,
                last_verified_at=edge.last_verified_at,
                ttl_seconds=edge.ttl_seconds,
                validity=edge.validity,
                as_of=now,
            )
            if stale_item is not None:
                stale_in_scope.append(stale_item)

        evidence_backed_ratio = (
            1.0 if total_facts == 0 else round(evidenced_facts / total_facts, 4)
        )

        # Compute deterministic risk score (0-100).
        boundary_crossings = sum(
            1 for e in in_scope_edges.values() if e.crosses_trust_boundary
        )
        high_sev_modes = sum(
            1
            for m in known_failure_modes
            if m.severity in {RiskLevel.HIGH, RiskLevel.CRITICAL}
        )
        untested_penalty = 15.0 if not affected_tests else 0.0
        raw_score = (
            len(affected_components) * 12.0
            + boundary_crossings * 10.0
            + len(stale_in_scope) * 8.0
            + high_sev_modes * 12.0
            + untested_penalty
        )
        risk_score = round(min(100.0, raw_score), 2)
        if risk_score >= 75.0:
            risk_level = RiskLevel.CRITICAL
        elif risk_score >= 50.0:
            risk_level = RiskLevel.HIGH
        elif risk_score >= 25.0:
            risk_level = RiskLevel.MEDIUM
        else:
            risk_level = RiskLevel.LOW

        return ChangeImpactResult(
            project_id=project_id,
            target_node_id=target_node_id,
            evaluated_at=now,
            affected_components=sorted(affected_components),
            affected_tests=sorted(affected_tests),
            affected_permissions=sorted(affected_permissions),
            affected_deployments=sorted(affected_deployments),
            affected_data_flows=sorted(affected_data_flows),
            known_failure_modes=known_failure_modes,
            impact_paths=impact_paths,
            stale_relationships_in_scope=stale_in_scope,
            evidence_backed_ratio=evidence_backed_ratio,
            risk_score=risk_score,
            risk_level=risk_level,
        )

    def identify_bottlenecks(
        self, project_id: str, top_n: int = 5
    ) -> BottleneckAnalysisResult:
        """Answer 'Which service is the bottleneck?'."""
        state = self._require_twin(project_id)
        inbound_counts: dict[str, int] = {nid: 0 for nid in state.nodes}
        for edge in state.edges.values():
            if edge.kind in {TwinEdgeKind.DEPENDS_ON, TwinEdgeKind.DATA_FLOW}:
                inbound_counts[edge.target_id] = inbound_counts.get(edge.target_id, 0) + 1

        candidates: list[BottleneckCandidate] = []
        for node in state.nodes.values():
            if node.kind not in _OPERATIONAL_NODE_KINDS:
                continue

            saturation = node.slo.saturation_pct if node.slo else 0.0
            latency_ratio = (
                (node.slo.observed_p95_latency_ms / node.slo.p95_latency_ms)
                if (node.slo and node.slo.p95_latency_ms > 0)
                else 0.0
            )
            rps_util = (
                (node.resource_cost.requests_per_second / node.resource_cost.max_rps_capacity)
                * 100.0
                if (node.resource_cost and node.resource_cost.max_rps_capacity > 0)
                else 0.0
            )
            monthly_cost = node.resource_cost.monthly_cost_usd if node.resource_cost else 0.0
            fan_in = inbound_counts.get(node.node_id, 0)

            latency_component = min(100.0, latency_ratio * 50.0)
            rps_component = min(100.0, rps_util)
            fan_in_component = min(100.0, fan_in * 20.0)
            score = round(
                min(
                    100.0,
                    saturation * 0.35
                    + latency_component * 0.30
                    + rps_component * 0.20
                    + fan_in_component * 0.15,
                ),
                2,
            )

            reasons: list[str] = []
            if saturation >= 75.0:
                reasons.append(f"High resource saturation ({saturation:.1f}%)")
            if latency_ratio >= 1.0:
                reasons.append(f"Exceeds p95 latency SLO ({latency_ratio:.2f}x target)")
            if rps_util >= 75.0:
                reasons.append(f"Approaching RPS capacity ({rps_util:.1f}%)")
            if fan_in >= 2:
                reasons.append(f"High inbound dependency fan-in ({fan_in} callers)")
            if not reasons:
                reasons.append("Nominal operational load")

            candidates.append(
                BottleneckCandidate(
                    node_id=node.node_id,
                    name=node.name,
                    kind=node.kind,
                    bottleneck_score=score,
                    saturation_pct=round(saturation, 2),
                    latency_ratio=round(latency_ratio, 3),
                    rps_utilization_pct=round(rps_util, 2),
                    inbound_dependents=fan_in,
                    monthly_cost_usd=round(monthly_cost, 2),
                    reasons=reasons,
                )
            )

        candidates.sort(key=lambda c: (-c.bottleneck_score, c.node_id))
        return BottleneckAnalysisResult(
            project_id=project_id,
            bottlenecks=candidates[: max(1, top_n)],
        )

    def plan_safest_migration(
        self,
        project_id: str,
        target_node_ids: list[str],
        as_of: datetime | None = None,
    ) -> MigrationPlanResult:
        """Answer 'What is the safest migration path?' using dependency-ordered stages."""
        state = self._require_twin(project_id)
        now = as_of or _utcnow()

        unique_targets = list(dict.fromkeys(target_node_ids))
        for nid in unique_targets:
            if nid not in state.nodes:
                raise TwinNotFoundError(
                    f"Node '{nid}' not found in twin '{project_id}'"
                )

        target_set = set(unique_targets)
        # For safe migration: if A DEPENDS_ON B (both in target_set), migrate foundational
        # dependency B with compatibility/rollback checkpoint before migrating consumer A,
        # OR order by Kahn's topological sort where prerequisites come first.
        deps_in_set: dict[str, set[str]] = {nid: set() for nid in target_set}
        tests_by_node: dict[str, set[str]] = {nid: set() for nid in target_set}
        stale_facts: list[StaleFactItem] = []

        for nid in sorted(target_set):
            node = state.nodes[nid]
            _, stale_item = _evaluate_freshness(
                fact_type="node",
                fact_id=node.node_id,
                kind=node.kind.value,
                evidence_links=node.evidence_links,
                last_verified_at=node.last_verified_at,
                ttl_seconds=node.ttl_seconds,
                validity=node.validity,
                as_of=now,
            )
            if stale_item is not None:
                stale_facts.append(stale_item)

        for edge in state.edges.values():
            if (
                edge.kind == TwinEdgeKind.DEPENDS_ON
                and edge.source_id in target_set
                and edge.target_id in target_set
                and edge.source_id != edge.target_id
            ):
                deps_in_set[edge.source_id].add(edge.target_id)
                _, stale_item = _evaluate_freshness(
                    fact_type="edge",
                    fact_id=edge.edge_id,
                    kind=edge.kind.value,
                    evidence_links=edge.evidence_links,
                    last_verified_at=edge.last_verified_at,
                    ttl_seconds=edge.ttl_seconds,
                    validity=edge.validity,
                    as_of=now,
                )
                if stale_item is not None:
                    stale_facts.append(stale_item)
            elif edge.kind == TwinEdgeKind.VERIFIED_BY:
                if (
                    edge.source_id in target_set
                    and state.nodes[edge.target_id].kind == TwinNodeKind.TEST_SUITE
                ):
                    tests_by_node[edge.source_id].add(edge.target_id)
                elif (
                    edge.target_id in target_set
                    and state.nodes[edge.source_id].kind == TwinNodeKind.TEST_SUITE
                ):
                    tests_by_node[edge.target_id].add(edge.source_id)

        untested_nodes = sorted(nid for nid in target_set if not tests_by_node[nid])
        remaining = set(target_set)
        stages: list[MigrationStage] = []
        stage_num = 1

        while remaining:
            ready = sorted(nid for nid in remaining if not (deps_in_set[nid] & remaining))
            warnings: list[str] = []
            if not ready:
                # Cycle detected: break deterministically and flag warning.
                ready = [min(remaining)]
                warnings.append(
                    f"Dependency cycle detected involving '{ready[0]}'; requires dual-write or feature-flag rollout."
                )

            stage_tests = sorted({t for nid in ready for t in tests_by_node[nid]})
            missing_tests = [nid for nid in ready if not tests_by_node[nid]]
            if missing_tests:
                warnings.append(
                    f"No verifying test suite linked for: {', '.join(missing_tests)}"
                )

            stages.append(
                MigrationStage(
                    stage_number=stage_num,
                    node_ids=ready,
                    required_tests=stage_tests,
                    rollback_checkpoint=f"checkpoint-stage-{stage_num}-{'-'.join(ready[:2])}",
                    warnings=warnings,
                )
            )
            remaining.difference_update(ready)
            stage_num += 1

        return MigrationPlanResult(
            project_id=project_id,
            evaluated_at=now,
            target_node_ids=unique_targets,
            stages=stages,
            untested_nodes=untested_nodes,
            stale_facts_in_path=stale_facts,
            safe_to_proceed=(len(untested_nodes) == 0 and len(stale_facts) == 0),
        )

    def _to_snapshot(
        self, state: _TwinState, as_of: datetime | None = None
    ) -> TwinSnapshot:
        trust_boundaries: dict[str, list[str]] = {}
        for node in state.nodes.values():
            trust_boundaries.setdefault(node.trust_zone, []).append(node.node_id)
        for zone_nodes in trust_boundaries.values():
            zone_nodes.sort()

        stale_report = self.get_stale_relationships(state.project_id, as_of=as_of)
        return TwinSnapshot(
            project_id=state.project_id,
            project_name=state.project_name,
            version=state.version,
            created_at=state.created_at,
            updated_at=state.updated_at,
            nodes=sorted(state.nodes.values(), key=lambda n: n.node_id),
            edges=sorted(state.edges.values(), key=lambda e: e.edge_id),
            trust_boundaries=trust_boundaries,
            stale_summary=stale_report,
        )
