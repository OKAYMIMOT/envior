"""Candidate problem identification from clustered and raw signals (PR 2.3)."""

from __future__ import annotations

from enum import StrEnum
from uuid import uuid4

from pydantic import BaseModel, Field

from packages.discovery_contracts.models import ProblemCandidate, ProblemStatus
from packages.discovery_contracts.signal_clustering import NormalizedSignal, SignalCluster


def _new_id() -> str:
    return str(uuid4())


class SignalCategory(StrEnum):
    """Categories of evidence that trigger candidate problem identification."""

    REPEATED_SIGNAL = "repeated_signal"
    REPORTED_FRICTION = "reported_friction"
    UNMET_NEED = "unmet_need"
    OPERATIONAL_FAILURE = "operational_failure"


class CandidateProblemRecord(BaseModel):
    """Explicitly provisional candidate problem with evidence links and uncertainty."""

    candidate_id: str = Field(default_factory=_new_id)
    candidate: ProblemCandidate
    provisional: bool = True
    signal_categories: list[SignalCategory] = Field(min_length=1)
    evidence_links: list[str] = Field(min_length=1)
    uncertainty: str = Field(min_length=5)
    confidence: float = Field(ge=0.0, le=1.0)
    cluster_id: str | None = None
    signal_count: int = Field(ge=1)


_FAILURE_TERMS = {"failure", "downtime", "crash", "outage", "error", "incident", "unavailable"}
_FRICTION_TERMS = {"slow_response", "delay", "manual", "friction", "tedious", "confusing", "broken"}
_UNMET_NEED_TERMS = {"need", "missing", "lack", "without", "gap", "unmet", "unsupported"}


def classify_signal_categories(signals: list[NormalizedSignal]) -> list[SignalCategory]:
    """Classify which problem-identification categories are present in a set of signals."""
    categories: list[SignalCategory] = []
    if len(signals) >= 2:
        categories.append(SignalCategory.REPEATED_SIGNAL)

    all_tokens: set[str] = set()
    for sig in signals:
        all_tokens.update(sig.canonical_terms)
        all_tokens.update(sig.normalized_text.lower().split())

    if all_tokens & _FAILURE_TERMS:
        categories.append(SignalCategory.OPERATIONAL_FAILURE)
    if all_tokens & _FRICTION_TERMS:
        categories.append(SignalCategory.REPORTED_FRICTION)
    if all_tokens & _UNMET_NEED_TERMS:
        categories.append(SignalCategory.UNMET_NEED)

    if not categories:
        categories.append(SignalCategory.REPORTED_FRICTION)
    return categories


def assess_uncertainty(
    signals: list[NormalizedSignal],
    similarity_score: float = 1.0,
) -> tuple[str, float]:
    """Compute an explicit uncertainty note and bounded provisional confidence."""
    reasons: list[str] = []
    sources = {s.source_id for s in signals if s.source_id}
    geographies = {s.geography for s in signals if s.geography}
    populations = {s.population for s in signals if s.population}

    if len(signals) < 2:
        reasons.append("single-signal observation")
    if len(sources) <= 1:
        reasons.append("single or unattributed source")
    if not geographies:
        reasons.append("missing geography scope")
    if not populations:
        reasons.append("missing affected-population scope")
    if similarity_score < 0.6:
        reasons.append(f"moderate cluster cohesion ({similarity_score:.2f})")

    if not reasons:
        reasons.append("provisional synthesis pending validation")

    base_conf = min(0.85, 0.30 + 0.12 * len(signals) + 0.08 * len(sources))
    if similarity_score < 0.6:
        base_conf *= 0.85
    confidence = round(max(0.1, min(0.85, base_conf)), 3)
    return "; ".join(reasons), confidence


def _collect_evidence_links(signals: list[NormalizedSignal]) -> list[str]:
    links: list[str] = []
    seen: set[str] = set()
    for sig in signals:
        for item in (sig.source_id, sig.signal_id, sig.metadata.get("url")):
            if isinstance(item, str) and item and item not in seen:
                seen.add(item)
                links.append(item)
    return links or [s.signal_id for s in signals]


def identify_candidate_from_signals(
    signals: list[NormalizedSignal],
    *,
    title: str | None = None,
    domain: str = "general",
    cluster_id: str | None = None,
    similarity_score: float = 1.0,
) -> CandidateProblemRecord:
    """Identify a single provisional candidate problem from normalized signals."""
    if not signals:
        raise ValueError("At least one signal is required to identify a candidate problem.")

    categories = classify_signal_categories(signals)
    evidence_links = _collect_evidence_links(signals)
    uncertainty, confidence = assess_uncertainty(signals, similarity_score=similarity_score)

    affected_groups = sorted({s.population for s in signals if s.population})
    if not affected_groups:
        affected_groups = sorted({s.geography for s in signals if s.geography})

    top_terms = list(dict.fromkeys(t for s in signals for t in s.canonical_terms))[:4]
    resolved_title = title or (
        f"Provisional issue: {', '.join(top_terms)}"
        if top_terms
        else "Provisional candidate problem"
    )
    description = (
        f"Provisional candidate identified from {len(signals)} signal(s) "
        f"({', '.join(c.value for c in categories)}). "
        f"Sample observation: {signals[0].raw_text}"
    )

    candidate = ProblemCandidate(
        title=resolved_title,
        domain=domain,
        description=description,
        affected_groups=affected_groups,
        evidence_ids=evidence_links,
        status=ProblemStatus.CANDIDATE,
    )
    return CandidateProblemRecord(
        candidate=candidate,
        provisional=True,
        signal_categories=categories,
        evidence_links=evidence_links,
        uncertainty=uncertainty,
        confidence=confidence,
        cluster_id=cluster_id,
        signal_count=len(signals),
    )


def identify_candidate_problems(
    clusters: list[SignalCluster],
    *,
    domain: str = "general",
    min_signals: int = 1,
) -> list[CandidateProblemRecord]:
    """Generate provisional candidate problems from clustered signals."""
    records: list[CandidateProblemRecord] = []
    for cluster in clusters:
        if len(cluster.signals) < min_signals:
            continue
        records.append(
            identify_candidate_from_signals(
                cluster.signals,
                title=f"Provisional: {cluster.label}",
                domain=domain,
                cluster_id=cluster.cluster_id,
                similarity_score=cluster.reason.similarity_score,
            )
        )
    return records
