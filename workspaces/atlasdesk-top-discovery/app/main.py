"""FastAPI control plane & UI shell for AtlasDesk (PR 1.0 + PR 2.0)."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse

from .models import (
    CommandExecutionRequest,
    CommandExecutionResponse,
    CommandItem,
    FieldNote,
    WorkspaceState,
)

app = FastAPI(title="AtlasDesk", version="0.2.0")

_STATE = WorkspaceState()

_COMMANDS: list[CommandItem] = [
    CommandItem(
        id="create-note-insight",
        label="New Insight Note",
        category="note",
        shortcut="N",
        keywords=["note", "create", "insight", "new"],
    ),
    CommandItem(
        id="create-note-source",
        label="New Source Note",
        category="note",
        keywords=["note", "create", "source"],
    ),
    CommandItem(
        id="create-note-question",
        label="New Question Note",
        category="note",
        keywords=["note", "create", "question"],
    ),
    CommandItem(
        id="create-note-hypothesis",
        label="New Hypothesis Note",
        category="note",
        keywords=["note", "create", "hypothesis"],
    ),
    CommandItem(
        id="view-today",
        label="Switch to Today View",
        category="navigation",
        shortcut="Alt+1",
        keywords=["today", "focus", "habits", "view"],
    ),
    CommandItem(
        id="view-canvas",
        label="Switch to Spatial Research Canvas",
        category="navigation",
        shortcut="Alt+2",
        keywords=["canvas", "spatial", "board", "view"],
    ),
    CommandItem(
        id="view-synthesis",
        label="Switch to Synthesis Grid",
        category="navigation",
        shortcut="Alt+3",
        keywords=["synthesis", "grid", "search", "view"],
    ),
    CommandItem(
        id="toggle-theme",
        label="Toggle Theme (Warm Paper / Deep Ink)",
        category="theme",
        shortcut="Alt+T",
        keywords=["theme", "dark", "light", "warm", "ink"],
    ),
    CommandItem(
        id="export-json",
        label="Export Workspace as JSON",
        category="export",
        keywords=["export", "json", "backup"],
    ),
    CommandItem(
        id="export-markdown",
        label="Export Workspace as Markdown",
        category="export",
        keywords=["export", "markdown", "md"],
    ),
]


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


@app.get("/api/v1/commands", response_model=list[CommandItem])
def list_commands(q: str | None = Query(default=None)) -> list[CommandItem]:
    if not q or not q.strip():
        return _COMMANDS
    needle = q.strip().lower()
    return [
        cmd
        for cmd in _COMMANDS
        if needle in cmd.label.lower()
        or needle in cmd.category.lower()
        or any(needle in kw for kw in cmd.keywords)
    ]


@app.post("/api/v1/commands/execute", response_model=CommandExecutionResponse)
def execute_command(payload: CommandExecutionRequest) -> CommandExecutionResponse:
    global _STATE
    cmd_id = payload.command_id

    if cmd_id.startswith("create-note-"):
        kind = cmd_id.removeprefix("create-note-")
        if kind not in {"source", "insight", "question", "hypothesis"}:
            raise HTTPException(status_code=400, detail=f"Unknown note kind: {kind}")
        now = datetime.now(UTC).isoformat()
        note = FieldNote(
            id=f"fn-{len(_STATE.field_notes) + 1}",
            kind=kind,  # type: ignore[arg-type]
            title=(payload.title or f"Untitled {kind}").strip(),
            body="",
            x=120.0,
            y=120.0,
            tags=[kind],
            updated_at=now,
        )
        _STATE = _STATE.model_copy(
            update={"field_notes": [note, *_STATE.field_notes], "active_view": "canvas"}
        )
        return CommandExecutionResponse(command_id=cmd_id, state=_STATE)

    if cmd_id == "view-today":
        _STATE = _STATE.model_copy(update={"active_view": "today"})
        return CommandExecutionResponse(command_id=cmd_id, state=_STATE)

    if cmd_id == "view-canvas":
        _STATE = _STATE.model_copy(update={"active_view": "canvas"})
        return CommandExecutionResponse(command_id=cmd_id, state=_STATE)

    if cmd_id == "view-synthesis":
        _STATE = _STATE.model_copy(update={"active_view": "synthesis"})
        return CommandExecutionResponse(command_id=cmd_id, state=_STATE)

    if cmd_id == "toggle-theme":
        next_theme = "deep-ink" if _STATE.theme == "warm-paper" else "warm-paper"
        _STATE = _STATE.model_copy(update={"theme": next_theme})
        return CommandExecutionResponse(command_id=cmd_id, state=_STATE)

    if cmd_id == "export-json":
        content = json.dumps(_STATE.model_dump(), indent=2)
        return CommandExecutionResponse(
            command_id=cmd_id,
            state=_STATE,
            export_format="json",
            export_content=content,
        )

    if cmd_id == "export-markdown":
        lines = [
            "# AtlasDesk Export",
            "",
            f"- Theme: {_STATE.theme}",
            f"- Notes: {len(_STATE.field_notes)}",
            *[f"- [{n.kind}] {n.title}" for n in _STATE.field_notes],
        ]
        return CommandExecutionResponse(
            command_id=cmd_id,
            state=_STATE,
            export_format="markdown",
            export_content="\n".join(lines),
        )

    raise HTTPException(status_code=404, detail=f"Unknown command: {cmd_id}")


@app.get("/ui", response_class=HTMLResponse)
def workspace_ui() -> str:
    return """<!doctype html>
<html lang="en" data-theme="warm-paper">
  <head>
    <meta charset="utf-8" />
    <title>AtlasDesk — Unified Workspace Shell</title>
    <style>
      :root, [data-theme="warm-paper"] {
        --bg-canvas: #faf7f2; --bg-surface: #ffffff; --bg-elevated: #f3ede3;
        --text-primary: #1f1d1a; --text-muted: #8a8275;
        --border-subtle: #e5ddd0; --accent-primary: #b45309;
      }
      [data-theme="deep-ink"] {
        --bg-canvas: #0f1419; --bg-surface: #171e26; --bg-elevated: #1f2933;
        --text-primary: #f1f5f9; --text-muted: #6c8094;
        --border-subtle: #2b3845; --accent-primary: #f59e0b;
      }
      body { margin: 0; font-family: Inter, sans-serif; background: var(--bg-canvas); color: var(--text-primary); }
      .shell { display: grid; grid-template-columns: 240px 1fr; min-height: 100vh; }
      aside { background: var(--bg-surface); border-right: 1px solid var(--border-subtle); padding: 24px 16px; }
      main { padding: 32px; }
      .kbd { font-family: monospace; font-size: 12px; padding: 2px 6px; border: 1px solid var(--border-subtle); border-radius: 6px; color: var(--text-muted); }
      .palette-backdrop { position: fixed; inset: 0; background: rgba(15,20,25,0.48); display: none; justify-content: center; padding-top: 12vh; }
      .palette-backdrop[data-open="true"] { display: flex; }
      .palette-dialog { width: min(560px, 92vw); background: var(--bg-surface); border: 1px solid var(--border-subtle); border-radius: 14px; overflow: hidden; }
    </style>
  </head>
  <body>
    <div class="shell">
      <aside>
        <strong>AtlasDesk</strong>
        <p>Warm Paper / Deep Ink</p>
        <button id="palette-trigger" type="button">Command Palette <span class="kbd">Ctrl+K</span></button>
      </aside>
      <main>
        <h1>Unified Workspace Shell</h1>
        <p>Local-first Focus, Habits &amp; Spatial Research.</p>
      </main>
    </div>
    <div id="command-palette" class="palette-backdrop" data-open="false" role="dialog" aria-label="Command Palette">
      <div class="palette-dialog">
        <input id="palette-input" type="text" placeholder="Type a command (notes, views, theme, export)..." />
      </div>
    </div>
    <script>
      document.addEventListener("keydown", function (e) {
        var el = document.getElementById("command-palette");
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
          e.preventDefault();
          el.setAttribute("data-open", el.getAttribute("data-open") === "true" ? "false" : "true");
        } else if (e.key === "Escape") {
          el.setAttribute("data-open", "false");
        }
      });
    </script>
  </body>
</html>"""
