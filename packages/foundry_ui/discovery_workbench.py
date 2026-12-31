"""UI-18 — Discovery Workbench engine and Stitch-ready HTML renderer.

Implements Section 8.4 of the ENVIOR UI/UX Master Specification:
- Opportunity/problem statement & research questions/hypotheses
- Source collection, freshness, credibility/provenance, and live vs simulated separation
- Evidence extraction, claim mapping, independent corroboration, and contradictory evidence
- Grounded market/technical feasibility (rejects synthetic values without source refs)
- Explicit unknowns, evidence-bounded confidence, research history, and exportable reports
- Real handoff into Project Brief Studio (UI-07) and sync with Intelligence Environment (UI-14)
"""

from __future__ import annotations

from datetime import UTC, datetime
from html import escape
from typing import Any
from urllib.parse import urlparse

from packages.common_models.discovery_workbench import (
    AddClaimRequest,
    AddDiscoverySourceRequest,
    AddResearchQuestionRequest,
    AddUnknownRequest,
    BriefHandoffRequest,
    BriefHandoffResponse,
    ClaimSupportState,
    CreateOpportunityRequest,
    DiscoveryClaim,
    DiscoveryOpportunity,
    DiscoverySourceRecord,
    DiscoveryWorkbenchKPIs,
    DiscoveryWorkbenchState,
    EvidenceClaimMapping,
    ExportDiscoveryReportResponse,
    FeasibilityStatus,
    HandoffReadinessStatus,
    MapEvidenceRequest,
    ResearchHistoryEvent,
    ResearchQuestion,
    SourceFreshness,
    UpdateFeasibilityRequest,
)
from packages.common_models.intelligence_environment import (
    DiscoverySourceMode,
    DiscoverySummary,
    IntelligenceExperienceMode,
)
from packages.common_models.opportunity_validation import (
    REAL_WORLD_EVIDENCE_TYPES,
    EvidencePolarity,
    FindingStatus,
)
from packages.common_models.project_brief_studio import (
    BriefAttachment,
    BriefInputs,
    CreateBriefRequest,
)

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Structured discovery extraction container packaging",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Typed opportunity, hypothesis, source, and claim Pydantic v2 contracts",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI control-plane routes for Discovery Workbench & brief handoff",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Discovery report export & handoff notification blueprint",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Multi-agent research orchestration & handoff provenance metadata",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Evidence corpus indexing & independent corroboration lookup models",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Reversible feature-flag rollout for Discovery Workbench UI",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Idempotent handoff & mutation contract discipline",
    },
}

_PLACEHOLDER_DOMAINS: frozenset[str] = frozenset(
    {
        "example.com",
        "example.org",
        "example.net",
        "localhost",
        "127.0.0.1",
        "placeholder.local",
        "fake.test",
        "test.invalid",
        "dummy.local",
    }
)
_PLACEHOLDER_SUFFIXES: tuple[str, ...] = (".example", ".invalid", ".test", ".local")


class DiscoveryWorkbenchNotFoundError(KeyError):
    """Raised when an opportunity, source, question, or claim is not found."""


class DiscoveryWorkbenchValidationError(ValueError):
    """Raised when a truthfulness, provenance, or handoff invariant is violated."""


def _utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


def _parse_iso_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed
    except ValueError:
        return None


def _compute_freshness(published_at: str | None, collected_at: str) -> SourceFreshness:
    """Compute truthful source freshness from timestamp age."""
    ref_dt = _parse_iso_dt(published_at) or _parse_iso_dt(collected_at)
    if ref_dt is None:
        return SourceFreshness.UNKNOWN
    age_days = (datetime.now(UTC) - ref_dt).total_seconds() / 86400.0
    if age_days <= 30:
        return SourceFreshness.FRESH
    if age_days <= 180:
        return SourceFreshness.AGING
    return SourceFreshness.STALE


def _extract_and_validate_domain(url: str, source_mode: DiscoverySourceMode) -> str:
    """Extract normalized domain and block placeholder/fabricated URLs for live research."""
    cleaned = url.strip()
    if source_mode == DiscoverySourceMode.LIVE:
        if not cleaned:
            raise DiscoveryWorkbenchValidationError(
                "Live research sources require a valid http(s) source_url."
            )
        parsed = urlparse(cleaned)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise DiscoveryWorkbenchValidationError(
                "Live research sources require a valid http(s) URL with a real host."
            )
        domain = (parsed.hostname or "").lower().strip(".")
        if domain in _PLACEHOLDER_DOMAINS or any(
            domain.endswith(suffix) for suffix in _PLACEHOLDER_SUFFIXES
        ):
            raise DiscoveryWorkbenchValidationError(
                f"Placeholder or fabricated domain '{domain}' is not allowed for LIVE research. "
                "Mark the source as 'simulated' instead."
            )
        return domain

    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    return (parsed.hostname or "").lower().strip(".")


class DiscoveryWorkbenchEngine:
    """Authoritative in-process engine for UI-18 Discovery Workbench."""

    def __init__(self) -> None:
        self._opportunities: dict[str, DiscoveryOpportunity] = {}

    def _get_or_raise(self, opportunity_id: str) -> DiscoveryOpportunity:
        opp = self._opportunities.get(opportunity_id)
        if opp is None:
            raise DiscoveryWorkbenchNotFoundError(
                f"Discovery opportunity '{opportunity_id}' not found."
            )
        return opp

    def _record_event(
        self,
        opp: DiscoveryOpportunity,
        *,
        event_type: str,
        summary: str,
        actor: str = "researcher",
        metadata: dict[str, Any] | None = None,
    ) -> None:
        opp.history.append(
            ResearchHistoryEvent(
                event_type=event_type,
                summary=summary,
                actor=actor,
                metadata=metadata or {},
            )
        )
        opp.updated_at = _utcnow_iso()

    def _recompute_opportunity_metrics(self, opp: DiscoveryOpportunity) -> None:
        """Deterministically recompute corroboration, source_mode, confidence, and handoff readiness."""
        sources_by_id = {s.source_id: s for s in opp.sources}
        live_sources = [s for s in opp.sources if s.source_mode == DiscoverySourceMode.LIVE]
        sim_sources = [s for s in opp.sources if s.source_mode == DiscoverySourceMode.SIMULATED]

        opp.contains_simulated_data = bool(sim_sources)
        if live_sources:
            opp.source_mode = DiscoverySourceMode.LIVE
        elif sim_sources:
            opp.source_mode = DiscoverySourceMode.SIMULATED
        else:
            opp.source_mode = DiscoverySourceMode.UNVERIFIED

        # Recompute each claim's corroboration and contradiction status
        corroborated_count = 0
        single_source_live_count = 0
        contested_or_contradicted_count = 0
        any_real_world = False

        for claim in opp.claims:
            supporting_live_keys: set[str] = set()
            supporting_sim_count = 0
            contradicting_count = 0
            real_world_found = False

            for ev in claim.evidence:
                src = sources_by_id.get(ev.source_id)
                ev.source_mode = src.source_mode if src else ev.source_mode
                ev.is_real_world_validation = ev.evidence_type in REAL_WORLD_EVIDENCE_TYPES
                if ev.is_real_world_validation and ev.source_mode == DiscoverySourceMode.LIVE:
                    real_world_found = True

                if ev.polarity == EvidencePolarity.CONTRADICTING:
                    contradicting_count += 1
                elif ev.polarity == EvidencePolarity.SUPPORTING:
                    if ev.source_mode == DiscoverySourceMode.LIVE:
                        key = src.source_domain if src and src.source_domain else ev.source_id
                        supporting_live_keys.add(key)
                    elif ev.source_mode == DiscoverySourceMode.SIMULATED:
                        supporting_sim_count += 1

            claim.independent_live_sources = len(supporting_live_keys)
            claim.contradicting_evidence_count = contradicting_count
            claim.has_real_world_evidence = real_world_found
            if real_world_found:
                any_real_world = True

            if contradicting_count > 0 and (
                len(supporting_live_keys) > 0 or supporting_sim_count > 0
            ):
                claim.support_state = ClaimSupportState.CONTESTED
                contested_or_contradicted_count += 1
            elif contradicting_count > 0:
                claim.support_state = ClaimSupportState.CONTRADICTED
                contested_or_contradicted_count += 1
            elif len(supporting_live_keys) >= 2:
                claim.support_state = ClaimSupportState.CORROBORATED
                corroborated_count += 1
            elif len(supporting_live_keys) == 1:
                claim.support_state = ClaimSupportState.SINGLE_SOURCE
                single_source_live_count += 1
            elif supporting_sim_count > 0:
                claim.support_state = ClaimSupportState.SIMULATED_ONLY
            else:
                claim.support_state = ClaimSupportState.UNSUPPORTED

        # Evidence-bounded confidence (never fixed or invented without live evidence)
        if not live_sources or (corroborated_count == 0 and single_source_live_count == 0):
            opp.confidence = None
            if sim_sources and not live_sources:
                opp.confidence_rationale = (
                    "Confidence withheld: opportunity contains only SIMULATED sources."
                )
            else:
                opp.confidence_rationale = (
                    "Not evaluated — add live corroborating evidence before assigning confidence."
                )
        else:
            if any_real_world and corroborated_count > 0:
                base = 0.85
                basis = "live corroborated claims backed by real-world validation"
            elif corroborated_count > 0:
                base = 0.72
                basis = "independent live multi-source desk corroboration"
            else:
                base = 0.48
                basis = "single-source live evidence (requires independent corroboration)"

            penalty = min(0.35, contested_or_contradicted_count * 0.15 + len(opp.unknowns) * 0.03)
            opp.confidence = round(max(0.10, base - penalty), 2)
            opp.confidence_rationale = (
                f"Evidence-bounded ({opp.confidence:.2f}) from {basis}; "
                f"{contested_or_contradicted_count} contested/contradicted claim(s), "
                f"{len(opp.unknowns)} open unknown(s)."
            )

        # Update lifecycle status truthfully
        if (
            contested_or_contradicted_count > 0
            and corroborated_count == 0
            and single_source_live_count == 0
        ):
            opp.status = FindingStatus.FALSIFIED
        elif any_real_world and corroborated_count > 0 and contested_or_contradicted_count == 0:
            opp.status = FindingStatus.VERIFIED_FINDING
        elif corroborated_count > 0 or single_source_live_count > 0:
            opp.status = FindingStatus.DESK_VALIDATED
        else:
            opp.status = FindingStatus.HYPOTHESIS

        # Compute Project Brief Studio handoff readiness
        blockers: list[str] = []
        if opp.linked_brief_id:
            opp.handoff_readiness = HandoffReadinessStatus.HANDED_OFF
            opp.handoff_blockers = []
            return

        if not live_sources:
            blockers.append(
                "No LIVE sources recorded; simulated or unverified opportunities cannot hand off as validated."
            )
            opp.handoff_readiness = HandoffReadinessStatus.BLOCKED_SIMULATED_ONLY
        elif contested_or_contradicted_count > 0:
            blockers.append(
                f"{contested_or_contradicted_count} claim(s) have unresolved contradictory evidence."
            )
            opp.handoff_readiness = HandoffReadinessStatus.BLOCKED_UNRESOLVED_CONTRADICTIONS
        elif corroborated_count == 0 and single_source_live_count == 0:
            blockers.append(
                "At least one claim supported by live evidence is required before handoff."
            )
            opp.handoff_readiness = HandoffReadinessStatus.BLOCKED_INSUFFICIENT_EVIDENCE
        else:
            opp.handoff_readiness = HandoffReadinessStatus.READY

        opp.handoff_blockers = blockers

    # ------------------------------------------------------------------
    # CRUD & Research Operations
    # ------------------------------------------------------------------

    def create_opportunity(self, payload: CreateOpportunityRequest) -> DiscoveryOpportunity:
        """Create a new Discovery Workbench opportunity record."""
        opp = DiscoveryOpportunity(
            title=payload.title.strip(),
            problem_statement=payload.problem_statement.strip(),
            target_segment=payload.target_segment.strip(),
            project_id=payload.project_id,
            unknowns=[u.strip() for u in payload.unknowns if u.strip()],
        )
        self._recompute_opportunity_metrics(opp)
        self._record_event(
            opp,
            event_type="opportunity_created",
            summary=f"Created opportunity '{opp.title}'.",
            actor=payload.actor,
        )
        self._opportunities[opp.opportunity_id] = opp
        return opp

    def get_opportunity(self, opportunity_id: str) -> DiscoveryOpportunity:
        """Return a single opportunity by ID."""
        return self._get_or_raise(opportunity_id)

    def list_opportunities(
        self,
        *,
        project_id: str | None = None,
        include_simulated: bool = True,
        query: str = "",
    ) -> list[DiscoveryOpportunity]:
        """List opportunities with explicit live vs simulated filtering."""
        needle = query.strip().lower()
        results: list[DiscoveryOpportunity] = []
        for opp in self._opportunities.values():
            if project_id and opp.project_id != project_id:
                continue
            if not include_simulated and opp.source_mode == DiscoverySourceMode.SIMULATED:
                continue
            if needle:
                haystack = " ".join(
                    [
                        opp.opportunity_id,
                        opp.title,
                        opp.problem_statement,
                        opp.target_segment,
                        *[q.question for q in opp.research_questions],
                        *[c.statement for c in opp.claims],
                    ]
                ).lower()
                if needle not in haystack:
                    continue
            results.append(opp)
        return sorted(results, key=lambda o: o.updated_at, reverse=True)

    def add_research_question(
        self, opportunity_id: str, payload: AddResearchQuestionRequest
    ) -> ResearchQuestion:
        """Add a research question / falsifiable hypothesis to an opportunity."""
        opp = self._get_or_raise(opportunity_id)
        rq = ResearchQuestion(
            question=payload.question.strip(),
            hypothesis=payload.hypothesis.strip(),
            falsification_criteria=payload.falsification_criteria.strip(),
        )
        opp.research_questions.append(rq)
        self._record_event(
            opp,
            event_type="research_question_added",
            summary=f"Added research question '{rq.question[:80]}'.",
            actor=payload.actor,
            metadata={"question_id": rq.question_id},
        )
        return rq

    def add_source(
        self, opportunity_id: str, payload: AddDiscoverySourceRequest
    ) -> DiscoverySourceRecord:
        """Attach a provenance-bearing source with live-domain anti-fabrication validation."""
        opp = self._get_or_raise(opportunity_id)
        domain = _extract_and_validate_domain(payload.source_url, payload.source_mode)
        collected_at = _utcnow_iso()
        freshness = _compute_freshness(payload.published_at, collected_at)

        src = DiscoverySourceRecord(
            title=payload.title.strip(),
            source_url=payload.source_url.strip(),
            source_domain=domain,
            publisher=payload.publisher.strip(),
            source_mode=payload.source_mode,
            credibility_tier=payload.credibility_tier,
            freshness=freshness,
            published_at=payload.published_at,
            collected_at=collected_at,
            snapshot_ref=payload.snapshot_ref.strip(),
            notes=payload.notes.strip(),
        )
        opp.sources.append(src)
        self._recompute_opportunity_metrics(opp)
        self._record_event(
            opp,
            event_type="source_added",
            summary=f"Added {src.source_mode.value.upper()} source '{src.title}' ({src.source_domain or 'no-domain'}).",
            actor=payload.actor,
            metadata={"source_id": src.source_id, "source_mode": src.source_mode.value},
        )
        return src

    def add_claim(self, opportunity_id: str, payload: AddClaimRequest) -> DiscoveryClaim:
        """Add a structured claim optionally linked to a research question."""
        opp = self._get_or_raise(opportunity_id)
        if payload.question_id is not None:
            matched_q = next(
                (q for q in opp.research_questions if q.question_id == payload.question_id),
                None,
            )
            if matched_q is None:
                raise DiscoveryWorkbenchNotFoundError(
                    f"Research question '{payload.question_id}' not found in '{opportunity_id}'."
                )
        else:
            matched_q = None

        claim = DiscoveryClaim(
            statement=payload.statement.strip(),
            question_id=payload.question_id,
        )
        opp.claims.append(claim)
        if matched_q is not None:
            matched_q.linked_claim_ids.append(claim.claim_id)
        self._recompute_opportunity_metrics(opp)
        self._record_event(
            opp,
            event_type="claim_added",
            summary=f"Added claim '{claim.statement[:80]}'.",
            actor=payload.actor,
            metadata={"claim_id": claim.claim_id},
        )
        return claim

    def map_evidence_to_claim(
        self, opportunity_id: str, claim_id: str, payload: MapEvidenceRequest
    ) -> DiscoveryClaim:
        """Map extracted evidence from a recorded source to a claim."""
        opp = self._get_or_raise(opportunity_id)
        claim = next((c for c in opp.claims if c.claim_id == claim_id), None)
        if claim is None:
            raise DiscoveryWorkbenchNotFoundError(
                f"Claim '{claim_id}' not found in '{opportunity_id}'."
            )
        src = next((s for s in opp.sources if s.source_id == payload.source_id), None)
        if src is None:
            raise DiscoveryWorkbenchNotFoundError(
                f"Source '{payload.source_id}' not found in '{opportunity_id}'."
            )

        ev = EvidenceClaimMapping(
            source_id=src.source_id,
            evidence_type=payload.evidence_type,
            polarity=payload.polarity,
            excerpt=payload.excerpt.strip(),
            sample_size=payload.sample_size,
            is_real_world_validation=payload.evidence_type in REAL_WORLD_EVIDENCE_TYPES,
            source_mode=src.source_mode,
        )
        claim.evidence.append(ev)
        self._recompute_opportunity_metrics(opp)
        self._record_event(
            opp,
            event_type="evidence_mapped",
            summary=(
                f"Mapped {ev.polarity.value} {ev.evidence_type.value} evidence from "
                f"'{src.source_id}' to claim '{claim.claim_id}'."
            ),
            actor=payload.actor,
            metadata={
                "claim_id": claim.claim_id,
                "source_id": src.source_id,
                "polarity": ev.polarity.value,
            },
        )
        return claim

    def update_feasibility(
        self, opportunity_id: str, payload: UpdateFeasibilityRequest
    ) -> DiscoveryOpportunity:
        """Update market/technical feasibility; requires cited source_ids when asserting status."""
        opp = self._get_or_raise(opportunity_id)
        valid_source_ids = {s.source_id for s in opp.sources}

        grounded_statuses = {
            FeasibilityStatus.SUPPORTED,
            FeasibilityStatus.CONSTRAINED,
            FeasibilityStatus.UNFEASIBLE,
        }

        if payload.market_source_ids is not None:
            missing = [sid for sid in payload.market_source_ids if sid not in valid_source_ids]
            if missing:
                raise DiscoveryWorkbenchValidationError(
                    f"Unknown market_source_ids: {', '.join(missing)}"
                )
        if payload.technical_source_ids is not None:
            missing = [sid for sid in payload.technical_source_ids if sid not in valid_source_ids]
            if missing:
                raise DiscoveryWorkbenchValidationError(
                    f"Unknown technical_source_ids: {', '.join(missing)}"
                )

        new_market_status = (
            payload.market_status
            if payload.market_status is not None
            else opp.feasibility.market_status
        )
        new_market_sources = (
            payload.market_source_ids
            if payload.market_source_ids is not None
            else opp.feasibility.market_source_ids
        )
        if new_market_status in grounded_statuses and not new_market_sources:
            raise DiscoveryWorkbenchValidationError(
                "Market feasibility assertions require at least one recorded market_source_id "
                "(no synthetic market values)."
            )

        new_tech_status = (
            payload.technical_status
            if payload.technical_status is not None
            else opp.feasibility.technical_status
        )
        new_tech_sources = (
            payload.technical_source_ids
            if payload.technical_source_ids is not None
            else opp.feasibility.technical_source_ids
        )
        if new_tech_status in grounded_statuses and not new_tech_sources:
            raise DiscoveryWorkbenchValidationError(
                "Technical feasibility assertions require at least one recorded technical_source_id."
            )

        opp.feasibility.market_status = new_market_status
        if payload.market_summary is not None:
            opp.feasibility.market_summary = payload.market_summary.strip()
        opp.feasibility.market_source_ids = list(new_market_sources)

        opp.feasibility.technical_status = new_tech_status
        if payload.technical_summary is not None:
            opp.feasibility.technical_summary = payload.technical_summary.strip()
        opp.feasibility.technical_source_ids = list(new_tech_sources)

        if payload.reusable_capability_ids is not None:
            opp.feasibility.reusable_capability_ids = [
                cid.strip() for cid in payload.reusable_capability_ids if cid.strip()
            ]
        opp.feasibility.updated_at = _utcnow_iso()

        self._record_event(
            opp,
            event_type="feasibility_updated",
            summary=(
                f"Updated feasibility: market={opp.feasibility.market_status.value}, "
                f"technical={opp.feasibility.technical_status.value}."
            ),
            actor=payload.actor,
        )
        return opp

    def add_unknown(self, opportunity_id: str, payload: AddUnknownRequest) -> DiscoveryOpportunity:
        """Record an explicit open unknown or uncertainty."""
        opp = self._get_or_raise(opportunity_id)
        text = payload.unknown.strip()
        if text not in opp.unknowns:
            opp.unknowns.append(text)
        self._recompute_opportunity_metrics(opp)
        self._record_event(
            opp,
            event_type="unknown_recorded",
            summary=f"Recorded open unknown: '{text[:80]}'.",
            actor=payload.actor,
        )
        return opp

    def export_report(self, opportunity_id: str) -> ExportDiscoveryReportResponse:
        """Generate an exportable JSON + Markdown report with explicit provenance & simulation tags."""
        opp = self._get_or_raise(opportunity_id)
        lines: list[str] = [
            f"# Discovery Workbench Report: {opp.title}",
            "",
            f"- **Opportunity ID:** `{opp.opportunity_id}`",
            f"- **Lifecycle Status:** `{opp.status.value}`",
            f"- **Source Mode:** `{opp.source_mode.value.upper()}`",
            f"- **Contains Simulated Data:** `{'YES' if opp.contains_simulated_data else 'NO'}`",
            f"- **Confidence:** `{f'{opp.confidence:.2f}' if opp.confidence is not None else 'NOT_EVALUATED'}` — {opp.confidence_rationale}",
            f"- **Handoff Readiness:** `{opp.handoff_readiness.value}`",
        ]
        if opp.contains_simulated_data:
            lines.extend(
                [
                    "",
                    "> **WARNING — SIMULATED DATA PRESENT:** This report contains simulated/fixture research sources. "
                    "Simulated items are explicitly tagged and separated from live-source findings.",
                ]
            )

        lines.extend(["", "## Problem Statement", "", opp.problem_statement])

        lines.extend(["", "## Research Questions & Hypotheses", ""])
        if opp.research_questions:
            for rq in opp.research_questions:
                lines.append(
                    f"- **{rq.question}** (`{rq.status.value}`)"
                    + (f" — Hypothesis: {rq.hypothesis}" if rq.hypothesis else "")
                )
        else:
            lines.append("- None recorded.")

        lines.extend(["", "## Sources & Provenance", ""])
        if opp.sources:
            for src in opp.sources:
                lines.append(
                    f"- [{src.source_mode.value.upper()}] **{src.title}** "
                    f"(`{src.credibility_tier.value}`, freshness=`{src.freshness.value}`, "
                    f"domain=`{src.source_domain or 'none'}`)"
                    + (f" — {src.source_url}" if src.source_url else "")
                )
        else:
            lines.append("- No sources collected.")

        lines.extend(["", "## Claims, Corroboration & Contradictions", ""])
        if opp.claims:
            for claim in opp.claims:
                lines.append(
                    f"- **{claim.statement}** — state=`{claim.support_state.value}`, "
                    f"independent_live_sources=`{claim.independent_live_sources}`, "
                    f"contradictions=`{claim.contradicting_evidence_count}`, "
                    f"real_world_evidence=`{claim.has_real_world_evidence}`"
                )
        else:
            lines.append("- No claims mapped.")

        lines.extend(
            [
                "",
                "## Market & Technical Feasibility",
                "",
                f"- **Market:** `{opp.feasibility.market_status.value}`"
                + (
                    f" — {opp.feasibility.market_summary}"
                    if opp.feasibility.market_summary
                    else " — Not evaluated."
                ),
                f"- **Technical:** `{opp.feasibility.technical_status.value}`"
                + (
                    f" — {opp.feasibility.technical_summary}"
                    if opp.feasibility.technical_summary
                    else " — Not evaluated."
                ),
            ]
        )

        lines.extend(["", "## Open Unknowns", ""])
        if opp.unknowns:
            for unk in opp.unknowns:
                lines.append(f"- {unk}")
        else:
            lines.append("- None recorded.")

        lines.extend(["", "## Research History", ""])
        for evt in opp.history:
            lines.append(
                f"- `{evt.recorded_at}` [{evt.event_type}] {evt.summary} (by `{evt.actor}`)"
            )

        return ExportDiscoveryReportResponse(
            opportunity_id=opp.opportunity_id,
            title=opp.title,
            source_mode=opp.source_mode,
            contains_simulated_data=opp.contains_simulated_data,
            markdown="\n".join(lines),
            structured=opp.model_dump(mode="json"),
        )

    def handoff_to_brief_studio(
        self,
        opportunity_id: str,
        payload: BriefHandoffRequest,
        *,
        brief_studio_engine: Any,
        intelligence_engine: Any | None = None,
    ) -> BriefHandoffResponse:
        """Hand off an opportunity into Project Brief Studio (UI-07) with real brief creation."""
        opp = self._get_or_raise(opportunity_id)
        warnings: list[str] = []

        if opp.handoff_readiness != HandoffReadinessStatus.READY:
            if opp.handoff_readiness == HandoffReadinessStatus.HANDED_OFF:
                raise DiscoveryWorkbenchValidationError(
                    f"Opportunity '{opportunity_id}' has already been handed off to brief '{opp.linked_brief_id}'."
                )
            if not payload.allow_draft_with_warnings:
                raise DiscoveryWorkbenchValidationError(
                    f"Opportunity '{opportunity_id}' is not ready for Brief Studio handoff "
                    f"({opp.handoff_readiness.value}): {'; '.join(opp.handoff_blockers)}"
                )
            warnings.extend(opp.handoff_blockers)

        if opp.contains_simulated_data:
            warnings.append(
                "SIMULATED RESEARCH INCLUDED: Verify all simulated findings against live sources before build."
            )

        corroborated_features = [
            c.statement
            for c in opp.claims
            if c.support_state in {ClaimSupportState.CORROBORATED, ClaimSupportState.SINGLE_SOURCE}
        ]
        attachments = [
            BriefAttachment(
                label=f"[{s.source_mode.value.upper()}] {s.title}",
                uri=s.source_url or f"envior://discovery/{opp.opportunity_id}/{s.source_id}",
                kind="discovery_source",
            )
            for s in opp.sources
        ]

        brief_title = (payload.brief_title or opp.title).strip()
        target_project_id = payload.project_id or opp.project_id
        summary_prefix = "[SIMULATED RESEARCH WARNING] " if opp.contains_simulated_data else ""
        brief_req = CreateBriefRequest(
            title=brief_title,
            project_id=target_project_id,
            inputs=BriefInputs(
                problem_and_outcome=opp.problem_statement,
                intended_users=(payload.intended_users or opp.target_segment).strip(),
                core_workflows=list(payload.core_workflows),
                required_features=corroborated_features,
                attachments=attachments,
            ),
            project_summary=(
                f"{summary_prefix}Handed off from Discovery Workbench ({opp.opportunity_id}, "
                f"mode={opp.source_mode.value}, confidence="
                f"{f'{opp.confidence:.2f}' if opp.confidence is not None else 'not_evaluated'}): "
                f"{opp.problem_statement}"
            ),
        )
        created_brief = brief_studio_engine.create_brief(brief_req)

        opp.linked_brief_id = created_brief.id
        opp.linked_brief_project_id = created_brief.project_id or target_project_id
        opp.handoff_readiness = HandoffReadinessStatus.HANDED_OFF
        opp.handoff_blockers = []

        self._record_event(
            opp,
            event_type="brief_studio_handoff",
            summary=f"Handed off opportunity to Project Brief Studio brief '{created_brief.id}'.",
            actor=payload.actor,
            metadata={
                "brief_id": created_brief.id,
                "warnings": warnings,
            },
        )

        synced = False
        if intelligence_engine is not None:
            freshness_summary = (
                opp.sources[0].freshness.value if opp.sources else SourceFreshness.UNKNOWN.value
            )
            intelligence_engine.upsert_discovery(
                DiscoverySummary(
                    opportunity_id=opp.opportunity_id,
                    title=opp.title,
                    problem_statement=opp.problem_statement,
                    hypotheses=[q.hypothesis or q.question for q in opp.research_questions],
                    source_mode=opp.source_mode,
                    source_count=len(opp.sources),
                    source_freshness=freshness_summary,
                    corroborating_evidence=[
                        c.statement
                        for c in opp.claims
                        if c.support_state
                        in {ClaimSupportState.CORROBORATED, ClaimSupportState.SINGLE_SOURCE}
                    ],
                    contradictory_evidence=[
                        c.statement
                        for c in opp.claims
                        if c.support_state
                        in {ClaimSupportState.CONTESTED, ClaimSupportState.CONTRADICTED}
                    ],
                    unknowns=list(opp.unknowns),
                    confidence=opp.confidence,
                    linked_brief_project_id=opp.linked_brief_project_id,
                )
            )
            synced = True

        return BriefHandoffResponse(
            opportunity_id=opp.opportunity_id,
            brief_id=created_brief.id,
            brief_project_id=opp.linked_brief_project_id,
            brief_title=created_brief.title,
            source_mode=opp.source_mode,
            warnings=warnings,
            synced_to_intelligence_environment=synced,
        )

    def get_state(
        self,
        *,
        mode: IntelligenceExperienceMode = IntelligenceExperienceMode.BUILDER,
        project_id: str | None = None,
        include_simulated: bool = True,
        query: str = "",
        selected_opportunity_id: str | None = None,
    ) -> DiscoveryWorkbenchState:
        """Build canonical UI-18 Discovery Workbench workspace state."""
        opps = self.list_opportunities(
            project_id=project_id,
            include_simulated=include_simulated,
            query=query,
        )
        live_opps = sum(1 for o in opps if o.source_mode == DiscoverySourceMode.LIVE)
        sim_opps = sum(1 for o in opps if o.source_mode == DiscoverySourceMode.SIMULATED)
        unv_opps = sum(1 for o in opps if o.source_mode == DiscoverySourceMode.UNVERIFIED)
        live_srcs = sum(
            1 for o in opps for s in o.sources if s.source_mode == DiscoverySourceMode.LIVE
        )
        sim_srcs = sum(
            1 for o in opps for s in o.sources if s.source_mode == DiscoverySourceMode.SIMULATED
        )
        corroborated = sum(
            1 for o in opps for c in o.claims if c.support_state == ClaimSupportState.CORROBORATED
        )
        contested = sum(
            1
            for o in opps
            for c in o.claims
            if c.support_state in {ClaimSupportState.CONTESTED, ClaimSupportState.CONTRADICTED}
        )
        handed_off = sum(1 for o in opps if o.linked_brief_id is not None)

        chosen_id = selected_opportunity_id
        if chosen_id is None and opps:
            chosen_id = opps[0].opportunity_id

        return DiscoveryWorkbenchState(
            experience_mode=mode,
            active_project_id=project_id,
            include_simulated=include_simulated,
            selected_opportunity_id=chosen_id,
            kpis=DiscoveryWorkbenchKPIs(
                total_opportunities=len(opps),
                live_opportunities=live_opps,
                simulated_opportunities=sim_opps,
                unverified_opportunities=unv_opps,
                live_sources=live_srcs,
                simulated_sources=sim_srcs,
                corroborated_claims=corroborated,
                contested_or_contradicted_claims=contested,
                handed_off_to_brief=handed_off,
            ),
            opportunities=opps,
            reused_l3_capabilities=L3_VERIFIED_CAPABILITIES,
        )


# ---------------------------------------------------------------------------
# Dark-First Stitch-Ready HTML Renderer
# ---------------------------------------------------------------------------


def _mode_badge(mode: DiscoverySourceMode) -> str:
    if mode == DiscoverySourceMode.LIVE:
        return '<span class="pill pill-emerald">LIVE</span>'
    if mode == DiscoverySourceMode.SIMULATED:
        return '<span class="pill pill-amber">SIMULATED</span>'
    return '<span class="pill pill-neutral">UNVERIFIED</span>'


def _claim_badge(state: ClaimSupportState) -> str:
    if state == ClaimSupportState.CORROBORATED:
        return '<span class="pill pill-emerald">CORROBORATED</span>'
    if state == ClaimSupportState.SINGLE_SOURCE:
        return '<span class="pill pill-sky">SINGLE SOURCE</span>'
    if state in {ClaimSupportState.CONTESTED, ClaimSupportState.CONTRADICTED}:
        return f'<span class="pill pill-rose">{escape(state.value.upper())}</span>'
    if state == ClaimSupportState.SIMULATED_ONLY:
        return '<span class="pill pill-amber">SIMULATED ONLY</span>'
    return '<span class="pill pill-neutral">UNSUPPORTED</span>'


def render_discovery_workbench_html(state: DiscoveryWorkbenchState) -> str:
    """Render the dark-first UI-18 Discovery Workbench view for Google Stitch Canvas."""
    selected = next(
        (o for o in state.opportunities if o.opportunity_id == state.selected_opportunity_id),
        state.opportunities[0] if state.opportunities else None,
    )

    sim_banner = ""
    if (
        state.kpis.simulated_opportunities > 0
        or state.kpis.simulated_sources > 0
        or (selected and selected.contains_simulated_data)
    ):
        sim_banner = (
            '<div class="sim-banner" role="status">'
            "<strong>SIMULATED RESEARCH PRESENT:</strong> Simulated sources and fixture opportunities "
            "are explicitly labeled and separated from live-source findings. Never treat simulated outputs as live market validation."
            "</div>"
        )

    opp_list_html = ""
    if state.opportunities:
        items = []
        for opp in state.opportunities:
            is_active = selected is not None and opp.opportunity_id == selected.opportunity_id
            active_cls = " opp-card-active" if is_active else ""
            conf_text = f"{opp.confidence:.2f}" if opp.confidence is not None else "NOT_EVALUATED"
            items.append(
                f'<a class="opp-card{active_cls}" href="?opportunity_id={escape(opp.opportunity_id, quote=True)}'
                f'&amp;mode={escape(state.experience_mode.value, quote=True)}">'
                f'<div class="row-top"><span class="row-title">{escape(opp.title)}</span>'
                f"{_mode_badge(opp.source_mode)}</div>"
                f'<p class="row-sub">{escape(opp.problem_statement[:140])}</p>'
                f'<div class="mono meta-line">{escape(opp.opportunity_id)} · '
                f"sources={len(opp.sources)} · claims={len(opp.claims)} · conf={escape(conf_text)}</div>"
                "</a>"
            )
        opp_list_html = "".join(items)
    else:
        opp_list_html = (
            '<div class="empty-state">No discovery opportunities recorded yet. '
            "POST to <code>/api/v1/ux/discovery-workbench/opportunities</code> to begin research.</div>"
        )

    detail_html = ""
    if selected is not None:
        sources_rows = (
            "".join(
                f'<div class="detail-row">'
                f'<div class="row-top"><strong>{escape(s.title)}</strong>{_mode_badge(s.source_mode)}</div>'
                f'<div class="mono meta-line">{escape(s.source_domain or "no-domain")} · '
                f"credibility={escape(s.credibility_tier.value)} · freshness={escape(s.freshness.value)}</div>"
                "</div>"
                for s in selected.sources
            )
            or '<div class="empty-state">No sources collected yet.</div>'
        )

        claims_rows = (
            "".join(
                f'<div class="detail-row">'
                f'<div class="row-top"><span>{escape(c.statement)}</span>{_claim_badge(c.support_state)}</div>'
                f'<div class="mono meta-line">live_sources={c.independent_live_sources} · '
                f"contradictions={c.contradicting_evidence_count} · "
                f"real_world={'yes' if c.has_real_world_evidence else 'no'}</div>"
                "</div>"
                for c in selected.claims
            )
            or '<div class="empty-state">No claims extracted yet.</div>'
        )

        unknowns_rows = (
            "".join(f'<li class="unknown-item">{escape(u)}</li>' for u in selected.unknowns)
            or '<li class="meta-line">No open unknowns recorded.</li>'
        )

        conf_display = (
            f"{selected.confidence:.2f}" if selected.confidence is not None else "NOT_EVALUATED"
        )
        detail_html = f"""
        <section class="panel" aria-label="Selected Opportunity Detail">
          <div class="row-top">
            <h2>{escape(selected.title)}</h2>
            {_mode_badge(selected.source_mode)}
          </div>
          <p class="problem-copy">{escape(selected.problem_statement)}</p>
          <div class="kv-grid">
            <div class="kv"><span class="kv-label">Status</span><span class="mono">{escape(selected.status.value)}</span></div>
            <div class="kv"><span class="kv-label">Confidence</span><span class="mono">{escape(conf_display)}</span></div>
            <div class="kv"><span class="kv-label">Market Feasibility</span><span class="mono">{escape(selected.feasibility.market_status.value)}</span></div>
            <div class="kv"><span class="kv-label">Technical Feasibility</span><span class="mono">{escape(selected.feasibility.technical_status.value)}</span></div>
            <div class="kv"><span class="kv-label">Brief Handoff</span><span class="mono">{escape(selected.handoff_readiness.value)}</span></div>
            <div class="kv"><span class="kv-label">Linked Brief</span><span class="mono">{escape(selected.linked_brief_id or "none")}</span></div>
          </div>
          <p class="rationale">{escape(selected.confidence_rationale)}</p>

          <h3>Sources &amp; Provenance ({len(selected.sources)})</h3>
          <div class="stack">{sources_rows}</div>

          <h3>Claims, Corroboration &amp; Contradictions ({len(selected.claims)})</h3>
          <div class="stack">{claims_rows}</div>

          <h3>Open Unknowns ({len(selected.unknowns)})</h3>
          <ul class="unknown-list">{unknowns_rows}</ul>
        </section>
        """
    else:
        detail_html = (
            '<section class="panel" aria-label="Opportunity Inspector">'
            "<h2>Opportunity Inspector</h2>"
            '<p class="meta-line">Select or create an opportunity to inspect hypotheses, sources, corroboration, and Project Brief handoff readiness.</p>'
            "</section>"
        )

    project_label = escape(state.active_project_id or "global-intelligence")
    return f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>ENVIOR — Discovery Workbench (UI-18)</title>
  <style>
    :root {{
      --bg-canvas: #0b0c0e;
      --bg-surface: #14161a;
      --bg-elevated: #22262e;
      --border-subtle: #262a32;
      --border-strong: #363c48;
      --text-primary: #f1f3f5;
      --text-secondary: #a1a8b3;
      --text-muted: #6b7280;
      --accent: #315c4b;
      --accent-hover: #3d725d;
      --emerald: #10b981;
      --amber: #d97706;
      --rose: #f43f5e;
      --sky: #06b6d4;
      --focus-ring: #06b6d4;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: var(--bg-canvas);
      color: var(--text-primary);
      font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 13px;
      line-height: 1.5;
    }}
    .skip-link {{
      position: absolute;
      left: -9999px;
      top: 8px;
      background: var(--accent);
      color: #ffffff;
      padding: 8px 12px;
      border-radius: 8px;
      text-decoration: none;
    }}
    .skip-link:focus {{ left: 16px; outline: 3px solid var(--focus-ring); outline-offset: 2px; }}
    a:focus, button:focus {{ outline: 3px solid var(--focus-ring); outline-offset: 2px; }}
    header.topbar {{
      min-height: 58px;
      padding: 12px 24px;
      background: var(--bg-surface);
      border-bottom: 1px solid var(--border-subtle);
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 16px;
      flex-wrap: wrap;
    }}
    .brand {{ font-size: 18px; font-weight: 700; letter-spacing: 0.02em; margin: 0; }}
    .sub {{ color: var(--text-secondary); font-size: 12px; margin: 2px 0 0; }}
    nav.workbench-nav {{
      padding: 10px 24px;
      background: var(--bg-surface);
      border-bottom: 1px solid var(--border-subtle);
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
    }}
    .nav-pill {{
      padding: 6px 12px;
      border-radius: 8px;
      background: var(--bg-elevated);
      border: 1px solid var(--border-subtle);
      color: var(--text-secondary);
      text-decoration: none;
      font-weight: 600;
    }}
    .nav-pill-active {{ background: var(--accent); border-color: var(--accent); color: #ffffff; }}
    main.shell {{ max-width: 1280px; margin: 0 auto; padding: 24px; display: flex; flex-direction: column; gap: 18px; }}
    .sim-banner {{
      padding: 12px 16px;
      border-radius: 10px;
      background: rgba(217, 119, 6, 0.14);
      border: 1px solid var(--amber);
      color: #fde68a;
    }}
    .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; }}
    .kpi-card {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: 12px;
      padding: 14px 16px;
    }}
    .kpi-label {{ font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; color: var(--text-muted); }}
    .kpi-value {{ font-size: 22px; font-weight: 700; margin-top: 4px; }}
    .workspace-grid {{ display: grid; grid-template-columns: minmax(280px, 0.95fr) minmax(0, 1.45fr); gap: 16px; }}
    @media (max-width: 900px) {{ .workspace-grid {{ grid-template-columns: 1fr; }} }}
    .panel {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: 12px;
      padding: 18px;
    }}
    .panel h2 {{ margin: 0 0 8px; font-size: 16px; }}
    .panel h3 {{ margin: 16px 0 8px; font-size: 13px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--text-secondary); }}
    .stack {{ display: flex; flex-direction: column; gap: 10px; }}
    .opp-card {{
      display: block;
      text-decoration: none;
      color: inherit;
      background: var(--bg-elevated);
      border: 1px solid var(--border-subtle);
      border-radius: 8px;
      padding: 10px 12px;
    }}
    .opp-card-active {{ border-color: var(--accent-hover); box-shadow: 0 0 0 1px var(--accent-hover); }}
    .detail-row {{
      background: var(--bg-elevated);
      border: 1px solid var(--border-subtle);
      border-radius: 8px;
      padding: 10px 12px;
    }}
    .row-top {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }}
    .row-title {{ font-weight: 600; color: var(--text-primary); }}
    .row-sub, .problem-copy, .rationale {{ color: var(--text-secondary); margin: 6px 0; }}
    .meta-line {{ color: var(--text-muted); font-size: 12px; }}
    .mono {{ font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; }}
    .kv-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 10px; margin: 12px 0; }}
    .kv {{ background: var(--bg-elevated); border: 1px solid var(--border-subtle); border-radius: 8px; padding: 8px 10px; display: flex; flex-direction: column; gap: 2px; }}
    .kv-label {{ font-size: 11px; text-transform: uppercase; color: var(--text-muted); }}
    .pill {{
      display: inline-block;
      padding: 2px 10px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 600;
      letter-spacing: 0.04em;
    }}
    .pill-emerald {{ background: rgba(16, 185, 129, 0.16); color: #34d399; border: 1px solid rgba(16, 185, 129, 0.35); }}
    .pill-amber {{ background: rgba(217, 119, 6, 0.16); color: #fbbf24; border: 1px solid rgba(217, 119, 6, 0.35); }}
    .pill-rose {{ background: rgba(244, 63, 94, 0.16); color: #fb7185; border: 1px solid rgba(244, 63, 94, 0.35); }}
    .pill-sky {{ background: rgba(6, 182, 212, 0.16); color: #22d3ee; border: 1px solid rgba(6, 182, 212, 0.35); }}
    .pill-neutral {{ background: var(--bg-elevated); color: var(--text-secondary); border: 1px solid var(--border-strong); }}
    .unknown-list {{ margin: 0; padding-left: 18px; color: var(--text-secondary); }}
    .unknown-item {{ margin-bottom: 4px; }}
    .empty-state {{ color: var(--text-muted); padding: 12px; border: 1px dashed var(--border-strong); border-radius: 8px; }}
  </style>
</head>
<body>
  <a class="skip-link" href="#main-content">Skip to Discovery Workbench</a>
  <header class="topbar">
    <div>
      <h1 class="brand">ENVIOR Discovery Workbench</h1>
      <p class="sub">Research &amp; opportunity-validation workspace — live vs simulated separation &amp; Project Brief handoff</p>
    </div>
    <div class="mono meta-line">mode={escape(state.experience_mode.value)} · project={project_label} · include_simulated={str(state.include_simulated).lower()}</div>
  </header>
  <nav class="workbench-nav" aria-label="Intelligence Environment Navigation">
    <a class="nav-pill" href="/api/v1/ux/intelligence/ui?tab=overview">Intelligence Overview</a>
    <a class="nav-pill" href="/api/v1/ux/repository-explorer/ui">Repository Explorer</a>
    <a class="nav-pill nav-pill-active" href="/api/v1/ux/discovery-workbench/ui" aria-current="page">Discovery Workbench</a>
  </nav>
  <main id="main-content" class="shell">
    {sim_banner}
    <section class="kpi-grid" aria-label="Discovery Workbench KPIs">
      <div class="kpi-card"><div class="kpi-label">Live Opportunities</div><div class="kpi-value mono">{state.kpis.live_opportunities}</div></div>
      <div class="kpi-card"><div class="kpi-label">Simulated Opportunities</div><div class="kpi-value mono">{state.kpis.simulated_opportunities}</div></div>
      <div class="kpi-card"><div class="kpi-label">Live Sources</div><div class="kpi-value mono">{state.kpis.live_sources}</div></div>
      <div class="kpi-card"><div class="kpi-label">Corroborated Claims</div><div class="kpi-value mono">{state.kpis.corroborated_claims}</div></div>
      <div class="kpi-card"><div class="kpi-label">Contested / Contradicted</div><div class="kpi-value mono">{state.kpis.contested_or_contradicted_claims}</div></div>
      <div class="kpi-card"><div class="kpi-label">Handed Off to Brief</div><div class="kpi-value mono">{state.kpis.handed_off_to_brief}</div></div>
    </section>
    <div class="workspace-grid">
      <section class="panel" aria-label="Opportunities List">
        <h2>Opportunities ({len(state.opportunities)})</h2>
        <div class="stack">{opp_list_html}</div>
      </section>
      {detail_html}
    </div>
  </main>
</body>
</html>"""
