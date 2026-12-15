"""P7-06: End-to-end cost and performance telemetry service.

Composes existing ENVIOR modules without rebuilding them:
- ``workers.intelligence.cost_quality_telemetry`` (model telemetry store & percentiles)
- ``workers.intelligence.budget_enforcement`` (per-task, per-project, global budget tracking)
- ``packages.foundry_ui.agent_observatory`` (secret & sensitive payload redaction)

Adds:
- Multi-category cost ingestion (model, api, compute, sandbox, storage, human_review)
- Strict sensitive prompt & secret redaction before storage or export
- Per-project, per-task, and global budget policies with defined overrun behaviors
  (warn, throttle, require_approval, safe_stop)
- Estimate-vs-actual variance tracking
- Cost attribution by project, workflow, task, category, and provider
- Cost per verified outcome & cost/quality dashboard aggregation
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from packages.common_models.cost_performance_telemetry import (
    AttributionReport,
    BudgetEvaluation,
    BudgetOverrunAction,
    BudgetPolicy,
    CategoryBreakdown,
    CostCategory,
    CostPerformanceEvent,
    CostQualityDashboard,
    EstimateComparison,
    LatencyRetryMetrics,
    OutcomeStatus,
)
from packages.foundry_ui.agent_observatory import (
    REDACTED_PLACEHOLDER,
    redact_sensitive_payload,
    redact_sensitive_text,
)
from workers.intelligence.budget_enforcement import (
    BudgetEnforcer,
    BudgetLimit,
    BudgetScope,
)
from workers.intelligence.cost_quality_telemetry import (
    CostQualityTelemetryStore,
    TelemetryEvent,
    _percentile,
)

_SENSITIVE_PROMPT_KEYS: frozenset[str] = frozenset(
    {
        "prompt",
        "prompts",
        "system_prompt",
        "user_prompt",
        "raw_prompt",
        "prompt_text",
        "messages",
        "chat_history",
        "completion",
        "raw_response",
        "context_window",
        "input_text",
        "output_text",
    }
)

_INLINE_PROMPT_PATTERN = re.compile(
    r"(?i)\b(system\s*prompt|user\s*prompt|raw\s*prompt|assistant\s*prompt|prompt\s*content)\s*([:=])\s*(.+)"
)


def sanitize_telemetry_text(value: str | None) -> tuple[str | None, bool]:
    """Redact secrets and inline sensitive prompt content from a string."""
    if value is None or value == "":
        return value, False

    redacted, changed = redact_sensitive_text(value)
    new_val, count = _INLINE_PROMPT_PATTERN.subn(
        rf"\1\2 {REDACTED_PLACEHOLDER}", redacted
    )
    if count > 0:
        redacted = new_val
        changed = True
    return redacted, changed


def sanitize_telemetry_metadata(payload: Any) -> tuple[Any, bool]:
    """Recursively redact secrets and sensitive prompt fields from metadata."""
    if isinstance(payload, str):
        sanitized, changed = sanitize_telemetry_text(payload)
        return sanitized, changed
    if isinstance(payload, dict):
        out: dict[str, Any] = {}
        changed = False
        for k, v in payload.items():
            key_str = str(k)
            norm = key_str.strip().lower().replace("-", "_")
            if norm in _SENSITIVE_PROMPT_KEYS and v not in (None, "", REDACTED_PLACEHOLDER):
                out[key_str] = REDACTED_PLACEHOLDER
                changed = True
            else:
                # First apply secret key/value redaction, then prompt sanitization
                sub_val, sub_changed = redact_sensitive_payload({key_str: v})
                val_after_secret = sub_val[key_str]
                if val_after_secret == REDACTED_PLACEHOLDER and v != REDACTED_PLACEHOLDER:
                    out[key_str] = REDACTED_PLACEHOLDER
                    changed = True
                else:
                    final_v, prompt_changed = sanitize_telemetry_metadata(val_after_secret)
                    out[key_str] = final_v
                    changed = changed or sub_changed or prompt_changed
        return out, changed
    if isinstance(payload, list):
        out_list: list[Any] = []
        changed = False
        for item in payload:
            sanitized_item, sub_changed = sanitize_telemetry_metadata(item)
            out_list.append(sanitized_item)
            changed = changed or sub_changed
        return out_list, changed
    return payload, False


class CostPerformanceTelemetryService:
    """End-to-end cost, latency, retry, budget, and outcome telemetry service."""

    def __init__(self) -> None:
        self._events: list[CostPerformanceEvent] = []
        self._event_index: dict[str, int] = {}
        self._model_store = CostQualityTelemetryStore()
        self._budget_enforcer = BudgetEnforcer()
        self._policies: dict[tuple[str, str | None], BudgetPolicy] = {}

    # ------------------------------------------------------------------
    # Budget policies & overrun behavior
    # ------------------------------------------------------------------

    def set_budget_policy(self, policy: BudgetPolicy) -> BudgetPolicy:
        """Configure a per-project, per-task, or global budget policy."""
        scope_enum = BudgetScope(policy.scope)
        scope_id = None if scope_enum == BudgetScope.GLOBAL else policy.scope_id
        if scope_enum != BudgetScope.GLOBAL and not scope_id:
            raise ValueError(f"scope_id is required for {policy.scope} budget policy.")

        self._budget_enforcer.set_limit(
            scope=scope_enum,
            limit=BudgetLimit(
                max_spend_usd=policy.max_spend_usd,
                max_tokens=policy.max_tokens,
                max_requests=policy.max_requests,
            ),
            scope_id=scope_id,
        )
        self._policies[(policy.scope, scope_id)] = policy
        return policy

    def get_budget_policy(
        self, scope: str, scope_id: str | None = None
    ) -> BudgetPolicy | None:
        key_id = None if scope == "global" else scope_id
        return self._policies.get((scope, key_id))

    def _evaluate_policy_decision(
        self,
        *,
        task_id: str,
        project_id: str,
        estimated_spend_usd: float = 0.0,
        estimated_tokens: int = 0,
        estimated_requests: int = 0,
    ) -> BudgetEvaluation:
        decision = self._budget_enforcer.check_budget(
            task_id=task_id,
            project_id=project_id,
            estimated_spend_usd=estimated_spend_usd,
            estimated_tokens=estimated_tokens,
            estimated_requests=estimated_requests,
        )

        # Determine active policy for violated scope (or highest utilization warning)
        if not decision.allowed and decision.violated_scope is not None:
            violated_scope = decision.violated_scope.value
            scope_id = (
                task_id
                if violated_scope == "task"
                else project_id
                if violated_scope == "project"
                else None
            )
            policy = self._policies.get((violated_scope, scope_id))
            action = policy.overrun_action if policy else BudgetOverrunAction.SAFE_STOP
            usage = self._budget_enforcer.get_usage(decision.violated_scope, scope_id)
            max_spend = policy.max_spend_usd if policy else None
            projected_spend = usage.spend_usd + estimated_spend_usd
            utilization = (
                round(projected_spend / max_spend, 4)
                if max_spend is not None and max_spend > 0
                else None
            )

            return BudgetEvaluation(
                allowed=action in (BudgetOverrunAction.WARN, BudgetOverrunAction.THROTTLE),
                safe_stop=action == BudgetOverrunAction.SAFE_STOP,
                throttled=action == BudgetOverrunAction.THROTTLE,
                requires_approval=action == BudgetOverrunAction.REQUIRE_APPROVAL,
                warning=True,
                action_triggered=action,
                violated_scope=violated_scope,
                reason=f"{decision.reason} -> triggered {action.value}",
                current_spend_usd=round(usage.spend_usd, 6),
                max_spend_usd=max_spend,
                utilization_ratio=utilization,
            )

        # Within hard limits: check warning thresholds across task -> project -> global
        checks = (
            ("task", task_id, BudgetScope.TASK),
            ("project", project_id, BudgetScope.PROJECT),
            ("global", None, BudgetScope.GLOBAL),
        )
        highest_ratio: float | None = None
        highest_spend = 0.0
        highest_max: float | None = None
        warning_scope: str | None = None

        for scope_name, scope_id, scope_enum in checks:
            policy = self._policies.get((scope_name, scope_id))
            if policy is None or policy.max_spend_usd is None or policy.max_spend_usd <= 0:
                continue
            usage = self._budget_enforcer.get_usage(scope_enum, scope_id)
            ratio = (usage.spend_usd + estimated_spend_usd) / policy.max_spend_usd
            if highest_ratio is None or ratio > highest_ratio:
                highest_ratio = ratio
                highest_spend = usage.spend_usd
                highest_max = policy.max_spend_usd
            if ratio >= policy.warning_threshold_ratio and warning_scope is None:
                warning_scope = scope_name

        if warning_scope is not None:
            return BudgetEvaluation(
                allowed=True,
                safe_stop=False,
                warning=True,
                action_triggered=BudgetOverrunAction.WARN,
                violated_scope=warning_scope,
                reason=f"{warning_scope} budget warning threshold reached",
                current_spend_usd=round(highest_spend, 6),
                max_spend_usd=highest_max,
                utilization_ratio=round(highest_ratio, 4) if highest_ratio is not None else None,
            )

        return BudgetEvaluation(
            allowed=True,
            safe_stop=False,
            reason="within budget",
            current_spend_usd=round(highest_spend, 6),
            max_spend_usd=highest_max,
            utilization_ratio=round(highest_ratio, 4) if highest_ratio is not None else None,
        )

    def check_budget(
        self,
        *,
        task_id: str,
        project_id: str,
        estimated_spend_usd: float = 0.0,
        estimated_tokens: int = 0,
        estimated_requests: int = 1,
    ) -> BudgetEvaluation:
        """Pre-flight budget check before executing a task or operation."""
        return self._evaluate_policy_decision(
            task_id=task_id,
            project_id=project_id,
            estimated_spend_usd=estimated_spend_usd,
            estimated_tokens=estimated_tokens,
            estimated_requests=estimated_requests,
        )

    # ------------------------------------------------------------------
    # Event ingestion (with strict secret & prompt redaction)
    # ------------------------------------------------------------------

    def record_event(
        self, event: CostPerformanceEvent
    ) -> tuple[CostPerformanceEvent, BudgetEvaluation]:
        """Sanitize, store, and attribute a cost/performance event, evaluating budgets."""
        if event.event_id in self._event_index:
            raise ValueError(f"Duplicate event_id: {event.event_id}")

        clean_reason, reason_redacted = sanitize_telemetry_text(event.rework_reason)
        clean_meta, meta_redacted = sanitize_telemetry_metadata(event.metadata)
        clean_provider, prov_redacted = sanitize_telemetry_text(event.provider)
        clean_model, model_redacted = sanitize_telemetry_text(event.model_id)
        was_redacted = bool(
            event.redacted
            or reason_redacted
            or meta_redacted
            or prov_redacted
            or model_redacted
        )

        sanitized = event.model_copy(
            update={
                "provider": clean_provider or event.provider,
                "model_id": clean_model,
                "rework_reason": clean_reason,
                "metadata": clean_meta if isinstance(clean_meta, dict) else {},
                "redacted": was_redacted,
            }
        )

        self._event_index[sanitized.event_id] = len(self._events)
        self._events.append(sanitized)

        # Bridge model events into existing CostQualityTelemetryStore
        if sanitized.category == CostCategory.MODEL:
            self._model_store.record(
                TelemetryEvent(
                    event_id=sanitized.event_id,
                    task_id=sanitized.task_id,
                    project_id=sanitized.project_id,
                    provider=sanitized.provider,
                    model_id=sanitized.model_id or "unknown-model",
                    spend_usd=sanitized.actual_cost_usd,
                    input_tokens=sanitized.input_tokens,
                    output_tokens=sanitized.output_tokens,
                    latency_ms=sanitized.latency_ms,
                    retries=sanitized.retries,
                    accepted_quality=sanitized.accepted_quality,
                    rework_required=sanitized.rework_required,
                    rework_reason=sanitized.rework_reason,
                    timestamp=sanitized.timestamp,
                    metadata=dict(sanitized.metadata),
                )
            )

        # Record usage against per-task, per-project, and global budgets
        self._budget_enforcer.record_usage(
            task_id=sanitized.task_id,
            project_id=sanitized.project_id,
            spend_usd=sanitized.actual_cost_usd,
            tokens=sanitized.total_tokens,
            requests=1,
        )
        evaluation = self._evaluate_policy_decision(
            task_id=sanitized.task_id,
            project_id=sanitized.project_id,
            estimated_spend_usd=0.0,
            estimated_tokens=0,
            estimated_requests=0,
        )
        return sanitized, evaluation

    def list_events(
        self,
        *,
        project_id: str | None = None,
        workflow_id: str | None = None,
        task_id: str | None = None,
        category: CostCategory | None = None,
    ) -> list[CostPerformanceEvent]:
        return [
            e
            for e in self._events
            if (project_id is None or e.project_id == project_id)
            and (workflow_id is None or e.workflow_id == workflow_id)
            and (task_id is None or e.task_id == task_id)
            and (category is None or e.category == category)
        ]

    # ------------------------------------------------------------------
    # Attribution, estimate vs. actual, and dashboard aggregation
    # ------------------------------------------------------------------

    def _build_attribution(
        self,
        events: Sequence[CostPerformanceEvent],
        *,
        project_id: str | None = None,
        workflow_id: str | None = None,
        task_id: str | None = None,
    ) -> AttributionReport:
        if not events:
            return AttributionReport(
                project_id=project_id,
                workflow_id=workflow_id,
                task_id=task_id,
            )

        total_events = len(events)
        total_actual = sum(e.actual_cost_usd for e in events)
        total_in = sum(e.input_tokens for e in events)
        total_out = sum(e.output_tokens for e in events)

        verified_outcomes = sum(
            1 for e in events if e.outcome_status == OutcomeStatus.VERIFIED
        )
        failed_outcomes = sum(
            1 for e in events if e.outcome_status == OutcomeStatus.FAILED
        )
        rework_events = [
            e
            for e in events
            if e.rework_required or e.outcome_status == OutcomeStatus.REWORK
        ]
        rework_count = len(rework_events)
        rework_cost = sum(e.actual_cost_usd for e in rework_events)

        qualities = [e.accepted_quality for e in events if e.accepted_quality is not None]
        avg_quality = (
            round(sum(qualities) / len(qualities), 4) if qualities else None
        )

        cost_per_verified = (
            round(total_actual / verified_outcomes, 6)
            if verified_outcomes > 0
            else None
        )

        # Latency and retries
        latencies = [e.latency_ms for e in events]
        total_retries = sum(e.retries for e in events)
        retried_events = [e for e in events if e.retries > 0]
        retry_cost = sum(e.actual_cost_usd for e in retried_events)
        latency_retries = LatencyRetryMetrics(
            avg_latency_ms=round(sum(latencies) / total_events, 2),
            p50_latency_ms=round(_percentile(latencies, 50.0), 2),
            p95_latency_ms=round(_percentile(latencies, 95.0), 2),
            p99_latency_ms=round(_percentile(latencies, 99.0), 2),
            total_retries=total_retries,
            retry_rate=round(len(retried_events) / total_events, 4),
            retried_event_count=len(retried_events),
            retry_cost_usd=round(retry_cost, 6),
        )

        # Estimate vs actual comparison
        estimated_events = [e for e in events if e.estimated_cost_usd is not None]
        if estimated_events:
            tot_est = sum(e.estimated_cost_usd or 0.0 for e in estimated_events)
            tot_act_est = sum(e.actual_cost_usd for e in estimated_events)
            variance_usd = tot_act_est - tot_est
            variance_pct = (
                round((variance_usd / tot_est) * 100.0, 2) if tot_est > 0 else None
            )
            over_est = sum(
                1
                for e in estimated_events
                if (e.estimated_cost_usd or 0.0) > e.actual_cost_usd
            )
            under_est = sum(
                1
                for e in estimated_events
                if (e.estimated_cost_usd or 0.0) < e.actual_cost_usd
            )
            estimate_comparison = EstimateComparison(
                compared_events=len(estimated_events),
                total_estimated_cost_usd=round(tot_est, 6),
                total_actual_cost_usd=round(tot_act_est, 6),
                variance_usd=round(variance_usd, 6),
                variance_pct=variance_pct,
                over_estimate_count=over_est,
                under_estimate_count=under_est,
            )
        else:
            estimate_comparison = EstimateComparison()

        # Breakdown by category
        cat_groups: dict[CostCategory, list[CostPerformanceEvent]] = {}
        wf_spend: dict[str, float] = {}
        prov_spend: dict[str, float] = {}
        for ev in events:
            cat_groups.setdefault(ev.category, []).append(ev)
            wf_spend[ev.workflow_id] = round(
                wf_spend.get(ev.workflow_id, 0.0) + ev.actual_cost_usd, 6
            )
            prov_spend[ev.provider] = round(
                prov_spend.get(ev.provider, 0.0) + ev.actual_cost_usd, 6
            )

        by_category: list[CategoryBreakdown] = []
        for cat in CostCategory:
            items = cat_groups.get(cat, [])
            if not items:
                continue
            cat_actual = sum(i.actual_cost_usd for i in items)
            cat_est = sum(i.estimated_cost_usd or 0.0 for i in items)
            by_category.append(
                CategoryBreakdown(
                    category=cat,
                    event_count=len(items),
                    actual_cost_usd=round(cat_actual, 6),
                    estimated_cost_usd=round(cat_est, 6),
                    share_of_total_cost=(
                        round(cat_actual / total_actual, 4) if total_actual > 0 else 0.0
                    ),
                    avg_latency_ms=round(
                        sum(i.latency_ms for i in items) / len(items), 2
                    ),
                    total_retries=sum(i.retries for i in items),
                )
            )

        return AttributionReport(
            project_id=project_id,
            workflow_id=workflow_id,
            task_id=task_id,
            total_events=total_events,
            total_actual_cost_usd=round(total_actual, 6),
            total_input_tokens=total_in,
            total_output_tokens=total_out,
            total_tokens=total_in + total_out,
            verified_outcomes=verified_outcomes,
            failed_outcomes=failed_outcomes,
            rework_count=rework_count,
            rework_rate=round(rework_count / total_events, 4),
            rework_cost_usd=round(rework_cost, 6),
            cost_per_verified_outcome_usd=cost_per_verified,
            avg_accepted_quality=avg_quality,
            latency_retries=latency_retries,
            estimate_comparison=estimate_comparison,
            by_category=by_category,
            by_workflow=wf_spend,
            by_provider=prov_spend,
        )

    def get_attribution(
        self,
        *,
        project_id: str | None = None,
        workflow_id: str | None = None,
        task_id: str | None = None,
    ) -> AttributionReport:
        """Compute cost, quality, and latency attribution for a scope."""
        events = self.list_events(
            project_id=project_id,
            workflow_id=workflow_id,
            task_id=task_id,
        )
        return self._build_attribution(
            events,
            project_id=project_id,
            workflow_id=workflow_id,
            task_id=task_id,
        )

    def get_budget_statuses(
        self, *, project_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Return live budget utilization and overrun status for configured policies."""
        statuses: list[dict[str, Any]] = []
        for (scope, scope_id), policy in sorted(
            self._policies.items(), key=lambda item: (item[0][0], item[0][1] or "")
        ):
            if project_id is not None and scope == "project" and scope_id != project_id:
                continue
            scope_enum = BudgetScope(scope)
            usage = self._budget_enforcer.get_usage(scope_enum, scope_id)
            utilization = (
                round(usage.spend_usd / policy.max_spend_usd, 4)
                if policy.max_spend_usd is not None and policy.max_spend_usd > 0
                else None
            )
            exceeded = bool(
                (
                    policy.max_spend_usd is not None
                    and usage.spend_usd > policy.max_spend_usd
                )
                or (
                    policy.max_tokens is not None
                    and usage.tokens > policy.max_tokens
                )
                or (
                    policy.max_requests is not None
                    and usage.requests > policy.max_requests
                )
            )
            statuses.append(
                {
                    "scope": scope,
                    "scope_id": scope_id or "global",
                    "spend_usd": round(usage.spend_usd, 6),
                    "max_spend_usd": policy.max_spend_usd,
                    "tokens": usage.tokens,
                    "max_tokens": policy.max_tokens,
                    "requests": usage.requests,
                    "max_requests": policy.max_requests,
                    "utilization_ratio": utilization,
                    "overrun_action": policy.overrun_action.value,
                    "exceeded": exceeded,
                }
            )
        return statuses

    def get_dashboard(
        self, *, project_id: str | None = None
    ) -> CostQualityDashboard:
        """Build the end-to-end cost & quality dashboard payload."""
        events = self.list_events(project_id=project_id)
        summary = self._build_attribution(events, project_id=project_id)

        project_ids = sorted({e.project_id for e in events})
        projects = [
            self._build_attribution(
                [e for e in events if e.project_id == pid], project_id=pid
            )
            for pid in project_ids
        ]

        workflow_pairs = sorted({(e.project_id, e.workflow_id) for e in events})
        workflows = [
            self._build_attribution(
                [
                    e
                    for e in events
                    if e.project_id == pid and e.workflow_id == wid
                ],
                project_id=pid,
                workflow_id=wid,
            )
            for pid, wid in workflow_pairs
        ]

        return CostQualityDashboard(
            generated_at=datetime.now(UTC),
            fabricated_data=False,
            redaction_enforced=True,
            summary=summary,
            projects=projects,
            workflows=workflows,
            budget_statuses=self.get_budget_statuses(project_id=project_id),
        )
