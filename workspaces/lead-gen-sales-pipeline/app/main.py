"""Lead Generation & Product Sales Pipeline — PR 1.3 Conversion Analytics & Sales Dashboard UI."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, PlainTextResponse
from pydantic import BaseModel, Field

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent
DATA_FILE = WORKSPACE_ROOT / "sales_pipeline_state.json"

PIPELINE_STAGES = ("New", "Qualified", "Contacted", "Replied", "Demo", "Won")
STAGE_WEIGHTS = {
    "New": 0.05,
    "Qualified": 0.20,
    "Contacted": 0.35,
    "Replied": 0.55,
    "Demo": 0.75,
    "Won": 1.00,
}

REUSED_CAPABILITIES = [
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
]

app = FastAPI(title="Envior Sales Pipeline — Conversion Analytics & Dashboard")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ProductCreate(BaseModel):
    name: str
    value_prop: str
    price_monthly: float = Field(ge=0)
    target_icp: str
    landing_url: str = "https://enviorlab.app"


class LeadCreate(BaseModel):
    name: str
    company: str
    role: str
    industry: str
    pain_point: str
    email: str = ""
    product_id: str | None = None
    intent_signal: str = "inbound"


class LeadStageUpdate(BaseModel):
    stage: str


class SequenceCreate(BaseModel):
    lead_id: str
    product_id: str
    channel: str = "email"
    subject: str
    body: str
    mode: str = "human-review"


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _default_state() -> dict[str, Any]:
    now = _now_iso()
    return {
        "products": [
            {
                "id": "prod-envior",
                "name": "Envior",
                "value_prop": "AI Software Foundry & POC Infrastructure",
                "price_monthly": 499.0,
                "target_icp": "VP Engineering / CTO",
                "landing_url": "https://enviorlab.app",
                "created_at": now,
            },
            {
                "id": "prod-dscvry",
                "name": "DscvrySrch",
                "value_prop": "Autonomous Discovery & Research Intelligence",
                "price_monthly": 199.0,
                "target_icp": "Product & Research Leads",
                "landing_url": "https://enviorlab.app/dscvry",
                "created_at": now,
            },
            {
                "id": "prod-autonomy",
                "name": "Autonomy Studio",
                "value_prop": "Local-First Social & Content Distribution",
                "price_monthly": 149.0,
                "target_icp": "Founders & Growth Teams",
                "landing_url": "https://enviorlab.app/autonomy",
                "created_at": now,
            },
        ],
        "leads": [
            {
                "id": "lead-101",
                "name": "Maya Chen",
                "company": "Helios Cloud",
                "role": "VP Engineering",
                "industry": "Developer Tools",
                "pain_point": "Slow POC validation and fragmented agent pipelines",
                "email": "maya@helioscloud.io",
                "product_id": "prod-envior",
                "intent_signal": "demo-request",
                "icp_score": 92,
                "stage": "Demo",
                "created_at": now,
            },
            {
                "id": "lead-102",
                "name": "Devon Brooks",
                "company": "Northstar AI",
                "role": "Head of Product",
                "industry": "SaaS",
                "pain_point": "Need faster customer discovery synthesis",
                "email": "devon@northstar.ai",
                "product_id": "prod-dscvry",
                "intent_signal": "pricing-page",
                "icp_score": 84,
                "stage": "Replied",
                "created_at": now,
            },
            {
                "id": "lead-103",
                "name": "Elena Rostova",
                "company": "Kinetic Labs",
                "role": "Founder",
                "industry": "Creator Tech",
                "pain_point": "Manual cross-platform content scheduling",
                "email": "elena@kineticlabs.co",
                "product_id": "prod-autonomy",
                "intent_signal": "inbound",
                "icp_score": 78,
                "stage": "Contacted",
                "created_at": now,
            },
            {
                "id": "lead-104",
                "name": "Marcus Vance",
                "company": "Gridline Systems",
                "role": "CTO",
                "industry": "Enterprise Software",
                "pain_point": "Evaluating AI software foundry for internal POCs",
                "email": "mvance@gridline.dev",
                "product_id": "prod-envior",
                "intent_signal": "demo-request",
                "icp_score": 88,
                "stage": "New",
                "created_at": now,
            },
        ],
        "sequences": [
            {
                "id": "seq-201",
                "lead_id": "lead-103",
                "product_id": "prod-autonomy",
                "channel": "email",
                "subject": "Automate Kinetic Labs distribution with Autonomy Studio",
                "body": "Hi Elena, saw Kinetic Labs is scaling content across channels...",
                "mode": "auto-send",
                "status": "sent",
                "created_at": now,
            },
            {
                "id": "seq-202",
                "lead_id": "lead-102",
                "product_id": "prod-dscvry",
                "channel": "email",
                "subject": "Faster discovery synthesis for Northstar AI",
                "body": "Hi Devon, DscvrySrch turns raw interviews into prioritized PRs...",
                "mode": "auto-send",
                "status": "replied",
                "created_at": now,
            },
        ],
        "pipeline_logs": [
            {
                "id": "log-301",
                "event": "pipeline_initialized",
                "detail": "Seeded default offers, leads, and outreach sequences.",
                "created_at": now,
            }
        ],
    }


def load_state() -> dict[str, Any]:
    if not DATA_FILE.exists():
        state = _default_state()
        save_state(state)
        return state
    return json.loads(DATA_FILE.read_text(encoding="utf-8"))


def save_state(state: dict[str, Any]) -> None:
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    DATA_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def score_lead(lead: dict[str, Any], products: list[dict[str, Any]]) -> tuple[int, str]:
    score = 50
    role_lower = lead.get("role", "").lower()
    if any(k in role_lower for k in ("cto", "vp", "founder", "head", "director")):
        score += 20
    signal_lower = lead.get("intent_signal", "").lower()
    if "demo" in signal_lower:
        score += 20
    elif "pricing" in signal_lower or "inbound" in signal_lower:
        score += 10
    if len(lead.get("pain_point", "")) >= 15:
        score += 10
    score = min(100, max(0, score))

    product_id = lead.get("product_id")
    if not product_id and products:
        pain = lead.get("pain_point", "").lower()
        if "discovery" in pain or "research" in pain:
            product_id = next((p["id"] for p in products if "dscvry" in p["id"]), products[0]["id"])
        elif "content" in pain or "social" in pain:
            product_id = next(
                (p["id"] for p in products if "autonomy" in p["id"]), products[0]["id"]
            )
        else:
            product_id = products[0]["id"]
    return score, product_id or ""


def compute_analytics(state: dict[str, Any]) -> dict[str, Any]:
    leads = state.get("leads", [])
    products = {p["id"]: p for p in state.get("products", [])}
    sequences = state.get("sequences", [])

    total_leads = len(leads)
    stage_breakdown = {stage: 0 for stage in PIPELINE_STAGES}
    qualified_stages = {"Qualified", "Contacted", "Replied", "Demo", "Won"}
    replied_stages = {"Replied", "Demo", "Won"}

    qualified_leads = 0
    replies_from_stages = 0
    projected_pipeline_value = 0.0

    for lead in leads:
        stage = lead.get("stage", "New")
        stage_breakdown[stage] = stage_breakdown.get(stage, 0) + 1
        if stage in qualified_stages:
            qualified_leads += 1
        if stage in replied_stages:
            replies_from_stages += 1

        prod = products.get(lead.get("product_id", ""))
        annual_value = float(prod["price_monthly"]) * 12.0 if prod else 0.0
        weight = STAGE_WEIGHTS.get(stage, 0.0)
        projected_pipeline_value += annual_value * weight

    outreach_sent = sum(1 for s in sequences if s.get("status") in {"sent", "replied"})
    replies_from_sequences = sum(1 for s in sequences if s.get("status") == "replied")
    replies = max(replies_from_stages, replies_from_sequences)
    qualified_rate = round((qualified_leads / total_leads) * 100.0, 2) if total_leads else 0.0

    return {
        "total_leads": total_leads,
        "qualified_leads": qualified_leads,
        "qualified_rate": qualified_rate,
        "outreach_sent": outreach_sent,
        "replies": replies,
        "demos": stage_breakdown.get("Demo", 0),
        "won": stage_breakdown.get("Won", 0),
        "projected_pipeline_value": round(projected_pipeline_value, 2),
        "stage_breakdown": stage_breakdown,
        "reused_capabilities": REUSED_CAPABILITIES,
    }


@app.get("/health")
@app.get("/api/v1/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "lead-gen-sales-pipeline",
        "reused_capabilities": REUSED_CAPABILITIES,
    }


@app.get("/api/v1/products")
def list_products() -> list[dict[str, Any]]:
    return load_state()["products"]


@app.post("/api/v1/products", status_code=201)
def create_product(payload: ProductCreate) -> dict[str, Any]:
    state = load_state()
    item = {
        "id": f"prod-{uuid.uuid4().hex[:6]}",
        **payload.model_dump(),
        "created_at": _now_iso(),
    }
    state["products"].append(item)
    save_state(state)
    return item


@app.get("/api/v1/leads")
def list_leads() -> list[dict[str, Any]]:
    return load_state()["leads"]


@app.post("/api/v1/leads", status_code=201)
def create_lead(payload: LeadCreate) -> dict[str, Any]:
    state = load_state()
    raw = payload.model_dump()
    icp_score, matched_product_id = score_lead(raw, state["products"])
    item = {
        "id": f"lead-{uuid.uuid4().hex[:6]}",
        **raw,
        "product_id": matched_product_id,
        "icp_score": icp_score,
        "stage": "New",
        "created_at": _now_iso(),
    }
    state["leads"].append(item)
    save_state(state)
    return item


@app.patch("/api/v1/leads/{lead_id}/stage")
def update_lead_stage(lead_id: str, payload: LeadStageUpdate) -> dict[str, Any]:
    if payload.stage not in PIPELINE_STAGES:
        raise HTTPException(
            status_code=400, detail=f"Invalid stage. Must be one of {PIPELINE_STAGES}"
        )
    state = load_state()
    for lead in state["leads"]:
        if lead["id"] == lead_id:
            lead["stage"] = payload.stage
            state["pipeline_logs"].append(
                {
                    "id": f"log-{uuid.uuid4().hex[:6]}",
                    "event": "stage_updated",
                    "detail": f"Lead {lead['name']} moved to {payload.stage}.",
                    "created_at": _now_iso(),
                }
            )
            save_state(state)
            return lead
    raise HTTPException(status_code=404, detail="Lead not found")


@app.delete("/api/v1/leads/{lead_id}")
def delete_lead(lead_id: str) -> dict[str, Any]:
    state = load_state()
    before = len(state["leads"])
    state["leads"] = [lead for lead in state["leads"] if lead["id"] != lead_id]
    if len(state["leads"]) == before:
        raise HTTPException(status_code=404, detail="Lead not found")
    save_state(state)
    return {"deleted": lead_id}


@app.get("/api/v1/sequences")
def list_sequences() -> list[dict[str, Any]]:
    return load_state()["sequences"]


@app.post("/api/v1/sequences", status_code=201)
def create_sequence(payload: SequenceCreate) -> dict[str, Any]:
    state = load_state()
    item = {
        "id": f"seq-{uuid.uuid4().hex[:6]}",
        **payload.model_dump(),
        "status": "sent" if payload.mode == "auto-send" else "draft",
        "created_at": _now_iso(),
    }
    state["sequences"].append(item)
    save_state(state)
    return item


@app.post("/api/v1/pipeline/run")
def run_pipeline() -> dict[str, Any]:
    state = load_state()
    products_by_id = {p["id"]: p for p in state["products"]}
    qualified_count = 0
    outreach_generated = 0

    for lead in state["leads"]:
        score, matched_id = score_lead(lead, state["products"])
        lead["icp_score"] = score
        if not lead.get("product_id"):
            lead["product_id"] = matched_id
        if lead["stage"] == "New" and score >= 70:
            lead["stage"] = "Contacted"
            qualified_count += 1
            prod = products_by_id.get(lead["product_id"], {"name": "Envior"})
            state["sequences"].append(
                {
                    "id": f"seq-{uuid.uuid4().hex[:6]}",
                    "lead_id": lead["id"],
                    "product_id": lead["product_id"],
                    "channel": "email",
                    "subject": f"Solving {lead['company']}'s workflow with {prod['name']}",
                    "body": f"Hi {lead['name']}, noticed {lead['pain_point']}. {prod['name']} can help.",
                    "mode": "auto-send",
                    "status": "sent",
                    "created_at": _now_iso(),
                }
            )
            outreach_generated += 1

    log_entry = {
        "id": f"log-{uuid.uuid4().hex[:6]}",
        "event": "autonomous_pipeline_run",
        "detail": f"Qualified {qualified_count} leads and sent {outreach_generated} outreach sequences.",
        "created_at": _now_iso(),
    }
    state["pipeline_logs"].append(log_entry)
    save_state(state)
    return {
        "qualified_count": qualified_count,
        "outreach_generated": outreach_generated,
        "analytics": compute_analytics(state),
    }


@app.get("/api/v1/pipeline/logs")
def list_pipeline_logs() -> list[dict[str, Any]]:
    return load_state()["pipeline_logs"]


@app.get("/api/v1/analytics")
def get_analytics() -> dict[str, Any]:
    return compute_analytics(load_state())


DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Envior Sales Pipeline — Conversion Analytics & Dashboard</title>
  <style>
    :root {
      --bg: #0b1020;
      --panel: #131a2e;
      --border: #253052;
      --text: #e6ecf8;
      --muted: #93a3c7;
      --accent: #4f8cff;
      --success: #22c55e;
      --danger: #ef4444;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }
    header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 1rem 1.5rem;
      border-bottom: 1px solid var(--border);
      background: var(--panel);
      flex-wrap: wrap;
      gap: 0.75rem;
    }
    h1 { margin: 0; font-size: 1.25rem; }
    main { max-width: 1200px; margin: 0 auto; padding: 1.5rem; display: grid; gap: 1.25rem; }
    .kpi-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 1rem; }
    .card {
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1rem;
    }
    .kpi-label { font-size: 0.8rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
    .kpi-value { font-size: 1.75rem; font-weight: 700; margin-top: 0.25rem; }
    .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 1.25rem; }
    form { display: grid; gap: 0.6rem; }
    input, select, textarea {
      width: 100%;
      padding: 0.55rem 0.7rem;
      border-radius: 6px;
      border: 1px solid var(--border);
      background: var(--bg);
      color: var(--text);
    }
    button {
      padding: 0.55rem 0.9rem;
      border-radius: 6px;
      border: none;
      background: var(--accent);
      color: #fff;
      font-weight: 600;
      cursor: pointer;
    }
    button.secondary { background: #263356; }
    button.danger { background: var(--danger); }
    table { width: 100%; border-collapse: collapse; font-size: 0.9rem; }
    th, td { text-align: left; padding: 0.55rem; border-bottom: 1px solid var(--border); }
    th { color: var(--muted); font-weight: 600; }
    .badge {
      display: inline-block;
      padding: 0.15rem 0.5rem;
      border-radius: 999px;
      font-size: 0.75rem;
      background: #1e2a4a;
      color: var(--accent);
    }
    .status-bar { font-size: 0.85rem; color: var(--success); min-height: 1.25rem; }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Envior Sales Pipeline — Conversion Analytics</h1>
      <div class="status-bar" id="status-msg">Ready</div>
    </div>
    <div>
      <button type="button" id="run-pipeline-btn">Run Autonomous Lead Pipeline</button>
      <button type="button" class="secondary" id="refresh-btn">Refresh Data</button>
    </div>
  </header>

  <main>
    <section class="kpi-grid" aria-label="KPI Cards">
      <div class="card"><div class="kpi-label">Total Leads</div><div class="kpi-value" id="kpi-total-leads">0</div></div>
      <div class="card"><div class="kpi-label">Qualified Rate</div><div class="kpi-value" id="kpi-qualified-rate">0%</div></div>
      <div class="card"><div class="kpi-label">Outreach Sent</div><div class="kpi-value" id="kpi-outreach-sent">0</div></div>
      <div class="card"><div class="kpi-label">Replies</div><div class="kpi-value" id="kpi-replies">0</div></div>
      <div class="card"><div class="kpi-label">Projected Pipeline Value</div><div class="kpi-value" id="kpi-pipeline-value">$0</div></div>
    </section>

    <section class="grid-2">
      <div class="card">
        <h2>Lead Composer</h2>
        <form id="lead-form">
          <input name="name" placeholder="Lead Name" required />
          <input name="company" placeholder="Company" required />
          <input name="role" placeholder="Role (e.g. CTO, VP Engineering)" required />
          <input name="industry" placeholder="Industry" required />
          <input name="email" type="email" placeholder="Email" />
          <textarea name="pain_point" rows="2" placeholder="Pain Point" required></textarea>
          <select name="product_id" id="lead-product-select"></select>
          <button type="submit">Add Lead</button>
        </form>
      </div>

      <div class="card">
        <h2>Product Offer Catalog</h2>
        <form id="product-form">
          <input name="name" placeholder="Product Name" required />
          <input name="value_prop" placeholder="Value Proposition" required />
          <input name="price_monthly" type="number" min="0" step="1" placeholder="Monthly Price (USD)" required />
          <input name="target_icp" placeholder="Target ICP" required />
          <button type="submit">Add Offer</button>
        </form>
        <div id="product-list" style="margin-top: 0.75rem;"></div>
      </div>
    </section>

    <section class="card">
      <h2>Pipeline CRM &amp; Lead Board</h2>
      <table>
        <thead>
          <tr><th>Lead</th><th>Company</th><th>ICP Score</th><th>Stage</th><th>Actions</th></tr>
        </thead>
        <tbody id="lead-table-body"></tbody>
      </table>
    </section>

    <section class="grid-2">
      <div class="card">
        <h2>Outreach Sequencer</h2>
        <form id="sequence-form">
          <select name="lead_id" id="seq-lead-select" required></select>
          <select name="product_id" id="seq-product-select" required></select>
          <input name="subject" placeholder="Subject Line" required />
          <textarea name="body" rows="2" placeholder="Personalized Outreach Message" required></textarea>
          <select name="mode">
            <option value="human-review">Human Review</option>
            <option value="auto-send">Auto-Send</option>
          </select>
          <button type="submit">Create Sequence</button>
        </form>
      </div>

      <div class="card">
        <h2>Recent Sequences &amp; Pipeline Logs</h2>
        <div id="sequence-list"></div>
      </div>
    </section>
  </main>

  <script>
    const STAGES = ["New", "Qualified", "Contacted", "Replied", "Demo", "Won"];
    const setStatus = (msg) => { document.getElementById("status-msg").textContent = msg; };

    async function api(path, options = {}) {
      const res = await fetch(path, {
        headers: { "Content-Type": "application/json" },
        ...options,
      });
      if (!res.ok) throw new Error(`Request failed: ${res.status}`);
      return res.json();
    }

    async function refreshAll() {
      const [analytics, products, leads, sequences] = await Promise.all([
        api("/api/v1/analytics"),
        api("/api/v1/products"),
        api("/api/v1/leads"),
        api("/api/v1/sequences"),
      ]);

      document.getElementById("kpi-total-leads").textContent = analytics.total_leads;
      document.getElementById("kpi-qualified-rate").textContent = `${analytics.qualified_rate}%`;
      document.getElementById("kpi-outreach-sent").textContent = analytics.outreach_sent;
      document.getElementById("kpi-replies").textContent = analytics.replies;
      document.getElementById("kpi-pipeline-value").textContent = `$${Number(analytics.projected_pipeline_value).toLocaleString()}`;

      const prodOptions = products.map((p) => `<option value="${p.id}">${p.name} ($${p.price_monthly}/mo)</option>`).join("");
      document.getElementById("lead-product-select").innerHTML = prodOptions;
      document.getElementById("seq-product-select").innerHTML = prodOptions;
      document.getElementById("product-list").innerHTML = products
        .map((p) => `<div style="padding:0.35rem 0;border-bottom:1px solid var(--border);"><strong>${p.name}</strong> — $${p.price_monthly}/mo <span class="badge">${p.target_icp}</span></div>`)
        .join("");

      document.getElementById("seq-lead-select").innerHTML = leads
        .map((l) => `<option value="${l.id}">${l.name} (${l.company})</option>`)
        .join("");

      const tbody = document.getElementById("lead-table-body");
      tbody.innerHTML = leads.map((l) => {
        const nextIdx = Math.min(STAGES.indexOf(l.stage) + 1, STAGES.length - 1);
        const nextStage = STAGES[nextIdx];
        return `<tr>
          <td>${l.name}<br/><small style="color:var(--muted)">${l.role}</small></td>
          <td>${l.company}</td>
          <td><span class="badge">${l.icp_score}</span></td>
          <td>${l.stage}</td>
          <td>
            <button type="button" class="secondary" data-advance-id="${l.id}" data-next-stage="${nextStage}">Advance</button>
            <button type="button" class="danger" data-delete-id="${l.id}">Delete</button>
          </td>
        </tr>`;
      }).join("");

      tbody.querySelectorAll("[data-advance-id]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          await api(`/api/v1/leads/${btn.dataset.advanceId}/stage`, {
            method: "PATCH",
            body: JSON.stringify({ stage: btn.dataset.nextStage }),
          });
          setStatus(`Moved lead to ${btn.dataset.nextStage}`);
          await refreshAll();
        });
      });

      tbody.querySelectorAll("[data-delete-id]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          await api(`/api/v1/leads/${btn.dataset.deleteId}`, { method: "DELETE" });
          setStatus("Lead deleted");
          await refreshAll();
        });
      });

      document.getElementById("sequence-list").innerHTML = sequences
        .slice(-6)
        .reverse()
        .map((s) => `<div style="padding:0.4rem 0;border-bottom:1px solid var(--border);"><strong>${s.subject}</strong> <span class="badge">${s.status}</span></div>`)
        .join("");
    }

    document.getElementById("run-pipeline-btn").addEventListener("click", async () => {
      const result = await api("/api/v1/pipeline/run", { method: "POST" });
      setStatus(`Pipeline run: ${result.qualified_count} qualified, ${result.outreach_generated} outreach sent.`);
      await refreshAll();
    });

    document.getElementById("refresh-btn").addEventListener("click", async () => {
      await refreshAll();
      setStatus("Refreshed");
    });

    document.getElementById("lead-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const data = Object.fromEntries(new FormData(e.target).entries());
      await api("/api/v1/leads", { method: "POST", body: JSON.stringify(data) });
      e.target.reset();
      setStatus("Lead added");
      await refreshAll();
    });

    document.getElementById("product-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const data = Object.fromEntries(new FormData(e.target).entries());
      data.price_monthly = Number(data.price_monthly);
      await api("/api/v1/products", { method: "POST", body: JSON.stringify(data) });
      e.target.reset();
      setStatus("Offer added");
      await refreshAll();
    });

    document.getElementById("sequence-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const data = Object.fromEntries(new FormData(e.target).entries());
      await api("/api/v1/sequences", { method: "POST", body: JSON.stringify(data) });
      e.target.reset();
      setStatus("Sequence created");
      await refreshAll();
    });

    refreshAll();
  </script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
def dashboard() -> HTMLResponse:
    return HTMLResponse(content=DASHBOARD_HTML)


@app.get("/api/v1/leads/export")
def export_leads(format: str = "json") -> Any:
    """Export all leads as JSON or CSV."""
    import csv
    import io

    state = load_state()
    leads = state.get("leads", [])
    if format.lower() == "csv":
        buf = io.StringIO()
        fieldnames = [
            "id",
            "name",
            "company",
            "role",
            "industry",
            "stage",
            "email",
            "intent_signal",
            "created_at",
        ]
        writer = csv.DictWriter(buf, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for lead in leads:
            writer.writerow(lead)
        return PlainTextResponse(
            content=buf.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=leads.csv"},
        )
    return {"count": len(leads), "leads": leads}


@app.get("/api/v1/activity")
def get_activity(limit: int = 20) -> dict[str, Any]:
    """Return recent pipeline activity across leads, sequences, and products."""
    state = load_state()
    events: list[dict[str, Any]] = []
    for lead in state.get("leads", []):
        events.append(
            {
                "type": "lead",
                "id": lead.get("id"),
                "label": f"{lead.get('name', 'Unknown')} ({lead.get('company', '')})",
                "stage": lead.get("stage", "New"),
                "timestamp": lead.get("updated_at") or lead.get("created_at", ""),
            }
        )
    for seq in state.get("sequences", []):
        events.append(
            {
                "type": "sequence",
                "id": seq.get("id"),
                "label": seq.get("subject", "Outreach sequence"),
                "stage": seq.get("status", "draft"),
                "timestamp": seq.get("created_at", ""),
            }
        )
    events.sort(key=lambda e: str(e.get("timestamp", "")), reverse=True)
    return {"count": len(events[:limit]), "events": events[:limit]}
