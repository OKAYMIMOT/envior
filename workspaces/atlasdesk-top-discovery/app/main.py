"""FastAPI control plane & UI shell for AtlasDesk (PR 1.0 - PR 3.0)."""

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
    FocusSession,
    FocusSessionCreateRequest,
    Habit,
    HabitCreateRequest,
    HabitToggleDayRequest,
    WorkspaceState,
)

app = FastAPI(title="AtlasDesk", version="0.3.0")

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
