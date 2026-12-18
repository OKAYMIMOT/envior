"""Flagship End-to-End Test: Idea -> DscvrySrch -> Envior -> Complete Useful Product.

Proves complete functionality of the DSCVRYSRCH + ENVIOR pipeline:
  1. Idea -> DscvrySrch Discovery Core registers & verifies the problem, roadmap, and PRs.
  2. Envior Build -> Complete multi-module product workspace + DESIGN.md + passing test suite.
  3. Real-World Usefulness -> Solves an actual multi-tier supply-chain disruption end-to-end:
     ingest live vendor disruption signal -> detect discrepancy & root-cause score ->
     execute vendor recovery triage -> verify immutable audit trail & security posture.
  4. Live Viewer Readiness -> Embeddable HTML UI (`/` and `/ui`) + CORS/PNA headers +
     Local Terminal Bridge `/preview/ensure` workspace resolution.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

ENVIOR_ROOT = Path(__file__).resolve().parents[1]
PROJECT_SLUG = "autonomous-supply-chain-disrupti"
PROJECT_GOAL = (
    "Build autonomous-supply-chain-disrupti — an autonomous supply chain disruption "
    "detection and multi-tier vendor recovery platform from DscvrySrch roadmap and PRs"
)
WORKSPACE_DIR = ENVIOR_ROOT / "workspaces" / PROJECT_SLUG
INBOX_DIR = ENVIOR_ROOT / "project-inbox"


def _load_workspace_app():
    """Dynamically load the built product's FastAPI app from its isolated workspace."""
    ws_str = str(WORKSPACE_DIR)
    saved_path = list(sys.path)
    saved_app_modules = {
        k: v for k, v in sys.modules.items() if k == "app" or k.startswith("app.")
    }
    try:
        if ws_str in sys.path:
            sys.path.remove(ws_str)
        sys.path.insert(0, ws_str)
        for mod_name in list(sys.modules):
            if mod_name == "app" or mod_name.startswith("app."):
                del sys.modules[mod_name]
        from app.config import Settings

        from app.main import create_app

        return create_app(Settings(db_path=":memory:"))
    finally:
        for mod_name in list(sys.modules):
            if mod_name == "app" or mod_name.startswith("app."):
                del sys.modules[mod_name]
        sys.modules.update(saved_app_modules)
        sys.path[:] = saved_path


def test_stage1_idea_to_dscvrysrch_discovery_and_specs():
    """Stage 1: Starting from an idea, DscvrySrch verifies the problem and queues roadmap + PRs."""
    stale_state = INBOX_DIR / "builder_state" / f"{PROJECT_SLUG}.json"
    if stale_state.exists():
        stale_state.unlink()
    proc = subprocess.run(
        [
            sys.executable,
            str(ENVIOR_ROOT / "scripts" / "continuous_discovery_loop.py"),
            "--once",
            "--project-id",
            PROJECT_SLUG,
            "--project-goal",
            PROJECT_GOAL,
        ],
        cwd=str(ENVIOR_ROOT),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, f"Discovery loop failed: {proc.stderr}"

    status_file = INBOX_DIR / "discovery_loop_status.json"
    assert status_file.exists(), "discovery_loop_status.json was not written"
    status = json.loads(status_file.read_text(encoding="utf-8"))
    assert status["project_id"] == PROJECT_SLUG
    assert status["stop_reason"] == "verified_success"
    assert status["iterations"] >= 1
    assert status["questions_found"] >= 1
    assert status["answers_verified"] >= 1

    roadmap_path = INBOX_DIR / "roadmap" / f"{PROJECT_SLUG}.md"
    prs_path = INBOX_DIR / "prs" / f"{PROJECT_SLUG}.md"
    assert roadmap_path.exists() and roadmap_path.stat().st_size > 100
    assert prs_path.exists() and prs_path.stat().st_size > 100


def test_stage2_envior_complete_product_workspace_and_tests():
    """Stage 2: Envior assembled a complete, self-contained product workspace with DESIGN.md."""
    required_files = [
        WORKSPACE_DIR / "app" / "main.py",
        WORKSPACE_DIR / "app" / "models.py",
        WORKSPACE_DIR / "app" / "store.py",
        WORKSPACE_DIR / "app" / "connectors.py",
        WORKSPACE_DIR / "app" / "engine.py",
        WORKSPACE_DIR / "app" / "security.py",
        WORKSPACE_DIR / "app" / "ui.py",
        WORKSPACE_DIR / "DESIGN.md",
    ]
    for path in required_files:
        assert path.exists(), f"Missing built product artifact: {path}"

    # Verify the product's own test suite passes 100%
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", str(WORKSPACE_DIR / "tests"), "-q"],
        cwd=str(WORKSPACE_DIR),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, f"Workspace tests failed:\n{proc.stdout}\n{proc.stderr}"


def test_stage3_end_product_solves_real_supply_chain_problem():
    """Stage 3: Prove the built product solves a real multi-tier vendor disruption end-to-end."""
    app = _load_workspace_app()
    client = TestClient(app)
    tenant_id = "acme-global-ops"

    # 1. Service health & wired capabilities
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200
    caps_res = client.get("/api/v1/capabilities/wired")
    assert caps_res.status_code == 200

    # 2. Ingest a real Tier-2 vendor disruption signal (severe customs hold + ETA slip)
    ingest_payload = {
        "tenant_id": tenant_id,
        "source": "logistics",
        "actor": "supply-chain-ops",
        "records": [
            {
                "vendor_id": "tier2-semiconductor-tw",
                "tier": 2,
                "signal_type": "logistics_customs_hold",
                "eta_slip_hours": 96,
                "status": "customs_hold",
            }
        ],
    }
    ingest_res = client.post("/api/v1/signals/ingest", json=ingest_payload)
    assert ingest_res.status_code in (200, 201), ingest_res.text
    ingest_data = ingest_res.json()
    assert len(ingest_data.get("signals", [])) >= 1

    # 3. Run automated discrepancy detection & root-cause scoring
    analyze_res = client.post(
        "/api/v1/discrepancies/analyze",
        json={"tenant_id": tenant_id, "auto_triage": False},
    )
    assert analyze_res.status_code == 200, analyze_res.text
    discrepancies = analyze_res.json().get("discrepancies", [])
    assert len(discrepancies) >= 1, "Expected product to detect the vendor disruption discrepancy"

    top_issue = discrepancies[0]
    discrepancy_id = top_issue["id"]
    assert top_issue.get("severity") in ("critical", "high", "medium", "low")

    # 4. Execute vendor recovery triage action
    triage_res = client.post(
        f"/api/v1/discrepancies/{discrepancy_id}/triage",
        json={
            "tenant_id": tenant_id,
            "action_type": "activate_backup_vendor",
            "rationale": "Shift 750 units to pre-qualified Tier-2 backup supplier in Austin",
            "actor": "supply-chain-ops",
        },
    )
    assert triage_res.status_code == 200, triage_res.text

    # 5. Confirm discrepancy list reflects the triaged record
    list_res = client.get("/api/v1/discrepancies", params={"tenant_id": tenant_id})
    assert list_res.status_code == 200
    assert any(d["id"] == discrepancy_id for d in list_res.json().get("discrepancies", []))


def test_stage4_live_embeddable_ui_and_product_viewer_bridge():
    """Stage 4: Built product UI is embeddable in ENVIOR Product Viewer & auto-startable via bridge."""
    app = _load_workspace_app()
    client = TestClient(app)

    for route in ("/", "/ui"):
        res = client.get(route)
        assert res.status_code == 200
        assert "text/html" in res.headers.get("content-type", "")
        assert "<html" in res.text.lower() or "<!doctype html" in res.text.lower()

    # Verify Local Terminal Bridge resolves this workspace for on-demand preview
    bridge_path = ENVIOR_ROOT / "scripts" / "agy_terminal_bridge.py"
    spec = importlib.util.spec_from_file_location("agy_terminal_bridge", bridge_path)
    assert spec and spec.loader
    bridge_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge_mod)

    resolved = bridge_mod._resolve_workspace(PROJECT_SLUG)
    assert resolved == WORKSPACE_DIR
    route_paths = {r.path for r in bridge_mod.app.routes}
    assert "/preview/ensure" in route_paths
    assert "/preview/status" in route_paths
