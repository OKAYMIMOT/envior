"""PR 5.0 unit tests: Synthesis Grid View, Markdown/JSON Export & Verification."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from app import main as atlas_main  # noqa: E402
from app.models import WorkspaceState  # noqa: E402

client = TestClient(atlas_main.app)


def _reset_state() -> None:
    atlas_main._STATE = WorkspaceState()


def test_synthesis_grid_search_and_kind_filter() -> None:
    _reset_state()
    n1 = client.post(
        "/api/v1/canvas/notes",
        json={
            "kind": "source",
            "title": "Local-First Software",
            "body": "CRDTs enable offline collaboration.",
            "tags": ["source", "architecture"],
        },
    ).json()
    n2 = client.post(
        "/api/v1/canvas/notes",
        json={
            "kind": "hypothesis",
            "title": "Spatial Recall Gain",
            "body": "2D layout improves memory retrieval.",
            "tags": ["hypothesis", "cognition"],
        },
    ).json()
    client.post(
        "/api/v1/canvas/connections",
        json={"from_note_id": n1["id"], "to_note_id": n2["id"], "label": "supports"},
    )

    all_resp = client.get("/api/v1/synthesis/notes")
    assert all_resp.status_code == 200
    all_data = all_resp.json()
    assert all_data["total_notes"] == 2
    assert all_data["matched_count"] == 2
    assert all(item["connection_count"] == 1 for item in all_data["items"])

    query_resp = client.get("/api/v1/synthesis/notes", params={"q": "crdt"})
    assert query_resp.status_code == 200
    assert query_resp.json()["matched_count"] == 1
    assert query_resp.json()["items"][0]["note"]["id"] == n1["id"]

    kind_resp = client.get("/api/v1/synthesis/notes", params={"kind": "hypothesis"})
    assert kind_resp.status_code == 200
    assert kind_resp.json()["matched_count"] == 1
    assert kind_resp.json()["items"][0]["note"]["id"] == n2["id"]


def test_markdown_and_json_export_endpoints() -> None:
    _reset_state()
    n1 = client.post(
        "/api/v1/canvas/notes",
        json={"kind": "insight", "title": "Calm Interfaces", "body": "Warm paper reduces glare."},
    ).json()
    n2 = client.post(
        "/api/v1/canvas/notes",
        json={"kind": "question", "title": "Dark Mode Contrast?", "body": "Verify WCAG AA."},
    ).json()
    client.post(
        "/api/v1/canvas/connections",
        json={"from_note_id": n1["id"], "to_note_id": n2["id"], "label": "raises"},
    )

    md_resp = client.get("/api/v1/export", params={"format": "markdown"})
    assert md_resp.status_code == 200
    md_data = md_resp.json()
    assert md_data["format"] == "markdown"
    assert md_data["filename"] == "atlasdesk-export.md"
    assert md_data["note_count"] == 2
    assert md_data["connection_count"] == 1
    assert "# AtlasDesk Workspace Export" in md_data["content"]
    assert "### [INSIGHT] Calm Interfaces" in md_data["content"]
    assert "Calm Interfaces -> Dark Mode Contrast? — raises" in md_data["content"]

    json_resp = client.get("/api/v1/export", params={"format": "json"})
    assert json_resp.status_code == 200
    json_data = json_resp.json()
    assert json_data["format"] == "json"
    assert json_data["filename"] == "atlasdesk-export.json"
    parsed = json.loads(json_data["content"])
    assert len(parsed["field_notes"]) == 2
    assert len(parsed["note_connections"]) == 1

    bad_resp = client.get("/api/v1/export", params={"format": "xml"})
    assert bad_resp.status_code == 400


def test_ui_components_and_design_doc_include_synthesis_and_export() -> None:
    resp = client.get("/ui")
    assert resp.status_code == 200
    html = resp.text
    assert 'id="synthesis-grid-view"' in html
    assert 'id="synthesis-search"' in html
    assert 'id="export-modal"' in html

    grid_tsx = (WORKSPACE_ROOT / "src" / "components" / "SynthesisGridView.tsx").read_text(
        encoding="utf-8"
    )
    assert "filterSynthesisNotes" in grid_tsx
    assert "synthesis-search-input" in grid_tsx

    modal_tsx = (WORKSPACE_ROOT / "src" / "components" / "ExportModal.tsx").read_text(
        encoding="utf-8"
    )
    assert "buildMarkdownExport" in modal_tsx
    assert "buildJsonExport" in modal_tsx

    design_md = (WORKSPACE_ROOT / "DESIGN.md").read_text(encoding="utf-8")
    assert "Synthesis Grid View & Markdown/JSON Export Modal (PR 5.0)" in design_md
