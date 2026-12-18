"""P5-02 — Claim and Evidence Graph Engine.

Makes every research conclusion traceable to source-backed evidence:
- Claim records and 7-stage Discovery claim lifecycle with evidence guards
- Source-to-claim support/challenge/qualify relationships with excerpts & structured facts
- Transparent 6-factor source quality (reusing `packages.evidence.source_quality`)
  and strict source-independence clustering (reusing `packages.discovery_contracts.claim_verification`)
- Calibrated confidence and uncertainty scoring
- Claim-level and cross-claim contradiction detection (never hidden)
- Freshness and expiry evaluation with deterministic `as_of` support
- Traceable ResearchDossier generation where unsupported claims are marked as hypotheses
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from packages.common_models.claim_evidence_graph import (
    ClaimEvaluation,
    ClaimLifecycleStage,
    ClaimLifecycleTransition,
    ClaimRecord,
    ContradictionRecord,
    ContradictionResolutionStatus,
    ContradictionType,
    DossierConclusion,
    EvidenceEdge,
    EvidenceRelation,
    FreshnessStatus,
    FreshnessSweepReport,
    IndependenceCluster,
    ResearchDossier,
    SourceClass,
    SourceNode,
    SourceQualitySummary,
)
from packages.discovery_contracts.claim_verification import (
    Claim as VerificationClaim,
)
from packages.discovery_contracts.claim_verification import (
    ClaimStatus,
    EvidenceItem,
    EvidenceStance,
    verify_claim,
)
from packages.evidence.source_quality import (
    DirectnessLevel,
    FactorLevel,
    SourceAuthorityType,
    SourceQualityInput,
    assess_source_quality,
)

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Structured Pydantic extraction & validation schemas for claims and facts",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "Typed API response contracts for claim-graph endpoints",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Typed payload/record models for evidence and graph nodes",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Agent provenance and handoff metadata contracts",
    },
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Reproducible isolated execution blueprint for research workers",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Notification/alert container blueprint for stale-claim sweeps",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Feature-flag rollout blueprint for graph verification policies",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Idempotent versioned API subsystem pattern for control-plane routes",
    },
}


class ClaimGraphError(Exception):
    """Base error for claim-evidence graph operations."""


class EntityNotFoundError(ClaimGraphError):
    """Raised when a referenced claim or source does not exist."""


class LifecycleTransitionError(ClaimGraphError):
    """Raised when a claim lifecycle transition violates evidence or stage rules."""


_TRACKING_PARAMS = frozenset(
    {
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "fbclid",
        "gclid",
        "ref",
        "source",
    }
)

_SOURCE_CLASS_AUTHORITY_MAP: dict[SourceClass, SourceAuthorityType] = {
    SourceClass.PEER_REVIEWED_RESEARCH: SourceAuthorityType.PEER_REVIEWED,
    SourceClass.STANDARDS_SPEC: SourceAuthorityType.GOVERNMENT_OR_STANDARDS,
    SourceClass.PRIMARY_SOURCE: SourceAuthorityType.INSTITUTIONAL_RESEARCH,
    SourceClass.OFFICIAL_DOCUMENTATION: SourceAuthorityType.INDUSTRY_TECHNICAL,
    SourceClass.VENDOR_CLAIM: SourceAuthorityType.INDUSTRY_TECHNICAL,
    SourceClass.NEWS_JOURNALISM: SourceAuthorityType.NEWS_OR_JOURNALISM,
    SourceClass.COMMUNITY_REPORT: SourceAuthorityType.SOCIAL_OR_FORUM,
    SourceClass.INFERRED_CONCLUSION: SourceAuthorityType.UNKNOWN,
}

_SOURCE_CLASS_DIRECTNESS_MAP: dict[SourceClass, DirectnessLevel] = {
    SourceClass.PRIMARY_SOURCE: DirectnessLevel.PRIMARY,
    SourceClass.PEER_REVIEWED_RESEARCH: DirectnessLevel.PRIMARY,
    SourceClass.STANDARDS_SPEC: DirectnessLevel.PRIMARY,
    SourceClass.OFFICIAL_DOCUMENTATION: DirectnessLevel.PRIMARY,
    SourceClass.VENDOR_CLAIM: DirectnessLevel.SECONDARY,
    SourceClass.NEWS_JOURNALISM: DirectnessLevel.SECONDARY,
    SourceClass.COMMUNITY_REPORT: DirectnessLevel.TERTIARY,
    SourceClass.INFERRED_CONCLUSION: DirectnessLevel.TERTIARY,
}

_SOURCE_CLASS_BASE_WEIGHT: dict[SourceClass, float] = {
    SourceClass.PEER_REVIEWED_RESEARCH: 0.95,
    SourceClass.STANDARDS_SPEC: 0.95,
    SourceClass.PRIMARY_SOURCE: 0.90,
    SourceClass.OFFICIAL_DOCUMENTATION: 0.85,
    SourceClass.NEWS_JOURNALISM: 0.60,
    SourceClass.VENDOR_CLAIM: 0.50,
    SourceClass.COMMUNITY_REPORT: 0.40,
    SourceClass.INFERRED_CONCLUSION: 0.25,
}

_FACTOR_SCORE: dict[FactorLevel, float] = {
    FactorLevel.STRONG: 1.0,
    FactorLevel.ADEQUATE: 0.75,
    FactorLevel.WEAK: 0.45,
    FactorLevel.INSUFFICIENT: 0.25,
    FactorLevel.UNKNOWN: 0.55,
}

# Stages that strictly require linked supporting evidence
_EVIDENCE_REQUIRED_STAGES: frozenset[ClaimLifecycleStage] = frozenset(
    {
        ClaimLifecycleStage.SOURCE_SUPPORTED_FACT,
        ClaimLifecycleStage.TESTED_HYPOTHESIS,
        ClaimLifecycleStage.VERIFIED_FINDING,
        ClaimLifecycleStage.REAL_WORLD_OUTCOME,
    }
)

# Valid directed transitions (forward lifecycle + safe demotion to hypothesis/observation)
_ALLOWED_TRANSITIONS: dict[ClaimLifecycleStage, frozenset[ClaimLifecycleStage]] = {
    ClaimLifecycleStage.OBSERVATION: frozenset(
        {
            ClaimLifecycleStage.SOURCE_SUPPORTED_FACT,
            ClaimLifecycleStage.CANDIDATE_PROBLEM,
            ClaimLifecycleStage.HYPOTHESIS,
        }
    ),
    ClaimLifecycleStage.SOURCE_SUPPORTED_FACT: frozenset(
        {
            ClaimLifecycleStage.CANDIDATE_PROBLEM,
            ClaimLifecycleStage.HYPOTHESIS,
            ClaimLifecycleStage.VERIFIED_FINDING,
            ClaimLifecycleStage.OBSERVATION,
        }
    ),
    ClaimLifecycleStage.CANDIDATE_PROBLEM: frozenset(
        {
            ClaimLifecycleStage.HYPOTHESIS,
            ClaimLifecycleStage.SOURCE_SUPPORTED_FACT,
            ClaimLifecycleStage.OBSERVATION,
        }
    ),
    ClaimLifecycleStage.HYPOTHESIS: frozenset(
        {
            ClaimLifecycleStage.SOURCE_SUPPORTED_FACT,
            ClaimLifecycleStage.TESTED_HYPOTHESIS,
            ClaimLifecycleStage.CANDIDATE_PROBLEM,
            ClaimLifecycleStage.OBSERVATION,
        }
    ),
    ClaimLifecycleStage.TESTED_HYPOTHESIS: frozenset(
        {
            ClaimLifecycleStage.VERIFIED_FINDING,
            ClaimLifecycleStage.HYPOTHESIS,
        }
    ),
    ClaimLifecycleStage.VERIFIED_FINDING: frozenset(
        {
            ClaimLifecycleStage.REAL_WORLD_OUTCOME,
            ClaimLifecycleStage.HYPOTHESIS,
            ClaimLifecycleStage.TESTED_HYPOTHESIS,
        }
    ),
    ClaimLifecycleStage.REAL_WORLD_OUTCOME: frozenset(
        {
            ClaimLifecycleStage.VERIFIED_FINDING,
            ClaimLifecycleStage.HYPOTHESIS,
        }
    ),
}


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def normalize_text_fingerprint(text: str) -> str:
    """Compute a deterministic SHA-256 fingerprint of normalized text for copy detection."""
    cleaned = re.sub(r"[^a-z0-9\s]+", " ", text.lower())
    collapsed = re.sub(r"\s+", " ", cleaned).strip()
    return hashlib.sha256(collapsed.encode("utf-8")).hexdigest()[:16]


def canonicalize_url(url: str) -> str:
    """Normalize a URL by stripping tracking query parameters, fragment, and trailing slash."""
    raw = url.strip()
    parsed = urlparse(raw)
    if not parsed.scheme or not parsed.netloc:
        return raw.lower().rstrip("/")
    filtered_query = [
        (k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if k.lower() not in _TRACKING_PARAMS
    ]
    filtered_query.sort()
    path = parsed.path.rstrip("/") or "/"
    return urlunparse(
        (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            path,
            "",
            urlencode(filtered_query),
            "",
        )
    )


def assess_source_node_quality(
    source: SourceNode,
    *,
    reference_date: datetime | None = None,
) -> SourceQualitySummary:
    """Assess a SourceNode using `packages.evidence.source_quality.assess_source_quality`."""
    ref_dt = _ensure_utc(reference_date or _utcnow())
    authority = (
        source.authority_type
        if source.authority_type != SourceAuthorityType.UNKNOWN
        else _SOURCE_CLASS_AUTHORITY_MAP.get(source.source_class, SourceAuthorityType.UNKNOWN)
    )
    directness = (
        source.directness
        if source.directness != DirectnessLevel.UNKNOWN
        else _SOURCE_CLASS_DIRECTNESS_MAP.get(source.source_class, DirectnessLevel.UNKNOWN)
    )
    pub_date = _ensure_utc(source.published_at).date() if source.published_at else None

    quality_input = SourceQualityInput(
        source_id=source.source_id,
        title=source.title,
        authority_type=authority,
        publisher=source.publisher,
        peer_reviewed=source.peer_reviewed
        or source.source_class == SourceClass.PEER_REVIEWED_RESEARCH,
        methodology_described=source.methodology_described,
        methodology_notes=source.methodology_notes,
        published_date=pub_date,
        coi_status=source.coi_status,
        directness=directness,
        stated_limitations=tuple(source.stated_limitations),
    )
    assessment = assess_source_quality(quality_input, reference_date=ref_dt.date())

    base_weight = _SOURCE_CLASS_BASE_WEIGHT.get(source.source_class, 0.5)
    factor_avg = (
        _FACTOR_SCORE[assessment.authority.level] * 0.30
        + _FACTOR_SCORE[assessment.directness.level] * 0.25
        + _FACTOR_SCORE[assessment.methodology.level] * 0.15
        + _FACTOR_SCORE[assessment.recency.level] * 0.15
        + _FACTOR_SCORE[assessment.conflicts_of_interest.level] * 0.10
        + _FACTOR_SCORE[assessment.limitations.level] * 0.05
    )
    quality_weight = round(max(0.15, min(1.0, 0.55 * base_weight + 0.45 * factor_avg)), 4)

    return SourceQualitySummary(
        authority_level=assessment.authority.level.value,
        methodology_level=assessment.methodology.level.value,
        recency_level=assessment.recency.level.value,
        coi_level=assessment.conflicts_of_interest.level.value,
        directness_level=assessment.directness.level.value,
        limitations_level=assessment.limitations.level.value,
        quality_weight=quality_weight,
        strengths=list(assessment.strengths),
        concerns=list(assessment.concerns),
    )


class ClaimEvidenceGraph:
    """In-memory provenance-aware Claim and Evidence Graph engine."""

    def __init__(self, *, min_independent_corroboration: int = 2) -> None:
        if min_independent_corroboration < 1:
            raise ValueError("min_independent_corroboration must be >= 1")
        self.min_independent_corroboration = min_independent_corroboration
        self._sources: dict[str, SourceNode] = {}
        self._claims: dict[str, ClaimRecord] = {}
        self._edges: dict[str, EvidenceEdge] = {}
        self._claim_edge_ids: dict[str, list[str]] = defaultdict(list)

    # ------------------------------------------------------------------
    # Sources
    # ------------------------------------------------------------------

    def add_source(
        self,
        source: SourceNode,
        *,
        reference_date: datetime | None = None,
    ) -> SourceNode:
        """Register or update a SourceNode with transparent 6-factor quality assessment."""
        quality = assess_source_node_quality(source, reference_date=reference_date)
        enriched = source.model_copy(
            update={
                "quality_summary": quality,
                "captured_at": _ensure_utc(source.captured_at),
                "published_at": _ensure_utc(source.published_at) if source.published_at else None,
                "updated_at": _ensure_utc(source.updated_at) if source.updated_at else None,
            }
        )
        self._sources[enriched.source_id] = enriched
        return enriched

    def get_source(self, source_id: str) -> SourceNode | None:
        return self._sources.get(source_id)

    def list_sources(self) -> list[SourceNode]:
        return list(self._sources.values())

    # ------------------------------------------------------------------
    # Claims & Lifecycle
    # ------------------------------------------------------------------

    def add_claim(self, claim: ClaimRecord) -> ClaimRecord:
        """Register a new claim record.

        Claims without linked supporting evidence cannot start in evidence-gated stages
        and are marked as hypotheses (`is_hypothesis=True`).
        """
        if claim.lifecycle_stage in _EVIDENCE_REQUIRED_STAGES:
            raise LifecycleTransitionError(
                f"Cannot create claim '{claim.claim_id}' directly in stage "
                f"'{claim.lifecycle_stage.value}' without linked supporting evidence."
            )
        normalized = claim.model_copy(
            update={
                "is_hypothesis": True,
                "verification_status": ClaimStatus.UNVERIFIED,
                "confidence": min(claim.confidence, 0.25),
                "uncertainty": max(claim.uncertainty, 0.75),
                "confidence_interval": (0.0, round(min(claim.confidence, 0.25) + 0.25, 4)),
                "uncertainty_reasons": list(
                    dict.fromkeys(
                        [
                            *claim.uncertainty_reasons,
                            "No independent supporting evidence linked; treated as hypothesis.",
                        ]
                    )
                ),
                "created_at": _ensure_utc(claim.created_at),
                "updated_at": _ensure_utc(claim.updated_at),
            }
        )
        self._claims[normalized.claim_id] = normalized
        return normalized

    def get_claim(self, claim_id: str) -> ClaimRecord | None:
        return self._claims.get(claim_id)

    def list_claims(
        self,
        *,
        lifecycle_stage: ClaimLifecycleStage | None = None,
        freshness_status: FreshnessStatus | None = None,
        only_hypotheses: bool = False,
        only_contested: bool = False,
    ) -> list[ClaimRecord]:
        results = list(self._claims.values())
        if lifecycle_stage is not None:
            results = [c for c in results if c.lifecycle_stage == lifecycle_stage]
        if freshness_status is not None:
            results = [c for c in results if c.freshness_status == freshness_status]
        if only_hypotheses:
            results = [c for c in results if c.is_hypothesis]
        if only_contested:
            results = [c for c in results if c.verification_status == ClaimStatus.CONTESTED]
        return results

    def transition_claim(
        self,
        claim_id: str,
        target_stage: ClaimLifecycleStage,
        *,
        actor: str = "envior.claim_graph",
        reason: str = "",
        as_of: datetime | None = None,
    ) -> ClaimRecord:
        """Transition a claim to a new lifecycle stage, enforcing evidence & freshness guards."""
        claim = self._claims.get(claim_id)
        if claim is None:
            raise EntityNotFoundError(f"Claim '{claim_id}' not found.")

        if target_stage == claim.lifecycle_stage:
            return claim

        allowed = _ALLOWED_TRANSITIONS.get(claim.lifecycle_stage, frozenset())
        if target_stage not in allowed:
            raise LifecycleTransitionError(
                f"Invalid transition for claim '{claim_id}': "
                f"'{claim.lifecycle_stage.value}' -> '{target_stage.value}'."
            )

        evaluation = self.evaluate_claim(claim_id, as_of=as_of)

        if target_stage == ClaimLifecycleStage.SOURCE_SUPPORTED_FACT:
            if evaluation.independent_supporting_count < 1:
                raise LifecycleTransitionError(
                    f"Cannot promote claim '{claim_id}' to 'source_supported_fact': "
                    "at least 1 independent supporting evidence source is required."
                )
        elif target_stage == ClaimLifecycleStage.TESTED_HYPOTHESIS:
            if (
                evaluation.independent_supporting_count == 0
                and evaluation.independent_challenging_count == 0
            ):
                raise LifecycleTransitionError(
                    f"Cannot promote claim '{claim_id}' to 'tested_hypothesis': "
                    "linked supporting or challenging evidence is required."
                )
        elif target_stage == ClaimLifecycleStage.VERIFIED_FINDING:
            if evaluation.independent_supporting_count < self.min_independent_corroboration:
                raise LifecycleTransitionError(
                    f"Cannot promote claim '{claim_id}' to 'verified_finding': "
                    f"requires >= {self.min_independent_corroboration} independent supporting "
                    f"sources (found {evaluation.independent_supporting_count})."
                )
            if evaluation.independent_challenging_count > 0:
                raise LifecycleTransitionError(
                    f"Cannot promote claim '{claim_id}' to 'verified_finding': "
                    "unresolved contradicting evidence is present."
                )
            if evaluation.freshness_status == FreshnessStatus.EXPIRED:
                raise LifecycleTransitionError(
                    f"Cannot promote expired claim '{claim_id}' to 'verified_finding'."
                )
        elif target_stage == ClaimLifecycleStage.REAL_WORLD_OUTCOME:
            if evaluation.independent_supporting_count < self.min_independent_corroboration:
                raise LifecycleTransitionError(
                    f"Cannot promote claim '{claim_id}' to 'real_world_outcome': "
                    "insufficient independent supporting evidence."
                )
            if evaluation.freshness_status == FreshnessStatus.EXPIRED:
                raise LifecycleTransitionError(
                    f"Cannot promote expired claim '{claim_id}' to 'real_world_outcome'."
                )

        now = _ensure_utc(as_of or _utcnow())
        transition = ClaimLifecycleTransition(
            from_stage=claim.lifecycle_stage,
            to_stage=target_stage,
            actor=actor,
            reason=reason or f"Transitioned to {target_stage.value}",
            evidence_edge_ids=[e.edge_id for e in evaluation.supporting_edges],
            transitioned_at=now,
        )
        updated = claim.model_copy(
            update={
                "lifecycle_stage": target_stage,
                "is_hypothesis": evaluation.independent_supporting_count == 0
                or target_stage == ClaimLifecycleStage.HYPOTHESIS,
                "updated_at": now,
                "lifecycle_history": [*claim.lifecycle_history, transition],
            }
        )
        self._claims[claim_id] = updated
        return updated

    # ------------------------------------------------------------------
    # Evidence Edges
    # ------------------------------------------------------------------

    def link_evidence(
        self,
        edge: EvidenceEdge,
        *,
        as_of: datetime | None = None,
    ) -> EvidenceEdge:
        """Attach a source-to-claim evidence edge and refresh the claim's evaluation."""
        source = self._sources.get(edge.source_id)
        if source is None:
            raise EntityNotFoundError(f"Source '{edge.source_id}' not found.")
        if edge.claim_id not in self._claims:
            raise EntityNotFoundError(f"Claim '{edge.claim_id}' not found.")

        fingerprint = edge.content_fingerprint or normalize_text_fingerprint(edge.excerpt)
        enriched = edge.model_copy(
            update={
                "origin_group": edge.origin_group or source.origin_group,
                "content_fingerprint": fingerprint,
                "published_at": _ensure_utc(edge.published_at)
                if edge.published_at
                else source.published_at,
                "captured_at": _ensure_utc(edge.captured_at),
            }
        )
        self._edges[enriched.edge_id] = enriched
        self._claim_edge_ids[enriched.claim_id].append(enriched.edge_id)

        # Refresh stored claim metrics
        self.evaluate_claim(enriched.claim_id, as_of=as_of)
        return enriched

    def get_claim_edges(self, claim_id: str) -> list[EvidenceEdge]:
        return [self._edges[eid] for eid in self._claim_edge_ids.get(claim_id, [])]

    # ------------------------------------------------------------------
    # Independence Clustering
    # ------------------------------------------------------------------

    def _cluster_edges_by_independence(
        self,
        edges: Sequence[EvidenceEdge],
        relation: EvidenceRelation,
    ) -> tuple[list[IndependenceCluster], dict[str, str]]:
        """Group edges into independent origin clusters.

        Repeated copies sharing an origin_group, source_id, canonical URL, or
        normalized content fingerprint are collapsed into one cluster so repetition
        is never treated as independent corroboration.
        """
        clusters: list[dict[str, object]] = []
        edge_to_cluster_key: dict[str, str] = {}

        for edge in edges:
            source = self._sources.get(edge.source_id)
            origin_key = (
                edge.origin_group.strip().lower()
                if edge.origin_group
                else (
                    source.origin_group.strip().lower()
                    if source and source.origin_group
                    else None
                )
            )
            url_key = canonicalize_url(source.url) if source else edge.source_id.lower()
            source_fp = source.content_fingerprint if source and source.content_fingerprint else None
            edge_fp = edge.content_fingerprint or normalize_text_fingerprint(edge.excerpt)

            weight = (
                source.quality_summary.quality_weight
                if source and source.quality_summary
                else 0.5
            ) * edge.strength

            matched_cluster: dict[str, object] | None = None
            match_reason = "distinct_origin"
            for cluster in clusters:
                if origin_key and origin_key in cluster["origins"]:  # type: ignore[operator]
                    matched_cluster = cluster
                    match_reason = f"shared_origin_group:{origin_key}"
                    break
                if edge.source_id in cluster["source_ids"]:  # type: ignore[operator]
                    matched_cluster = cluster
                    match_reason = f"same_source:{edge.source_id}"
                    break
                if url_key in cluster["urls"]:  # type: ignore[operator]
                    matched_cluster = cluster
                    match_reason = f"same_canonical_url:{url_key}"
                    break
                fingerprints = cluster["fingerprints"]
                if isinstance(fingerprints, set) and (
                    edge_fp in fingerprints or (source_fp and source_fp in fingerprints)
                ):
                    matched_cluster = cluster
                    match_reason = f"duplicate_content_fingerprint:{edge_fp}"
                    break

            if matched_cluster is None:
                cluster_key = origin_key or f"origin_{len(clusters) + 1}_{edge_fp[:8]}"
                matched_cluster = {
                    "cluster_key": cluster_key,
                    "reason": match_reason,
                    "origins": {origin_key} if origin_key else set(),
                    "source_ids": [edge.source_id],
                    "urls": {url_key},
                    "fingerprints": {fp for fp in (edge_fp, source_fp) if fp},
                    "edge_ids": [edge.edge_id],
                    "effective_weight": round(min(1.0, max(0.0, weight)), 4),
                }
                clusters.append(matched_cluster)
            else:
                if origin_key:
                    matched_cluster["origins"].add(origin_key)  # type: ignore[attr-defined]
                if edge.source_id not in matched_cluster["source_ids"]:  # type: ignore[operator]
                    matched_cluster["source_ids"].append(edge.source_id)  # type: ignore[attr-defined]
                matched_cluster["urls"].add(url_key)  # type: ignore[attr-defined]
                matched_cluster["fingerprints"].add(edge_fp)  # type: ignore[attr-defined]
                if source_fp:
                    matched_cluster["fingerprints"].add(source_fp)  # type: ignore[attr-defined]
                matched_cluster["edge_ids"].append(edge.edge_id)  # type: ignore[attr-defined]
                matched_cluster["reason"] = match_reason
                # Best quality copy represents the cluster, never summed across copies
                matched_cluster["effective_weight"] = max(
                    float(matched_cluster["effective_weight"]),  # type: ignore[arg-type]
                    round(min(1.0, max(0.0, weight)), 4),
                )

            edge_to_cluster_key[edge.edge_id] = str(matched_cluster["cluster_key"])

        result_clusters = [
            IndependenceCluster(
                cluster_key=str(c["cluster_key"]),
                reason=str(c["reason"]),
                relation=relation,
                edge_ids=[str(e) for e in c["edge_ids"]] if isinstance(c["edge_ids"], list) else [],
                source_ids=[str(s) for s in c["source_ids"]]
                if isinstance(c["source_ids"], list)
                else [],
                effective_weight=float(c["effective_weight"]),  # type: ignore[arg-type]
            )
            for c in clusters
        ]
        return result_clusters, edge_to_cluster_key

    # ------------------------------------------------------------------
    # Freshness & Expiry
    # ------------------------------------------------------------------

    def _evaluate_freshness(
        self,
        claim: ClaimRecord,
        supporting_edges: Sequence[EvidenceEdge],
        *,
        as_of: datetime,
    ) -> tuple[FreshnessStatus, list[str]]:
        notes: list[str] = []
        policy = claim.freshness_policy

        if policy.expires_at is not None:
            exp = _ensure_utc(policy.expires_at)
            if as_of >= exp:
                notes.append(f"Claim passed explicit expiry timestamp {exp.isoformat()}.")
                return FreshnessStatus.EXPIRED, notes

        # Determine effective reference timestamp: latest supporting source publication/capture
        timestamps: list[datetime] = []
        for edge in supporting_edges:
            if edge.published_at is not None:
                timestamps.append(_ensure_utc(edge.published_at))
            else:
                timestamps.append(_ensure_utc(edge.captured_at))
        if not timestamps:
            timestamps.append(_ensure_utc(claim.updated_at))

        newest_ts = max(timestamps)
        age_days = max(0, (as_of - newest_ts).days)

        if age_days >= policy.ttl_days:
            notes.append(
                f"Evidence age ({age_days} days) reached/exceeded TTL ({policy.ttl_days} days)."
            )
            return FreshnessStatus.EXPIRED, notes
        if age_days >= policy.review_after_days:
            notes.append(
                f"Evidence age ({age_days} days) exceeded review window "
                f"({policy.review_after_days} days); revalidation recommended."
            )
            return FreshnessStatus.STALE, notes
        if age_days >= int(policy.review_after_days * 0.8):
            notes.append(
                f"Evidence age ({age_days} days) is approaching review window "
                f"({policy.review_after_days} days)."
            )
            return FreshnessStatus.EXPIRING_SOON, notes

        return FreshnessStatus.FRESH, notes

    def sweep_freshness(self, *, as_of: datetime | None = None) -> FreshnessSweepReport:
        """Evaluate freshness and expiry across all claims in the graph."""
        now = _ensure_utc(as_of or _utcnow())
        fresh = expiring = stale = expired = 0
        stale_ids: list[str] = []
        expired_ids: list[str] = []

        for claim_id in list(self._claims.keys()):
            ev = self.evaluate_claim(claim_id, as_of=now)
            if ev.freshness_status == FreshnessStatus.FRESH:
                fresh += 1
            elif ev.freshness_status == FreshnessStatus.EXPIRING_SOON:
                expiring += 1
            elif ev.freshness_status == FreshnessStatus.STALE:
                stale += 1
                stale_ids.append(claim_id)
            else:
                expired += 1
                expired_ids.append(claim_id)

        return FreshnessSweepReport(
            evaluated_at=now,
            total_claims=len(self._claims),
            fresh_count=fresh,
            expiring_soon_count=expiring,
            stale_count=stale,
            expired_count=expired,
            stale_claim_ids=stale_ids,
            expired_claim_ids=expired_ids,
        )

    # ------------------------------------------------------------------
    # Contradiction Detection
    # ------------------------------------------------------------------

    def detect_contradictions(
        self,
        claim_ids: Sequence[str] | None = None,
        *,
        as_of: datetime | None = None,
    ) -> list[ContradictionRecord]:
        """Detect both source-level challenges on claims and cross-claim structured fact conflicts."""
        now = _ensure_utc(as_of or _utcnow())
        target_ids = list(claim_ids) if claim_ids is not None else list(self._claims.keys())
        contradictions: list[ContradictionRecord] = []

        # 1. Source-level contradictions (claim has both supporting and challenging edges)
        for cid in target_ids:
            if cid not in self._claims:
                continue
            edges = self.get_claim_edges(cid)
            sup = [e for e in edges if e.relation == EvidenceRelation.SUPPORTS]
            chl = [e for e in edges if e.relation == EvidenceRelation.CHALLENGES]
            if sup and chl:
                sup_clusters, _ = self._cluster_edges_by_independence(
                    sup, EvidenceRelation.SUPPORTS
                )
                chl_clusters, _ = self._cluster_edges_by_independence(
                    chl, EvidenceRelation.CHALLENGES
                )
                contradictions.append(
                    ContradictionRecord(
                        contradiction_type=ContradictionType.SOURCE_CHALLENGE,
                        claim_ids=[cid],
                        supporting_edge_ids=[e.edge_id for e in sup],
                        challenging_edge_ids=[e.edge_id for e in chl],
                        summary=(
                            f"Claim '{cid}' has conflicting evidence: "
                            f"{len(sup_clusters)} independent supporting origin(s) vs "
                            f"{len(chl_clusters)} independent challenging origin(s)."
                        ),
                        resolution_status=ContradictionResolutionStatus.UNRESOLVED,
                        detected_at=now,
                    )
                )

        # 2. Cross-claim contradictions via StructuredFacts with same (subject, predicate)
        fact_index: dict[tuple[str, str], list[tuple[str, str, str]]] = defaultdict(list)
        for cid in target_ids:
            if cid not in self._claims:
                continue
            for edge in self.get_claim_edges(cid):
                if edge.relation != EvidenceRelation.SUPPORTS:
                    continue
                for fact in edge.structured_facts:
                    key = (fact.subject.strip().lower(), fact.predicate.strip().lower())
                    val = f"{fact.value.strip()} {fact.unit.strip()}".strip()
                    fact_index[key].append((cid, edge.edge_id, val))

        for (subject, predicate), entries in fact_index.items():
            distinct_values = {v.lower(): v for _, _, v in entries}
            distinct_claims = list(dict.fromkeys(cid for cid, _, _ in entries))
            if len(distinct_values) > 1 and len(distinct_claims) > 1:
                contradictions.append(
                    ContradictionRecord(
                        contradiction_type=ContradictionType.CROSS_CLAIM_CONFLICT,
                        claim_ids=distinct_claims,
                        supporting_edge_ids=[eid for _, eid, _ in entries],
                        subject=subject,
                        predicate=predicate,
                        conflicting_values=list(distinct_values.values()),
                        summary=(
                            f"Cross-claim conflict on ({subject}, {predicate}): "
                            f"claims {distinct_claims} assert conflicting values "
                            f"{list(distinct_values.values())}."
                        ),
                        resolution_status=ContradictionResolutionStatus.UNRESOLVED,
                        detected_at=now,
                    )
                )

        return contradictions

    # ------------------------------------------------------------------
    # Claim Evaluation (Independence + Confidence + Contradictions + Freshness)
    # ------------------------------------------------------------------

    def evaluate_claim(
        self,
        claim_id: str,
        *,
        as_of: datetime | None = None,
    ) -> ClaimEvaluation:
        """Compute full traceable evaluation of a claim and persist updated metrics."""
        claim = self._claims.get(claim_id)
        if claim is None:
            raise EntityNotFoundError(f"Claim '{claim_id}' not found.")

        now = _ensure_utc(as_of or _utcnow())
        edges = self.get_claim_edges(claim_id)
        supporting = [e for e in edges if e.relation == EvidenceRelation.SUPPORTS]
        challenging = [e for e in edges if e.relation == EvidenceRelation.CHALLENGES]
        qualifying = [e for e in edges if e.relation == EvidenceRelation.QUALIFIES]

        sup_clusters, sup_map = self._cluster_edges_by_independence(
            supporting, EvidenceRelation.SUPPORTS
        )
        chl_clusters, chl_map = self._cluster_edges_by_independence(
            challenging, EvidenceRelation.CHALLENGES
        )

        # Reuse packages.discovery_contracts.claim_verification.verify_claim
        verif_items: list[EvidenceItem] = []
        for e in supporting:
            verif_items.append(
                EvidenceItem(
                    evidence_id=e.edge_id,
                    source_id=e.source_id,
                    stance=EvidenceStance.CORROBORATING,
                    summary=e.excerpt[:200],
                    origin_group=sup_map[e.edge_id],
                    confidence=e.strength,
                )
            )
        for e in challenging:
            verif_items.append(
                EvidenceItem(
                    evidence_id=e.edge_id,
                    source_id=e.source_id,
                    stance=EvidenceStance.CONTRADICTING,
                    summary=e.excerpt[:200],
                    origin_group=chl_map[e.edge_id],
                    confidence=e.strength,
                )
            )

        verif_result = verify_claim(
            VerificationClaim(
                claim_id=claim.claim_id,
                statement=claim.statement,
                evidence=verif_items,
            ),
            min_independent_corroboration=self.min_independent_corroboration,
        )

        freshness_status, freshness_notes = self._evaluate_freshness(
            claim, supporting, as_of=now
        )

        # Compute calibrated confidence & uncertainty
        uncertainty_reasons: list[str] = []
        ind_sup = len(sup_clusters)
        ind_chl = len(chl_clusters)
        dup_collapsed = verif_result.repeated_sources_ignored

        if dup_collapsed > 0:
            uncertainty_reasons.append(
                f"Collapsed {dup_collapsed} repeated/syndicated source copy(ies); "
                "repetition is not counted as independent corroboration."
            )

        if ind_sup == 0 and ind_chl == 0:
            confidence = 0.20
            uncertainty = 0.80
            uncertainty_reasons.append(
                "No independent supporting evidence linked; treated as hypothesis."
            )
        elif ind_sup == 0 and ind_chl > 0:
            confidence = 0.05
            uncertainty = 0.25 if ind_chl >= 2 else 0.45
            uncertainty_reasons.append(
                f"Refuted by {ind_chl} independent challenging origin(s) with no support."
            )
        else:
            # Diminishing-returns aggregation over independent supporting clusters
            residual = 1.0
            for cluster in sup_clusters:
                residual *= 1.0 - 0.58 * cluster.effective_weight
            raw_support = 1.0 - residual

            if ind_sup == 1:
                uncertainty_reasons.append(
                    "Supported by only 1 independent origin; additional corroboration needed."
                )

            if ind_chl > 0:
                chl_weight = sum(c.effective_weight for c in chl_clusters)
                sup_weight = sum(c.effective_weight for c in sup_clusters) or 1.0
                conflict_ratio = chl_weight / (sup_weight + chl_weight)
                confidence = min(0.55, raw_support * (1.0 - 0.65 * conflict_ratio))
                uncertainty = min(0.95, 0.45 + 0.45 * conflict_ratio)
                uncertainty_reasons.append(
                    f"Contested by {ind_chl} independent challenging origin(s)."
                )
            else:
                confidence = raw_support
                uncertainty = max(0.08, 1.0 - confidence)

        # Freshness decay
        if freshness_status == FreshnessStatus.STALE:
            confidence *= 0.80
            uncertainty = min(0.95, uncertainty + 0.15)
            uncertainty_reasons.extend(freshness_notes)
        elif freshness_status == FreshnessStatus.EXPIRED:
            confidence *= 0.55
            uncertainty = min(0.98, uncertainty + 0.30)
            uncertainty_reasons.extend(freshness_notes)
        elif freshness_status == FreshnessStatus.EXPIRING_SOON:
            uncertainty_reasons.extend(freshness_notes)

        confidence = round(max(0.0, min(1.0, confidence)), 4)
        uncertainty = round(max(0.0, min(1.0, uncertainty)), 4)
        half_band = uncertainty / 2.0
        ci = (
            round(max(0.0, confidence - half_band), 4),
            round(min(1.0, confidence + half_band), 4),
        )

        # Unsupported claims are always marked as hypotheses
        is_hypothesis = ind_sup == 0 or claim.lifecycle_stage == ClaimLifecycleStage.HYPOTHESIS

        # Contradictions involving this claim
        all_contradictions = self.detect_contradictions(as_of=now)
        claim_contradictions = [c for c in all_contradictions if claim_id in c.claim_ids]

        # Persist updated metrics on the stored claim record
        updated_claim = claim.model_copy(
            update={
                "verification_status": verif_result.status,
                "is_hypothesis": is_hypothesis,
                "confidence": confidence,
                "uncertainty": uncertainty,
                "confidence_interval": ci,
                "uncertainty_reasons": uncertainty_reasons,
                "freshness_status": freshness_status,
            }
        )
        self._claims[claim_id] = updated_claim

        return ClaimEvaluation(
            claim=updated_claim,
            raw_supporting_count=len(supporting),
            independent_supporting_count=ind_sup,
            raw_challenging_count=len(challenging),
            independent_challenging_count=ind_chl,
            duplicate_sources_collapsed=dup_collapsed,
            supporting_edges=supporting,
            challenging_edges=challenging,
            qualifying_edges=qualifying,
            independence_clusters=[*sup_clusters, *chl_clusters],
            contradictions=claim_contradictions,
            freshness_status=freshness_status,
            freshness_notes=freshness_notes,
            confidence=confidence,
            uncertainty=uncertainty,
            confidence_interval=ci,
            uncertainty_reasons=uncertainty_reasons,
            verification_status=verif_result.status,
            is_hypothesis=is_hypothesis,
        )

    # ------------------------------------------------------------------
    # Traceable Research Dossier
    # ------------------------------------------------------------------

    def build_research_dossier(
        self,
        *,
        title: str,
        research_question: str,
        claim_ids: Sequence[str] | None = None,
        as_of: datetime | None = None,
    ) -> ResearchDossier:
        """Build a traceable ResearchDossier from the claim-evidence graph.

        Guarantees:
        - Every factual conclusion links to at least one supporting evidence edge & source URL.
        - Unsupported conclusions are separated and marked as hypotheses.
        - All conflicting evidence and contradictions are surfaced, never hidden.
        - Repeated source copies are collapsed and transparently reported.
        """
        now = _ensure_utc(as_of or _utcnow())
        target_ids = list(claim_ids) if claim_ids is not None else list(self._claims.keys())

        factual_conclusions: list[DossierConclusion] = []
        hypotheses: list[DossierConclusion] = []
        stale_or_expired: list[str] = []
        referenced_sources: set[str] = set()
        total_duplicates_collapsed = 0

        all_contradictions = self.detect_contradictions(target_ids, as_of=now)

        for cid in target_ids:
            if cid not in self._claims:
                raise EntityNotFoundError(f"Claim '{cid}' not found.")
            ev = self.evaluate_claim(cid, as_of=now)
            total_duplicates_collapsed += ev.duplicate_sources_collapsed

            sup_ids = [e.edge_id for e in ev.supporting_edges]
            chl_ids = [e.edge_id for e in ev.challenging_edges]
            urls: list[str] = []
            for edge in [*ev.supporting_edges, *ev.challenging_edges]:
                referenced_sources.add(edge.source_id)
                src = self._sources.get(edge.source_id)
                if src and src.url not in urls:
                    urls.append(src.url)

            cid_contradictions = [
                c.contradiction_id for c in all_contradictions if cid in c.claim_ids
            ]

            if ev.freshness_status in (FreshnessStatus.STALE, FreshnessStatus.EXPIRED):
                stale_or_expired.append(cid)

            has_supporting_evidence = ev.independent_supporting_count > 0 and len(sup_ids) > 0
            conclusion = DossierConclusion(
                claim_id=cid,
                statement=ev.claim.statement,
                conclusion_type="factual" if has_supporting_evidence else "hypothesis",
                lifecycle_stage=(
                    ev.claim.lifecycle_stage
                    if has_supporting_evidence
                    else ClaimLifecycleStage.HYPOTHESIS
                ),
                verification_status=ev.verification_status,
                confidence=ev.confidence,
                uncertainty=ev.uncertainty,
                freshness_status=ev.freshness_status,
                independent_supporting_count=ev.independent_supporting_count,
                independent_challenging_count=ev.independent_challenging_count,
                duplicate_sources_collapsed=ev.duplicate_sources_collapsed,
                supporting_evidence_ids=sup_ids,
                challenging_evidence_ids=chl_ids,
                source_urls=urls,
                contradiction_ids=cid_contradictions,
                uncertainty_reasons=ev.uncertainty_reasons,
            )

            if has_supporting_evidence:
                factual_conclusions.append(conclusion)
            else:
                hypotheses.append(conclusion)

        traceability_passed = all(
            len(c.supporting_evidence_ids) > 0 for c in factual_conclusions
        )

        summary = (
            f"Dossier '{title}': {len(factual_conclusions)} evidence-backed factual conclusion(s), "
            f"{len(hypotheses)} unsupported hypothesis(es), "
            f"{len(all_contradictions)} contradiction(s) surfaced, "
            f"{len(stale_or_expired)} stale/expired claim(s), "
            f"{total_duplicates_collapsed} duplicate source copy(ies) collapsed."
        )

        return ResearchDossier(
            title=title,
            research_question=research_question,
            generated_at=now,
            factual_conclusions=factual_conclusions,
            hypotheses=hypotheses,
            contradictions=all_contradictions,
            stale_or_expired_claim_ids=stale_or_expired,
            total_sources_referenced=len(referenced_sources),
            total_duplicate_sources_collapsed=total_duplicates_collapsed,
            traceability_passed=traceability_passed,
            summary=summary,
        )
