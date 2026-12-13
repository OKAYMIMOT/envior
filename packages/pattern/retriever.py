"""Cross-domain structural mechanism retrieval with interpretable reasons (PR 5.3)."""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict, Field

from packages.pattern.mechanism import MechanismRepresentation


class MatchingReason(BaseModel):
    """Interpretable explanation for why two mechanisms structurally match."""

    model_config = ConfigDict(extra="forbid")

    dimension: str = Field(..., min_length=1)
    shared_elements: list[str] = Field(default_factory=list)
    contribution: float = Field(..., ge=0.0, le=1.0)
    explanation: str = Field(..., min_length=1)


class ContextualDifference(BaseModel):
    """Interpretable explanation of contextual differences between two mechanisms."""

    model_config = ConfigDict(extra="forbid")

    dimension: str = Field(..., min_length=1)
    query_only: list[str] = Field(default_factory=list)
    candidate_only: list[str] = Field(default_factory=list)
    explanation: str = Field(..., min_length=1)


class RetrievalMatch(BaseModel):
    """A retrieved cross-domain mechanism with structural score and reasons."""

    model_config = ConfigDict(extra="forbid")

    mechanism_id: str = Field(..., min_length=1)
    domain: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    structural_score: float = Field(..., ge=0.0, le=1.0)
    reasons: list[MatchingReason] = Field(default_factory=list)
    contextual_differences: list[ContextualDifference] = Field(default_factory=list)
    mechanism: MechanismRepresentation


def _jaccard(a: set[str], b: set[str]) -> tuple[float, list[str]]:
    if not a and not b:
        return 0.0, []
    union = a | b
    inter = sorted(a & b)
    return len(inter) / len(union), inter


def _count_similarity(a: int, b: int) -> float:
    if a == 0 and b == 0:
        return 0.0
    return min(a, b) / max(a, b)


class CrossDomainRetriever:
    """Retrieves structurally similar mechanisms across domains with interpretable reasons."""

    _WEIGHTS: dict[str, float] = {
        "constraint_types": 0.25,
        "feedback_polarities": 0.25,
        "incentive_types": 0.20,
        "process_topology": 0.15,
        "resource_flows": 0.10,
        "system_dynamics": 0.05,
    }

    def __init__(self, mechanisms: Sequence[MechanismRepresentation] | None = None) -> None:
        self._index: dict[str, MechanismRepresentation] = {}
        if mechanisms:
            self.index(mechanisms)

    def index(self, mechanisms: Sequence[MechanismRepresentation]) -> int:
        """Add or update mechanisms in the retrieval index."""
        for mech in mechanisms:
            self._index[mech.mechanism_id] = mech
        return len(self._index)

    def retrieve(
        self,
        query: MechanismRepresentation,
        *,
        top_k: int = 5,
        exclude_same_domain: bool = True,
        min_score: float = 0.0,
    ) -> list[RetrievalMatch]:
        """Retrieve top-k structurally similar mechanisms with interpretable reasons."""
        if top_k <= 0:
            return []

        matches: list[RetrievalMatch] = []
        for candidate in self._index.values():
            if candidate.mechanism_id == query.mechanism_id:
                continue
            if exclude_same_domain and candidate.domain == query.domain:
                continue

            score, reasons = self._score_pair(query, candidate)
            if score >= min_score and reasons:
                differences = self._extract_contextual_differences(query, candidate)
                matches.append(
                    RetrievalMatch(
                        mechanism_id=candidate.mechanism_id,
                        domain=candidate.domain,
                        name=candidate.name,
                        structural_score=round(score, 4),
                        reasons=reasons,
                        contextual_differences=differences,
                        mechanism=candidate,
                    )
                )

        matches.sort(key=lambda m: (-m.structural_score, m.mechanism_id))
        return matches[:top_k]

    def evaluate_precision(
        self,
        labelled_pairs: Sequence[tuple[MechanismRepresentation, set[str]]],
        *,
        top_k: int = 3,
        exclude_same_domain: bool = True,
    ) -> float:
        """Compute mean precision@k on labelled cross-domain mechanism pairs."""
        if not labelled_pairs:
            return 0.0

        precisions: list[float] = []
        for query, expected_ids in labelled_pairs:
            results = self.retrieve(
                query,
                top_k=top_k,
                exclude_same_domain=exclude_same_domain,
            )
            if not results:
                precisions.append(0.0)
                continue
            hits = sum(1 for r in results if r.mechanism_id in expected_ids)
            precisions.append(hits / len(results))
        return sum(precisions) / len(precisions)

    def _score_pair(
        self,
        query: MechanismRepresentation,
        candidate: MechanismRepresentation,
    ) -> tuple[float, list[MatchingReason]]:
        q_sig = query.structural_signature()
        c_sig = candidate.structural_signature()
        reasons: list[MatchingReason] = []
        total_score = 0.0

        for dim, key, label in (
            ("constraint_types", "constraint_types", "constraint types"),
            ("feedback_polarities", "feedback_polarities", "feedback polarities"),
            ("incentive_types", "incentive_types", "incentive types"),
        ):
            sim, shared = _jaccard(set(q_sig[key]), set(c_sig[key]))
            if sim > 0.0:
                contrib = sim * self._WEIGHTS[dim]
                total_score += contrib
                reasons.append(
                    MatchingReason(
                        dimension=dim,
                        shared_elements=shared,
                        contribution=round(contrib, 4),
                        explanation=f"Shared {label}: {', '.join(shared)}",
                    )
                )

        for dim, key, label in (
            ("process_topology", "process_count", "process step counts"),
            ("resource_flows", "resource_flow_count", "resource flow counts"),
            ("system_dynamics", "system_dynamic_count", "system dynamic counts"),
        ):
            sim = _count_similarity(q_sig[key], c_sig[key])
            if sim > 0.0:
                contrib = sim * self._WEIGHTS[dim]
                total_score += contrib
                reasons.append(
                    MatchingReason(
                        dimension=dim,
                        shared_elements=[f"{q_sig[key]} vs {c_sig[key]}"],
                        contribution=round(contrib, 4),
                        explanation=f"Comparable {label} ({q_sig[key]} vs {c_sig[key]})",
                    )
                )

        return min(total_score, 1.0), reasons

    def _extract_contextual_differences(
        self,
        query: MechanismRepresentation,
        candidate: MechanismRepresentation,
    ) -> list[ContextualDifference]:
        differences: list[ContextualDifference] = []
        if query.domain != candidate.domain:
            differences.append(
                ContextualDifference(
                    dimension="domain",
                    query_only=[query.domain],
                    candidate_only=[candidate.domain],
                    explanation=f"Domain shift from '{query.domain}' to '{candidate.domain}'",
                )
            )

        q_sig = query.structural_signature()
        c_sig = candidate.structural_signature()
        for dim, key, label in (
            ("constraint_types", "constraint_types", "constraint types"),
            ("feedback_polarities", "feedback_polarities", "feedback polarities"),
            ("incentive_types", "incentive_types", "incentive types"),
        ):
            q_set = set(q_sig[key])
            c_set = set(c_sig[key])
            q_only = sorted(q_set - c_set)
            c_only = sorted(c_set - q_set)
            if q_only or c_only:
                differences.append(
                    ContextualDifference(
                        dimension=dim,
                        query_only=q_only,
                        candidate_only=c_only,
                        explanation=f"Differing {label}: query-only={q_only}, candidate-only={c_only}",
                    )
                )

        return differences
