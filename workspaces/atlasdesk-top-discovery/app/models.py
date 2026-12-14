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
