"""UI-17 — Engineering Memory projection, uncertainty/conflict analysis, and Stitch-ready UI.

Connects ENVIOR's persisted `EngineeringMemoryRecord` table and `EngineeringMemoryLifecycle`
store into a truthful Section 8.3 Engineering Memory surface:
- Lesson / memory statement, context & applicability, source project/run
- Supporting evidence, confidence & validation state
- Explicit contradictions and counterexamples (never hidden or silently overwritten)
- Date, version, expiry & staleness warnings
- Known limitations, applied projects, and whether it changed a future decision/outcome
- Never presents memory as unquestionable truth
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from html import escape
from typing import Any

from packages.common_models.engineering_memory import MemoryEntry, OutcomeFeedback
from packages.common_models.engineering_memory_ui import (
    EngineeringMemoryCard,
    EngineeringMemoryDetail,
    EngineeringMemoryListResponse,
    EngineeringMemoryMetrics,
    MemoryContradictionRecord,
    OutcomeImpactStatus,
    UncertaintyFlag,
)
from packages.common_models.intelligence_environment import (
    IntelligenceExperienceMode,
    MemoryValidationState,
)

# L3-verified ENVIOR capabilities reused by UI-17 (reuse-first; never rebuilt).
L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Isolated container blueprint for memory verification & lifecycle benchmarks",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Structured Pydantic v2 contracts for memory cards, contradictions, and outcome impact",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI Control Plane API subsystem serving /api/v1/ux/engineering-memory",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Notification delivery blueprint for stale-memory & contradiction review alerts",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Agent provenance & actor attribution for memory creation and outcome feedback",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Semantic engineering memory retrieval & cross-project similarity metadata",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Feature-flag & progressive disclosure gating across Guided/Builder/Expert modes",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Cost-saved & rework-avoided outcome telemetry attribution across projects",
    },
}

DEFAULT_STALE_DAYS = 90
LOW_CONFIDENCE_THRESHOLD = 0.6


def _parse_iso(value: str | datetime | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    text = str(value).strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    except ValueError:
        return None


def _iso_str(value: str | datetime | None) -> str | None:
    dt = _parse_iso(value)
    return dt.isoformat() if dt is not None else None


def _compute_staleness(
    *,
    recorded_at: datetime | None,
    revalidated_at: datetime | None,
    expires_at: datetime | None,
    stale_days: int = DEFAULT_STALE_DAYS,
    now: datetime | None = None,
) -> tuple[bool, str | None, bool]:
    """Return (is_stale, staleness_reason, is_expired)."""
    ref_now = now or datetime.now(UTC)
    if expires_at is not None and expires_at <= ref_now:
        return True, f"Expired on {expires_at.date().isoformat()}", True
    checked = revalidated_at or recorded_at
    if checked is not None and checked < (ref_now - timedelta(days=stale_days)):
        age_days = (ref_now - checked).days
        return True, f"Not revalidated in {age_days} days (threshold: {stale_days}d)", False
    return False, None, False


def _compute_uncertainty_and_caution(
    *,
    validation_state: MemoryValidationState,
    confidence: float,
    supporting_evidence: list[str],
    outcome_links: list[str],
    contradictions: list[MemoryContradictionRecord],
    is_stale: bool,
    is_expired: bool,
) -> tuple[list[UncertaintyFlag], str]:
    flags: list[UncertaintyFlag] = []
    if validation_state != MemoryValidationState.VERIFIED:
        flags.append("unverified")
    if confidence < LOW_CONFIDENCE_THRESHOLD:
        flags.append("low_confidence")
    if not supporting_evidence:
        flags.append("missing_evidence")
    if contradictions or validation_state == MemoryValidationState.CONTRADICTED:
        flags.append("contradicted")
    if is_stale:
        flags.append("stale")
    if is_expired:
        flags.append("expired")
    if not outcome_links:
        flags.append("no_outcome_verification")

    if "contradicted" in flags:
        caution = (
            "Conflicting evidence recorded: inspect counterexamples before applying this lesson."
        )
    elif "expired" in flags or "stale" in flags:
        caution = "Stale or expired memory: revalidate against current codebase and runtime before relying on it."
    elif "missing_evidence" in flags or "low_confidence" in flags:
        caution = "Low-confidence or evidence-thin lesson: treat as a hypothesis rather than established truth."
    elif validation_state == MemoryValidationState.PROPOSED:
        caution = "Proposed lesson awaiting outcome verification; confirm applicability to your project context."
    else:
        caution = (
            "Evidence-backed memory, still bounded by its recorded context and known limitations."
        )
    return flags, caution


def _resolve_outcome_impact(
    feedback_list: list[OutcomeFeedback],
    changed_override: bool | None = None,
) -> tuple[bool | None, OutcomeImpactStatus, int, float]:
    rework = sum(f.rework_avoided for f in feedback_list)
    cost = round(sum(f.cost_saved_usd for f in feedback_list), 4)
    if feedback_list:
        any_helped = any(f.helped for f in feedback_list)
        status: OutcomeImpactStatus = (
            "changed_outcome_positively" if any_helped else "no_impact_or_negative"
        )
        return any_helped, status, rework, cost
    if changed_override is True:
        return True, "changed_outcome_positively", rework, cost
    if changed_override is False:
        return False, "no_impact_or_negative", rework, cost
    return None, "not_yet_measured", 0, 0.0


def project_db_record_to_detail(
    rec: Any,
    *,
    contradictions: list[MemoryContradictionRecord] | None = None,
    applied_projects: list[str] | None = None,
    outcome_feedback: list[OutcomeFeedback] | None = None,
    known_limitations: list[str] | None = None,
    context_notes: str = "",
    source_project_id: str = "",
    source_run_id: str = "",
    source_commit: str = "",
    stale_days: int = DEFAULT_STALE_DAYS,
    now: datetime | None = None,
) -> EngineeringMemoryDetail:
    """Project a Control Plane `EngineeringMemoryRecord` ORM row into `EngineeringMemoryDetail`."""
    evidence = json.loads(getattr(rec, "evidence_refs_json", "[]") or "[]")
    outcomes = json.loads(getattr(rec, "outcome_links_json", "[]") or "[]")
    recorded_dt = _parse_iso(getattr(rec, "created_at", None))
    revalidated_dt = _parse_iso(getattr(rec, "revalidated_at", None))
    expires_dt = _parse_iso(getattr(rec, "expires_at", None))
    is_stale, staleness_reason, is_expired = _compute_staleness(
        recorded_at=recorded_dt,
        revalidated_at=revalidated_dt,
        expires_at=expires_dt,
        stale_days=stale_days,
        now=now,
    )

    contradiction_list = list(contradictions or [])
    raw_status = str(getattr(rec, "status", "ACTIVE") or "ACTIVE").upper()
    reviewed = bool(getattr(rec, "reviewed", False))

    if raw_status == "CONTRADICTED" or contradiction_list:
        validation_state = MemoryValidationState.CONTRADICTED
    elif raw_status == "ARCHIVED":
        validation_state = MemoryValidationState.ARCHIVED
    elif is_stale:
        validation_state = MemoryValidationState.STALE
    elif reviewed and evidence:
        validation_state = MemoryValidationState.VERIFIED
    else:
        validation_state = MemoryValidationState.PROPOSED

    confidence = float(getattr(rec, "confidence", 0.5))
    flags, caution = _compute_uncertainty_and_caution(
        validation_state=validation_state,
        confidence=confidence,
        supporting_evidence=evidence,
        outcome_links=outcomes,
        contradictions=contradiction_list,
        is_stale=is_stale,
        is_expired=is_expired,
    )

    feedback_list = list(outcome_feedback or [])
    changed, impact_status, rework, cost = _resolve_outcome_impact(feedback_list)

    scope_val = str(getattr(rec, "scope", "shared") or "shared")
    if scope_val not in {"shared", "private_project", "private_user"}:
        scope_val = "shared"

    limitations = list(known_limitations or [])
    if not evidence:
        limitations.append("No linked evidence references recorded yet.")
    if not outcomes:
        limitations.append("Not yet linked to a verified downstream outcome.")

    return EngineeringMemoryDetail(
        memory_id=str(rec.id),
        title=str(rec.title),
        statement=str(rec.summary),
        category=str(getattr(rec, "category", "engineering") or "engineering"),
        memory_type=str(getattr(rec, "memory_type", "engineering_lesson") or "engineering_lesson"),
        scope=scope_val,  # type: ignore[arg-type]
        reusability="context_specific" if source_project_id else "general",
        context_and_applicability=context_notes
        or f"Category: {getattr(rec, 'category', 'engineering')} · Scope: {scope_val}",
        applicable_conditions=[f"category={getattr(rec, 'category', 'engineering')}"],
        source_project_id=source_project_id,
        source_run_id=source_run_id,
        source_commit=source_commit,
        source_actor=str(getattr(rec, "source", "agent") or "agent"),
        supporting_evidence=evidence,
        outcome_links=outcomes,
        confidence=confidence,
        validation_state=validation_state,
        contradictions=contradiction_list,
        known_limitations=limitations,
        applied_in_projects=sorted(set(applied_projects or [])),
        changed_future_decision=changed,
        outcome_impact_status=impact_status,
        rework_avoided_total=rework,
        cost_saved_usd_total=cost,
        version="v1",
        recorded_at=_iso_str(recorded_dt) or datetime.now(UTC).isoformat(),
        revalidated_at=_iso_str(revalidated_dt),
        expires_at=_iso_str(expires_dt),
        is_stale=is_stale,
        staleness_reason=staleness_reason,
        uncertainty_flags=flags,
        caution_notice=caution,
        outcome_feedback=feedback_list,
        history_events=[
            {
                "timestamp": _iso_str(recorded_dt) or datetime.now(UTC).isoformat(),
                "event_type": "created",
                "actor": str(getattr(rec, "source", "agent") or "agent"),
                "reason": "Persisted in Control Plane engineering_memory table",
            }
        ],
        typed_payload={},
        source_store="control_plane_db",
    )


def project_lifecycle_entry_to_detail(
    entry: MemoryEntry,
    *,
    contradictions: list[MemoryContradictionRecord] | None = None,
    applied_projects: list[str] | None = None,
    stale_days: int = DEFAULT_STALE_DAYS,
    now: datetime | None = None,
) -> EngineeringMemoryDetail:
    """Project a `MemoryEntry` from `EngineeringMemoryLifecycle` into `EngineeringMemoryDetail`."""
    recorded_dt = _parse_iso(entry.created_at)
    revalidated_dt = _parse_iso(entry.revalidated_at)
    expires_dt = _parse_iso(entry.expires_at)
    is_stale, staleness_reason, is_expired = _compute_staleness(
        recorded_at=recorded_dt,
        revalidated_at=revalidated_dt,
        expires_at=expires_dt,
        stale_days=stale_days,
        now=now,
    )

    contradiction_list = list(contradictions or [])
    if entry.status == "contradicted" or contradiction_list:
        validation_state = MemoryValidationState.CONTRADICTED
    elif entry.status in {"archived", "consolidated"}:
        validation_state = MemoryValidationState.ARCHIVED
    elif entry.status == "expired" or is_stale:
        validation_state = MemoryValidationState.STALE
    elif entry.verified and entry.evidence_refs:
        validation_state = MemoryValidationState.VERIFIED
    else:
        validation_state = MemoryValidationState.PROPOSED

    flags, caution = _compute_uncertainty_and_caution(
        validation_state=validation_state,
        confidence=entry.confidence,
        supporting_evidence=entry.evidence_refs,
        outcome_links=entry.outcome_links,
        contradictions=contradiction_list,
        is_stale=is_stale,
        is_expired=is_expired,
    )

    changed, impact_status, rework, cost = _resolve_outcome_impact(entry.feedback_history)
    projects = set(applied_projects or [])
    if entry.provenance.project_id:
        projects.add(entry.provenance.project_id)

    context_parts = [f"Reusability: {entry.reusability}"]
    if entry.applicable_conditions:
        context_parts.append("Conditions: " + "; ".join(entry.applicable_conditions))

    return EngineeringMemoryDetail(
        memory_id=entry.memory_id,
        title=entry.subject,
        statement=entry.summary,
        category=entry.memory_type,
        memory_type=entry.memory_type,
        scope=entry.scope,
        reusability=entry.reusability,
        context_and_applicability=" · ".join(context_parts),
        applicable_conditions=list(entry.applicable_conditions),
        source_project_id=entry.provenance.project_id or "",
        source_run_id=entry.provenance.run_id or "",
        source_commit=entry.provenance.commit_sha or "",
        source_actor=entry.provenance.actor,
        supporting_evidence=list(entry.evidence_refs),
        outcome_links=list(entry.outcome_links),
        confidence=entry.confidence,
        validation_state=validation_state,
        contradictions=contradiction_list,
        known_limitations=list(entry.known_failure_conditions),
        applied_in_projects=sorted(projects),
        changed_future_decision=changed,
        outcome_impact_status=impact_status,
        rework_avoided_total=rework,
        cost_saved_usd_total=cost,
        version=f"v{entry.version}",
        recorded_at=entry.created_at,
        revalidated_at=entry.revalidated_at,
        expires_at=entry.expires_at,
        is_stale=is_stale,
        staleness_reason=staleness_reason,
        uncertainty_flags=flags,
        caution_notice=caution,
        outcome_feedback=list(entry.feedback_history),
        history_events=[ev.model_dump() for ev in entry.history],
        typed_payload=dict(entry.typed_payload),
        source_store="lifecycle_store",
    )


def compute_memory_metrics(entries: list[EngineeringMemoryCard]) -> EngineeringMemoryMetrics:
    """Compute truthful aggregate counts across Engineering Memory entries."""
    return EngineeringMemoryMetrics(
        total_entries=len(entries),
        verified_entries=sum(
            1 for e in entries if e.validation_state == MemoryValidationState.VERIFIED
        ),
        proposed_entries=sum(
            1 for e in entries if e.validation_state == MemoryValidationState.PROPOSED
        ),
        contradicted_entries=sum(
            1 for e in entries if e.validation_state == MemoryValidationState.CONTRADICTED
        ),
        stale_entries=sum(
            1 for e in entries if e.validation_state == MemoryValidationState.STALE or e.is_stale
        ),
        archived_entries=sum(
            1 for e in entries if e.validation_state == MemoryValidationState.ARCHIVED
        ),
        changed_outcome_entries=sum(1 for e in entries if e.changed_future_decision is True),
        missing_evidence_entries=sum(1 for e in entries if not e.supporting_evidence),
        total_rework_avoided=sum(e.rework_avoided_total for e in entries),
        total_cost_saved_usd=round(sum(e.cost_saved_usd_total for e in entries), 4),
    )


def filter_memory_entries(
    entries: list[EngineeringMemoryDetail],
    *,
    q: str = "",
    validation_state: MemoryValidationState | None = None,
    category: str = "",
    memory_type: str = "",
    project_id: str | None = None,
    only_conflicted_or_stale: bool = False,
    changed_outcome_only: bool = False,
    include_private: bool = False,
    mode: IntelligenceExperienceMode = IntelligenceExperienceMode.BUILDER,
) -> EngineeringMemoryListResponse:
    """Filter Engineering Memory entries while preserving truthful counts."""
    needle = q.strip().lower()
    cat_filter = category.strip().lower()
    type_filter = memory_type.strip().lower()

    matched: list[EngineeringMemoryCard] = []
    for item in entries:
        if not include_private and item.scope != "shared":
            continue
        if validation_state is not None and item.validation_state != validation_state:
            continue
        if cat_filter and item.category.lower() != cat_filter:
            continue
        if type_filter and item.memory_type.lower() != type_filter:
            continue
        if (
            project_id
            and item.source_project_id != project_id
            and project_id not in item.applied_in_projects
        ):
            continue
        if only_conflicted_or_stale and not (
            item.validation_state
            in {MemoryValidationState.CONTRADICTED, MemoryValidationState.STALE}
            or item.is_stale
            or bool(item.contradictions)
        ):
            continue
        if changed_outcome_only and item.changed_future_decision is not True:
            continue
        if needle:
            haystack = " ".join(
                [
                    item.memory_id,
                    item.title,
                    item.statement,
                    item.context_and_applicability,
                    item.source_project_id,
                    " ".join(item.supporting_evidence),
                    " ".join(item.known_limitations),
                    " ".join(c.counterexample for c in item.contradictions),
                ]
            ).lower()
            if needle not in haystack:
                continue
        matched.append(EngineeringMemoryCard.model_validate(item.model_dump()))

    return EngineeringMemoryListResponse(
        query=q,
        mode=mode,
        project_id=project_id,
        total_matching=len(matched),
        metrics=compute_memory_metrics(matched),
        entries=matched,
        reused_l3_capabilities=L3_VERIFIED_CAPABILITIES,
    )


def _state_badge_class(state: MemoryValidationState) -> str:
    return {
        MemoryValidationState.VERIFIED: "badge-verified",
        MemoryValidationState.PROPOSED: "badge-proposed",
        MemoryValidationState.CONTRADICTED: "badge-contradicted",
        MemoryValidationState.STALE: "badge-stale",
        MemoryValidationState.ARCHIVED: "badge-archived",
    }[state]


def _state_label(state: MemoryValidationState) -> str:
    return {
        MemoryValidationState.VERIFIED: "Verified",
        MemoryValidationState.PROPOSED: "Proposed (Unverified)",
        MemoryValidationState.CONTRADICTED: "Contradicted",
        MemoryValidationState.STALE: "Stale / Needs Revalidation",
        MemoryValidationState.ARCHIVED: "Archived",
    }[state]


def render_engineering_memory_html(
    listing: EngineeringMemoryListResponse,
    selected: EngineeringMemoryDetail | None = None,
) -> str:
    """Render the dark-first, WCAG-accessible Stitch Canvas HTML for UI-17 Engineering Memory."""
    m = listing.metrics
    cards_html: list[str] = []
    for item in listing.entries:
        badge_cls = _state_badge_class(item.validation_state)
        badge_text = _state_label(item.validation_state)
        flags_html = "".join(
            f'<span class="flag-chip">{escape(flag.replace("_", " "))}</span>'
            for flag in item.uncertainty_flags
        )
        contradiction_html = ""
        if item.contradictions:
            contradiction_html = (
                f'<div class="conflict-callout" role="note">'
                f"<strong>{len(item.contradictions)} contradiction(s) recorded:</strong> "
                f"{escape(item.contradictions[0].counterexample)}"
                f"</div>"
            )
        stale_html = ""
        if item.is_stale and item.staleness_reason:
            stale_html = (
                f'<div class="stale-callout" role="note">'
                f"<strong>Stale warning:</strong> {escape(item.staleness_reason)}"
                f"</div>"
            )
        outcome_label = (
            "Changed future decision"
            if item.changed_future_decision is True
            else (
                "No positive impact recorded"
                if item.changed_future_decision is False
                else "Outcome impact not yet measured"
            )
        )
        cards_html.append(
            f"""
            <article class="memory-card" data-memory-id="{escape(item.memory_id)}" data-state="{escape(item.validation_state.value)}">
              <div class="card-header">
                <div>
                  <h3 class="card-title">{escape(item.title)}</h3>
                  <div class="mono meta-line">
                    {escape(item.memory_id)} · {escape(item.version)} · {escape(item.category)} · conf {item.confidence:.2f}
                  </div>
                </div>
                <span class="badge {badge_cls}" role="status">{escape(badge_text)}</span>
              </div>
              <p class="statement">{escape(item.statement)}</p>
              <p class="caution-line">{escape(item.caution_notice)}</p>
              {contradiction_html}
              {stale_html}
              <div class="kv-grid">
                <div><span class="kv-label">Context</span><span>{escape(item.context_and_applicability or "General")}</span></div>
                <div><span class="kv-label">Source</span><span class="mono">{escape(item.source_project_id or "cross-project")} / {escape(item.source_run_id or "n/a")}</span></div>
                <div><span class="kv-label">Evidence</span><span class="mono">{len(item.supporting_evidence)} ref(s)</span></div>
                <div><span class="kv-label">Outcome Impact</span><span>{escape(outcome_label)}</span></div>
              </div>
              <div class="flags-row">{flags_html}</div>
              <div class="card-footer">
                <span class="mono">Applied in {len(item.applied_in_projects)} project(s) · {escape(item.recorded_at[:10])}</span>
                <a class="inspect-link" href="/api/v1/ux/engineering-memory/ui?selected_id={escape(item.memory_id)}">Inspect</a>
              </div>
            </article>
            """
        )

    if not cards_html:
        cards_html.append(
            '<div class="empty-state" role="status">No engineering memory entries match the current filters.</div>'
        )

    inspector_html = '<div class="empty-state">Select a memory entry to inspect evidence, contradictions, limitations, and version history.</div>'
    if selected is not None:
        ev_items = (
            "".join(f"<li class='mono'>{escape(ref)}</li>" for ref in selected.supporting_evidence)
            or "<li>None recorded</li>"
        )
        lim_items = (
            "".join(f"<li>{escape(lim)}</li>" for lim in selected.known_limitations)
            or "<li>None recorded</li>"
        )
        proj_items = (
            "".join(f"<li class='mono'>{escape(p)}</li>" for p in selected.applied_in_projects)
            or "<li>Not yet applied in downstream projects</li>"
        )
        contra_items = (
            "".join(
                f"<li><strong>{escape(c.actor)}</strong> ({escape(c.recorded_at[:10])}): {escape(c.counterexample)}"
                + (
                    f" <span class='mono'>[{escape(c.evidence_ref)}]</span>"
                    if c.evidence_ref
                    else ""
                )
                + "</li>"
                for c in selected.contradictions
            )
            or "<li>No contradictions recorded yet.</li>"
        )
        inspector_html = f"""
        <div class="inspector-content" data-selected-id="{escape(selected.memory_id)}">
          <div class="card-header">
            <h3>{escape(selected.title)}</h3>
            <span class="badge {_state_badge_class(selected.validation_state)}" role="status">{escape(_state_label(selected.validation_state))}</span>
          </div>
          <p class="statement">{escape(selected.statement)}</p>
          <p class="caution-line">{escape(selected.caution_notice)}</p>
          <div class="inspector-section">
            <h4>Provenance &amp; Version</h4>
            <div class="mono meta-line">
              ID: {escape(selected.memory_id)} · Version: {escape(selected.version)} · Recorded: {escape(selected.recorded_at)}<br/>
              Source Project: {escape(selected.source_project_id or "n/a")} · Run: {escape(selected.source_run_id or "n/a")} · Actor: {escape(selected.source_actor)}
            </div>
          </div>
          <div class="inspector-section">
            <h4>Supporting Evidence ({len(selected.supporting_evidence)})</h4>
            <ul>{ev_items}</ul>
          </div>
          <div class="inspector-section">
            <h4>Contradictions &amp; Counterexamples ({len(selected.contradictions)})</h4>
            <ul>{contra_items}</ul>
          </div>
          <div class="inspector-section">
            <h4>Known Limitations</h4>
            <ul>{lim_items}</ul>
          </div>
          <div class="inspector-section">
            <h4>Applied Projects &amp; Decision Impact</h4>
            <div class="mono meta-line">
              Outcome: {escape(selected.outcome_impact_status)} · Rework avoided: {selected.rework_avoided_total} · Cost saved: ${selected.cost_saved_usd_total:.2f}
            </div>
            <ul>{proj_items}</ul>
          </div>
        </div>
        """

    return f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>ENVIOR — UI-17 Engineering Memory</title>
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
      --font-sans: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      --font-mono: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 24px;
      background: var(--bg-canvas);
      color: var(--text-primary);
      font-family: var(--font-sans);
      line-height: 1.5;
    }}
    .shell {{ max-width: 1280px; margin: 0 auto; display: flex; flex-direction: column; gap: 16px; }}
    .topbar {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: 12px;
      padding: 18px 20px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 12px;
    }}
    .topbar h1 {{ margin: 0; font-size: 18px; font-weight: 600; }}
    .subtitle {{ color: var(--text-secondary); font-size: 13px; margin: 4px 0 0; }}
    .epistemic-banner {{
      background: rgba(217, 119, 6, 0.12);
      border: 1px solid rgba(217, 119, 6, 0.35);
      border-radius: 10px;
      padding: 12px 16px;
      font-size: 13px;
      color: var(--text-primary);
    }}
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
      gap: 12px;
    }}
    .kpi-tile {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: 10px;
      padding: 14px 16px;
    }}
    .kpi-label {{ font-size: 11px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--text-secondary); }}
    .kpi-value {{ font-family: var(--font-mono); font-size: 20px; font-weight: 600; margin-top: 4px; }}
    .workspace-grid {{
      display: grid;
      grid-template-columns: minmax(0, 1.35fr) minmax(300px, 0.9fr);
      gap: 16px;
    }}
    @media (max-width: 960px) {{
      .workspace-grid {{ grid-template-columns: 1fr; }}
    }}
    .list-col {{ display: flex; flex-direction: column; gap: 12px; }}
    .memory-card, .inspector-panel {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: 12px;
      padding: 18px;
    }}
    .card-header {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; }}
    .card-title {{ margin: 0; font-size: 15px; font-weight: 600; }}
    .mono {{ font-family: var(--font-mono); font-size: 12px; }}
    .meta-line {{ color: var(--text-secondary); margin-top: 4px; }}
    .statement {{ margin: 10px 0 6px; font-size: 13.5px; color: var(--text-primary); }}
    .caution-line {{ margin: 0 0 10px; font-size: 12px; color: var(--text-secondary); }}
    .conflict-callout {{
      background: rgba(244, 63, 94, 0.14);
      border-left: 3px solid var(--rose);
      border-radius: 6px;
      padding: 8px 10px;
      font-size: 12.5px;
      margin-bottom: 8px;
    }}
    .stale-callout {{
      background: rgba(217, 119, 6, 0.14);
      border-left: 3px solid var(--amber);
      border-radius: 6px;
      padding: 8px 10px;
      font-size: 12.5px;
      margin-bottom: 8px;
    }}
    .kv-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
      gap: 8px;
      background: var(--bg-elevated);
      border-radius: 8px;
      padding: 10px 12px;
      font-size: 12.5px;
    }}
    .kv-label {{ display: block; font-size: 10.5px; text-transform: uppercase; color: var(--text-secondary); }}
    .flags-row {{ display: flex; flex-wrap: wrap; gap: 6px; margin-top: 10px; }}
    .flag-chip {{
      background: var(--bg-elevated);
      border: 1px solid var(--border-strong);
      border-radius: 999px;
      padding: 2px 8px;
      font-size: 11px;
      color: var(--text-secondary);
    }}
    .card-footer {{
      margin-top: 12px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      color: var(--text-secondary);
    }}
    .inspect-link {{
      background: var(--accent);
      color: #ffffff;
      text-decoration: none;
      padding: 6px 12px;
      border-radius: 8px;
      font-size: 12px;
      font-weight: 500;
    }}
    .inspect-link:hover {{ background: var(--accent-hover); }}
    .inspect-link:focus-visible {{ outline: 2px solid var(--sky); outline-offset: 2px; }}
    .badge {{
      display: inline-block;
      padding: 3px 10px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 600;
      white-space: nowrap;
    }}
    .badge-verified {{ background: rgba(16, 185, 129, 0.16); color: var(--emerald); border: 1px solid rgba(16, 185, 129, 0.35); }}
    .badge-proposed {{ background: rgba(6, 182, 212, 0.16); color: var(--sky); border: 1px solid rgba(6, 182, 212, 0.35); }}
    .badge-contradicted {{ background: rgba(244, 63, 94, 0.16); color: var(--rose); border: 1px solid rgba(244, 63, 94, 0.35); }}
    .badge-stale {{ background: rgba(217, 119, 6, 0.16); color: var(--amber); border: 1px solid rgba(217, 119, 6, 0.35); }}
    .badge-archived {{ background: var(--bg-elevated); color: var(--text-muted); border: 1px solid var(--border-subtle); }}
    .inspector-section {{ margin-top: 14px; border-top: 1px solid var(--border-subtle); padding-top: 12px; }}
    .inspector-section h4 {{ margin: 0 0 6px; font-size: 12.5px; text-transform: uppercase; color: var(--text-secondary); }}
    .inspector-section ul {{ margin: 0; padding-left: 18px; font-size: 12.5px; }}
    .empty-state {{ color: var(--text-secondary); font-size: 13px; padding: 16px; text-align: center; }}
  </style>
</head>
<body>
  <main class="shell">
    <header class="topbar">
      <div>
        <h1>Engineering Memory (UI-17)</h1>
        <p class="subtitle">Evidence-backed engineering lessons with explicit uncertainty, contradictions, staleness, and outcome impact.</p>
      </div>
      <div class="mono">Mode: {escape(listing.mode.value)} · Matching: {listing.total_matching}</div>
    </header>
    <div class="epistemic-banner" role="note">
      <strong>Epistemic Notice:</strong> Engineering memory is not unquestionable truth. Every lesson is scoped to its source context, supporting evidence, known limitations, and recorded contradictions.
    </div>
    <section class="kpi-grid" aria-label="Engineering Memory Summary">
      <div class="kpi-tile"><div class="kpi-label">Total Memories</div><div class="kpi-value">{m.total_entries}</div></div>
      <div class="kpi-tile"><div class="kpi-label">Verified</div><div class="kpi-value">{m.verified_entries}</div></div>
      <div class="kpi-tile"><div class="kpi-label">Contradicted</div><div class="kpi-value">{m.contradicted_entries}</div></div>
      <div class="kpi-tile"><div class="kpi-label">Stale / Expired</div><div class="kpi-value">{m.stale_entries}</div></div>
      <div class="kpi-tile"><div class="kpi-label">Changed Outcomes</div><div class="kpi-value">{m.changed_outcome_entries}</div></div>
    </section>
    <section class="workspace-grid">
      <div class="list-col">{"".join(cards_html)}</div>
      <aside class="inspector-panel" aria-label="Memory Inspector">{inspector_html}</aside>
    </section>
  </main>
</body>
</html>"""
