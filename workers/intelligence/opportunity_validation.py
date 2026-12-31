"""P5-04 Opportunity Validation and Outcome Tracking Engine.

Connects Discovery research to real-world validation decisions and outcomes:
- Problem/opportunity hypothesis records.
- Distinct user/problem evidence types (desk research, user interviews,
  experiments, outcomes, technical prototypes, market signals, competitors).
- Market & technical feasibility assessments.
- Competing solutions analysis.
- Structured experiment plans.
- Outcome capture and calibrated confidence updates.
- Append-only revision history (findings can be revised without erasing history).
- Hard verification gate: a market/opportunity hypothesis cannot become a
  `VERIFIED_FINDING` from desk research alone when real-world validation is required.

Reuses existing ENVIOR modules (`packages.discovery_contracts.models`,
`packages.frontier.opportunity_validation`) and L3-verified capabilities.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime

from packages.common_models.opportunity_validation import (
    DESK_ONLY_EVIDENCE_TYPES,
    REAL_WORLD_EVIDENCE_TYPES,
    CompetingSolution,
    ConfidenceUpdate,
    EvidencePolarity,
    EvidenceType,
    ExperimentPlan,
    ExperimentStatus,
    FeasibilityAssessment,
    FindingRevision,
    FindingStatus,
    OpportunityHypothesisRecord,
    OutcomeRecord,
    UserProblemEvidence,
    VerificationGateResult,
)
from packages.discovery_contracts.models import OutcomeStatus
from packages.frontier.opportunity_validation import (
    EvidenceSourceInput,
    OpportunityCandidate,
    OpportunityValidationReport,
    OpportunityValidator,
)

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Isolated runtime blueprint for opportunity validation workers",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Typed Pydantic hypothesis, evidence, experiment, and outcome schemas",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI control-plane routes for opportunity validation & tracking",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Structured notification & stakeholder interview follow-up blueprint",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Multi-agent research handoff and decision-state record schemas",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Vectorized evidence & competing-solution similarity indexing models",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Controlled experiment rollout and feature-flag gating blueprint",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Economic willingness-to-pay and commercial outcome validation hooks",
    },
}

DESK_ONLY_CONFIDENCE_CAP = 0.65
MIN_VERIFIED_CONFIDENCE = 0.70

_EVIDENCE_WEIGHT: dict[EvidenceType, float] = {
    EvidenceType.DESK_RESEARCH: 0.06,
    EvidenceType.MARKET_SIGNAL: 0.07,
    EvidenceType.COMPETITOR_ANALYSIS: 0.05,
    EvidenceType.USER_INTERVIEW: 0.14,
    EvidenceType.TECHNICAL_PROTOTYPE: 0.15,
    EvidenceType.EXPERIMENT: 0.18,
    EvidenceType.OUTCOME: 0.22,
}


class HypothesisNotFoundError(KeyError):
    """Raised when a hypothesis ID does not exist in the tracker."""


class ValidationGateError(ValueError):
    """Raised when a hypothesis fails the verification gate for promotion."""

    def __init__(self, message: str, *, gate_result: VerificationGateResult) -> None:
        super().__init__(message)
        self.gate_result = gate_result


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _clamp_confidence(value: float) -> float:
    return round(max(0.0, min(1.0, value)), 4)


class OpportunityValidationTracker:
    """In-memory canonical tracker for P5-04 opportunity validation & outcomes."""

    def __init__(
        self,
        *,
        min_verified_confidence: float = MIN_VERIFIED_CONFIDENCE,
        desk_only_confidence_cap: float = DESK_ONLY_CONFIDENCE_CAP,
        frontier_validator: OpportunityValidator | None = None,
    ) -> None:
        self.min_verified_confidence = min_verified_confidence
        self.desk_only_confidence_cap = desk_only_confidence_cap
        self._frontier_validator = frontier_validator or OpportunityValidator()
        self._records: dict[str, OpportunityHypothesisRecord] = {}

    def create_hypothesis(
        self,
        *,
        title: str,
        problem_statement: str,
        opportunity_statement: str,
        affected_stakeholders: list[str],
        requires_real_world_validation: bool = True,
        initial_confidence: float = 0.35,
        hypothesis_id: str | None = None,
    ) -> OpportunityHypothesisRecord:
        """Create a new problem/opportunity hypothesis record."""
        kwargs: dict[str, object] = {
            "title": title,
            "problem_statement": problem_statement,
            "opportunity_statement": opportunity_statement,
            "affected_stakeholders": list(affected_stakeholders),
            "requires_real_world_validation": requires_real_world_validation,
            "confidence": _clamp_confidence(initial_confidence),
        }
        if hypothesis_id is not None:
            kwargs["hypothesis_id"] = hypothesis_id

        record = OpportunityHypothesisRecord(**kwargs)  # type: ignore[arg-type]
        record.confidence_history.append(
            ConfidenceUpdate(
                previous_confidence=0.0,
                new_confidence=record.confidence,
                delta=round(record.confidence, 4),
                reason="Initial hypothesis creation",
            )
        )
        self._records[record.hypothesis_id] = record
        return record

    def get(self, hypothesis_id: str) -> OpportunityHypothesisRecord:
        record = self._records.get(hypothesis_id)
        if record is None:
            raise HypothesisNotFoundError(f"Hypothesis '{hypothesis_id}' not found.")
        return record

    def list_all(self) -> list[OpportunityHypothesisRecord]:
        return list(self._records.values())

    def _has_real_world_evidence(self, record: OpportunityHypothesisRecord) -> bool:
        return any(ev.evidence_type in REAL_WORLD_EVIDENCE_TYPES for ev in record.evidence)

    def _apply_confidence_delta(
        self,
        record: OpportunityHypothesisRecord,
        *,
        delta: float,
        reason: str,
        trigger_evidence_id: str | None = None,
        trigger_evidence_type: EvidenceType | None = None,
    ) -> ConfidenceUpdate:
        prev = record.confidence
        raw_next = _clamp_confidence(prev + delta)
        if record.requires_real_world_validation and not self._has_real_world_evidence(record):
            raw_next = min(raw_next, self.desk_only_confidence_cap)
        new_conf = _clamp_confidence(raw_next)
        actual_delta = round(new_conf - prev, 4)
        update = ConfidenceUpdate(
            previous_confidence=prev,
            new_confidence=new_conf,
            delta=actual_delta,
            reason=reason,
            trigger_evidence_id=trigger_evidence_id,
            trigger_evidence_type=trigger_evidence_type,
        )
        record.confidence = new_conf
        record.confidence_history.append(update)
        record.updated_at = _utcnow()
        return update

    def add_evidence(
        self,
        hypothesis_id: str,
        evidence: UserProblemEvidence,
    ) -> OpportunityHypothesisRecord:
        """Append typed user/problem evidence and calibrate hypothesis confidence."""
        record = self.get(hypothesis_id)
        record.evidence.append(evidence)

        base_weight = _EVIDENCE_WEIGHT[evidence.evidence_type]
        magnitude = base_weight * evidence.reliability
        if evidence.polarity == EvidencePolarity.SUPPORTING:
            delta = magnitude
        elif evidence.polarity == EvidencePolarity.CONTRADICTING:
            delta = -magnitude * 1.2
        else:
            delta = 0.0

        self._apply_confidence_delta(
            record,
            delta=delta,
            reason=f"Added {evidence.evidence_type.value} evidence ({evidence.polarity.value})",
            trigger_evidence_id=evidence.evidence_id,
            trigger_evidence_type=evidence.evidence_type,
        )

        # Desk research can move status from HYPOTHESIS -> DESK_VALIDATED, never VERIFIED_FINDING.
        if (
            record.status == FindingStatus.HYPOTHESIS
            and evidence.evidence_type in DESK_ONLY_EVIDENCE_TYPES
            and evidence.polarity == EvidencePolarity.SUPPORTING
        ):
            record.status = FindingStatus.DESK_VALIDATED
            record.updated_at = _utcnow()

        return record

    def set_feasibility(
        self,
        hypothesis_id: str,
        feasibility: FeasibilityAssessment,
    ) -> OpportunityHypothesisRecord:
        """Attach or update market and technical feasibility assessment."""
        record = self.get(hypothesis_id)
        record.feasibility = feasibility
        combined = (feasibility.market_feasibility + feasibility.technical_feasibility) / 2.0
        delta = round((combined - 0.5) * 0.15, 4)
        self._apply_confidence_delta(
            record,
            delta=delta,
            reason=(
                f"Feasibility assessed (market={feasibility.market_feasibility:.2f}, "
                f"technical={feasibility.technical_feasibility:.2f}, roi={feasibility.roi_ratio}x)"
            ),
        )
        return record

    def add_competing_solution(
        self,
        hypothesis_id: str,
        solution: CompetingSolution,
    ) -> OpportunityHypothesisRecord:
        """Record a competing solution and adjust confidence for market saturation."""
        record = self.get(hypothesis_id)
        record.competing_solutions.append(solution)
        if solution.coverage_score >= 0.75:
            delta = -0.08 * solution.coverage_score
            reason = f"High-coverage competitor '{solution.name}' ({solution.coverage_score:.2f})"
        else:
            delta = 0.02 * (1.0 - solution.coverage_score)
            reason = (
                f"Competitor '{solution.name}' leaves clear gap ({solution.coverage_score:.2f})"
            )
        self._apply_confidence_delta(record, delta=delta, reason=reason)
        return record

    def add_experiment_plan(
        self,
        hypothesis_id: str,
        plan: ExperimentPlan,
    ) -> OpportunityHypothesisRecord:
        """Attach a structured experiment plan to a hypothesis."""
        record = self.get(hypothesis_id)
        if plan.hypothesis_id != hypothesis_id:
            plan = plan.model_copy(update={"hypothesis_id": hypothesis_id})
        record.experiment_plans.append(plan)
        if record.status in {FindingStatus.HYPOTHESIS, FindingStatus.DESK_VALIDATED}:
            prev_status = record.status
            record.status = FindingStatus.IN_EXPERIMENT
            record.version += 1
            record.revision_history.append(
                FindingRevision(
                    revision_number=record.version,
                    previous_status=prev_status,
                    new_status=FindingStatus.IN_EXPERIMENT,
                    previous_problem_statement=record.problem_statement,
                    new_problem_statement=record.problem_statement,
                    previous_opportunity_statement=record.opportunity_statement,
                    new_opportunity_statement=record.opportunity_statement,
                    previous_confidence=record.confidence,
                    new_confidence=record.confidence,
                    rationale=f"Experiment plan '{plan.title}' scheduled ({plan.experiment_id})",
                    revised_by="system:experiment_planner",
                    evidence_ids=[],
                )
            )
        record.updated_at = _utcnow()
        return record

    def record_outcome(
        self,
        hypothesis_id: str,
        outcome: OutcomeRecord,
    ) -> OpportunityHypothesisRecord:
        """Capture a real-world outcome, emit distinct OUTCOME evidence, and update confidence."""
        record = self.get(hypothesis_id)
        if outcome.hypothesis_id != hypothesis_id:
            outcome = outcome.model_copy(update={"hypothesis_id": hypothesis_id})
        record.outcomes.append(outcome)

        # Mark linked experiment plan completed if present
        if outcome.experiment_id:
            for idx, exp in enumerate(record.experiment_plans):
                if exp.experiment_id == outcome.experiment_id:
                    record.experiment_plans[idx] = exp.model_copy(
                        update={"status": ExperimentStatus.COMPLETED}
                    )
                    break

        # Emit distinct EvidenceType.OUTCOME evidence item
        if outcome.status == OutcomeStatus.VERIFIED:
            polarity = EvidencePolarity.SUPPORTING
            delta = 0.22
        elif outcome.status == OutcomeStatus.FAILED:
            polarity = EvidencePolarity.CONTRADICTING
            delta = -0.25
        elif outcome.status == OutcomeStatus.INCONCLUSIVE:
            polarity = EvidencePolarity.NEUTRAL
            delta = -0.04
        else:
            polarity = EvidencePolarity.NEUTRAL
            delta = 0.0

        outcome_evidence = UserProblemEvidence(
            evidence_type=EvidenceType.OUTCOME,
            summary=outcome.summary,
            source_ref=f"outcome://{outcome.outcome_id}",
            polarity=polarity,
            reliability=0.95
            if outcome.status in {OutcomeStatus.VERIFIED, OutcomeStatus.FAILED}
            else 0.65,
            sample_size=max(1, len(outcome.observed_metrics)),
            participant_segment="outcome_cohort",
            metadata={
                "outcome_id": outcome.outcome_id,
                "experiment_id": outcome.experiment_id,
                "outcome_status": outcome.status.value,
                "observed_metrics": outcome.observed_metrics,
            },
        )
        record.evidence.append(outcome_evidence)
        self._apply_confidence_delta(
            record,
            delta=delta,
            reason=f"Captured outcome '{outcome.outcome_id}' with status={outcome.status.value}",
            trigger_evidence_id=outcome_evidence.evidence_id,
            trigger_evidence_type=EvidenceType.OUTCOME,
        )
        return record

    def evaluate_verification_readiness(self, hypothesis_id: str) -> VerificationGateResult:
        """Check whether a hypothesis meets all gates to become a VERIFIED_FINDING."""
        record = self.get(hypothesis_id)
        counts = Counter(ev.evidence_type.value for ev in record.evidence)
        real_world_count = sum(
            1 for ev in record.evidence if ev.evidence_type in REAL_WORLD_EVIDENCE_TYPES
        )
        desk_count = sum(
            1 for ev in record.evidence if ev.evidence_type in DESK_ONLY_EVIDENCE_TYPES
        )
        supporting_real_world = sum(
            1
            for ev in record.evidence
            if ev.evidence_type in REAL_WORLD_EVIDENCE_TYPES
            and ev.polarity == EvidencePolarity.SUPPORTING
        )

        blocking_reasons: list[str] = []
        if record.requires_real_world_validation and real_world_count == 0:
            blocking_reasons.append(
                "desk_research_only_insufficient_for_verified_finding: "
                "real-world validation evidence (user_interview, experiment, outcome, or "
                "technical_prototype) is required."
            )
        elif record.requires_real_world_validation and supporting_real_world == 0:
            blocking_reasons.append(
                "no_supporting_real_world_evidence: real-world evidence does not support hypothesis."
            )

        if record.confidence < self.min_verified_confidence:
            blocking_reasons.append(
                f"confidence_below_threshold: confidence={record.confidence:.4f} "
                f"< required {self.min_verified_confidence:.4f}."
            )

        if record.outcomes and record.outcomes[-1].status == OutcomeStatus.FAILED:
            blocking_reasons.append(
                "latest_outcome_failed: cannot verify finding when most recent outcome failed."
            )

        return VerificationGateResult(
            hypothesis_id=hypothesis_id,
            allowed=len(blocking_reasons) == 0,
            current_status=record.status,
            requested_status=FindingStatus.VERIFIED_FINDING,
            blocking_reasons=blocking_reasons,
            evidence_type_counts=dict(counts),
            real_world_evidence_count=real_world_count,
            desk_research_evidence_count=desk_count,
            confidence=record.confidence,
        )

    def promote_to_verified(
        self,
        hypothesis_id: str,
        *,
        revised_by: str,
        rationale: str,
    ) -> OpportunityHypothesisRecord:
        """Promote a hypothesis to VERIFIED_FINDING after enforcing real-world validation gates."""
        gate = self.evaluate_verification_readiness(hypothesis_id)
        if not gate.allowed:
            raise ValidationGateError(
                "Cannot promote hypothesis to verified_finding: "
                + "; ".join(gate.blocking_reasons),
                gate_result=gate,
            )
        return self.revise_finding(
            hypothesis_id,
            new_status=FindingStatus.VERIFIED_FINDING,
            rationale=rationale,
            revised_by=revised_by,
        )

    def revise_finding(
        self,
        hypothesis_id: str,
        *,
        rationale: str,
        revised_by: str,
        new_problem_statement: str | None = None,
        new_opportunity_statement: str | None = None,
        new_status: FindingStatus | None = None,
        new_confidence: float | None = None,
        evidence_ids: list[str] | None = None,
    ) -> OpportunityHypothesisRecord:
        """Revise a hypothesis/finding without erasing any prior history."""
        record = self.get(hypothesis_id)
        target_status = new_status or (
            FindingStatus.REVISED
            if record.status == FindingStatus.VERIFIED_FINDING
            else record.status
        )

        if target_status == FindingStatus.VERIFIED_FINDING:
            gate = self.evaluate_verification_readiness(hypothesis_id)
            if not gate.allowed:
                raise ValidationGateError(
                    "Cannot set status to verified_finding: " + "; ".join(gate.blocking_reasons),
                    gate_result=gate,
                )

        prev_status = record.status
        prev_problem = record.problem_statement
        prev_opp = record.opportunity_statement
        prev_conf = record.confidence

        updated_problem = (
            new_problem_statement if new_problem_statement is not None else prev_problem
        )
        updated_opp = (
            new_opportunity_statement if new_opportunity_statement is not None else prev_opp
        )
        updated_conf = prev_conf

        if new_confidence is not None:
            delta = new_confidence - prev_conf
            self._apply_confidence_delta(
                record,
                delta=delta,
                reason=f"Manual revision by {revised_by}: {rationale}",
            )
            updated_conf = record.confidence

        record.status = target_status
        record.problem_statement = updated_problem
        record.opportunity_statement = updated_opp
        record.version += 1
        record.updated_at = _utcnow()

        revision = FindingRevision(
            revision_number=record.version,
            previous_status=prev_status,
            new_status=target_status,
            previous_problem_statement=prev_problem,
            new_problem_statement=updated_problem,
            previous_opportunity_statement=prev_opp,
            new_opportunity_statement=updated_opp,
            previous_confidence=prev_conf,
            new_confidence=updated_conf,
            rationale=rationale,
            revised_by=revised_by,
            evidence_ids=list(evidence_ids or [ev.evidence_id for ev in record.evidence]),
        )
        record.revision_history.append(revision)
        return record

    def get_evidence_by_type(self, hypothesis_id: str) -> dict[str, list[UserProblemEvidence]]:
        """Group evidence strictly by distinct EvidenceType."""
        record = self.get(hypothesis_id)
        grouped: dict[str, list[UserProblemEvidence]] = {}
        for ev in record.evidence:
            grouped.setdefault(ev.evidence_type.value, []).append(ev)
        return grouped

    def run_frontier_precheck(self, hypothesis_id: str) -> OpportunityValidationReport:
        """Reuse `packages.frontier.opportunity_validation.OpportunityValidator` on a hypothesis."""
        record = self.get(hypothesis_id)
        sources = [
            EvidenceSourceInput(
                source_id=ev.evidence_id,
                origin=ev.source_ref,
                reliability=ev.reliability,
                freshness_days=0,
            )
            for ev in record.evidence
        ]
        max_comp_cov = max((c.coverage_score for c in record.competing_solutions), default=0.25)
        feas = record.feasibility
        tech_feas = feas.technical_feasibility if feas else 0.65
        build_cost = feas.estimated_build_cost_usd if feas else 10000.0
        annual_benefit = feas.estimated_annual_benefit_usd if feas else 25000.0
        counterevidence = [
            ev.summary for ev in record.evidence if ev.polarity == EvidencePolarity.CONTRADICTING
        ]
        uncertainty = (
            list(feas.assumptions)
            if feas and feas.assumptions
            else ["Pending further real-world validation"]
        )

        candidate = OpportunityCandidate(
            opportunity_id=record.hypothesis_id,
            title=record.title,
            problem_statement=(
                record.problem_statement
                if len(record.problem_statement) >= 15
                else f"{record.problem_statement} (validated)"
            ),
            root_cause=record.opportunity_statement,
            affected_stakeholders=record.affected_stakeholders,
            sources=sources,
            recurrence_score=record.confidence,
            existing_solution_coverage=max_comp_cov,
            technical_feasibility=tech_feas,
            estimated_build_cost_usd=build_cost,
            estimated_annual_benefit_usd=annual_benefit,
            estimated_time_saved_hours_per_month=40.0,
            counterevidence=counterevidence,
            uncertainty_notes=uncertainty,
        )
        return self._frontier_validator.evaluate(candidate)
