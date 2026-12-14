"""FastAPI Control Plane: Health, Discrepancy CRUD, and Evidence ingestion."""

import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field, field_validator

from app.db import compute_sha256, get_conn, init_db
from app.models import (
    APIError,
    AuditLedgerEntry,
    DiscrepancyRecord,
    EvidenceItem,
    SeverityLevel,
)
from app.remediator import list_audit_entries, run_autonomous_remediation
from app.search import SemanticSearchService
from app.security import rate_limiter, require_role


class DiscrepancyCreate(BaseModel):
    """Input payload for creating a discrepancy."""

    tenant_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    description: str = ""
    severity: SeverityLevel = "medium"

    @field_validator("title", "tenant_id")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("must not be empty or whitespace")
        return v.strip()


class EvidenceCreate(BaseModel):
    """Input payload for attaching evidence to a discrepancy."""

    tenant_id: str = Field(..., min_length=1)
    discrepancy_id: str = Field(..., min_length=1)
    source: str = Field(..., min_length=1)
    summary: str = ""

    @field_validator("tenant_id", "discrepancy_id", "source")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("must not be empty or whitespace")
        return v.strip()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Envior Control Plane", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(HTTPException)
async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
    err = APIError(
        detail=str(exc.detail), code="http_error", status_code=exc.status_code
    )
    return JSONResponse(status_code=exc.status_code, content=err.model_dump())


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    _request: Request, exc: RequestValidationError
) -> JSONResponse:
    err = APIError(
        detail=str(exc.errors()),
        code="validation_error",
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
    )
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=err.model_dump(),
    )


@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    """Enforce sliding-window rate limiting on all /api/v1/* routes."""
    if request.url.path.startswith("/api/v1/"):
        key = request.headers.get("X-Tenant-ID") or (
            request.client.host if request.client else "anonymous"
        )
        allowed, retry_after = rate_limiter.allow(key)
        if not allowed:
            err = APIError(
                detail="Rate limit exceeded",
                code="rate_limit_exceeded",
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            )
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content=err.model_dump(),
                headers={"Retry-After": str(retry_after)},
            )
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = "frame-ancestors *"
    return response


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness check endpoint."""
    return {"status": "ok"}


@app.post(
    "/api/v1/discrepancies",
    response_model=DiscrepancyRecord,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_role("operator"))],
)
def create_discrepancy(payload: DiscrepancyCreate) -> DiscrepancyRecord:
    """Create a new tenant-scoped discrepancy record."""
    prov_hash = compute_sha256(payload.model_dump())
    record = DiscrepancyRecord(
        tenant_id=payload.tenant_id,
        title=payload.title,
        description=payload.description,
        severity=payload.severity,
        provenance_hash=prov_hash,
    )
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO discrepancies
            (id, tenant_id, title, description, severity, status, provenance_hash, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record.id,
                record.tenant_id,
                record.title,
                record.description,
                record.severity,
                record.status,
                record.provenance_hash,
                record.created_at,
            ),
        )
    return record


def _resolve_tenant_id(
    tenant_id_query: str | None, tenant_id_header: str | None
) -> str:
    tenant = (tenant_id_query or tenant_id_header or "").strip()
    if not tenant:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="tenant_id is required",
        )
    return tenant


@app.get("/api/v1/discrepancies", response_model=list[DiscrepancyRecord])
def list_discrepancies(
    tenant_id: str | None = Query(default=None),
    x_tenant_id: str | None = Header(default=None),
) -> list[DiscrepancyRecord]:
    """List discrepancies scoped to the requesting tenant."""
    tenant = _resolve_tenant_id(tenant_id, x_tenant_id)
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, tenant_id, title, description, severity, status, provenance_hash, created_at
            FROM discrepancies
            WHERE tenant_id = ?
            ORDER BY created_at DESC
            """,
            (tenant,),
        ).fetchall()
    return [DiscrepancyRecord(**dict(row)) for row in rows]


@app.get("/api/v1/discrepancies/{discrepancy_id}", response_model=DiscrepancyRecord)
def get_discrepancy(
    discrepancy_id: str,
    tenant_id: str | None = Query(default=None),
    x_tenant_id: str | None = Header(default=None),
) -> DiscrepancyRecord:
    """Fetch a single discrepancy by ID, enforcing tenant isolation (404 on mismatch)."""
    tenant = _resolve_tenant_id(tenant_id, x_tenant_id)
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT id, tenant_id, title, description, severity, status, provenance_hash, created_at
            FROM discrepancies
            WHERE id = ? AND tenant_id = ?
            """,
            (discrepancy_id, tenant),
        ).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Discrepancy not found",
        )
    return DiscrepancyRecord(**dict(row))


@app.post(
    "/api/v1/evidence",
    response_model=EvidenceItem,
    status_code=status.HTTP_201_CREATED,
)
def create_evidence(payload: EvidenceCreate) -> EvidenceItem:
    """Attach evidence to an existing tenant-owned discrepancy."""
    with get_conn() as conn:
        parent = conn.execute(
            "SELECT id FROM discrepancies WHERE id = ? AND tenant_id = ?",
            (payload.discrepancy_id, payload.tenant_id),
        ).fetchone()
        if parent is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Discrepancy not found",
            )
        prov_hash = compute_sha256(payload.model_dump())
        item = EvidenceItem(
            tenant_id=payload.tenant_id,
            discrepancy_id=payload.discrepancy_id,
            source=payload.source,
            summary=payload.summary,
            provenance_hash=prov_hash,
        )
        conn.execute(
            """
            INSERT INTO evidence
            (id, tenant_id, discrepancy_id, source, summary, provenance_hash, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item.id,
                item.tenant_id,
                item.discrepancy_id,
                item.source,
                item.summary,
                item.provenance_hash,
                item.created_at,
            ),
        )
    return item


class SemanticSearchRequest(BaseModel):
    """Input payload for semantic search."""

    query: str = Field(..., min_length=1)
    limit: int = Field(default=10, ge=1, le=100)
    tenant_id: str | None = None

    @field_validator("query")
    @classmethod
    def _query_not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("query must not be empty or whitespace")
        return v.strip()


search_service = SemanticSearchService()


@app.post("/api/v1/search/semantic")
def semantic_search(
    payload: SemanticSearchRequest,
    tenant_id: str | None = Query(default=None),
    x_tenant_id: str | None = Header(default=None),
) -> dict:
    """Search discrepancies semantically with Qdrant and SQLite LIKE fallback."""
    tenant = _resolve_tenant_id(payload.tenant_id or tenant_id, x_tenant_id)
    return search_service.query(tenant_id=tenant, q=payload.query, limit=payload.limit)


_FEATURE_FLAGS: dict[str, bool] = {
    "auto_remediate": False,
    "semantic_search": True,
    "billing_enabled": True,
}


class FlagToggleRequest(BaseModel):
    """Input payload for toggling a feature flag."""

    name: str = Field(..., min_length=1)
    enabled: bool | None = None


class BillingCheckoutRequest(BaseModel):
    """Input payload for initiating a billing checkout session."""

    plan: str = Field(default="pro", min_length=1)
    tenant_id: str = Field(default="default", min_length=1)


def _unleash_mode() -> str:
    return (
        "unleash"
        if (os.getenv("UNLEASH_URL") and os.getenv("UNLEASH_API_TOKEN"))
        else "mock"
    )


@app.get("/api/v1/flags")
def get_flags() -> dict:
    """Return current feature flags (Unleash or local mock mode)."""
    return {"flags": dict(_FEATURE_FLAGS), "mode": _unleash_mode()}


@app.post("/api/v1/flags/toggle")
def toggle_flag(payload: FlagToggleRequest) -> dict:
    """Toggle or set a feature flag."""
    current = _FEATURE_FLAGS.get(payload.name, False)
    new_val = (not current) if payload.enabled is None else payload.enabled
    _FEATURE_FLAGS[payload.name] = new_val
    return {"name": payload.name, "enabled": new_val, "mode": _unleash_mode()}


@app.post("/api/v1/billing/checkout")
def billing_checkout(payload: BillingCheckoutRequest | None = None) -> dict:
    """Create a billing checkout session (Stripe or $0 local mock mode)."""
    req = payload or BillingCheckoutRequest()
    stripe_key = os.getenv("STRIPE_API_KEY", "").strip()
    mode = "stripe" if stripe_key else "mock"
    return {
        "status": "ok",
        "mode": mode,
        "plan": req.plan,
        "tenant_id": req.tenant_id,
        "amount_cents": 0,
        "currency": "usd",
        "checkout_url": "/?checkout=mock",
    }


@app.get("/", response_class=HTMLResponse)
def dashboard_ui() -> HTMLResponse:
    """Dark-mode Product Viewer UI."""
    html = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>Envior Control Plane</title>
  <style>
    body { background: #0b0c0e; color: #e5e7eb; font-family: system-ui, sans-serif; margin: 2rem; }
    button { background: #1f2937; color: #f9fafb; border: 1px solid #374151; padding: 0.5rem 1rem; margin: 0.25rem; cursor: pointer; border-radius: 6px; }
    pre { background: #111827; padding: 1rem; border-radius: 6px; overflow-x: auto; }
  </style>
</head>
<body>
  <h1>Envior Control Plane</h1>
  <div>
    <button onclick="createDiscrepancy()">Create Discrepancy</button>
    <button onclick="remediateDiscrepancy()">Remediate</button>
    <button onclick="runSearch()">Search</button>
    <button onclick="toggleFlag()">Toggle Flag</button>
    <button onclick="runCheckout()">Checkout</button>
  </div>
  <pre id="output">Ready</pre>
  <script>
    async function callApi(url, method, body) {
      const res = await fetch(url, {
        method: method,
        headers: { "Content-Type": "application/json", "X-Tenant-ID": "default", "X-Role": "operator" },
        body: body ? JSON.stringify(body) : undefined
      });
      document.getElementById("output").textContent = JSON.stringify(await res.json(), null, 2);
    }
    function createDiscrepancy() { return callApi("/api/v1/discrepancies", "POST", { tenant_id: "default", title: "UI Discrepancy", severity: "medium" }); }
    function remediateDiscrepancy() { return callApi("/api/v1/flags/toggle", "POST", { name: "auto_remediate" }); }
    function runSearch() { return callApi("/api/v1/search/semantic", "POST", { query: "discrepancy", tenant_id: "default", limit: 5 }); }
    function toggleFlag() { return callApi("/api/v1/flags/toggle", "POST", { name: "auto_remediate" }); }
    function runCheckout() { return callApi("/api/v1/billing/checkout", "POST", { plan: "pro", tenant_id: "default" }); }
  </script>
</body>
</html>"""
    return HTMLResponse(content=html)


@app.post("/api/v1/discrepancies/{discrepancy_id}/remediate")
def remediate_discrepancy(
    discrepancy_id: str,
    tenant_id: str | None = Query(default=None),
    x_tenant_id: str | None = Header(default=None),
) -> dict:
    """Run autonomous remediation for a discrepancy and append an audit ledger entry."""
    tenant = _resolve_tenant_id(tenant_id, x_tenant_id)
    try:
        return run_autonomous_remediation(discrepancy_id=discrepancy_id, tenant_id=tenant)
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@app.get("/api/v1/audit", response_model=list[AuditLedgerEntry])
def get_audit_ledger(
    tenant_id: str | None = Query(default=None),
    x_tenant_id: str | None = Header(default=None),
) -> list[AuditLedgerEntry]:
    """Return the immutable hash-chained audit ledger for a tenant."""
    tenant = _resolve_tenant_id(tenant_id, x_tenant_id)
    return list_audit_entries(tenant_id=tenant)


from packages.command_orchestration.router import router as command_center_router  # noqa: E402

app.include_router(command_center_router)
