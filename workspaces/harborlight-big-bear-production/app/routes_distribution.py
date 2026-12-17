"""FastAPI API routes and UI views for PR 1.9 — 6.6 Distribution and fulfillment."""

from __future__ import annotations

from html import escape
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.distribution import (
    AllocateRequest,
    AppointmentCreate,
    DistributionError,
    DistributionService,
    DistributionSessionCreate,
    DistributionSessionUpdate,
    FulfillmentRequest,
    PackageTemplateCreate,
    RescheduleRequest,
    StockUpsertRequest,
    SubstituteRequest,
    WaitlistCreate,
    WalkInCreate,
    distribution_service,
)


class StaffActionRequest(BaseModel):
    staff_actor: str = Field(default="staff", min_length=1, max_length=64)
    reason: str = ""


def _handle_error(exc: DistributionError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


def create_distribution_routers(
    service: DistributionService | None = None,
) -> tuple[APIRouter, APIRouter]:
    svc = service or distribution_service
    api_router = APIRouter(prefix="/api/v1/distribution", tags=["distribution-fulfillment"])
    ui_router = APIRouter(tags=["distribution-ui"])

    # ---- Stock ----
    @api_router.get("/stock")
    def list_stock() -> dict[str, Any]:
        return {"items": svc.list_stock()}

    @api_router.post("/stock", status_code=201)
    def upsert_stock(payload: StockUpsertRequest) -> dict[str, Any]:
        try:
            return svc.upsert_stock(payload)
        except DistributionError as exc:
            raise _handle_error(exc) from exc

    # ---- Package Templates ----
    @api_router.get("/templates")
    def list_templates(approved_only: bool = Query(default=False)) -> dict[str, Any]:
        return {"templates": [t.model_dump() for t in svc.list_templates(approved_only=approved_only)]}

    @api_router.post("/templates", status_code=201)
    def create_template(payload: PackageTemplateCreate) -> dict[str, Any]:
        try:
            return svc.create_template(payload).model_dump()
        except DistributionError as exc:
            raise _handle_error(exc) from exc

    @api_router.get("/templates/suggest")
    def suggest_templates(household_size: int = Query(ge=1)) -> dict[str, Any]:
        try:
            return {"household_size": household_size, "suggestions": svc.suggest_templates(household_size)}
        except DistributionError as exc:
            raise _handle_error(exc) from exc

    # ---- Sessions ----
    @api_router.get("/sessions")
    def list_sessions() -> dict[str, Any]:
        return {"sessions": svc.list_sessions()}

    @api_router.post("/sessions", status_code=201)
    def create_session(payload: DistributionSessionCreate) -> dict[str, Any]:
        try:
            return svc.create_session(payload).model_dump()
        except DistributionError as exc:
            raise _handle_error(exc) from exc

    @api_router.get("/sessions/{session_id}")
    def get_session(session_id: str) -> dict[str, Any]:
        try:
            return svc.get_session(session_id)
        except DistributionError as exc:
            raise _handle_error(exc) from exc

    @api_router.patch("/sessions/{session_id}")
    def update_session(session_id: str, payload: DistributionSessionUpdate) -> dict[str, Any]:
        try:
            return svc.update_session(session_id, payload)
        except DistributionError as exc:
            raise _handle_error(exc) from exc

    @api_router.get("/sessions/{session_id}/roster")
    def get_session_roster(session_id: str) -> dict[str, Any]:
        try:
            return svc.get_session_roster(session_id)
        except DistributionError as exc:
            raise _handle_error(exc) from exc

    @api_router.get("/sessions/{session_id}/manifest")
    def get_session_manifest(session_id: str) -> dict[str, Any]:
        try:
            return svc.build_session_manifest(session_id)
        except DistributionError as exc:
            raise _handle_error(exc) from exc

    # ---- Waitlist (PR 1.40 — PR 10) ----
    @api_router.post("/sessions/{session_id}/waitlist", status_code=201)
    def add_to_waitlist(session_id: str, payload: WaitlistCreate) -> dict[str, Any]:
        try:
            return svc.add_to_waitlist(session_id, payload).model_dump()
        except DistributionError as exc:
            raise _handle_error(exc) from exc

    @api_router.get("/sessions/{session_id}/waitlist")
    def list_waitlist(session_id: str) -> dict[str, Any]:
        try:
            return {"session_id": session_id, "waitlist": svc.list_waitlist(session_id)}
        except DistributionError as exc:
            raise _handle_error(exc) from exc

    @api_router.post("/sessions/{session_id}/waitlist/{waitlist_id}/promote")
    def promote_waitlist_entry(
        session_id: str,
        waitlist_id: str,
        payload: StaffActionRequest | None = None,
    ) -> dict[str, Any]:
        actor = payload.staff_actor if payload else "staff"
        try:
            return svc.promote_waitlist_entry(session_id, waitlist_id, staff_actor=actor)
        except DistributionError as exc:
            raise _handle_error(exc) from exc

    # ---- Staff Dashboard & Reservation Audit (PR 1.40 — PR 10) ----
    @api_router.get("/dashboard")
    def get_staff_dashboard() -> dict[str, Any]:
        return svc.get_staff_dashboard()

    @api_router.get("/reservations/audit")
    def audit_reservations() -> dict[str, Any]:
        return svc.audit_reservations()

    # ---- Appointments & Walk-ins ----
    @api_router.post("/appointments", status_code=201)
    def create_appointment(payload: AppointmentCreate) -> dict[str, Any]:
        try:
            return svc.create_appointment(payload).model_dump()
        except DistributionError as exc:
            raise _handle_error(exc) from exc

    @api_router.post("/walk-ins", status_code=201)
    def check_in_walk_in(payload: WalkInCreate) -> dict[str, Any]:
        try:
            return svc.check_in_walk_in(payload).model_dump()
        except DistributionError as exc:
            raise _handle_error(exc) from exc

    @api_router.get("/appointments/{appointment_id}")
    def get_appointment(appointment_id: str) -> dict[str, Any]:
        try:
            return svc.get_appointment(appointment_id).model_dump()
        except DistributionError as exc:
            raise _handle_error(exc) from exc

    @api_router.post("/appointments/{appointment_id}/check-in")
    def check_in_appointment(
        appointment_id: str,
        payload: StaffActionRequest | None = None,
    ) -> dict[str, Any]:
        actor = payload.staff_actor if payload else "staff"
        try:
            return svc.check_in_appointment(appointment_id, staff_actor=actor).model_dump()
        except DistributionError as exc:
            raise _handle_error(exc) from exc

    @api_router.post("/appointments/{appointment_id}/reschedule")
    def reschedule_appointment(appointment_id: str, payload: RescheduleRequest) -> dict[str, Any]:
        try:
            return svc.reschedule_appointment(appointment_id, payload).model_dump()
        except DistributionError as exc:
            raise _handle_error(exc) from exc

    @api_router.post("/appointments/{appointment_id}/cancel")
    def cancel_appointment(
        appointment_id: str,
        payload: StaffActionRequest | None = None,
    ) -> dict[str, Any]:
        actor = payload.staff_actor if payload else "staff"
        reason = payload.reason if payload else ""
        try:
            return svc.cancel_appointment(appointment_id, staff_actor=actor, reason=reason).model_dump()
        except DistributionError as exc:
            raise _handle_error(exc) from exc

    @api_router.post("/appointments/{appointment_id}/no-show")
    def mark_no_show(
        appointment_id: str,
        payload: StaffActionRequest | None = None,
    ) -> dict[str, Any]:
        actor = payload.staff_actor if payload else "staff"
        reason = payload.reason if payload else ""
        try:
            return svc.mark_no_show(appointment_id, staff_actor=actor, reason=reason).model_dump()
        except DistributionError as exc:
            raise _handle_error(exc) from exc

    @api_router.post("/appointments/{appointment_id}/allocate")
    def allocate_items(appointment_id: str, payload: AllocateRequest) -> dict[str, Any]:
        try:
            return svc.allocate_items(appointment_id, payload).model_dump()
        except DistributionError as exc:
            raise _handle_error(exc) from exc

    @api_router.post("/appointments/{appointment_id}/substitute")
    def substitute_item(appointment_id: str, payload: SubstituteRequest) -> dict[str, Any]:
        try:
            return svc.substitute_item(appointment_id, payload).model_dump()
        except DistributionError as exc:
            raise _handle_error(exc) from exc

    @api_router.post("/appointments/{appointment_id}/fulfill")
    def complete_fulfillment(appointment_id: str, payload: FulfillmentRequest) -> dict[str, Any]:
        try:
            return svc.complete_fulfillment(appointment_id, payload).model_dump()
        except DistributionError as exc:
            raise _handle_error(exc) from exc

    # ---- UI Views ----
    @ui_router.get("/ui/distribution", response_class=HTMLResponse)
    def distribution_ui() -> HTMLResponse:
        dashboard = svc.get_staff_dashboard()
        sessions = dashboard["sessions"]
        stock_items = svc.list_stock()
        templates = svc.list_templates(approved_only=True)
        audit_clean = dashboard["reservation_audit"]["clean"]

        session_rows = "".join(
            f"<tr><td>{escape(s['name'])}</td><td>{escape(s['date'])}</td>"
            f"<td>{escape(s['window_start'])}–{escape(s['window_end'])}</td>"
            f"<td>{escape(str(s['service_model']))}</td>"
            f"<td>{s['booked_count']} / {s['capacity']} (Walk-ins: {s['walk_in_count']}, Waitlist: {s['waitlist_count']})</td>"
            f"<td><a href='/ui/distribution/sessions/{escape(s['session_id'])}/manifest'>Printable Manifest</a></td></tr>"
            for s in sessions
        ) or "<tr><td colspan='6'>No distribution sessions scheduled yet.</td></tr>"

        stock_rows = "".join(
            f"<tr><td><code>{escape(i['sku'])}</code></td><td>{escape(i['name'])}</td>"
            f"<td>{i['on_hand']}</td><td>{i['reserved']}</td><td><strong>{i['available']}</strong> {escape(i['unit'])}</td></tr>"
            for i in stock_items
        )

        template_rows = "".join(
            f"<li><strong>{escape(t.name)}</strong> (Household size {t.min_household_size}–{t.max_household_size})</li>"
            for t in templates
        )

        html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harborlight Big Bear — Distribution &amp; Fulfillment</title>
  <style>
    :root {{
      --bg: #f6f7f5;
      --surface: #ffffff;
      --border: #d8dfd6;
      --text: #1c241e;
      --muted: #526157;
      --accent: #1f5c3a;
      --accent-soft: #e6f2eb;
    }}
    body {{ font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; line-height: 1.5; background: var(--bg); color: var(--text); margin: 0; }}
    header {{ background: var(--accent); color: #fff; padding: 1rem 1.5rem; display: flex; justify-content: space-between; align-items: center; }}
    header h1 {{ font-size: 1.25rem; margin: 0; }}
    main {{ max-width: 1120px; margin: 1.5rem auto; padding: 0 1rem; display: grid; gap: 1.25rem; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); }}
    .card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 1.25rem; }}
    .card h2 {{ font-size: 1.1rem; margin-top: 0; color: var(--accent); }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.92rem; }}
    th, td {{ text-align: left; padding: 0.45rem; border-bottom: 1px solid var(--border); }}
    a {{ color: var(--accent); font-weight: 600; }}
    .badge {{ background: var(--accent-soft); color: var(--accent); padding: 0.2rem 0.55rem; border-radius: 6px; font-size: 0.85rem; }}
  </style>
</head>
<body>
  <header>
    <h1>Harborlight Big Bear Food Pantry</h1>
    <span class="badge">PR 1.40 · Distribution Sessions, Capacity &amp; Walk-Ins</span>
  </header>
  <main>
    <section class="card" aria-labelledby="dashboard-heading">
      <h2 id="dashboard-heading">Staff Operational Dashboard</h2>
      <p>
        Open Sessions: <strong>{dashboard['open_sessions']}</strong> ·
        Booked / Capacity: <strong>{dashboard['total_open_booked']} / {dashboard['total_open_capacity']}</strong> ·
        Walk-Ins: <strong>{dashboard['total_walk_ins']}</strong> ·
        Checked-In: <strong>{dashboard['total_checked_in']}</strong> ·
        Waitlist: <strong>{dashboard['total_waitlist_waiting']}</strong> ·
        Reservations: <strong>{'Clean (0 orphans)' if audit_clean else 'Discrepancy Detected'}</strong>
      </p>
    </section>
    <section class="card" aria-labelledby="sessions-heading">
      <h2 id="sessions-heading">Distribution Sessions &amp; Capacity</h2>
      <table>
        <thead><tr><th>Session</th><th>Date</th><th>Window</th><th>Model</th><th>Booked / Walk-Ins / Waitlist</th><th>Manifest</th></tr></thead>
        <tbody>{session_rows}</tbody>
      </table>
    </section>
    <section class="card" aria-labelledby="stock-heading">
      <h2 id="stock-heading">Available Stock &amp; Reservations</h2>
      <table>
        <thead><tr><th>SKU</th><th>Item</th><th>On Hand</th><th>Reserved</th><th>Available</th></tr></thead>
        <tbody>{stock_rows}</tbody>
      </table>
    </section>
    <section class="card" aria-labelledby="templates-heading">
      <h2 id="templates-heading">Approved Package Templates</h2>
      <ul>{template_rows}</ul>
      <p style="color: var(--muted); font-size: 0.9rem;">Staff may edit quantities or substitute items before idempotent completion.</p>
    </section>
  </main>
</body>
</html>"""
        return HTMLResponse(content=html)

    @ui_router.get("/ui/distribution/sessions/{session_id}/manifest", response_class=HTMLResponse)
    def printable_manifest_ui(session_id: str) -> HTMLResponse:
        try:
            manifest = svc.build_session_manifest(session_id)
        except DistributionError as exc:
            raise _handle_error(exc) from exc

        session = manifest["session"]
        rows_html = "".join(
            f"<tr><td>{escape(r['household_name'])} (Size {r['household_size']})</td>"
            f"<td>{escape(r['window'])}</td>"
            f"<td>{'Walk-in' if r['walk_in'] else 'Scheduled'}</td>"
            f"<td>{escape(', '.join(r['allocated_items']) or 'Pending allocation')}</td>"
            f"<td>{escape(r['status'])}</td>"
            f"<td>________________</td></tr>"
            for r in manifest["rows"]
        ) or "<tr><td colspan='6'>No active households on roster.</td></tr>"

        html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>Printable Manifest — {escape(session['name'])}</title>
  <style>
    body {{ font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; color: #1c241e; margin: 1.5rem; }}
    h1 {{ font-size: 1.25rem; margin-bottom: 0.25rem; }}
    p.meta {{ color: #526157; margin-top: 0; }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 1rem; }}
    th, td {{ border: 1px solid #d8dfd6; padding: 0.5rem; text-align: left; font-size: 0.9rem; }}
    @media print {{ .no-print {{ display: none; }} }}
  </style>
</head>
<body>
  <h1>Distribution Manifest: {escape(session['name'])}</h1>
  <p class="meta">Date: {escape(session['date'])} | Window: {escape(session['window_start'])}–{escape(session['window_end'])} | Location: {escape(session['location'])} | Paper Fallback Ready</p>
  <table>
    <thead>
      <tr><th>Household</th><th>Window</th><th>Type</th><th>Allocated Items</th><th>Status</th><th>Staff Initials</th></tr>
    </thead>
    <tbody>{rows_html}</tbody>
  </table>
</body>
</html>"""
        return HTMLResponse(content=html)

    return api_router, ui_router


router, distribution_ui_router = create_distribution_routers()
