"""Signal normalization and clustering for Discovery Network (PR 2.2).

Normalizes terminology and clusters related signals without erasing differences
in geography, population, or time. Clusters expose why items were grouped and
can be split or corrected.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

DEFAULT_SYNONYM_MAP: dict[str, str] = {
    "outage": "downtime",
    "outages": "downtime",
    "unavailable": "downtime",
    "latency": "slow_response",
    "slow": "slow_response",
    "sluggish": "slow_response",
    "timeout": "slow_response",
    "crash": "failure",
    "crashes": "failure",
    "error": "failure",
    "errors": "failure",
    "failing": "failure",
    "billing": "payment",
    "invoice": "payment",
    "charge": "payment",
}

_STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "has",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "to",
        "was",
        "were",
        "with",
    }
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return str(uuid.uuid4())


class SignalInput(BaseModel):
    """Raw incoming signal before terminology normalization."""

    signal_id: str = Field(default_factory=_new_id)
    text: str
    source_id: str = ""
    geography: str | None = None
    population: str | None = None
    observed_at: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class NormalizedSignal(BaseModel):
    """Signal with normalized terminology and preserved context dimensions."""

    signal_id: str
    raw_text: str
    normalized_text: str
    canonical_terms: list[str]
    geography: str | None = None
    population: str | None = None
    observed_at: datetime | None = None
    source_id: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class GroupingReason(BaseModel):
    """Explicit explanation of why signals were grouped into a cluster."""

    shared_terms: list[str]
    similarity_score: float
    preserved_dimensions: dict[str, list[str]]
    explanation: str


class SignalCluster(BaseModel):
    """Cluster of related signals with grouping rationale and correction support."""

    cluster_id: str = Field(default_factory=_new_id)
    label: str
    signal_ids: list[str]
    signals: list[NormalizedSignal]
    reason: GroupingReason
    created_at: datetime = Field(default_factory=_utcnow)
    corrected: bool = False
    correction_note: str | None = None


def normalize_terminology(
    text: str,
    synonym_map: dict[str, str] | None = None,
) -> tuple[str, list[str]]:
    """Normalize text terminology into canonical terms."""
    mapping = DEFAULT_SYNONYM_MAP if synonym_map is None else {**DEFAULT_SYNONYM_MAP, **synonym_map}
    tokens = re.findall(r"[a-z0-9_]+", text.lower())
    normalized_tokens: list[str] = []
    seen: set[str] = set()
    canonical_terms: list[str] = []

    for token in tokens:
        if token in _STOPWORDS:
            continue
        canonical = mapping.get(token, token)
        normalized_tokens.append(canonical)
        if canonical not in seen:
            seen.add(canonical)
            canonical_terms.append(canonical)

    return " ".join(normalized_tokens), canonical_terms


def normalize_signal(
    signal: SignalInput,
    synonym_map: dict[str, str] | None = None,
) -> NormalizedSignal:
    """Normalize a signal's terminology while preserving geography, population, and time."""
    normalized_text, canonical_terms = normalize_terminology(signal.text, synonym_map=synonym_map)
    return NormalizedSignal(
        signal_id=signal.signal_id,
        raw_text=signal.text,
        normalized_text=normalized_text,
        canonical_terms=canonical_terms,
        geography=signal.geography,
        population=signal.population,
        observed_at=signal.observed_at,
        source_id=signal.source_id,
        metadata=dict(signal.metadata),
    )


def _jaccard_similarity(terms_a: set[str], terms_b: set[str]) -> float:
    if not terms_a and not terms_b:
        return 1.0
    union = terms_a | terms_b
    if not union:
        return 0.0
    return len(terms_a & terms_b) / len(union)


def _build_grouping_reason(signals: list[NormalizedSignal]) -> GroupingReason:
    geographies = sorted({s.geography for s in signals if s.geography})
    populations = sorted({s.population for s in signals if s.population})
    observed_times = sorted({s.observed_at.isoformat() for s in signals if s.observed_at})

    term_sets = [set(s.canonical_terms) for s in signals if s.canonical_terms]
    if term_sets:
        shared_terms = sorted(set.intersection(*term_sets))
        if not shared_terms:
            # Fallback to terms appearing in at least 2 signals
            counts: dict[str, int] = {}
            for ts in term_sets:
                for t in ts:
                    counts[t] = counts.get(t, 0) + 1
            shared_terms = sorted(t for t, c in counts.items() if c >= 2)
    else:
        shared_terms = []

    if len(signals) <= 1:
        avg_sim = 1.0
    else:
        sims: list[float] = []
        for i in range(len(signals)):
            for j in range(i + 1, len(signals)):
                sims.append(
                    _jaccard_similarity(
                        set(signals[i].canonical_terms),
                        set(signals[j].canonical_terms),
                    )
                )
        avg_sim = round(sum(sims) / len(sims), 4) if sims else 0.0

    preserved = {
        "geographies": geographies,
        "populations": populations,
        "observed_timestamps": observed_times,
    }
    explanation = (
        f"Grouped {len(signals)} signal(s) on shared canonical terms {shared_terms} "
        f"(avg_similarity={avg_sim:.2f}); preserved {len(geographies)} geography(ies), "
        f"{len(populations)} population(s), {len(observed_times)} timestamp(s)."
    )
    return GroupingReason(
        shared_terms=shared_terms,
        similarity_score=avg_sim,
        preserved_dimensions=preserved,
        explanation=explanation,
    )


def cluster_signals(
    signals: list[NormalizedSignal],
    similarity_threshold: float = 0.25,
) -> list[SignalCluster]:
    """Cluster normalized signals by canonical term similarity without erasing context."""
    if not signals:
        return []

    groups: list[list[NormalizedSignal]] = []
    for sig in signals:
        sig_terms = set(sig.canonical_terms)
        placed = False
        for group in groups:
            anchor_terms = set(group[0].canonical_terms)
            if _jaccard_similarity(sig_terms, anchor_terms) >= similarity_threshold:
                group.append(sig)
                placed = True
                break
        if not placed:
            groups.append([sig])

    clusters: list[SignalCluster] = []
    for group in groups:
        reason = _build_grouping_reason(group)
        label = (
            ", ".join(reason.shared_terms[:3])
            if reason.shared_terms
            else (", ".join(group[0].canonical_terms[:3]) or "unlabeled-cluster")
        )
        clusters.append(
            SignalCluster(
                label=label,
                signal_ids=[s.signal_id for s in group],
                signals=group,
                reason=reason,
            )
        )
    return clusters


def split_cluster(
    cluster: SignalCluster,
    split_signal_ids: set[str],
    new_label: str | None = None,
    note: str | None = None,
) -> tuple[SignalCluster, SignalCluster]:
    """Split a cluster into two clusters by moving split_signal_ids into a new cluster."""
    if not split_signal_ids:
        raise ValueError("split_signal_ids must not be empty")

    kept = [s for s in cluster.signals if s.signal_id not in split_signal_ids]
    moved = [s for s in cluster.signals if s.signal_id in split_signal_ids]

    if not kept or not moved:
        raise ValueError("Split must leave both clusters non-empty")

    kept_cluster = SignalCluster(
        cluster_id=cluster.cluster_id,
        label=cluster.label,
        signal_ids=[s.signal_id for s in kept],
        signals=kept,
        reason=_build_grouping_reason(kept),
        corrected=True,
        correction_note=note or "Cluster split",
    )
    moved_reason = _build_grouping_reason(moved)
    moved_label = new_label or (
        ", ".join(moved_reason.shared_terms[:3]) or f"{cluster.label} (split)"
    )
    moved_cluster = SignalCluster(
        label=moved_label,
        signal_ids=[s.signal_id for s in moved],
        signals=moved,
        reason=moved_reason,
        corrected=True,
        correction_note=note or f"Split from {cluster.cluster_id}",
    )
    return kept_cluster, moved_cluster


def correct_cluster(
    cluster: SignalCluster,
    label: str | None = None,
    remove_signal_ids: set[str] | None = None,
    add_signals: list[NormalizedSignal] | None = None,
    note: str | None = None,
) -> SignalCluster:
    """Correct a cluster's label or membership and recompute its grouping reason."""
    remove_ids = remove_signal_ids or set()
    updated_signals = [s for s in cluster.signals if s.signal_id not in remove_ids]
    existing_ids = {s.signal_id for s in updated_signals}
    for sig in add_signals or []:
        if sig.signal_id not in existing_ids:
            updated_signals.append(sig)
            existing_ids.add(sig.signal_id)

    if not updated_signals:
        raise ValueError("Corrected cluster must contain at least one signal")

    return SignalCluster(
        cluster_id=cluster.cluster_id,
        label=label or cluster.label,
        signal_ids=[s.signal_id for s in updated_signals],
        signals=updated_signals,
        reason=_build_grouping_reason(updated_signals),
        corrected=True,
        correction_note=note or "Cluster corrected",
    )
