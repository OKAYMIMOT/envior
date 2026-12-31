"""P10-06 Continuous Engineering Research Engine.

Tracks relevant technical changes across dependencies, frameworks, standards,
and security guidance, matches them to catalog capabilities, explains relevance
with traceable source evidence, and enforces human-controlled adoption decisions.
"""

from __future__ import annotations

from datetime import UTC, datetime

from packages.common_models.continuous_research import (
    _DISALLOWED_HUMAN_ACTORS,
    AdoptionDecisionStatus,
    CatalogUpdateAction,
    CatalogUpdateProposal,
    HumanAdoptionDecision,
    IngestTechnicalChangeRequest,
    RecordAdoptionDecisionRequest,
    RegisterTrackedCapabilityRequest,
    RelevanceExplanation,
    ResearchDigestSummary,
    ResearchDomain,
    SourceEvidence,
    TechnicalChangeEvent,
    TrackedCapabilityProfile,
)
from packages.common_models.research_quality import AuthorityTier, FreshnessLabel
from packages.common_models.security_verification import SeverityLevel


class ContinuousResearchError(Exception):
    """Base error for P10-06 Continuous Engineering Research."""


class ContinuousResearchNotFoundError(ContinuousResearchError):
    """Raised when a capability, technical change, or proposal does not exist."""


class ContinuousResearchConflictError(ContinuousResearchError):
    """Raised when registering a duplicate resource or re-applying an applied proposal."""


class ContinuousResearchValidationError(ContinuousResearchError):
    """Raised when an adoption rule or evidence invariant is violated."""


_AUTHORITY_WEIGHTS: dict[AuthorityTier, float] = {
    AuthorityTier.PRIMARY_STANDARD: 0.30,
    AuthorityTier.OFFICIAL_DOCS: 0.28,
    AuthorityTier.PEER_REVIEWED: 0.25,
    AuthorityTier.INDEPENDENT_BENCHMARK: 0.22,
    AuthorityTier.VENDOR_MARKETING: 0.12,
    AuthorityTier.COMMUNITY_OPINION: 0.10,
    AuthorityTier.UNKNOWN: 0.08,
}

_SEVERITY_WEIGHTS: dict[SeverityLevel, float] = {
    SeverityLevel.CRITICAL: 0.35,
    SeverityLevel.HIGH: 0.28,
    SeverityLevel.MEDIUM: 0.18,
    SeverityLevel.LOW: 0.10,
    SeverityLevel.INFO: 0.05,
}

_DOMAIN_ACTION_MAP: dict[ResearchDomain, CatalogUpdateAction] = {
    ResearchDomain.DEPENDENCY: CatalogUpdateAction.UPGRADE_DEPENDENCY,
    ResearchDomain.FRAMEWORK: CatalogUpdateAction.UPGRADE_FRAMEWORK,
    ResearchDomain.STANDARD: CatalogUpdateAction.ADOPT_STANDARD,
    ResearchDomain.SECURITY_GUIDANCE: CatalogUpdateAction.UPDATE_SECURITY_CONTROL,
}


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _norm(value: str) -> str:
    return value.strip().lower()


def _validate_human_actor(actor: str) -> str:
    cleaned = actor.strip()
    if not cleaned:
        raise ContinuousResearchValidationError(
            "actor must be a non-empty human reviewer identifier"
        )
    lowered = cleaned.lower()
    if lowered in _DISALLOWED_HUMAN_ACTORS or lowered.startswith(("auto:", "bot:", "agent:")):
        raise ContinuousResearchValidationError(
            f"action requires a human reviewer, not automated actor '{cleaned}'"
        )
    return cleaned


class ContinuousResearchEngine:
    """In-memory deterministic engine for P10-06 Continuous Engineering Research."""

    def __init__(self) -> None:
        self._capabilities: dict[str, TrackedCapabilityProfile] = {}
        self._changes: dict[str, TechnicalChangeEvent] = {}
        self._proposals: dict[str, CatalogUpdateProposal] = {}

    # ------------------------------------------------------------------
    # Capability registry
    # ------------------------------------------------------------------

    def register_capability(
        self, request: RegisterTrackedCapabilityRequest
    ) -> TrackedCapabilityProfile:
        """Enroll a catalog capability for continuous engineering research."""
        if request.capability_id in self._capabilities:
            raise ContinuousResearchConflictError(
                f"capability '{request.capability_id}' is already registered"
            )
        profile = TrackedCapabilityProfile(
            capability_id=request.capability_id,
            name=request.name,
            version=request.version,
            dependencies=list(request.dependencies),
            frameworks=list(request.frameworks),
            standards=list(request.standards),
            security_controls=list(request.security_controls),
            tags=list(request.tags),
            owner=request.owner,
        )
        self._capabilities[profile.capability_id] = profile
        return profile

    def list_capabilities(self) -> list[TrackedCapabilityProfile]:
        """List all capabilities tracked by continuous research."""
        return list(self._capabilities.values())

    def get_capability(self, capability_id: str) -> TrackedCapabilityProfile:
        """Retrieve a tracked capability profile by ID."""
        profile = self._capabilities.get(capability_id)
        if profile is None:
            raise ContinuousResearchNotFoundError(f"tracked capability '{capability_id}' not found")
        return profile

    # ------------------------------------------------------------------
    # Technical change ingestion & proposal generation
    # ------------------------------------------------------------------

    def ingest_technical_change(
        self, request: IngestTechnicalChangeRequest
    ) -> tuple[TechnicalChangeEvent, list[CatalogUpdateProposal]]:
        """Record a technical change and propose evidence-backed catalog updates."""
        if request.change_id and request.change_id in self._changes:
            raise ContinuousResearchConflictError(
                f"technical change '{request.change_id}' already exists"
            )
        if not request.evidence:
            raise ContinuousResearchValidationError(
                "technical change must include at least one source evidence record"
            )

        change_kwargs: dict[str, object] = {
            "domain": request.domain,
            "subject": request.subject,
            "title": request.title,
            "summary": request.summary,
            "from_version": request.from_version,
            "to_version": request.to_version,
            "severity": request.severity,
            "breaking": request.breaking,
            "evidence": list(request.evidence),
        }
        if request.change_id:
            change_kwargs["change_id"] = request.change_id

        change = TechnicalChangeEvent(**change_kwargs)  # type: ignore[arg-type]
        self._changes[change.change_id] = change

        proposals: list[CatalogUpdateProposal] = []
        for profile in self._capabilities.values():
            matched = self._match_capability(profile, change)
            if not matched:
                continue
            explanation = self._build_relevance_explanation(profile, change, matched)
            proposal = CatalogUpdateProposal(
                change_id=change.change_id,
                capability_id=profile.capability_id,
                domain=change.domain,
                title=f"[{change.domain.value}] {change.title} -> {profile.capability_id}",
                proposed_action=explanation.recommended_action,
                severity=change.severity,
                source_evidence=list(change.evidence),
                relevance_explanation=explanation,
                adoption_status=AdoptionDecisionStatus.PENDING_HUMAN_REVIEW,
                applied_to_catalog=False,
            )
            self._proposals[proposal.proposal_id] = proposal
            proposals.append(proposal)

        return change, proposals

    def list_changes(self, domain: ResearchDomain | None = None) -> list[TechnicalChangeEvent]:
        """List recorded technical changes, optionally filtered by domain."""
        changes = list(self._changes.values())
        if domain is not None:
            changes = [c for c in changes if c.domain == domain]
        return changes

    def get_change(self, change_id: str) -> TechnicalChangeEvent:
        """Retrieve a technical change event by ID."""
        change = self._changes.get(change_id)
        if change is None:
            raise ContinuousResearchNotFoundError(f"technical change '{change_id}' not found")
        return change

    # ------------------------------------------------------------------
    # Proposals & human-controlled adoption decisions
    # ------------------------------------------------------------------

    def list_proposals(
        self,
        status: AdoptionDecisionStatus | None = None,
        capability_id: str | None = None,
        domain: ResearchDomain | None = None,
    ) -> list[CatalogUpdateProposal]:
        """List catalog update proposals with optional filters."""
        proposals = list(self._proposals.values())
        if status is not None:
            proposals = [p for p in proposals if p.adoption_status == status]
        if capability_id is not None:
            proposals = [p for p in proposals if p.capability_id == capability_id]
        if domain is not None:
            proposals = [p for p in proposals if p.domain == domain]
        return proposals

    def get_proposal(self, proposal_id: str) -> CatalogUpdateProposal:
        """Retrieve a catalog update proposal by ID."""
        proposal = self._proposals.get(proposal_id)
        if proposal is None:
            raise ContinuousResearchNotFoundError(
                f"catalog update proposal '{proposal_id}' not found"
            )
        return proposal

    def record_adoption_decision(
        self, proposal_id: str, request: RecordAdoptionDecisionRequest
    ) -> CatalogUpdateProposal:
        """Record a human-controlled adoption decision for a catalog update proposal."""
        proposal = self.get_proposal(proposal_id)
        if proposal.applied_to_catalog:
            raise ContinuousResearchConflictError(
                f"proposal '{proposal_id}' has already been applied to the catalog"
            )

        try:
            decision = HumanAdoptionDecision(
                status=request.status,
                decided_by=request.decided_by,
                rationale=request.rationale,
                target_version=request.target_version,
                supersedes_proposal_id=request.supersedes_proposal_id,
            )
        except ValueError as exc:
            raise ContinuousResearchValidationError(str(exc)) from exc

        proposal.adoption_status = decision.status
        proposal.adoption_decision = decision
        proposal.decision_history.append(decision)
        proposal.updated_at = _utcnow()
        return proposal

    def apply_approved_proposal(self, proposal_id: str, applied_by: str) -> CatalogUpdateProposal:
        """Apply an explicitly human-approved proposal to the tracked catalog capability."""
        reviewer = _validate_human_actor(applied_by)
        proposal = self.get_proposal(proposal_id)

        if proposal.applied_to_catalog:
            raise ContinuousResearchConflictError(
                f"proposal '{proposal_id}' has already been applied to the catalog"
            )
        if (
            proposal.adoption_status != AdoptionDecisionStatus.APPROVED
            or proposal.adoption_decision is None
        ):
            raise ContinuousResearchValidationError(
                f"proposal '{proposal_id}' cannot be applied while status is "
                f"'{proposal.adoption_status.value}'; explicit human approval is required"
            )

        profile = self.get_capability(proposal.capability_id)
        change = self.get_change(proposal.change_id)

        target_version = proposal.adoption_decision.target_version
        if target_version:
            profile.version = target_version
        elif (
            change.domain == ResearchDomain.STANDARD
            and change.to_version
            and f"{change.subject}-{change.to_version}" not in profile.standards
        ):
            profile.standards.append(f"{change.subject}-{change.to_version}")
        elif (
            change.domain == ResearchDomain.SECURITY_GUIDANCE
            and change.to_version
            and f"{change.subject}-{change.to_version}" not in profile.security_controls
        ):
            profile.security_controls.append(f"{change.subject}-{change.to_version}")

        now = _utcnow()
        proposal.applied_to_catalog = True
        proposal.applied_at = now
        proposal.applied_by = reviewer
        proposal.updated_at = now
        return proposal

    def get_digest_summary(self) -> ResearchDigestSummary:
        """Compute an operational summary of tracked capabilities, changes, and proposals."""
        changes_by_domain = {d.value: 0 for d in ResearchDomain}
        for change in self._changes.values():
            changes_by_domain[change.domain.value] += 1

        proposals_by_status = {s.value: 0 for s in AdoptionDecisionStatus}
        applied_updates = 0
        for proposal in self._proposals.values():
            proposals_by_status[proposal.adoption_status.value] += 1
            if proposal.applied_to_catalog:
                applied_updates += 1

        return ResearchDigestSummary(
            tracked_capabilities=len(self._capabilities),
            total_changes=len(self._changes),
            changes_by_domain=changes_by_domain,
            total_proposals=len(self._proposals),
            proposals_by_status=proposals_by_status,
            pending_human_reviews=proposals_by_status[
                AdoptionDecisionStatus.PENDING_HUMAN_REVIEW.value
            ],
            applied_updates=applied_updates,
        )

    # ------------------------------------------------------------------
    # Internal deterministic matching & scoring helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _match_capability(
        profile: TrackedCapabilityProfile, change: TechnicalChangeEvent
    ) -> list[str]:
        subject = _norm(change.subject)
        domain_fields: dict[ResearchDomain, list[str]] = {
            ResearchDomain.DEPENDENCY: profile.dependencies,
            ResearchDomain.FRAMEWORK: profile.frameworks,
            ResearchDomain.STANDARD: profile.standards,
            ResearchDomain.SECURITY_GUIDANCE: profile.security_controls,
        }
        primary = domain_fields[change.domain]
        matched: list[str] = []
        for item in primary:
            norm_item = _norm(item)
            if (
                norm_item == subject
                or norm_item.startswith(f"{subject}==")
                or norm_item.startswith(f"{subject}-")
            ):
                matched.append(item)
        if not matched:
            for tag in profile.tags:
                if _norm(tag) == subject:
                    matched.append(tag)
        return matched

    @staticmethod
    def _score_relevance(
        evidence: list[SourceEvidence],
        severity: SeverityLevel,
        breaking: bool,
    ) -> float:
        base = 0.25
        best_authority = max(_AUTHORITY_WEIGHTS[e.authority_tier] for e in evidence)
        severity_score = _SEVERITY_WEIGHTS[severity]
        breaking_bonus = 0.10 if breaking else 0.0
        has_current = any(e.freshness == FreshnessLabel.CURRENT for e in evidence)
        freshness_penalty = 0.0 if has_current else -0.15
        score = base + best_authority + severity_score + breaking_bonus + freshness_penalty
        return round(max(0.0, min(1.0, score)), 4)

    @classmethod
    def _build_relevance_explanation(
        cls,
        profile: TrackedCapabilityProfile,
        change: TechnicalChangeEvent,
        matched_subjects: list[str],
    ) -> RelevanceExplanation:
        action = _DOMAIN_ACTION_MAP[change.domain]
        if (
            change.breaking
            and change.severity == SeverityLevel.CRITICAL
            and change.domain == ResearchDomain.DEPENDENCY
        ):
            action = CatalogUpdateAction.DEPRECATE_CAPABILITY

        score = cls._score_relevance(change.evidence, change.severity, change.breaking)
        version_clause = ""
        if change.from_version and change.to_version:
            version_clause = f" ({change.from_version} -> {change.to_version})"
        elif change.to_version:
            version_clause = f" (target {change.to_version})"

        breaking_clause = " [BREAKING]" if change.breaking else ""
        impact_summary = (
            f"Capability '{profile.capability_id}' declares {change.domain.value} "
            f"subject(s) {', '.join(matched_subjects)}, affected by '{change.title}'"
            f"{version_clause}{breaking_clause}. Severity: {change.severity.value}. "
            f"Backed by {len(change.evidence)} source evidence record(s); "
            f"human adoption decision required before catalog mutation."
        )
        return RelevanceExplanation(
            capability_id=profile.capability_id,
            matched_domain=change.domain,
            matched_subjects=matched_subjects,
            relevance_score=score,
            impact_summary=impact_summary,
            recommended_action=action,
            evidence_source_ids=[e.source_id for e in change.evidence],
        )
