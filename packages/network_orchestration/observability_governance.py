"""Network observability and cost governance for Project 10 (PR 10.7).

Tracks per-investigation cost, model usage, latency, failure rate, queue depth,
and system quality, and enforces budgets and stop conditions across the
Discovery Network.
"""

from __future__ import annotations

import math
import uuid
from collections import defaultdict
from datetime import UTC, datetime
from enum import StrEnum

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from packages.discovery_core.observability import get_trace_id
from packages.discovery_core.security_ops import TelemetryCollector


class StopReason(StrEnum):
    """Reason why an investigation was halted by governance controls."""

    BUDGET_EXCEEDED = "budget_exceeded"
    TOKEN_LIMIT_EXCEEDED = "token_limit_exceeded"
    FAILURE_RATE_EXCEEDED = "failure_rate_exceeded"
    LATENCY_SLO_BREACHED = "latency_slo_breached"
    MAX_STEPS_EXCEEDED = "max_steps_exceeded"
    MANUAL_STOP = "manual_stop"


class GovernanceStatus(StrEnum):
    """Lifecycle governance state for an investigation."""

    ACTIVE = "active"
    WARNING = "warning"
    STOPPED = "stopped"


class InvestigationGovernanceError(RuntimeError):
    """Base error for network observability and cost governance."""


class BudgetExceededError(InvestigationGovernanceError):
    """Raised when an investigation exceeds its configured cost budget."""

    def __init__(
        self,
        investigation_id: str,
        measured_cost_usd: float,
        budget_limit_usd: float,
    ) -> None:
        self.investigation_id = investigation_id
        self.measured_cost_usd = measured_cost_usd
        self.budget_limit_usd = budget_limit_usd
        super().__init__(
            f"Investigation '{investigation_id}' exceeded budget: "
            f"${measured_cost_usd:.6f} > ${budget_limit_usd:.6f}"
        )


class StopConditionTriggeredError(InvestigationGovernanceError):
    """Raised when an investigation triggers or is already halted by a stop condition."""

    def __init__(self, investigation_id: str, reason: StopReason, details: str) -> None:
        self.investigation_id = investigation_id
        self.reason = reason
        self.details = details
        super().__init__(
            f"Investigation '{investigation_id}' stopped ({reason.value}): {details}"
        )


# Default per-1K-token USD pricing (prompt, completion).
# Local Ollama models have zero external API cost.
DEFAULT_MODEL_PRICING_PER_1K: dict[str, tuple[float, float]] = {
    "gemini-neon-low": (0.0005, 0.0015),
    "gemini-hydrogen-low": (0.0002, 0.0006),
    "ollama/llama3": (0.0, 0.0),
    "ollama/qwen2.5": (0.0, 0.0),
    "local": (0.0, 0.0),
}
_FALLBACK_PRICING_PER_1K: tuple[float, float] = (0.001, 0.002)


class ModelUsageEvent(BaseModel):
    """Single model invocation telemetry event."""

    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    investigation_id: str
    system_id: str
    model_name: str
    prompt_tokens: int = Field(ge=0)
    completion_tokens: int = Field(ge=0)
    total_tokens: int = Field(ge=0)
    cost_usd: float = Field(ge=0.0)
    latency_ms: float = Field(ge=0.0)
    success: bool = True
    error_message: str | None = None
    trace_id: str = Field(default_factory=get_trace_id)
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class QueueDepthSample(BaseModel):
    """Point-in-time queue depth measurement for a system."""

    system_id: str
    depth: int = Field(ge=0)
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SystemQualitySample(BaseModel):
    """Quality score observation for a system (optionally scoped to an investigation)."""

    system_id: str
    investigation_id: str | None = None
    quality_score: float = Field(ge=0.0, le=1.0)
    metric_name: str = "overall"
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class InvestigationBudget(BaseModel):
    """Budget and stop-condition policy for an investigation."""

    investigation_id: str
    max_cost_usd: float = Field(gt=0.0)
    max_tokens: int | None = Field(default=None, gt=0)
    max_failure_rate: float | None = Field(default=None, gt=0.0, le=1.0)
    min_samples_for_failure_rate: int = Field(default=3, ge=1)
    max_p95_latency_ms: float | None = Field(default=None, gt=0.0)
    max_steps: int | None = Field(default=None, gt=0)
    warning_threshold_ratio: float = Field(default=0.8, gt=0.0, le=1.0)
    enforce_hard_stop: bool = True


class StopConditionEvent(BaseModel):
    """Record of a stop condition being triggered."""

    investigation_id: str
    reason: StopReason
    details: str
    measured_cost_usd: float = Field(ge=0.0)
    triggered_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ModelUsageBreakdown(BaseModel):
    """Aggregated usage and cost metrics for a single model."""

    model_name: str
    calls: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cost_usd: float
    avg_latency_ms: float
    failure_rate: float


class SystemMetricsSummary(BaseModel):
    """Aggregated observability metrics for a single system."""

    system_id: str
    calls: int
    failures: int
    failure_rate: float
    avg_latency_ms: float
    p95_latency_ms: float
    cost_usd: float
    current_queue_depth: int
    max_queue_depth: int
    avg_quality_score: float | None = None


class InvestigationCostReport(BaseModel):
    """Per-investigation observability and measured cost report."""

    investigation_id: str
    status: GovernanceStatus
    total_cost_usd: float
    budget_limit_usd: float | None = None
    budget_utilization_ratio: float | None = None
    remaining_budget_usd: float | None = None
    total_tokens: int
    total_calls: int
    failed_calls: int
    failure_rate: float
    avg_latency_ms: float
    p95_latency_ms: float
    by_model: dict[str, ModelUsageBreakdown]
    by_system: dict[str, SystemMetricsSummary]
    stop_events: list[StopConditionEvent]
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class NetworkObservabilitySnapshot(BaseModel):
    """Network-wide observability and cost telemetry summary."""

    total_investigations: int
    active_investigations: int
    stopped_investigations: int
    total_cost_usd: float
    total_tokens: int
    total_calls: int
    overall_failure_rate: float
    avg_latency_ms: float
    queue_depths: dict[str, int]
    system_quality: dict[str, float]
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


def _percentile(values: list[float], pct: float) -> float:
    """Compute nearest-rank percentile for a non-empty list of floats."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil((pct / 100.0) * len(ordered)))
    return round(ordered[min(rank - 1, len(ordered) - 1)], 2)


class NetworkObservabilityService:
    """Tracks network observability metrics and enforces cost/stop governance."""

    def __init__(
        self,
        *,
        model_pricing_per_1k: dict[str, tuple[float, float]] | None = None,
        telemetry_collector: TelemetryCollector | None = None,
    ) -> None:
        self._pricing: dict[str, tuple[float, float]] = dict(DEFAULT_MODEL_PRICING_PER_1K)
        if model_pricing_per_1k:
            self._pricing.update(model_pricing_per_1k)
        self._telemetry = telemetry_collector or TelemetryCollector()

        self._budgets: dict[str, InvestigationBudget] = {}
        self._usage_events: dict[str, list[ModelUsageEvent]] = defaultdict(list)
        self._queue_samples: dict[str, list[QueueDepthSample]] = defaultdict(list)
        self._quality_samples: dict[str, list[SystemQualitySample]] = defaultdict(list)
        self._stop_events: dict[str, list[StopConditionEvent]] = defaultdict(list)
        self._statuses: dict[str, GovernanceStatus] = {}

    def estimate_cost_usd(
        self,
        model_name: str,
        prompt_tokens: int,
        completion_tokens: int,
    ) -> float:
        """Estimate USD cost for a model call based on token counts."""
        if model_name.startswith("ollama/"):
            return 0.0
        prompt_rate, completion_rate = self._pricing.get(model_name, _FALLBACK_PRICING_PER_1K)
        cost = (prompt_tokens / 1000.0) * prompt_rate + (
            completion_tokens / 1000.0
        ) * completion_rate
        return round(cost, 6)

    def set_budget(self, budget: InvestigationBudget) -> InvestigationBudget:
        """Register or update the budget and stop-condition policy for an investigation."""
        self._budgets[budget.investigation_id] = budget
        self._statuses.setdefault(budget.investigation_id, GovernanceStatus.ACTIVE)
        return budget

    def get_budget(self, investigation_id: str) -> InvestigationBudget | None:
        """Return the configured budget for an investigation, if any."""
        return self._budgets.get(investigation_id)

    def can_continue(
        self,
        investigation_id: str,
        *,
        estimated_cost_usd: float = 0.0,
        estimated_tokens: int = 0,
    ) -> tuple[bool, str | None]:
        """Pre-flight check whether an investigation may execute another step."""
        if self._statuses.get(investigation_id) == GovernanceStatus.STOPPED:
            stop_list = self._stop_events[investigation_id]
            last = stop_list[-1] if stop_list else None
            reason = last.reason.value if last else StopReason.MANUAL_STOP.value
            return False, f"Investigation is stopped ({reason})"

        budget = self._budgets.get(investigation_id)
        if budget is None:
            return True, None

        events = self._usage_events[investigation_id]
        current_cost = sum(e.cost_usd for e in events)
        current_tokens = sum(e.total_tokens for e in events)

        if current_cost + estimated_cost_usd > budget.max_cost_usd:
            return (
                False,
                f"Projected cost ${current_cost + estimated_cost_usd:.6f} exceeds "
                f"budget ${budget.max_cost_usd:.6f}",
            )
        if budget.max_tokens is not None and current_tokens + estimated_tokens > budget.max_tokens:
            return (
                False,
                f"Projected tokens {current_tokens + estimated_tokens} exceed "
                f"limit {budget.max_tokens}",
            )
        if budget.max_steps is not None and len(events) >= budget.max_steps:
            return False, f"Step count {len(events)} reached max_steps {budget.max_steps}"
        return True, None

    def record_model_usage(
        self,
        *,
        investigation_id: str,
        system_id: str,
        model_name: str,
        prompt_tokens: int,
        completion_tokens: int,
        latency_ms: float,
        success: bool = True,
        cost_usd: float | None = None,
        error_message: str | None = None,
        trace_id: str | None = None,
    ) -> ModelUsageEvent:
        """Record a model usage event and enforce budgets / stop conditions."""
        budget = self._budgets.get(investigation_id)
        if (
            self._statuses.get(investigation_id) == GovernanceStatus.STOPPED
            and (budget is None or budget.enforce_hard_stop)
        ):
            last = self._stop_events[investigation_id][-1]
            raise StopConditionTriggeredError(investigation_id, last.reason, last.details)

        total_tokens = prompt_tokens + completion_tokens
        measured_cost = (
            round(cost_usd, 6)
            if cost_usd is not None
            else self.estimate_cost_usd(model_name, prompt_tokens, completion_tokens)
        )
        event = ModelUsageEvent(
            investigation_id=investigation_id,
            system_id=system_id,
            model_name=model_name,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            cost_usd=measured_cost,
            latency_ms=latency_ms,
            success=success,
            error_message=error_message,
            trace_id=trace_id or get_trace_id(),
        )
        self._usage_events[investigation_id].append(event)
        self._statuses.setdefault(investigation_id, GovernanceStatus.ACTIVE)

        # Mirror into shared Discovery Core TelemetryCollector for unified ops metrics.
        self._telemetry.record_request(
            tenant_id=investigation_id,
            endpoint=f"system:{system_id}/model:{model_name}",
            status_code=200 if success else 500,
            latency_ms=latency_ms,
        )

        if budget is not None:
            self._evaluate_governance(investigation_id, budget)

        return event

    def _evaluate_governance(self, investigation_id: str, budget: InvestigationBudget) -> None:
        """Evaluate budget and stop conditions after recording usage."""
        events = self._usage_events[investigation_id]
        total_cost = round(sum(e.cost_usd for e in events), 6)
        total_tokens = sum(e.total_tokens for e in events)
        total_calls = len(events)
        failed_calls = sum(1 for e in events if not e.success)
        failure_rate = failed_calls / total_calls if total_calls else 0.0
        p95_latency = _percentile([e.latency_ms for e in events], 95.0)

        if total_cost > budget.max_cost_usd:
            self._record_stop(
                investigation_id,
                StopReason.BUDGET_EXCEEDED,
                f"Measured cost ${total_cost:.6f} exceeded budget ${budget.max_cost_usd:.6f}",
                total_cost,
            )
            if budget.enforce_hard_stop:
                raise BudgetExceededError(investigation_id, total_cost, budget.max_cost_usd)
            return

        if budget.max_tokens is not None and total_tokens > budget.max_tokens:
            details = f"Total tokens {total_tokens} exceeded max_tokens {budget.max_tokens}"
            self._record_stop(
                investigation_id, StopReason.TOKEN_LIMIT_EXCEEDED, details, total_cost
            )
            if budget.enforce_hard_stop:
                raise StopConditionTriggeredError(
                    investigation_id, StopReason.TOKEN_LIMIT_EXCEEDED, details
                )
            return

        if budget.max_steps is not None and total_calls > budget.max_steps:
            details = f"Total steps {total_calls} exceeded max_steps {budget.max_steps}"
            self._record_stop(investigation_id, StopReason.MAX_STEPS_EXCEEDED, details, total_cost)
            if budget.enforce_hard_stop:
                raise StopConditionTriggeredError(
                    investigation_id, StopReason.MAX_STEPS_EXCEEDED, details
                )
            return

        if (
            budget.max_failure_rate is not None
            and total_calls >= budget.min_samples_for_failure_rate
            and failure_rate > budget.max_failure_rate
        ):
            details = (
                f"Failure rate {failure_rate:.2%} exceeded threshold "
                f"{budget.max_failure_rate:.2%} over {total_calls} calls"
            )
            self._record_stop(
                investigation_id, StopReason.FAILURE_RATE_EXCEEDED, details, total_cost
            )
            if budget.enforce_hard_stop:
                raise StopConditionTriggeredError(
                    investigation_id, StopReason.FAILURE_RATE_EXCEEDED, details
                )
            return

        if budget.max_p95_latency_ms is not None and p95_latency > budget.max_p95_latency_ms:
            details = (
                f"P95 latency {p95_latency:.2f}ms exceeded SLO {budget.max_p95_latency_ms:.2f}ms"
            )
            self._record_stop(
                investigation_id, StopReason.LATENCY_SLO_BREACHED, details, total_cost
            )
            if budget.enforce_hard_stop:
                raise StopConditionTriggeredError(
                    investigation_id, StopReason.LATENCY_SLO_BREACHED, details
                )
            return

        utilization = total_cost / budget.max_cost_usd
        if utilization >= budget.warning_threshold_ratio:
            self._statuses[investigation_id] = GovernanceStatus.WARNING

    def _record_stop(
        self,
        investigation_id: str,
        reason: StopReason,
        details: str,
        measured_cost_usd: float,
    ) -> StopConditionEvent:
        event = StopConditionEvent(
            investigation_id=investigation_id,
            reason=reason,
            details=details,
            measured_cost_usd=measured_cost_usd,
        )
        self._stop_events[investigation_id].append(event)
        self._statuses[investigation_id] = GovernanceStatus.STOPPED
        return event

    def trigger_manual_stop(
        self,
        investigation_id: str,
        details: str = "Manually stopped by operator",
    ) -> StopConditionEvent:
        """Manually halt an investigation."""
        measured_cost = round(sum(e.cost_usd for e in self._usage_events[investigation_id]), 6)
        return self._record_stop(investigation_id, StopReason.MANUAL_STOP, details, measured_cost)

    def record_queue_depth(self, system_id: str, depth: int) -> QueueDepthSample:
        """Record a queue depth measurement for a system."""
        sample = QueueDepthSample(system_id=system_id, depth=depth)
        self._queue_samples[system_id].append(sample)
        return sample

    def record_system_quality(
        self,
        system_id: str,
        quality_score: float,
        *,
        investigation_id: str | None = None,
        metric_name: str = "overall",
    ) -> SystemQualitySample:
        """Record a system quality score observation."""
        sample = SystemQualitySample(
            system_id=system_id,
            investigation_id=investigation_id,
            quality_score=quality_score,
            metric_name=metric_name,
        )
        self._quality_samples[system_id].append(sample)
        return sample

    def get_investigation_report(self, investigation_id: str) -> InvestigationCostReport:
        """Build a full observability and measured cost report for an investigation."""
        events = self._usage_events.get(investigation_id, [])
        budget = self._budgets.get(investigation_id)
        status = self._statuses.get(investigation_id, GovernanceStatus.ACTIVE)

        total_cost = round(sum(e.cost_usd for e in events), 6)
        total_tokens = sum(e.total_tokens for e in events)
        total_calls = len(events)
        failed_calls = sum(1 for e in events if not e.success)
        failure_rate = round(failed_calls / total_calls, 4) if total_calls else 0.0
        latencies = [e.latency_ms for e in events]
        avg_latency = round(sum(latencies) / len(latencies), 2) if latencies else 0.0
        p95_latency = _percentile(latencies, 95.0)

        budget_limit = budget.max_cost_usd if budget else None
        utilization = round(total_cost / budget_limit, 4) if budget_limit else None
        remaining = (
            round(max(0.0, budget_limit - total_cost), 6) if budget_limit is not None else None
        )

        by_model_events: dict[str, list[ModelUsageEvent]] = defaultdict(list)
        by_system_events: dict[str, list[ModelUsageEvent]] = defaultdict(list)
        for ev in events:
            by_model_events[ev.model_name].append(ev)
            by_system_events[ev.system_id].append(ev)

        by_model: dict[str, ModelUsageBreakdown] = {}
        for model_name, m_events in by_model_events.items():
            m_calls = len(m_events)
            m_failures = sum(1 for e in m_events if not e.success)
            by_model[model_name] = ModelUsageBreakdown(
                model_name=model_name,
                calls=m_calls,
                prompt_tokens=sum(e.prompt_tokens for e in m_events),
                completion_tokens=sum(e.completion_tokens for e in m_events),
                total_tokens=sum(e.total_tokens for e in m_events),
                cost_usd=round(sum(e.cost_usd for e in m_events), 6),
                avg_latency_ms=round(sum(e.latency_ms for e in m_events) / m_calls, 2),
                failure_rate=round(m_failures / m_calls, 4),
            )

        by_system: dict[str, SystemMetricsSummary] = {}
        for system_id, s_events in by_system_events.items():
            s_calls = len(s_events)
            s_failures = sum(1 for e in s_events if not e.success)
            s_latencies = [e.latency_ms for e in s_events]
            q_samples = self._queue_samples.get(system_id, [])
            qual_samples = [
                q.quality_score
                for q in self._quality_samples.get(system_id, [])
                if q.investigation_id in (None, investigation_id)
            ]
            by_system[system_id] = SystemMetricsSummary(
                system_id=system_id,
                calls=s_calls,
                failures=s_failures,
                failure_rate=round(s_failures / s_calls, 4),
                avg_latency_ms=round(sum(s_latencies) / s_calls, 2),
                p95_latency_ms=_percentile(s_latencies, 95.0),
                cost_usd=round(sum(e.cost_usd for e in s_events), 6),
                current_queue_depth=q_samples[-1].depth if q_samples else 0,
                max_queue_depth=max((q.depth for q in q_samples), default=0),
                avg_quality_score=(
                    round(sum(qual_samples) / len(qual_samples), 4) if qual_samples else None
                ),
            )

        return InvestigationCostReport(
            investigation_id=investigation_id,
            status=status,
            total_cost_usd=total_cost,
            budget_limit_usd=budget_limit,
            budget_utilization_ratio=utilization,
            remaining_budget_usd=remaining,
            total_tokens=total_tokens,
            total_calls=total_calls,
            failed_calls=failed_calls,
            failure_rate=failure_rate,
            avg_latency_ms=avg_latency,
            p95_latency_ms=p95_latency,
            by_model=by_model,
            by_system=by_system,
            stop_events=list(self._stop_events.get(investigation_id, [])),
        )

    def get_network_snapshot(self) -> NetworkObservabilitySnapshot:
        """Return an aggregate observability snapshot across all investigations and systems."""
        inv_ids = (
            set(self._budgets.keys())
            | set(self._usage_events.keys())
            | set(self._statuses.keys())
        )
        all_events = [ev for events in self._usage_events.values() for ev in events]
        total_calls = len(all_events)
        failed_calls = sum(1 for e in all_events if not e.success)
        total_cost = round(sum(e.cost_usd for e in all_events), 6)
        total_tokens = sum(e.total_tokens for e in all_events)
        avg_latency = (
            round(sum(e.latency_ms for e in all_events) / total_calls, 2) if total_calls else 0.0
        )

        stopped_count = sum(
            1 for inv_id in inv_ids if self._statuses.get(inv_id) == GovernanceStatus.STOPPED
        )
        active_count = len(inv_ids) - stopped_count

        queue_depths = {
            sys_id: samples[-1].depth
            for sys_id, samples in self._queue_samples.items()
            if samples
        }
        system_quality = {
            sys_id: round(sum(s.quality_score for s in samples) / len(samples), 4)
            for sys_id, samples in self._quality_samples.items()
            if samples
        }

        return NetworkObservabilitySnapshot(
            total_investigations=len(inv_ids),
            active_investigations=active_count,
            stopped_investigations=stopped_count,
            total_cost_usd=total_cost,
            total_tokens=total_tokens,
            total_calls=total_calls,
            overall_failure_rate=round(failed_calls / total_calls, 4) if total_calls else 0.0,
            avg_latency_ms=avg_latency,
            queue_depths=queue_depths,
            system_quality=system_quality,
        )


class UsageRecordRequest(BaseModel):
    """API payload for recording a model usage event."""

    investigation_id: str
    system_id: str
    model_name: str
    prompt_tokens: int = Field(ge=0)
    completion_tokens: int = Field(ge=0)
    latency_ms: float = Field(ge=0.0)
    success: bool = True
    cost_usd: float | None = Field(default=None, ge=0.0)
    error_message: str | None = None


class QueueDepthRequest(BaseModel):
    """API payload for recording a system queue depth sample."""

    system_id: str
    depth: int = Field(ge=0)


class QualitySampleRequest(BaseModel):
    """API payload for recording a system quality score."""

    system_id: str
    quality_score: float = Field(ge=0.0, le=1.0)
    investigation_id: str | None = None
    metric_name: str = "overall"


class ManualStopRequest(BaseModel):
    """API payload for manually stopping an investigation."""

    details: str = "Manually stopped by operator"


def create_observability_router(service: NetworkObservabilityService) -> APIRouter:
    """Create FastAPI router exposing network observability and cost governance endpoints."""
    router = APIRouter(
        prefix="/api/v1/network/observability",
        tags=["network-observability"],
    )

    @router.put("/budgets/{investigation_id}", response_model=InvestigationBudget)
    def put_budget(investigation_id: str, budget: InvestigationBudget) -> InvestigationBudget:
        if budget.investigation_id != investigation_id:
            raise HTTPException(
                status_code=400,
                detail="Path investigation_id must match payload investigation_id",
            )
        return service.set_budget(budget)

    @router.post("/usage", response_model=ModelUsageEvent)
    def post_usage(payload: UsageRecordRequest) -> ModelUsageEvent:
        try:
            return service.record_model_usage(
                investigation_id=payload.investigation_id,
                system_id=payload.system_id,
                model_name=payload.model_name,
                prompt_tokens=payload.prompt_tokens,
                completion_tokens=payload.completion_tokens,
                latency_ms=payload.latency_ms,
                success=payload.success,
                cost_usd=payload.cost_usd,
                error_message=payload.error_message,
            )
        except BudgetExceededError as exc:
            raise HTTPException(status_code=402, detail=str(exc)) from exc
        except StopConditionTriggeredError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/queue-depth", response_model=QueueDepthSample)
    def post_queue_depth(payload: QueueDepthRequest) -> QueueDepthSample:
        return service.record_queue_depth(payload.system_id, payload.depth)

    @router.post("/quality", response_model=SystemQualitySample)
    def post_quality(payload: QualitySampleRequest) -> SystemQualitySample:
        return service.record_system_quality(
            payload.system_id,
            payload.quality_score,
            investigation_id=payload.investigation_id,
            metric_name=payload.metric_name,
        )

    @router.post("/investigations/{investigation_id}/stop", response_model=StopConditionEvent)
    def post_manual_stop(
        investigation_id: str,
        payload: ManualStopRequest,
    ) -> StopConditionEvent:
        return service.trigger_manual_stop(investigation_id, details=payload.details)

    @router.get(
        "/investigations/{investigation_id}/report",
        response_model=InvestigationCostReport,
    )
    def get_report(investigation_id: str) -> InvestigationCostReport:
        return service.get_investigation_report(investigation_id)

    @router.get("/snapshot", response_model=NetworkObservabilitySnapshot)
    def get_snapshot() -> NetworkObservabilitySnapshot:
        return service.get_network_snapshot()

    return router
