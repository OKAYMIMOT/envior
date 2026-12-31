"""FastAPI entrypoint for Incident & On-Call Ops Portal."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse

from app.models import EscalationPolicy, IncidentCreate, IncidentRead
from app.store import DEFAULT_POLICIES, IncidentStore
from app.ui import UI_HTML

app = FastAPI(title="Incident Pulse Ops", version="1.0.0")
store = IncidentStore()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "incident-pulse-ops"}


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    return HTMLResponse(UI_HTML)


@app.get("/api/v1/capabilities/wired")
def wired_capabilities() -> dict[str, object]:
    return {
        "status": "ok",
        "capabilities": [
            "alert-triage",
            "sla-timers",
            "escalation-policies",
            "runbook-links",
            "postmortem-export",
        ],
    }


@app.get("/api/v1/policies", response_model=list[EscalationPolicy])
def list_policies() -> list[EscalationPolicy]:
    return DEFAULT_POLICIES


@app.get("/api/v1/incidents", response_model=list[IncidentRead])
def list_incidents() -> list[IncidentRead]:
    return store.list_all()


@app.post("/api/v1/incidents", response_model=IncidentRead, status_code=201)
def create_incident(payload: IncidentCreate) -> IncidentRead:
    return store.create(payload)


@app.post("/api/v1/incidents/{inc_id}/ack", response_model=IncidentRead)
def ack_incident(inc_id: str) -> IncidentRead:
    inc = store.acknowledge(inc_id)
    if inc is None:
        raise HTTPException(status_code=404, detail="Incident not found.")
    return inc


@app.post("/api/v1/incidents/{inc_id}/escalate", response_model=IncidentRead)
def escalate_incident(inc_id: str) -> IncidentRead:
    inc = store.escalate(inc_id)
    if inc is None:
        raise HTTPException(status_code=404, detail="Incident not found.")
    return inc


@app.post("/api/v1/incidents/{inc_id}/resolve", response_model=IncidentRead)
def resolve_incident(inc_id: str) -> IncidentRead:
    inc = store.resolve(inc_id)
    if inc is None:
        raise HTTPException(status_code=404, detail="Incident not found.")
    return inc


@app.get("/api/v1/incidents/{inc_id}/postmortem")
def get_postmortem(inc_id: str) -> dict[str, str]:
    md = store.export_postmortem(inc_id)
    if md is None:
        raise HTTPException(status_code=404, detail="Incident not found.")
    return {"incident_id": inc_id, "markdown": md}
