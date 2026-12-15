"""PR 1.12 (LM-07) — Specialist Model Router and Escalation.

Policy-driven specialist model router that composes:
- `SpecialistProfileRegistry` (`workers.intelligence.specialist_profile_registry`)
- `QwenModelRegistry` (`workers.intelligence.qwen_model_registry`)
- Optional `ModelSessionManager` (`workers.intelligence.model_session_manager`)
- Optional `HardwareAwareScheduler` (`workers.intelligence.hardware_scheduler`)
- ENVIOR model policy & secret redaction (`workers.intelligence.model_routing`)

Routing sequence:
1. Deterministic execution first (zero LLM when appropriate).
2. Identify eligible enabled specialist profiles matching task_category & agent contract.
3. Filter candidate models by qualification, runtime availability, context limit,
   capabilities, quality threshold, latency target, and hardware/memory capacity.
4. Rank eligible models by benchmark quality, session reuse, and latency/resource fit
   (never by parameter count alone).
5. Queue if hardware/session memory pressure prevents safe execution.
6. Execute with bounded retries and qualified fallback chain on recoverable failure.
7. Escalate to an allowlisted remote model ONLY when explicitly opted in, privacy-safe,
   secret-redacted, and within budget.
8. Record every decision, rationale, exclusion, and post-execution outcome.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from packages.common_models.qwen_model_registry import (
    CapabilityVerificationStatus,
    QwenModelProfile,
)
from packages.common_models.specialist_profiles import (
    ModelQualificationRecord,
    QualificationStatus,
    SpecialistProfileContract,
)
from packages.common_models.specialist_router import (
    CandidateExclusion,
    EscalationPolicy,
    RoutingOutcomeRecord,
    RoutingStatus,
    SpecialistRoutingDecision,
    SpecialistRoutingRequest,
)
from workers.intelligence.model_routing import (
    redact_secrets,
    select_allowed_model,
    validate_remote_model,
)
from workers.intelligence.specialist_profile_registry import SpecialistProfileRegistry

DETERMINISTIC_TASK_CATEGORIES: frozenset[str] = frozenset(
    {
        "search",
        "lookup",
        "memory_query",
        "catalog_index",
        "ast_parse",
        "compatibility",
        "schema_validate",
        "run_tests",
        "lint",
        "format",
    }
)

LocalExecutor = Callable[[str, str], Any]  # (model_id, prompt) -> output
RemoteExecutor = Callable[[str, str], Any]  # (remote_model_id, redacted_prompt) -> output


@dataclass(frozen=True)
class _ScoredCandidate:
    profile: SpecialistProfileContract
    model: QwenModelProfile
    qualification: ModelQualificationRecord | None
    score: float
    reused_session: bool
    experimental: bool
    is_primary: bool


class SpecialistModelRouter:
    """Policy-driven router for benchmark-qualified local Qwen specialist models."""

    def __init__(
        self,
        profile_registry: SpecialistProfileRegistry,
        *,
        session_manager: Any | None = None,
        hardware_scheduler: Any | None = None,
        escalation_policy: EscalationPolicy | None = None,
        available_ram_gb: float | None = None,
    ) -> None:
        self._profiles = profile_registry
        self._qwen = profile_registry.qwen_registry
        self._session_manager = session_manager
        self._hardware_scheduler = hardware_scheduler
        self._escalation_policy = escalation_policy or EscalationPolicy()
        self._available_ram_gb_override = available_ram_gb

        self._budget_spent_usd: float = 0.0
        self._decisions: dict[str, SpecialistRoutingDecision] = {}
        self._decision_order: list[str] = []
        self._outcomes: list[RoutingOutcomeRecord] = []

    @property
    def escalation_policy(self) -> EscalationPolicy:
        return self._escalation_policy

    @property
    def budget_spent_usd(self) -> float:
        return self._budget_spent_usd

    # ------------------------------------------------------------------
    # Public Routing API
    # ------------------------------------------------------------------

    def route(
        self,
        request: SpecialistRoutingRequest,
        *,
        deterministic_fn: Callable[[], Any] | None = None,
        local_executor: LocalExecutor | None = None,
        remote_executor: RemoteExecutor | None = None,
    ) -> SpecialistRoutingDecision:
        """Route (and optionally execute) a task using specialist qualification & policies."""
        t0 = time.perf_counter()
        decision_id = f"route-{uuid.uuid4().hex[:12]}"
        task_id = request.task_id.strip() or f"task-{uuid.uuid4().hex[:8]}"
        category = request.task_category.strip().lower()

        # Step 1: Deterministic-first path
        if deterministic_fn is not None or category in DETERMINISTIC_TASK_CATEGORIES:
            output = deterministic_fn() if deterministic_fn is not None else None
            decision = SpecialistRoutingDecision(
                decision_id=decision_id,
                task_id=task_id,
                task_category=category,
                status=RoutingStatus.DETERMINISTIC,
                provider="deterministic",
                rationale=(
                    f"Task category '{category}' handled deterministically without LLM inference."
                ),
                output=output,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            )
            return self._record_decision(decision)

        # Step 2 & 3: Identify eligible profiles and filter candidate models
        exclusions: list[CandidateExclusion] = []
        candidates = self._collect_and_filter_candidates(request, category, exclusions)

        # Step 4: Rank eligible candidates (quality + session reuse + latency fit)
        candidates.sort(key=lambda c: c.score, reverse=True)

        # Step 5: Queue check under memory pressure if no loaded session can be reused
        if candidates and self._is_memory_pressured() and not candidates[0].reused_session:
            top = candidates[0]
            decision = SpecialistRoutingDecision(
                decision_id=decision_id,
                task_id=task_id,
                task_category=category,
                status=RoutingStatus.QUEUED,
                selected_profile_id=top.profile.profile_id,
                selected_model_id=top.model.model_id,
                provider="local-qwen",
                rationale=(
                    f"Queued '{top.model.model_id}' for profile '{top.profile.profile_id}' "
                    "because host memory pressure prevents loading a non-resident model."
                ),
                score=top.score,
                reused_session=False,
                experimental=top.experimental,
                excluded_candidates=exclusions,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            )
            return self._record_decision(decision)

        # Step 6: Execute or return selection with retry + fallback chain
        if candidates:
            if local_executor is None:
                top = candidates[0]
                decision = SpecialistRoutingDecision(
                    decision_id=decision_id,
                    task_id=task_id,
                    task_category=category,
                    status=RoutingStatus.SELECTED,
                    selected_profile_id=top.profile.profile_id,
                    selected_model_id=top.model.model_id,
                    provider="local-qwen",
                    rationale=self._build_selection_rationale(top, len(candidates)),
                    score=top.score,
                    reused_session=top.reused_session,
                    experimental=top.experimental,
                    excluded_candidates=exclusions,
                    latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                )
                return self._record_decision(decision)

            exec_decision = self._execute_with_retry_and_fallback(
                decision_id=decision_id,
                task_id=task_id,
                category=category,
                request=request,
                candidates=candidates,
                exclusions=exclusions,
                local_executor=local_executor,
                t0=t0,
            )
            if exec_decision.status == RoutingStatus.EXECUTED:
                return self._record_decision(exec_decision)
            # All local candidates failed -> attempt controlled remote escalation
            escalated = self._try_remote_escalation(
                decision_id=decision_id,
                task_id=task_id,
                category=category,
                request=request,
                exclusions=exclusions,
                fallback_tried=exec_decision.fallback_chain_tried,
                retries_used=exec_decision.retries_used,
                remote_executor=remote_executor,
                reason_prefix="All eligible local specialist models failed",
                t0=t0,
            )
            if escalated is not None:
                return self._record_decision(escalated)
            return self._record_decision(exec_decision)

        # No eligible local candidates -> check explicit remote escalation policy
        escalated = self._try_remote_escalation(
            decision_id=decision_id,
            task_id=task_id,
            category=category,
            request=request,
            exclusions=exclusions,
            fallback_tried=[],
            retries_used=0,
            remote_executor=remote_executor,
            reason_prefix="No eligible local specialist model available",
            t0=t0,
        )
        if escalated is not None:
            return self._record_decision(escalated)

        decision = SpecialistRoutingDecision(
            decision_id=decision_id,
            task_id=task_id,
            task_category=category,
            status=RoutingStatus.NO_ELIGIBLE_MODEL,
            provider="none",
            rationale=(
                f"No qualified, resource-eligible local specialist model found for "
                f"task category '{category}', and remote escalation was not permitted."
            ),
            excluded_candidates=exclusions,
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        )
        return self._record_decision(decision)

    def record_outcome(
        self,
        decision_id: str,
        *,
        success: bool,
        latency_ms: float | None = None,
        quality_score: float | None = None,
        failure_category: str | None = None,
    ) -> RoutingOutcomeRecord:
        """Record post-execution outcome linked to a prior routing decision."""
        decision = self._decisions.get(decision_id)
        if decision is None:
            raise KeyError(f"Routing decision '{decision_id}' not found.")
        outcome = RoutingOutcomeRecord(
            decision_id=decision_id,
            profile_id=decision.selected_profile_id,
            model_id=decision.selected_model_id,
            success=success,
            latency_ms=latency_ms,
            quality_score=quality_score,
            failure_category=failure_category,
        )
        self._outcomes.append(outcome)
        return outcome

    def get_routing_history(self) -> list[SpecialistRoutingDecision]:
        """Return all recorded routing decisions in chronological order."""
        return [self._decisions[did] for did in self._decision_order]

    def get_outcome_history(self) -> list[RoutingOutcomeRecord]:
        """Return all recorded routing outcomes in chronological order."""
        return list(self._outcomes)

    # ------------------------------------------------------------------
    # Internal Candidate Filtering & Ranking
    # ------------------------------------------------------------------

    def _collect_and_filter_candidates(
        self,
        request: SpecialistRoutingRequest,
        category: str,
        exclusions: list[CandidateExclusion],
    ) -> list[_ScoredCandidate]:
        loaded_models = self._get_loaded_model_ids()
        available_ram = self._get_available_ram_gb()
        allowed_set = (
            {p.strip() for p in request.allowed_profile_ids}
            if request.allowed_profile_ids is not None
            else None
        )

        scored: list[_ScoredCandidate] = []
        for profile in self._profiles.list_profiles(enabled_only=True):
            if allowed_set is not None and profile.profile_id not in allowed_set:
                continue
            profile_cats = {c.lower().strip() for c in profile.task_categories}
            if category not in profile_cats and profile.profile_id.lower() != category:
                continue

            if request.context_tokens > profile.maximum_context_requirement:
                exclusions.append(
                    CandidateExclusion(
                        profile_id=profile.profile_id,
                        model_id=profile.primary_model_id or "*",
                        reason=(
                            f"context_tokens ({request.context_tokens}) exceeds profile "
                            f"maximum_context_requirement ({profile.maximum_context_requirement})"
                        ),
                    )
                )
                continue

            # Candidate models: primary + fallbacks + any other qualified models for profile
            candidate_ids: list[str] = []
            for mid in [profile.primary_model_id, *profile.fallback_model_ids]:
                if mid and mid not in candidate_ids:
                    candidate_ids.append(mid)
            for rec in self._profiles.list_qualifications_for_profile(profile.profile_id):
                if rec.model_id not in candidate_ids:
                    candidate_ids.append(rec.model_id)
            if request.experimental_mode:
                for m in self._qwen.list_all():
                    if m.model_id not in candidate_ids:
                        candidate_ids.append(m.model_id)

            for mid in candidate_ids:
                model = self._qwen.get(mid)
                if model is None:
                    exclusions.append(
                        CandidateExclusion(
                            profile_id=profile.profile_id,
                            model_id=mid,
                            reason="model not registered in QwenModelRegistry",
                        )
                    )
                    continue

                if not model.availability.is_runtime_available:
                    exclusions.append(
                        CandidateExclusion(
                            profile_id=profile.profile_id,
                            model_id=mid,
                            reason="model is not runtime-available",
                        )
                    )
                    continue

                qual = self._profiles.get_qualification(mid, profile.profile_id)
                is_qualified = (
                    qual is not None and qual.qualification_status == QualificationStatus.QUALIFIED
                )
                if not is_qualified and not request.experimental_mode:
                    exclusions.append(
                        CandidateExclusion(
                            profile_id=profile.profile_id,
                            model_id=mid,
                            reason=(
                                "model is not qualified for profile "
                                f"(status={qual.qualification_status if qual else 'none'})"
                            ),
                        )
                    )
                    continue

                # Context limit check
                if request.context_tokens > model.context_capacity:
                    exclusions.append(
                        CandidateExclusion(
                            profile_id=profile.profile_id,
                            model_id=mid,
                            reason=(
                                f"context_tokens ({request.context_tokens}) exceeds model "
                                f"context_capacity ({model.context_capacity})"
                            ),
                        )
                    )
                    continue

                # Capability check
                missing_cap = self._check_missing_capability(model, request.required_capabilities)
                if missing_cap is not None:
                    exclusions.append(
                        CandidateExclusion(
                            profile_id=profile.profile_id,
                            model_id=mid,
                            reason=f"missing required capability '{missing_cap}'",
                        )
                    )
                    continue

                # Quality threshold check
                effective_threshold = max(
                    profile.minimum_quality_threshold,
                    request.quality_threshold or 0.0,
                )
                if (
                    is_qualified
                    and qual is not None
                    and qual.quality_score is not None
                    and qual.quality_score < effective_threshold
                ):
                    exclusions.append(
                        CandidateExclusion(
                            profile_id=profile.profile_id,
                            model_id=mid,
                            reason=(
                                f"quality_score ({qual.quality_score:.2f}) below "
                                f"threshold ({effective_threshold:.2f})"
                            ),
                        )
                    )
                    continue

                # Latency target check
                if (
                    request.latency_target_ms is not None
                    and qual is not None
                    and qual.latency_ms is not None
                    and qual.latency_ms > request.latency_target_ms
                ):
                    exclusions.append(
                        CandidateExclusion(
                            profile_id=profile.profile_id,
                            model_id=mid,
                            reason=(
                                f"measured latency ({qual.latency_ms:.1f}ms) exceeds "
                                f"latency_target_ms ({request.latency_target_ms:.1f}ms)"
                            ),
                        )
                    )
                    continue

                # Hardware / RAM eligibility check (skip if already resident in session)
                reused = mid in loaded_models
                if not reused and available_ram is not None:
                    ctx = max(1, request.context_tokens)
                    required_ram = model.memory_estimate.estimate_total_ram_gb(ctx)
                    if required_ram > available_ram:
                        exclusions.append(
                            CandidateExclusion(
                                profile_id=profile.profile_id,
                                model_id=mid,
                                reason=(
                                    f"estimated_ram_gb ({required_ram:.1f}GB) exceeds "
                                    f"available_ram_gb ({available_ram:.1f}GB)"
                                ),
                            )
                        )
                        continue

                score = self._score_candidate(
                    profile=profile,
                    qual=qual,
                    reused=reused,
                    experimental=not is_qualified,
                    is_primary=(mid == profile.primary_model_id),
                )
                scored.append(
                    _ScoredCandidate(
                        profile=profile,
                        model=model,
                        qualification=qual,
                        score=score,
                        reused_session=reused,
                        experimental=not is_qualified,
                        is_primary=(mid == profile.primary_model_id),
                    )
                )

        return scored

    @staticmethod
    def _check_missing_capability(
        model: QwenModelProfile, required_capabilities: list[str]
    ) -> str | None:
        for cap in required_capabilities:
            c = cap.strip().lower()
            if c in {"tool_use", "tools", "tool_calling"} and (
                not model.tool_calling.advertised
                or model.tool_calling.status == CapabilityVerificationStatus.UNSUPPORTED
            ):
                return cap
            if c in {"structured_output", "json", "schema"} and (
                not model.structured_output.advertised
                or model.structured_output.status == CapabilityVerificationStatus.UNSUPPORTED
            ):
                return cap
            if c in {"embedding", "embeddings"} and "embedding" not in model.task_capabilities:
                return cap
        return None

    @staticmethod
    def _score_candidate(
        *,
        profile: SpecialistProfileContract,
        qual: ModelQualificationRecord | None,
        reused: bool,
        experimental: bool,
        is_primary: bool,
    ) -> float:
        """Rank by measured quality, session reuse, primary preference, and latency fit."""
        quality_component = (
            qual.quality_score if qual is not None and qual.quality_score is not None else 0.5
        )
        score = quality_component * 100.0
        if reused:
            score += 8.0  # Prefer reusing already-loaded local model session
        if is_primary:
            score += 3.0
        if qual is not None and qual.latency_ms is not None and profile.maximum_latency_target_ms:
            ratio = min(1.0, qual.latency_ms / profile.maximum_latency_target_ms)
            score += (1.0 - ratio) * 5.0
        if experimental:
            score -= 25.0
        return round(score, 4)

    # ------------------------------------------------------------------
    # Execution with Retry, Fallback, and Controlled Remote Escalation
    # ------------------------------------------------------------------

    def _execute_with_retry_and_fallback(
        self,
        *,
        decision_id: str,
        task_id: str,
        category: str,
        request: SpecialistRoutingRequest,
        candidates: list[_ScoredCandidate],
        exclusions: list[CandidateExclusion],
        local_executor: LocalExecutor,
        t0: float,
    ) -> SpecialistRoutingDecision:
        tried: list[str] = []
        total_retries = 0
        last_error = ""

        for cand in candidates:
            tried.append(cand.model.model_id)
            attempts = 1 + request.max_retries
            for attempt in range(attempts):
                if attempt > 0:
                    total_retries += 1
                try:
                    output = local_executor(cand.model.model_id, request.prompt)
                    fallback_note = (
                        f" after fallback ({' -> '.join(tried)})" if len(tried) > 1 else ""
                    )
                    return SpecialistRoutingDecision(
                        decision_id=decision_id,
                        task_id=task_id,
                        task_category=category,
                        status=RoutingStatus.EXECUTED,
                        selected_profile_id=cand.profile.profile_id,
                        selected_model_id=cand.model.model_id,
                        provider="local-qwen",
                        rationale=(
                            f"{self._build_selection_rationale(cand, len(candidates))}"
                            f"{fallback_note}."
                        ),
                        score=cand.score,
                        reused_session=cand.reused_session,
                        experimental=cand.experimental,
                        retries_used=total_retries,
                        fallback_chain_tried=tried,
                        excluded_candidates=exclusions,
                        output=output,
                        latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    )
                except Exception as exc:  # noqa: BLE001
                    last_error = str(exc)

        return SpecialistRoutingDecision(
            decision_id=decision_id,
            task_id=task_id,
            task_category=category,
            status=RoutingStatus.FAILED,
            provider="local-qwen",
            rationale=(
                f"All {len(tried)} eligible local model(s) failed ({', '.join(tried)}): "
                f"{last_error}"
            ),
            retries_used=total_retries,
            fallback_chain_tried=tried,
            excluded_candidates=exclusions,
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        )

    def _try_remote_escalation(
        self,
        *,
        decision_id: str,
        task_id: str,
        category: str,
        request: SpecialistRoutingRequest,
        exclusions: list[CandidateExclusion],
        fallback_tried: list[str],
        retries_used: int,
        remote_executor: RemoteExecutor | None,
        reason_prefix: str,
        t0: float,
    ) -> SpecialistRoutingDecision | None:
        policy = self._escalation_policy
        if not (policy.enabled and request.allow_remote_escalation):
            return None
        if request.privacy_classification in policy.blocked_privacy_levels:
            exclusions.append(
                CandidateExclusion(
                    profile_id="remote-escalation",
                    model_id="remote",
                    reason=(
                        f"remote escalation blocked for privacy_classification="
                        f"'{request.privacy_classification}'"
                    ),
                )
            )
            return None

        call_cost = policy.estimated_call_cost_usd
        effective_budget = (
            min(policy.max_budget_usd, request.budget_usd)
            if request.budget_usd is not None
            else policy.max_budget_usd
        )
        if self._budget_spent_usd + call_cost > effective_budget + 1e-9:
            exclusions.append(
                CandidateExclusion(
                    profile_id="remote-escalation",
                    model_id="remote",
                    reason=(
                        f"remote escalation exceeds budget "
                        f"({self._budget_spent_usd + call_cost:.4f} > {effective_budget:.4f})"
                    ),
                )
            )
            return None

        remote_model = validate_remote_model(
            select_allowed_model(category, tier="advanced_reasoning")
        )
        clean_prompt, was_redacted = (
            redact_secrets(request.prompt)
            if policy.require_secret_redaction
            else (request.prompt, False)
        )

        output = None
        if remote_executor is not None:
            output = remote_executor(remote_model, clean_prompt)

        self._budget_spent_usd = round(self._budget_spent_usd + call_cost, 6)
        escalation_reason = f"{reason_prefix}; escalated to allowlisted '{remote_model}'."
        return SpecialistRoutingDecision(
            decision_id=decision_id,
            task_id=task_id,
            task_category=category,
            status=RoutingStatus.ESCALATED,
            selected_profile_id="remote-escalation",
            selected_model_id=remote_model,
            provider="remote-escalated",
            rationale=escalation_reason,
            escalated=True,
            escalation_reason=escalation_reason,
            redacted=was_redacted,
            retries_used=retries_used,
            fallback_chain_tried=fallback_tried,
            excluded_candidates=exclusions,
            output=output,
            estimated_cost_usd=call_cost,
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        )

    # ------------------------------------------------------------------
    # Runtime Helpers
    # ------------------------------------------------------------------

    def _get_loaded_model_ids(self) -> set[str]:
        if self._session_manager is None:
            return set()
        try:
            sessions = self._session_manager.list_sessions(active_only=True)
            return {s.model_id for s in sessions}
        except Exception:  # noqa: BLE001
            return set()

    def _is_memory_pressured(self) -> bool:
        if self._session_manager is not None:
            pressure = getattr(self._session_manager, "_memory_pressure", None)
            if pressure is not None and str(pressure).lower() in {"high", "critical"}:
                return True
        if self._hardware_scheduler is not None:
            try:
                snap = self._hardware_scheduler.get_hardware_snapshot()
                if str(snap.memory_pressure).lower() in {"high", "critical"}:
                    return True
            except Exception:  # noqa: BLE001
                pass
        return False

    def _get_available_ram_gb(self) -> float | None:
        if self._available_ram_gb_override is not None:
            return self._available_ram_gb_override
        if self._hardware_scheduler is not None:
            try:
                snap = self._hardware_scheduler.get_hardware_snapshot()
                return float(snap.available_ram_gb)
            except Exception:  # noqa: BLE001
                return None
        return None

    @staticmethod
    def _build_selection_rationale(cand: _ScoredCandidate, total_eligible: int) -> str:
        qual_str = (
            f"quality={cand.qualification.quality_score:.2f}"
            if cand.qualification and cand.qualification.quality_score is not None
            else "experimental"
        )
        reuse_str = ", reused active session" if cand.reused_session else ""
        return (
            f"Selected '{cand.model.model_id}' for profile '{cand.profile.profile_id}' "
            f"({qual_str}, score={cand.score}{reuse_str}; {total_eligible} eligible)"
        )

    def _record_decision(self, decision: SpecialistRoutingDecision) -> SpecialistRoutingDecision:
        self._decisions[decision.decision_id] = decision
        self._decision_order.append(decision.decision_id)
        return decision
