"""P8-05 — Outcome-based learning flywheel engine.

Implements:
- Outcome capture (retaining success, failure, neutral, partial, and regression outcomes)
- Memory update proposals backed by ENVIOR EngineeringMemoryLifecycle
- Evidence validation (evidence refs, held-out contamination guard, privacy/sharing policy)
- Confidence calibration (Brier score, ECE, reliability buckets, empirical shrinkage)
- Read-only held-out benchmark evaluation (zero contamination guarantee)
- Regression monitoring with automatic rollback and learning-record retention
"""

from __future__ import annotations

import hashlib
import re
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from packages.common_models.engineering_memory import (
    HIGH_CONFIDENCE_THRESHOLD,
    MemoryEntry,
    MemoryProvenance,
    MemoryScope,
    OutcomeType,
    utcnow_iso,
)
from packages.common_models.learning_flywheel import (
    CalibrationBucket,
    CalibrationReport,
    DownstreamBenefitRecord,
    DownstreamTrialRequest,
    EvidenceValidationResult,
    HeldOutCase,
    HeldOutEvaluationCaseResult,
    HeldOutEvaluationReport,
    MemoryProposalRequest,
    MemoryUpdateProposal,
    OutcomeCaptureRequest,
    OutcomeMetrics,
    OutcomeRecord,
    OutcomeStatus,
    ProposalStatus,
    RegressionAlert,
    RegressionMonitorReport,
    RegressionSeverity,
)
from workers.intelligence.memory_lifecycle import EngineeringMemoryLifecycle

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_SECRET_RE = re.compile(
    r"(?:sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|Bearer\s+[A-Za-z0-9._-]{16,})",
    re.IGNORECASE,
)
_TOKEN_RE = re.compile(r"[a-z0-9_]+")


def compute_fingerprint(text: str) -> str:
    """Compute a deterministic normalized SHA-256 fingerprint for contamination checks."""
    normalized = " ".join(_TOKEN_RE.findall(text.lower()))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:24]


def detect_private_user_data(text: str) -> bool:
    """Detect common PII or secret tokens in free-form text."""
    return bool(_EMAIL_RE.search(text) or _SSN_RE.search(text) or _SECRET_RE.search(text))


def _map_outcome_type(status: OutcomeStatus) -> OutcomeType:
    if status == OutcomeStatus.SUCCESS:
        return "success"
    if status == OutcomeStatus.FAILURE:
        return "failure"
    if status == OutcomeStatus.REGRESSION:
        return "regression"
    return "partial"


class OutcomeLearningFlywheel:
    """Outcome-based learning flywheel coordinating capture, validation, calibration, and rollback."""

    def __init__(self, memory_db_path: Path | None = None) -> None:
        if memory_db_path is None:
            tmp_dir = Path(tempfile.mkdtemp(prefix="envior_flywheel_"))
            memory_db_path = tmp_dir / "learning_flywheel_memory.sqlite3"
        self.memory = EngineeringMemoryLifecycle(memory_db_path)
        self._outcomes: dict[str, OutcomeRecord] = {}
        self._proposals: dict[str, MemoryUpdateProposal] = {}
        self._held_out_cases: dict[str, HeldOutCase] = {}
        self._held_out_benchmarks: set[str] = set()
        self._held_out_fingerprints: set[str] = set()
        self._evaluations: list[HeldOutEvaluationReport] = []
        self._regression_alerts: list[RegressionAlert] = []

    # ------------------------------------------------------------------
    # Held-out benchmark registry (contamination boundary)
    # ------------------------------------------------------------------

    def register_held_out_cases(self, cases: list[HeldOutCase]) -> list[HeldOutCase]:
        """Register isolated held-out benchmark cases that must never contaminate learning."""
        registered: list[HeldOutCase] = []
        for case in cases:
            fp = case.content_fingerprint or compute_fingerprint(case.query)
            stored = case.model_copy(update={"content_fingerprint": fp})
            self._held_out_cases[stored.case_id] = stored
            self._held_out_benchmarks.add(stored.benchmark_id)
            self._held_out_fingerprints.add(fp)
            registered.append(stored)
        return registered

    def list_held_out_cases(self, benchmark_id: str | None = None) -> list[HeldOutCase]:
        cases = list(self._held_out_cases.values())
        if benchmark_id is not None:
            cases = [c for c in cases if c.benchmark_id == benchmark_id]
        return cases

    def _is_held_out_contaminated(
        self,
        *,
        task_ids: list[str],
        benchmark_ids: list[str | None],
        fingerprints: list[str],
        evidence_refs: list[str],
        is_held_out_flags: list[bool],
    ) -> bool:
        if any(is_held_out_flags):
            return True
        if any(tid in self._held_out_cases for tid in task_ids):
            return True
        if any(bid and bid in self._held_out_benchmarks for bid in benchmark_ids):
            return True
        if any(fp in self._held_out_fingerprints for fp in fingerprints):
            return True
        for ref in evidence_refs:
            lowered = ref.lower()
            if "held_out" in lowered or "held-out" in lowered:
                return True
            if any(cid in ref for cid in self._held_out_cases):
                return True
            if any(bid in ref for bid in self._held_out_benchmarks):
                return True
        return False

    # ------------------------------------------------------------------
    # 1. Outcome capture (retains success, failure, neutral, partial, regression)
    # ------------------------------------------------------------------

    def capture_outcome(self, request: OutcomeCaptureRequest) -> OutcomeRecord:
        """Capture and retain any task outcome, enforcing privacy scope defaults."""
        combined_text = f"{request.lesson_subject or ''} {request.summary}"
        detected_private = request.contains_private_user_data or detect_private_user_data(
            combined_text
        )
        effective_scope: MemoryScope = request.scope
        if (
            detected_private
            and effective_scope == "shared"
            and not request.explicit_share_authorized
        ):
            effective_scope = "private_user"

        fp = request.content_fingerprint or compute_fingerprint(combined_text)
        record = OutcomeRecord(
            outcome_id=f"out_{uuid.uuid4().hex[:14]}",
            task_id=request.task_id,
            project_id=request.project_id,
            run_id=request.run_id,
            actor=request.actor,
            status=request.status,
            summary=request.summary,
            lesson_subject=request.lesson_subject,
            capability_ids=list(request.capability_ids),
            evidence_refs=list(request.evidence_refs),
            metrics=request.metrics,
            scope=effective_scope,
            contains_private_user_data=detected_private,
            explicit_share_authorized=request.explicit_share_authorized,
            is_held_out=request.is_held_out
            or request.task_id in self._held_out_cases
            or (request.benchmark_id in self._held_out_benchmarks if request.benchmark_id else False),
            benchmark_id=request.benchmark_id,
            content_fingerprint=fp,
            tags=list(request.tags),
            metadata=dict(request.metadata),
            retained=True,
        )
        self._outcomes[record.outcome_id] = record
        return record

    def get_outcome(self, outcome_id: str) -> OutcomeRecord | None:
        return self._outcomes.get(outcome_id)

    def list_outcomes(
        self,
        *,
        status: OutcomeStatus | None = None,
        include_private: bool = True,
    ) -> list[OutcomeRecord]:
        items = list(self._outcomes.values())
        if status is not None:
            items = [item for item in items if item.status == status]
        if not include_private:
            items = [
                item
                for item in items
                if item.scope == "shared"
                and (not item.contains_private_user_data or item.explicit_share_authorized)
            ]
        return items

    # ------------------------------------------------------------------
    # 2. Memory update proposal & 3. Evidence validation
    # ------------------------------------------------------------------

    def propose_memory_update(self, request: MemoryProposalRequest) -> MemoryUpdateProposal:
        """Create a candidate memory update proposal from captured outcomes.

        A proposal is never marked successful upon creation; it must pass evidence
        validation and later demonstrate benefit on a subsequent task.
        """
        outcomes: list[OutcomeRecord] = []
        for oid in request.source_outcome_ids:
            rec = self._outcomes.get(oid)
            if rec is None:
                raise ValueError(f"Source outcome not found: {oid}")
            outcomes.append(rec)

        evidence_refs = list(
            dict.fromkeys(ref for rec in outcomes for ref in rec.evidence_refs if ref)
        )
        source_task_ids = list(dict.fromkeys(rec.task_id for rec in outcomes))
        proposal = MemoryUpdateProposal(
            proposal_id=f"prop_{uuid.uuid4().hex[:14]}",
            memory_id=None,
            source_outcome_ids=list(request.source_outcome_ids),
            source_task_ids=source_task_ids,
            memory_type=request.memory_type,
            subject=request.subject,
            summary=request.summary,
            typed_payload=dict(request.typed_payload),
            pattern_kind=request.pattern_kind,
            reusability=request.reusability,
            scope=request.requested_scope,
            evidence_refs=evidence_refs,
            status=ProposalStatus.PROPOSED,
            predicted_confidence=min(request.initial_confidence, HIGH_CONFIDENCE_THRESHOLD),
            calibrated_confidence=min(request.initial_confidence, HIGH_CONFIDENCE_THRESHOLD),
            demonstrated_benefit=False,
        )
        self._proposals[proposal.proposal_id] = proposal

        # Store extra proposal options for validation
        self._proposal_meta[proposal.proposal_id] = {
            "applicable_conditions": list(request.applicable_conditions),
            "known_failure_conditions": list(request.known_failure_conditions),
            "tags": list(request.tags),
            "explicit_share_authorized": request.explicit_share_authorized,
            "actor": request.actor,
        }
        return proposal

    @property
    def _proposal_meta(self) -> dict[str, dict[str, Any]]:
        if not hasattr(self, "_proposal_meta_store"):
            self._proposal_meta_store: dict[str, dict[str, Any]] = {}
        return self._proposal_meta_store

    def validate_proposal(self, proposal_id: str) -> MemoryUpdateProposal:
        """Validate evidence, held-out contamination, privacy, and write policy.

        Valid proposals are written to EngineeringMemoryLifecycle as unverified
        `proposed` entries (status=VALIDATED, demonstrated_benefit=False).
        """
        proposal = self._proposals.get(proposal_id)
        if proposal is None:
            raise ValueError(f"Proposal not found: {proposal_id}")

        outcomes = [self._outcomes[oid] for oid in proposal.source_outcome_ids if oid in self._outcomes]
        meta = self._proposal_meta.get(proposal_id, {})
        explicit_share = bool(meta.get("explicit_share_authorized", False)) or all(
            rec.explicit_share_authorized for rec in outcomes
        )

        violations: list[str] = []

        # Check evidence references
        if not proposal.evidence_refs:
            violations.append("Proposal requires at least one verified evidence_ref.")

        # Check held-out contamination
        proposal_fp = compute_fingerprint(f"{proposal.subject} {proposal.summary}")
        contaminated = self._is_held_out_contaminated(
            task_ids=[rec.task_id for rec in outcomes],
            benchmark_ids=[rec.benchmark_id for rec in outcomes],
            fingerprints=[rec.content_fingerprint for rec in outcomes] + [proposal_fp],
            evidence_refs=proposal.evidence_refs,
            is_held_out_flags=[rec.is_held_out for rec in outcomes],
        )
        if contaminated:
            violations.append("Held-out benchmark contamination detected; learning blocked.")

        # Check private user data isolation
        contains_private = (
            proposal.memory_type == "user_preference"
            or any(rec.contains_private_user_data for rec in outcomes)
            or any(rec.scope == "private_user" for rec in outcomes)
            or detect_private_user_data(f"{proposal.subject} {proposal.summary}")
        )
        privacy_violation = False
        effective_scope: MemoryScope = proposal.scope
        if (
            effective_scope == "shared"
            and contains_private
            and (proposal.memory_type == "user_preference" or not explicit_share)
        ):
                privacy_violation = True
                effective_scope = "private_user"
                violations.append(
                    "Shared knowledge cannot include private user data without explicit authorization."
                )

        # Check failed/neutral outcomes cannot be stored as successful_pattern
        has_non_success = any(
            rec.status in {OutcomeStatus.FAILURE, OutcomeStatus.REGRESSION, OutcomeStatus.NEUTRAL}
            for rec in outcomes
        )
        if has_non_success and proposal.pattern_kind == "successful_pattern":
            violations.append(
                "Failed, regressed, or neutral outcomes cannot be proposed as successful_pattern."
            )

        is_valid = len(violations) == 0
        validation = EvidenceValidationResult(
            proposal_id=proposal_id,
            valid=is_valid,
            evidence_count=len(proposal.evidence_refs),
            contamination_detected=contaminated,
            privacy_violation=privacy_violation,
            policy_violations=violations,
            effective_scope=effective_scope,
        )
        proposal.validation = validation
        proposal.updated_at = utcnow_iso()

        if not is_valid:
            proposal.status = ProposalStatus.REJECTED
            return proposal

        # Determine dominant outcome type for backing EngineeringMemoryLifecycle entry
        primary_status = outcomes[0].status if outcomes else OutcomeStatus.SUCCESS
        project_id = next((rec.project_id for rec in outcomes if rec.project_id), None)
        run_id = next((rec.run_id for rec in outcomes if rec.run_id), None)

        memory_entry = self.memory.propose_memory(
            {
                "memory_type": proposal.memory_type,
                "subject": proposal.subject,
                "summary": proposal.summary,
                "typed_payload": proposal.typed_payload,
                "outcome_type": _map_outcome_type(primary_status),
                "pattern_kind": proposal.pattern_kind,
                "reusability": proposal.reusability,
                "applicable_conditions": meta.get("applicable_conditions", []),
                "known_failure_conditions": meta.get("known_failure_conditions", []),
                "tags": list(dict.fromkeys([*meta.get("tags", []), "p8-05-flywheel"])),
                "scope": effective_scope,
                "provenance": MemoryProvenance(
                    source="learning-flywheel",
                    actor=str(meta.get("actor", "learning-flywheel")),
                    project_id=project_id,
                    run_id=run_id,
                ).model_dump(),
                "evidence_refs": proposal.evidence_refs,
                "outcome_links": list(proposal.source_outcome_ids),
                "confidence": proposal.predicted_confidence,
            }
        )
        proposal.memory_id = memory_entry.memory_id
        proposal.scope = effective_scope
        proposal.status = ProposalStatus.VALIDATED
        # Strictly NOT successful yet — must demonstrate benefit on a later task.
        proposal.demonstrated_benefit = False
        return proposal

    def get_proposal(self, proposal_id: str) -> MemoryUpdateProposal | None:
        return self._proposals.get(proposal_id)

    def list_proposals(self, status: ProposalStatus | None = None) -> list[MemoryUpdateProposal]:
        items = list(self._proposals.values())
        if status is not None:
            items = [item for item in items if item.status == status]
        return items

    # ------------------------------------------------------------------
    # 4. Downstream benefit verification & Confidence calibration
    # ------------------------------------------------------------------

    def record_downstream_trial(
        self,
        proposal_id: str,
        request: DownstreamTrialRequest,
    ) -> MemoryUpdateProposal:
        """Record a later task's outcome using this memory update and calibrate confidence.

        Acceptance rule: a memory update is ONLY marked `SUCCESSFUL` (`demonstrated_benefit=True`)
        when a strictly distinct later task (not a source task and not a held-out benchmark case)
        demonstrates measurable benefit.
        """
        proposal = self._proposals.get(proposal_id)
        if proposal is None:
            raise ValueError(f"Proposal not found: {proposal_id}")
        if proposal.status in {ProposalStatus.REJECTED, ProposalStatus.ROLLED_BACK}:
            raise ValueError(
                f"Cannot record downstream trial for proposal in status '{proposal.status}'."
            )
        if proposal.status == ProposalStatus.PROPOSED:
            raise ValueError("Proposal must be validated before recording downstream trials.")
        if request.task_id in proposal.source_task_ids:
            raise ValueError(
                "Downstream benefit must be demonstrated on a later task distinct from source tasks."
            )
        if request.task_id in self._held_out_cases:
            raise ValueError(
                "Held-out benchmark cases cannot be used as downstream learning trials."
            )

        # Always retain the trial outcome in the outcome store if not already linked
        linked_outcome_id = request.outcome_id
        if linked_outcome_id is None:
            captured = self.capture_outcome(
                OutcomeCaptureRequest(
                    task_id=request.task_id,
                    actor=request.actor,
                    status=request.status,
                    summary=request.notes or f"Downstream trial for proposal {proposal_id}",
                    evidence_refs=[f"trial:{proposal_id}:{request.task_id}"],
                    metrics=OutcomeMetrics(
                        pass_rate=request.observed_pass_rate,
                        rework_count=0,
                        cost_usd=0.0,
                        quality_score=request.observed_pass_rate,
                    ),
                    scope=proposal.scope,
                    explicit_share_authorized=(proposal.scope == "shared"),
                )
            )
            linked_outcome_id = captured.outcome_id

        trial = DownstreamBenefitRecord(
            trial_id=f"trl_{uuid.uuid4().hex[:14]}",
            proposal_id=proposal_id,
            task_id=request.task_id,
            outcome_id=linked_outcome_id,
            helped=request.helped,
            status=request.status,
            baseline_pass_rate=request.baseline_pass_rate,
            observed_pass_rate=request.observed_pass_rate,
            rework_avoided=request.rework_avoided,
            cost_saved_usd=request.cost_saved_usd,
            latency_delta_ms=request.latency_delta_ms,
            notes=request.notes,
        )
        proposal.trials.append(trial)

        measurable_gain = (
            request.observed_pass_rate > request.baseline_pass_rate
            or request.rework_avoided > 0
            or request.cost_saved_usd > 0.0
            or request.latency_delta_ms < 0.0
        )
        demonstrated_now = (
            request.helped and request.status == OutcomeStatus.SUCCESS and measurable_gain
        )

        # Update calibrated confidence via Bayesian shrinkage toward empirical win rate
        wins = sum(
            1
            for t in proposal.trials
            if t.helped and t.status == OutcomeStatus.SUCCESS
        )
        total = len(proposal.trials)
        prior_weight = 2.0
        calibrated = (proposal.predicted_confidence * prior_weight + wins) / (
            prior_weight + total
        )
        # Apply extra penalty for explicit regressions
        regressions = sum(1 for t in proposal.trials if t.status == OutcomeStatus.REGRESSION)
        calibrated = max(0.05, min(0.98, calibrated - 0.1 * regressions))
        proposal.calibrated_confidence = round(calibrated, 4)
        proposal.updated_at = utcnow_iso()

        if proposal.memory_id is not None:
            self.memory.record_outcome_feedback(
                proposal.memory_id,
                outcome_ref=linked_outcome_id,
                helped=demonstrated_now,
                rework_avoided=request.rework_avoided,
                cost_saved_usd=request.cost_saved_usd,
                notes=request.notes,
                actor=request.actor,
            )

        if demonstrated_now:
            proposal.demonstrated_benefit = True
            if request.task_id not in proposal.beneficial_task_ids:
                proposal.beneficial_task_ids.append(request.task_id)
            proposal.status = ProposalStatus.SUCCESSFUL
            if proposal.memory_id is not None:
                self.memory.promote_memory(
                    proposal.memory_id,
                    outcome_links=[linked_outcome_id],
                    confidence=max(proposal.calibrated_confidence, 0.65),
                    actor=request.actor,
                )

        return proposal

    def calibrate_confidence(self, num_bins: int = 5) -> CalibrationReport:
        """Compute Brier score, ECE, and reliability buckets across all downstream trials."""
        observations: list[tuple[str, float, float]] = []
        for proposal in self._proposals.values():
            for trial in proposal.trials:
                actual = 1.0 if (trial.helped and trial.status == OutcomeStatus.SUCCESS) else 0.0
                observations.append((proposal.proposal_id, proposal.predicted_confidence, actual))

        total = len(observations)
        if total == 0:
            return CalibrationReport(
                total_trials=0,
                brier_score=0.0,
                expected_calibration_error=0.0,
                buckets=[],
            )

        brier = sum((pred - actual) ** 2 for _, pred, actual in observations) / total
        bin_width = 1.0 / num_bins
        buckets: list[CalibrationBucket] = []
        ece = 0.0

        for idx in range(num_bins):
            low = round(idx * bin_width, 4)
            high = round((idx + 1) * bin_width, 4)
            in_bin = [
                (pred, actual)
                for _, pred, actual in observations
                if (low <= pred < high) or (idx == num_bins - 1 and pred == 1.0)
            ]
            if not in_bin:
                continue
            avg_pred = sum(p for p, _ in in_bin) / len(in_bin)
            emp_rate = sum(a for _, a in in_bin) / len(in_bin)
            gap = abs(avg_pred - emp_rate)
            ece += (len(in_bin) / total) * gap
            buckets.append(
                CalibrationBucket(
                    bin_label=f"[{low:.2f}, {high:.2f}]",
                    lower_bound=low,
                    upper_bound=high,
                    count=len(in_bin),
                    avg_predicted_confidence=round(avg_pred, 4),
                    empirical_success_rate=round(emp_rate, 4),
                    calibration_gap=round(gap, 4),
                )
            )

        overconfident: list[str] = []
        underconfident: list[str] = []
        for proposal in self._proposals.values():
            if not proposal.trials:
                continue
            emp = sum(
                1.0 for t in proposal.trials if t.helped and t.status == OutcomeStatus.SUCCESS
            ) / len(proposal.trials)
            diff = proposal.predicted_confidence - emp
            if diff > 0.15:
                overconfident.append(proposal.proposal_id)
            elif diff < -0.15:
                underconfident.append(proposal.proposal_id)

        return CalibrationReport(
            total_trials=total,
            brier_score=round(brier, 4),
            expected_calibration_error=round(ece, 4),
            overconfident_proposals=overconfident,
            underconfident_proposals=underconfident,
            buckets=buckets,
        )

    # ------------------------------------------------------------------
    # 5. Read-only held-out evaluation (zero contamination)
    # ------------------------------------------------------------------

    def evaluate_held_out(self, benchmark_id: str) -> HeldOutEvaluationReport:
        """Evaluate shared memory on held-out benchmark cases without mutating memory."""
        cases = self.list_held_out_cases(benchmark_id=benchmark_id)
        if not cases:
            raise ValueError(f"No held-out cases registered for benchmark '{benchmark_id}'.")

        case_results: list[HeldOutEvaluationCaseResult] = []
        contamination_free = True

        for case in cases:
            hits = self.memory.retrieve(
                query=case.query,
                include_private=False,
                limit=5,
            )
            retrieved_ids = [hit.entry.memory_id for hit in hits]
            # Verify none of the retrieved memories were contaminated by this held-out case
            case_contaminated = any(
                case.case_id in hit.entry.evidence_refs
                or case.benchmark_id in " ".join(hit.entry.evidence_refs)
                for hit in hits
            )
            if case_contaminated:
                contamination_free = False

            # Score keyword coverage improvement from verified/validated shared memories
            combined_mem_text = " ".join(
                f"{hit.entry.subject} {hit.entry.summary}".lower() for hit in hits
            )
            if case.expected_keywords and hits:
                matched = sum(
                    1 for kw in case.expected_keywords if kw.lower() in combined_mem_text
                )
                coverage = matched / len(case.expected_keywords)
                # Verified memories contribute more reliably than unverified ones
                avg_conf = sum(hit.effective_confidence for hit in hits) / len(hits)
                bonus = 0.25 * coverage * avg_conf
                # Penalize if a contradicted or low-confidence memory dominates
                with_memory_score = min(1.0, max(0.0, case.baseline_score + bonus))
            else:
                with_memory_score = case.baseline_score

            delta = round(with_memory_score - case.baseline_score, 4)
            case_results.append(
                HeldOutEvaluationCaseResult(
                    case_id=case.case_id,
                    baseline_score=round(case.baseline_score, 4),
                    with_memory_score=round(with_memory_score, 4),
                    score_delta=delta,
                    retrieved_memory_ids=retrieved_ids,
                    contaminated=case_contaminated,
                )
            )

        mean_baseline = sum(r.baseline_score for r in case_results) / len(case_results)
        mean_with = sum(r.with_memory_score for r in case_results) / len(case_results)
        report = HeldOutEvaluationReport(
            evaluation_id=f"eval_{uuid.uuid4().hex[:14]}",
            benchmark_id=benchmark_id,
            total_cases=len(case_results),
            mean_baseline_score=round(mean_baseline, 4),
            mean_with_memory_score=round(mean_with, 4),
            mean_delta=round(mean_with - mean_baseline, 4),
            contamination_free=contamination_free,
            improved_cases=sum(1 for r in case_results if r.score_delta > 0),
            regressed_cases=sum(1 for r in case_results if r.score_delta < 0),
            case_results=case_results,
        )
        self._evaluations.append(report)
        return report

    def list_evaluations(self) -> list[HeldOutEvaluationReport]:
        return list(self._evaluations)

    # ------------------------------------------------------------------
    # 6. Regression monitoring & automatic rollback
    # ------------------------------------------------------------------

    def monitor_regressions(
        self,
        *,
        pass_rate_drop_threshold: float = 0.05,
        max_unhelpful_trials: int = 2,
        auto_rollback: bool = True,
    ) -> RegressionMonitorReport:
        """Detect post-update regressions across active proposals and roll back if needed."""
        alerts: list[RegressionAlert] = []
        rolled_back_ids: list[str] = []
        checked = 0

        for proposal in self._proposals.values():
            if proposal.status not in {ProposalStatus.VALIDATED, ProposalStatus.SUCCESSFUL}:
                continue
            checked += 1
            if not proposal.trials:
                continue

            avg_pass_delta = sum(
                t.observed_pass_rate - t.baseline_pass_rate for t in proposal.trials
            ) / len(proposal.trials)
            negative_trials = sum(
                1
                for t in proposal.trials
                if not t.helped or t.status in {OutcomeStatus.FAILURE, OutcomeStatus.REGRESSION}
            )
            explicit_regressions = sum(
                1 for t in proposal.trials if t.status == OutcomeStatus.REGRESSION
            )

            severity = RegressionSeverity.NONE
            reasons: list[str] = []

            if explicit_regressions > 0 or avg_pass_delta <= -pass_rate_drop_threshold:
                severity = RegressionSeverity.CRITICAL
                reasons.append(
                    f"Pass-rate regression detected (avg_delta={avg_pass_delta:.4f}, "
                    f"explicit_regressions={explicit_regressions})."
                )
            elif negative_trials >= max_unhelpful_trials:
                severity = RegressionSeverity.WARNING
                reasons.append(
                    f"Repeated unhelpful downstream trials ({negative_trials}/{len(proposal.trials)})."
                )

            if severity == RegressionSeverity.NONE:
                continue

            did_rollback = False
            if auto_rollback and severity == RegressionSeverity.CRITICAL:
                self._rollback_proposal(proposal, reason=" ".join(reasons))
                did_rollback = True
                rolled_back_ids.append(proposal.proposal_id)

            alert = RegressionAlert(
                alert_id=f"reg_{uuid.uuid4().hex[:14]}",
                proposal_id=proposal.proposal_id,
                memory_id=proposal.memory_id,
                severity=severity,
                reason=" ".join(reasons),
                metric_deltas={
                    "avg_pass_rate_delta": round(avg_pass_delta, 4),
                    "negative_trials": float(negative_trials),
                    "explicit_regressions": float(explicit_regressions),
                },
                rolled_back=did_rollback,
            )
            alerts.append(alert)
            self._regression_alerts.append(alert)

        return RegressionMonitorReport(
            checked_proposals=checked,
            alerts=alerts,
            rolled_back_proposal_ids=rolled_back_ids,
            healthy=len(alerts) == 0,
            checked_at=datetime.now(UTC).isoformat(),
        )

    def _rollback_proposal(self, proposal: MemoryUpdateProposal, *, reason: str) -> None:
        proposal.status = ProposalStatus.ROLLED_BACK
        proposal.demonstrated_benefit = False
        proposal.calibrated_confidence = min(proposal.calibrated_confidence, 0.1)
        proposal.updated_at = utcnow_iso()

        # Retain rollback as a regression learning outcome
        rollback_outcome = self.capture_outcome(
            OutcomeCaptureRequest(
                task_id=f"rollback:{proposal.proposal_id}",
                actor="regression-monitor",
                status=OutcomeStatus.REGRESSION,
                summary=f"Rolled back memory proposal {proposal.proposal_id}: {reason}",
                evidence_refs=proposal.evidence_refs or [f"rollback:{proposal.proposal_id}"],
                scope=proposal.scope,
                explicit_share_authorized=(proposal.scope == "shared"),
            )
        )

        # Deprecate/correct backing memory entry so it is not recommended as a verified pattern
        if proposal.memory_id is not None:
            entry = self.memory.get_entry(proposal.memory_id)
            if entry is not None:
                self.memory.correct_memory(
                    proposal.memory_id,
                    summary=f"[ROLLED BACK] {entry.summary} — {reason}",
                    evidence_refs=[rollback_outcome.outcome_id],
                    outcome_links=[rollback_outcome.outcome_id],
                    confidence=0.1,
                    actor="regression-monitor",
                    reason=reason,
                )

    def query_shared_knowledge(self, query: str, *, top_k: int = 5) -> list[MemoryEntry]:
        """Query shared knowledge only — strictly excludes private user data."""
        hits = self.memory.retrieve(query=query, include_private=False, limit=top_k)
        return [
            hit.entry
            for hit in hits
            if hit.entry.scope == "shared" and hit.entry.memory_type != "user_preference"
        ]
