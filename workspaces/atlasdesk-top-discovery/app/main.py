"""FastAPI control plane & UI shell for AtlasDesk (PR 1.0 - PR 5.0)."""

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
    FieldNoteCreateRequest,
    FieldNoteKind,
    FieldNotePositionUpdateRequest,
    FocusSession,
    FocusSessionCreateRequest,
    Habit,
    HabitCreateRequest,
    HabitToggleDayRequest,
    NoteConnection,
    NoteConnectionCreateRequest,
    SynthesisNoteItem,
    SynthesisSearchResponse,
    WorkspaceExportResponse,
    WorkspaceState,
)

app = FastAPI(title="AtlasDesk", version="0.5.0")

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


def _compute_streak(rhythm_days: list[bool]) -> int:
    streak = 0
    for done in reversed(rhythm_days):
        if done:
            streak += 1
        else:
            break
    return streak


@app.get("/api/v1/focus/sessions", response_model=list[FocusSession])
def list_focus_sessions() -> list[FocusSession]:
    return _STATE.focus_sessions


@app.post("/api/v1/focus/sessions", response_model=FocusSession, status_code=201)
def create_focus_session(payload: FocusSessionCreateRequest) -> FocusSession:
    global _STATE
    now = datetime.now(UTC).isoformat()
    session = FocusSession(
        id=f"fs-{len(_STATE.focus_sessions) + 1}",
        label=payload.label.strip() or "Deep Focus",
        duration_minutes=payload.duration_minutes,
        completed_at=now,
        status=payload.status,
    )
    _STATE = _STATE.model_copy(
        update={"focus_sessions": [session, *_STATE.focus_sessions]}
    )
    return session


@app.get("/api/v1/habits", response_model=list[Habit])
def list_habits() -> list[Habit]:
    return _STATE.habits


@app.post("/api/v1/habits", response_model=Habit, status_code=201)
def create_habit(payload: HabitCreateRequest) -> Habit:
    global _STATE
    now = datetime.now(UTC).isoformat()
    habit = Habit(
        id=f"hb-{len(_STATE.habits) + 1}",
        title=payload.title.strip(),
        rhythm_days=[False] * 7,
        streak=0,
        created_at=now,
    )
    _STATE = _STATE.model_copy(update={"habits": [*_STATE.habits, habit]})
    return habit


@app.post("/api/v1/habits/{habit_id}/toggle-day", response_model=Habit)
def toggle_habit_day(habit_id: str, payload: HabitToggleDayRequest) -> Habit:
    global _STATE
    updated_habits: list[Habit] = []
    target: Habit | None = None
    for habit in _STATE.habits:
        if habit.id == habit_id:
            days = list(habit.rhythm_days[:7])
            while len(days) < 7:
                days.append(False)
            days[payload.day_index] = not days[payload.day_index]
            target = habit.model_copy(
                update={"rhythm_days": days, "streak": _compute_streak(days)}
            )
            updated_habits.append(target)
        else:
            updated_habits.append(habit)
    if target is None:
        raise HTTPException(status_code=404, detail=f"Habit not found: {habit_id}")
    _STATE = _STATE.model_copy(update={"habits": updated_habits})
    return target


@app.get("/api/v1/canvas/notes", response_model=list[FieldNote])
def list_canvas_notes() -> list[FieldNote]:
    return _STATE.field_notes


@app.post("/api/v1/canvas/notes", response_model=FieldNote, status_code=201)
def create_canvas_note(payload: FieldNoteCreateRequest) -> FieldNote:
    global _STATE
    now = datetime.now(UTC).isoformat()
    note = FieldNote(
        id=f"fn-{len(_STATE.field_notes) + 1}",
        kind=payload.kind,
        title=payload.title.strip(),
        body=payload.body,
        x=payload.x,
        y=payload.y,
        tags=payload.tags or [payload.kind],
        updated_at=now,
    )
    _STATE = _STATE.model_copy(update={"field_notes": [note, *_STATE.field_notes]})
    return note


@app.patch("/api/v1/canvas/notes/{note_id}/position", response_model=FieldNote)
def update_canvas_note_position(
    note_id: str, payload: FieldNotePositionUpdateRequest
) -> FieldNote:
    global _STATE
    now = datetime.now(UTC).isoformat()
    updated_notes: list[FieldNote] = []
    target: FieldNote | None = None
    for note in _STATE.field_notes:
        if note.id == note_id:
            target = note.model_copy(
                update={"x": payload.x, "y": payload.y, "updated_at": now}
            )
            updated_notes.append(target)
        else:
            updated_notes.append(note)
    if target is None:
        raise HTTPException(status_code=404, detail=f"Note not found: {note_id}")
    _STATE = _STATE.model_copy(update={"field_notes": updated_notes})
    return target


@app.delete("/api/v1/canvas/notes/{note_id}")
def delete_canvas_note(note_id: str) -> dict[str, str]:
    global _STATE
    remaining_notes = [n for n in _STATE.field_notes if n.id != note_id]
    if len(remaining_notes) == len(_STATE.field_notes):
        raise HTTPException(status_code=404, detail=f"Note not found: {note_id}")
    remaining_connections = [
        c
        for c in _STATE.note_connections
        if c.from_note_id != note_id and c.to_note_id != note_id
    ]
    _STATE = _STATE.model_copy(
        update={
            "field_notes": remaining_notes,
            "note_connections": remaining_connections,
        }
    )
    return {"status": "deleted", "id": note_id}


@app.get("/api/v1/canvas/connections", response_model=list[NoteConnection])
def list_canvas_connections() -> list[NoteConnection]:
    return _STATE.note_connections


@app.post("/api/v1/canvas/connections", response_model=NoteConnection, status_code=201)
def create_canvas_connection(payload: NoteConnectionCreateRequest) -> NoteConnection:
    global _STATE
    if payload.from_note_id == payload.to_note_id:
        raise HTTPException(
            status_code=400, detail="Cannot connect a note to itself"
        )
    note_ids = {n.id for n in _STATE.field_notes}
    if payload.from_note_id not in note_ids or payload.to_note_id not in note_ids:
        raise HTTPException(
            status_code=404, detail="Both source and target notes must exist"
        )
    connection = NoteConnection(
        id=f"nc-{len(_STATE.note_connections) + 1}",
        from_note_id=payload.from_note_id,
        to_note_id=payload.to_note_id,
        label=payload.label.strip() if payload.label else None,
    )
    _STATE = _STATE.model_copy(
        update={"note_connections": [*_STATE.note_connections, connection]}
    )
    return connection


@app.delete("/api/v1/canvas/connections/{connection_id}")
def delete_canvas_connection(connection_id: str) -> dict[str, str]:
    global _STATE
    remaining = [c for c in _STATE.note_connections if c.id != connection_id]
    if len(remaining) == len(_STATE.note_connections):
        raise HTTPException(
            status_code=404, detail=f"Connection not found: {connection_id}"
        )
    _STATE = _STATE.model_copy(update={"note_connections": remaining})
    return {"status": "deleted", "id": connection_id}


def _build_markdown_export(state: WorkspaceState) -> str:
    lines = [
        "# AtlasDesk Workspace Export",
        "",
        f"- **Theme:** {state.theme}",
        f"- **Focus Sessions:** {len(state.focus_sessions)}",
        f"- **Habits:** {len(state.habits)}",
        f"- **Field Notes:** {len(state.field_notes)}",
        f"- **Connections:** {len(state.note_connections)}",
        "",
        "## Field Notes",
    ]
    if not state.field_notes:
        lines.append("_No field notes yet._")
    else:
        for note in state.field_notes:
            tags = f" ({', '.join(note.tags)})" if note.tags else ""
            lines.append(f"### [{note.kind.upper()}] {note.title}{tags}")
            if note.body.strip():
                lines.append(note.body.strip())
            lines.append("")

    lines.append("## Connections")
    if not state.note_connections:
        lines.append("_No connections yet._")
    else:
        title_by_id = {n.id: n.title for n in state.field_notes}
        for conn in state.note_connections:
            src = title_by_id.get(conn.from_note_id, conn.from_note_id)
            dst = title_by_id.get(conn.to_note_id, conn.to_note_id)
            label = f" — {conn.label}" if conn.label else ""
            lines.append(f"- {src} -> {dst}{label}")
    return "\n".join(lines)


@app.get("/api/v1/synthesis/notes", response_model=SynthesisSearchResponse)
def search_synthesis_notes(
    q: str = Query(default=""),
    kind: FieldNoteKind | None = Query(default=None),
) -> SynthesisSearchResponse:
    needle = q.strip().lower()
    conn_counts: dict[str, int] = {}
    for conn in _STATE.note_connections:
        conn_counts[conn.from_note_id] = conn_counts.get(conn.from_note_id, 0) + 1
        conn_counts[conn.to_note_id] = conn_counts.get(conn.to_note_id, 0) + 1

    matched: list[SynthesisNoteItem] = []
    for note in _STATE.field_notes:
        if kind is not None and note.kind != kind:
            continue
        if needle and not (
            needle in note.title.lower()
            or needle in note.body.lower()
            or needle in note.kind.lower()
            or any(needle in tag.lower() for tag in note.tags)
        ):
            continue
        matched.append(
            SynthesisNoteItem(note=note, connection_count=conn_counts.get(note.id, 0))
        )

    return SynthesisSearchResponse(
        query=q,
        kind=kind,
        total_notes=len(_STATE.field_notes),
        matched_count=len(matched),
        items=matched,
    )


@app.get("/api/v1/export", response_model=WorkspaceExportResponse)
def export_workspace(
    format: str = Query(default="markdown"),
) -> WorkspaceExportResponse:
    fmt = format.strip().lower()
    if fmt not in {"markdown", "json"}:
        raise HTTPException(
            status_code=400, detail="Unsupported export format; use 'markdown' or 'json'"
        )
    if fmt == "json":
        content = json.dumps(_STATE.model_dump(), indent=2)
        filename = "atlasdesk-export.json"
    else:
        content = _build_markdown_export(_STATE)
        filename = "atlasdesk-export.md"

    return WorkspaceExportResponse(
        format=fmt,  # type: ignore[arg-type]
        filename=filename,
        content=content,
        byte_length=len(content.encode("utf-8")),
        note_count=len(_STATE.field_notes),
        connection_count=len(_STATE.note_connections),
        session_count=len(_STATE.focus_sessions),
        habit_count=len(_STATE.habits),
    )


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
        <section id="today-view" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:24px;margin-top:24px;">
          <div id="focus-timer-card" style="background:var(--bg-surface);border:1px solid var(--border-subtle);border-radius:14px;padding:24px;">
            <h2>Focus Timer</h2>
            <div class="preset-row" style="display:flex;gap:8px;margin-bottom:16px;">
              <button type="button" data-preset="25">25m</button>
              <button type="button" data-preset="50">50m</button>
              <button type="button" data-preset="5">5m</button>
            </div>
            <svg width="160" height="160" viewBox="0 0 160 160" aria-label="Focus Timer Ring">
              <circle cx="80" cy="80" r="68" fill="none" stroke="var(--border-subtle)" stroke-width="8" />
              <circle id="focus-ring-progress" cx="80" cy="80" r="68" fill="none" stroke="var(--accent-primary)" stroke-width="8" stroke-dasharray="427.26" stroke-dashoffset="0" transform="rotate(-90 80 80)" />
            </svg>
            <p><span class="kbd">Space</span> Start / Pause</p>
          </div>
          <div id="habit-tracker-card" style="background:var(--bg-surface);border:1px solid var(--border-subtle);border-radius:14px;padding:24px;">
            <h2>Daily Habit Tracker</h2>
            <p>7-day rhythm dots</p>
            <div class="rhythm-dots" style="display:flex;gap:8px;">
              <span data-day="0">M</span><span data-day="1">T</span><span data-day="2">W</span><span data-day="3">T</span><span data-day="4">F</span><span data-day="5">S</span><span data-day="6">S</span>
            </div>
          </div>
        </section>
        <section id="spatial-canvas-view" style="position:relative;margin-top:24px;min-height:320px;background:var(--bg-surface);border:1px solid var(--border-subtle);border-radius:14px;overflow:hidden;">
          <div style="display:flex;gap:8px;padding:12px 16px;border-bottom:1px solid var(--border-subtle);">
            <strong>Spatial Research Canvas</strong>
            <span data-note-kind="source">Source</span>
            <span data-note-kind="insight">Insight</span>
            <span data-note-kind="question">Question</span>
            <span data-note-kind="hypothesis">Hypothesis</span>
          </div>
          <svg id="canvas-connections-svg" width="100%" height="260" aria-label="SVG Bezier Connections" style="position:absolute;inset:48px 0 0 0;pointer-events:none;">
            <path d="M 120 80 C 220 80, 220 160, 320 160" fill="none" stroke="var(--accent-secondary, #0f766e)" stroke-width="2" />
          </svg>
        </section>
        <section id="synthesis-grid-view" style="margin-top:24px;padding:24px;background:var(--bg-surface);border:1px solid var(--border-subtle);border-radius:14px;">
          <div style="display:flex;flex-wrap:wrap;gap:12px;align-items:center;justify-content:space-between;">
            <strong>Synthesis Grid</strong>
            <input id="synthesis-search" type="search" placeholder="Search notes by title, body, kind, or tag..." />
            <button id="export-modal-trigger" type="button">Export Markdown / JSON</button>
          </div>
          <div id="export-modal" role="dialog" aria-label="Export Workspace" data-formats="markdown,json" style="margin-top:16px;padding:16px;background:var(--bg-canvas);border:1px solid var(--border-subtle);border-radius:10px;">
            <pre style="margin:0;font-family:monospace;"># AtlasDesk Workspace Export</pre>
          </div>
        </section>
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
