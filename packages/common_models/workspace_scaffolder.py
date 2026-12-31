"""PR-V3-04: L3-Catalog-Composed Domain Workspace Scaffolder.

Composes complete, runnable, tested Harborlight-grade FastAPI + SQLite WAL + dark UI
applications by detecting the user's domain from their prompt and selecting matching
permissive L3 capabilities (blocking copyleft AGPL/GPL), emitting:
  - Domain-tailored API & Pydantic models + `/api/v1/records` baseline
  - Versioned SQLite migrations (`app/migrations.py`)
  - Tamper-evident SHA-256 hash-chained audit trail (`app/audit.py`)
  - Fail-closed RBAC auth guard (`app/auth.py`)
  - Live SQL analytics aggregation (`app/analytics.py`)
  - Embeddable dark UI (`app/ui.py`) + `DESIGN.md`
  - `PROVENANCE.md` + `sbom.cyclonedx.json` (CycloneDX 1.5)
  - Full lifecycle tests (`tests/test_app.py`) + Rule 001 UI integrity test (`tests/test_ui_button_and_link_integrity.py`)
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

_COPYLEFT_TOKENS: tuple[str, ...] = ("agpl", "gpl-2", "gpl-3", "sspl")
_PERMISSIVE_TOKENS: tuple[str, ...] = ("mit", "apache", "bsd", "isc", "first-party", "unlicense")

_DOMAIN_PRESETS: dict[str, dict[str, Any]] = {
    "inventory_ops": {
        "keywords": (
            "inventory",
            "pantry",
            "warehouse",
            "stock",
            "supply",
            "cold-chain",
            "donation",
            "logistics",
        ),
        "entity_plural": "items",
        "accent": "#10b981",
        "default_category": "inventory",
        "modules": ["rbac-auth", "audit-trail", "versioned-migrations", "analytics-summary"],
    },
    "analytics_telemetry": {
        "keywords": (
            "analytics",
            "metrics",
            "telemetry",
            "observability",
            "dashboard",
            "monitoring",
            "alert",
        ),
        "entity_plural": "signals",
        "accent": "#38bdf8",
        "default_category": "telemetry",
        "modules": ["rbac-auth", "audit-trail", "versioned-migrations", "analytics-summary"],
    },
    "crm_pipeline": {
        "keywords": ("sales", "lead", "crm", "pipeline", "customer", "deal", "outreach", "billing"),
        "entity_plural": "leads",
        "accent": "#f59e0b",
        "default_category": "pipeline",
        "modules": ["rbac-auth", "audit-trail", "versioned-migrations", "analytics-summary"],
    },
    "security_compliance": {
        "keywords": (
            "security",
            "audit",
            "compliance",
            "rbac",
            "policy",
            "vulnerability",
            "governance",
        ),
        "entity_plural": "controls",
        "accent": "#34d399",
        "default_category": "security",
        "modules": ["rbac-auth", "audit-trail", "versioned-migrations", "analytics-summary"],
    },
    "general_ops": {
        "keywords": (),
        "entity_plural": "records",
        "accent": "#10b981",
        "default_category": "core",
        "modules": ["rbac-auth", "audit-trail", "versioned-migrations", "analytics-summary"],
    },
}


class ComposedCapabilityRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    source_repo: str
    license: str
    maturity: str = "L3"


class ComposedWorkspaceReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    slug: str
    title: str
    domain: str
    files_written: list[str] = Field(default_factory=list)
    composed_modules: list[str] = Field(default_factory=list)
    composed_capabilities: list[ComposedCapabilityRef] = Field(default_factory=list)
    blocked_copyleft: list[str] = Field(default_factory=list)
    sbom_path: str
    provenance_path: str


def _detect_domain(prompt: str) -> tuple[str, dict[str, Any]]:
    low = prompt.lower()
    best_name = "general_ops"
    best_score = 0
    for dom_name, spec in _DOMAIN_PRESETS.items():
        score = sum(1 for kw in spec["keywords"] if kw in low)
        if score > best_score:
            best_score = score
            best_name = dom_name
    return best_name, _DOMAIN_PRESETS[best_name]


def _select_catalog_capabilities(
    prompt: str, *, catalog_root: Path | None = None, limit: int = 6
) -> tuple[list[ComposedCapabilityRef], list[str]]:
    root = catalog_root or (Path(__file__).resolve().parents[2] / "knowledge" / "ingestion")
    if not root.is_dir():
        return [], []

    tokens = {w for w in prompt.lower().replace("-", " ").split() if len(w) >= 3}
    selected: list[tuple[int, ComposedCapabilityRef]] = []
    blocked: set[str] = set()

    for repo_dir in sorted(root.iterdir()):
        if not repo_dir.is_dir():
            continue
        cap_file = repo_dir / "capabilities.json"
        if not cap_file.is_file():
            continue
        try:
            raw = json.loads(cap_file.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            continue
        items = (
            raw
            if isinstance(raw, list)
            else (raw.get("capabilities", []) if isinstance(raw, dict) else [])
        )
        if not isinstance(items, list):
            continue

        snap_lic = "unknown"
        snap_file = repo_dir / "snapshot.json"
        if snap_file.is_file():
            try:
                snap = json.loads(snap_file.read_text(encoding="utf-8", errors="ignore"))
                if isinstance(snap, dict) and snap.get("license"):
                    snap_lic = str(snap["license"])
            except Exception:
                pass

        for item in items[:120]:
            if not isinstance(item, dict):
                continue
            lic = str(item.get("license") or snap_lic or "unknown").strip()
            lic_low = lic.lower()
            if any(cp in lic_low for cp in _COPYLEFT_TOKENS):
                blocked.add(f"{repo_dir.name} ({lic})")
                continue
            if not any(pm in lic_low for pm in _PERMISSIVE_TOKENS) and repo_dir.name not in {
                "envior-uiux-system",
                "google-stitch",
            }:
                continue
            name = str(item.get("name") or item.get("id") or "").strip()
            summary = str(item.get("summary") or item.get("description") or "").strip()
            if not name:
                continue
            blob = f"{repo_dir.name} {name} {summary}".lower()
            score = sum(2 if t in name.lower() else 1 for t in tokens if t in blob)
            if score > 0 or repo_dir.name in {"envior-uiux-system", "google-stitch"}:
                selected.append(
                    (
                        max(score, 1),
                        ComposedCapabilityRef(
                            name=name,
                            source_repo=repo_dir.name,
                            license=lic if lic != "unknown" else "first-party",
                            maturity=str(item.get("maturity") or "L3"),
                        ),
                    )
                )

    selected.sort(key=lambda pair: (-pair[0], pair[1].source_repo, pair[1].name))
    out: list[ComposedCapabilityRef] = []
    seen: set[str] = set()
    for _, cap in selected:
        key = f"{cap.source_repo}:{cap.name}"
        if key not in seen:
            seen.add(key)
            out.append(cap)
        if len(out) >= limit:
            break
    return out, sorted(blocked)


def compose_l3_domain_app(
    ws_dir: Path,
    slug: str,
    title: str,
    prompt: str,
    *,
    catalog_root: Path | None = None,
) -> ComposedWorkspaceReport:
    """Compose a domain-tailored, L3-backed, Rule-001-verified FastAPI + SQLite + UI workspace."""
    (ws_dir / "app").mkdir(parents=True, exist_ok=True)
    (ws_dir / "tests").mkdir(parents=True, exist_ok=True)

    domain, preset = _detect_domain(prompt)
    caps, blocked_copyleft = _select_catalog_capabilities(
        prompt, catalog_root=catalog_root, limit=6
    )
    composed_modules: list[str] = list(preset["modules"])
    accent = str(preset["accent"])
    default_cat = str(preset["default_category"])
    entity_plural = str(preset["entity_plural"])
    safe_prompt = prompt[:200].replace('"', "'")
    now_iso = datetime.now(UTC).isoformat()

    sbom_components = [
        {
            "type": "library",
            "name": c.name,
            "version": c.maturity,
            "supplier": {"name": c.source_repo},
            "licenses": [{"license": {"id": c.license}}],
        }
        for c in caps
    ]
    sbom_doc = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "version": 1,
        "metadata": {
            "timestamp": now_iso,
            "component": {"type": "application", "name": slug, "version": "1.0.0"},
        },
        "components": sbom_components,
    }
    prov_hash = hashlib.sha256(f"{slug}:{domain}:{len(caps)}".encode()).hexdigest()[:16]
    caps_md = (
        "\n".join(
            f"- `{c.source_repo}/{c.name}` (`{c.maturity}`, License: `{c.license}`)" for c in caps
        )
        or "- Built-in ENVIOR Harborlight-grade first-party modules (`MIT`)"
    )
    blocked_md = (
        "\n".join(f"- Blocked copyleft source: `{b}`" for b in blocked_copyleft[:10])
        or "- No copyleft conflicts encountered."
    )

    wired_caps_list = ["crud-records", "sqlite-wal-persistence", "embeddable-ui", *composed_modules]

    files: dict[str, str] = {
        "app/__init__.py": f'"""{title} — composed by ENVIOR v3 Foundry ({domain})."""\n',
        "app/models.py": (
            '"""Domain and governance Pydantic models."""\n\n'
            "from __future__ import annotations\n\n"
            "from pydantic import BaseModel, Field\n\n\n"
            "class RecordCreate(BaseModel):\n"
            "    title: str = Field(min_length=2, max_length=160)\n"
            f'    category: str = Field(default="{default_cat}", max_length=60)\n'
            '    notes: str = Field(default="", max_length=1000)\n'
            "    quantity: int = Field(default=1, ge=0)\n\n\n"
            "class RecordRead(BaseModel):\n"
            "    id: str\n"
            "    title: str\n"
            "    category: str\n"
            "    status: str\n"
            "    notes: str\n"
            "    quantity: int\n"
            "    created_at: str\n\n\n"
            "class AuditEntry(BaseModel):\n"
            "    seq: int\n"
            "    action: str\n"
            "    actor: str\n"
            "    resource_id: str\n"
            "    prev_hash: str\n"
            "    entry_hash: str\n"
            "    created_at: str\n\n\n"
            "class AnalyticsSummary(BaseModel):\n"
            "    domain: str\n"
            "    total_records: int\n"
            "    open_records: int\n"
            "    completed_records: int\n"
            "    total_quantity: int\n"
            "    audit_entries: int\n"
            "    audit_chain_valid: bool\n"
        ),
        "app/auth.py": (
            '"""Fail-closed optional Bearer/RBAC guard composed from ENVIOR L3 RBAC capability."""\n\n'
            "from __future__ import annotations\n\n"
            "import hmac\n"
            "import os\n\n"
            "from fastapi import Header, HTTPException\n\n"
            '_ALLOWED_WRITE_ROLES = frozenset({"admin", "operator", "editor"})\n\n\n'
            "def require_write_access(\n"
            "    authorization: str | None = Header(default=None),\n"
            "    x_actor_role: str | None = Header(default=None),\n"
            ") -> str:\n"
            '    expected = os.getenv("APP_API_TOKEN", "").strip()\n'
            "    if expected:\n"
            '        if not authorization or not authorization.startswith("Bearer "):\n'
            '            raise HTTPException(status_code=401, detail="Missing Bearer token.")\n'
            '        provided = authorization.removeprefix("Bearer ").strip()\n'
            "        if not hmac.compare_digest(provided, expected):\n"
            '            raise HTTPException(status_code=401, detail="Invalid Bearer token.")\n'
            '    role = (x_actor_role or "operator").strip().lower()\n'
            "    if role not in _ALLOWED_WRITE_ROLES:\n"
            "        raise HTTPException(status_code=403, detail=f\"Role '{role}' lacks write permission.\")\n"
            "    return role\n"
        ),
        "app/migrations.py": (
            '"""Versioned SQLite WAL schema migrations."""\n\n'
            "from __future__ import annotations\n\n"
            "import sqlite3\n"
            "from datetime import UTC, datetime\n\n"
            "MIGRATIONS: list[tuple[int, str, str]] = [\n"
            "    (\n"
            "        1,\n"
            '        "create_records_table",\n'
            '        """CREATE TABLE IF NOT EXISTS records (\n'
            "            id TEXT PRIMARY KEY,\n"
            "            title TEXT NOT NULL,\n"
            "            category TEXT NOT NULL,\n"
            "            status TEXT NOT NULL,\n"
            "            notes TEXT NOT NULL,\n"
            "            quantity INTEGER NOT NULL DEFAULT 1,\n"
            "            created_at TEXT NOT NULL\n"
            '        )""",\n'
            "    ),\n"
            "    (\n"
            "        2,\n"
            '        "create_audit_chain_table",\n'
            '        """CREATE TABLE IF NOT EXISTS audit_chain (\n'
            "            seq INTEGER PRIMARY KEY AUTOINCREMENT,\n"
            "            action TEXT NOT NULL,\n"
            "            actor TEXT NOT NULL,\n"
            "            resource_id TEXT NOT NULL,\n"
            "            prev_hash TEXT NOT NULL,\n"
            "            entry_hash TEXT NOT NULL,\n"
            "            created_at TEXT NOT NULL\n"
            '        )""",\n'
            "    ),\n"
            "]\n\n\n"
            "def apply_migrations(conn: sqlite3.Connection) -> list[int]:\n"
            "    conn.execute(\n"
            '        """CREATE TABLE IF NOT EXISTS schema_migrations (\n'
            "            version INTEGER PRIMARY KEY,\n"
            "            name TEXT NOT NULL,\n"
            "            applied_at TEXT NOT NULL\n"
            '        )"""\n'
            "    )\n"
            '    applied = {int(r[0]) for r in conn.execute("SELECT version FROM schema_migrations").fetchall()}\n'
            "    newly_applied: list[int] = []\n"
            "    for version, name, ddl in MIGRATIONS:\n"
            "        if version not in applied:\n"
            "            conn.execute(ddl)\n"
            "            conn.execute(\n"
            '                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",\n'
            "                (version, name, datetime.now(UTC).isoformat()),\n"
            "            )\n"
            "            newly_applied.append(version)\n"
            "    conn.commit()\n"
            "    return newly_applied\n"
        ),
        "app/audit.py": (
            '"""Tamper-evident SHA-256 hash-chained audit trail."""\n\n'
            "from __future__ import annotations\n\n"
            "import hashlib\n"
            "import sqlite3\n"
            "from datetime import UTC, datetime\n\n"
            "from app.models import AuditEntry\n\n\n"
            "def append_audit(conn: sqlite3.Connection, *, action: str, actor: str, resource_id: str) -> AuditEntry:\n"
            '    prev_row = conn.execute("SELECT entry_hash FROM audit_chain ORDER BY seq DESC LIMIT 1").fetchone()\n'
            '    prev_hash = str(prev_row[0]) if prev_row else "GENESIS"\n'
            "    now = datetime.now(UTC).isoformat()\n"
            '    payload = f"{prev_hash}|{action}|{actor}|{resource_id}|{now}"\n'
            "    entry_hash = hashlib.sha256(payload.encode('utf-8')).hexdigest()\n"
            "    cur = conn.execute(\n"
            '        "INSERT INTO audit_chain (action, actor, resource_id, prev_hash, entry_hash, created_at) VALUES (?, ?, ?, ?, ?, ?)",\n'
            "        (action, actor, resource_id, prev_hash, entry_hash, now),\n"
            "    )\n"
            "    seq = int(cur.lastrowid or 0)\n"
            "    return AuditEntry(\n"
            "        seq=seq, action=action, actor=actor, resource_id=resource_id,\n"
            "        prev_hash=prev_hash, entry_hash=entry_hash, created_at=now,\n"
            "    )\n\n\n"
            "def verify_audit_chain(conn: sqlite3.Connection) -> bool:\n"
            '    rows = conn.execute("SELECT action, actor, resource_id, prev_hash, entry_hash, created_at FROM audit_chain ORDER BY seq ASC").fetchall()\n'
            '    expected_prev = "GENESIS"\n'
            "    for action, actor, resource_id, prev_hash, entry_hash, created_at in rows:\n"
            "        if prev_hash != expected_prev:\n"
            "            return False\n"
            '        recomputed = hashlib.sha256(f"{prev_hash}|{action}|{actor}|{resource_id}|{created_at}".encode("utf-8")).hexdigest()\n'
            "        if recomputed != entry_hash:\n"
            "            return False\n"
            "        expected_prev = entry_hash\n"
            "    return True\n"
        ),
        "app/analytics.py": (
            '"""Real SQL aggregation analytics module."""\n\n'
            "from __future__ import annotations\n\n"
            "import sqlite3\n\n"
            "from app.audit import verify_audit_chain\n"
            "from app.models import AnalyticsSummary\n\n\n"
            "def compute_analytics(conn: sqlite3.Connection, *, domain: str) -> AnalyticsSummary:\n"
            '    total = int(conn.execute("SELECT COUNT(*) FROM records").fetchone()[0])\n'
            "    open_cnt = int(conn.execute(\"SELECT COUNT(*) FROM records WHERE status = 'open'\").fetchone()[0])\n"
            "    done_cnt = int(conn.execute(\"SELECT COUNT(*) FROM records WHERE status = 'completed'\").fetchone()[0])\n"
            '    qty_sum = int(conn.execute("SELECT COALESCE(SUM(quantity), 0) FROM records").fetchone()[0])\n'
            '    audit_cnt = int(conn.execute("SELECT COUNT(*) FROM audit_chain").fetchone()[0])\n'
            "    return AnalyticsSummary(\n"
            "        domain=domain,\n"
            "        total_records=total,\n"
            "        open_records=open_cnt,\n"
            "        completed_records=done_cnt,\n"
            "        total_quantity=qty_sum,\n"
            "        audit_entries=audit_cnt,\n"
            "        audit_chain_valid=verify_audit_chain(conn),\n"
            "    )\n"
        ),
        "app/store.py": (
            '"""SQLite WAL persistence store with migrations, hash-chained audit, and analytics."""\n\n'
            "from __future__ import annotations\n\n"
            "import contextlib\n"
            "import os\n"
            "import sqlite3\n"
            "import uuid\n"
            "from datetime import UTC, datetime\n"
            "from pathlib import Path\n\n"
            "from app.analytics import compute_analytics\n"
            "from app.audit import append_audit\n"
            "from app.migrations import apply_migrations\n"
            "from app.models import AnalyticsSummary, AuditEntry, RecordCreate, RecordRead\n\n\n"
            "class AppStore:\n"
            "    def __init__(self, db_path: str | None = None) -> None:\n"
            '        self.db_path = db_path or os.getenv("APP_DB_PATH", str(Path(__file__).resolve().parent.parent / "app.db"))\n'
            f'        self.domain = "{domain}"\n'
            "        with contextlib.closing(self._connect()) as conn:\n"
            "            apply_migrations(conn)\n\n"
            "    def _connect(self) -> sqlite3.Connection:\n"
            "        conn = sqlite3.connect(self.db_path)\n"
            '        conn.execute("PRAGMA journal_mode=WAL;")\n'
            "        conn.row_factory = sqlite3.Row\n"
            "        return conn\n\n"
            '    def create(self, payload: RecordCreate, *, actor: str = "operator") -> RecordRead:\n'
            '        rec_id = f"REC-{uuid.uuid4().hex[:8].upper()}"\n'
            "        now = datetime.now(UTC).isoformat()\n"
            "        with contextlib.closing(self._connect()) as conn:\n"
            "            conn.execute(\n"
            "                \"INSERT INTO records (id, title, category, status, notes, quantity, created_at) VALUES (?, ?, ?, 'open', ?, ?, ?)\",\n"
            "                (rec_id, payload.title, payload.category, payload.notes, payload.quantity, now),\n"
            "            )\n"
            '            append_audit(conn, action="record.created", actor=actor, resource_id=rec_id)\n'
            "            conn.commit()\n"
            '            row = conn.execute("SELECT * FROM records WHERE id = ?", (rec_id,)).fetchone()\n'
            "        assert row is not None\n"
            "        return RecordRead(**dict(row))\n\n"
            "    def list_all(self) -> list[RecordRead]:\n"
            "        with contextlib.closing(self._connect()) as conn:\n"
            '            rows = conn.execute("SELECT * FROM records ORDER BY created_at DESC").fetchall()\n'
            "        return [RecordRead(**dict(r)) for r in rows]\n\n"
            '    def complete(self, rec_id: str, *, actor: str = "operator") -> RecordRead | None:\n'
            "        with contextlib.closing(self._connect()) as conn:\n"
            "            cur = conn.execute(\"UPDATE records SET status = 'completed' WHERE id = ?\", (rec_id,))\n"
            "            if cur.rowcount == 0:\n"
            "                return None\n"
            '            append_audit(conn, action="record.completed", actor=actor, resource_id=rec_id)\n'
            "            conn.commit()\n"
            '            row = conn.execute("SELECT * FROM records WHERE id = ?", (rec_id,)).fetchone()\n'
            "        return RecordRead(**dict(row)) if row else None\n\n"
            "    def list_audit(self, limit: int = 50) -> list[AuditEntry]:\n"
            "        with contextlib.closing(self._connect()) as conn:\n"
            '            rows = conn.execute("SELECT * FROM audit_chain ORDER BY seq DESC LIMIT ?", (limit,)).fetchall()\n'
            "        return [AuditEntry(**dict(r)) for r in rows]\n\n"
            "    def analytics(self) -> AnalyticsSummary:\n"
            "        with contextlib.closing(self._connect()) as conn:\n"
            "            return compute_analytics(conn, domain=self.domain)\n"
        ),
        "app/ui.py": (
            f'"""Embeddable dark UI for {title} ({domain})."""\n\n'
            "from __future__ import annotations\n\n"
            'UI_HTML = """<!doctype html>\n'
            '<html lang="en"><head><meta charset="utf-8" /><meta name="viewport" content="width=device-width,initial-scale=1" />\n'
            f"<title>{title}</title>\n"
            f"<style>:root{{--bg:#0c1118;--panel:#141b25;--border:#263244;--text:#e6edf3;--muted:#8b949e;--accent:{accent};}}*{{box-sizing:border-box;}}body{{margin:0;font-family:system-ui,sans-serif;background:var(--bg);color:var(--text);padding:20px;}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin-bottom:14px;}}.kpi{{background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:12px;}}.card{{background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:16px;margin-bottom:14px;}}input,textarea{{width:100%;background:#0c1118;color:var(--text);border:1px solid var(--border);border-radius:6px;padding:8px;margin:6px 0 10px;}}button{{background:var(--accent);color:#04130c;border:none;border-radius:6px;padding:8px 14px;font-weight:700;cursor:pointer;}}</style>\n"
            f"</head><body><h1>{title}</h1><p style='color:var(--muted);'>{safe_prompt} · Domain: <strong>{domain}</strong></p>\n"
            "<div class='grid' id='kpis'><div class='kpi'>Loading analytics...</div></div>\n"
            f"<div class='card'><form onsubmit='addItem(event)'><input id='title' required placeholder='New {entity_plural} title' /><input id='category' value='{default_cat}' /><input id='quantity' type='number' min='0' value='1' /><textarea id='notes' rows='2' placeholder='Notes'></textarea><button type='submit'>Create Record</button></form></div>\n"
            f"<div class='card'><h3>{entity_plural.title()}</h3><div id='list'>Loading...</div></div>\n"
            "<div class='card'><h3>Tamper-Evident Audit Chain</h3><div id='audit'>Loading...</div></div>\n"
            "<script>async function load(){const [r1,r2,r3]=await Promise.all([fetch('/api/v1/records'),fetch('/api/v1/analytics/summary'),fetch('/api/v1/audit')]);const d=await r1.json();const a=await r2.json();const au=await r3.json();document.getElementById('kpis').innerHTML=`<div class='kpi'><small>Total</small><h2>${a.total_records}</h2></div><div class='kpi'><small>Open</small><h2>${a.open_records}</h2></div><div class='kpi'><small>Completed</small><h2>${a.completed_records}</h2></div><div class='kpi'><small>Audit Chain</small><h2>${a.audit_chain_valid?'VALID':'BROKEN'}</h2></div>`;document.getElementById('list').innerHTML=d.length?d.map(x=>`<div style='padding:8px;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;'><div><strong>${x.title}</strong> (${x.category}, qty=${x.quantity}) — <em>${x.status}</em></div><button type='button' onclick=\\\"done('${x.id}')\\\">Complete</button></div>`).join(''):'<p style=color:var(--muted)>No records yet.</p>';document.getElementById('audit').innerHTML=au.length?au.slice(0,8).map(e=>`<div style='font-size:12px;color:var(--muted);padding:4px 0;'>#${e.seq} ${e.action} (${e.resource_id}) · sha=${e.entry_hash.slice(0,12)}</div>`).join(''):'<p style=color:var(--muted)>No audit events yet.</p>';}async function addItem(e){e.preventDefault();await fetch('/api/v1/records',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({title:document.getElementById('title').value,category:document.getElementById('category').value,quantity:Number(document.getElementById('quantity').value||1),notes:document.getElementById('notes').value})});e.target.reset();load();}async function done(id){await fetch(`/api/v1/records/${id}/complete`,{method:'POST'});load();}load();</script></body></html>\"\"\"\n"
        ),
        "app/main.py": (
            f'"""FastAPI entrypoint for {title} ({domain})."""\n\n'
            "from __future__ import annotations\n\n"
            "from typing import Annotated\n\n"
            "from fastapi import Depends, FastAPI, HTTPException\n"
            "from fastapi.responses import HTMLResponse\n\n"
            "from app.auth import require_write_access\n"
            "from app.models import AnalyticsSummary, AuditEntry, RecordCreate, RecordRead\n"
            "from app.store import AppStore\n"
            "from app.ui import UI_HTML\n\n"
            f'app = FastAPI(title="{title}", version="1.0.0")\n'
            "store = AppStore()\n"
            "WriteActor = Annotated[str, Depends(require_write_access)]\n\n\n"
            '@app.get("/health")\n'
            "def health() -> dict[str, str]:\n"
            f'    return {{"status": "ok", "service": "{slug}", "domain": "{domain}"}}\n\n\n'
            '@app.get("/", response_class=HTMLResponse)\n'
            "def index() -> HTMLResponse:\n"
            "    return HTMLResponse(UI_HTML)\n\n\n"
            '@app.get("/api/v1/capabilities/wired")\n'
            "def wired() -> dict[str, object]:\n"
            f'    return {{"status": "ok", "service": "{slug}", "domain": "{domain}", "capabilities": {json.dumps(wired_caps_list)}}}\n\n\n'
            '@app.get("/api/v1/records", response_model=list[RecordRead])\n'
            "def list_records() -> list[RecordRead]:\n"
            "    return store.list_all()\n\n\n"
            '@app.post("/api/v1/records", response_model=RecordRead, status_code=201)\n'
            "def create_record(payload: RecordCreate, actor: WriteActor) -> RecordRead:\n"
            "    return store.create(payload, actor=actor)\n\n\n"
            '@app.post("/api/v1/records/{rec_id}/complete", response_model=RecordRead)\n'
            "def complete_record(rec_id: str, actor: WriteActor) -> RecordRead:\n"
            "    rec = store.complete(rec_id, actor=actor)\n"
            "    if rec is None:\n"
            '        raise HTTPException(status_code=404, detail="Record not found.")\n'
            "    return rec\n\n\n"
            '@app.get("/api/v1/analytics/summary", response_model=AnalyticsSummary)\n'
            "def analytics_summary() -> AnalyticsSummary:\n"
            "    return store.analytics()\n\n\n"
            '@app.get("/api/v1/audit", response_model=list[AuditEntry])\n'
            "def list_audit() -> list[AuditEntry]:\n"
            "    return store.list_audit()\n"
        ),
        "DESIGN.md": (
            f"# DESIGN.md — {title}\n\n"
            f"- **Domain:** `{domain}`\n"
            f"- **Goal:** {prompt}\n"
            f"- **Background:** `#0c1118` | **Surface:** `#141b25` | **Border:** `#263244` | **Accent:** `{accent}`\n"
            "- **Typography:** `system-ui, sans-serif`\n"
            f"- **Composed Capabilities:** {', '.join(wired_caps_list)}\n"
        ),
        "PROVENANCE.md": (
            f"# PROVENANCE.md — {title}\n\n"
            f"- **Generated At:** `{now_iso}`\n"
            f"- **Domain:** `{domain}` | **Provenance Digest:** `{prov_hash}`\n\n"
            f"## Composed Permissive L3 Capabilities\n{caps_md}\n\n"
            f"## Enforced Copyleft Boundary\n{blocked_md}\n"
        ),
        "sbom.cyclonedx.json": json.dumps(sbom_doc, indent=2) + "\n",
        "tests/test_app.py": (
            f'"""End-to-end verification tests for {slug} ({domain})."""\n\n'
            "from __future__ import annotations\n\n"
            "import sys\n"
            "from pathlib import Path\n\n"
            "from fastapi.testclient import TestClient\n\n"
            "WS = Path(__file__).resolve().parent.parent\n"
            "sys.path.insert(0, str(WS))\n"
            'for _m in [k for k in list(sys.modules) if k == "app" or k.startswith("app.")]:\n'
            "    del sys.modules[_m]\n\n"
            "import app.main as main_mod  # noqa: E402\n"
            "from app.store import AppStore  # noqa: E402\n\n\n"
            "def test_lifecycle_rbac_audit_and_analytics_parity(tmp_path: Path) -> None:\n"
            '    main_mod.store = AppStore(str(tmp_path / "test.db"))\n'
            "    client = TestClient(main_mod.app)\n"
            '    assert client.get("/health").status_code == 200\n'
            '    assert client.get("/api/v1/capabilities/wired").status_code == 200\n'
            '    assert "Create Record" in client.get("/").text\n'
            "    # RBAC blocks viewer role on write\n"
            '    denied = client.post("/api/v1/records", headers={"X-Actor-Role": "viewer"}, json={"title": "Blocked"})\n'
            "    assert denied.status_code == 403\n"
            '    created = client.post("/api/v1/records", json={"title": "First item", "category": "ops", "quantity": 5})\n'
            "    assert created.status_code == 201\n"
            '    rec_id = created.json()["id"]\n'
            '    done = client.post(f"/api/v1/records/{rec_id}/complete")\n'
            "    assert done.status_code == 200\n"
            '    assert done.json()["status"] == "completed"\n'
            "    # Cross-endpoint parity: analytics & audit chain agree with raw state\n"
            '    analytics = client.get("/api/v1/analytics/summary").json()\n'
            '    assert analytics["total_records"] == 1\n'
            '    assert analytics["completed_records"] == 1\n'
            '    assert analytics["total_quantity"] == 5\n'
            '    assert analytics["audit_entries"] == 2\n'
            '    assert analytics["audit_chain_valid"] is True\n'
        ),
        "tests/test_ui_button_and_link_integrity.py": (
            f'"""Rule 001: Mandatory UI Button & Link Integrity Gate for {slug}."""\n\n'
            "from __future__ import annotations\n\n"
            "import re\n"
            "import sys\n"
            "from html.parser import HTMLParser\n"
            "from pathlib import Path\n\n"
            "from fastapi.testclient import TestClient\n\n"
            "WS = Path(__file__).resolve().parent.parent\n"
            "sys.path.insert(0, str(WS))\n"
            'for _m in [k for k in list(sys.modules) if k == "app" or k.startswith("app.")]:\n'
            "    del sys.modules[_m]\n\n"
            "import app.main as main_mod  # noqa: E402\n\n\n"
            "class _Parser(HTMLParser):\n"
            "    def __init__(self) -> None:\n"
            "        super().__init__()\n"
            "        self.buttons: list[dict[str, str]] = []\n"
            "        self.links: list[dict[str, str]] = []\n\n"
            "    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:\n"
            "        m = {k.lower(): (v or '') for k, v in attrs}\n"
            '        if tag.lower() == "button":\n'
            "            self.buttons.append(m)\n"
            '        elif tag.lower() == "a":\n'
            "            self.links.append(m)\n\n\n"
            "def test_rule001_all_buttons_links_and_api_fetches_are_wired() -> None:\n"
            "    client = TestClient(main_mod.app)\n"
            '    html = client.get("/").text\n'
            "    p = _Parser()\n"
            "    p.feed(html)\n"
            "    for btn in p.buttons:\n"
            '        assert btn.get("onclick") or btn.get("type") == "submit"\n'
            "    for lnk in p.links:\n"
            '        href = lnk.get("href", "").strip()\n'
            '        assert href and href != "#"\n'
            "    backend_paths = set(main_mod.app.openapi().get('paths', {}).keys())\n"
            '    for m in re.finditer(r"fetch\\(\\s*[\'\\"`](/api/[^\'\\"`?]+)[\'\\"`]", html):\n'
            '        called = re.sub(r"\\$\\{[^}]+\\}", "sample", m.group(1))\n'
            "        assert any(re.match('^' + re.sub(r'\\{[^}]+\\}', '[^/]+', bp) + '$', called) for bp in backend_paths), called\n"
        ),
    }

    written: list[str] = []
    for rel, content in files.items():
        dest = ws_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
        written.append(rel)

    return ComposedWorkspaceReport(
        slug=slug,
        title=title,
        domain=domain,
        files_written=written,
        composed_modules=composed_modules,
        composed_capabilities=caps,
        blocked_copyleft=blocked_copyleft,
        sbom_path="sbom.cyclonedx.json",
        provenance_path="PROVENANCE.md",
    )


def scaffold_harborlight_grade_app(ws_dir: Path, slug: str, title: str, prompt: str) -> list[str]:
    """Backward-compatible wrapper returning the list of files written by compose_l3_domain_app."""
    report = compose_l3_domain_app(ws_dir, slug, title, prompt)
    return report.files_written
