"""PR 1.11 — 6.8 Referrals and partner coordination API and UI routes."""

from __future__ import annotations

from html import escape
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.referrals import ReferralStatus, ReferralStore


class PartnerCreateRequest(BaseModel):
    name: str
    services: list[str]
    service_area: str
    hours: str
    contact_name: str
    contact_phone: str
    contact_email: str
    eligibility_notes: str = ""
    requires_consent: bool = True
    actor_id: str = "staff"
    last_verified_at: str | None = None


class PartnerVerifyRequest(BaseModel):
    actor_id: str = "staff"
    notes: str = ""
    verified_at: str | None = None


class ReferralCreateRequest(BaseModel):
    household_id: str
    partner_id: str
    service_requested: str
    actor_id: str = "staff"
    consent_recorded: bool = False
    notes: str = ""
    follow_up_due_at: str | None = None


class ReferralConsentRequest(BaseModel):
    actor_id: str = "staff"
    consent_granted: bool = True


class ReferralSendRequest(BaseModel):
    actor_id: str = "staff"
    follow_up_due_at: str | None = None


class ReferralFollowUpRequest(BaseModel):
    actor_id: str = "staff"
    note: str
    next_due_at: str | None = None


class ReferralOutcomeRequest(BaseModel):
    actor_id: str = "staff"
    status: ReferralStatus
    outcome: str = Field(default="")
    outcome_notes: str = Field(default="")
    service_received_at: str | None = None


def create_referrals_routers(
    store: ReferralStore | None = None,
) -> tuple[APIRouter, APIRouter, ReferralStore]:
    referral_store = store or ReferralStore(seed=True)
    api_router = APIRouter(prefix="/api/v1/referrals", tags=["referrals"])
    ui_router = APIRouter(tags=["referrals-ui"])

    # --- Partner Directory ---

    @api_router.get("/partners")
    def list_partners(
        service: str | None = Query(default=None),
        service_area: str | None = Query(default=None),
        active_only: bool = Query(default=True),
    ) -> dict[str, Any]:
        partners = referral_store.list_partners(
            service=service,
            service_area=service_area,
            active_only=active_only,
        )
        return {"partners": [p.to_dict() for p in partners], "count": len(partners)}

    @api_router.post("/partners", status_code=201)
    def create_partner(payload: PartnerCreateRequest) -> dict[str, Any]:
        try:
            partner = referral_store.create_partner(
                name=payload.name,
                services=payload.services,
                service_area=payload.service_area,
                hours=payload.hours,
                contact_name=payload.contact_name,
                contact_phone=payload.contact_phone,
                contact_email=payload.contact_email,
                eligibility_notes=payload.eligibility_notes,
                requires_consent=payload.requires_consent,
                actor_id=payload.actor_id,
                last_verified_at=payload.last_verified_at,
            )
            return partner.to_dict()
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @api_router.get("/partners/stale")
    def list_stale_partners(stale_days: int = Query(default=90, ge=1)) -> dict[str, Any]:
        reminders = referral_store.list_stale_partners(stale_days=stale_days)
        return {
            "stale_threshold_days": stale_days,
            "reminders": reminders,
            "count": len(reminders),
        }

    @api_router.post("/partners/{partner_id}/verify")
    def verify_partner(partner_id: str, payload: PartnerVerifyRequest) -> dict[str, Any]:
        try:
            partner = referral_store.verify_partner(
                partner_id,
                actor_id=payload.actor_id,
                notes=payload.notes,
                verified_at=payload.verified_at,
            )
            return partner.to_dict()
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    # --- Referrals ---

    @api_router.get("")
    def list_referrals(
        status: ReferralStatus | None = Query(default=None),
        partner_id: str | None = Query(default=None),
        household_id: str | None = Query(default=None),
    ) -> dict[str, Any]:
        items = referral_store.list_referrals(
            status=status,
            partner_id=partner_id,
            household_id=household_id,
        )
        return {"referrals": [r.to_dict() for r in items], "count": len(items)}

    @api_router.post("", status_code=201)
    def create_referral(payload: ReferralCreateRequest) -> dict[str, Any]:
        try:
            ref = referral_store.create_referral(
                household_id=payload.household_id,
                partner_id=payload.partner_id,
                service_requested=payload.service_requested,
                actor_id=payload.actor_id,
                consent_recorded=payload.consent_recorded,
                notes=payload.notes,
                follow_up_due_at=payload.follow_up_due_at,
            )
            return ref.to_dict()
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @api_router.get("/report/summary")
    def referral_report(stale_days: int = Query(default=90, ge=1)) -> dict[str, Any]:
        return referral_store.get_report(stale_days=stale_days)

    @api_router.get("/audit")
    def referral_audit(entity_id: str | None = Query(default=None)) -> dict[str, Any]:
        events = referral_store.list_audit_events(entity_id=entity_id)
        return {"events": [e.to_dict() for e in events], "count": len(events)}

    @api_router.get("/{referral_id}")
    def get_referral(referral_id: str) -> dict[str, Any]:
        try:
            return referral_store.get_referral(referral_id).to_dict()
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @api_router.post("/{referral_id}/consent")
    def record_consent(referral_id: str, payload: ReferralConsentRequest) -> dict[str, Any]:
        try:
            ref = referral_store.record_consent(
                referral_id,
                actor_id=payload.actor_id,
                consent_granted=payload.consent_granted,
            )
            return ref.to_dict()
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @api_router.post("/{referral_id}/send")
    def send_referral(referral_id: str, payload: ReferralSendRequest) -> dict[str, Any]:
        try:
            ref = referral_store.send_referral(
                referral_id,
                actor_id=payload.actor_id,
                follow_up_due_at=payload.follow_up_due_at,
            )
            return ref.to_dict()
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @api_router.post("/{referral_id}/follow-up")
    def record_follow_up(referral_id: str, payload: ReferralFollowUpRequest) -> dict[str, Any]:
        try:
            ref = referral_store.record_follow_up(
                referral_id,
                actor_id=payload.actor_id,
                note=payload.note,
                next_due_at=payload.next_due_at,
            )
            return ref.to_dict()
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @api_router.post("/{referral_id}/outcome")
    def record_outcome(referral_id: str, payload: ReferralOutcomeRequest) -> dict[str, Any]:
        try:
            ref = referral_store.record_outcome(
                referral_id,
                actor_id=payload.actor_id,
                status=payload.status,
                outcome=payload.outcome,
                outcome_notes=payload.outcome_notes,
                service_received_at=payload.service_received_at,
            )
            return ref.to_dict()
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # --- UI View ---

    @ui_router.get("/ui/referrals", response_class=HTMLResponse)
    def referrals_ui() -> HTMLResponse:
        report = referral_store.get_report()
        partners = referral_store.list_partners(active_only=True)
        stale_ids = {r["partner_id"] for r in referral_store.list_stale_partners()}
        referrals = referral_store.list_referrals()

        partner_rows = "".join(
            (
                "<tr>"
                f"<td><strong>{escape(p.name)}</strong><br/><span class='muted'>{escape(p.service_area)}</span></td>"
                f"<td>{escape(', '.join(p.services))}</td>"
                f"<td>{escape(p.hours)}</td>"
                f"<td>{escape(p.contact_name)}<br/><span class='muted'>{escape(p.contact_phone)}</span></td>"
                f"<td><span class='badge {'warn' if p.partner_id in stale_ids else 'ok'}'>"
                f"{'Verification Overdue' if p.partner_id in stale_ids else 'Verified'}</span>"
                f"<br/><span class='muted'>{escape(p.last_verified_at[:10])}</span></td>"
                "</tr>"
            )
            for p in partners
        )

        referral_rows = "".join(
            (
                "<tr>"
                f"<td><code>{escape(r.referral_id)}</code></td>"
                f"<td>{escape(r.household_id)}</td>"
                f"<td>{escape(r.partner_id)}</td>"
                f"<td>{escape(r.service_requested)}</td>"
                f"<td><span class='badge {'ok' if r.status == ReferralStatus.SERVICE_RECEIVED else 'warn'}'>"
                f"{escape(r.status.value)}</span></td>"
                f"<td>{'Yes' if r.consent_recorded else 'Pending'}</td>"
                "</tr>"
            )
            for r in referrals
        ) or "<tr><td colspan='6' class='muted'>No referrals recorded yet.</td></tr>"

        html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>Harborlight Big Bear — Referrals &amp; Partner Coordination (PR 1.11)</title>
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
      color: #fff;
      padding: 1rem 1.5rem;
    }}
    header h1 {{ margin: 0; font-size: 1.25rem; }}
    header p {{ margin: 0.2rem 0 0; font-size: 0.9rem; opacity: 0.9; }}
    main {{ max-width: 1120px; margin: 1.5rem auto; padding: 0 1rem; display: grid; gap: 1.25rem; }}
    .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 1rem; }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1.1rem 1.25rem;
    }}
    .card h2 {{ margin: 0 0 0.75rem; font-size: 1.1rem; }}
    .kpi-value {{ font-size: 1.6rem; font-weight: 700; color: var(--accent); }}
    .kpi-value.warn {{ color: var(--warn); }}
    .callout {{
      background: var(--accent-soft);
      border-left: 4px solid var(--accent);
      border-radius: 6px;
      padding: 0.75rem 1rem;
      font-size: 0.9rem;
    }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.92rem; }}
    th, td {{ text-align: left; padding: 0.6rem; border-bottom: 1px solid var(--border); vertical-align: top; }}
    .muted {{ color: var(--muted); font-size: 0.85rem; }}
    .badge {{ display: inline-block; padding: 0.15rem 0.5rem; border-radius: 6px; font-size: 0.8rem; font-weight: 600; }}
    .badge.ok {{ background: var(--accent-soft); color: var(--accent); }}
    .badge.warn {{ background: var(--warn-soft); color: var(--warn); }}
  </style>
</head>
<body>
  <header>
    <h1>Harborlight Big Bear Food Pantry</h1>
    <p>PR 1.11 &middot; 6.8 Referrals &amp; Partner Coordination</p>
  </header>
  <main>
    <div class="callout">
      <strong>Reporting Boundary:</strong> {escape(report["delivered_service_definition"])}
    </div>
    <section class="kpi-grid">
      <div class="card"><div class="muted">Total Referrals</div><div class="kpi-value">{report["total_referrals"]}</div></div>
      <div class="card"><div class="muted">Referrals Sent</div><div class="kpi-value">{report["referrals_sent_count"]}</div></div>
      <div class="card"><div class="muted">Confirmed Service Received</div><div class="kpi-value">{report["service_received_count"]}</div></div>
      <div class="card"><div class="muted">Stale Directory Reminders</div><div class="kpi-value warn">{report["stale_partners_count"]}</div></div>
    </section>
    <section class="card">
      <h2>Partner Directory &amp; Verification Status</h2>
      <table>
        <thead><tr><th>Partner &amp; Area</th><th>Services</th><th>Hours</th><th>Contact</th><th>Verification</th></tr></thead>
        <tbody>{partner_rows}</tbody>
      </table>
    </section>
    <section class="card">
      <h2>Referral Lifecycle &amp; Follow-Up Queue</h2>
      <table>
        <thead><tr><th>Referral ID</th><th>Household</th><th>Partner</th><th>Service</th><th>Status</th><th>Consent</th></tr></thead>
        <tbody>{referral_rows}</tbody>
      </table>
    </section>
  </main>
</body>
</html>"""
        return HTMLResponse(content=html)

    return api_router, ui_router, referral_store
