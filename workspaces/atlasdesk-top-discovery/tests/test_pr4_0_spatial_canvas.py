"""PR 4.0 unit tests: Spatial Research Canvas & SVG Connections."""

from __future__ import annotations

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


def test_create_and_move_notes_all_four_kinds() -> None:
    _reset_state()
    kinds = ["source", "insight", "question", "hypothesis"]
    created_ids: list[str] = []
    for idx, kind in enumerate(kinds):
        resp = client.post(
            "/api/v1/canvas/notes",
            json={
                "kind": kind,
                "title": f"Note {kind}",
                "body": f"Body for {kind}",
                "x": 100.0 + idx * 50,
                "y": 80.0 + idx * 30,
            },
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["kind"] == kind
        assert data["title"] == f"Note {kind}"
        created_ids.append(data["id"])

    listed = client.get("/api/v1/canvas/notes")
    assert listed.status_code == 200
    assert len(listed.json()) == 4

    moved = client.patch(
        f"/api/v1/canvas/notes/{created_ids[0]}/position",
        json={"x": 420.0, "y": 260.0},
    )
    assert moved.status_code == 200
    assert moved.json()["x"] == 420.0
    assert moved.json()["y"] == 260.0


def test_create_delete_and_cascade_svg_connections() -> None:
    _reset_state()
    n1 = client.post(
        "/api/v1/canvas/notes",
        json={"kind": "source", "title": "Paper A", "x": 100, "y": 100},
    ).json()
    n2 = client.post(
        "/api/v1/canvas/notes",
        json={"kind": "hypothesis", "title": "Hypothesis B", "x": 360, "y": 220},
    ).json()

    # Reject self-connection
    self_conn = client.post(
        "/api/v1/canvas/connections",
        json={"from_note_id": n1["id"], "to_note_id": n1["id"]},
    )
    assert self_conn.status_code == 400

    # Reject missing note
    missing_conn = client.post(
        "/api/v1/canvas/connections",
        json={"from_note_id": n1["id"], "to_note_id": "fn-missing"},
    )
    assert missing_conn.status_code == 404

    # Create valid connection
    conn_resp = client.post(
        "/api/v1/canvas/connections",
        json={"from_note_id": n1["id"], "to_note_id": n2["id"], "label": "supports"},
    )
    assert conn_resp.status_code == 201
    conn = conn_resp.json()
    assert conn["from_note_id"] == n1["id"]
    assert conn["to_note_id"] == n2["id"]
    assert conn["label"] == "supports"

    assert len(client.get("/api/v1/canvas/connections").json()) == 1

    # Deleting a note cascades and removes attached connections
    del_note = client.delete(f"/api/v1/canvas/notes/{n1['id']}")
    assert del_note.status_code == 200
    assert client.get("/api/v1/canvas/connections").json() == []


def test_ui_and_design_doc_include_spatial_canvas() -> None:
    resp = client.get("/ui")
    assert resp.status_code == 200
    html = resp.text
    assert 'id="spatial-canvas-view"' in html
    assert 'id="canvas-connections-svg"' in html
    for kind in ("source", "insight", "question", "hypothesis"):
        assert f'data-note-kind="{kind}"' in html

    canvas_tsx = (WORKSPACE_ROOT / "src" / "components" / "SpatialCanvasView.tsx").read_text(
        encoding="utf-8"
    )
    assert "buildBezierPath" in canvas_tsx
    assert "onPointerDown" in canvas_tsx

    design_md = (WORKSPACE_ROOT / "DESIGN.md").read_text(encoding="utf-8")
    assert "Spatial Research Canvas & SVG Connections (PR 4.0)" in design_md
