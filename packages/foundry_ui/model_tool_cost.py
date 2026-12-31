"""UI-21 — Model, Tool, and Cost Inspection service & Stitch SSR renderer.

Composes existing ENVIOR modules without rebuilding them:
- ``workers.intelligence.model_registry`` (ModelRegistry, build_default_model_registry)
- ``workers.intelligence.model_routing`` (ALLOWED_REMOTE_MODELS, validate_remote_model, redact_secrets)
- ``workers.intelligence.cost_performance_telemetry`` (CostPerformanceTelemetryService)
- ``packages.foundry_ui.agent_observatory`` (redact_sensitive_text)
- ``packages.common_models.rbac`` (Permission, Role, has_permission)
"""

from __future__ import annotations

import contextlib
import html
import math
import os
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from packages.common_models.cost_performance_telemetry import (
    BudgetPolicy,
    CostCategory,
    CostPerformanceEvent,
    OutcomeStatus,
)
from packages.common_models.model_tool_cost import (
    L3_VERIFIED_CAPABILITIES,
    AlertSeverity,
    BudgetAlertView,
    FallbackEventView,
    ModelMetadataView,
    ModelSelectionOverride,
    ModelToolCostInspectionState,
    ModelToolCostSummary,
    ModelUsageAggregate,
    PermissionStatusView,
    RoutingInvocationRecord,
    RoutingReasonCategory,
    SecretRedactionStatus,
    ToolUsageAggregate,
)
from packages.common_models.rbac import Permission, Role, has_permission
from packages.foundry_ui.agent_observatory import redact_sensitive_text
from workers.intelligence.cost_performance_telemetry import (
    CostPerformanceTelemetryService,
)
from workers.intelligence.model_registry import (
    ModelRegistry,
    build_default_model_registry,
)
from workers.intelligence.model_routing import (
    ALLOWED_REMOTE_MODELS,
    redact_secrets,
    validate_remote_model,
)


class ModelSelectionPermissionError(PermissionError):
    """Raised when a caller lacks RBAC permission to modify model routing or budgets."""


class ModelPolicyViolationError(ValueError):
    """Raised when a model selection violates ENVIOR model policy or availability."""


def _sanitize_text(text: str | None) -> tuple[str | None, bool]:
    """Apply both model_routing and agent_observatory secret redaction."""
    if text is None or text == "":
        return text, False
    step1, changed1 = redact_secrets(text)
    step2, changed2 = redact_sensitive_text(step1)
    return step2, (changed1 or changed2)


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return round(ordered[idx], 2)


def _provider_credential_status() -> dict[str, str]:
    """Return configured/not_configured credential indicators without reading secret values."""
    env_map = {
        "google_gemini": "GEMINI_API_KEY",
        "local_ollama": "OLLAMA_HOST",
        "openai": "OPENAI_API_KEY",
    }
    return {
        provider: ("configured (redacted)" if bool(os.environ.get(var_name)) else "not_configured")
        for provider, var_name in env_map.items()
    }


class ModelToolCostInspectionService:
    """Authoritative service for UI-21 Model/Tool/Cost Inspection."""

    def __init__(
        self,
        *,
        registry: ModelRegistry | None = None,
        cost_service: CostPerformanceTelemetryService | None = None,
    ) -> None:
        self._registry = registry or build_default_model_registry()
        self._cost_service = cost_service or CostPerformanceTelemetryService()
        self._invocations: list[RoutingInvocationRecord] = []
        self._budget_policies: dict[tuple[str, str], BudgetPolicy] = {}
        self._warning_thresholds: dict[tuple[str, str], float] = {}
        self._selections: dict[tuple[str, RoutingReasonCategory], ModelSelectionOverride] = {}

    @property
    def registry(self) -> ModelRegistry:
        return self._registry

    @property
    def cost_service(self) -> CostPerformanceTelemetryService:
        return self._cost_service

    def record_invocation(self, record: RoutingInvocationRecord) -> RoutingInvocationRecord:
        """Record a measured model/tool invocation with automatic secret redaction."""
        reason_clean, r1 = _sanitize_text(record.reason_summary)
        error_clean, r2 = _sanitize_text(record.error_summary)
        fallback_clean, r3 = _sanitize_text(record.fallback_reason)
        redacted = record.redaction_applied or r1 or r2 or r3

        sanitized = record.model_copy(
            update={
                "reason_summary": reason_clean or "",
                "error_summary": error_clean,
                "fallback_reason": fallback_clean,
                "redaction_applied": redacted,
            }
        )
        self._invocations.append(sanitized)

        # Mirror into CostPerformanceTelemetryService for unified cost attribution & budgets
        cost_event = CostPerformanceEvent(
            event_id=f"mtc-{sanitized.invocation_id}-{len(self._invocations)}",
            project_id=sanitized.project_id,
            workflow_id=sanitized.workflow_id,
            task_id=sanitized.task_id,
            category=CostCategory.MODEL if sanitized.tool_name is None else CostCategory.API,
            actual_cost_usd=sanitized.cost_usd,
            provider=sanitized.provider,
            model_id=sanitized.model_id,
            input_tokens=sanitized.input_tokens,
            output_tokens=sanitized.output_tokens,
            latency_ms=sanitized.latency_ms,
            retries=sanitized.retries,
            outcome_status=OutcomeStatus.FAILED if sanitized.failed else OutcomeStatus.VERIFIED,
        )
        with contextlib.suppress(ValueError):
            self._cost_service.record_event(cost_event)

        return sanitized

    def upsert_budget_policy(
        self,
        policy: BudgetPolicy,
        *,
        role: Role,
        warning_threshold_pct: float = 80.0,
    ) -> BudgetPolicy:
        """Create or update a budget limit with server-side RBAC enforcement."""
        if not has_permission(role, Permission.PROJECT_CREATE, is_project_member=True):
            raise ModelSelectionPermissionError(
                f"Role '{role.value}' is not authorized to modify budget policies."
            )
        saved = self._cost_service.set_budget_policy(policy)
        key = (saved.scope, saved.scope_id or "")
        self._budget_policies[key] = saved
        self._warning_thresholds[key] = max(1.0, min(100.0, float(warning_threshold_pct)))
        return saved

    def select_model(
        self,
        *,
        project_id: str,
        reason_category: RoutingReasonCategory,
        provider: str,
        model_id: str,
        role: Role,
        updated_by: str = "operator",
    ) -> ModelSelectionOverride:
        """Enforce server-side RBAC and ENVIOR model policy before updating model selection."""
        if not has_permission(role, Permission.PROJECT_CREATE, is_project_member=True):
            raise ModelSelectionPermissionError(
                f"Role '{role.value}' is not authorized to change model selection controls."
            )

        entry = self._registry.get(provider, model_id)
        if entry is None:
            # Validate remote policy explicitly so disallowed models get a clear policy error
            if provider.strip().lower() not in {"ollama", "local"}:
                try:
                    validate_remote_model(model_id)
                except ValueError as exc:
                    raise ModelPolicyViolationError(str(exc)) from exc
            raise ModelPolicyViolationError(
                f"Model '{provider}/{model_id}' is not registered in the model registry."
            )

        if not entry.is_local:
            try:
                validate_remote_model(entry.model_id)
            except ValueError as exc:
                raise ModelPolicyViolationError(str(exc)) from exc

        if not entry.available:
            raise ModelPolicyViolationError(
                f"Model '{entry.provider}/{entry.model_id}' is currently unavailable."
            )

        override = ModelSelectionOverride(
            project_id=project_id,
            reason_category=reason_category,
            provider=entry.provider,
            model_id=entry.model_id,
            updated_by=updated_by,
            updated_at=datetime.now(UTC),
        )
        self._selections[(project_id, reason_category)] = override
        return override

    def _build_model_metadata(self) -> list[ModelMetadataView]:
        views: list[ModelMetadataView] = []
        for entry in self._registry.list_models():
            allowed = True
            note = "Local Ollama model allowed" if entry.is_local else "Approved remote model"
            if not entry.is_local:
                try:
                    validate_remote_model(entry.model_id)
                except ValueError as exc:
                    allowed = False
                    note = str(exc)
            views.append(
                ModelMetadataView(
                    provider=entry.provider,
                    model_id=entry.model_id,
                    capabilities=sorted(entry.capabilities),
                    context_limit=entry.context_limit,
                    input_cost_per_1k_usd=entry.cost.input_cost_per_1k_usd,
                    output_cost_per_1k_usd=entry.cost.output_cost_per_1k_usd,
                    currency=entry.cost.currency,
                    available=entry.available,
                    is_local=entry.is_local,
                    policy_allowed=allowed,
                    policy_note=note,
                )
            )
        views.sort(key=lambda m: (m.is_local, m.provider, m.model_id))
        return views

    def _build_budget_alerts(
        self,
        invocations: list[RoutingInvocationRecord],
        project_id: str | None,
    ) -> list[BudgetAlertView]:
        alerts: list[BudgetAlertView] = []
        total_spend = round(sum(r.cost_usd for r in invocations), 6)
        spend_by_project: dict[str, float] = defaultdict(float)
        spend_by_task: dict[str, float] = defaultdict(float)
        for rec in invocations:
            spend_by_project[rec.project_id] += rec.cost_usd
            spend_by_task[rec.task_id] += rec.cost_usd

        for (scope, scope_id), policy in sorted(self._budget_policies.items()):
            if project_id and scope == "project" and scope_id != project_id:
                continue
            limit_usd = policy.max_spend_usd
            if scope == "global":
                spent = total_spend
            elif scope == "project":
                spent = round(spend_by_project.get(scope_id, 0.0), 6)
            else:
                spent = round(spend_by_task.get(scope_id, 0.0), 6)

            warn_pct = self._warning_thresholds.get((scope, scope_id), 80.0)
            util_pct = round((spent / limit_usd) * 100.0, 2) if limit_usd and limit_usd > 0 else 0.0

            if limit_usd is not None and spent >= limit_usd:
                severity = AlertSeverity.CRITICAL
                alert_active = True
                message = (
                    f"Budget exceeded ({util_pct:.1f}% of ${limit_usd:.4f}) — "
                    f"action: {policy.overrun_action.value}"
                )
            elif limit_usd is not None and util_pct >= warn_pct:
                severity = AlertSeverity.WARNING
                alert_active = True
                message = (
                    f"Approaching budget threshold ({util_pct:.1f}% >= {warn_pct:.0f}% "
                    f"of ${limit_usd:.4f})"
                )
            else:
                severity = AlertSeverity.INFO
                alert_active = False
                message = (
                    f"Within budget ({util_pct:.1f}% of ${limit_usd:.4f})"
                    if limit_usd is not None
                    else "No USD ceiling configured"
                )

            alerts.append(
                BudgetAlertView(
                    scope=scope,
                    scope_id=scope_id,
                    limit_usd=limit_usd,
                    spent_usd=spent,
                    utilization_pct=util_pct,
                    warning_threshold_pct=warn_pct,
                    overrun_action=policy.overrun_action.value,
                    severity=severity,
                    alert_active=alert_active,
                    message=message,
                )
            )
        return alerts

    def build_permission_status(self, role: Role) -> PermissionStatusView:
        can_write = has_permission(role, Permission.PROJECT_CREATE, is_project_member=True)
        return PermissionStatusView(
            role=role.value,
            can_inspect=has_permission(role, Permission.PROJECT_READ, is_project_member=True),
            can_select_model=can_write,
            can_update_budgets=can_write,
            allowed_remote_models=sorted(ALLOWED_REMOTE_MODELS),
            local_models_allowed=True,
        )

    def get_inspection_state(
        self,
        *,
        role: Role,
        project_id: str | None = None,
        provider: str | None = None,
        model_id: str | None = None,
        reason_category: RoutingReasonCategory | None = None,
    ) -> ModelToolCostInspectionState:
        """Build the truthful, redacted UI-21 inspection state."""
        filtered = list(self._invocations)
        if project_id:
            filtered = [r for r in filtered if r.project_id == project_id]
        if provider:
            p_low = provider.strip().lower()
            filtered = [r for r in filtered if r.provider.lower() == p_low]
        if model_id:
            filtered = [r for r in filtered if r.model_id == model_id]
        if reason_category:
            filtered = [r for r in filtered if r.reason_category == reason_category]

        models = self._build_model_metadata()

        # Aggregate per-model measured usage
        by_model: dict[tuple[str, str], list[RoutingInvocationRecord]] = defaultdict(list)
        for rec in filtered:
            by_model[(rec.provider, rec.model_id)].append(rec)

        model_usage: list[ModelUsageAggregate] = []
        for (prov, mid), recs in sorted(by_model.items()):
            count = len(recs)
            failures = sum(1 for r in recs if r.failed)
            retries = sum(r.retries for r in recs)
            fallback_count = sum(1 for r in recs if r.fallback_from_model)
            cache_hits = sum(1 for r in recs if r.cache_hit)
            in_tok = sum(r.input_tokens for r in recs)
            out_tok = sum(r.output_tokens for r in recs)
            cost = round(sum(r.cost_usd for r in recs), 6)
            latencies = [r.latency_ms for r in recs]
            avg_lat = round(sum(latencies) / count, 2) if count else 0.0
            model_usage.append(
                ModelUsageAggregate(
                    provider=prov,
                    model_id=mid,
                    invocations=count,
                    failures=failures,
                    failure_rate=round(failures / count, 4) if count else 0.0,
                    retries=retries,
                    fallbacks_to_model=fallback_count,
                    cache_hits=cache_hits,
                    cache_hit_rate=round(cache_hits / count, 4) if count else 0.0,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    total_tokens=in_tok + out_tok,
                    total_cost_usd=cost,
                    avg_latency_ms=avg_lat,
                    p95_latency_ms=_p95(latencies),
                    measured=count > 0,
                )
            )

        # Aggregate per-tool usage
        by_tool: dict[str, list[RoutingInvocationRecord]] = defaultdict(list)
        for rec in filtered:
            if rec.tool_name:
                by_tool[rec.tool_name].append(rec)

        tool_usage: list[ToolUsageAggregate] = []
        for tname, recs in sorted(by_tool.items()):
            count = len(recs)
            latencies = [r.latency_ms for r in recs]
            tool_usage.append(
                ToolUsageAggregate(
                    tool_name=tname,
                    invocations=count,
                    failures=sum(1 for r in recs if r.failed),
                    retries=sum(r.retries for r in recs),
                    cache_hits=sum(1 for r in recs if r.cache_hit),
                    avg_latency_ms=round(sum(latencies) / count, 2) if count else 0.0,
                    total_cost_usd=round(sum(r.cost_usd for r in recs), 6),
                    models_used=sorted({r.model_id for r in recs}),
                )
            )

        fallbacks = [
            FallbackEventView(
                invocation_id=r.invocation_id,
                project_id=r.project_id,
                from_model=r.fallback_from_model,
                to_model=r.model_id,
                reason=r.fallback_reason or "Primary model fallback",
                retries=r.retries,
                latency_ms=r.latency_ms,
                cost_usd=r.cost_usd,
                timestamp=r.timestamp,
            )
            for r in filtered
            if r.fallback_from_model
        ]

        budget_alerts = self._build_budget_alerts(filtered, project_id)
        active_selections = [
            sel
            for (pid, _), sel in sorted(
                self._selections.items(), key=lambda x: (x[0][0], x[0][1].value)
            )
            if project_id is None or pid == project_id
        ]

        total_inv = len(filtered)
        total_cache = sum(1 for r in filtered if r.cache_hit)
        total_lat = sum(r.latency_ms for r in filtered)
        redacted_count = sum(1 for r in filtered if r.redaction_applied)

        summary = ModelToolCostSummary(
            registered_models=len(models),
            available_models=sum(1 for m in models if m.available),
            total_invocations=total_inv,
            total_failures=sum(1 for r in filtered if r.failed),
            total_retries=sum(r.retries for r in filtered),
            total_fallbacks=len(fallbacks),
            total_cache_hits=total_cache,
            cache_hit_rate=round(total_cache / total_inv, 4) if total_inv else 0.0,
            total_tokens=sum(r.input_tokens + r.output_tokens for r in filtered),
            total_cost_usd=round(sum(r.cost_usd for r in filtered), 6),
            avg_latency_ms=round(total_lat / total_inv, 2) if total_inv else 0.0,
            active_budget_alerts=sum(1 for a in budget_alerts if a.alert_active),
            redacted_events=redacted_count,
        )

        return ModelToolCostInspectionState(
            project_id=project_id,
            generated_at=datetime.now(UTC),
            fabricated_telemetry=False,
            summary=summary,
            models=models,
            model_usage=model_usage,
            tool_usage=tool_usage,
            recent_invocations=list(reversed(filtered[-25:])),
            fallbacks=fallbacks,
            budget_alerts=budget_alerts,
            active_selections=active_selections,
            redaction_status=SecretRedactionStatus(
                redaction_active=True,
                secrets_exposed=False,
                redacted_events_count=redacted_count,
                provider_credential_status=_provider_credential_status(),
            ),
            permission_status=self.build_permission_status(role),
            l3_capabilities=dict(L3_VERIFIED_CAPABILITIES),
        )


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def render_model_tool_cost_html(state: ModelToolCostInspectionState) -> str:
    """Render the Stitch-aligned dark-first UI-21 Model/Tool/Cost Inspection HTML page."""
    s = state.summary
    scope_label = f"project: {state.project_id}" if state.project_id else "all projects"

    model_rows = (
        "".join(
            f"""
        <tr>
          <td><span class="mono">{_esc(m.provider)}</span></td>
          <td><span class="mono">{_esc(m.model_id)}</span></td>
          <td>{_esc(", ".join(m.capabilities) or "—")}</td>
          <td class="mono">{m.context_limit:,}</td>
          <td class="mono">${m.input_cost_per_1k_usd:.5f} / ${m.output_cost_per_1k_usd:.5f}</td>
          <td><span class="pill {"pill-sky" if m.is_local else "pill-neutral"}">{"local" if m.is_local else "remote"}</span></td>
          <td><span class="pill {"pill-emerald" if m.policy_allowed and m.available else "pill-rose"}">{"allowed · available" if m.policy_allowed and m.available else "restricted / unavailable"}</span></td>
        </tr>
        """
            for m in state.models
        )
        or '<tr><td colspan="7" class="muted">No models registered.</td></tr>'
    )

    usage_rows = (
        "".join(
            f"""
        <tr>
          <td class="mono">{_esc(u.provider)}/{_esc(u.model_id)}</td>
          <td class="mono">{u.invocations}</td>
          <td class="mono">{u.avg_latency_ms:.1f}ms / {u.p95_latency_ms:.1f}ms</td>
          <td class="mono">{u.total_tokens:,}</td>
          <td class="mono">${u.total_cost_usd:.5f}</td>
          <td class="mono">{u.cache_hit_rate * 100:.1f}% ({u.cache_hits})</td>
          <td class="mono"><span class="pill {"pill-rose" if u.failures else "pill-emerald"}">{u.failures} fail · {u.retries} retry</span></td>
        </tr>
        """
            for u in state.model_usage
        )
        or '<tr><td colspan="7" class="muted">Not measured yet — zero model invocations recorded.</td></tr>'
    )

    tool_rows = (
        "".join(
            f"""
        <tr>
          <td class="mono">{_esc(t.tool_name)}</td>
          <td class="mono">{t.invocations}</td>
          <td class="mono">{t.avg_latency_ms:.1f}ms</td>
          <td class="mono">${t.total_cost_usd:.5f}</td>
          <td class="mono">{t.cache_hits}</td>
          <td class="mono">{t.failures} fail / {t.retries} retry</td>
          <td class="mono">{_esc(", ".join(t.models_used))}</td>
        </tr>
        """
            for t in state.tool_usage
        )
        or '<tr><td colspan="7" class="muted">No tool invocations recorded.</td></tr>'
    )

    fallback_rows = (
        "".join(
            f"""
        <div class="row-item">
          <div>
            <span class="mono">{_esc(fb.from_model)}</span> → <span class="mono">{_esc(fb.to_model)}</span>
            <span class="pill pill-amber">fallback · {fb.retries} retries</span>
          </div>
          <div class="muted">{_esc(fb.reason)} · {fb.latency_ms:.1f}ms · ${fb.cost_usd:.5f}</div>
        </div>
        """
            for fb in state.fallbacks
        )
        or '<div class="muted">No fallbacks recorded.</div>'
    )

    budget_rows = (
        "".join(
            f"""
        <div class="row-item">
          <div class="row-head">
            <span class="mono">{_esc(b.scope)}:{_esc(b.scope_id)}</span>
            <span class="pill {"pill-rose" if b.severity == AlertSeverity.CRITICAL else ("pill-amber" if b.severity == AlertSeverity.WARNING else "pill-emerald")}">{_esc(b.severity.value)} · {_esc(b.overrun_action)}</span>
          </div>
          <div class="muted">{_esc(b.message)} (spent ${b.spent_usd:.5f})</div>
        </div>
        """
            for b in state.budget_alerts
        )
        or '<div class="muted">No budget policies configured.</div>'
    )

    cred_rows = "".join(
        f'<span class="pill pill-neutral mono">{_esc(k)}: {_esc(v)}</span>'
        for k, v in state.redaction_status.provider_credential_status.items()
    )

    cap_pills = "".join(
        f'<span class="pill pill-sky mono">{_esc(name)} ({_esc(meta["maturity"])})</span>'
        for name, meta in state.l3_capabilities.items()
    )

    perm = state.permission_status
    return f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>ENVIOR · UI-21 Model, Tool &amp; Cost Inspection</title>
  <style>
    :root {{
      --bg-canvas: #0b0c0e;
      --bg-surface: #14161a;
      --bg-elevated: #22262e;
      --border-subtle: #262a32;
      --border-strong: #363c48;
      --text-primary: #f1f3f5;
      --text-secondary: #a1a8b3;
      --text-muted: #6b7280;
      --accent: #315c4b;
      --accent-hover: #3d725d;
      --emerald: #10b981;
      --amber: #d97706;
      --rose: #f43f5e;
      --sky: #06b6d4;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: var(--bg-canvas);
      color: var(--text-primary);
      font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 14px;
      line-height: 1.5;
    }}
    .mono {{ font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; }}
    .topbar {{
      min-height: 58px;
      padding: 10px 24px;
      background: var(--bg-surface);
      border-bottom: 1px solid var(--border-subtle);
      display: flex;
      align-items: center;
      justify-content: space-between;
      flex-wrap: wrap;
      gap: 12px;
      position: sticky;
      top: 0;
      z-index: 20;
    }}
    .brand {{ display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 15px; }}
    .badges {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
    .shell {{ max-width: 1280px; margin: 0 auto; padding: 24px; display: flex; flex-direction: column; gap: 18px; }}
    .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 12px; }}
    .split-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 16px; }}
    .card {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: 12px;
      padding: 18px;
    }}
    .kpi-label {{ font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; color: var(--text-secondary); }}
    .kpi-value {{ font-size: 20px; font-weight: 700; margin-top: 4px; }}
    h2 {{ margin: 0 0 12px 0; font-size: 15px; font-weight: 600; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; }}
    th, td {{ text-align: left; padding: 9px 10px; border-bottom: 1px solid var(--border-subtle); }}
    th {{ color: var(--text-secondary); font-size: 11px; text-transform: uppercase; letter-spacing: 0.04em; }}
    .row-item {{
      background: var(--bg-elevated);
      border: 1px solid var(--border-subtle);
      border-radius: 8px;
      padding: 10px 12px;
      margin-bottom: 8px;
    }}
    .row-head {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 4px; }}
    .pill {{
      display: inline-block;
      padding: 2px 10px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 600;
      border: 1px solid transparent;
    }}
    .pill-emerald {{ background: rgba(16, 185, 129, 0.14); color: var(--emerald); border-color: rgba(16, 185, 129, 0.35); }}
    .pill-amber {{ background: rgba(217, 119, 6, 0.14); color: var(--amber); border-color: rgba(217, 119, 6, 0.35); }}
    .pill-rose {{ background: rgba(244, 63, 94, 0.14); color: var(--rose); border-color: rgba(244, 63, 94, 0.35); }}
    .pill-sky {{ background: rgba(6, 182, 212, 0.14); color: var(--sky); border-color: rgba(6, 182, 212, 0.35); }}
    .pill-neutral {{ background: var(--bg-elevated); color: var(--text-secondary); border-color: var(--border-strong); }}
    .muted {{ color: var(--text-secondary); font-size: 12.5px; }}
    .pill-wrap {{ display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }}
  </style>
</head>
<body>
  <header class="topbar">
    <div class="brand">
      <span>ENVIOR Observatory · Model, Tool &amp; Cost Inspection (UI-21)</span>
      <span class="pill pill-sky mono">{_esc(scope_label)}</span>
    </div>
    <div class="badges">
      <span class="pill pill-emerald">Redaction Active · 0 Secrets Exposed</span>
      <span class="pill pill-neutral mono">role: {_esc(perm.role)}</span>
      <span class="pill pill-sky">Real Telemetry · fabricated=false</span>
    </div>
  </header>

  <main class="shell">
    <section class="kpi-grid" aria-label="Inspection KPIs">
      <div class="card"><div class="kpi-label">Available Models</div><div class="kpi-value mono">{s.available_models}/{s.registered_models}</div></div>
      <div class="card"><div class="kpi-label">Measured Invocations</div><div class="kpi-value mono">{s.total_invocations}</div></div>
      <div class="card"><div class="kpi-label">Total Tokens</div><div class="kpi-value mono">{s.total_tokens:,}</div></div>
      <div class="card"><div class="kpi-label">Total Cost (USD)</div><div class="kpi-value mono">${s.total_cost_usd:.5f}</div></div>
      <div class="card"><div class="kpi-label">Avg Latency</div><div class="kpi-value mono">{s.avg_latency_ms:.1f}ms</div></div>
      <div class="card"><div class="kpi-label">Cache Hit Rate</div><div class="kpi-value mono">{s.cache_hit_rate * 100:.1f}%</div></div>
      <div class="card"><div class="kpi-label">Fallbacks / Retries</div><div class="kpi-value mono">{s.total_fallbacks} / {s.total_retries}</div></div>
      <div class="card"><div class="kpi-label">Active Budget Alerts</div><div class="kpi-value mono">{s.active_budget_alerts}</div></div>
    </section>

    <section class="card">
      <h2>Available Models, Providers &amp; Policy Matrix</h2>
      <table>
        <thead>
          <tr><th>Provider</th><th>Model ID</th><th>Capabilities</th><th>Context</th><th>In / Out per 1K</th><th>Locality</th><th>Policy &amp; Status</th></tr>
        </thead>
        <tbody>{model_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Measured Model Routing Telemetry</h2>
      <table>
        <thead>
          <tr><th>Provider / Model</th><th>Calls</th><th>Avg / P95 Latency</th><th>Tokens</th><th>Cost (USD)</th><th>Cache Hits</th><th>Failures &amp; Retries</th></tr>
        </thead>
        <tbody>{usage_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Measured Tool Routing Telemetry</h2>
      <table>
        <thead>
          <tr><th>Tool</th><th>Calls</th><th>Avg Latency</th><th>Cost (USD)</th><th>Cache Hits</th><th>Failures / Retries</th><th>Models</th></tr>
        </thead>
        <tbody>{tool_rows}</tbody>
      </table>
    </section>

    <section class="split-grid">
      <div class="card">
        <h2>Fallbacks &amp; Recovery Events</h2>
        {fallback_rows}
      </div>
      <div class="card">
        <h2>Budget Limits &amp; Threshold Alerts</h2>
        {budget_rows}
      </div>
    </section>

    <section class="split-grid">
      <div class="card">
        <h2>Secret Redaction &amp; Credential Status</h2>
        <div class="muted">API keys and secret values are never exposed. Redacted events: <span class="mono">{state.redaction_status.redacted_events_count}</span></div>
        <div class="pill-wrap">{cred_rows}</div>
      </div>
      <div class="card">
        <h2>Permission &amp; Model Policy Enforcement</h2>
        <div class="muted">
          Role: <span class="mono">{_esc(perm.role)}</span> ·
          Can Inspect: <span class="mono">{perm.can_inspect}</span> ·
          Can Select Model: <span class="mono">{perm.can_select_model}</span> ·
          Can Update Budgets: <span class="mono">{perm.can_update_budgets}</span>
        </div>
        <div class="muted" style="margin-top:6px;">
          Allowed Remote Models: <span class="mono">{_esc(", ".join(perm.allowed_remote_models))}</span> (+ local Ollama)
        </div>
      </div>
    </section>

    <section class="card">
      <h2>Reused L3-Verified ENVIOR Capabilities</h2>
      <div class="pill-wrap">{cap_pills}</div>
    </section>
  </main>
</body>
</html>"""
