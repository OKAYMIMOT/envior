"""Unit tests for PR 2.0 — Command Palette (Ctrl/Cmd+K) & Keyboard Navigation."""

from __future__ import annotations

import importlib
import json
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


def test_command_palette_component_and_keyboard_navigation() -> None:
    palette_tsx = (
        WORKSPACE_ROOT / "src" / "components" / "CommandPalette.tsx"
    ).read_text(encoding="utf-8")
    for token in (
        "ArrowDown",
        "ArrowUp",
        "Enter",
        "Escape",
        "create-note-insight",
        "view-today",
        "view-canvas",
        "view-synthesis",
        "toggle-theme",
        "export-json",
        "export-markdown",
    ):
        assert token in palette_tsx

    app_tsx = (WORKSPACE_ROOT / "src" / "App.tsx").read_text(encoding="utf-8")
    assert "event.ctrlKey || event.metaKey" in app_tsx
    assert 'event.key.toLowerCase() === "k"' in app_tsx
    assert "CommandPalette" in app_tsx


def test_design_doc_documents_command_palette() -> None:
    design_md = (WORKSPACE_ROOT / "DESIGN.md").read_text(encoding="utf-8")
    assert "Command Palette & Keyboard Navigation" in design_md
    assert "Ctrl+K" in design_md
    assert ".atlas-kbd" in design_md


def test_commands_registry_and_search_filter() -> None:
    all_resp = client.get("/api/v1/commands")
    assert all_resp.status_code == 200
    commands = all_resp.json()
    ids = {c["id"] for c in commands}
    assert {
        "create-note-insight",
        "view-today",
        "view-canvas",
        "view-synthesis",
        "toggle-theme",
        "export-json",
        "export-markdown",
    }.issubset(ids)

    filtered = client.get("/api/v1/commands", params={"q": "theme"})
    assert filtered.status_code == 200
    assert [c["id"] for c in filtered.json()] == ["toggle-theme"]


def test_command_execution_note_view_theme_and_export() -> None:
    # Reset workspace state
    client.put("/api/v1/workspace/state", json={})

    # 1. Instant note creation
    note_resp = client.post(
        "/api/v1/commands/execute",
        json={"command_id": "create-note-insight", "title": "Keyboard-first flow"},
    )
    assert note_resp.status_code == 200
    body = note_resp.json()
    assert body["state"]["active_view"] == "canvas"
    assert len(body["state"]["field_notes"]) == 1
    assert body["state"]["field_notes"][0]["title"] == "Keyboard-first flow"

    # 2. View switching
    view_resp = client.post(
        "/api/v1/commands/execute", json={"command_id": "view-synthesis"}
    )
    assert view_resp.status_code == 200
    assert view_resp.json()["state"]["active_view"] == "synthesis"

    # 3. Theme toggling
    theme_resp = client.post(
        "/api/v1/commands/execute", json={"command_id": "toggle-theme"}
    )
    assert theme_resp.status_code == 200
    assert theme_resp.json()["state"]["theme"] == "deep-ink"

    # 4. Export JSON & Markdown
    json_resp = client.post(
        "/api/v1/commands/execute", json={"command_id": "export-json"}
    )
    assert json_resp.status_code == 200
    assert json_resp.json()["export_format"] == "json"
    parsed = json.loads(json_resp.json()["export_content"])
    assert parsed["theme"] == "deep-ink"
    assert len(parsed["field_notes"]) == 1

    md_resp = client.post(
        "/api/v1/commands/execute", json={"command_id": "export-markdown"}
    )
    assert md_resp.status_code == 200
    assert md_resp.json()["export_format"] == "markdown"
    assert "Keyboard-first flow" in md_resp.json()["export_content"]

    # 5. Unknown command returns 404
    bad_resp = client.post(
        "/api/v1/commands/execute", json={"command_id": "does-not-exist"}
    )
    assert bad_resp.status_code == 404


def test_ui_route_exposes_command_palette() -> None:
    ui = client.get("/ui")
    assert ui.status_code == 200
    assert "Command Palette" in ui.text
    assert "Ctrl+K" in ui.text
    assert 'id="command-palette"' in ui.text
