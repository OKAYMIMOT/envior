"""P1-03: Consequential Clarification Engine.

Ask fewer, better questions by:
- Estimating whether an unknown changes architecture, security, cost, or acceptance.
- Skipping questions already answered in the brief or project state.
- Ranking consequential questions by expected impact and grouping them without
  overwhelming the user.
- Auto-resolving low-impact / optional unknowns with disclosed safe defaults.
- Recording full provenance for answers, assumptions, and decisions.
- Reopening clarification when a new fact invalidates an earlier assumption.
- Providing benchmark metrics for user-effort and missed-critical-unknown rates.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from workers.foundry.intake import parse_requirements


class ImpactDimension(StrEnum):
    ARCHITECTURE = "architecture"
    SECURITY = "security"
    COST = "cost"
    ACCEPTANCE = "acceptance"


class ProvenanceSource(StrEnum):
    BRIEF = "brief"
    PROJECT_STATE = "project_state"
    USER_ANSWER = "user_answer"
    SAFE_DEFAULT = "safe_default"
    INVALIDATION_REOPEN = "invalidation_reopen"


class UnknownStatus(StrEnum):
    OPEN = "open"
    ANSWERED = "answered"
    ASSUMED_DEFAULT = "assumed_default"
    INVALIDATED = "invalidated"
    REOPENED = "reopened"


_DIMENSION_WEIGHTS: dict[ImpactDimension, float] = {
    ImpactDimension.ARCHITECTURE: 0.40,
    ImpactDimension.SECURITY: 0.30,
    ImpactDimension.ACCEPTANCE: 0.20,
    ImpactDimension.COST: 0.10,
}

# Threshold above which an unknown is considered consequential and worth asking
CONSEQUENTIAL_THRESHOLD = 0.45
ARCHITECTURE_CRITICAL_THRESHOLD = 0.50


class ProvenanceRecord(BaseModel):
    source_type: ProvenanceSource
    source_ref: str
    recorded_at: str = Field(
        default_factory=lambda: datetime.now(UTC).isoformat()
    )
    actor: str = "clarification_engine"
    rationale: str = ""


class ImpactEstimate(BaseModel):
    architecture: float = Field(default=0.0, ge=0.0, le=1.0)
    security: float = Field(default=0.0, ge=0.0, le=1.0)
    cost: float = Field(default=0.0, ge=0.0, le=1.0)
    acceptance: float = Field(default=0.0, ge=0.0, le=1.0)

    @property
    def expected_impact(self) -> float:
        score = (
            self.architecture * _DIMENSION_WEIGHTS[ImpactDimension.ARCHITECTURE]
            + self.security * _DIMENSION_WEIGHTS[ImpactDimension.SECURITY]
            + self.acceptance * _DIMENSION_WEIGHTS[ImpactDimension.ACCEPTANCE]
            + self.cost * _DIMENSION_WEIGHTS[ImpactDimension.COST]
        )
        return round(min(1.0, max(0.0, score)), 4)

    @property
    def changes_architecture(self) -> bool:
        return self.architecture >= ARCHITECTURE_CRITICAL_THRESHOLD

    @property
    def affected_dimensions(self) -> list[ImpactDimension]:
        dims: list[ImpactDimension] = []
        if self.architecture > 0.0:
            dims.append(ImpactDimension.ARCHITECTURE)
        if self.security > 0.0:
            dims.append(ImpactDimension.SECURITY)
        if self.cost > 0.0:
            dims.append(ImpactDimension.COST)
        if self.acceptance > 0.0:
            dims.append(ImpactDimension.ACCEPTANCE)
        return dims


class UnknownCandidate(BaseModel):
    unknown_id: str
    key: str
    question: str
    topic: str = "general"
    is_optional: bool = False
    safe_default: Any = None
    default_rationale: str = ""
    brief_keywords: list[str] = Field(default_factory=list)
    state_keys: list[str] = Field(default_factory=list)
    invalidation_triggers: list[str] = Field(default_factory=list)
    impact: ImpactEstimate = Field(default_factory=ImpactEstimate)


class ClarificationQuestion(BaseModel):
    unknown_id: str
    key: str
    question: str
    topic: str
    expected_impact: float
    changes_architecture: bool
    affected_dimensions: list[ImpactDimension]
    is_blocking: bool
    reopened_reason: str | None = None


class QuestionGroup(BaseModel):
    topic: str
    max_impact: float
    questions: list[ClarificationQuestion]


class AssumptionRecord(BaseModel):
    unknown_id: str
    key: str
    assumed_value: Any
    disclosed: bool = True
    rationale: str
    status: UnknownStatus = UnknownStatus.ASSUMED_DEFAULT
    invalidation_triggers: list[str] = Field(default_factory=list)
    provenance: ProvenanceRecord


class DecisionRecord(BaseModel):
    unknown_id: str
    key: str
    value: Any
    status: UnknownStatus = UnknownStatus.ANSWERED
    provenance: ProvenanceRecord


class ClarificationSession(BaseModel):
    session_id: str
    project_name: str
    brief: str
    project_state: dict[str, Any] = Field(default_factory=dict)
    max_questions_per_batch: int = 5
    question_groups: list[QuestionGroup] = Field(default_factory=list)
    assumptions: list[AssumptionRecord] = Field(default_factory=list)
    decisions: list[DecisionRecord] = Field(default_factory=list)
    architecture_changing_ambiguities: list[str] = Field(default_factory=list)
    reopened_questions: list[ClarificationQuestion] = Field(default_factory=list)
    audit_log: list[ProvenanceRecord] = Field(default_factory=list)

    @property
    def total_questions_asked(self) -> int:
        return sum(len(g.questions) for g in self.question_groups)

    @property
    def is_blocked(self) -> bool:
        return any(
            q.is_blocking for g in self.question_groups for q in g.questions
        )


def default_unknown_catalog() -> list[UnknownCandidate]:
    """Built-in catalog of common software-foundry unknowns with impact profiles."""
    return [
        UnknownCandidate(
            unknown_id="unk-tenancy",
            key="tenancy_model",
            question="Should the system support multi-tenant isolation or single-tenant deployment?",
            topic="architecture",
            is_optional=False,
            safe_default="single_tenant",
            default_rationale="Default to single-tenant unless multi-tenant isolation is required.",
            brief_keywords=["multi-tenant", "multitenant", "single-tenant", "tenant"],
            state_keys=["tenancy_model", "multi_tenant"],
            invalidation_triggers=["multi_tenant", "tenant_isolation", "enterprise_orgs"],
            impact=ImpactEstimate(architecture=0.95, security=0.85, cost=0.50, acceptance=0.70),
        ),
        UnknownCandidate(
            unknown_id="unk-auth",
            key="auth_strategy",
            question="Which authentication and authorization model is required (RBAC, OAuth2/OIDC, API keys)?",
            topic="security",
            is_optional=False,
            safe_default="rbac_jwt",
            default_rationale="Standard RBAC with JWT for authenticated APIs.",
            brief_keywords=["oauth", "oidc", "rbac", "jwt", "saml", "api key", "auth"],
            state_keys=["auth_strategy", "auth_mode"],
            invalidation_triggers=["sso_required", "hipaa", "soc2", "public_anonymous"],
            impact=ImpactEstimate(architecture=0.75, security=0.95, cost=0.20, acceptance=0.80),
        ),
        UnknownCandidate(
            unknown_id="unk-persistence",
            key="data_persistence",
            question="What durability and data-residency guarantees are required for primary storage?",
            topic="architecture",
            is_optional=False,
            safe_default="postgres_standard",
            default_rationale="PostgreSQL with standard ACID durability.",
            brief_keywords=["postgres", "sqlite", "dynamodb", "mongodb", "data residency", "gdpr"],
            state_keys=["database", "data_persistence", "data_residency"],
            invalidation_triggers=["gdpr_eu_only", "high_write_throughput", "offline_first"],
            impact=ImpactEstimate(architecture=0.85, security=0.60, cost=0.60, acceptance=0.65),
        ),
        UnknownCandidate(
            unknown_id="unk-billing",
            key="billing_integration",
            question="Does this product require real payment/subscription billing integration?",
            topic="cost_scope",
            is_optional=True,
            safe_default="none",
            default_rationale="No payment gateway wired until monetization is requested.",
            brief_keywords=["stripe", "billing", "subscription", "payment", "checkout"],
            state_keys=["billing_integration", "stripe_enabled"],
            invalidation_triggers=["monetization_enabled", "stripe_required", "paid_tiers"],
            impact=ImpactEstimate(architecture=0.55, security=0.70, cost=0.80, acceptance=0.60),
        ),
        UnknownCandidate(
            unknown_id="unk-pagination",
            key="pagination_style",
            question="Should list endpoints use cursor-based or offset-based pagination?",
            topic="api_ergonomics",
            is_optional=True,
            safe_default="offset_limit",
            default_rationale="Offset/limit pagination is simple and sufficient for standard CRUD lists.",
            brief_keywords=["cursor pagination", "offset pagination"],
            state_keys=["pagination_style"],
            invalidation_triggers=["million_row_feeds", "realtime_cursor_required"],
            impact=ImpactEstimate(architecture=0.15, security=0.0, cost=0.10, acceptance=0.20),
        ),
        UnknownCandidate(
            unknown_id="unk-theme",
            key="ui_color_theme",
            question="Do you prefer a light or dark default color theme?",
            topic="ux_polish",
            is_optional=True,
            safe_default="system_default",
            default_rationale="Follow OS prefers-color-scheme with accessible contrast tokens.",
            brief_keywords=["dark mode", "light mode", "dark theme", "light theme"],
            state_keys=["ui_color_theme", "theme"],
            invalidation_triggers=["brand_guideline_override"],
            impact=ImpactEstimate(architecture=0.0, security=0.0, cost=0.0, acceptance=0.15),
        ),
    ]


def _already_answered(
    candidate: UnknownCandidate,
    brief_lower: str,
    project_state: dict[str, Any],
    parsed_intake: dict[str, Any],
) -> tuple[bool, Any, ProvenanceSource | None, str]:
    """Check if an unknown is already answered by project_state, intake, or brief."""
    for sk in candidate.state_keys:
        if sk in project_state and project_state[sk] is not None:
            return (
                True,
                project_state[sk],
                ProvenanceSource.PROJECT_STATE,
                f"project_state.{sk}",
            )

    if candidate.key in project_state and project_state[candidate.key] is not None:
        return (
            True,
            project_state[candidate.key],
            ProvenanceSource.PROJECT_STATE,
            f"project_state.{candidate.key}",
        )

    # Check intake constraints/actors
    if candidate.key == "tenancy_model" and "tenant_member" in parsed_intake.get("actors", []):
        return True, "multi_tenant", ProvenanceSource.BRIEF, "intake.actors:tenant_member"
    if candidate.key == "auth_strategy" and "rbac_enforced" in parsed_intake.get("constraints", []):
        return True, "rbac", ProvenanceSource.BRIEF, "intake.constraints:rbac_enforced"

    for kw in candidate.brief_keywords:
        if kw.lower() in brief_lower:
            return True, kw, ProvenanceSource.BRIEF, f"brief_keyword:{kw}"

    return False, None, None, ""


class ConsequentialClarificationEngine:
    """Evaluates unknowns, asks only consequential questions, and tracks provenance."""

    def __init__(
        self,
        consequential_threshold: float = CONSEQUENTIAL_THRESHOLD,
        max_questions_per_batch: int = 5,
    ) -> None:
        self.consequential_threshold = consequential_threshold
        self.max_questions_per_batch = max_questions_per_batch

    def analyze(
        self,
        session_id: str,
        project_name: str,
        brief: str,
        project_state: dict[str, Any] | None = None,
        candidates: list[UnknownCandidate] | None = None,
    ) -> ClarificationSession:
        state = dict(project_state or {})
        unknowns = list(candidates) if candidates is not None else default_unknown_catalog()
        parsed_intake = parse_requirements(project_name, brief)
        brief_lower = brief.lower()

        decisions: list[DecisionRecord] = []
        assumptions: list[AssumptionRecord] = []
        raw_questions: list[ClarificationQuestion] = []
        arch_ambiguities: list[str] = []
        audit_log: list[ProvenanceRecord] = []

        for cand in unknowns:
            answered, value, source_type, source_ref = _already_answered(
                cand, brief_lower, state, parsed_intake
            )
            if answered and source_type is not None:
                prov = ProvenanceRecord(
                    source_type=source_type,
                    source_ref=source_ref,
                    rationale=f"Resolved automatically from {source_type.value}.",
                )
                decisions.append(
                    DecisionRecord(
                        unknown_id=cand.unknown_id,
                        key=cand.key,
                        value=value,
                        status=UnknownStatus.ANSWERED,
                        provenance=prov,
                    )
                )
                audit_log.append(prov)
                continue

            impact_score = cand.impact.expected_impact
            changes_arch = cand.impact.changes_architecture

            # Low-impact or optional non-critical unknowns get disclosed safe defaults
            is_consequential = (
                impact_score >= self.consequential_threshold or changes_arch
            )
            if not is_consequential or (cand.is_optional and not changes_arch):
                prov = ProvenanceRecord(
                    source_type=ProvenanceSource.SAFE_DEFAULT,
                    source_ref=f"default:{cand.key}",
                    rationale=cand.default_rationale
                    or f"Low-impact unknown (score={impact_score}); using disclosed safe default.",
                )
                assumptions.append(
                    AssumptionRecord(
                        unknown_id=cand.unknown_id,
                        key=cand.key,
                        assumed_value=cand.safe_default,
                        disclosed=True,
                        rationale=prov.rationale,
                        status=UnknownStatus.ASSUMED_DEFAULT,
                        invalidation_triggers=list(cand.invalidation_triggers),
                        provenance=prov,
                    )
                )
                audit_log.append(prov)
                continue

            if changes_arch:
                arch_ambiguities.append(cand.key)

            raw_questions.append(
                ClarificationQuestion(
                    unknown_id=cand.unknown_id,
                    key=cand.key,
                    question=cand.question,
                    topic=cand.topic,
                    expected_impact=impact_score,
                    changes_architecture=changes_arch,
                    affected_dimensions=cand.impact.affected_dimensions,
                    is_blocking=not cand.is_optional,
                )
            )

        # Rank by expected impact descending, cap to max_questions_per_batch
        raw_questions.sort(
            key=lambda q: (q.changes_architecture, q.expected_impact), reverse=True
        )
        selected_questions = raw_questions[: self.max_questions_per_batch]

        # Group related questions by topic
        grouped: dict[str, list[ClarificationQuestion]] = {}
        for q in selected_questions:
            grouped.setdefault(q.topic, []).append(q)

        question_groups = [
            QuestionGroup(
                topic=topic,
                max_impact=max(q.expected_impact for q in qs),
                questions=qs,
            )
            for topic, qs in grouped.items()
        ]
        question_groups.sort(key=lambda g: g.max_impact, reverse=True)

        return ClarificationSession(
            session_id=session_id,
            project_name=project_name,
            brief=brief,
            project_state=state,
            max_questions_per_batch=self.max_questions_per_batch,
            question_groups=question_groups,
            assumptions=assumptions,
            decisions=decisions,
            architecture_changing_ambiguities=arch_ambiguities,
            audit_log=audit_log,
        )

    def record_answer(
        self,
        session: ClarificationSession,
        unknown_id: str,
        answer_value: Any,
        actor: str = "user",
        rationale: str = "",
    ) -> DecisionRecord:
        """Record a user answer with provenance and remove it from open questions."""
        matched_key = unknown_id
        for group in session.question_groups:
            remaining: list[ClarificationQuestion] = []
            for q in group.questions:
                if q.unknown_id == unknown_id:
                    matched_key = q.key
                else:
                    remaining.append(q)
            group.questions = remaining
        session.question_groups = [g for g in session.question_groups if g.questions]

        prov = ProvenanceRecord(
            source_type=ProvenanceSource.USER_ANSWER,
            source_ref=f"session:{session.session_id}:answer:{unknown_id}",
            actor=actor,
            rationale=rationale or "User provided explicit clarification answer.",
        )
        decision = DecisionRecord(
            unknown_id=unknown_id,
            key=matched_key,
            value=answer_value,
            status=UnknownStatus.ANSWERED,
            provenance=prov,
        )
        session.decisions.append(decision)
        session.project_state[matched_key] = answer_value
        session.audit_log.append(prov)
        return decision

    def reopen_on_new_fact(
        self,
        session: ClarificationSession,
        fact_key: str,
        fact_value: Any,
        source_ref: str = "new_fact",
    ) -> list[ClarificationQuestion]:
        """Invalidate conflicting assumptions and reopen clarification questions."""
        reopened: list[ClarificationQuestion] = []
        fact_token = f"{fact_key}".lower()
        fact_val_str = str(fact_value).lower()

        for assumption in session.assumptions:
            if assumption.status == UnknownStatus.INVALIDATED:
                continue
            triggers = [t.lower() for t in assumption.invalidation_triggers]
            triggered = (
                assumption.key.lower() == fact_token
                or fact_token in triggers
                or any(t in fact_val_str for t in triggers)
            )
            if not triggered:
                continue

            assumption.status = UnknownStatus.INVALIDATED
            prov = ProvenanceRecord(
                source_type=ProvenanceSource.INVALIDATION_REOPEN,
                source_ref=source_ref,
                rationale=(
                    f"Assumption '{assumption.key}={assumption.assumed_value}' "
                    f"invalidated by new fact '{fact_key}={fact_value}'."
                ),
            )
            session.audit_log.append(prov)

            q = ClarificationQuestion(
                unknown_id=assumption.unknown_id,
                key=assumption.key,
                question=(
                    f"Earlier assumption '{assumption.key}={assumption.assumed_value}' "
                    f"is invalidated by '{fact_key}={fact_value}'. Please confirm the new requirement."
                ),
                topic="reopened",
                expected_impact=0.85,
                changes_architecture=True,
                affected_dimensions=[
                    ImpactDimension.ARCHITECTURE,
                    ImpactDimension.ACCEPTANCE,
                ],
                is_blocking=True,
                reopened_reason=prov.rationale,
            )
            reopened.append(q)
            session.reopened_questions.append(q)

        if reopened:
            session.question_groups.insert(
                0,
                QuestionGroup(
                    topic="reopened",
                    max_impact=max(q.expected_impact for q in reopened),
                    questions=reopened,
                ),
            )
        return reopened


class BenchmarkCase(BaseModel):
    case_id: str
    project_name: str
    brief: str
    project_state: dict[str, Any] = Field(default_factory=dict)
    expected_critical_unknown_keys: list[str] = Field(default_factory=list)
    expected_optional_unknown_keys: list[str] = Field(default_factory=list)
    candidates: list[UnknownCandidate] | None = None


class BenchmarkReport(BaseModel):
    total_cases: int
    avg_questions_asked: float
    user_effort_score: float
    missed_critical_unknown_count: int
    total_critical_unknown_count: int
    missed_critical_unknown_rate: float
    critical_recall: float
    auto_resolved_optional_rate: float
    provenance_completeness_rate: float


def evaluate_clarification_benchmark(
    cases: list[BenchmarkCase],
    engine: ConsequentialClarificationEngine | None = None,
) -> BenchmarkReport:
    """Measure user-effort and missed-critical-unknown rates across benchmark cases."""
    eng = engine or ConsequentialClarificationEngine()
    total_questions = 0
    total_critical = 0
    missed_critical = 0
    total_optional = 0
    auto_resolved_optional = 0
    total_records = 0
    records_with_provenance = 0

    for case in cases:
        session = eng.analyze(
            session_id=f"bench-{case.case_id}",
            project_name=case.project_name,
            brief=case.brief,
            project_state=case.project_state,
            candidates=case.candidates,
        )
        asked_keys = {
            q.key for g in session.question_groups for q in g.questions
        }
        assumed_keys = {a.key for a in session.assumptions}

        total_questions += session.total_questions_asked
        for crit in case.expected_critical_unknown_keys:
            total_critical += 1
            if crit not in asked_keys:
                missed_critical += 1

        for opt in case.expected_optional_unknown_keys:
            total_optional += 1
            if opt in assumed_keys and opt not in asked_keys:
                auto_resolved_optional += 1

        for rec in list(session.assumptions) + list(session.decisions):
            total_records += 1
            if rec.provenance and rec.provenance.source_ref:
                records_with_provenance += 1

    n = max(1, len(cases))
    avg_q = round(total_questions / n, 4)
    # Normalized user effort: lower is better (0.0 = 0 questions, 1.0 = max batch)
    user_effort = round(min(1.0, avg_q / max(1, eng.max_questions_per_batch)), 4)
    missed_rate = round(missed_critical / max(1, total_critical), 4) if total_critical else 0.0
    opt_rate = round(auto_resolved_optional / max(1, total_optional), 4) if total_optional else 1.0
    prov_rate = round(records_with_provenance / max(1, total_records), 4) if total_records else 1.0

    return BenchmarkReport(
        total_cases=len(cases),
        avg_questions_asked=avg_q,
        user_effort_score=user_effort,
        missed_critical_unknown_count=missed_critical,
        total_critical_unknown_count=total_critical,
        missed_critical_unknown_rate=missed_rate,
        critical_recall=round(1.0 - missed_rate, 4),
        auto_resolved_optional_rate=opt_rate,
        provenance_completeness_rate=prov_rate,
    )
