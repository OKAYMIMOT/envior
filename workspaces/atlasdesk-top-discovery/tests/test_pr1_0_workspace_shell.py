"""Unit tests for PR 1.0 — Unified Workspace Shell, Dual Theme & Local-First Storage."""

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


def test_vite_react_ts_vitest_scaffold_present() -> None:
    pkg = json.loads((WORKSPACE_ROOT / "package.json").read_text(encoding="utf-8"))
    assert pkg["scripts"]["dev"] == "vite"
    assert pkg["scripts"]["test"] == "vitest run"
    assert "react" in pkg["dependencies"]
    assert "typescript" in pkg["devDependencies"]
    assert "vitest" in pkg["devDependencies"]
    assert (WORKSPACE_ROOT / "vite.config.ts").is_file()
    assert (WORKSPACE_ROOT / "tsconfig.json").is_file()
    assert (WORKSPACE_ROOT / "index.html").is_file()


def test_dual_theme_css_tokens_and_design_doc() -> None:
    tokens_css = (WORKSPACE_ROOT / "src" / "styles" / "tokens.css").read_text(
        encoding="utf-8"
    )
    assert '[data-theme="warm-paper"]' in tokens_css
    assert '[data-theme="deep-ink"]' in tokens_css
    assert "--bg-canvas:" in tokens_css
    assert "--accent-primary:" in tokens_css

    design_md = (WORKSPACE_ROOT / "DESIGN.md").read_text(encoding="utf-8")
    assert "Warm Paper Light" in design_md
    assert "Deep Ink Dark" in design_md
    assert "--bg-canvas" in design_md


def test_local_storage_persistence_module_exports() -> None:
    store_ts = (WORKSPACE_ROOT / "src" / "storage" / "localStore.ts").read_text(
        encoding="utf-8"
    )
    for symbol in (
        "loadFocusSessions",
        "saveFocusSessions",
        "loadHabits",
        "saveHabits",
        "loadFieldNotes",
        "saveFieldNotes",
        "loadNoteConnections",
        "saveNoteConnections",
    ):
        assert symbol in store_ts


def test_fastapi_workspace_shell_and_state_roundtrip() -> None:
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["pr"] == "1.0"

    ui = client.get("/ui")
    assert ui.status_code == 200
    assert "AtlasDesk" in ui.text
    assert 'data-theme="warm-paper"' in ui.text

    payload = {
        "theme": "deep-ink",
        "active_view": "canvas",
        "focus_sessions": [
            {
                "id": "fs-1",
                "label": "Literature review",
                "duration_minutes": 25,
                "completed_at": "2026-12-14T12:00:00Z",
                "status": "completed",
            }
        ],
        "habits": [
            {
                "id": "hb-1",
                "title": "Morning synthesis",
                "rhythm_days": [True, True, False, False, False, False, False],
                "streak": 2,
                "created_at": "2026-12-14T08:00:00Z",
            }
        ],
        "field_notes": [
            {
                "id": "fn-1",
                "kind": "insight",
                "title": "Dual theme reduces eye strain",
                "body": "Warm Paper by day, Deep Ink by night.",
                "x": 100.0,
                "y": 140.0,
                "tags": ["design"],
                "updated_at": "2026-12-14T12:05:00Z",
            }
        ],
        "note_connections": [
            {
                "id": "nc-1",
                "from_note_id": "fn-1",
                "to_note_id": "fn-2",
                "label": "relates-to",
            }
        ],
    }

    put_resp = client.put("/api/v1/workspace/state", json=payload)
    assert put_resp.status_code == 200
    assert put_resp.json()["theme"] == "deep-ink"
    assert len(put_resp.json()["focus_sessions"]) == 1
    assert len(put_resp.json()["habits"]) == 1
    assert len(put_resp.json()["field_notes"]) == 1
    assert len(put_resp.json()["note_connections"]) == 1

    get_resp = client.get("/api/v1/workspace/state")
    assert get_resp.status_code == 200
    assert get_resp.json() == put_resp.json()
