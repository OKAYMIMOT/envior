"""FastAPI control plane & UI shell for AtlasDesk (PR 1.0)."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.responses import HTMLResponse

from .models import WorkspaceState

app = FastAPI(title="AtlasDesk", version="0.1.0")

_STATE = WorkspaceState()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "atlasdesk", "pr": "1.0"}


@app.get("/api/v1/workspace/state", response_model=WorkspaceState)
def get_workspace_state() -> WorkspaceState:
    return _STATE


@app.put("/api/v1/workspace/state", response_model=WorkspaceState)
def put_workspace_state(payload: WorkspaceState) -> WorkspaceState:
    global _STATE
    _STATE = payload
    return _STATE


@app.get("/ui", response_class=HTMLResponse)
def workspace_ui() -> str:
    return """<!doctype html>
<html lang="en" data-theme="warm-paper">
  <head>
    <meta charset="utf-8" />
    <title>AtlasDesk — Unified Workspace Shell</title>
    <style>
      :root, [data-theme="warm-paper"] {
        --bg-canvas: #faf7f2; --bg-surface: #ffffff; --text-primary: #1f1d1a;
        --border-subtle: #e5ddd0; --accent-primary: #b45309;
      }
      [data-theme="deep-ink"] {
        --bg-canvas: #0f1419; --bg-surface: #171e26; --text-primary: #f1f5f9;
        --border-subtle: #2b3845; --accent-primary: #f59e0b;
      }
      body { margin: 0; font-family: Inter, sans-serif; background: var(--bg-canvas); color: var(--text-primary); }
      .shell { display: grid; grid-template-columns: 240px 1fr; min-height: 100vh; }
      aside { background: var(--bg-surface); border-right: 1px solid var(--border-subtle); padding: 24px 16px; }
      main { padding: 32px; }
    </style>
  </head>
  <body>
    <div class="shell">
      <aside><strong>AtlasDesk</strong><p>Warm Paper / Deep Ink</p></aside>
      <main><h1>Unified Workspace Shell</h1><p>Local-first Focus, Habits &amp; Spatial Research.</p></main>
    </div>
  </body>
</html>"""
