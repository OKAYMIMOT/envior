"""Problem signal discovery and clustering for FRONTIER (PR 2.3)."""

from __future__ import annotations

import re
from enum import StrEnum
from uuid import uuid4

from pydantic import BaseModel, Field

from packages.discovery_contracts.models import EvidenceItem

_STOPWORDS = frozenset(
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
        "have",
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
        "this",
        "these",
        "those",
        "there",
        "their",
        "they",
    }
)

_CATEGORY_PATTERNS: dict[str, tuple[str, ...]] = {
    "recurring_complaint": (
        "complaint",
        "complaints",
        "recurring",
        "repeatedly",
        "frustrated",
        "users report",
        "customers report",
        "keep failing",
        "reported again",
    ),
    "resource_gap": (
        "shortage",
        "lack of",
        "underfunded",
        "insufficient",
        "resource gap",
        "no access",
        "missing",
        "understaffed",
        "capacity gap",
    ),
    "process_failure": (
        "bottleneck",
        "delay",
        "delays",
        "broken",
        "manual",
        "error-prone",
        "timeout",
        "backlog",
        "failed",
        "failure",
        "outage",
    ),
    "unmet_demand": (
        "unmet",
        "waiting list",
        "waitlist",
        "oversubscribed",
        "demand exceeds",
        "unable to find",
        "need for",
        "unserved",
    ),
    "measurable_anomaly": (
        "spike",
        "drop",
        "anomaly",
        "outlier",
        "above baseline",
        "below baseline",
        "surge",
        "doubled",
        "tripled",
        "%",
    ),
}


class SignalCategory(StrEnum):
    """Categories of problem signals detected from approved sources."""

    RECURRING_COMPLAINT = "recurring_complaint"
    RESOURCE_GAP = "resource_gap"
    PROCESS_FAILURE = "process_failure"
    UNMET_DEMAND = "unmet_demand"
    MEASURABLE_ANOMALY = "measurable_anomaly"


class ApprovedSourceRecord(BaseModel):
    """Input source record for problem signal discovery."""

    source_id: str
    title: str = ""
    content: str
    citation_locator: str = "source:line-1"
    approved: bool = True
    quality_score: float = Field(default=0.7, ge=0.0, le=1.0)
    metadata: dict[str, str] = Field(default_factory=dict)


class ProblemSignal(BaseModel):
    """A candidate problem signal with preserved original evidence."""

    signal_id: str = Field(default_factory=lambda: f"sig-{uuid4().hex[:10]}")
    category: SignalCategory
    summary: str
    evidence: EvidenceItem
    keywords: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.7, ge=0.0, le=1.0)


class SignalCluster(BaseModel):
    """A cluster of duplicate or related problem signals."""

    cluster_id: str = Field(default_factory=lambda: f"clu-{uuid4().hex[:10]}")
    category: SignalCategory
    canonical_summary: str
    signals: list[ProblemSignal] = Field(default_factory=list)
    evidence_items: list[EvidenceItem] = Field(default_factory=list)
    source_ids: list[str] = Field(default_factory=list)


class SignalDiscoveryResult(BaseModel):
    """Output of problem signal discovery and clustering."""

    signals: list[ProblemSignal] = Field(default_factory=list)
    clusters: list[SignalCluster] = Field(default_factory=list)
    rejected_unapproved_sources: list[str] = Field(default_factory=list)


def _tokenize(text: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    return [t for t in tokens if len(t) > 2 and t not in _STOPWORDS]


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


class ProblemSignalDiscoverer:
    """Detects problem signals from approved sources and clusters related signals."""

    def __init__(self, similarity_threshold: float = 0.25) -> None:
        self.similarity_threshold = similarity_threshold

    def discover(self, sources: list[ApprovedSourceRecord]) -> SignalDiscoveryResult:
        """Detect signals from approved sources and group duplicate/related signals."""
        signals: list[ProblemSignal] = []
        rejected: list[str] = []

        for source in sources:
            if not source.approved:
                rejected.append(source.source_id)
                continue
            signals.extend(self._extract_signals_from_source(source))

        clusters = self._cluster_signals(signals)
        return SignalDiscoveryResult(
            signals=signals,
            clusters=clusters,
            rejected_unapproved_sources=rejected,
        )

    def _extract_signals_from_source(self, source: ApprovedSourceRecord) -> list[ProblemSignal]:
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", source.content) if s.strip()]
        extracted: list[ProblemSignal] = []

        for idx, sentence in enumerate(sentences, start=1):
            lowered = sentence.lower()
            matched_category: SignalCategory | None = None
            for cat_key, patterns in _CATEGORY_PATTERNS.items():
                if any(pat in lowered for pat in patterns):
                    matched_category = SignalCategory(cat_key)
                    break

            if matched_category is None:
                continue

            locator = (
                f"{source.citation_locator}#s{idx}"
                if len(sentences) > 1
                else source.citation_locator
            )
            evidence = EvidenceItem(
                source_id=source.source_id,
                excerpt=sentence,
                citation_locator=locator,
                quality_score=source.quality_score,
            )
            extracted.append(
                ProblemSignal(
                    category=matched_category,
                    summary=sentence,
                    evidence=evidence,
                    keywords=sorted(set(_tokenize(sentence))),
                    confidence=source.quality_score,
                )
            )
        return extracted

    def _cluster_signals(self, signals: list[ProblemSignal]) -> list[SignalCluster]:
        clusters: list[SignalCluster] = []
        for sig in signals:
            sig_kw = set(sig.keywords)
            placed = False
            for cluster in clusters:
                if cluster.category != sig.category:
                    continue
                rep_kw = set(cluster.signals[0].keywords)
                if _jaccard(sig_kw, rep_kw) >= self.similarity_threshold:
                    cluster.signals.append(sig)
                    cluster.evidence_items.append(sig.evidence)
                    if sig.evidence.source_id not in cluster.source_ids:
                        cluster.source_ids.append(sig.evidence.source_id)
                    placed = True
                    break

            if not placed:
                clusters.append(
                    SignalCluster(
                        category=sig.category,
                        canonical_summary=sig.summary,
                        signals=[sig],
                        evidence_items=[sig.evidence],
                        source_ids=[sig.evidence.source_id],
                    )
                )
        return clusters
