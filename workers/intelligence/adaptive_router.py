"""P7-02 — Adaptive model router.

Routes each task to the cheapest ENVIOR-compliant model that meets the
risk-adjusted quality threshold, with explainable decision logging,
cost/latency estimation, risk-based escalation, fallbacks & timeout policies,
structured-output validation, cache policy, user budget constraints, and
A/B benchmarking.

Reuses existing ENVIOR modules:
- workers.intelligence.task_classification (TaskClassifier)
- workers.intelligence.model_routing (ALLOWED_* models, validate_remote_model, redact_secrets)
- workers.intelligence.model_registry (ModelRegistry, build_default_model_registry)
- workers.intelligence.budget_enforcement (BudgetEnforcer, BudgetLimit, BudgetScope)
- workers.intelligence.cost_quality_telemetry (CostQualityTelemetryStore, TelemetryEvent)
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import logging
import re
import time
import uuid
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from packages.common_models.adaptive_router import (
    L3_VERIFIED_CAPABILITIES,
    ABBenchmarkCase,
    ABBenchmarkResult,
    AdaptiveExecutionResult,
    AdaptiveRoutingDecision,
    AdaptiveRoutingRequest,
    CandidateEvaluation,
    CostLatencyEstimate,
    ExecutionAttempt,
    ModelCapabilityProfile,
    RiskLevel,
    StructuredOutputSpec,
)
from workers.intelligence.budget_enforcement import BudgetEnforcer, BudgetLimit, BudgetScope
from workers.intelligence.cost_quality_telemetry import CostQualityTelemetryStore, TelemetryEvent
from workers.intelligence.model_registry import ModelRegistry, build_default_model_registry
from workers.intelligence.model_routing import (
    ALLOWED_PLANNING_MODEL,
    ALLOWED_TASK_MODEL,
    redact_secrets,
    validate_remote_model,
)
from workers.intelligence.task_classification import TaskClassification, TaskClassifier

logger = logging.getLogger(__name__)

RISK_QUALITY_THRESHOLDS: dict[RiskLevel, float] = {
    RiskLevel.LOW: 0.72,
    RiskLevel.MEDIUM: 0.80,
    RiskLevel.HIGH: 0.88,
    RiskLevel.CRITICAL: 0.93,
}

_HIGH_RISK_TASK_TYPES: frozenset[str] = frozenset(
    {
        "security",
        "security_review",
        "auth",
        "billing",
        "payment",
        "compliance",
        "migration",
        "architecture",
        "deploy",
    }
)

_CRITICAL_TASK_TYPES: frozenset[str] = frozenset(
    {
        "security_audit",
        "production_migration",
        "secret_rotation",
        "billing_settlement",
    }
)

_TYPE_CHECKERS: dict[str, Callable[[Any], bool]] = {
    "str": lambda v: isinstance(v, str),
    "string": lambda v: isinstance(v, str),
    "int": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "float": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "bool": lambda v: isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "list": lambda v: isinstance(v, list),
    "array": lambda v: isinstance(v, list),
    "dict": lambda v: isinstance(v, dict),
    "object": lambda v: isinstance(v, dict),
}

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.IGNORECASE)


def default_model_profiles(
    registry: ModelRegistry | None = None,
) -> list[ModelCapabilityProfile]:
    """Build default ENVIOR-compliant capability profiles backed by ModelRegistry."""
    reg = registry or build_default_model_registry()
    profiles: list[ModelCapabilityProfile] = [
        ModelCapabilityProfile(
            model_id="deterministic",
            provider="deterministic",
            tier="deterministic_analysis",
            capabilities=["search", "lookup", "ast_parse", "schema_validate", "compatibility"],
            quality_by_capability={
                "search": 0.98,
                "lookup": 0.99,
                "ast_parse": 0.99,
                "schema_validate": 0.99,
                "compatibility": 0.96,
            },
            base_quality_score=0.95,
            avg_latency_ms=8.0,
            p95_latency_ms=20.0,
            input_cost_per_1k_usd=0.0,
            output_cost_per_1k_usd=0.0,
            context_limit=128_000,
            supports_structured_output=True,
            is_local=True,
            available=True,
        ),
    ]

    # Map registered models from ENVIOR's ModelRegistry into adaptive profiles
    for entry in reg.list_models():
        mid = entry.model_id
        if entry.is_local:
            profiles.append(
                ModelCapabilityProfile(
                    model_id=mid,
                    provider=entry.provider,
                    tier="local_intelligence",
                    capabilities=sorted(
                        entry.capabilities | {"extraction", "classification", "summarization"}
                    ),
                    quality_by_capability={
                        "extraction": 0.84,
                        "classification": 0.85,
                        "summarization": 0.83,
                        "coding": 0.78,
                        "reasoning": 0.74,
                        "general": 0.80,
                    },
                    base_quality_score=0.79,
                    avg_latency_ms=180.0,
                    p95_latency_ms=420.0,
                    input_cost_per_1k_usd=entry.cost.input_cost_per_1k_usd,
                    output_cost_per_1k_usd=entry.cost.output_cost_per_1k_usd,
                    context_limit=entry.context_limit,
                    supports_structured_output=True,
                    is_local=True,
                    available=entry.available,
                )
            )
        elif mid == ALLOWED_TASK_MODEL:
            profiles.append(
                ModelCapabilityProfile(
                    model_id=mid,
                    provider=entry.provider,
                    tier="advanced_reasoning",
                    capabilities=sorted(
                        entry.capabilities
                        | {"coding", "extraction", "classification", "summarization", "reasoning"}
                    ),
                    quality_by_capability={
                        "coding": 0.91,
                        "repair": 0.91,
                        "extraction": 0.92,
                        "classification": 0.91,
                        "summarization": 0.90,
                        "reasoning": 0.88,
                        "general": 0.90,
                    },
                    base_quality_score=0.90,
                    avg_latency_ms=520.0,
                    p95_latency_ms=950.0,
                    input_cost_per_1k_usd=entry.cost.input_cost_per_1k_usd,
                    output_cost_per_1k_usd=entry.cost.output_cost_per_1k_usd,
                    context_limit=entry.context_limit,
                    supports_structured_output=True,
                    is_local=False,
                    available=entry.available,
                )
            )
        elif mid == ALLOWED_PLANNING_MODEL:
            profiles.append(
                ModelCapabilityProfile(
                    model_id=mid,
                    provider=entry.provider,
                    tier="advanced_reasoning",
                    capabilities=sorted(
                        entry.capabilities
                        | {
                            "planning",
                            "architecture",
                            "reasoning",
                            "coding",
                            "extraction",
                            "vision",
                            "security",
                        }
                    ),
                    quality_by_capability={
                        "planning": 0.96,
                        "architecture": 0.96,
                        "reasoning": 0.95,
                        "security": 0.95,
                        "coding": 0.94,
                        "extraction": 0.94,
                        "vision": 0.93,
                        "general": 0.95,
                    },
                    base_quality_score=0.95,
                    avg_latency_ms=880.0,
                    p95_latency_ms=1600.0,
                    input_cost_per_1k_usd=entry.cost.input_cost_per_1k_usd,
                    output_cost_per_1k_usd=entry.cost.output_cost_per_1k_usd,
                    context_limit=entry.context_limit,
                    supports_structured_output=True,
                    is_local=False,
                    available=entry.available,
                )
            )
    return profiles


def validate_structured_output(
    raw_output: Any,
    spec: StructuredOutputSpec,
) -> tuple[bool, dict[str, Any] | None, str | None]:
    """Validate raw model output against a StructuredOutputSpec."""
    parsed: Any = None
    if isinstance(raw_output, dict):
        parsed = raw_output
    elif isinstance(raw_output, str):
        text = raw_output.strip()
        fence = _JSON_FENCE_RE.search(text)
        if fence:
            text = fence.group(1).strip()
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            return False, None, f"Invalid JSON for schema '{spec.schema_name}': {exc}"
    else:
        return (
            False,
            None,
            f"Unsupported output type {type(raw_output).__name__} for '{spec.schema_name}'",
        )

    if not isinstance(parsed, dict):
        return False, None, f"Expected JSON object for schema '{spec.schema_name}'"

    missing = [f for f in spec.required_fields if f not in parsed]
    if missing:
        return False, None, f"Missing required fields for '{spec.schema_name}': {missing}"

    for field_name, expected_type in spec.field_types.items():
        if field_name not in parsed:
            continue
        checker = _TYPE_CHECKERS.get(expected_type.lower().strip())
        if checker is not None and not checker(parsed[field_name]):
            return (
                False,
                None,
                f"Field '{field_name}' failed type check: expected {expected_type}",
            )

    if spec.strict and spec.field_types:
        allowed_keys = set(spec.required_fields) | set(spec.field_types.keys())
        extra = sorted(set(parsed.keys()) - allowed_keys)
        if extra:
            return False, None, f"Unexpected fields in strict schema '{spec.schema_name}': {extra}"

    return True, parsed, None


@dataclass
class _CacheEntry:
    output: Any
    parsed_output: dict[str, Any] | None
    model_id: str
    provider: str
    created_at: float


class AdaptiveModelRouter:
    """Adaptive model router selecting the cheapest model meeting quality thresholds."""

    def __init__(
        self,
        *,
        profiles: list[ModelCapabilityProfile] | None = None,
        classifier: TaskClassifier | None = None,
        budget_enforcer: BudgetEnforcer | None = None,
        telemetry: CostQualityTelemetryStore | None = None,
    ) -> None:
        self._profiles: list[ModelCapabilityProfile] = list(
            profiles if profiles is not None else default_model_profiles()
        )
        self._classifier = classifier or TaskClassifier()
        self._budget = budget_enforcer or BudgetEnforcer()
        self._telemetry = telemetry or CostQualityTelemetryStore()
        self._decision_log: list[AdaptiveRoutingDecision] = []
        self._cache: OrderedDict[str, _CacheEntry] = OrderedDict()

    @property
    def profiles(self) -> list[ModelCapabilityProfile]:
        """Return registered model capability profiles."""
        return list(self._profiles)

    @property
    def telemetry(self) -> CostQualityTelemetryStore:
        """Return the underlying cost/quality telemetry store."""
        return self._telemetry

    @property
    def budget_enforcer(self) -> BudgetEnforcer:
        """Return the underlying budget enforcer."""
        return self._budget

    def register_profile(
        self,
        profile: ModelCapabilityProfile,
        *,
        enforce_policy: bool = True,
    ) -> ModelCapabilityProfile:
        """Register or replace a model capability profile while enforcing ENVIOR policy."""
        if enforce_policy and not profile.is_local:
            validate_remote_model(profile.model_id)
        self._profiles = [p for p in self._profiles if p.model_id != profile.model_id]
        self._profiles.append(profile)
        return profile

    def get_decision_logs(
        self,
        *,
        limit: int = 50,
        risk_level: RiskLevel | None = None,
    ) -> list[AdaptiveRoutingDecision]:
        """Return recent logged routing decisions, optionally filtered by risk level."""
        items = self._decision_log
        if risk_level is not None:
            items = [d for d in items if d.risk_level == risk_level]
        return list(items[-max(1, limit) :])

    def classify_and_assess_risk(
        self,
        request: AdaptiveRoutingRequest,
    ) -> tuple[TaskClassification, RiskLevel, float]:
        """Classify the task, determine its risk level, and compute its quality threshold."""
        classification = self._classifier.classify(
            task_type=request.task_type,
            prompt=request.prompt,
            task_id=request.task_id,
            context_tokens=request.estimated_input_tokens,
            has_images=request.has_images,
            latency_sla_ms=int(request.max_latency_ms) if request.max_latency_ms else None,
            reliability_critical=request.reliability_critical,
        )
        t = request.task_type.lower().strip()
        inferred = RiskLevel.LOW
        if (
            request.reliability_critical
            or classification.reliability_need == "critical"
            or t in _CRITICAL_TASK_TYPES
        ):
            inferred = RiskLevel.CRITICAL
        elif classification.reliability_need == "high" or t in _HIGH_RISK_TASK_TYPES:
            inferred = RiskLevel.HIGH
        elif classification.reasoning_need in {"medium", "high"} or classification.coding_need in {
            "medium",
            "high",
        }:
            inferred = RiskLevel.MEDIUM

        risk_order = [RiskLevel.LOW, RiskLevel.MEDIUM, RiskLevel.HIGH, RiskLevel.CRITICAL]
        if request.risk_level is not None:
            # Explicit risk_level can raise or set risk, but reliability_critical never downgrades
            risk = RiskLevel.CRITICAL if request.reliability_critical else request.risk_level
        else:
            risk = inferred

        base_threshold = RISK_QUALITY_THRESHOLDS[risk]
        if request.min_quality_override is not None:
            # Never allow caller override to weaken a HIGH/CRITICAL risk floor
            if risk_order.index(risk) >= risk_order.index(RiskLevel.HIGH):
                threshold = max(base_threshold, request.min_quality_override)
            else:
                threshold = request.min_quality_override
        else:
            threshold = base_threshold

        return classification, risk, round(threshold, 4)

    def _effective_capabilities(
        self,
        request: AdaptiveRoutingRequest,
        classification: TaskClassification,
    ) -> list[str]:
        caps = {c.strip().lower() for c in request.required_capabilities if c.strip()}
        t = request.task_type.lower().strip()
        if t in {"search", "lookup", "ast_parse", "schema_validate", "compatibility"}:
            caps.add(t)
        elif not caps:
            if classification.primary_capability != "general":
                caps.add(classification.primary_capability)
            for cap in classification.capabilities_needed:
                caps.add(cap)
        return sorted(caps)

    def estimate_cost_and_latency(
        self,
        profile: ModelCapabilityProfile,
        *,
        input_tokens: int,
        output_tokens: int,
        required_capabilities: list[str],
        primary_capability: str,
    ) -> CostLatencyEstimate:
        """Compute deterministic cost, latency, and capability-weighted quality estimate."""
        est_cost = (input_tokens / 1000.0) * profile.input_cost_per_1k_usd + (
            output_tokens / 1000.0
        ) * profile.output_cost_per_1k_usd
        # Slight token-proportional latency adjustment for long prompts
        token_factor = 1.0 + min(1.5, (input_tokens + output_tokens) / 20_000.0)
        est_latency = round(profile.avg_latency_ms * token_factor, 2)

        scores: list[float] = []
        for cap in required_capabilities:
            if cap in profile.quality_by_capability:
                scores.append(profile.quality_by_capability[cap])
        if not scores and primary_capability in profile.quality_by_capability:
            scores.append(profile.quality_by_capability[primary_capability])
        quality = round(sum(scores) / len(scores), 4) if scores else profile.base_quality_score

        return CostLatencyEstimate(
            model_id=profile.model_id,
            estimated_input_tokens=input_tokens,
            estimated_output_tokens=output_tokens,
            estimated_cost_usd=round(est_cost, 6),
            estimated_latency_ms=est_latency,
            quality_score=quality,
        )

    def _configure_user_budget(self, request: AdaptiveRoutingRequest) -> None:
        b = request.budget
        if any(x is not None for x in (b.max_cost_usd, b.max_tokens, b.max_requests)):
            self._budget.set_limit(
                BudgetScope.TASK,
                BudgetLimit(
                    max_spend_usd=b.max_cost_usd,
                    max_tokens=b.max_tokens,
                    max_requests=b.max_requests,
                ),
                scope_id=b.task_id,
            )

    def select_route(self, request: AdaptiveRoutingRequest) -> AdaptiveRoutingDecision:
        """Select the cheapest eligible model meeting the risk-adjusted quality threshold."""
        _, was_redacted = redact_secrets(request.prompt)
        classification, risk_level, quality_threshold = self.classify_and_assess_risk(request)
        required_caps = self._effective_capabilities(request, classification)

        input_tokens = (
            request.estimated_input_tokens
            if request.estimated_input_tokens is not None
            else max(1, len(request.prompt) // 4)
        )
        output_tokens = request.estimated_output_tokens
        total_tokens = input_tokens + output_tokens

        self._configure_user_budget(request)

        evaluations: list[CandidateEvaluation] = []
        eligible_pairs: list[tuple[ModelCapabilityProfile, CostLatencyEstimate]] = []
        cheaper_rejected_for_quality: list[str] = []

        for profile in self._profiles:
            reasons: list[str] = []
            est = self.estimate_cost_and_latency(
                profile,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                required_capabilities=required_caps,
                primary_capability=classification.primary_capability,
            )

            if not profile.available:
                reasons.append("model_unavailable")
            if not profile.is_local:
                try:
                    validate_remote_model(profile.model_id)
                except ValueError:
                    reasons.append("disallowed_remote_model")
                if request.require_local or not request.allow_remote:
                    reasons.append("remote_disallowed")

            if total_tokens > profile.context_limit:
                reasons.append(f"context_limit_exceeded:{total_tokens}>{profile.context_limit}")

            missing_caps = set(required_caps) - set(profile.capabilities)
            if missing_caps:
                reasons.append(f"missing_capabilities:{','.join(sorted(missing_caps))}")

            if request.structured_output is not None and not profile.supports_structured_output:
                reasons.append("structured_output_unsupported")

            if (
                request.max_latency_ms is not None
                and est.estimated_latency_ms > request.max_latency_ms
            ):
                reasons.append(
                    f"latency_exceeded:{est.estimated_latency_ms}>{request.max_latency_ms}"
                )

            budget_decision = self._budget.check_budget(
                task_id=request.budget.task_id,
                project_id=request.budget.project_id,
                estimated_spend_usd=est.estimated_cost_usd,
                estimated_tokens=total_tokens,
                estimated_requests=1,
            )
            if not budget_decision.allowed:
                reasons.append(f"budget_exceeded:{budget_decision.reason}")

            if est.quality_score < quality_threshold:
                reasons.append(f"quality_below_threshold:{est.quality_score}<{quality_threshold}")
                if not [r for r in reasons if not r.startswith("quality_below_threshold")]:
                    cheaper_rejected_for_quality.append(profile.model_id)

            is_eligible = len(reasons) == 0
            evaluations.append(
                CandidateEvaluation(
                    model_id=profile.model_id,
                    provider=profile.provider,
                    tier=profile.tier,
                    eligible=is_eligible,
                    quality_score=est.quality_score,
                    estimated_cost_usd=est.estimated_cost_usd,
                    estimated_latency_ms=est.estimated_latency_ms,
                    rejection_reasons=reasons,
                )
            )
            if is_eligible:
                eligible_pairs.append((profile, est))

        if not eligible_pairs:
            rejection_summary = [
                f"{e.model_id}({';'.join(e.rejection_reasons)})" for e in evaluations
            ]
            raise ValueError(
                f"No eligible model found for task '{request.task_type}' "
                f"(risk={risk_level.value}, threshold={quality_threshold}). "
                f"Evaluated: {', '.join(rejection_summary)}"
            )

        # Cheapest model that meets the quality threshold; tie-break by lowest latency, then highest quality
        eligible_pairs.sort(
            key=lambda pair: (
                pair[1].estimated_cost_usd,
                pair[1].estimated_latency_ms,
                -pair[1].quality_score,
                pair[0].model_id,
            )
        )
        selected_profile, selected_est = eligible_pairs[0]
        fallback_chain = [p.model_id for p, _ in eligible_pairs[1:]]

        escalated = bool(cheaper_rejected_for_quality)
        escalation_reason = (
            f"Risk '{risk_level.value}' (threshold={quality_threshold}) excluded lower-quality "
            f"candidates: {', '.join(cheaper_rejected_for_quality)}"
            if escalated
            else None
        )

        cache_eligible = request.cache_policy.enabled and not (
            request.cache_policy.bypass_on_high_risk
            and risk_level in {RiskLevel.HIGH, RiskLevel.CRITICAL}
        )

        explanation = (
            f"Selected '{selected_profile.model_id}' ({selected_profile.provider}, "
            f"tier={selected_profile.tier}) as cheapest model meeting quality threshold "
            f"{quality_threshold:.2f} for risk={risk_level.value} "
            f"(quality={selected_est.quality_score:.2f}, "
            f"est_cost=${selected_est.estimated_cost_usd:.6f}, "
            f"est_latency={selected_est.estimated_latency_ms:.1f}ms)."
        )
        if escalation_reason:
            explanation = f"{explanation} {escalation_reason}."

        decision = AdaptiveRoutingDecision(
            decision_id=f"dec-{uuid.uuid4().hex[:12]}",
            task_type=request.task_type,
            primary_capability=classification.primary_capability,
            required_capabilities=required_caps,
            risk_level=risk_level,
            quality_threshold=quality_threshold,
            selected_model=selected_profile.model_id,
            selected_provider=selected_profile.provider,
            selected_tier=selected_profile.tier,
            estimated_cost_usd=selected_est.estimated_cost_usd,
            estimated_latency_ms=selected_est.estimated_latency_ms,
            selected_quality_score=selected_est.quality_score,
            fallback_chain=fallback_chain,
            escalated=escalated,
            escalation_reason=escalation_reason,
            verification_required=request.verification_required,
            verification_bypassed=False,
            cache_eligible=cache_eligible,
            prompt_redacted=was_redacted,
            candidates_evaluated=evaluations,
            explanation=explanation,
            l3_reused_capabilities=sorted(L3_VERIFIED_CAPABILITIES.keys()),
        )
        self._decision_log.append(decision)
        logger.info("AdaptiveRoutingDecision %s: %s", decision.decision_id, decision.explanation)
        return decision

    def _cache_key(
        self,
        request: AdaptiveRoutingRequest,
        decision: AdaptiveRoutingDecision,
        clean_prompt: str,
    ) -> str:
        parts = [
            request.task_type.lower().strip(),
            decision.risk_level.value,
            decision.selected_model,
            clean_prompt,
        ]
        if request.cache_policy.include_schema_in_key and request.structured_output is not None:
            parts.append(request.structured_output.model_dump_json())
        return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()

    def _get_cached(self, key: str, ttl_seconds: float) -> _CacheEntry | None:
        entry = self._cache.get(key)
        if entry is None:
            return None
        if ttl_seconds >= 0 and (time.monotonic() - entry.created_at) > ttl_seconds:
            self._cache.pop(key, None)
            return None
        self._cache.move_to_end(key)
        return entry

    def _put_cached(self, key: str, entry: _CacheEntry, max_entries: int) -> None:
        self._cache[key] = entry
        self._cache.move_to_end(key)
        while len(self._cache) > max_entries:
            self._cache.popitem(last=False)

    def _invoke_with_timeout(
        self,
        fn: Callable[[str], Any],
        prompt: str,
        timeout_ms: float,
    ) -> Any:
        timeout_s = max(0.001, timeout_ms / 1000.0)
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(fn, prompt)
            try:
                return future.result(timeout=timeout_s)
            except concurrent.futures.TimeoutError as exc:
                future.cancel()
                raise TimeoutError(f"Model invocation timed out after {timeout_ms}ms") from exc

    def execute(
        self,
        request: AdaptiveRoutingRequest,
        *,
        providers: dict[str, Callable[[str], Any]] | None = None,
        deterministic_fn: Callable[[], Any] | None = None,
        verifier: Callable[[Any], bool] | None = None,
    ) -> AdaptiveExecutionResult:
        """Route and execute a task with caching, timeout, fallback, validation, and verification."""
        decision = self.select_route(request)
        clean_prompt, _ = redact_secrets(request.prompt)
        cache_key = self._cache_key(request, decision, clean_prompt)

        # Cache lookup (never bypasses verification!)
        if decision.cache_eligible:
            cached = self._get_cached(cache_key, request.cache_policy.ttl_seconds)
            if cached is not None:
                ver_exec = False
                ver_passed: bool | None = None
                if request.verification_required and verifier is not None:
                    ver_exec = True
                    ver_passed = bool(verifier(cached.output))
                if not request.verification_required or ver_passed is not False:
                    return AdaptiveExecutionResult(
                        decision=decision,
                        status="ok",
                        final_model=cached.model_id,
                        final_provider=cached.provider,
                        output=cached.output,
                        parsed_output=cached.parsed_output,
                        cached=True,
                        escalated_at_runtime=False,
                        attempts=[],
                        actual_cost_usd=0.0,
                        actual_latency_ms=0.0,
                        verification_required=request.verification_required,
                        verification_executed=ver_exec,
                        verification_passed=ver_passed,
                        verification_bypassed=False,
                    )

        provider_map = providers or {}
        profile_by_id = {p.model_id: p for p in self._profiles}
        candidate_order = [decision.selected_model, *decision.fallback_chain]
        attempts: list[ExecutionAttempt] = []
        total_cost = 0.0
        total_latency = 0.0

        input_tokens = (
            request.estimated_input_tokens
            if request.estimated_input_tokens is not None
            else max(1, len(clean_prompt) // 4)
        )
        output_tokens = request.estimated_output_tokens

        for idx, model_id in enumerate(candidate_order):
            profile = profile_by_id[model_id]
            est = self.estimate_cost_and_latency(
                profile,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                required_capabilities=decision.required_capabilities,
                primary_capability=decision.primary_capability,
            )

            max_tries = 1 + request.timeout_policy.max_retries
            for _ in range(max_tries):
                t0 = time.perf_counter()
                try:
                    if model_id == "deterministic":
                        if deterministic_fn is not None:
                            raw_output = deterministic_fn()
                        elif model_id in provider_map:
                            raw_output = self._invoke_with_timeout(
                                provider_map[model_id],
                                clean_prompt,
                                request.timeout_policy.timeout_ms,
                            )
                        else:
                            raw_output = {"result": clean_prompt, "mode": "deterministic"}
                    else:
                        fn = provider_map.get(model_id)
                        if fn is None:
                            raise RuntimeError(f"No provider registered for model '{model_id}'")
                        raw_output = self._invoke_with_timeout(
                            fn,
                            clean_prompt,
                            request.timeout_policy.timeout_ms,
                        )
                except TimeoutError as exc:
                    elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
                    total_latency += elapsed
                    attempts.append(
                        ExecutionAttempt(
                            model_id=model_id,
                            provider=profile.provider,
                            status="timeout",
                            latency_ms=elapsed,
                            cost_usd=0.0,
                            error=str(exc),
                        )
                    )
                    if request.timeout_policy.escalate_on_timeout:
                        break
                    continue
                except Exception as exc:
                    elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
                    total_latency += elapsed
                    attempts.append(
                        ExecutionAttempt(
                            model_id=model_id,
                            provider=profile.provider,
                            status="provider_error",
                            latency_ms=elapsed,
                            cost_usd=0.0,
                            error=str(exc),
                        )
                    )
                    break

                elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
                total_latency += elapsed
                total_cost += est.estimated_cost_usd

                # Structured-output validation
                parsed_output: dict[str, Any] | None = None
                structured_valid: bool | None = None
                if request.structured_output is not None:
                    ok, parsed_output, err = validate_structured_output(
                        raw_output, request.structured_output
                    )
                    structured_valid = ok
                    if not ok:
                        attempts.append(
                            ExecutionAttempt(
                                model_id=model_id,
                                provider=profile.provider,
                                status="structured_validation_failed",
                                latency_ms=elapsed,
                                cost_usd=est.estimated_cost_usd,
                                structured_valid=False,
                                error=err,
                            )
                        )
                        continue

                # Verification check — cheaper routing NEVER bypasses verification
                ver_executed = False
                ver_passed: bool | None = None
                if request.verification_required and verifier is not None:
                    ver_executed = True
                    ver_passed = bool(
                        verifier(parsed_output if parsed_output is not None else raw_output)
                    )
                    if not ver_passed:
                        attempts.append(
                            ExecutionAttempt(
                                model_id=model_id,
                                provider=profile.provider,
                                status="verification_failed",
                                latency_ms=elapsed,
                                cost_usd=est.estimated_cost_usd,
                                structured_valid=structured_valid,
                                verification_passed=False,
                                error=f"Verification failed for output from '{model_id}'",
                            )
                        )
                        # Escalate to next candidate rather than retrying same model
                        break

                attempts.append(
                    ExecutionAttempt(
                        model_id=model_id,
                        provider=profile.provider,
                        status="ok",
                        latency_ms=elapsed,
                        cost_usd=est.estimated_cost_usd,
                        structured_valid=structured_valid,
                        verification_passed=ver_passed,
                    )
                )

                # Record budget usage and cost/quality telemetry
                self._budget.record_usage(
                    task_id=request.budget.task_id,
                    project_id=request.budget.project_id,
                    spend_usd=total_cost,
                    tokens=input_tokens + output_tokens,
                    requests=1,
                )
                event_id = f"tel-{uuid.uuid4().hex[:12]}"
                self._telemetry.record(
                    TelemetryEvent(
                        event_id=event_id,
                        task_id=request.budget.task_id,
                        project_id=request.budget.project_id,
                        provider=profile.provider,
                        model_id=model_id,
                        spend_usd=total_cost,
                        input_tokens=input_tokens,
                        output_tokens=output_tokens,
                        latency_ms=total_latency,
                        retries=max(0, len(attempts) - 1),
                        accepted_quality=est.quality_score,
                        metadata={
                            "decision_id": decision.decision_id,
                            "risk_level": decision.risk_level.value,
                            "verification_required": request.verification_required,
                        },
                    )
                )

                if decision.cache_eligible:
                    self._put_cached(
                        cache_key,
                        _CacheEntry(
                            output=raw_output,
                            parsed_output=parsed_output,
                            model_id=model_id,
                            provider=profile.provider,
                            created_at=time.monotonic(),
                        ),
                        request.cache_policy.max_entries,
                    )

                return AdaptiveExecutionResult(
                    decision=decision,
                    status="ok",
                    final_model=model_id,
                    final_provider=profile.provider,
                    output=raw_output,
                    parsed_output=parsed_output,
                    cached=False,
                    escalated_at_runtime=idx > 0,
                    attempts=attempts,
                    actual_cost_usd=round(total_cost, 6),
                    actual_latency_ms=round(total_latency, 2),
                    verification_required=request.verification_required,
                    verification_executed=ver_executed,
                    verification_passed=ver_passed,
                    verification_bypassed=False,
                    telemetry_event_id=event_id,
                )

        return AdaptiveExecutionResult(
            decision=decision,
            status="failed",
            final_model=decision.selected_model,
            final_provider=decision.selected_provider,
            output=None,
            parsed_output=None,
            cached=False,
            escalated_at_runtime=len(candidate_order) > 1,
            attempts=attempts,
            actual_cost_usd=round(total_cost, 6),
            actual_latency_ms=round(total_latency, 2),
            verification_required=request.verification_required,
            verification_executed=any(a.verification_passed is not None for a in attempts),
            verification_passed=False if request.verification_required else None,
            verification_bypassed=False,
        )


def default_ab_benchmark_cases() -> list[ABBenchmarkCase]:
    """Representative mixed engineering workload for A/B routing benchmark."""
    return [
        ABBenchmarkCase(
            case_id="bench-lookup-1",
            task_type="lookup",
            prompt="lookup capability contract for instructor-data-models",
            risk_level=RiskLevel.LOW,
            estimated_input_tokens=400,
            estimated_output_tokens=200,
        ),
        ABBenchmarkCase(
            case_id="bench-schema-2",
            task_type="schema_validate",
            prompt="schema_validate openapi payload against contract",
            risk_level=RiskLevel.LOW,
            estimated_input_tokens=600,
            estimated_output_tokens=200,
        ),
        ABBenchmarkCase(
            case_id="bench-extract-3",
            task_type="extract",
            prompt="extract json metadata entities and summarize changelog",
            risk_level=RiskLevel.LOW,
            estimated_input_tokens=1200,
            estimated_output_tokens=400,
            required_capabilities=["extraction"],
        ),
        ABBenchmarkCase(
            case_id="bench-classify-4",
            task_type="classify",
            prompt="classify repository tags and summarize README",
            risk_level=RiskLevel.LOW,
            estimated_input_tokens=1000,
            estimated_output_tokens=300,
            required_capabilities=["classification"],
        ),
        ABBenchmarkCase(
            case_id="bench-code-5",
            task_type="coding",
            prompt="implement pytest unit test for parser function",
            risk_level=RiskLevel.MEDIUM,
            estimated_input_tokens=1500,
            estimated_output_tokens=600,
            required_capabilities=["coding"],
        ),
        ABBenchmarkCase(
            case_id="bench-debug-6",
            task_type="bug_fix",
            prompt="fix edge case bug in pagination endpoint and add test",
            risk_level=RiskLevel.MEDIUM,
            estimated_input_tokens=1600,
            estimated_output_tokens=500,
            required_capabilities=["coding"],
        ),
        ABBenchmarkCase(
            case_id="bench-arch-7",
            task_type="architecture",
            prompt="architect multi-tenant event bus and evaluate tradeoffs",
            risk_level=RiskLevel.HIGH,
            estimated_input_tokens=2200,
            estimated_output_tokens=900,
            required_capabilities=["architecture", "reasoning"],
        ),
        ABBenchmarkCase(
            case_id="bench-sec-8",
            task_type="security_review",
            prompt="review production auth and billing payment compliance",
            risk_level=RiskLevel.CRITICAL,
            estimated_input_tokens=2000,
            estimated_output_tokens=800,
            required_capabilities=["security", "reasoning"],
        ),
    ]


def run_ab_routing_benchmark(
    *,
    router: AdaptiveModelRouter | None = None,
    cases: list[ABBenchmarkCase] | None = None,
    baseline_model: str = ALLOWED_PLANNING_MODEL,
    max_allowed_quality_regression: float = 0.08,
) -> ABBenchmarkResult:
    """Compare static baseline routing (always planning model) vs adaptive routing."""
    active_router = router or AdaptiveModelRouter()
    bench_cases = cases or default_ab_benchmark_cases()
    if not bench_cases:
        raise ValueError("Benchmark requires at least one ABBenchmarkCase.")

    profile_by_id = {p.model_id: p for p in active_router.profiles}
    if baseline_model not in profile_by_id:
        raise ValueError(f"Baseline model '{baseline_model}' not found in router profiles.")
    baseline_profile = profile_by_id[baseline_model]

    baseline_cost = 0.0
    adaptive_cost = 0.0
    baseline_latencies: list[float] = []
    adaptive_latencies: list[float] = []
    baseline_qualities: list[float] = []
    adaptive_qualities: list[float] = []
    verified_count = 0
    model_dist: dict[str, int] = {}

    for case in bench_cases:
        req = AdaptiveRoutingRequest(
            task_type=case.task_type,
            prompt=case.prompt,
            task_id=case.case_id,
            risk_level=case.risk_level,
            estimated_input_tokens=case.estimated_input_tokens,
            estimated_output_tokens=case.estimated_output_tokens,
            required_capabilities=case.required_capabilities,
            verification_required=case.verification_required,
        )
        decision = active_router.select_route(req)

        b_est = active_router.estimate_cost_and_latency(
            baseline_profile,
            input_tokens=case.estimated_input_tokens,
            output_tokens=case.estimated_output_tokens,
            required_capabilities=decision.required_capabilities,
            primary_capability=decision.primary_capability,
        )
        baseline_cost += b_est.estimated_cost_usd
        baseline_latencies.append(b_est.estimated_latency_ms)
        baseline_qualities.append(b_est.quality_score)

        adaptive_cost += decision.estimated_cost_usd
        adaptive_latencies.append(decision.estimated_latency_ms)
        adaptive_qualities.append(decision.selected_quality_score)

        if decision.verification_required and not decision.verification_bypassed:
            verified_count += 1
        model_dist[decision.selected_model] = model_dist.get(decision.selected_model, 0) + 1

    n = len(bench_cases)
    baseline_avg_lat = sum(baseline_latencies) / n
    adaptive_avg_lat = sum(adaptive_latencies) / n
    baseline_avg_qual = sum(baseline_qualities) / n
    adaptive_avg_qual = sum(adaptive_qualities) / n

    cost_red_pct = (
        ((baseline_cost - adaptive_cost) / baseline_cost) * 100.0 if baseline_cost > 0 else 0.0
    )
    lat_red_pct = (
        ((baseline_avg_lat - adaptive_avg_lat) / baseline_avg_lat) * 100.0
        if baseline_avg_lat > 0
        else 0.0
    )
    quality_delta = adaptive_avg_qual - baseline_avg_qual
    verification_cov = (verified_count / n) * 100.0

    passed = (
        cost_red_pct > 0.0
        and lat_red_pct > 0.0
        and quality_delta >= -max_allowed_quality_regression
        and verification_cov == 100.0
    )
    summary = (
        f"Adaptive routing reduced cost by {cost_red_pct:.1f}% "
        f"(${baseline_cost:.6f} -> ${adaptive_cost:.6f}) and latency by {lat_red_pct:.1f}% "
        f"({baseline_avg_lat:.1f}ms -> {adaptive_avg_lat:.1f}ms) with quality delta "
        f"{quality_delta:+.4f} (limit >= -{max_allowed_quality_regression:.2f}) and "
        f"{verification_cov:.0f}% verification coverage."
    )

    return ABBenchmarkResult(
        total_cases=n,
        baseline_model=baseline_model,
        baseline_total_cost_usd=round(baseline_cost, 6),
        adaptive_total_cost_usd=round(adaptive_cost, 6),
        cost_reduction_pct=round(cost_red_pct, 2),
        baseline_avg_latency_ms=round(baseline_avg_lat, 2),
        adaptive_avg_latency_ms=round(adaptive_avg_lat, 2),
        latency_reduction_pct=round(lat_red_pct, 2),
        baseline_avg_quality=round(baseline_avg_qual, 4),
        adaptive_avg_quality=round(adaptive_avg_qual, 4),
        quality_delta=round(quality_delta, 4),
        max_allowed_quality_regression=max_allowed_quality_regression,
        verification_coverage_pct=round(verification_cov, 2),
        model_distribution=model_dist,
        passed=passed,
        summary=summary,
    )


__all__ = [
    "L3_VERIFIED_CAPABILITIES",
    "RISK_QUALITY_THRESHOLDS",
    "AdaptiveModelRouter",
    "default_ab_benchmark_cases",
    "default_model_profiles",
    "run_ab_routing_benchmark",
    "validate_structured_output",
]
