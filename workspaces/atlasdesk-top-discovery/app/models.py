"""Pydantic data models for AtlasDesk PR 1.0 local-first storage."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ThemeMode = Literal["warm-paper", "deep-ink"]
WorkspaceView = Literal["today", "canvas", "synthesis"]
FieldNoteKind = Literal["source", "insight", "question", "hypothesis"]


class FocusSession(BaseModel):
    id: str
    label: str
    duration_minutes: int = Field(ge=1, le=180, default=25)
    completed_at: str
    status: Literal["active", "completed", "cancelled"] = "completed"


class Habit(BaseModel):
    id: str
    title: str
    rhythm_days: list[bool] = Field(default_factory=lambda: [False] * 7)
    streak: int = Field(ge=0, default=0)
    created_at: str


class FieldNote(BaseModel):
    id: str
    kind: FieldNoteKind
    title: str
    body: str = ""
    x: float = 0.0
    y: float = 0.0
    tags: list[str] = Field(default_factory=list)
    updated_at: str


class NoteConnection(BaseModel):
    id: str
    from_note_id: str
    to_note_id: str
    label: str | None = None


class WorkspaceState(BaseModel):
    theme: ThemeMode = "warm-paper"
    active_view: WorkspaceView = "today"
    focus_sessions: list[FocusSession] = Field(default_factory=list)
    habits: list[Habit] = Field(default_factory=list)
    field_notes: list[FieldNote] = Field(default_factory=list)
    note_connections: list[NoteConnection] = Field(default_factory=list)


CommandCategory = Literal["note", "navigation", "theme", "export"]


class CommandItem(BaseModel):
    id: str
    label: str
    category: CommandCategory
    shortcut: str | None = None
    keywords: list[str] = Field(default_factory=list)


class CommandExecutionRequest(BaseModel):
    command_id: str
    title: str | None = None
    note_kind: FieldNoteKind = "insight"


class CommandExecutionResponse(BaseModel):
    command_id: str
    status: Literal["ok"] = "ok"
    state: WorkspaceState
    export_format: Literal["json", "markdown"] | None = None
    export_content: str | None = None


FocusPresetMinutes = Literal[25, 50, 5]


class FocusSessionCreateRequest(BaseModel):
    label: str = "Deep Focus"
    duration_minutes: FocusPresetMinutes = 25
    status: Literal["active", "completed", "cancelled"] = "completed"


class HabitCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=120)


class HabitToggleDayRequest(BaseModel):
    day_index: int = Field(ge=0, le=6)


class FieldNoteCreateRequest(BaseModel):
    kind: FieldNoteKind = "insight"
    title: str = Field(min_length=1, max_length=200)
    body: str = ""
    x: float = 120.0
    y: float = 120.0
    tags: list[str] = Field(default_factory=list)


class FieldNotePositionUpdateRequest(BaseModel):
    x: float
    y: float


class NoteConnectionCreateRequest(BaseModel):
    from_note_id: str
    to_note_id: str
    label: str | None = None


class SynthesisNoteItem(BaseModel):
    note: FieldNote
    connection_count: int = Field(ge=0, default=0)


class SynthesisSearchResponse(BaseModel):
    query: str = ""
    kind: FieldNoteKind | None = None
    total_notes: int = Field(ge=0)
    matched_count: int = Field(ge=0)
    items: list[SynthesisNoteItem] = Field(default_factory=list)


class WorkspaceExportResponse(BaseModel):
    format: Literal["markdown", "json"]
    filename: str
    content: str
    byte_length: int = Field(ge=0)
    note_count: int = Field(ge=0)
    connection_count: int = Field(ge=0)
    session_count: int = Field(ge=0)
    habit_count: int = Field(ge=0)
