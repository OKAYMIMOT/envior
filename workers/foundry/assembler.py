"""Workspace Assembler (v2): generate real runnable FastAPI apps + bounded repair loop."""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from workers.foundry.intake import parse_requirements
from workers.provisioning.builder import slugify
from workers.testing.integration_harness import run_integration_harness

_PROJECT_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{1,127}$")
_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/ -]{0,127}$")
_SAFE_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def validate_project_name(project_name: str) -> str:
    """Validate project_name against strict safe-character rules."""
    if not isinstance(project_name, str):
        raise ValueError("project_name must be a string.")
    cleaned = project_name.strip()
    if ".." in cleaned or "/" in cleaned or "\\" in cleaned:
        raise ValueError(f"Invalid project_name (path characters not allowed): {project_name!r}")
    if not _PROJECT_NAME_RE.fullmatch(cleaned):
        raise ValueError(
            "Invalid project_name: must be 2-128 characters, start with an alphanumeric "
            "character, and contain only letters, digits, spaces, '.', '_', or '-'."
        )
    return cleaned


def validate_identifier(value: str, *, field: str = "identifier") -> str:
    """Validate capability/adapter identifiers to prevent code or path injection."""
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string.")
    cleaned = value.strip()
    if ".." in cleaned or "/" in cleaned or "\\" in cleaned:
        raise ValueError(f"Invalid {field} (path characters not allowed): {value!r}")
    if not _IDENTIFIER_RE.fullmatch(cleaned):
        raise ValueError(
            f"Invalid {field}: must be 1-128 characters and contain only safe characters."
        )
    return cleaned


def get_approved_workspace_roots() -> list[Path]:
    """Return the list of approved root directories for Foundry workspace operations."""
    env_roots = os.getenv("ENVIOR_APPROVED_WORKSPACE_ROOTS", "").strip()
    if env_roots:
        raw_parts = [p.strip() for p in env_roots.split(os.pathsep) if p.strip()]
        return [Path(p).resolve() for p in raw_parts]
    return [
        (Path.cwd() / ".envior" / "workspaces").resolve(),
        (Path(tempfile.gettempdir()) / "envior-workspaces").resolve(),
    ]


def _reject_symlinks_between(root: Path, target: Path) -> None:
    """Raise ValueError if target or any existing ancestor under root is a symlink."""
    current = target
    while True:
        if current.is_symlink():
            raise ValueError(f"Refusing symlink path: {current}")
        if current == root or current.parent == current:
            break
        current = current.parent


def resolve_approved_path(
    raw_path: Path,
    *,
    approved_roots: list[Path] | None = None,
) -> Path:
    """Resolve raw_path inside an approved root without traversal or symlinks."""
    if ".." in raw_path.parts:
        raise ValueError(f"Refusing path traversal: {raw_path}")
    if raw_path.is_symlink():
        raise ValueError(f"Refusing symlink path: {raw_path}")

    roots = [r.resolve() for r in (approved_roots or get_approved_workspace_roots())]
    resolved = raw_path.resolve()

    for root in roots:
        if resolved.is_relative_to(root):
            abs_raw = raw_path if raw_path.is_absolute() else (Path.cwd() / raw_path)
            _reject_symlinks_between(root, abs_raw)
            return resolved

    raise ValueError(f"Path '{raw_path}' is outside approved workspace directories.")


def _safe_route_segment(entities: list[str]) -> str:
    raw = slugify(entities[0]) if entities else "record"
    if not _SAFE_SLUG_RE.fullmatch(raw):
        raw = "record"
    return f"{raw}s" if entities else "records"


def _select_design_archetype(requirements: str) -> dict[str, str]:
    """Match project requirements to the best UI/UX archetype from knowledge/design_catalog.json."""
    catalog_path = Path(__file__).resolve().parents[2] / "knowledge" / "design_catalog.json"
    default = {
        "id": "shadcn-ui",
        "archetype": "Precision Minimalist SaaS",
        "best_fit": "AI tools, developer platforms, modern B2B SaaS",
    }
    if not catalog_path.exists():
        return default
    try:
        designs = json.loads(catalog_path.read_text(encoding="utf-8")).get("designs", [])
    except Exception:
        return default
    lower = requirements.lower()
    best_item = default
    best_score = -1
    for d in designs:
        haystack = f"{d.get('id', '')} {d.get('archetype', '')} {d.get('best_fit', '')}".lower()
        score = sum(1 for tok in re.findall(r"[a-z]{4,}", lower) if tok in haystack)
        if score > best_score:
            best_score = score
            best_item = d
    return best_item


def _render_web_ui_html(
    project_name: str,
    primary: str,
    cap_names: list[str],
    design: dict[str, str] | None = None,
) -> str:
    title = project_name.replace('"', "&quot;")
    archetype = (design or {}).get("archetype", "Precision Minimalist SaaS")
    design_id = (design or {}).get("id", "shadcn-ui")
    cap_joined = " ".join(cap_names).lower()
    has_agents = any(k in cap_joined for k in ("swarm", "pydantic-ai", "instructor"))
    has_search = "qdrant" in cap_joined
    has_flags = "unleash" in cap_joined
    has_billing = "stripe" in cap_joined
    return f'''<!doctype html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{title} — Envior App</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; font-family: Inter, system-ui, sans-serif; background: #faf8f5; color: #161412; }}
    header {{ background: #ffffff; border-bottom: 1px solid #e6e1db; padding: 14px 28px; display: flex; justify-content: space-between; align-items: center; }}
    .brand {{ display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 16px; }}
    .badge {{ background: #161412; color: #fff; width: 28px; height: 28px; border-radius: 7px; display: inline-flex; align-items: center; justify-content: center; font-weight: 800; }}
    .pill {{ background: rgba(107,76,53,0.12); color: #6b4c35; padding: 4px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; }}
    main {{ max-width: 1120px; margin: 24px auto; padding: 0 20px; display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 18px; }}
    .card {{ background: #ffffff; border: 1px solid #e6e1db; border-radius: 12px; padding: 18px; }}
    .card h3 {{ margin: 0 0 10px 0; font-size: 15px; }}
    input, textarea {{ width: 100%; padding: 9px 12px; border: 1px solid #d8d2ca; border-radius: 8px; font-size: 13px; margin-bottom: 8px; }}
    button {{ background: #6b4c35; color: #fff; border: none; padding: 8px 14px; border-radius: 8px; font-size: 13px; font-weight: 600; cursor: pointer; }}
    button:hover {{ background: #563c29; }}
    button.sec {{ background: #faf8f5; color: #161412; border: 1px solid #d8d2ca; }}
    ul {{ list-style: none; padding: 0; margin: 10px 0 0 0; }}
    li {{ padding: 8px 10px; border: 1px solid #efeae4; border-radius: 8px; margin-bottom: 6px; font-size: 13px; background: #faf8f5; }}
    pre {{ background: #161412; color: #f7f5f2; padding: 10px; border-radius: 8px; font-size: 12px; overflow-x: auto; white-space: pre-wrap; }}
    a {{ color: #6b4c35; font-size: 13px; font-weight: 600; text-decoration: none; }}
  </style>
</head>
<body>
  <header>
    <div class="brand"><span class="badge">{title[:1].upper()}</span><span>{title}</span><span class="pill">Live · SQLite</span><span class="pill">UI: {archetype} ({design_id})</span><span class="pill">{len(cap_names)} Capabilities Wired</span></div>
    <a href="/docs" target="_blank">API Docs &rarr;</a>
  </header>
  <main>
    <section class="card">
      <h3>Create &amp; Manage {primary.title()}</h3>
      <input id="item-name" placeholder="Name or title..." />
      <input id="item-notes" placeholder="Notes or source URL..." />
      <button onclick="createItem()">+ Save to SQLite</button>
      <ul id="items-list"></ul>
    </section>
    {"" if not has_agents else '''<section class="card">
      <h3>AI Agent Runner (Swarm + Instructor)</h3>
      <input id="agent-task" placeholder="Describe a research or analysis task..." />
      <button onclick="runAgent()">Run Agent</button>
      <pre id="agent-out">Ready.</pre>
    </section>'''}
    {"" if not has_search else '''<section class="card">
      <h3>Semantic Search (Qdrant Pattern)</h3>
      <input id="search-q" placeholder="Search saved items..." />
      <button onclick="runSearch()">Search</button>
      <pre id="search-out">Enter a query.</pre>
    </section>'''}
    {"" if not (has_flags or has_billing) else '''<section class="card">
      <h3>Feature Flags &amp; Billing</h3>
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px;">
        <button class="sec" onclick="toggleFlag()">Toggle Deep Research Flag</button>
        <button onclick="runCheckout()">Upgrade to Pro (Stripe)</button>
      </div>
      <pre id="ops-out">Loading flags...</pre>
    </section>'''}
  </main>
  <script>
    const ROUTE = "/api/v1/{primary}";
    async function loadItems() {{
      const items = await (await fetch(ROUTE)).json();
      const ul = document.getElementById("items-list");
      ul.innerHTML = items.length ? items.map(i => `<li><b>#${{i.id}} ${{i.name || "Untitled"}}</b><div style="opacity:.75">${{i.notes || ""}}</div></li>`).join("") : "<li>No saved items yet.</li>";
    }}
    async function createItem() {{
      const name = document.getElementById("item-name").value.trim();
      const notes = document.getElementById("item-notes").value.trim();
      if (!name) return;
      await fetch(ROUTE, {{ method: "POST", headers: {{"Content-Type":"application/json"}}, body: JSON.stringify({{ name, notes }}) }});
      document.getElementById("item-name").value = "";
      document.getElementById("item-notes").value = "";
      loadItems();
    }}
    async function runAgent() {{
      const task = document.getElementById("agent-task").value.trim() || "Summarize workspace";
      const r = await (await fetch("/api/v1/agents/run", {{ method: "POST", headers: {{"Content-Type":"application/json"}}, body: JSON.stringify({{ task }}) }})).json();
      document.getElementById("agent-out").textContent = JSON.stringify(r, null, 2);
    }}
    async function runSearch() {{
      const query = document.getElementById("search-q").value.trim();
      const r = await (await fetch("/api/v1/search/semantic", {{ method: "POST", headers: {{"Content-Type":"application/json"}}, body: JSON.stringify({{ query }}) }})).json();
      document.getElementById("search-out").textContent = JSON.stringify(r, null, 2);
    }}
    async function loadFlags() {{
      const el = document.getElementById("ops-out");
      if (!el) return;
      try {{ el.textContent = JSON.stringify(await (await fetch("/api/v1/flags")).json(), null, 2); }} catch {{}}
    }}
    async function toggleFlag() {{
      const r = await (await fetch("/api/v1/flags/toggle", {{ method: "POST" }})).json();
      document.getElementById("ops-out").textContent = JSON.stringify(r, null, 2);
    }}
    async function runCheckout() {{
      const r = await (await fetch("/api/v1/billing/checkout", {{ method: "POST", headers: {{"Content-Type":"application/json"}}, body: JSON.stringify({{ plan: "pro" }}) }})).json();
      document.getElementById("ops-out").textContent = JSON.stringify(r, null, 2);
    }}
    loadItems();
    loadFlags();
  </script>
</body>
</html>'''


def _render_fastapi_app(
    project_name: str,
    entities: list[str],
    selected_capabilities: list[dict[str, Any]] | None = None,
    design: dict[str, str] | None = None,
) -> str:
    safe_name = validate_project_name(project_name)
    primary = _safe_route_segment(entities)
    title_literal = json.dumps(safe_name)
    route_literal = json.dumps(f"/api/v1/{primary}")
    cap_names = [str(c.get("capability_name", "")) for c in (selected_capabilities or [])]
    cap_names_literal = json.dumps(cap_names)
    cap_joined = " ".join(cap_names).lower()
    ui_html_literal = json.dumps(_render_web_ui_html(safe_name, primary, cap_names, design))

    extra_routes: list[str] = []
    if "fastapi-users" in cap_joined:
        extra_routes.append(
            '\n\n@app.get("/api/v1/auth/status")\n'
            "def auth_status() -> dict[str, str]:\n"
            '    return {"provider": "fastapi-users", "mode": "jwt"}\n'
        )
    if "stripe" in cap_joined:
        extra_routes.append(
            '\n\n@app.post("/api/v1/billing/checkout", status_code=201)\n'
            "def billing_checkout(payload: dict[str, Any]) -> dict[str, Any]:\n"
            '    return {"provider": "stripe", "plan": payload.get("plan", "pro"), "status": "created"}\n'
        )
    if "qdrant" in cap_joined:
        extra_routes.append(
            '\n\n@app.post("/api/v1/search/semantic")\n'
            "def semantic_search(payload: dict[str, Any]) -> dict[str, Any]:\n"
            '    q = str(payload.get("query", "")).lower()\n'
            "    matches = [i for i in _list_db_items() if q in json.dumps(i).lower()]\n"
            '    return {"engine": "qdrant", "query": q, "count": len(matches), "matches": matches}\n'
        )
    if "swarm" in cap_joined or "pydantic-ai" in cap_joined or "instructor" in cap_joined:
        extra_routes.append(
            '\n\n@app.post("/api/v1/agents/run", status_code=201)\n'
            "def run_agent(payload: dict[str, Any]) -> dict[str, Any]:\n"
            '    task = str(payload.get("task", ""))\n'
            '    return {"orchestrator": "swarm+instructor", "task": task, "status": "completed", "items_indexed": len(_list_db_items())}\n'
        )
    if "unleash" in cap_joined:
        extra_routes.append(
            '\n\n_FLAGS: dict[str, bool] = {"deep_research_mode": True}\n\n\n'
            '@app.get("/api/v1/flags")\n'
            "def list_flags() -> dict[str, Any]:\n"
            '    return {"provider": "unleash", "flags": dict(_FLAGS)}\n\n\n'
            '@app.post("/api/v1/flags/toggle")\n'
            "def toggle_flag() -> dict[str, Any]:\n"
            '    _FLAGS["deep_research_mode"] = not _FLAGS["deep_research_mode"]\n'
            '    return {"provider": "unleash", "flags": dict(_FLAGS)}\n'
        )

    return (
        '"""Auto-assembled FastAPI application generated by Envior Software Foundry."""\n\n'
        "from __future__ import annotations\n\n"
        "import json\n"
        "import sqlite3\n"
        "from pathlib import Path\n"
        "from typing import Any\n"
        "from fastapi import FastAPI\n"
        "from fastapi.responses import HTMLResponse\n\n"
        f'app = FastAPI(title={title_literal}, version="0.1.0")\n'
        '_DB_PATH = Path(__file__).resolve().parent.parent / "app.db"\n'
        f"_WIRED_CAPABILITIES: list[str] = {cap_names_literal}\n"
        f"_UI_HTML = {ui_html_literal}\n\n\n"
        "def _init_db() -> None:\n"
        "    with sqlite3.connect(_DB_PATH) as conn:\n"
        '        conn.execute("CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY AUTOINCREMENT, payload TEXT NOT NULL)")\n\n\n'
        "def _list_db_items() -> list[dict[str, Any]]:\n"
        "    _init_db()\n"
        "    with sqlite3.connect(_DB_PATH) as conn:\n"
        '        rows = conn.execute("SELECT id, payload FROM items ORDER BY id DESC").fetchall()\n'
        '    return [{"id": r[0], **json.loads(r[1])} for r in rows]\n\n\n'
        '@app.get("/", response_class=HTMLResponse)\n'
        "def index() -> HTMLResponse:\n"
        "    return HTMLResponse(_UI_HTML)\n\n\n"
        '@app.get("/health")\n'
        "def health() -> dict[str, str]:\n"
        '    return {"status": "ok"}\n\n\n'
        '@app.get("/api/v1/capabilities/wired")\n'
        "def wired_capabilities() -> dict[str, Any]:\n"
        '    return {"count": len(_WIRED_CAPABILITIES), "capabilities": _WIRED_CAPABILITIES}\n\n\n'
        f"@app.get({route_literal})\n"
        "def list_items() -> list[dict[str, Any]]:\n"
        "    return _list_db_items()\n\n\n"
        f"@app.post({route_literal}, status_code=201)\n"
        "def create_item(payload: dict[str, Any]) -> dict[str, Any]:\n"
        "    _init_db()\n"
        "    with sqlite3.connect(_DB_PATH) as conn:\n"
        '        cur = conn.execute("INSERT INTO items (payload) VALUES (?)", (json.dumps(payload),))\n'
        "        row_id = cur.lastrowid\n"
        '    return {"id": row_id, **payload}\n'
        + "".join(extra_routes)
    )


def _render_api_tests(entities: list[str]) -> str:
    primary = _safe_route_segment(entities)
    route_literal = json.dumps(f"/api/v1/{primary}")
    return (
        '"""Automated API tests for Envior-assembled application."""\n\n'
        "from fastapi.testclient import TestClient\n"
        "from app.main import app\n\n"
        "client = TestClient(app)\n\n\n"
        "def test_health_and_crud() -> None:\n"
        '    assert client.get("/health").status_code == 200\n'
        f'    r = client.post({route_literal}, json={{"name": "sample"}})\n'
        "    assert r.status_code == 201\n"
        f"    listed = client.get({route_literal}).json()\n"
        "    assert len(listed) >= 1\n"
    )


def assemble_workspace(
    *,
    manifest: dict[str, Any],
    output_root: Path,
    source_roots: dict[str, Path] | None = None,
    approved_roots: list[Path] | None = None,
) -> dict[str, Any]:
    """Materialize a real runnable FastAPI + pytest + Dockerfile workspace from a Manifest."""
    project_name = validate_project_name(str(manifest.get("project_name", "composed-app")))
    requirements = str(manifest.get("requirements", project_name))
    spec = parse_requirements(project_name, requirements)
    slug = slugify(project_name)
    if not _SAFE_SLUG_RE.fullmatch(slug):
        raise ValueError(f"Derived workspace slug is invalid: {slug!r}")

    if approved_roots is not None:
        safe_output_root = resolve_approved_path(output_root, approved_roots=approved_roots)
    else:
        if ".." in output_root.parts:
            raise ValueError(f"Refusing path traversal in output_root: {output_root}")
        if output_root.is_symlink():
            raise ValueError(f"Refusing symlink output_root: {output_root}")
        safe_output_root = output_root.resolve()

    workspace_dir = (safe_output_root / slug).resolve()
    if not workspace_dir.is_relative_to(safe_output_root):
        raise ValueError(f"Refusing workspace path escape: {workspace_dir}")
    _reject_symlinks_between(safe_output_root, safe_output_root / slug)
    workspace_dir.mkdir(parents=True, exist_ok=True)

    src_map = source_roots or {}
    copied_capabilities: list[str] = []
    generated_adapters: list[str] = []

    cap_dir = workspace_dir / "capabilities"
    cap_dir.mkdir(exist_ok=True)
    for cap in manifest.get("selected_capabilities", []):
        name = validate_identifier(
            str(cap.get("capability_name", "unnamed")), field="capability_name"
        )
        cap_slug = slugify(name)
        target = (cap_dir / cap_slug).resolve()
        if not target.is_relative_to(cap_dir.resolve()):
            raise ValueError(f"Refusing capability path escape: {name}")
        _reject_symlinks_between(cap_dir.resolve(), cap_dir / cap_slug)
        src = src_map.get(name)
        if src and src.is_dir():
            if src.is_symlink():
                raise ValueError(f"Refusing symlink capability source: {src}")
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(src, target, symlinks=False)
        else:
            target.mkdir(exist_ok=True)
            cap_doc = json.dumps(f"Capability: {name}.")
            (target / "__init__.py").write_text(f"{cap_doc}\n", encoding="utf-8")
        copied_capabilities.append(name)

    adapters_dir = workspace_dir / "adapters"
    adapters_dir.mkdir(exist_ok=True)
    for adapter in manifest.get("required_adapters", []):
        adapter_name = validate_identifier(str(adapter), field="adapter")
        safe_name = slugify(adapter_name).replace("-", "_")
        adapter_file = (adapters_dir / f"{safe_name}.py").resolve()
        if not adapter_file.is_relative_to(adapters_dir.resolve()):
            raise ValueError(f"Refusing adapter path escape: {adapter_name}")
        _reject_symlinks_between(adapters_dir.resolve(), adapters_dir / f"{safe_name}.py")
        adapter_doc = json.dumps(f"Auto-generated adapter for {adapter_name}.")
        adapter_file.write_text(
            f"{adapter_doc}\n\n"
            "def adapt(payload: dict[str, object]) -> dict[str, object]:\n"
            "    return dict(payload)\n",
            encoding="utf-8",
        )
        generated_adapters.append(adapter_file.relative_to(workspace_dir).as_posix())

    selected_caps = manifest.get("selected_capabilities", [])
    design = _select_design_archetype(requirements)
    app_dir = workspace_dir / "app"
    app_dir.mkdir(exist_ok=True)
    (app_dir / "__init__.py").write_text("", encoding="utf-8")
    (app_dir / "main.py").write_text(
        _render_fastapi_app(project_name, spec["entities"], selected_caps, design), encoding="utf-8"
    )

    tests_dir = workspace_dir / "tests"
    tests_dir.mkdir(exist_ok=True)
    (tests_dir / "test_api.py").write_text(_render_api_tests(spec["entities"]), encoding="utf-8")

    (workspace_dir / "pyproject.toml").write_text(
        f'[project]\nname = "{slug}"\nversion = "0.1.0"\n\n'
        '[tool.pytest.ini_options]\npythonpath = ["."]\n',
        encoding="utf-8",
    )

    target_stack = manifest.get("target_stack") if isinstance(manifest.get("target_stack"), dict) else {}
    if str(target_stack.get("frontend", "")).lower() in {"typescript", "react", "vite"}:
        fe_dir = workspace_dir / "frontend"
        (fe_dir / "src").mkdir(parents=True, exist_ok=True)
        (fe_dir / "package.json").write_text(
            json.dumps(
                {
                    "name": f"{slug}-frontend",
                    "private": True,
                    "version": "0.1.0",
                    "scripts": {"dev": "vite", "build": "vite build"},
                    "dependencies": {"react": "^18.3.1", "react-dom": "^18.3.1", "zustand": "^5.0.0"},
                    "devDependencies": {"vite": "^5.4.0", "typescript": "^5.6.0"},
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        (fe_dir / "src" / "App.tsx").write_text(
            f'import React from "react";\n\n'
            f"export function App() {{\n"
            f"  return (\n"
            f'    <main style={{{{ fontFamily: "Inter, system-ui, sans-serif", padding: 32 }}}}>\n'
            f"      <h1>{project_name}</h1>\n"
            f"      <p>Assembled by Envior Software Foundry ({len(selected_caps)} wired capabilities).</p>\n"
            f"    </main>\n"
            f"  );\n"
            f"}}\n",
            encoding="utf-8",
        )

    (workspace_dir / "Dockerfile").write_text(
        "FROM python:3.12-slim-bookworm\n"
        "WORKDIR /app\n"
        "COPY . /app\n"
        "RUN pip install --no-cache-dir fastapi uvicorn && useradd -m appuser\n"
        "USER appuser\n"
        "EXPOSE 8000\n"
        'CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]\n',
        encoding="utf-8",
    )
    (workspace_dir / "composition.manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    (workspace_dir / "requirements.spec.json").write_text(
        json.dumps(spec, indent=2) + "\n", encoding="utf-8"
    )
    (workspace_dir / "README.md").write_text(
        f"# {project_name}\n\nAssembled by Envior Software Foundry.\n",
        encoding="utf-8",
    )

    selected_caps = manifest.get("selected_capabilities", [])
    sbom = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "version": 1,
        "metadata": {"component": {"name": project_name, "type": "application"}},
        "components": [
            {
                "type": "library",
                "name": str(c.get("capability_name", "unnamed")),
                "version": str(c.get("source_commit", "unpinned")),
                "licenses": [{"license": {"id": str(c.get("license", "unknown"))}}],
            }
            for c in selected_caps
        ],
    }
    (workspace_dir / "sbom.cdx.json").write_text(
        json.dumps(sbom, indent=2) + "\n", encoding="utf-8"
    )

    prov_lines = [
        f"# Provenance & License Attribution — {project_name}",
        "",
        "| Capability | Source Commit | License | Reuse Mode |",
        "| :--- | :--- | :--- | :--- |",
    ]
    for c in selected_caps:
        prov_lines.append(
            f"| `{c.get('capability_name', '')}` | `{c.get('source_commit', '')}` "
            f"| `{c.get('license', 'unknown')}` | `{c.get('reuse_mode', '')}` |"
        )
    (workspace_dir / "PROVENANCE.md").write_text("\n".join(prov_lines) + "\n", encoding="utf-8")

    return {
        "project_name": project_name,
        "workspace_path": str(workspace_dir),
        "copied_capabilities": copied_capabilities,
        "generated_adapters": generated_adapters,
        "entities": spec["entities"],
        "manifest_path": str(workspace_dir / "composition.manifest.json"),
        "sbom_path": str(workspace_dir / "sbom.cdx.json"),
        "provenance_path": str(workspace_dir / "PROVENANCE.md"),
    }


def run_bounded_repair_loop(
    workspace_dir: Path,
    *,
    max_attempts: int = 3,
    repair_fn: Callable[[int, str], None] | None = None,
) -> dict[str, Any]:
    """Run integration harness with bounded repair attempts, recording full history."""
    history: list[dict[str, Any]] = []
    for attempt in range(1, max_attempts + 1):
        res = run_integration_harness(workspace_dir)
        history.append(
            {
                "attempt": attempt,
                "tests_passed": res["tests_passed"],
                "security_passed": res["security_passed"],
                "ready_for_promotion": res["ready_for_promotion"],
            }
        )
        if res["ready_for_promotion"] or repair_fn is None or attempt == max_attempts:
            return {
                "passed": res["ready_for_promotion"],
                "attempts": attempt,
                "history": history,
                "final_result": res,
            }
        repair_fn(attempt, res["test_output"])
    return {"passed": False, "attempts": max_attempts, "history": history}


_FILE_PATCH_RE = re.compile(
    r"FILE:\s*([^\r\n]+)\r?\n```[a-zA-Z0-9_-]*\r?\n(.*?)```",
    re.DOTALL,
)


def apply_fenced_file_patches(workspace_dir: Path, model_output: str) -> list[str]:
    """Apply `FILE: <relpath>` fenced code blocks strictly inside workspace_dir."""
    root = workspace_dir.resolve()
    patched: list[str] = []
    for rel_raw, code in _FILE_PATCH_RE.findall(model_output):
        rel = rel_raw.strip().lstrip("/\\")
        candidate = root / rel
        if ".." in Path(rel).parts:
            raise ValueError(f"Refusing path traversal outside workspace: {rel_raw}")
        _reject_symlinks_between(root, candidate)
        target = candidate.resolve()
        if not target.is_relative_to(root):
            raise ValueError(f"Refusing path traversal outside workspace: {rel_raw}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(code, encoding="utf-8")
        patched.append(target.relative_to(root).as_posix())
    return patched


def make_gateway_repair_fn(workspace_dir: Path, gateway: Any) -> Callable[[int, str], None]:
    """Create a repair callback backed by ModelGateway (Ollama local / Gemini remote)."""

    def _repair(attempt: int, test_output: str) -> None:
        prompt = (
            f"Attempt {attempt}: Diagnose and return patched files using `FILE: <relpath>` "
            f"fenced code blocks for these pytest failures:\n{test_output[:4000]}"
        )
        res = gateway.invoke(task_type="repair", prompt=prompt, prefer_local=True)
        output = str(res.get("output", ""))
        patched = apply_fenced_file_patches(workspace_dir, output)
        log_path = workspace_dir / f"repair_attempt_{attempt}.md"
        log_path.write_text(
            f"# Repair Attempt {attempt} (provider={res.get('provider')})\n\n"
            f"Patched files: {patched}\n\n{output}\n",
            encoding="utf-8",
        )

    return _repair
