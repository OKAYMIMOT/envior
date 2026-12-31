"""Harborlight-grade runnable workspace scaffolder (shared by Control Plane and Local AI Bridge)."""

from __future__ import annotations

from pathlib import Path


def scaffold_harborlight_grade_app(
    ws_dir: Path, slug: str, title: str, prompt: str
) -> list[str]:
    """Scaffold a complete, runnable, tested FastAPI + SQLite + dark UI workspace."""
    (ws_dir / "app").mkdir(parents=True, exist_ok=True)
    (ws_dir / "tests").mkdir(parents=True, exist_ok=True)
    safe_prompt = prompt[:180].replace('"', "'")

    files: dict[str, str] = {
        "app/__init__.py": f'"""{title} — built by ENVIOR Foundry."""\n',
        "app/models.py": (
            '"""Domain models."""\n\n'
            "from __future__ import annotations\n\n"
            "from pydantic import BaseModel, Field\n\n\n"
            "class RecordCreate(BaseModel):\n"
            "    title: str = Field(min_length=2, max_length=160)\n"
            '    category: str = Field(default="general", max_length=60)\n'
            '    notes: str = Field(default="", max_length=1000)\n\n\n'
            "class RecordRead(BaseModel):\n"
            "    id: str\n"
            "    title: str\n"
            "    category: str\n"
            "    status: str\n"
            "    notes: str\n"
            "    created_at: str\n"
        ),
        "app/store.py": (
            '"""SQLite persistence store."""\n\n'
            "from __future__ import annotations\n\n"
            "import os\n"
            "import sqlite3\n"
            "import uuid\n"
            "from datetime import UTC, datetime\n"
            "from pathlib import Path\n\n"
            "from app.models import RecordCreate, RecordRead\n\n\n"
            "class AppStore:\n"
            "    def __init__(self, db_path: str | None = None) -> None:\n"
            '        self.db_path = db_path or os.getenv("APP_DB_PATH", str(Path(__file__).resolve().parent.parent / "app.db"))\n'
            "        self._init_db()\n\n"
            "    def _connect(self) -> sqlite3.Connection:\n"
            "        conn = sqlite3.connect(self.db_path)\n"
            "        conn.row_factory = sqlite3.Row\n"
            "        return conn\n\n"
            "    def _init_db(self) -> None:\n"
            "        with self._connect() as conn:\n"
            "            conn.execute(\n"
            '                """CREATE TABLE IF NOT EXISTS records (\n'
            "                    id TEXT PRIMARY KEY,\n"
            "                    title TEXT NOT NULL,\n"
            "                    category TEXT NOT NULL,\n"
            "                    status TEXT NOT NULL,\n"
            "                    notes TEXT NOT NULL,\n"
            "                    created_at TEXT NOT NULL\n"
            '                )"""\n'
            "            )\n"
            "            conn.commit()\n\n"
            "    def create(self, payload: RecordCreate) -> RecordRead:\n"
            '        rec_id = f"REC-{uuid.uuid4().hex[:8].upper()}"\n'
            "        now = datetime.now(UTC).isoformat()\n"
            "        with self._connect() as conn:\n"
            "            conn.execute(\n"
            '                "INSERT INTO records (id, title, category, status, notes, created_at) VALUES (?, ?, ?, \'open\', ?, ?)",\n'
            "                (rec_id, payload.title, payload.category, payload.notes, now),\n"
            "            )\n"
            "            conn.commit()\n"
            '            row = conn.execute("SELECT * FROM records WHERE id = ?", (rec_id,)).fetchone()\n'
            "        assert row is not None\n"
            "        return RecordRead(**dict(row))\n\n"
            "    def list_all(self) -> list[RecordRead]:\n"
            "        with self._connect() as conn:\n"
            '            rows = conn.execute("SELECT * FROM records ORDER BY created_at DESC").fetchall()\n'
            "        return [RecordRead(**dict(r)) for r in rows]\n\n"
            "    def complete(self, rec_id: str) -> RecordRead | None:\n"
            "        with self._connect() as conn:\n"
            '            cur = conn.execute("UPDATE records SET status = \'completed\' WHERE id = ?", (rec_id,))\n'
            "            conn.commit()\n"
            "            if cur.rowcount == 0:\n"
            "                return None\n"
            '            row = conn.execute("SELECT * FROM records WHERE id = ?", (rec_id,)).fetchone()\n'
            "        return RecordRead(**dict(row)) if row else None\n"
        ),
        "app/ui.py": (
            f'"""Embeddable HTML UI for {title}."""\n\n'
            "from __future__ import annotations\n\n"
            'UI_HTML = """<!doctype html>\n'
            '<html lang="en"><head><meta charset="utf-8" /><meta name="viewport" content="width=device-width,initial-scale=1" />\n'
            f"<title>{title}</title>\n"
            "<style>:root{--bg:#0c1118;--panel:#141b25;--border:#263244;--text:#e6edf3;--muted:#8b949e;--accent:#10b981;}*{box-sizing:border-box;}body{margin:0;font-family:system-ui,sans-serif;background:var(--bg);color:var(--text);padding:20px;}.card{background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:16px;margin-bottom:14px;}input,textarea{width:100%;background:#0c1118;color:var(--text);border:1px solid var(--border);border-radius:6px;padding:8px;margin:6px 0 10px;}button{background:var(--accent);color:#04130c;border:none;border-radius:6px;padding:8px 14px;font-weight:700;cursor:pointer;}</style>\n"
            f"</head><body><h1>{title}</h1><p style='color:var(--muted);'>{safe_prompt}</p>\n"
            "<div class='card'><form onsubmit='addItem(event)'><input id='title' required placeholder='New item title' /><input id='category' value='core' /><textarea id='notes' rows='2' placeholder='Notes'></textarea><button type='submit'>Create Record</button></form></div>\n"
            "<div class='card'><h3>Records</h3><div id='list'>Loading...</div></div>\n"
            "<script>async function load(){const r=await fetch('/api/v1/records');const d=await r.json();document.getElementById('list').innerHTML=d.length?d.map(x=>`<div style='padding:8px;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;'><div><strong>${x.title}</strong> (${x.category}) — <em>${x.status}</em></div><button type='button' onclick=\\\"done('${x.id}')\\\">Complete</button></div>`).join(''):'<p style=color:var(--muted)>No records yet.</p>';}async function addItem(e){e.preventDefault();await fetch('/api/v1/records',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({title:document.getElementById('title').value,category:document.getElementById('category').value,notes:document.getElementById('notes').value})});e.target.reset();load();}async function done(id){await fetch(`/api/v1/records/${id}/complete`,{method:'POST'});load();}load();</script></body></html>\"\"\"\n"
        ),
        "app/main.py": (
            f'"""FastAPI entrypoint for {title}."""\n\n'
            "from __future__ import annotations\n\n"
            "from fastapi import FastAPI, HTTPException\n"
            "from fastapi.responses import HTMLResponse\n\n"
            "from app.models import RecordCreate, RecordRead\n"
            "from app.store import AppStore\n"
            "from app.ui import UI_HTML\n\n"
            f'app = FastAPI(title="{title}", version="1.0.0")\n'
            "store = AppStore()\n\n\n"
            '@app.get("/health")\n'
            "def health() -> dict[str, str]:\n"
            f'    return {{"status": "ok", "service": "{slug}"}}\n\n\n'
            '@app.get("/", response_class=HTMLResponse)\n'
            "def index() -> HTMLResponse:\n"
            "    return HTMLResponse(UI_HTML)\n\n\n"
            '@app.get("/api/v1/capabilities/wired")\n'
            "def wired() -> dict[str, object]:\n"
            f'    return {{"status": "ok", "service": "{slug}", "capabilities": ["crud-records", "sqlite-persistence", "embeddable-ui"]}}\n\n\n'
            '@app.get("/api/v1/records", response_model=list[RecordRead])\n'
            "def list_records() -> list[RecordRead]:\n"
            "    return store.list_all()\n\n\n"
            '@app.post("/api/v1/records", response_model=RecordRead, status_code=201)\n'
            "def create_record(payload: RecordCreate) -> RecordRead:\n"
            "    return store.create(payload)\n\n\n"
            '@app.post("/api/v1/records/{rec_id}/complete", response_model=RecordRead)\n'
            "def complete_record(rec_id: str) -> RecordRead:\n"
            "    rec = store.complete(rec_id)\n"
            "    if rec is None:\n"
            '        raise HTTPException(status_code=404, detail="Record not found.")\n'
            "    return rec\n"
        ),
        "DESIGN.md": (
            f"# DESIGN.md — {title}\n\n"
            f"- **Goal:** {prompt}\n"
            "- **Background:** `#0c1118` | **Surface:** `#141b25` | **Border:** `#263244` | **Accent:** `#10b981`\n"
            "- **Typography:** `system-ui, sans-serif`\n"
        ),
        "tests/test_app.py": (
            f'"""End-to-end verification tests for {slug}."""\n\n'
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
            "def test_lifecycle_and_ui(tmp_path: Path) -> None:\n"
            '    main_mod.store = AppStore(str(tmp_path / "test.db"))\n'
            "    client = TestClient(main_mod.app)\n"
            '    assert client.get("/health").status_code == 200\n'
            '    assert client.get("/api/v1/capabilities/wired").status_code == 200\n'
            '    assert "Create Record" in client.get("/").text\n'
            '    created = client.post("/api/v1/records", json={"title": "First item", "category": "ops"})\n'
            "    assert created.status_code == 201\n"
            '    rec_id = created.json()["id"]\n'
            '    done = client.post(f"/api/v1/records/{rec_id}/complete")\n'
            "    assert done.status_code == 200\n"
            '    assert done.json()["status"] == "completed"\n'
        ),
    }

    written: list[str] = []
    for rel, content in files.items():
        dest = ws_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
        written.append(rel)
    return written
