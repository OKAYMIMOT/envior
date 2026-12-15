"""PR IA-10 — Task-Based Model Routing Engine.

Routes tasks across four execution tiers using measured Qwen model capability
profiles, benchmark performance, host resource availability, latency/token
budgets, and failure history, with configurable fallback and escalation rules.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from packages.common_models.model_session_manager import MemoryPressureLevel
from packages.common_models.qwen_model_registry import BenchmarkRecord, QwenModelProfile
from packages.common_models.task_model_routing import (
    CandidateEvaluation,
    ExecutionTier,
    FailureHistoryEntry,
    ResourceAvailabilitySnapshot,
    RoutingDecision,
    RoutingPolicy,
    TaskCategory,
    TaskComplexity,
    TaskRoutingRequest,
)
from workers.intelligence.model_routing import select_allowed_model, validate_remote_model
from workers.intelligence.qwen_model_registry import QwenModelRegistry

_TIER1_CATEGORIES: frozenset[TaskCategory] = frozenset(
    {
        TaskCategory.CLASSIFICATION,
        TaskCategory.EXTRACTION,
        TaskCategory.SUMMARIZATION,
        TaskCategory.TOOL_SELECTION,
        TaskCategory.GENERAL,
    }
)

_TIER2_CATEGORIES: frozenset[TaskCategory] = frozenset(
    {
        TaskCategory.CODE_GENERATION,
        TaskCategory.DEBUGGING,
        TaskCategory.REPO_ANALYSIS,
        TaskCategory.ARCHITECTURE,
        TaskCategory.PLANNING,
        TaskCategory.SECURITY_REVIEW,
    }
)

_PROFILE_TIER_MAP: dict[str, ExecutionTier] = {
    "tier1_small": ExecutionTier.TIER1_SMALL_QWEN,
    "tier2_strong": ExecutionTier.TIER2_STRONG_QWEN,
    "tier3_escalation": ExecutionTier.TIER3_ESCALATION,
}


def _latest_benchmark(profile: QwenModelProfile) -> BenchmarkRecord | None:
    if not profile.benchmark_results:
        return None
    return max(profile.benchmark_results, key=lambda r: r.measured_at)


class TaskBasedModelRouter:
    """Four-tier task-based model router backed by QwenModelRegistry."""

    def __init__(
        self,
        registry: QwenModelRegistry,
        *,
        policy: RoutingPolicy | None = None,
    ) -> None:
        self._registry = registry
        self._policy = policy or RoutingPolicy()
        self._failures: dict[tuple[str, TaskCategory], FailureHistoryEntry] = {}
        self._history: list[RoutingDecision] = []

    @property
    def policy(self) -> RoutingPolicy:
        return self._policy

    def record_failure(
        self,
        model_id: str,
        task_category: TaskCategory,
        error: str | None = None,
    ) -> FailureHistoryEntry:
        """Record an execution failure for (model_id, task_category)."""
        key = (model_id.strip(), task_category)
        entry = self._failures.get(key)
        if entry is None:
            entry = FailureHistoryEntry(
                model_id=model_id.strip(),
                task_category=task_category,
                consecutive_failures=1,
                total_failures=1,
                last_error=error,
                last_failed_at=datetime.now(UTC),
            )
            self._failures[key] = entry
        else:
            entry.consecutive_failures += 1
            entry.total_failures += 1
            entry.last_error = error
            entry.last_failed_at = datetime.now(UTC)
        return entry

    def record_success(self, model_id: str, task_category: TaskCategory) -> None:
        """Reset consecutive failures after a successful execution."""
        key = (model_id.strip(), task_category)
        entry = self._failures.get(key)
        if entry is not None:
            entry.consecutive_failures = 0

    def get_failure_entry(
        self, model_id: str, task_category: TaskCategory
    ) -> FailureHistoryEntry | None:
        return self._failures.get((model_id.strip(), task_category))

    def get_history(self) -> list[RoutingDecision]:
        """Return all recorded routing decisions."""
        return list(self._history)

    def get_summary(self) -> dict[str, Any]:
        """Return aggregate counts by tier, fallback, and escalation."""
        tier_counts: dict[str, int] = {tier.value: 0 for tier in ExecutionTier}
        fallbacks = 0
        escalations = 0
        for d in self._history:
            tier_counts[d.selected_tier.value] += 1
            if d.fallback_used:
                fallbacks += 1
            if d.escalated:
                escalations += 1
        return {
            "total_decisions": len(self._history),
            "by_tier": tier_counts,
            "fallback_count": fallbacks,
            "escalation_count": escalations,
        }

    def determine_target_tier(self, request: TaskRoutingRequest) -> tuple[ExecutionTier, str]:
        """Determine the ideal execution tier before availability/resource filtering."""
        if request.preferred_tier is not None:
            return request.preferred_tier, f"caller preferred {request.preferred_tier.value}"

        if request.task_category == TaskCategory.DETERMINISTIC:
            return (
                ExecutionTier.TIER0_DETERMINISTIC,
                "deterministic task category avoids LLM inference",
            )

        if request.complexity == TaskComplexity.TRIVIAL and not request.required_capabilities:
            return (
                ExecutionTier.TIER0_DETERMINISTIC,
                "trivial task with no LLM capability requirements routed to Tier 0",
            )

        if (
            request.task_category in _TIER2_CATEGORIES
            or request.complexity in {TaskComplexity.HIGH, TaskComplexity.CRITICAL}
            or request.context_tokens >= self._policy.large_context_tier2_threshold
        ):
            return (
                ExecutionTier.TIER2_STRONG_QWEN,
                (
                    f"complex/specialized task ({request.task_category.value}, "
                    f"complexity={request.complexity.value}, ctx={request.context_tokens}) "
                    "targets Tier 2 strong Qwen"
                ),
            )

        if request.task_category in _TIER1_CATEGORIES:
            return (
                ExecutionTier.TIER1_SMALL_QWEN,
                f"routine task ({request.task_category.value}, complexity={request.complexity.value}) targets Tier 1 small Qwen",
            )

        return ExecutionTier.TIER1_SMALL_QWEN, "default routine routing to Tier 1 small Qwen"

    def _evaluate_candidate(
        self,
        profile: QwenModelProfile,
        request: TaskRoutingRequest,
        resources: ResourceAvailabilitySnapshot,
    ) -> CandidateEvaluation:
        tier = _PROFILE_TIER_MAP.get(profile.tier, ExecutionTier.TIER1_SMALL_QWEN)
        rejections: list[str] = []
        notes: list[str] = []

        # 1. Runtime availability
        if not profile.availability.is_runtime_available:
            rejections.append(f"runtime_unavailable:{profile.availability.status.value}")

        # 2. Context capacity
        if profile.context_capacity < request.context_tokens:
            rejections.append(
                f"context_capacity_insufficient:{profile.context_capacity}<{request.context_tokens}"
            )

        # 3. Token budget check (if specified, ensure context fits within token budget)
        if request.token_budget is not None and request.context_tokens > request.token_budget:
            rejections.append(
                f"token_budget_exceeded:{request.context_tokens}>{request.token_budget}"
            )

        # 4. Required capabilities (advertised != proven)
        for cap in request.required_capabilities:
            norm = cap.strip().lower()
            if norm == "tool_calling":
                if not profile.tool_calling.is_working:
                    rejections.append("capability_unverified:tool_calling")
            elif norm == "structured_output":
                if not profile.structured_output.is_working:
                    rejections.append("capability_unverified:structured_output")
            elif norm not in {c.lower() for c in profile.task_capabilities}:
                rejections.append(f"capability_missing:{norm}")

        # 5. Resource availability (RAM + memory pressure)
        est_ram = profile.memory_estimate.estimate_total_ram_gb(request.context_tokens)
        is_loaded = profile.model_id in resources.loaded_models
        if resources.memory_pressure == MemoryPressureLevel.CRITICAL and not is_loaded:
            rejections.append("memory_pressure_critical:cannot_load_new_model")
        elif (
            not is_loaded
            and est_ram + self._policy.ram_headroom_gb > resources.available_ram_gb
        ):
            rejections.append(
                f"insufficient_ram:need={est_ram + self._policy.ram_headroom_gb:.2f}GB>"
                f"avail={resources.available_ram_gb:.2f}GB"
            )

        # 6. Benchmark performance & latency budget
        bench = _latest_benchmark(profile)
        score = 0.5
        if bench is not None:
            if not bench.passed:
                rejections.append("benchmark_failed")
            if (
                bench.task_success_rate is not None
                and bench.task_success_rate < self._policy.min_benchmark_success_rate
            ):
                rejections.append(
                    f"benchmark_success_below_min:{bench.task_success_rate:.2f}<"
                    f"{self._policy.min_benchmark_success_rate:.2f}"
                )
            if (
                request.latency_budget_ms is not None
                and bench.avg_latency_ms is not None
                and bench.avg_latency_ms > request.latency_budget_ms
            ):
                rejections.append(
                    f"latency_budget_exceeded:{bench.avg_latency_ms:.1f}ms>"
                    f"{request.latency_budget_ms:.1f}ms"
                )
            # Composite quality/speed score
            success = bench.task_success_rate if bench.task_success_rate is not None else 0.7
            schema = bench.schema_validity_rate if bench.schema_validity_rate is not None else 0.7
            tps_bonus = min((bench.tokens_per_second or 10.0) / 100.0, 0.25)
            score = round(0.5 * success + 0.25 * schema + tps_bonus, 4)
            notes.append(f"benchmark_score={score:.3f}")
        else:
            notes.append("no_benchmark_using_default_score")

        # 7. Failure history circuit-breaker
        fail_entry = self.get_failure_entry(profile.model_id, request.task_category)
        if fail_entry is not None:
            if fail_entry.consecutive_failures >= self._policy.max_consecutive_failures:
                rejections.append(
                    f"failure_circuit_open:consecutive={fail_entry.consecutive_failures}"
                )
            elif fail_entry.consecutive_failures > 0:
                penalty = 0.1 * fail_entry.consecutive_failures
                score = max(0.0, round(score - penalty, 4))
                notes.append(f"failure_penalty=-{penalty:.2f}")

        # 8. Loaded-session affinity bonus
        if is_loaded:
            score = round(score + self._policy.prefer_loaded_model_bonus, 4)
            notes.append("loaded_session_affinity_bonus")

        return CandidateEvaluation(
            model_id=profile.model_id,
            tier=tier,
            eligible=len(rejections) == 0,
            score=score,
            rejection_reasons=rejections,
            notes=notes,
        )

    def _select_from_tier(
        self,
        tier: ExecutionTier,
        request: TaskRoutingRequest,
        resources: ResourceAvailabilitySnapshot,
        evaluations: list[CandidateEvaluation],
    ) -> tuple[QwenModelProfile, CandidateEvaluation] | None:
        candidates = [
            p
            for p in self._registry.list_all()
            if _PROFILE_TIER_MAP.get(p.tier) == tier
        ]
        eligible_pairs: list[tuple[QwenModelProfile, CandidateEvaluation]] = []
        for profile in candidates:
            ev = self._evaluate_candidate(profile, request, resources)
            evaluations.append(ev)
            if ev.eligible:
                eligible_pairs.append((profile, ev))

        if not eligible_pairs:
            return None
        eligible_pairs.sort(key=lambda pair: pair[1].score, reverse=True)
        return eligible_pairs[0]

    def _try_escalation(
        self,
        request: TaskRoutingRequest,
        reason_prefix: str,
    ) -> tuple[str | None, list[str]]:
        esc = self._policy.escalation_rule
        if not esc.enabled:
            return None, ["escalation_disabled_by_policy"]
        if not request.allow_escalation:
            return None, ["escalation_disallowed_by_request"]
        if (
            esc.allowed_categories is not None
            and request.task_category not in esc.allowed_categories
        ):
            return None, [f"escalation_not_allowed_for_category:{request.task_category.value}"]

        remote_model = select_allowed_model(
            request.task_category.value, tier="advanced_reasoning"
        )
        validate_remote_model(remote_model)
        return remote_model, [reason_prefix, f"escalated_to_approved_remote:{remote_model}"]

    def route_task(
        self,
        request: TaskRoutingRequest,
        *,
        resources: ResourceAvailabilitySnapshot | None = None,
    ) -> RoutingDecision:
        """Route a task to the lowest sufficient, available, and capable tier/model."""
        res = resources or ResourceAvailabilitySnapshot()
        target_tier, target_reason = self.determine_target_tier(request)
        decision_id = f"route-{uuid.uuid4().hex[:12]}"
        evaluations: list[CandidateEvaluation] = []

        # Tier 0: Deterministic software path (zero LLM inference)
        if target_tier == ExecutionTier.TIER0_DETERMINISTIC:
            decision = RoutingDecision(
                decision_id=decision_id,
                task_id=request.task_id,
                task_category=request.task_category,
                target_tier=target_tier,
                selected_tier=ExecutionTier.TIER0_DETERMINISTIC,
                selected_model_id="deterministic",
                provider="deterministic",
                fallback_used=False,
                escalated=False,
                reason=target_reason,
                reasons=[target_reason],
                candidate_evaluations=[],
                estimated_latency_ms=1.0,
                estimated_ram_gb=0.0,
            )
            self._history.append(decision)
            return decision

        # Direct Tier 3 request
        if target_tier == ExecutionTier.TIER3_ESCALATION:
            remote_model, esc_reasons = self._try_escalation(request, target_reason)
            decision = RoutingDecision(
                decision_id=decision_id,
                task_id=request.task_id,
                task_category=request.task_category,
                target_tier=target_tier,
                selected_tier=ExecutionTier.TIER3_ESCALATION,
                selected_model_id=remote_model,
                provider="remote_escalation" if remote_model else "none",
                fallback_used=False,
                escalated=remote_model is not None,
                reason="; ".join(esc_reasons),
                reasons=esc_reasons,
                candidate_evaluations=[],
            )
            self._history.append(decision)
            return decision

        # Try target local Qwen tier first
        chosen = self._select_from_tier(target_tier, request, res, evaluations)
        if chosen is not None:
            profile, ev = chosen
            bench = _latest_benchmark(profile)
            est_ram = profile.memory_estimate.estimate_total_ram_gb(request.context_tokens)
            reasons = [target_reason, f"selected={profile.model_id}", f"score={ev.score:.3f}"]
            decision = RoutingDecision(
                decision_id=decision_id,
                task_id=request.task_id,
                task_category=request.task_category,
                target_tier=target_tier,
                selected_tier=target_tier,
                selected_model_id=profile.model_id,
                provider="local_qwen",
                fallback_used=False,
                escalated=False,
                reason="; ".join(reasons),
                reasons=reasons,
                candidate_evaluations=evaluations,
                estimated_latency_ms=bench.avg_latency_ms if bench else None,
                estimated_ram_gb=est_ram,
            )
            self._history.append(decision)
            return decision

        # Controlled fallback chain
        fallback_order = (
            self._policy.fallback_rule.tier2_fallback_order
            if target_tier == ExecutionTier.TIER2_STRONG_QWEN
            else self._policy.fallback_rule.tier1_fallback_order
        )
        reasons = [target_reason, f"no_eligible_model_in_{target_tier.value}"]

        for fb_tier in fallback_order:
            if fb_tier == ExecutionTier.TIER3_ESCALATION:
                remote_model, esc_reasons = self._try_escalation(
                    request, f"fallback_from_{target_tier.value}"
                )
                reasons.extend(esc_reasons)
                if remote_model is not None:
                    decision = RoutingDecision(
                        decision_id=decision_id,
                        task_id=request.task_id,
                        task_category=request.task_category,
                        target_tier=target_tier,
                        selected_tier=ExecutionTier.TIER3_ESCALATION,
                        selected_model_id=remote_model,
                        provider="remote_escalation",
                        fallback_used=True,
                        escalated=True,
                        reason="; ".join(reasons),
                        reasons=reasons,
                        candidate_evaluations=evaluations,
                    )
                    self._history.append(decision)
                    return decision
                continue

            fb_chosen = self._select_from_tier(fb_tier, request, res, evaluations)
            if fb_chosen is not None:
                profile, ev = fb_chosen
                bench = _latest_benchmark(profile)
                est_ram = profile.memory_estimate.estimate_total_ram_gb(request.context_tokens)
                reasons.append(f"fallback_selected={profile.model_id}({fb_tier.value})")
                decision = RoutingDecision(
                    decision_id=decision_id,
                    task_id=request.task_id,
                    task_category=request.task_category,
                    target_tier=target_tier,
                    selected_tier=fb_tier,
                    selected_model_id=profile.model_id,
                    provider="local_qwen",
                    fallback_used=True,
                    escalated=False,
                    reason="; ".join(reasons),
                    reasons=reasons,
                    candidate_evaluations=evaluations,
                    estimated_latency_ms=bench.avg_latency_ms if bench else None,
                    estimated_ram_gb=est_ram,
                )
                self._history.append(decision)
                return decision

        # No eligible route anywhere
        reasons.append("no_route_available")
        decision = RoutingDecision(
            decision_id=decision_id,
            task_id=request.task_id,
            task_category=request.task_category,
            target_tier=target_tier,
            selected_tier=target_tier,
            selected_model_id=None,
            provider="none",
            fallback_used=True,
            escalated=False,
            reason="; ".join(reasons),
            reasons=reasons,
            candidate_evaluations=evaluations,
        )
        self._history.append(decision)
        return decision
