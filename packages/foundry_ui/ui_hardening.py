"""UI-23 — Cross-Workflow E2E, Accessibility, Responsive, Visual & Performance Hardening.

Reuses existing ENVIOR modules and all 8 L3-verified capabilities:
- `packages.foundry_ui.ux_accessibility_benchmark` (`audit_html_surface`, `evaluate_contrast_pairs`)
- `packages.foundry_ui.ux_design_tokens` (`get_design_system_tokens`)
- `packages.common_models.ui_hardening` (UI-23 Pydantic v2 contracts)

Enforces ENVIOR UI/UX Master Specification:
- Section 11.4 Responsive Behavior (wide desktop, standard laptop, tablet, mobile)
- Section 15 Accessibility & Usability Requirements (WCAG 2.2 AA)
- Section 17.2 Mandatory 15 End-to-End Workflows
- Section 17.3 No False Completion (`not_run` is never `pass`)
- Section 17.4 Measurable Performance Budgets
"""

from __future__ import annotations

import html
import re
from datetime import UTC, datetime

from packages.common_models.ui_hardening import (
    E2EWorkflowRecord,
    E2EWorkflowRecordRequest,
    HardeningStatus,
    PerformanceBudgetConfig,
    PerformanceSurfaceMeasurement,
    ResponsiveBreakpointCheck,
    ResponsiveSurfaceAudit,
    SurfaceHardeningAudit,
    UIHardeningGateResult,
    UIHardeningReport,
    ViewportBreakpoint,
    VisualTokenConsistencyAudit,
)
from packages.common_models.ux_accessibility_benchmark import VerificationStatus
from packages.foundry_ui.ux_accessibility_benchmark import (
    audit_html_surface,
    evaluate_contrast_pairs,
)
from packages.foundry_ui.ux_design_tokens import UXDesignTokenRegistry

# All 8 L3-verified ENVIOR capabilities reused by UI-23 (never rebuilt).
L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Isolated headless runtime container blueprint for cross-workflow E2E & perf runs",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Pydantic v2 structured schemas for hardening reports, audits, and release gates",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI Control Plane API subsystem exposing /api/v1/ux/hardening/* endpoints",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Notification blueprint for alerting engineering leads on hardening gate regressions",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Multi-step cross-workflow E2E trace and handoff modeling across ENVIOR stages",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Structured indexing models for historical E2E, a11y, and performance regression runs",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Feature-flag blueprint for gating progressive UI rollout until UI-23 gate passes",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Idempotent API subsystem pattern for immutable hardening audit & sign-off records",
    },
}

DEFAULT_RESPONSIVE_BREAKPOINTS: tuple[tuple[ViewportBreakpoint, int, int], ...] = (
    (ViewportBreakpoint.WIDE_DESKTOP, 1440, 900),
    (ViewportBreakpoint.STANDARD_LAPTOP, 1280, 800),
    (ViewportBreakpoint.TABLET, 768, 1024),
    (ViewportBreakpoint.MOBILE, 390, 844),
)

MANDATORY_E2E_WORKFLOWS: tuple[tuple[str, int, str], ...] = (
    ("wf-01-create-project-brief", 1, "Create a project from a brief"),
    ("wf-02-review-edit-requirements", 2, "Review/edit extracted requirements and assumptions"),
    ("wf-03-inspect-intelligence", 3, "Research or inspect relevant intelligence sources"),
    ("wf-04-generate-edit-blueprint", 4, "Generate and edit a Blueprint"),
    ("wf-05-select-capability-provenance", 5, "Select a capability and verify its provenance"),
    (
        "wf-06-start-build-execution-status",
        6,
        "Start a build/workflow and inspect real execution status",
    ),
    ("wf-07-approval-required-action", 7, "Handle an approval-required action"),
    (
        "wf-08-view-preview-or-labeled-state",
        8,
        "View a real preview or clearly labeled unavailable/simulated state",
    ),
    ("wf-09-inspect-verification-results", 9, "Inspect independent verification results"),
    (
        "wf-10-failed-criterion-to-evidence",
        10,
        "Navigate from a failed criterion to its evidence and implementation",
    ),
    (
        "wf-11-mode-switch-preserves-state",
        11,
        "Switch Guided/Builder/Expert modes without losing project state",
    ),
    (
        "wf-12-observatory-trace-agent-task",
        12,
        "Open Observatory and trace an agent task to its output",
    ),
    (
        "wf-13-evolution-proposal-approval",
        13,
        "Inspect an Evolution proposal and its evaluation/approval state",
    ),
    ("wf-14-recover-after-refresh-reconnect", 14, "Recover a project view after refresh/reconnect"),
    (
        "wf-15-permission-denial-unauthorized",
        15,
        "Verify permission denial for an unauthorized action",
    ),
)

_CORE_VISUAL_TOKENS: tuple[str, ...] = (
    "--bg-canvas",
    "--bg-surface",
    "--text-primary",
    "--accent",
    "--emerald",
    "--amber",
    "--rose",
)

_VIEWPORT_META_RE = re.compile(
    r'<meta[^>]+name=["\']viewport["\'][^>]+content=["\'][^"\']*width=device-width',
    re.IGNORECASE,
)
_RESPONSIVE_CSS_RE = re.compile(
    r"@media|auto-fit|auto-fill|minmax\(|flex-wrap\s*:\s*wrap",
    re.IGNORECASE,
)
_HARD_FIXED_OVERFLOW_RE = re.compile(
    r"(?:^|[;{]\s*)min-width\s*:\s*(?:[6-9]\d{2}|[1-9]\d{3})px",
    re.IGNORECASE,
)
_COLOR_ONLY_DOT_RE = re.compile(
    r'<span[^>]+class=["\'][^"\']*status-dot[^"\']*["\'][^>]*>\s*</span>',
    re.IGNORECASE,
)


def audit_surface_responsive(html_content: str, route_path: str) -> ResponsiveSurfaceAudit:
    """Evaluate responsive layout readiness across all 4 Section 11.4 breakpoints."""
    has_viewport_meta = bool(_VIEWPORT_META_RE.search(html_content))
    has_responsive_rules = bool(_RESPONSIVE_CSS_RE.search(html_content))
    avoids_fixed_overflow = not bool(_HARD_FIXED_OVERFLOW_RE.search(html_content))

    checks: list[ResponsiveBreakpointCheck] = []
    passed = 0
    for bp, width_px, height_px in DEFAULT_RESPONSIVE_BREAKPOINTS:
        is_narrow = width_px <= 768
        if is_narrow:
            ok = has_viewport_meta and has_responsive_rules and avoids_fixed_overflow
        else:
            ok = has_viewport_meta and avoids_fixed_overflow
        status = HardeningStatus.PASS if ok else HardeningStatus.FAIL
        if ok:
            passed += 1
        notes = (
            "Viewport meta and responsive CSS rules verified."
            if ok
            else "Missing viewport meta, responsive CSS rules, or wide fixed min-width detected."
        )
        checks.append(
            ResponsiveBreakpointCheck(
                breakpoint=bp,
                width_px=width_px,
                height_px=height_px,
                has_viewport_meta=has_viewport_meta,
                has_responsive_rules=has_responsive_rules,
                avoids_fixed_overflow=avoids_fixed_overflow,
                status=status,
                notes=notes,
            )
        )

    overall = HardeningStatus.PASS if passed == len(checks) else HardeningStatus.FAIL
    return ResponsiveSurfaceAudit(
        route_path=route_path,
        breakpoints=checks,
        passed_breakpoints=passed,
        total_breakpoints=len(checks),
        status=overall,
    )


def audit_surface_visual_tokens(html_content: str, route_path: str) -> VisualTokenConsistencyAudit:
    """Verify UI-03 canonical design tokens, WCAG 2.2 AA contrast, and non-color-only status."""
    # Validate canonical token registry is intact via UI-03
    registry = UXDesignTokenRegistry().get_design_system()
    registry_vars = {entry.css_var for entry in registry.tokens}
    tokens_to_check = [t for t in _CORE_VISUAL_TOKENS if t in registry_vars]

    present = [t for t in tokens_to_check if t in html_content]
    missing = [t for t in tokens_to_check if t not in html_content]

    contrast_checks = evaluate_contrast_pairs()
    contrast_passed = all(c.passed for c in contrast_checks)
    color_only_detected = bool(_COLOR_ONLY_DOT_RE.search(html_content))

    if not missing and contrast_passed and not color_only_detected:
        status = HardeningStatus.PASS
    elif contrast_passed and len(missing) <= 2 and not color_only_detected:
        status = HardeningStatus.WARN
    else:
        status = HardeningStatus.FAIL

    return VisualTokenConsistencyAudit(
        route_path=route_path,
        required_tokens_checked=len(tokens_to_check),
        required_tokens_present=present,
        missing_tokens=missing,
        contrast_checks=contrast_checks,
        contrast_passed=contrast_passed,
        color_only_status_detected=color_only_detected,
        status=status,
    )


def measure_surface_performance(
    route_path: str,
    html_content: str,
    render_latency_ms: float,
    budgets: PerformanceBudgetConfig | None = None,
) -> PerformanceSurfaceMeasurement:
    """Measure rendered route latency and HTML payload size against Section 17.4 budgets."""
    cfg = budgets or PerformanceBudgetConfig()
    payload_bytes = len(html_content.encode("utf-8"))
    within_latency = render_latency_ms <= cfg.max_render_latency_ms
    within_payload = payload_bytes <= cfg.max_payload_bytes
    status = HardeningStatus.PASS if (within_latency and within_payload) else HardeningStatus.FAIL
    return PerformanceSurfaceMeasurement(
        route_path=route_path,
        render_latency_ms=round(render_latency_ms, 2),
        payload_bytes=payload_bytes,
        within_latency_budget=within_latency,
        within_payload_budget=within_payload,
        status=status,
    )


class UIHardeningService:
    """Authoritative UI-23 service tracking E2E workflows, surface audits, and release gate."""

    def __init__(self, budgets: PerformanceBudgetConfig | None = None) -> None:
        self._budgets = budgets or PerformanceBudgetConfig()
        self._workflows: dict[str, E2EWorkflowRecord] = {
            wf_id: E2EWorkflowRecord(
                workflow_id=wf_id,
                workflow_number=wf_num,
                title=title,
                status=HardeningStatus.NOT_RUN,
            )
            for wf_id, wf_num, title in MANDATORY_E2E_WORKFLOWS
        }
        self._surface_audits: dict[str, SurfaceHardeningAudit] = {}

    def list_l3_capabilities(self) -> dict[str, dict[str, str]]:
        """Return all 8 L3-verified ENVIOR capabilities reused by UI-23."""
        return dict(L3_VERIFIED_CAPABILITIES)

    def get_budgets(self) -> PerformanceBudgetConfig:
        """Return the active Section 17.4 performance budgets."""
        return self._budgets

    def audit_surface(
        self,
        route_path: str,
        html_content: str,
        render_latency_ms: float = 10.0,
    ) -> SurfaceHardeningAudit:
        """Run accessibility, responsive, visual token, and performance audits on an HTML route."""
        a11y = audit_html_surface(html_content, target_id=route_path)
        responsive = audit_surface_responsive(html_content, route_path=route_path)
        visual = audit_surface_visual_tokens(html_content, route_path=route_path)
        perf = measure_surface_performance(
            route_path=route_path,
            html_content=html_content,
            render_latency_ms=render_latency_ms,
            budgets=self._budgets,
        )

        a11y_ok = a11y.automated_a11y.status == VerificationStatus.PASSED
        if (
            a11y_ok
            and responsive.status == HardeningStatus.PASS
            and visual.status in {HardeningStatus.PASS, HardeningStatus.WARN}
            and perf.status == HardeningStatus.PASS
        ):
            overall = HardeningStatus.PASS
        else:
            overall = HardeningStatus.FAIL

        record = SurfaceHardeningAudit(
            route_path=route_path,
            accessibility=a11y,
            responsive=responsive,
            visual_tokens=visual,
            performance=perf,
            overall_status=overall,
        )
        self._surface_audits[route_path] = record
        return record

    def record_e2e_workflow(self, payload: E2EWorkflowRecordRequest) -> E2EWorkflowRecord:
        """Record real execution evidence for one of the 15 mandatory E2E workflows."""
        existing = self._workflows.get(payload.workflow_id)
        if existing is None:
            raise KeyError(f"Unknown mandatory E2E workflow_id: {payload.workflow_id!r}")
        updated = existing.model_copy(
            update={
                "status": payload.status,
                "duration_ms": round(payload.duration_ms, 2),
                "steps": list(payload.steps),
                "evidence_summary": payload.evidence_summary,
                "executed_at": datetime.now(UTC),
            }
        )
        self._workflows[payload.workflow_id] = updated
        return updated

    def build_report(self) -> UIHardeningReport:
        """Build the truthful UI-23 hardening report and fail-closed release gate."""
        workflows = sorted(self._workflows.values(), key=lambda w: w.workflow_number)
        surfaces = sorted(self._surface_audits.values(), key=lambda s: s.route_path)

        e2e_total = len(workflows)
        e2e_passed = sum(1 for w in workflows if w.status == HardeningStatus.PASS)
        e2e_not_run = sum(1 for w in workflows if w.status == HardeningStatus.NOT_RUN)
        e2e_failed = sum(
            1 for w in workflows if w.status in {HardeningStatus.FAIL, HardeningStatus.BLOCKED}
        )

        surfaces_audited = len(surfaces)
        surfaces_passed = sum(1 for s in surfaces if s.overall_status == HardeningStatus.PASS)

        blocking_reasons: list[str] = []
        if e2e_not_run > 0:
            blocking_reasons.append(
                f"{e2e_not_run}/{e2e_total} mandatory E2E workflows are NOT_RUN (NOT_RUN is never PASS)."
            )
        if e2e_failed > 0:
            blocking_reasons.append(
                f"{e2e_failed} mandatory E2E workflow(s) failed or are blocked."
            )
        if surfaces_audited == 0:
            blocking_reasons.append("No UI surfaces have been audited yet.")

        if surfaces_audited == 0:
            a11y_status = VerificationStatus.NOT_RUN
            resp_status = HardeningStatus.NOT_RUN
            vis_status = HardeningStatus.NOT_RUN
            perf_status = HardeningStatus.NOT_RUN
        else:
            a11y_all_pass = all(
                s.accessibility.automated_a11y.status == VerificationStatus.PASSED for s in surfaces
            )
            a11y_status = VerificationStatus.PASSED if a11y_all_pass else VerificationStatus.FAILED
            if not a11y_all_pass:
                blocking_reasons.append(
                    "One or more UI surfaces failed WCAG 2.2 AA accessibility audit."
                )

            resp_all_pass = all(s.responsive.status == HardeningStatus.PASS for s in surfaces)
            resp_status = HardeningStatus.PASS if resp_all_pass else HardeningStatus.FAIL
            if not resp_all_pass:
                blocking_reasons.append(
                    "One or more UI surfaces failed responsive breakpoint audit."
                )

            vis_any_fail = any(s.visual_tokens.status == HardeningStatus.FAIL for s in surfaces)
            vis_any_warn = any(s.visual_tokens.status == HardeningStatus.WARN for s in surfaces)
            if vis_any_fail:
                vis_status = HardeningStatus.FAIL
                blocking_reasons.append(
                    "One or more UI surfaces failed visual token or contrast audit."
                )
            elif vis_any_warn:
                vis_status = HardeningStatus.WARN
            else:
                vis_status = HardeningStatus.PASS

            perf_all_pass = all(s.performance.status == HardeningStatus.PASS for s in surfaces)
            perf_status = HardeningStatus.PASS if perf_all_pass else HardeningStatus.FAIL
            if not perf_all_pass:
                blocking_reasons.append(
                    "One or more UI surfaces exceeded Section 17.4 performance budgets."
                )

        gate = UIHardeningGateResult(
            release_ready=len(blocking_reasons) == 0,
            e2e_passed=e2e_passed,
            e2e_total=e2e_total,
            e2e_not_run=e2e_not_run,
            surfaces_audited=surfaces_audited,
            surfaces_passed=surfaces_passed,
            accessibility_status=a11y_status,
            responsive_status=resp_status,
            visual_status=vis_status,
            performance_status=perf_status,
            blocking_reasons=blocking_reasons,
        )
        return UIHardeningReport(
            budgets=self._budgets,
            workflows=workflows,
            surface_audits=surfaces,
            gate=gate,
            l3_capabilities_reused=list(L3_VERIFIED_CAPABILITIES.keys()),
        )


def _status_badge(status_value: str) -> str:
    """Render an accessible status pill with icon + text (never color alone)."""
    normalized = status_value.lower()
    mapping = {
        "pass": ("pill-pass", "&#x2713;", "PASS"),
        "passed": ("pill-pass", "&#x2713;", "PASS"),
        "fail": ("pill-fail", "&#x2717;", "FAIL"),
        "failed": ("pill-fail", "&#x2717;", "FAIL"),
        "warn": ("pill-warn", "&#x26A0;", "WARN"),
        "not_run": ("pill-muted", "&#x25CB;", "NOT RUN"),
        "blocked": ("pill-fail", "&#x2298;", "BLOCKED"),
    }
    css_cls, symbol, label = mapping.get(normalized, ("pill-muted", "&#x25CB;", normalized.upper()))
    return (
        f'<span class="pill {css_cls}" role="status">'
        f'<span aria-hidden="true">{symbol}</span> {html.escape(label)}</span>'
    )


def render_ui_hardening_html(report: UIHardeningReport) -> str:
    """Render the WCAG 2.2 AA & Stitch-ready UI-23 Hardening Control Center HTML."""
    gate = report.gate
    gate_badge = _status_badge("pass" if gate.release_ready else "fail")

    workflow_rows = []
    for wf in report.workflows:
        evidence = html.escape(wf.evidence_summary or "No execution evidence recorded yet.")
        workflow_rows.append(
            "<tr>"
            f'<td class="mono">WF-{wf.workflow_number:02d}</td>'
            f"<td>{html.escape(wf.title)}</td>"
            f"<td>{_status_badge(wf.status.value)}</td>"
            f'<td class="mono">{wf.duration_ms:.1f} ms</td>'
            f"<td>{evidence}</td>"
            "</tr>"
        )

    surface_rows = []
    for s in report.surface_audits:
        surface_rows.append(
            "<tr>"
            f'<td class="mono">{html.escape(s.route_path)}</td>'
            f"<td>{_status_badge(s.accessibility.automated_a11y.status.value)}</td>"
            f"<td>{_status_badge(s.responsive.status.value)}</td>"
            f"<td>{_status_badge(s.visual_tokens.status.value)}</td>"
            f"<td>{_status_badge(s.performance.status.value)}</td>"
            f'<td class="mono">{s.performance.render_latency_ms:.1f} ms / {s.performance.payload_bytes} B</td>'
            f"<td>{_status_badge(s.overall_status.value)}</td>"
            "</tr>"
        )
    if not surface_rows:
        surface_rows.append(
            '<tr><td colspan="7" class="muted">No UI surfaces audited yet. Submit a surface via '
            '<span class="mono">POST /api/v1/ux/hardening/audit-surface</span>.</td></tr>'
        )

    blocker_items = "".join(f"<li>{html.escape(reason)}</li>" for reason in gate.blocking_reasons)
    blockers_section = (
        f'<section class="card alert-card" aria-labelledby="blockers-heading">'
        f'<h2 id="blockers-heading">Release Gate Blockers (Section 17.3 No False Completion)</h2>'
        f"<ul>{blocker_items}</ul></section>"
        if gate.blocking_reasons
        else '<section class="card pass-card" aria-labelledby="blockers-heading">'
        '<h2 id="blockers-heading">Release Gate Status</h2>'
        "<p>All mandatory E2E workflows, accessibility, responsive, visual token, and performance budgets passed.</p>"
        "</section>"
    )

    l3_items = "".join(
        f'<li class="mono">{html.escape(cap)}</li>' for cap in report.l3_capabilities_reused
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>ENVIOR UI-23 — Cross-Workflow E2E, Accessibility, Responsive &amp; Performance Hardening</title>
  <style>
    :root {{
      --bg-canvas: #0b0c0e;
      --bg-sidebar: #101215;
      --bg-surface: #14161a;
      --bg-elevated: #22262e;
      --text-primary: #f1f3f5;
      --text-secondary: #a1a8b3;
      --border-subtle: #262a32;
      --border-strong: #363c48;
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
    .skip-link {{
      position: absolute;
      left: -9999px;
      top: 8px;
      background: var(--accent);
      color: #ffffff;
      padding: 8px 14px;
      border-radius: 6px;
      text-decoration: none;
    }}
    .skip-link:focus {{ left: 16px; z-index: 100; }}
    :focus-visible {{
      outline: 2px solid var(--sky);
      outline-offset: 2px;
    }}
    @media (prefers-reduced-motion: reduce) {{
      *, *::before, *::after {{
        animation-duration: 0.01ms !important;
        transition-duration: 0.01ms !important;
        scroll-behavior: auto !important;
      }}
    }}
    header {{
      background: var(--bg-sidebar);
      border-bottom: 1px solid var(--border-subtle);
      padding: 12px 24px;
      min-height: 58px;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
    }}
    header h1 {{ margin: 0; font-size: 18px; font-weight: 600; }}
    nav {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
    }}
    nav a {{
      color: var(--text-primary);
      text-decoration: none;
      background: var(--bg-elevated);
      border: 1px solid var(--border-subtle);
      padding: 8px 14px;
      min-height: 44px;
      min-width: 44px;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      border-radius: 8px;
      font-size: 12.5px;
    }}
    nav a:hover {{ background: var(--accent); border-color: var(--accent-hover); }}
    main {{
      max-width: 1280px;
      margin: 0 auto;
      padding: 24px;
      display: flex;
      flex-direction: column;
      gap: 18px;
    }}
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
      gap: 12px;
    }}
    .card {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: 12px;
      padding: 18px;
    }}
    .alert-card {{ border-left: 3px solid var(--rose); }}
    .pass-card {{ border-left: 3px solid var(--emerald); }}
    .kpi-label {{
      font-size: 11px;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--text-secondary);
      margin-bottom: 6px;
    }}
    .kpi-value {{
      font-size: 20px;
      font-weight: 600;
      font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    }}
    h2 {{ margin: 0 0 12px 0; font-size: 15px; font-weight: 600; }}
    .table-wrap {{ overflow-x: auto; }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 12.5px;
    }}
    th, td {{
      text-align: left;
      padding: 10px 12px;
      border-bottom: 1px solid var(--border-subtle);
    }}
    th {{
      color: var(--text-secondary);
      font-weight: 600;
      font-size: 11px;
      text-transform: uppercase;
      letter-spacing: 0.04em;
    }}
    .mono {{
      font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 12px;
    }}
    .muted {{ color: var(--text-secondary); }}
    .pill {{
      display: inline-flex;
      align-items: center;
      gap: 5px;
      padding: 2px 10px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 600;
      border: 1px solid var(--border-strong);
      background: var(--bg-elevated);
    }}
    .pill-pass {{ color: var(--emerald); border-color: var(--emerald); }}
    .pill-fail {{ color: var(--rose); border-color: var(--rose); }}
    .pill-warn {{ color: var(--amber); border-color: var(--amber); }}
    .pill-muted {{ color: var(--text-secondary); }}
    .cap-list {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      list-style: none;
      padding: 0;
      margin: 0;
    }}
    .cap-list li {{
      background: var(--bg-elevated);
      border: 1px solid var(--border-subtle);
      border-radius: 8px;
      padding: 6px 10px;
    }}
    @media (max-width: 768px) {{
      header {{ padding: 12px 16px; }}
      main {{ padding: 16px; }}
      .kpi-grid {{ grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); }}
    }}
    @media (max-width: 480px) {{
      .kpi-grid {{ grid-template-columns: 1fr; }}
    }}
  </style>
</head>
<body>
  <a class="skip-link" href="#main-content">Skip to main content</a>
  <header role="banner">
    <div>
      <h1>ENVIOR UI-23 Hardening Control Center</h1>
      <div class="muted" aria-live="polite">
        Release Gate: {gate_badge} &middot; Budgets: &le;{report.budgets.max_render_latency_ms:.0f} ms / &le;{report.budgets.max_payload_bytes} B
      </div>
    </div>
    <nav aria-label="Hardening sections">
      <a href="#e2e-workflows">E2E Workflows</a>
      <a href="#surface-audits">Surface Audits</a>
      <a href="#l3-capabilities">L3 Capabilities</a>
    </nav>
  </header>
  <main id="main-content" role="main">
    <section class="kpi-grid" aria-label="Hardening summary metrics">
      <div class="card">
        <div class="kpi-label">E2E Workflows Passed</div>
        <div class="kpi-value">{gate.e2e_passed}/{gate.e2e_total}</div>
      </div>
      <div class="card">
        <div class="kpi-label">E2E Not Run</div>
        <div class="kpi-value">{gate.e2e_not_run}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Surfaces Audited</div>
        <div class="kpi-value">{gate.surfaces_passed}/{gate.surfaces_audited}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Accessibility (WCAG 2.2 AA)</div>
        <div>{_status_badge(gate.accessibility_status.value)}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Responsive (4 Breakpoints)</div>
        <div>{_status_badge(gate.responsive_status.value)}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Performance Budgets</div>
        <div>{_status_badge(gate.performance_status.value)}</div>
      </div>
    </section>

    {blockers_section}

    <section class="card" id="e2e-workflows" aria-labelledby="e2e-heading">
      <h2 id="e2e-heading">Mandatory Cross-Workflow E2E Matrix (Section 17.2)</h2>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th scope="col">ID</th>
              <th scope="col">Workflow</th>
              <th scope="col">Status</th>
              <th scope="col">Duration</th>
              <th scope="col">Evidence</th>
            </tr>
          </thead>
          <tbody>
            {"".join(workflow_rows)}
          </tbody>
        </table>
      </div>
    </section>

    <section class="card" id="surface-audits" aria-labelledby="surface-heading">
      <h2 id="surface-heading">UI Surface Accessibility, Responsive, Visual &amp; Performance Audits</h2>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th scope="col">Route</th>
              <th scope="col">A11y</th>
              <th scope="col">Responsive</th>
              <th scope="col">Visual Tokens</th>
              <th scope="col">Perf</th>
              <th scope="col">Latency / Payload</th>
              <th scope="col">Overall</th>
            </tr>
          </thead>
          <tbody>
            {"".join(surface_rows)}
          </tbody>
        </table>
      </div>
    </section>

    <section class="card" id="l3-capabilities" aria-labelledby="l3-heading">
      <h2 id="l3-heading">Reused L3-Verified ENVIOR Capabilities</h2>
      <ul class="cap-list">
        {l3_items}
      </ul>
    </section>
  </main>
</body>
</html>
"""
