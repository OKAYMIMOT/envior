"""UI-07 — Project Brief Studio Engine.

Implements guided, progressive project brief authoring with auto-save draft
versioning, proposed free-form requirement extraction, inferred assumption
review, contradiction/ambiguity/risk diagnostics, editable project summaries,
strict evidence-gated requirement verification, and prerequisite-gated actions
(Research, Create Blueprint, Start Build).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

from packages.common_models.project_brief_studio import (
    AssumptionStatus,
    BriefActionKind,
    BriefActionReadiness,
    BriefDiagnostic,
    BriefInputs,
    BriefRequirement,
    BriefRequirementCategory,
    BriefRequirementSource,
    BriefRequirementStatus,
    BriefSaveStatus,
    BriefVersionSnapshot,
    CreateBriefRequest,
    CreateRequirementRequest,
    DiagnosticKind,
    InferredAssumption,
    ProjectBrief,
    RequirementChangeEntry,
    ReviewAssumptionRequest,
    UpdateBriefRequest,
    UpdateRequirementRequest,
)
from packages.common_models.project_contract import (
    ContradictionSeverity,
    RequirementPriority,
)

# L3-verified ENVIOR capabilities reused by UI-07 (reuse-first; never rebuilt).
L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized runtime blueprint hosting the Project Brief Studio service",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Structured Pydantic v2 extraction contracts for requirements and assumptions",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI Control Plane API subsystem for /api/v1/ux/brief-studio",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Stakeholder brief review & approval notification delivery blueprint",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Agent ownership and handoff metadata contracts on brief requirements",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Semantic retrieval schemas for matching brief requirements to L3 capabilities",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Progressive disclosure and prerequisite-gating feature flags for Guided/Builder/Expert modes",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Budget, API quota, and hosting constraint schema patterns",
    },
}

_AMBIGUOUS_TERMS = (
    "fast",
    "scalable",
    "secure",
    "seamless",
    "intuitive",
    "tbd",
    "etc",
    "asap",
    "high performance",
)

_SENSITIVE_TERMS = (
    "pii",
    "hipaa",
    "soc2",
    "gdpr",
    "payment",
    "billing",
    "medical",
    "patient",
    "financial",
    "password",
    "auth",
    "rbac",
)


def _utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


def _normalize_phrase(text: str) -> str:
    return re.sub(r"[^a-z0-9\s]", "", text.lower()).strip()


def _infer_category(sentence: str) -> BriefRequirementCategory:
    low = sentence.lower()
    if any(
        k in low
        for k in ("database", "schema", "storage", "retention", "dataset", "warehouse", "postgres")
    ):
        return BriefRequirementCategory.DATA
    if any(
        k in low
        for k in (
            "auth",
            "rbac",
            "encrypt",
            "security",
            "privacy",
            "compliance",
            "hipaa",
            "gdpr",
            "soc2",
            "audit",
        )
    ):
        return BriefRequirementCategory.SECURITY
    if "pii" in low:
        return BriefRequirementCategory.DATA
    if any(
        k in low
        for k in ("ui", "ux", "dashboard", "accessible", "wcag", "mobile", "screen", "layout")
    ):
        return BriefRequirementCategory.UX
    if any(
        k in low
        for k in ("webhook", "api", "slack", "stripe", "github", "integrate", "sync", "oauth")
    ):
        return BriefRequirementCategory.INTEGRATION
    if any(
        k in low
        for k in (
            "deploy",
            "uptime",
            "sla",
            "monitor",
            "observability",
            "backup",
            "ci/cd",
            "docker",
        )
    ):
        return BriefRequirementCategory.OPERATIONAL
    if any(
        k in low
        for k in (
            "latency",
            "throughput",
            "p95",
            "concurrent",
            "scale",
            "performance",
            "availability",
        )
    ):
        return BriefRequirementCategory.NON_FUNCTIONAL
    if any(
        k in low
        for k in ("must not", "budget", "deadline", "constraint", "limit", "hosting", "residency")
    ):
        return BriefRequirementCategory.CONSTRAINT
    return BriefRequirementCategory.FUNCTIONAL


def _infer_priority(sentence: str) -> RequirementPriority:
    low = sentence.lower()
    if any(k in low for k in ("must", "required", "critical", "mandatory", "essential")):
        return RequirementPriority.MUST
    if any(k in low for k in ("should", "important", "recommended")):
        return RequirementPriority.SHOULD
    if any(k in low for k in ("nice to have", "optional", "could", "later")):
        return RequirementPriority.COULD
    if any(k in low for k in ("out of scope", "exclude", "won't", "do not")):
        return RequirementPriority.WONT
    return RequirementPriority.MUST


class BriefNotFoundError(KeyError):
    """Raised when a requested project brief does not exist."""


class BriefValidationError(ValueError):
    """Raised when a brief mutation violates evidence or prerequisite rules."""


class ProjectBriefStudioEngine:
    """In-memory engine backing the UI-07 Project Brief Studio."""

    def __init__(self) -> None:
        self._briefs: dict[str, ProjectBrief] = {}

    def list_briefs(self, project_id: str | None = None) -> list[ProjectBrief]:
        items = list(self._briefs.values())
        if project_id:
            items = [b for b in items if b.project_id == project_id]
        items.sort(key=lambda b: b.updated_at, reverse=True)
        return items

    def get_brief(self, brief_id: str) -> ProjectBrief:
        brief = self._briefs.get(brief_id)
        if brief is None:
            raise BriefNotFoundError(f"Project brief '{brief_id}' not found.")
        return brief

    def create_brief(self, req: CreateBriefRequest) -> ProjectBrief:
        now = _utcnow_iso()
        summary = (
            req.project_summary.strip()
            if req.project_summary and req.project_summary.strip()
            else self._generate_summary(req.title, req.inputs)
        )
        summary_edited = bool(req.project_summary and req.project_summary.strip())

        brief = ProjectBrief(
            project_id=req.project_id,
            title=req.title.strip(),
            version=1,
            save_status=BriefSaveStatus.SAVED,
            inputs=req.inputs,
            project_summary=summary,
            summary_user_edited=summary_edited,
            created_at=now,
            updated_at=now,
        )
        brief.versions.append(
            BriefVersionSnapshot(
                version=1,
                saved_at=now,
                change_summary="Initial brief draft created",
                inputs=req.inputs.model_copy(deep=True),
                project_summary=summary,
            )
        )
        self._recompute_derived_state(brief)
        self._briefs[brief.id] = brief
        return brief

    def update_brief(self, brief_id: str, req: UpdateBriefRequest) -> ProjectBrief:
        brief = self.get_brief(brief_id)
        now = _utcnow_iso()

        if req.title is not None:
            brief.title = req.title.strip()
        if req.inputs is not None:
            brief.inputs = req.inputs
        if req.project_summary is not None:
            brief.project_summary = req.project_summary.strip()
            brief.summary_user_edited = True
        elif not brief.summary_user_edited:
            brief.project_summary = self._generate_summary(brief.title, brief.inputs)

        brief.version += 1
        brief.save_status = BriefSaveStatus.SAVED
        brief.updated_at = now
        brief.versions.append(
            BriefVersionSnapshot(
                version=brief.version,
                saved_at=now,
                change_summary=req.change_summary or "Auto-saved draft",
                inputs=brief.inputs.model_copy(deep=True),
                project_summary=brief.project_summary,
            )
        )
        self._recompute_derived_state(brief)
        return brief

    def list_versions(self, brief_id: str) -> list[BriefVersionSnapshot]:
        return list(self.get_brief(brief_id).versions)

    def extract_from_freeform(self, brief_id: str, freeform_text: str) -> ProjectBrief:
        """Convert free-form notes into proposed requirements and inferred assumptions.

        Extracted requirements always start in `proposed` status and assumptions
        start in `inferred` status so the user can review, accept, edit, or reject them.
        """
        brief = self.get_brief(brief_id)
        cleaned = freeform_text.strip()
        if not cleaned:
            raise BriefValidationError("Free-form input cannot be empty.")

        brief.inputs.freeform_notes = cleaned
        raw_segments = [
            seg.strip(" -*\t•")
            for seg in re.split(r"[\n.;]+", cleaned)
            if len(seg.strip(" -*\t•")) >= 8
        ]

        existing_descriptions = {_normalize_phrase(r.description) for r in brief.requirements}
        for segment in raw_segments:
            norm = _normalize_phrase(segment)
            if not norm or norm in existing_descriptions:
                continue
            existing_descriptions.add(norm)
            brief.requirements.append(
                BriefRequirement(
                    description=segment,
                    rationale="Proposed from free-form project brief input; review before accepting.",
                    category=_infer_category(segment),
                    priority=_infer_priority(segment),
                    source=BriefRequirementSource.EXTRACTED_FREEFORM,
                    acceptance_criteria=[],
                    status=BriefRequirementStatus.PROPOSED,
                    change_history=[
                        RequirementChangeEntry(
                            actor="brief-studio-extractor",
                            summary="Extracted as proposed requirement from free-form input",
                        )
                    ],
                )
            )

        self._infer_assumptions_from_text(brief, cleaned)
        if not brief.summary_user_edited:
            brief.project_summary = self._generate_summary(brief.title, brief.inputs)

        brief.updated_at = _utcnow_iso()
        self._recompute_derived_state(brief)
        return brief

    def review_assumption(
        self,
        brief_id: str,
        assumption_id: str,
        req: ReviewAssumptionRequest,
    ) -> ProjectBrief:
        brief = self.get_brief(brief_id)
        if req.action == AssumptionStatus.INFERRED:
            raise BriefValidationError("Review action must be 'accepted', 'edited', or 'rejected'.")

        target = next((a for a in brief.assumptions if a.id == assumption_id), None)
        if target is None:
            raise BriefValidationError(f"Assumption '{assumption_id}' not found.")

        if req.action == AssumptionStatus.EDITED:
            if not req.edited_statement or not req.edited_statement.strip():
                raise BriefValidationError("edited_statement is required when action is 'edited'.")
            target.statement = req.edited_statement.strip()

        target.status = req.action
        target.updated_at = _utcnow_iso()
        brief.updated_at = target.updated_at
        self._recompute_derived_state(brief)
        return brief

    def add_requirement(
        self,
        brief_id: str,
        req: CreateRequirementRequest,
    ) -> BriefRequirement:
        brief = self.get_brief(brief_id)
        if req.status == BriefRequirementStatus.VERIFIED:
            self._enforce_verification_evidence(req.acceptance_criteria, req.evidence_links)

        item = BriefRequirement(
            description=req.description.strip(),
            rationale=req.rationale.strip(),
            category=req.category,
            priority=req.priority,
            source=req.source,
            acceptance_criteria=[c.strip() for c in req.acceptance_criteria if c.strip()],
            dependencies=list(req.dependencies),
            status=req.status,
            evidence_links=[e.strip() for e in req.evidence_links if e.strip()],
            owner_agent=req.owner_agent,
            change_history=[
                RequirementChangeEntry(
                    actor="user",
                    summary=f"Created requirement with status '{req.status.value}'",
                )
            ],
        )
        brief.requirements.append(item)
        brief.updated_at = _utcnow_iso()
        self._recompute_derived_state(brief)
        return item

    def update_requirement(
        self,
        brief_id: str,
        req_id: str,
        req: UpdateRequirementRequest,
    ) -> BriefRequirement:
        brief = self.get_brief(brief_id)
        item = next((r for r in brief.requirements if r.id == req_id), None)
        if item is None:
            raise BriefValidationError(f"Requirement '{req_id}' not found.")

        next_criteria = (
            [c.strip() for c in req.acceptance_criteria if c.strip()]
            if req.acceptance_criteria is not None
            else item.acceptance_criteria
        )
        next_evidence = (
            [e.strip() for e in req.evidence_links if e.strip()]
            if req.evidence_links is not None
            else item.evidence_links
        )
        next_status = req.status if req.status is not None else item.status

        if next_status == BriefRequirementStatus.VERIFIED:
            self._enforce_verification_evidence(next_criteria, next_evidence)

        changes: list[str] = []
        if req.description is not None and req.description.strip() != item.description:
            item.description = req.description.strip()
            changes.append("updated description")
        if req.rationale is not None:
            item.rationale = req.rationale.strip()
            changes.append("updated rationale")
        if req.category is not None:
            item.category = req.category
            changes.append(f"category={req.category.value}")
        if req.priority is not None:
            item.priority = req.priority
            changes.append(f"priority={req.priority.value}")
        if req.acceptance_criteria is not None:
            item.acceptance_criteria = next_criteria
            changes.append(f"acceptance_criteria={len(next_criteria)}")
        if req.dependencies is not None:
            item.dependencies = list(req.dependencies)
            changes.append(f"dependencies={len(item.dependencies)}")
        if req.evidence_links is not None:
            item.evidence_links = next_evidence
            changes.append(f"evidence_links={len(next_evidence)}")
        if req.owner_agent is not None:
            item.owner_agent = req.owner_agent
            changes.append(f"owner_agent={req.owner_agent}")
        if req.status is not None and req.status != item.status:
            prev = item.status.value
            item.status = req.status
            changes.append(f"status {prev} -> {req.status.value}")

        if changes:
            item.change_history.append(
                RequirementChangeEntry(
                    actor=req.actor,
                    summary="; ".join(changes),
                )
            )
            brief.updated_at = _utcnow_iso()
            self._recompute_derived_state(brief)

        return item

    def trigger_action(self, brief_id: str, action: BriefActionKind) -> dict[str, object]:
        """Trigger Research, Create Blueprint, or Start Build only when prerequisites pass."""
        brief = self.get_brief(brief_id)
        self._recompute_derived_state(brief)
        readiness = next(r for r in brief.action_readiness if r.action == action)
        if not readiness.ready:
            reasons = readiness.missing_prerequisites + readiness.blocking_diagnostics
            raise BriefValidationError(
                f"Action '{action.value}' prerequisites not met: {'; '.join(reasons)}"
            )

        if action.value not in brief.triggered_actions:
            brief.triggered_actions.append(action.value)
        brief.updated_at = _utcnow_iso()
        return {
            "brief_id": brief.id,
            "action": action.value,
            "status": "accepted",
            "triggered_at": brief.updated_at,
            "version": brief.version,
        }

    # ------------------------------------------------------------------
    # Internal deterministic analysis helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _enforce_verification_evidence(
        acceptance_criteria: list[str],
        evidence_links: list[str],
    ) -> None:
        if not acceptance_criteria:
            raise BriefValidationError(
                "Cannot mark requirement verified without defined acceptance criteria."
            )
        if not evidence_links:
            raise BriefValidationError(
                "Cannot mark requirement verified without linked verification evidence."
            )

    @staticmethod
    def _generate_summary(title: str, inputs: BriefInputs) -> str:
        parts: list[str] = [f"{title}:"]
        if inputs.problem_and_outcome.strip():
            parts.append(inputs.problem_and_outcome.strip())
        else:
            parts.append("Problem and intended outcome not yet specified.")
        if inputs.intended_users.strip():
            parts.append(f"Target users: {inputs.intended_users.strip()}.")
        if inputs.required_features:
            parts.append(
                f"Core scope ({len(inputs.required_features)}): "
                + ", ".join(inputs.required_features[:4])
                + "."
            )
        if inputs.explicit_exclusions:
            parts.append(f"Explicitly excluded: {', '.join(inputs.explicit_exclusions[:3])}.")
        return " ".join(parts)

    def _infer_assumptions_from_text(self, brief: ProjectBrief, text: str) -> None:
        existing = {_normalize_phrase(a.statement) for a in brief.assumptions}
        low = text.lower()
        candidates: list[tuple[str, str, str]] = []

        if not brief.inputs.security_compliance.strip() and any(k in low for k in _SENSITIVE_TERMS):
            candidates.append(
                (
                    "System will enforce role-based access control and audit logging for sensitive workflows.",
                    "Sensitive or auth-adjacent terms appeared in brief notes without explicit security constraints.",
                    "security",
                )
            )
        if not brief.inputs.budget_and_hosting.strip():
            candidates.append(
                (
                    "Standard containerized deployment with bounded API/model usage is acceptable.",
                    "No hosting or budget ceiling was specified in the brief yet.",
                    "hosting",
                )
            )
        if not brief.inputs.scale_performance.strip() and any(
            k in low for k in ("users", "team", "enterprise", "realtime", "stream")
        ):
            candidates.append(
                (
                    "Initial launch targets moderate team concurrency (<500 concurrent users) before multi-region scaling.",
                    "Scale expectations were not quantified in the brief.",
                    "scale",
                )
            )

        for statement, rationale, impact_area in candidates:
            norm = _normalize_phrase(statement)
            if norm not in existing:
                existing.add(norm)
                brief.assumptions.append(
                    InferredAssumption(
                        statement=statement,
                        rationale=rationale,
                        impact_area=impact_area,
                        status=AssumptionStatus.INFERRED,
                    )
                )

    def _recompute_derived_state(self, brief: ProjectBrief) -> None:
        brief.diagnostics = self._analyze_diagnostics(brief)
        brief.action_readiness = self._evaluate_action_readiness(brief)

    def _analyze_diagnostics(self, brief: ProjectBrief) -> list[BriefDiagnostic]:
        diagnostics: list[BriefDiagnostic] = []
        inp = brief.inputs

        # 1. Required core input check
        if not inp.problem_and_outcome.strip():
            diagnostics.append(
                BriefDiagnostic(
                    kind=DiagnosticKind.MISSING_CONSTRAINT,
                    severity=ContradictionSeverity.BLOCKING,
                    field_ref="problem_and_outcome",
                    message="Problem statement and intended outcome are required before downstream actions.",
                    suggestion="Describe the core problem and measurable outcome in plain language.",
                )
            )

        # 2. Contradiction check: overlapping required features & explicit exclusions
        req_norm = {_normalize_phrase(f): f for f in inp.required_features if f.strip()}
        for excl in inp.explicit_exclusions:
            excl_n = _normalize_phrase(excl)
            if not excl_n:
                continue
            for r_norm, r_orig in req_norm.items():
                if excl_n == r_norm or (
                    len(excl_n) >= 4 and (excl_n in r_norm or r_norm in excl_n)
                ):
                    diagnostics.append(
                        BriefDiagnostic(
                            kind=DiagnosticKind.CONTRADICTION,
                            severity=ContradictionSeverity.BLOCKING,
                            field_ref="required_features",
                            message=f"Contradiction between required feature '{r_orig}' and explicit exclusion '{excl}'.",
                            suggestion="Remove the item from either required features or explicit exclusions.",
                        )
                    )

        # 3. Missing material security constraint when sensitive terms are present
        combined_text = " ".join(
            [
                inp.problem_and_outcome,
                inp.intended_users,
                inp.freeform_notes,
                *inp.required_features,
                *inp.core_workflows,
            ]
        ).lower()
        if (
            any(k in combined_text for k in _SENSITIVE_TERMS)
            and not inp.security_compliance.strip()
        ):
            diagnostics.append(
                BriefDiagnostic(
                    kind=DiagnosticKind.MISSING_CONSTRAINT,
                    severity=ContradictionSeverity.WARNING,
                    field_ref="security_compliance",
                    message="Brief references sensitive data or auth without security/compliance constraints.",
                    suggestion="Specify data residency, authentication, privacy, or compliance requirements.",
                )
            )

        # 4. Ambiguity detection for unquantified terms
        matched_ambiguous = sorted(
            {
                term
                for term in _AMBIGUOUS_TERMS
                if re.search(rf"\b{re.escape(term)}\b", combined_text)
            }
        )
        if matched_ambiguous and not inp.scale_performance.strip() and not inp.success_criteria:
            diagnostics.append(
                BriefDiagnostic(
                    kind=DiagnosticKind.AMBIGUITY,
                    severity=ContradictionSeverity.WARNING,
                    field_ref="success_criteria",
                    message=f"Unquantified terms detected ({', '.join(matched_ambiguous[:4])}) without measurable criteria.",
                    suggestion="Add concrete targets (e.g., p95 latency, user volume, or acceptance criteria).",
                )
            )

        # 5. Risk: unreviewed inferred assumptions
        unreviewed = [a for a in brief.assumptions if a.status == AssumptionStatus.INFERRED]
        if unreviewed:
            diagnostics.append(
                BriefDiagnostic(
                    kind=DiagnosticKind.RISK,
                    severity=ContradictionSeverity.WARNING,
                    field_ref="assumptions",
                    message=f"{len(unreviewed)} inferred assumption(s) have not been reviewed yet.",
                    suggestion="Accept, edit, or reject each inferred assumption before finalizing the blueprint.",
                )
            )

        # 6. Risk: accepted requirements missing acceptance criteria
        missing_ac = [
            r
            for r in brief.requirements
            if r.status == BriefRequirementStatus.ACCEPTED and not r.acceptance_criteria
        ]
        if missing_ac:
            diagnostics.append(
                BriefDiagnostic(
                    kind=DiagnosticKind.RISK,
                    severity=ContradictionSeverity.WARNING,
                    field_ref="requirements",
                    message=f"{len(missing_ac)} accepted requirement(s) lack explicit acceptance criteria.",
                    suggestion="Add testable acceptance criteria before starting the build.",
                )
            )

        return diagnostics

    def _evaluate_action_readiness(self, brief: ProjectBrief) -> list[BriefActionReadiness]:
        blocking_contradictions = [
            d.message
            for d in brief.diagnostics
            if d.severity == ContradictionSeverity.BLOCKING
            and d.kind == DiagnosticKind.CONTRADICTION
        ]
        has_problem = bool(brief.inputs.problem_and_outcome.strip())
        accepted_reqs = [
            r
            for r in brief.requirements
            if r.status
            in {
                BriefRequirementStatus.ACCEPTED,
                BriefRequirementStatus.IN_PROGRESS,
                BriefRequirementStatus.IMPLEMENTED,
                BriefRequirementStatus.VERIFIED,
            }
        ]
        unreviewed_assumptions = [
            a for a in brief.assumptions if a.status == AssumptionStatus.INFERRED
        ]

        # 1. Research
        research_missing: list[str] = []
        if not has_problem:
            research_missing.append("Define problem statement and intended outcome")
        research_ready = not research_missing

        # 2. Create Blueprint
        bp_missing: list[str] = []
        if not has_problem:
            bp_missing.append("Define problem statement and intended outcome")
        if not accepted_reqs:
            bp_missing.append("Accept at least one structured requirement")
        if unreviewed_assumptions:
            bp_missing.append(f"Review {len(unreviewed_assumptions)} inferred assumption(s)")
        bp_ready = not bp_missing and not blocking_contradictions

        # 3. Start Build
        build_missing = list(bp_missing)
        if not brief.inputs.success_criteria:
            build_missing.append("Define at least one success criterion")
        reqs_without_ac = [r for r in accepted_reqs if not r.acceptance_criteria]
        if reqs_without_ac:
            build_missing.append(
                f"Add acceptance criteria to {len(reqs_without_ac)} accepted requirement(s)"
            )
        build_ready = not build_missing and not blocking_contradictions

        return [
            BriefActionReadiness(
                action=BriefActionKind.RESEARCH,
                label="Research",
                ready=research_ready,
                missing_prerequisites=research_missing,
                blocking_diagnostics=[],
            ),
            BriefActionReadiness(
                action=BriefActionKind.CREATE_BLUEPRINT,
                label="Create Blueprint",
                ready=bp_ready,
                missing_prerequisites=bp_missing,
                blocking_diagnostics=blocking_contradictions,
            ),
            BriefActionReadiness(
                action=BriefActionKind.START_BUILD,
                label="Start Build",
                ready=build_ready,
                missing_prerequisites=build_missing,
                blocking_diagnostics=blocking_contradictions,
            ),
        ]
