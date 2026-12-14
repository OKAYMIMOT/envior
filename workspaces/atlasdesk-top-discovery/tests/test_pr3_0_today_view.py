"""Unit tests for PR 3.0 — Today View: Focus Timer & Daily Habit Tracker."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

from fastapi.testclient import TestClient

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WORKSPACE_ROOT))
for _mod in list(sys.modules):
    if _mod == "app" or _mod.startswith("app."):
        del sys.modules[_mod]

app = importlib.import_module("app.main").app
client = TestClient(app)


def test_today_view_component_focus_timer_and_habits() -> None:
    today_tsx = (
        WORKSPACE_ROOT / "src" / "components" / "TodayView.tsx"
    ).read_text(encoding="utf-8")
    for token in (
        "const FOCUS_PRESETS = [25, 50, 5]",
        "<svg",
        "strokeDasharray",
        "strokeDashoffset",
        'event.code === "Space"',
        "Daily Habit Tracker",
        "7-day rhythm",
        "onToggleHabitDay",
    ):
        assert token in today_tsx

    app_tsx = (WORKSPACE_ROOT / "src" / "App.tsx").read_text(encoding="utf-8")
    assert "TodayView" in app_tsx
    assert "saveFocusSessions" in app_tsx
    assert "saveHabits" in app_tsx


def test_design_doc_documents_today_view() -> None:
    design_md = (WORKSPACE_ROOT / "DESIGN.md").read_text(encoding="utf-8")
    assert "Today View: Focus Timer & Daily Habit Tracker" in design_md
    assert "25m / 50m / 5m" in design_md
    assert "7-Day Rhythm Dots" in design_md


def test_focus_sessions_api_presets_and_validation() -> None:
    client.put("/api/v1/workspace/state", json={})

    for minutes in (25, 50, 5):
        resp = client.post(
            "/api/v1/focus/sessions",
            json={"label": f"Sprint {minutes}m", "duration_minutes": minutes},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["duration_minutes"] == minutes
        assert data["status"] == "completed"

    listed = client.get("/api/v1/focus/sessions")
    assert listed.status_code == 200
    assert len(listed.json()) == 3

    invalid = client.post(
        "/api/v1/focus/sessions",
        json={"label": "Invalid", "duration_minutes": 42},
    )
    assert invalid.status_code == 422


def test_habits_api_and_seven_day_rhythm_streak() -> None:
    client.put("/api/v1/workspace/state", json={})

    created = client.post("/api/v1/habits", json={"title": "Morning Synthesis"})
    assert created.status_code == 201
    habit = created.json()
    assert habit["title"] == "Morning Synthesis"
    assert habit["rhythm_days"] == [False] * 7
    assert habit["streak"] == 0

    habit_id = habit["id"]

    # Toggle day 6 (Sunday) -> streak 1
    r1 = client.post(f"/api/v1/habits/{habit_id}/toggle-day", json={"day_index": 6})
    assert r1.status_code == 200
    assert r1.json()["rhythm_days"][6] is True
    assert r1.json()["streak"] == 1

    # Toggle day 5 (Saturday) -> streak 2
    r2 = client.post(f"/api/v1/habits/{habit_id}/toggle-day", json={"day_index": 5})
    assert r2.status_code == 200
    assert r2.json()["streak"] == 2

    # Toggle day 6 off -> streak 0
    r3 = client.post(f"/api/v1/habits/{habit_id}/toggle-day", json={"day_index": 6})
    assert r3.status_code == 200
    assert r3.json()["streak"] == 0

    # Unknown habit returns 404
    missing = client.post("/api/v1/habits/hb-missing/toggle-day", json={"day_index": 0})
    assert missing.status_code == 404


def test_ui_route_exposes_today_view_timer_and_habits() -> None:
    ui = client.get("/ui")
    assert ui.status_code == 200
    assert 'id="today-view"' in ui.text
    assert 'id="focus-ring-progress"' in ui.text
    assert 'data-preset="25"' in ui.text
    assert 'data-preset="50"' in ui.text
    assert 'data-preset="5"' in ui.text
    assert "Space" in ui.text
    assert "Daily Habit Tracker" in ui.text
