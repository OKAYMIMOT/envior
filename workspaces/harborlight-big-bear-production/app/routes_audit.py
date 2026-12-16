"""FastAPI routes for the Evidence-Backed Capability Audit (PR 1.2 / 5.2)."""

from __future__ import annotations

from html import escape
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import HTMLResponse

from app.capability_audit import (
    AuditSummary,
    CapabilityAuditService,
    CapabilityEntry,
    CapabilityStatus,
    EvidenceSubmission,
    KnownLimitation,
    ProductionEvidenceItem,
    TestCatalogEntry,
)

audit_service = CapabilityAuditService()
router = APIRouter(prefix="/api/v1/audit", tags=["capability-audit"])


@router.get("/summary", response_model=AuditSummary)
def get_audit_summary() -> AuditSummary:
    return audit_service.summary()


@router.get("/capabilities", response_model=list[CapabilityEntry])
def list_capabilities(
    cap_status: Optional[CapabilityStatus] = Query(default=None, alias="status"),
    domain: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
) -> list[CapabilityEntry]:
    return audit_service.list_capabilities(status=cap_status, domain=domain, q=q)


@router.get("/capabilities/{capability_id}", response_model=CapabilityEntry)
def get_capability(capability_id: str) -> CapabilityEntry:
    cap = audit_service.get_capability(capability_id)
    if cap is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Capability '{capability_id}' not found.",
        )
    return cap


@router.post(
    "/capabilities/{capability_id}/evidence",
    response_model=CapabilityEntry,
    status_code=status.HTTP_200_OK,
)
def submit_capability_evidence(
    capability_id: str, submission: EvidenceSubmission
) -> CapabilityEntry:
    try:
        return audit_service.add_evidence(capability_id, submission)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.get("/limitations", response_model=list[KnownLimitation])
def list_known_limitations() -> list[KnownLimitation]:
    return audit_service.list_limitations()


@router.get("/test-catalog", response_model=list[TestCatalogEntry])
def list_test_catalog() -> list[TestCatalogEntry]:
    return audit_service.list_test_catalog()


@router.get("/evidence-register", response_model=list[ProductionEvidenceItem])
def list_evidence_register() -> list[ProductionEvidenceItem]:
    return audit_service.list_evidence_register()


ui_router = APIRouter(tags=["capability-audit-ui"])


@ui_router.get("/ui/audit", response_class=HTMLResponse)
def audit_dashboard() -> HTMLResponse:
    summary = audit_service.summary()
    capabilities = audit_service.list_capabilities()
    limitations = audit_service.list_limitations()
    test_catalog = audit_service.list_test_catalog()

    cap_rows = "".join(
        f"<tr><td><code>{escape(c.capability_id)}</code></td>"
        f"<td><strong>{escape(c.name)}</strong> ({escape(c.domain)})</td>"
        f"<td>{escape(c.status.value)}</td>"
        f"<td><code>{escape(c.route or '-')}</code></td>"
        f"<td>{len(c.evidence)}</td></tr>"
        for c in capabilities
    )
    lim_rows = "".join(
        f"<li><strong>{escape(l.limitation_id)}</strong>: {escape(l.description)}</li>"
        for l in limitations
    )
    test_rows = "".join(
        f"<tr><td>#{t.scenario_id}</td><td>{escape(t.title)}</td><td>{escape(t.status.value)}</td><td><code>{escape(t.command)}</code></td></tr>"
        for t in test_catalog
    )
    html = (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'/>"
        "<title>Harborlight — Evidence-Backed Capability Audit (PR 1.2)</title></head>"
        "<body>"
        "<h1>Harborlight — Big Bear Food Pantry Capability Audit (PR 1.2)</h1>"
        f"<p><strong>Readiness:</strong> {escape(summary.readiness.value.upper())} &mdash; {escape(summary.readiness_reason)}</p>"
        f"<h2>Capability Matrix ({summary.verified}/{summary.total_capabilities} verified)</h2>"
        f"<table><tbody>{cap_rows}</tbody></table>"
        f"<h2>Known Limitations</h2><ul>{lim_rows}</ul>"
        f"<h2>End-to-End Test Catalog</h2><table><tbody>{test_rows}</tbody></table>"
        "</body></html>"
    )
    return HTMLResponse(content=html)
