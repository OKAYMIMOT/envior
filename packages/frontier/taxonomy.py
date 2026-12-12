"""Domain-neutral problem taxonomy, clustering, and duplicate detection (PR 2.4)."""

from __future__ import annotations

import re
from collections import Counter, defaultdict

from pydantic import BaseModel, Field

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _normalize_text(text: str) -> str:
    return " ".join(_TOKEN_RE.findall(text.lower()))


def _tokenize(text: str) -> set[str]:
    return set(_TOKEN_RE.findall(text.lower()))


def _jaccard_similarity(text_a: str, text_b: str) -> float:
    tokens_a = _tokenize(text_a)
    tokens_b = _tokenize(text_b)
    if not tokens_a and not tokens_b:
        return 1.0
    if not tokens_a or not tokens_b:
        return 0.0
    return len(tokens_a & tokens_b) / len(tokens_a | tokens_b)


class ProblemTaxonomyNode(BaseModel):
    """A node in the domain-neutral problem taxonomy or a domain extension."""

    node_id: str = Field(..., min_length=1)
    label: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    parent_id: str | None = None
    domain: str | None = None
    keywords: list[str] = Field(default_factory=list)


_CORE_TAXONOMY_NODES: tuple[ProblemTaxonomyNode, ...] = (
    ProblemTaxonomyNode(
        node_id="access_barrier",
        label="Access Barrier",
        description="Eligible groups cannot reach or use a service, resource, or opportunity.",
        keywords=["access", "barrier", "unreachable", "excluded", "eligibility", "distance"],
    ),
    ProblemTaxonomyNode(
        node_id="quality_failure",
        label="Quality Failure",
        description="Delivered outputs, services, or infrastructure fail required standards.",
        keywords=["quality", "defect", "failure", "broken", "error", "substandard", "unsafe"],
    ),
    ProblemTaxonomyNode(
        node_id="coordination_breakdown",
        label="Coordination Breakdown",
        description="Actors, agencies, or systems fail to share information or align handoffs.",
        keywords=["coordination", "handoff", "silo", "fragmented", "misaligned", "communication"],
    ),
    ProblemTaxonomyNode(
        node_id="resource_shortage",
        label="Resource Shortage",
        description="Insufficient staff, funding, equipment, or capacity to meet demand.",
        keywords=["shortage", "underfunded", "capacity", "staffing", "scarcity", "overloaded"],
    ),
    ProblemTaxonomyNode(
        node_id="cost_burden",
        label="Cost Burden",
        description="Financial, time, or administrative costs are prohibitive for affected groups.",
        keywords=["cost", "expensive", "affordability", "fee", "burden", "price"],
    ),
    ProblemTaxonomyNode(
        node_id="information_gap",
        label="Information Gap",
        description="Decision-makers or affected groups lack accurate, timely, or intelligible data.",
        keywords=["data", "information", "visibility", "unknown", "unmeasured", "opaque"],
    ),
    ProblemTaxonomyNode(
        node_id="process_bottleneck",
        label="Process Bottleneck",
        description="Workflows, approvals, or queues create chronic delays.",
        keywords=["delay", "backlog", "bottleneck", "queue", "slow", "wait", "approval"],
    ),
)


class ProblemTaxonomy:
    """Domain-neutral problem taxonomy with support for domain-specific extensions."""

    def __init__(self, include_core: bool = True) -> None:
        self._nodes: dict[str, ProblemTaxonomyNode] = {}
        if include_core:
            for node in _CORE_TAXONOMY_NODES:
                self._nodes[node.node_id] = node

    def register_extension(self, node: ProblemTaxonomyNode) -> None:
        """Register a domain-specific or custom taxonomy node."""
        if node.parent_id and node.parent_id not in self._nodes:
            raise ValueError(f"Unknown parent_id: {node.parent_id}")
        self._nodes[node.node_id] = node

    def get_node(self, node_id: str) -> ProblemTaxonomyNode | None:
        return self._nodes.get(node_id)

    def list_nodes(self, domain: str | None = None) -> list[ProblemTaxonomyNode]:
        if domain is None:
            return list(self._nodes.values())
        return [
            node
            for node in self._nodes.values()
            if node.domain is None or node.domain.lower() == domain.lower()
        ]

    def classify(self, statement: str, domain: str | None = None) -> list[str]:
        """Classify a problem statement into matching taxonomy node IDs."""
        tokens = _tokenize(statement)
        normalized = _normalize_text(statement)
        matches: list[str] = []

        # Check domain extensions first, then core nodes.
        candidates = sorted(
            self.list_nodes(domain=domain),
            key=lambda n: (0 if n.domain is not None else 1, n.node_id),
        )
        for node in candidates:
            for kw in node.keywords:
                kw_norm = _normalize_text(kw)
                if kw_norm in tokens or (kw_norm and kw_norm in normalized):
                    matches.append(node.node_id)
                    break

        return matches or ["uncategorized"]


class ProblemStatement(BaseModel):
    """Structured problem statement for clustering and duplicate detection."""

    problem_id: str = Field(..., min_length=1)
    statement: str = Field(..., min_length=1)
    mechanism: str = Field(..., min_length=1)
    affected_group: str = Field(..., min_length=1)
    geography: str = Field(..., min_length=1)
    process: str = Field(..., min_length=1)
    domain: str | None = None


class ProblemCluster(BaseModel):
    """Cluster of problems sharing mechanism, affected group, geography, and process."""

    cluster_id: str = Field(..., min_length=1)
    taxonomy_ids: list[str] = Field(default_factory=list)
    mechanism: str
    affected_group: str
    geography: str
    process: str
    problem_ids: list[str] = Field(default_factory=list)
    canonical_statement: str


class DuplicatePair(BaseModel):
    """A pair of problem statements detected as duplicates."""

    problem_id_a: str
    problem_id_b: str
    similarity: float = Field(..., ge=0.0, le=1.0)
    reason: str


class ProblemClusteringResult(BaseModel):
    """Output of problem clustering, taxonomy classification, and duplicate detection."""

    clusters: list[ProblemCluster] = Field(default_factory=list)
    duplicates: list[DuplicatePair] = Field(default_factory=list)
    taxonomy_assignments: dict[str, list[str]] = Field(default_factory=dict)


class ClusteringBenchmarkResult(BaseModel):
    """Benchmark evaluation metrics for problem clustering and duplicate detection."""

    total_items: int = Field(..., ge=0)
    predicted_clusters: int = Field(..., ge=0)
    expected_clusters: int = Field(..., ge=0)
    purity: float = Field(..., ge=0.0, le=1.0)
    duplicate_precision: float = Field(..., ge=0.0, le=1.0)
    duplicate_recall: float = Field(..., ge=0.0, le=1.0)


class ProblemClusterer:
    """Clusters problems by mechanism, affected group, geography, and process."""

    def __init__(self, taxonomy: ProblemTaxonomy | None = None) -> None:
        self.taxonomy = taxonomy or ProblemTaxonomy()

    def cluster(
        self,
        problems: list[ProblemStatement],
        duplicate_threshold: float = 0.75,
    ) -> ProblemClusteringResult:
        """Classify problems into taxonomy, group into clusters, and detect duplicates."""
        taxonomy_assignments: dict[str, list[str]] = {}
        grouped: dict[tuple[str, str, str, str], list[ProblemStatement]] = defaultdict(list)

        for item in problems:
            taxonomy_assignments[item.problem_id] = self.taxonomy.classify(
                item.statement,
                domain=item.domain,
            )
            key = (
                _normalize_text(item.mechanism),
                _normalize_text(item.affected_group),
                _normalize_text(item.geography),
                _normalize_text(item.process),
            )
            grouped[key].append(item)

        clusters: list[ProblemCluster] = []
        for idx, (_, members) in enumerate(sorted(grouped.items()), start=1):
            tax_ids: list[str] = []
            for member in members:
                for tid in taxonomy_assignments[member.problem_id]:
                    if tid not in tax_ids:
                        tax_ids.append(tid)
            rep = members[0]
            clusters.append(
                ProblemCluster(
                    cluster_id=f"problem-cluster-{idx}",
                    taxonomy_ids=tax_ids,
                    mechanism=rep.mechanism,
                    affected_group=rep.affected_group,
                    geography=rep.geography,
                    process=rep.process,
                    problem_ids=[m.problem_id for m in members],
                    canonical_statement=rep.statement,
                )
            )

        duplicates = self._detect_duplicates(problems, duplicate_threshold)
        return ProblemClusteringResult(
            clusters=clusters,
            duplicates=duplicates,
            taxonomy_assignments=taxonomy_assignments,
        )

    def _detect_duplicates(
        self,
        problems: list[ProblemStatement],
        threshold: float,
    ) -> list[DuplicatePair]:
        duplicates: list[DuplicatePair] = []
        for i in range(len(problems)):
            for j in range(i + 1, len(problems)):
                a = problems[i]
                b = problems[j]
                sim = _jaccard_similarity(a.statement, b.statement)
                if sim >= threshold:
                    reason = (
                        "exact_normalized_match"
                        if _normalize_text(a.statement) == _normalize_text(b.statement)
                        else f"token_jaccard>={threshold:.2f}"
                    )
                    duplicates.append(
                        DuplicatePair(
                            problem_id_a=a.problem_id,
                            problem_id_b=b.problem_id,
                            similarity=round(sim, 4),
                            reason=reason,
                        )
                    )
        return duplicates

    def evaluate_benchmark(
        self,
        problems: list[ProblemStatement],
        expected_labels: dict[str, str],
        expected_duplicates: set[tuple[str, str]] | None = None,
        duplicate_threshold: float = 0.75,
    ) -> ClusteringBenchmarkResult:
        """Measure cluster purity and duplicate detection precision/recall against a benchmark."""
        result = self.cluster(problems, duplicate_threshold=duplicate_threshold)
        total = len(problems)
        if total == 0:
            return ClusteringBenchmarkResult(
                total_items=0,
                predicted_clusters=0,
                expected_clusters=len(set(expected_labels.values())),
                purity=1.0,
                duplicate_precision=1.0,
                duplicate_recall=1.0,
            )

        majority_sum = 0
        for cluster in result.clusters:
            label_counts = Counter(
                expected_labels[pid] for pid in cluster.problem_ids if pid in expected_labels
            )
            if label_counts:
                majority_sum += label_counts.most_common(1)[0][1]

        purity = majority_sum / total

        predicted_pairs = {
            tuple(sorted((d.problem_id_a, d.problem_id_b))) for d in result.duplicates
        }
        expected_pairs = {
            tuple(sorted(pair)) for pair in (expected_duplicates or set())
        }

        if not predicted_pairs and not expected_pairs:
            dup_precision = 1.0
            dup_recall = 1.0
        else:
            true_positives = len(predicted_pairs & expected_pairs)
            dup_precision = true_positives / len(predicted_pairs) if predicted_pairs else 0.0
            dup_recall = true_positives / len(expected_pairs) if expected_pairs else 0.0

        return ClusteringBenchmarkResult(
            total_items=total,
            predicted_clusters=len(result.clusters),
            expected_clusters=len(set(expected_labels.values())),
            purity=round(purity, 4),
            duplicate_precision=round(dup_precision, 4),
            duplicate_recall=round(dup_recall, 4),
        )
