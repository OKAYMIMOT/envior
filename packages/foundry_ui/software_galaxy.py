"""Software Galaxy & DNA Explorer graph models and query service (PR 18.2 + P6-04).

Provides an explorable, provenance-backed catalog graph of repositories,
subsystems, components, capabilities, and dependencies with:
- Filters for language, framework, maturity, license, and validation status
- Dependency and compatibility overlays (reusing deterministic compatibility engine)
- Source evidence on node selection
- Search and side-by-side comparison (reusing SoftwareDNAExplorer)
- Transitive upstream/downstream impact visualization
- Pagination and indexing so large graphs remain navigable and performant
"""

from __future__ import annotations

from collections import deque
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field

from packages.network_orchestration.software_dna_explorer import (
    L3_VERIFIED_CAPABILITIES,
    MATURITY_ORDER,
    CapabilitySummary,
    DNAComparison,
    QualityMetrics,
    RepositoryDNA,
    SoftwareDNAExplorer,
    StackProfile,
)
from workers.intelligence.compatibility import evaluate_compatibility

OverlayMode = Literal["all", "dependency", "compatibility"]
VisualStyle = Literal["verified", "unverified", "quarantined"]

DEPENDENCY_EDGE_KINDS: frozenset[str] = frozenset({"contains", "depends_on", "implements"})
COMPATIBILITY_EDGE_KINDS: frozenset[str] = frozenset({"compatible_with", "integrates_with"})


class NodeKind(StrEnum):
    """Kinds of entities represented in the Software Galaxy graph."""

    REPOSITORY = "repository"
    SUBSYSTEM = "subsystem"
    COMPONENT = "component"
    CAPABILITY = "capability"
    DEPENDENCY = "dependency"


class EdgeKind(StrEnum):
    """Relationship types between Software Galaxy nodes."""

    CONTAINS = "contains"
    DEPENDS_ON = "depends_on"
    IMPLEMENTS = "implements"
    COMPATIBLE_WITH = "compatible_with"
    INTEGRATES_WITH = "integrates_with"


class SourceEvidence(BaseModel):
    """Source provenance and validation evidence attached to a catalog node."""

    catalog_record_id: str
    catalog_record_type: str
    source_repo: str = ""
    commit_sha: str = ""
    license: str = "unknown"
    maturity: str = "L0"
    tests_passed: bool = False
    critical_findings: int = 0
    quarantined: bool = False
    quarantine_reason: str = ""
    evidence_refs: list[str] = Field(default_factory=list)
    source_files: list[str] = Field(default_factory=list)
    summary: str = ""


class EdgeProvenance(BaseModel):
    """Provenance record explaining why a graph relationship exists."""

    source_record_id: str
    derivation: str
    commit_sha: str = ""
    evidence_refs: list[str] = Field(default_factory=list)
    compatibility_outcome: str | None = None
    reasons: list[str] = Field(default_factory=list)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class GalaxyNode(BaseModel):
    """A node in the Software Galaxy interactive graph."""

    node_id: str
    label: str
    kind: NodeKind
    repository_id: str | None = None
    maturity: str | None = None
    catalog_record_id: str | None = None
    catalog_record_type: str | None = None
    languages: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)
    license: str = "unknown"
    validated: bool = False
    quarantined: bool = False
    visual_style: VisualStyle = "unverified"
    source_evidence: SourceEvidence | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class GalaxyEdge(BaseModel):
    """A directed relationship edge between two Software Galaxy nodes."""

    edge_id: str
    source_id: str
    target_id: str
    kind: EdgeKind
    weight: float = 1.0
    provenance: EdgeProvenance | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class GalaxyFacets(BaseModel):
    """Available filter facet values derived from the current catalog."""

    languages: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)
    maturities: list[str] = Field(default_factory=list)
    licenses: list[str] = Field(default_factory=list)


class GalaxyGraph(BaseModel):
    """Serializable Software Galaxy graph snapshot with summary counts and facets."""

    nodes: list[GalaxyNode] = Field(default_factory=list)
    edges: list[GalaxyEdge] = Field(default_factory=list)
    summary: dict[str, int] = Field(default_factory=dict)
    facets: GalaxyFacets = Field(default_factory=GalaxyFacets)
    overlay: OverlayMode = "all"


class NodeInspection(BaseModel):
    """Detailed investigation view returned when a user selects a node."""

    node: GalaxyNode
    source_evidence: SourceEvidence
    dna_profile: RepositoryDNA | None = None
    dependencies: list[GalaxyNode] = Field(default_factory=list)
    dependents: list[GalaxyNode] = Field(default_factory=list)
    compatible_nodes: list[GalaxyNode] = Field(default_factory=list)
    connected_edges: list[GalaxyEdge] = Field(default_factory=list)


class ImpactNodeEntry(BaseModel):
    """A node affected upstream or downstream from a selected target."""

    node_id: str
    label: str
    kind: NodeKind
    direction: Literal["upstream", "downstream"]
    depth: int
    visual_style: VisualStyle
    maturity: str | None = None
    catalog_record_id: str | None = None


class ImpactReport(BaseModel):
    """Impact visualization report for changing or adopting a catalog node."""

    target_node_id: str
    target_label: str
    max_depth: int
    upstream_dependencies: list[ImpactNodeEntry] = Field(default_factory=list)
    downstream_dependents: list[ImpactNodeEntry] = Field(default_factory=list)
    affected_edge_ids: list[str] = Field(default_factory=list)
    affected_repositories: list[str] = Field(default_factory=list)
    unverified_risk_nodes: list[str] = Field(default_factory=list)
    quarantined_risk_nodes: list[str] = Field(default_factory=list)
    total_affected_nodes: int = 0
    impact_score: float = Field(default=0.0, ge=0.0, le=100.0)


class NodeComparison(BaseModel):
    """Side-by-side comparison of two Software Galaxy nodes."""

    left_node: GalaxyNode
    right_node: GalaxyNode
    shared_languages: list[str] = Field(default_factory=list)
    shared_frameworks: list[str] = Field(default_factory=list)
    shared_dependencies: list[str] = Field(default_factory=list)
    unique_left_dependencies: list[str] = Field(default_factory=list)
    unique_right_dependencies: list[str] = Field(default_factory=list)
    stack_overlap_score: float = Field(default=0.0, ge=0.0, le=1.0)
    maturity_delta: int = 0
    license_match: bool = False
    both_validated: bool = False
    compatibility_outcome: str = "insufficient_evidence"
    compatibility_reasons: list[str] = Field(default_factory=list)
    dna_comparison: DNAComparison | None = None
    recommendations: list[str] = Field(default_factory=list)


def _derive_visual_style(
    *,
    validated: bool,
    quarantined: bool,
    maturity: str | None,
) -> VisualStyle:
    """Classify a node's visual verification style so unverified items are distinct."""
    if quarantined:
        return "quarantined"
    if validated or (maturity in {"L3", "L4", "L5"}):
        return "verified"
    return "unverified"


def _maturity_rank(maturity: str | None) -> int:
    if maturity is not None and maturity in MATURITY_ORDER:
        return MATURITY_ORDER[maturity]
    return 0


def _normalize_str_list(values: Any) -> list[str]:
    if not isinstance(values, (list, tuple, set)):
        return []
    seen: list[str] = []
    for item in values:
        val = str(item).strip()
        if val and val not in seen:
            seen.append(val)
    return seen


class SoftwareGalaxyService:
    """Graph and DNA exploration service for repositories, capabilities, and dependencies."""

    def __init__(self, dna_explorer: SoftwareDNAExplorer | None = None) -> None:
        self._nodes: dict[str, GalaxyNode] = {}
        self._edges: dict[str, GalaxyEdge] = {}
        self._dna_explorer: SoftwareDNAExplorer = dna_explorer or SoftwareDNAExplorer()

    @property
    def dna_explorer(self) -> SoftwareDNAExplorer:
        """Expose the underlying SoftwareDNAExplorer instance."""
        return self._dna_explorer

    def add_node(self, node: GalaxyNode) -> GalaxyNode:
        """Register or update a node in the Software Galaxy."""
        # Keep visual_style consistent if caller set validated/quarantined/maturity
        derived = _derive_visual_style(
            validated=node.validated,
            quarantined=node.quarantined,
            maturity=node.maturity,
        )
        if node.visual_style == "unverified" and derived != "unverified":
            node = node.model_copy(update={"visual_style": derived})
        self._nodes[node.node_id] = node
        return node

    def add_edge(self, edge: GalaxyEdge) -> GalaxyEdge:
        """Register a directed relationship between two existing nodes."""
        if edge.source_id not in self._nodes:
            raise ValueError(f"Unknown source_id: {edge.source_id}")
        if edge.target_id not in self._nodes:
            raise ValueError(f"Unknown target_id: {edge.target_id}")
        self._edges[edge.edge_id] = edge
        return edge

    def get_node(self, node_id: str) -> GalaxyNode | None:
        """Return a node by ID, or None if not present."""
        return self._nodes.get(node_id)

    def get_facets(self) -> GalaxyFacets:
        """Return sorted unique filter facets across all registered nodes."""
        languages: set[str] = set()
        frameworks: set[str] = set()
        maturities: set[str] = set()
        licenses: set[str] = set()
        for node in self._nodes.values():
            languages.update(lang.lower() for lang in node.languages if lang)
            frameworks.update(fw.lower() for fw in node.frameworks if fw)
            if node.maturity:
                maturities.add(node.maturity)
            if node.license:
                licenses.add(node.license)
        return GalaxyFacets(
            languages=sorted(languages),
            frameworks=sorted(frameworks),
            maturities=sorted(maturities, key=_maturity_rank),
            licenses=sorted(licenses),
        )

    def get_graph(
        self,
        *,
        kind: NodeKind | None = None,
        repository_id: str | None = None,
        language: str | None = None,
        framework: str | None = None,
        maturity: str | None = None,
        license_name: str | None = None,
        validated: bool | None = None,
        query: str | None = None,
        overlay: OverlayMode = "all",
        limit: int | None = None,
        offset: int = 0,
    ) -> GalaxyGraph:
        """Return a filtered, optionally paginated Software Galaxy graph snapshot."""
        lang_needle = language.strip().lower() if language else None
        fw_needle = framework.strip().lower() if framework else None
        mat_needle = maturity.strip().upper() if maturity else None
        lic_needle = license_name.strip().lower() if license_name else None
        q_needle = query.strip().lower() if query else None

        matching_nodes: list[GalaxyNode] = []
        for node in self._nodes.values():
            if kind is not None and node.kind != kind:
                continue
            if repository_id is not None and node.repository_id != repository_id:
                continue
            if lang_needle and lang_needle not in {x.lower() for x in node.languages}:
                continue
            if fw_needle and fw_needle not in {x.lower() for x in node.frameworks}:
                continue
            if mat_needle and (node.maturity or "").upper() != mat_needle:
                continue
            if lic_needle and node.license.strip().lower() != lic_needle:
                continue
            if validated is not None and node.validated != validated:
                continue
            if q_needle:
                haystack = " ".join(
                    [
                        node.node_id,
                        node.label,
                        node.catalog_record_id or "",
                        node.license,
                        " ".join(node.languages),
                        " ".join(node.frameworks),
                        str(node.metadata.get("summary", "")),
                    ]
                ).lower()
                if q_needle not in haystack:
                    continue
            matching_nodes.append(node)

        total_matching = len(matching_nodes)
        start = max(0, offset)
        if limit is not None:
            paged_nodes = matching_nodes[start : start + max(0, limit)]
        else:
            paged_nodes = matching_nodes[start:]

        node_ids = {node.node_id for node in paged_nodes}
        edges: list[GalaxyEdge] = []
        for edge in self._edges.values():
            if edge.source_id not in node_ids or edge.target_id not in node_ids:
                continue
            if overlay == "dependency" and edge.kind.value not in DEPENDENCY_EDGE_KINDS:
                continue
            if overlay == "compatibility" and edge.kind.value not in COMPATIBILITY_EDGE_KINDS:
                continue
            edges.append(edge)

        summary: dict[str, int] = {
            "total_nodes": len(paged_nodes),
            "total_matching_nodes": total_matching,
            "total_edges": len(edges),
            "verified_count": sum(1 for n in paged_nodes if n.visual_style == "verified"),
            "unverified_count": sum(1 for n in paged_nodes if n.visual_style == "unverified"),
            "quarantined_count": sum(1 for n in paged_nodes if n.visual_style == "quarantined"),
            "truncated": 1 if (start + len(paged_nodes)) < total_matching else 0,
        }
        for node_kind in NodeKind:
            summary[f"{node_kind.value}_count"] = sum(
                1 for node in paged_nodes if node.kind == node_kind
            )
        return GalaxyGraph(
            nodes=paged_nodes,
            edges=edges,
            summary=summary,
            facets=self.get_facets(),
            overlay=overlay,
        )

    def search_nodes(
        self,
        query: str = "",
        *,
        kind: NodeKind | None = None,
        language: str | None = None,
        framework: str | None = None,
        maturity: str | None = None,
        license_name: str | None = None,
        validated: bool | None = None,
        limit: int = 50,
    ) -> list[GalaxyNode]:
        """Search catalog nodes across labels, stacks, licenses, and summaries."""
        graph = self.get_graph(
            kind=kind,
            language=language,
            framework=framework,
            maturity=maturity,
            license_name=license_name,
            validated=validated,
            query=query or None,
            limit=limit,
        )
        return graph.nodes

    def neighbors(
        self,
        node_id: str,
        *,
        edge_kind: EdgeKind | None = None,
    ) -> list[GalaxyNode]:
        """Return all adjacent nodes connected to node_id."""
        if node_id not in self._nodes:
            raise ValueError(f"Unknown node_id: {node_id}")
        neighbor_ids: set[str] = set()
        for edge in self._edges.values():
            if edge_kind is not None and edge.kind != edge_kind:
                continue
            if edge.source_id == node_id:
                neighbor_ids.add(edge.target_id)
            elif edge.target_id == node_id:
                neighbor_ids.add(edge.source_id)
        return [self._nodes[nid] for nid in sorted(neighbor_ids)]

    def find_dependencies(self, node_id: str) -> list[GalaxyNode]:
        """Return nodes that node_id directly depends on."""
        if node_id not in self._nodes:
            raise ValueError(f"Unknown node_id: {node_id}")
        target_ids = sorted(
            {
                edge.target_id
                for edge in self._edges.values()
                if edge.source_id == node_id and edge.kind == EdgeKind.DEPENDS_ON
            }
        )
        return [self._nodes[nid] for nid in target_ids]

    def find_dependents(self, node_id: str) -> list[GalaxyNode]:
        """Return nodes that directly depend on node_id."""
        if node_id not in self._nodes:
            raise ValueError(f"Unknown node_id: {node_id}")
        source_ids = sorted(
            {
                edge.source_id
                for edge in self._edges.values()
                if edge.target_id == node_id and edge.kind == EdgeKind.DEPENDS_ON
            }
        )
        return [self._nodes[nid] for nid in source_ids]

    def inspect_node(self, node_id: str) -> NodeInspection:
        """Return full source evidence, DNA profile, and provenance-backed edges for a node."""
        node = self._nodes.get(node_id)
        if node is None:
            raise ValueError(f"Unknown node_id: {node_id}")

        evidence = node.source_evidence or SourceEvidence(
            catalog_record_id=node.catalog_record_id or node.node_id,
            catalog_record_type=node.catalog_record_type or node.kind.value,
            source_repo=str(
                node.metadata.get("source_url") or node.metadata.get("source_repo") or ""
            ),
            commit_sha=str(
                node.metadata.get("commit_sha") or node.metadata.get("source_commit") or ""
            ),
            license=node.license,
            maturity=node.maturity or "L0",
            tests_passed=node.validated,
            quarantined=node.quarantined,
            summary=str(node.metadata.get("summary") or ""),
        )

        dna_profile: RepositoryDNA | None = None
        if node.repository_id:
            dna_profile = self._dna_explorer.get_repository(node.repository_id)
        if dna_profile is None and node.catalog_record_id:
            dna_profile = self._dna_explorer.get_repository(node.catalog_record_id)

        connected_edges = [
            edge
            for edge in self._edges.values()
            if edge.source_id == node_id or edge.target_id == node_id
        ]
        compatible_nodes = self.neighbors(node_id, edge_kind=EdgeKind.COMPATIBLE_WITH)
        return NodeInspection(
            node=node,
            source_evidence=evidence,
            dna_profile=dna_profile,
            dependencies=self.find_dependencies(node_id),
            dependents=self.find_dependents(node_id),
            compatible_nodes=compatible_nodes,
            connected_edges=connected_edges,
        )

    def compute_impact(self, node_id: str, *, max_depth: int = 4) -> ImpactReport:
        """Compute transitive upstream dependency and downstream dependent impact."""
        target = self._nodes.get(node_id)
        if target is None:
            raise ValueError(f"Unknown node_id: {node_id}")

        depth_limit = max(1, min(max_depth, 10))
        dep_edges = [
            edge
            for edge in self._edges.values()
            if edge.kind in {EdgeKind.DEPENDS_ON, EdgeKind.CONTAINS, EdgeKind.IMPLEMENTS}
        ]

        # Build adjacency lists once for O(V + E) traversal
        outgoing: dict[str, list[GalaxyEdge]] = {}
        incoming: dict[str, list[GalaxyEdge]] = {}
        for edge in dep_edges:
            outgoing.setdefault(edge.source_id, []).append(edge)
            incoming.setdefault(edge.target_id, []).append(edge)

        affected_edge_ids: set[str] = set()
        upstream_entries: list[ImpactNodeEntry] = []
        downstream_entries: list[ImpactNodeEntry] = []

        # Upstream BFS: what does target depend on?
        seen_up: set[str] = {node_id}
        q_up: deque[tuple[str, int]] = deque([(node_id, 0)])
        while q_up:
            curr, depth = q_up.popleft()
            if depth >= depth_limit:
                continue
            for edge in outgoing.get(curr, []):
                nxt = edge.target_id
                affected_edge_ids.add(edge.edge_id)
                if nxt not in seen_up and nxt in self._nodes:
                    seen_up.add(nxt)
                    nxt_node = self._nodes[nxt]
                    upstream_entries.append(
                        ImpactNodeEntry(
                            node_id=nxt_node.node_id,
                            label=nxt_node.label,
                            kind=nxt_node.kind,
                            direction="upstream",
                            depth=depth + 1,
                            visual_style=nxt_node.visual_style,
                            maturity=nxt_node.maturity,
                            catalog_record_id=nxt_node.catalog_record_id,
                        )
                    )
                    q_up.append((nxt, depth + 1))

        # Downstream BFS: what depends on target?
        seen_down: set[str] = {node_id}
        q_down: deque[tuple[str, int]] = deque([(node_id, 0)])
        while q_down:
            curr, depth = q_down.popleft()
            if depth >= depth_limit:
                continue
            for edge in incoming.get(curr, []):
                nxt = edge.source_id
                affected_edge_ids.add(edge.edge_id)
                if nxt not in seen_down and nxt in self._nodes:
                    seen_down.add(nxt)
                    nxt_node = self._nodes[nxt]
                    downstream_entries.append(
                        ImpactNodeEntry(
                            node_id=nxt_node.node_id,
                            label=nxt_node.label,
                            kind=nxt_node.kind,
                            direction="downstream",
                            depth=depth + 1,
                            visual_style=nxt_node.visual_style,
                            maturity=nxt_node.maturity,
                            catalog_record_id=nxt_node.catalog_record_id,
                        )
                    )
                    q_down.append((nxt, depth + 1))

        all_affected_ids = (seen_up | seen_down) - {node_id}
        affected_repos: list[str] = sorted(
            {
                repo_id
                for nid in all_affected_ids
                if (repo_id := self._nodes[nid].repository_id) is not None and repo_id
            }
        )
        unverified_risks = sorted(
            nid for nid in all_affected_ids if self._nodes[nid].visual_style == "unverified"
        )
        quarantined_risks = sorted(
            nid for nid in all_affected_ids if self._nodes[nid].visual_style == "quarantined"
        )

        # Deterministic blast-radius score (0-100)
        raw_score = (
            len(downstream_entries) * 14.0
            + len(upstream_entries) * 6.0
            + len(unverified_risks) * 8.0
            + len(quarantined_risks) * 20.0
        )
        impact_score = round(min(100.0, raw_score), 2)

        return ImpactReport(
            target_node_id=target.node_id,
            target_label=target.label,
            max_depth=depth_limit,
            upstream_dependencies=upstream_entries,
            downstream_dependents=downstream_entries,
            affected_edge_ids=sorted(affected_edge_ids),
            affected_repositories=affected_repos,
            unverified_risk_nodes=unverified_risks,
            quarantined_risk_nodes=quarantined_risks,
            total_affected_nodes=len(all_affected_ids),
            impact_score=impact_score,
        )

    def compare_nodes(self, left_id: str, right_id: str) -> NodeComparison:
        """Compare two nodes side-by-side across stack, dependencies, compatibility, and DNA."""
        left = self._nodes.get(left_id)
        if left is None:
            raise ValueError(f"Unknown left_id: {left_id}")
        right = self._nodes.get(right_id)
        if right is None:
            raise ValueError(f"Unknown right_id: {right_id}")

        left_langs = {x.lower() for x in left.languages}
        right_langs = {x.lower() for x in right.languages}
        left_fws = {x.lower() for x in left.frameworks}
        right_fws = {x.lower() for x in right.frameworks}

        left_stack = left_langs | left_fws
        right_stack = right_langs | right_fws
        union_stack = left_stack | right_stack
        stack_overlap = (
            round(len(left_stack & right_stack) / len(union_stack), 4) if union_stack else 0.0
        )

        left_deps = {n.node_id for n in self.find_dependencies(left_id)}
        right_deps = {n.node_id for n in self.find_dependencies(right_id)}

        target_lang = next(iter(sorted(left_langs)), "")
        compat = evaluate_compatibility(
            target_stack={"language": target_lang},
            capability={
                "languages": list(right_langs),
                "license": right.license,
                "maturity": right.maturity or "L0",
                "quarantined": right.quarantined,
                "critical_findings": (
                    right.source_evidence.critical_findings if right.source_evidence else 0
                ),
            },
        )

        dna_comp: DNAComparison | None = None
        left_repo_key = left.catalog_record_id or left.repository_id
        right_repo_key = right.catalog_record_id or right.repository_id
        if (
            left_repo_key
            and right_repo_key
            and self._dna_explorer.get_repository(left_repo_key) is not None
            and self._dna_explorer.get_repository(right_repo_key) is not None
        ):
            dna_comp = self._dna_explorer.compare_repositories(left_repo_key, right_repo_key)

        recommendations: list[str] = []
        if dna_comp:
            recommendations.extend(dna_comp.recommendations)
        if not right.validated:
            recommendations.append(
                f"'{right.label}' is unverified ({right.maturity or 'L0'}); run validation before adoption."
            )
        if right.label in L3_VERIFIED_CAPABILITIES and right.validated:
            recommendations.append(
                f"'{right.label}' is an L3-verified ENVIOR capability ready for direct reuse."
            )
        if compat["outcome"] == "blocked":
            recommendations.append(f"Compatibility blocked: {'; '.join(compat.get('reasons', []))}")

        return NodeComparison(
            left_node=left,
            right_node=right,
            shared_languages=sorted(left_langs & right_langs),
            shared_frameworks=sorted(left_fws & right_fws),
            shared_dependencies=sorted(left_deps & right_deps),
            unique_left_dependencies=sorted(left_deps - right_deps),
            unique_right_dependencies=sorted(right_deps - left_deps),
            stack_overlap_score=stack_overlap,
            maturity_delta=_maturity_rank(left.maturity) - _maturity_rank(right.maturity),
            license_match=left.license.strip().lower() == right.license.strip().lower(),
            both_validated=left.validated and right.validated,
            compatibility_outcome=str(compat.get("outcome", "insufficient_evidence")),
            compatibility_reasons=[str(r) for r in compat.get("reasons", [])],
            dna_comparison=dna_comp,
            recommendations=recommendations,
        )

    @classmethod
    def build_from_catalog(
        cls,
        *,
        repositories: list[dict[str, Any]],
        capabilities: list[dict[str, Any]],
        dna_by_repo_id: dict[str, dict[str, Any]] | None = None,
        include_compatibility_edges: bool = True,
    ) -> SoftwareGalaxyService:
        """Build a SoftwareGalaxyService directly from real catalog & DNA records.

        Every created node maps 1:1 to a real repository or capability record,
        and every edge records explicit EdgeProvenance.
        """
        dna_map = dna_by_repo_id or {}
        explorer = SoftwareDNAExplorer()
        service = cls(dna_explorer=explorer)

        repo_node_by_id: dict[str, GalaxyNode] = {}
        repo_node_by_name: dict[str, GalaxyNode] = {}
        repo_node_by_url: dict[str, GalaxyNode] = {}

        # 1. Register repository nodes + Software DNA profiles
        for repo in repositories:
            repo_id = str(repo["id"])
            repo_name = str(repo.get("name") or repo_id)
            source_url = str(repo.get("source_url") or "")
            commit_sha = str(repo.get("commit_sha") or "HEAD")
            license_name = str(repo.get("license") or "unknown")
            status_val = str(repo.get("status") or "REGISTERED")

            dna_raw = dna_map.get(repo_id) or {}
            languages = _normalize_str_list(
                dna_raw.get("languages")
                or (dna_raw.get("stack", {}) if isinstance(dna_raw.get("stack"), dict) else {}).get(
                    "languages", []
                )
            )
            frameworks = _normalize_str_list(
                dna_raw.get("frameworks")
                or (dna_raw.get("stack", {}) if isinstance(dna_raw.get("stack"), dict) else {}).get(
                    "frameworks", []
                )
            )
            architecture_style = str(dna_raw.get("architecture_style") or "modular")
            maturity = str(
                dna_raw.get("maturity_level") or ("L2" if status_val == "ANALYZED" else "L0")
            )
            validated = status_val == "ANALYZED" and maturity in {"L2", "L3", "L4", "L5"}

            evidence = SourceEvidence(
                catalog_record_id=repo_id,
                catalog_record_type="repository",
                source_repo=source_url,
                commit_sha=commit_sha,
                license=license_name,
                maturity=maturity,
                tests_passed=validated,
                evidence_refs=[f"repository:{repo_id}@{commit_sha[:12]}"],
                summary=f"Repository {repo_name} ({status_val})",
            )

            node = GalaxyNode(
                node_id=f"repo:{repo_id}",
                label=repo_name,
                kind=NodeKind.REPOSITORY,
                repository_id=repo_id,
                maturity=maturity,
                catalog_record_id=repo_id,
                catalog_record_type="repository",
                languages=languages,
                frameworks=frameworks,
                license=license_name,
                validated=validated,
                quarantined=False,
                visual_style=_derive_visual_style(
                    validated=validated,
                    quarantined=False,
                    maturity=maturity,
                ),
                source_evidence=evidence,
                metadata={
                    "status": status_val,
                    "source_url": source_url,
                    "commit_sha": commit_sha,
                    "architecture_style": architecture_style,
                },
            )
            service.add_node(node)
            repo_node_by_id[repo_id] = node
            repo_node_by_name[repo_name.lower()] = node
            if source_url:
                repo_node_by_url[source_url.lower()] = node

            explorer.register_repository(
                RepositoryDNA(
                    repo_id=repo_id,
                    name=repo_name,
                    url=source_url,
                    stack=StackProfile(languages=languages, frameworks=frameworks),
                    architecture_style=architecture_style,
                    quality=QualityMetrics(
                        test_coverage=float(dna_raw.get("test_coverage", 0.0) or 0.0),
                        lint_clean=bool(dna_raw.get("lint_clean", validated)),
                        security_scan_passed=bool(dna_raw.get("security_scan_passed", validated)),
                    ),
                    maturity_level=maturity if maturity in MATURITY_ORDER else "L0",
                )
            )

        # 2. Register capability nodes + CONTAINS / DEPENDS_ON provenance edges
        cap_nodes: list[tuple[GalaxyNode, dict[str, Any]]] = []
        cap_node_by_name: dict[str, GalaxyNode] = {}

        for cap in capabilities:
            cap_id = str(cap["id"])
            cap_name = str(cap.get("name") or cap_id)
            level = str(cap.get("level") or "capability").lower()
            raw_source_obj = cap.get("source")
            source_obj: dict[str, Any] = raw_source_obj if isinstance(raw_source_obj, dict) else {}
            raw_contract_obj = cap.get("contract")
            contract: dict[str, Any] = (
                raw_contract_obj if isinstance(raw_contract_obj, dict) else {}
            )

            source_repo = str(cap.get("source_repo") or source_obj.get("repository") or "")
            source_commit = str(cap.get("source_commit") or source_obj.get("commit") or "")
            license_name = str(cap.get("license") or source_obj.get("license") or "unknown")
            maturity = str(cap.get("maturity") or "L0")
            tests_passed = bool(cap.get("tests_passed", False))
            critical_findings = int(cap.get("critical_findings", 0) or 0)
            quarantined = bool(cap.get("quarantined", False))
            quarantine_reason = str(cap.get("quarantine_reason") or "")
            summary = str(cap.get("summary") or "")

            supported_stacks = _normalize_str_list(
                cap.get("languages")
                or contract.get("supported_stacks")
                or contract.get("languages")
                or []
            )
            frameworks = _normalize_str_list(
                cap.get("frameworks") or contract.get("frameworks") or []
            )
            evidence_refs = _normalize_str_list(
                cap.get("evidence_refs") or contract.get("evidence_refs") or []
            )
            if not evidence_refs and source_commit:
                evidence_refs.append(f"capability:{cap_id}@{source_commit[:12]}")

            raw_files = contract.get("source_files") or cap.get("source_files") or []
            source_files = [
                str(f.get("path") if isinstance(f, dict) else f) for f in raw_files if f
            ]

            validated = (
                not quarantined
                and critical_findings == 0
                and (tests_passed or maturity in {"L3", "L4", "L5"})
            )

            # Match parent repository record by URL, exact name, or prefix
            parent_repo: GalaxyNode | None = None
            if source_repo and source_repo.lower() in repo_node_by_url:
                parent_repo = repo_node_by_url[source_repo.lower()]
            elif source_repo and source_repo.lower() in repo_node_by_name:
                parent_repo = repo_node_by_name[source_repo.lower()]
            else:
                cap_lower = cap_name.lower()
                for rname, rnode in repo_node_by_name.items():
                    if cap_lower.startswith(rname):
                        parent_repo = rnode
                        break

            # Inherit stack metadata from parent repo if capability lacks explicit tags
            if not supported_stacks and parent_repo:
                supported_stacks = list(parent_repo.languages)
            if not frameworks and parent_repo:
                frameworks = list(parent_repo.frameworks)

            node_kind = (
                NodeKind.SUBSYSTEM
                if level == "subsystem"
                else NodeKind.COMPONENT
                if level == "component"
                else NodeKind.CAPABILITY
            )

            evidence = SourceEvidence(
                catalog_record_id=cap_id,
                catalog_record_type="capability",
                source_repo=source_repo,
                commit_sha=source_commit,
                license=license_name,
                maturity=maturity,
                tests_passed=tests_passed,
                critical_findings=critical_findings,
                quarantined=quarantined,
                quarantine_reason=quarantine_reason,
                evidence_refs=evidence_refs,
                source_files=source_files,
                summary=summary,
            )

            c_node = GalaxyNode(
                node_id=f"cap:{cap_id}",
                label=cap_name,
                kind=node_kind,
                repository_id=parent_repo.repository_id if parent_repo else None,
                maturity=maturity,
                catalog_record_id=cap_id,
                catalog_record_type="capability",
                languages=supported_stacks,
                frameworks=frameworks,
                license=license_name,
                validated=validated,
                quarantined=quarantined,
                visual_style=_derive_visual_style(
                    validated=validated,
                    quarantined=quarantined,
                    maturity=maturity,
                ),
                source_evidence=evidence,
                metadata={
                    "level": level,
                    "summary": summary,
                    "version": str(cap.get("version") or "1.0.0"),
                    "source_repo": source_repo,
                    "source_commit": source_commit,
                    "is_l3_canonical": cap_name in L3_VERIFIED_CAPABILITIES,
                },
            )
            service.add_node(c_node)
            cap_nodes.append((c_node, cap))
            cap_node_by_name[cap_name.lower()] = c_node

            if parent_repo is not None:
                service.add_edge(
                    GalaxyEdge(
                        edge_id=f"contains:{parent_repo.node_id}->{c_node.node_id}",
                        source_id=parent_repo.node_id,
                        target_id=c_node.node_id,
                        kind=EdgeKind.CONTAINS,
                        provenance=EdgeProvenance(
                            source_record_id=cap_id,
                            derivation="repository_extraction",
                            commit_sha=source_commit
                            or str(parent_repo.metadata.get("commit_sha", "")),
                            evidence_refs=evidence_refs,
                            reasons=[
                                f"Capability '{cap_name}' extracted from repository '{parent_repo.label}'."
                            ],
                        ),
                    )
                )
                # Also attach CapabilitySummary to RepositoryDNA
                repo_dna = explorer.get_repository(parent_repo.repository_id or "")
                if repo_dna is not None:
                    repo_dna.capabilities.append(
                        CapabilitySummary(
                            capability_id=cap_name,
                            name=cap_name,
                            category=level,
                            maturity_level=maturity if maturity in MATURITY_ORDER else "L0",
                            quality_score=95.0 if validated else 50.0,
                            verified=validated,
                        )
                    )

        # 3. Wire explicit contract dependencies (DEPENDS_ON) with provenance
        for c_node, cap in cap_nodes:
            raw_c_contract = cap.get("contract")
            contract_map: dict[str, Any] = (
                raw_c_contract if isinstance(raw_c_contract, dict) else {}
            )
            deps = _normalize_str_list(
                cap.get("dependencies") or contract_map.get("dependencies") or []
            )
            for dep_name in deps:
                target_node = cap_node_by_name.get(dep_name.lower())
                if target_node and target_node.node_id != c_node.node_id:
                    service.add_edge(
                        GalaxyEdge(
                            edge_id=f"depends:{c_node.node_id}->{target_node.node_id}",
                            source_id=c_node.node_id,
                            target_id=target_node.node_id,
                            kind=EdgeKind.DEPENDS_ON,
                            provenance=EdgeProvenance(
                                source_record_id=c_node.catalog_record_id or c_node.node_id,
                                derivation="catalog_contract",
                                commit_sha=str(c_node.metadata.get("source_commit", "")),
                                evidence_refs=(
                                    c_node.source_evidence.evidence_refs
                                    if c_node.source_evidence
                                    else []
                                ),
                                reasons=[
                                    f"Declared dependency '{dep_name}' in capability contract."
                                ],
                            ),
                        )
                    )

        # 4. Wire compatibility overlay edges (capped for large-graph performance)
        if include_compatibility_edges and len(repo_node_by_id) > 0 and len(cap_nodes) <= 200:
            for r_node in repo_node_by_id.values():
                if not r_node.languages:
                    continue
                target_lang = r_node.languages[0]
                for c_node, _cap in cap_nodes:
                    if c_node.repository_id == r_node.repository_id:
                        continue
                    if not c_node.languages:
                        continue
                    result = evaluate_compatibility(
                        target_stack={"language": target_lang},
                        capability={
                            "languages": c_node.languages,
                            "license": c_node.license,
                            "maturity": c_node.maturity or "L0",
                            "quarantined": c_node.quarantined,
                            "critical_findings": (
                                c_node.source_evidence.critical_findings
                                if c_node.source_evidence
                                else 0
                            ),
                        },
                    )
                    outcome = str(result.get("outcome", ""))
                    if outcome in {"verified", "adapter_required"}:
                        service.add_edge(
                            GalaxyEdge(
                                edge_id=f"compat:{r_node.node_id}->{c_node.node_id}",
                                source_id=r_node.node_id,
                                target_id=c_node.node_id,
                                kind=EdgeKind.COMPATIBLE_WITH,
                                weight=1.0 if outcome == "verified" else 0.7,
                                provenance=EdgeProvenance(
                                    source_record_id=c_node.catalog_record_id or c_node.node_id,
                                    derivation="compatibility_check",
                                    commit_sha=str(c_node.metadata.get("source_commit", "")),
                                    compatibility_outcome=outcome,
                                    reasons=[str(r) for r in result.get("reasons", [])],
                                    confidence=1.0 if outcome == "verified" else 0.75,
                                ),
                            )
                        )

        return service
