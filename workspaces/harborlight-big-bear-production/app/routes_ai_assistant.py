"""FastAPI API routes and operational UI for Harborlight Big Bear AI Assistant (PR 1.13 / Roadmap 7.1)."""

from __future__ import annotations

from html import escape
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.ai_assistant import (
    AIAdvisoryResponse,
    AIAuditEvent,
    AIAuthorizationError,
    AIRole,
    HumanConfirmationProposal,
    ProhibitedAIActionError,
    ai_assistant_service,
)

router = APIRouter(prefix="/api/v1/ai", tags=["ai-assistant"])
ui_router = APIRouter(tags=["ai-assistant-ui"])


class AIConfigUpdateRequest(BaseModel):
    ai_enabled: bool
    external_ai_approved: bool = False


class ExtractIntakeRequest(BaseModel):
    actor_id: str = Field(..., min_length=1)
    actor_role: AIRole = AIRole.STAFF
    tenant_id: str = Field(default="big-bear", min_length=1)
    raw_notes: str = Field(..., min_length=1)


class CaseSummaryRequest(BaseModel):
    actor_id: str = Field(..., min_length=1)
    actor_role: AIRole = AIRole.STAFF
    tenant_id: str = Field(default="big-bear", min_length=1)
    case_id: str = Field(..., min_length=1)
    additional_notes: str = ""


class ResourceMatchRequest(BaseModel):
    actor_id: str = Field(..., min_length=1)
    actor_role: AIRole = AIRole.STAFF
    tenant_id: str = Field(default="big-bear", min_length=1)
    case_id: str = Field(..., min_length=1)


class OperationalBriefRequest(BaseModel):
    actor_id: str = Field(..., min_length=1)
    actor_role: AIRole = AIRole.STAFF
    tenant_id: str = Field(default="big-bear", min_length=1)


class AutonomousActionAttemptRequest(BaseModel):
    actor_id: str = Field(..., min_length=1)
    actor_role: AIRole = AIRole.STAFF
    tenant_id: str = Field(default="big-bear", min_length=1)
    requested_action: str = Field(..., min_length=1)


class ProposalDecisionRequest(BaseModel):
    actor_id: str = Field(..., min_length=1)
    actor_role: AIRole = AIRole.STAFF
    tenant_id: str = Field(default="big-bear", min_length=1)
    decision: Literal["confirm", "reject"]
    reason: str = ""


@router.get("/status")
def get_ai_status() -> dict[str, object]:
    return {
        "ai_enabled": ai_assistant_service.ai_enabled,
        "external_ai_approved": ai_assistant_service.external_ai_approved,
        "advisory_only": True,
        "requires_human_confirmation": True,
        "model": ai_assistant_service.model_name if ai_assistant_service.ai_enabled else None,
        "pending_proposals": sum(
            1 for p in ai_assistant_service.proposals.values() if p.status == "pending_confirmation"
        ),
        "audit_events": len(ai_assistant_service.audit_log),
    }


@router.post("/config")
def update_ai_config(payload: AIConfigUpdateRequest) -> dict[str, object]:
    ai_assistant_service.ai_enabled = payload.ai_enabled
    ai_assistant_service.external_ai_approved = payload.external_ai_approved
    return get_ai_status()


@router.post("/extract", response_model=AIAdvisoryResponse)
def extract_intake(payload: ExtractIntakeRequest) -> AIAdvisoryResponse:
    try:
        return ai_assistant_service.extract_intake(
            actor_id=payload.actor_id,
            actor_role=payload.actor_role,
            tenant_id=payload.tenant_id,
            raw_notes=payload.raw_notes,
        )
    except AIAuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/case-summary", response_model=AIAdvisoryResponse)
def summarize_case(payload: CaseSummaryRequest) -> AIAdvisoryResponse:
    try:
        return ai_assistant_service.summarize_case(
            actor_id=payload.actor_id,
            actor_role=payload.actor_role,
            tenant_id=payload.tenant_id,
            case_id=payload.case_id,
            additional_notes=payload.additional_notes,
        )
    except AIAuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/resource-match", response_model=AIAdvisoryResponse)
def match_resources(payload: ResourceMatchRequest) -> AIAdvisoryResponse:
    try:
        return ai_assistant_service.match_resources(
            actor_id=payload.actor_id,
            actor_role=payload.actor_role,
            tenant_id=payload.tenant_id,
            case_id=payload.case_id,
        )
    except AIAuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/operational-brief", response_model=AIAdvisoryResponse)
def draft_operational_brief(payload: OperationalBriefRequest) -> AIAdvisoryResponse:
    try:
        return ai_assistant_service.draft_operational_brief(
            actor_id=payload.actor_id,
            actor_role=payload.actor_role,
            tenant_id=payload.tenant_id,
        )
    except AIAuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/execute-action")
def attempt_autonomous_action(payload: AutonomousActionAttemptRequest) -> dict[str, str]:
    """Boundary endpoint proving prohibited autonomous AI actions are always blocked."""
    try:
        ai_assistant_service.block_autonomous_action(
            actor_id=payload.actor_id,
            actor_role=payload.actor_role,
            tenant_id=payload.tenant_id,
            requested_action=payload.requested_action,
        )
    except ProhibitedAIActionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {
        "status": "advisory_only",
        "detail": "No autonomous mutation executed; human confirmation workflow is required.",
    }


@router.get("/proposals", response_model=list[HumanConfirmationProposal])
def list_proposals(tenant_id: str = Query(default="big-bear")) -> list[HumanConfirmationProposal]:
    return [p for p in ai_assistant_service.proposals.values() if p.tenant_id == tenant_id]


@router.post("/proposals/{proposal_id}/decide", response_model=HumanConfirmationProposal)
def decide_proposal(proposal_id: str, payload: ProposalDecisionRequest) -> HumanConfirmationProposal:
    try:
        return ai_assistant_service.decide_proposal(
            proposal_id=proposal_id,
            actor_id=payload.actor_id,
            actor_role=payload.actor_role,
            tenant_id=payload.tenant_id,
            confirm=(payload.decision == "confirm"),
            reason=payload.reason,
        )
    except AIAuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/audit", response_model=list[AIAuditEvent])
def get_audit_log(tenant_id: str = Query(default="big-bear")) -> list[AIAuditEvent]:
    return [e for e in ai_assistant_service.audit_log if e.tenant_id == tenant_id]


@ui_router.get("/ui/ai-assistant", response_class=HTMLResponse)
def ai_assistant_ui(tenant_id: str = Query(default="big-bear")) -> HTMLResponse:
    brief = ai_assistant_service.draft_operational_brief(
        actor_id="ui-staff-viewer",
        actor_role=AIRole.STAFF,
        tenant_id=tenant_id,
    )
    proposals = [p for p in ai_assistant_service.proposals.values() if p.tenant_id == tenant_id]
    recent_audit = [e for e in ai_assistant_service.audit_log if e.tenant_id == tenant_id][-8:]

    mode_badge = (
        '<span class="badge badge-ok">Advisory AI Enabled (Grounded)</span>'
        if ai_assistant_service.ai_enabled
        else '<span class="badge badge-warn">AI-Off Mode (Deterministic Fallback)</span>'
    )
    privacy_badge = (
        '<span class="badge badge-warn">External AI Approved (Governed Only)</span>'
        if ai_assistant_service.external_ai_approved
        else '<span class="badge badge-ok">External AI Blocked (Local / Deterministic Only)</span>'
    )

    source_rows = "".join(
        "<tr>"
        f"<td><code>{escape(ref.record_id)}</code></td>"
        f"<td>{escape(ref.record_type)}</td>"
        f"<td>{escape(ref.label)}</td>"
        f"<td>{escape(ref.excerpt)}</td>"
        "</tr>"
        for ref in brief.source_refs
    ) or '<tr><td colspan="4" class="muted">No authorized source records available for this tenant.</td></tr>'

    proposal_rows = "".join(
        "<tr>"
        f"<td><code>{escape(p.proposal_id)}</code></td>"
        f"<td>{escape(p.proposed_action)}</td>"
        f"<td>{escape(p.status)}</td>"
        f"<td>{escape(p.summary)}</td>"
        "</tr>"
        for p in proposals
    ) or '<tr><td colspan="4" class="muted">No pending human-confirmation proposals yet.</td></tr>'

    audit_rows = "".join(
        "<tr>"
        f"<td><code>{escape(e.event_id)}</code></td>"
        f"<td>{escape(e.actor_role)}</td>"
        f"<td>{escape(e.action)}</td>"
        f"<td>{escape(e.outcome)}</td>"
        f"<td>{escape(e.detail)}</td>"
        "</tr>"
        for e in reversed(recent_audit)
    ) or '<tr><td colspan="5" class="muted">No AI audit events recorded yet.</td></tr>'

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Harborlight Big Bear — Advisory AI Assistant (PR 1.13)</title>
  <style>
    :root {{
      --bg: #f6f7f5;
      --surface: #ffffff;
      --border: #d8dfd6;
      --text: #1c241e;
      --muted: #526157;
      --accent: #1f5c3a;
      --accent-soft: #e6f2eb;
      --warn: #9a5b00;
      --warn-soft: #fff5e5;
    }}
    body {{
      margin: 0;
      font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }}
    header {{
      background: var(--accent);
      color: #ffffff;
      padding: 1rem 1.5rem;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 0.75rem;
    }}
    header h1 {{ margin: 0; font-size: 1.25rem; }}
    .container {{
      max-width: 1120px;
      margin: 1.25rem auto;
      padding: 0 1rem 2rem;
      display: grid;
      gap: 1.25rem;
    }}
    .policy-banner {{
      background: var(--warn-soft);
      border: 1px solid var(--warn);
      color: var(--warn);
      border-radius: 6px;
      padding: 0.85rem 1rem;
      font-size: 0.95rem;
    }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
      gap: 1.25rem;
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1.1rem 1.25rem;
    }}
    .card h2 {{ margin: 0 0 0.65rem; font-size: 1.1rem; }}
    .badge {{
      display: inline-block;
      padding: 0.2rem 0.6rem;
      border-radius: 6px;
      font-size: 0.82rem;
      font-weight: 600;
      margin-right: 0.4rem;
    }}
    .badge-ok {{ background: var(--accent-soft); color: var(--accent); }}
    .badge-warn {{ background: var(--warn-soft); color: var(--warn); }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.9rem; }}
    th, td {{ text-align: left; padding: 0.5rem 0.6rem; border-bottom: 1px solid var(--border); }}
    th {{ color: var(--muted); font-weight: 600; }}
    .muted {{ color: var(--muted); }}
  </style>
</head>
<body>
  <header>
    <h1>Harborlight Big Bear Food Pantry</h1>
    <span>PR 1.13 · 7.1 Advisory AI Assistant</span>
  </header>
  <main class="container">
    <section class="policy-banner" role="note">
      <strong>Advisory-Only Policy:</strong> AI cannot autonomously determine eligibility, deny service,
      mutate inventory stock, or send external communications. All outputs are grounded in authorized
      records and require human staff confirmation.
    </section>

    <section class="grid">
      <article class="card">
        <h2>AI Runtime &amp; Privacy Guardrails</h2>
        <p>{mode_badge}</p>
        <p>{privacy_badge}</p>
        <p class="muted">Tenant scope: <code>{escape(tenant_id)}</code> · Prompt-injection defense &amp; PII redaction active.</p>
      </article>
      <article class="card">
        <h2>Operational Brief Draft (Deterministic Grounded)</h2>
        <p>{escape(brief.summary)}</p>
        <p class="muted">Mode: <code>{escape(brief.mode)}</code> · Sources cited: {len(brief.source_refs)}</p>
      </article>
    </section>

    <section class="card">
      <h2>Authorized Grounding Sources ({len(brief.source_refs)})</h2>
      <table>
        <thead><tr><th>Record ID</th><th>Type</th><th>Label</th><th>Excerpt</th></tr></thead>
        <tbody>{source_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Human Confirmation Queue ({len(proposals)})</h2>
      <table>
        <thead><tr><th>Proposal ID</th><th>Action</th><th>Status</th><th>Advisory Summary</th></tr></thead>
        <tbody>{proposal_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Recent AI Audit Log</h2>
      <table>
        <thead><tr><th>Event ID</th><th>Role</th><th>Action</th><th>Outcome</th><th>Detail</th></tr></thead>
        <tbody>{audit_rows}</tbody>
      </table>
    </section>
  </main>
</body>
</html>"""
    return HTMLResponse(content=html)
