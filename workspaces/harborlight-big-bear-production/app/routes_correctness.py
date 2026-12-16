"""FastAPI router and UI view for PR 1.3 (5.3 Correctness and regression)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.correctness import CorrectnessEngine, SessionRecord


class SessionCreateRequest(BaseModel):
    user_id: str = Field(..., min_length=2, max_length=80)
    tenant_id: str = Field(..., min_length=2, max_length=64)
    role: str = Field(..., pattern="^(admin|coordinator|volunteer|viewer)$")
    mfa_verified: bool = True


class MfaRecoverRequest(BaseModel):
    recovery_code: str = Field(..., min_length=4, max_length=64)


class ReserveInventoryRequest(BaseModel):
    item_id: str = Field(..., min_length=2, max_length=80)
    quantity: int = Field(..., gt=0, le=10000)
    note: str = Field(default="", max_length=250)


def _render_correctness_dashboard() -> str:
    return """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Harborlight Big Bear — Correctness &amp; Regression Console (PR 1.3)</title>
  <style>
    :root {
      --bg: #0f172a;
      --surface: #1e293b;
      --border: #334155;
      --text: #f8fafc;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --ok: #22c55e;
      --err: #ef4444;
      --radius: 10px;
    }
    * { box-sizing: border-box; }
    body { margin: 0; font-family: Inter, system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); line-height: 1.5; }
    .container { max-width: 1040px; margin: 0 auto; padding: 28px 20px; }
    header { display: flex; justify-content: space-between; align-items: center; gap: 16px; flex-wrap: wrap; margin-bottom: 24px; }
    h1 { margin: 0; font-size: 1.5rem; }
    .badge { background: #0c4a6e; color: var(--accent); padding: 4px 10px; border-radius: 999px; font-size: 0.8rem; font-weight: 600; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 16px; }
    .card { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 18px; }
    .card h2 { margin: 0 0 10px; font-size: 1.05rem; }
    ul { list-style: none; padding: 0; margin: 0; }
    li { display: flex; justify-content: space-between; padding: 6px 0; border-bottom: 1px solid #273449; font-size: 0.9rem; }
    li:last-child { border-bottom: none; }
    .status-ok { color: var(--ok); font-weight: 600; }
    .status-err { color: var(--err); font-weight: 600; }
    label { display: block; font-size: 0.85rem; color: var(--muted); margin-top: 10px; }
    input, select, button { width: 100%; margin-top: 4px; padding: 8px 10px; border-radius: 6px; border: 1px solid var(--border); background: #0f172a; color: var(--text); font-size: 0.9rem; }
    button { background: #0284c7; border-color: #0284c7; font-weight: 600; cursor: pointer; margin-top: 14px; }
    button:hover { background: #0369a1; }
    pre { background: #0b1220; border: 1px solid var(--border); border-radius: 6px; padding: 10px; font-size: 0.8rem; overflow-x: auto; color: #cbd5e1; }
  </style>
</head>
<body>
  <main class="container">
    <header>
      <div>
        <h1>Harborlight — Big Bear Food Pantry</h1>
        <div style="color: var(--muted); font-size: 0.9rem;">5.3 Correctness &amp; Regression Operations Console</div>
      </div>
      <span class="badge">PR 1.3 • Server-Confirmed</span>
    </header>
    <section class="grid">
      <div class="card">
        <h2>Active Correctness Controls</h2>
        <ul id="controls-list"><li>Loading server state...</li></ul>
      </div>
      <div class="card">
        <h2>Server-Confirmed Reservation Test</h2>
        <label for="item-select">Item (big-bear tenant)</label>
        <select id="item-select">
          <option value="item-canned-beans">Canned Black Beans</option>
          <option value="item-rice-5lb">Long Grain Rice (5lb)</option>
          <option value="item-oats">Rolled Oats</option>
        </select>
        <label for="qty-input">Quantity</label>
        <input id="qty-input" type="number" min="1" max="50" value="2" />
        <button id="reserve-btn" type="button">Submit Server-Confirmed Reservation</button>
        <pre id="reserve-output" aria-live="polite">Awaiting server confirmation...</pre>
      </div>
    </section>
  </main>
  <script>
    async function loadSummary() {
      const res = await fetch('/api/v1/correctness/summary');
      const data = await res.json();
      const list = document.getElementById('controls-list');
      list.innerHTML = '';
      for (const [key, val] of Object.entries(data.controls)) {
        const li = document.createElement('li');
        const label = document.createElement('span');
        label.textContent = key.replaceAll('_', ' ');
        const status = document.createElement('span');
        status.textContent = val;
        status.className = (val === 'active' || val === 'valid' || val === 'compatible') ? 'status-ok' : 'status-err';
        li.append(label, status);
        list.appendChild(li);
      }
    }
    document.getElementById('reserve-btn').addEventListener('click', async () => {
      const out = document.getElementById('reserve-output');
      out.textContent = 'Requesting server confirmation...';
      try {
        const sessRes = await fetch('/api/v1/auth/session', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ user_id: 'staff-bigbear-1', tenant_id: 'big-bear', role: 'coordinator', mfa_verified: true })
        });
        const sess = await sessRes.json();
        const item = document.getElementById('item-select').value;
        const qty = Number(document.getElementById('qty-input').value);
        const res = await fetch('/api/v1/tenants/big-bear/inventory/reserve', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-Session-Id': sess.session_id,
            'X-CSRF-Token': sess.csrf_token,
            'Idempotency-Key': 'ui-' + Date.now()
          },
          body: JSON.stringify({ item_id: item, quantity: qty, note: 'UI reservation check' })
        });
        const body = await res.json();
        out.textContent = JSON.stringify(body, null, 2);
        loadSummary();
      } catch (err) {
        out.textContent = 'Server confirmation failed: ' + err.message;
      }
    });
    loadSummary();
  </script>
</body>
</html>"""


def create_correctness_router(
    rate_limit_max: int = 30,
    rate_limit_window: float = 60.0,
) -> tuple[APIRouter, CorrectnessEngine]:
    router = APIRouter(tags=["correctness-pr1.3"])
    engine = CorrectnessEngine(
        rate_limit_max=rate_limit_max,
        rate_limit_window=rate_limit_window,
    )

    def _require_session(x_session_id: str | None) -> SessionRecord:
        session = engine.validate_session(x_session_id)
        if session is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Valid X-Session-Id header is required",
            )
        return session

    def _enforce_rate_limit(request: Request, scope: str) -> None:
        client = request.client.host if request.client else "unknown"
        allowed, _ = engine.rate_limiter.allow(f"{scope}:{client}")
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded; retry later",
            )

    @router.post("/api/v1/auth/session")
    def create_session(payload: SessionCreateRequest, request: Request) -> dict[str, Any]:
        _enforce_rate_limit(request, "auth:session")
        session = engine.create_session(
            user_id=payload.user_id,
            tenant_id=payload.tenant_id,
            role=payload.role,
            mfa_verified=payload.mfa_verified,
        )
        return {
            "confirmed": True,
            "session_id": session.session_id,
            "csrf_token": session.csrf_token,
            "user_id": session.user_id,
            "tenant_id": session.tenant_id,
            "role": session.role,
            "mfa_verified": session.mfa_verified,
        }

    @router.post("/api/v1/auth/mfa/recover")
    def recover_mfa(
        payload: MfaRecoverRequest,
        request: Request,
        x_session_id: str | None = Header(default=None),
        x_csrf_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _enforce_rate_limit(request, "auth:mfa")
        session = _require_session(x_session_id)
        if not engine.verify_csrf(session, x_csrf_token):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Invalid or missing X-CSRF-Token",
            )
        allowed, reason = engine.authorize(session, session.tenant_id, "mfa:recover")
        if not allowed:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=reason)
        result = engine.recover_mfa(session, payload.recovery_code)
        if not result["confirmed"]:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=result["error"])
        return result

    @router.get("/api/v1/tenants/{tenant_id}/inventory")
    def get_tenant_inventory(
        tenant_id: str,
        x_session_id: str | None = Header(default=None),
    ) -> dict[str, Any]:
        session = _require_session(x_session_id)
        allowed, reason = engine.authorize(session, tenant_id, "inventory:read")
        if not allowed:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=reason)
        return {
            "confirmed": True,
            "tenant_id": tenant_id,
            "items": engine.list_inventory(tenant_id),
        }

    @router.post("/api/v1/tenants/{tenant_id}/inventory/reserve")
    def reserve_tenant_inventory(
        tenant_id: str,
        payload: ReserveInventoryRequest,
        request: Request,
        x_session_id: str | None = Header(default=None),
        x_csrf_token: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _enforce_rate_limit(request, f"inventory:reserve:{tenant_id}")
        session = _require_session(x_session_id)
        if not session.mfa_verified:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="MFA verification required before modifying inventory",
            )
        if not engine.verify_csrf(session, x_csrf_token):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Invalid or missing X-CSRF-Token",
            )
        allowed, reason = engine.authorize(session, tenant_id, "inventory:reserve")
        if not allowed:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=reason)
        if not idempotency_key or not idempotency_key.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Idempotency-Key header is required",
            )
        try:
            return engine.reserve_inventory(
                tenant_id=tenant_id,
                actor_id=session.user_id,
                item_id=payload.item_id,
                quantity=payload.quantity,
                idempotency_key=idempotency_key,
                note=payload.note,
            )
        except KeyError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except OverflowError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc

    @router.get("/api/v1/audit/verify")
    def verify_audit(
        x_session_id: str | None = Header(default=None),
    ) -> dict[str, Any]:
        session = _require_session(x_session_id)
        allowed, reason = engine.authorize(session, session.tenant_id, "audit:read")
        if not allowed:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=reason)
        valid, total = engine.audit.verify_chain()
        return {
            "confirmed": True,
            "tenant_id": session.tenant_id,
            "chain_valid": valid,
            "total_entries": total,
            "entries": engine.audit.list_entries(tenant_id=session.tenant_id),
        }

    @router.get("/api/v1/correctness/summary")
    def correctness_summary() -> dict[str, Any]:
        valid, total = engine.audit.verify_chain()
        mig = engine.migrations.check()
        return {
            "pr": "PR 1.3",
            "title": "5.3 Correctness and regression",
            "controls": {
                "auth_session_mfa_recovery": "active",
                "rbac_and_tenant_isolation": "active",
                "csrf_protection": "active",
                "sliding_window_rate_limiting": "active",
                "inventory_concurrency_and_idempotency": "active",
                "sensitive_data_redaction": "active",
                "hash_chained_audit_integrity": "valid" if valid else "compromised",
                "migration_compatibility": "compatible" if mig["compatible"] else "incompatible",
                "truthful_server_confirmed_states": "active",
            },
            "audit_entries": total,
            "migrations": mig,
        }

    @router.get("/ui/correctness", response_class=HTMLResponse)
    def correctness_ui() -> HTMLResponse:
        return HTMLResponse(content=_render_correctness_dashboard())

    return router, engine
