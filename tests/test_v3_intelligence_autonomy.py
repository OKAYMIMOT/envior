"""End-to-end verification tests for ENVIOR v3 Unified Intelligence & Autonomy (PR-V3-01..05)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from packages.common_models.workspace_scaffolder import compose_l3_domain_app  # noqa: E402
from packages.network_orchestration.live_discovery_specialists import (  # noqa: E402
    build_live_specialist_orchestrator,
)
from packages.network_orchestration.unified_autonomous_brain import (  # noqa: E402
    UnifiedAutonomousBrain,
)
from workers.intelligence.model_routing import RoutingBudget  # noqa: E402
from workers.intelligence.repo_context_retriever import (  # noqa: E402
    gather_repo_intelligence_context,
    verify_rule001_html_files,
)
from workers.intelligence.tier4_escalation import Tier4EscalationClient  # noqa: E402


def test_v3_01_repo_context_retriever_and_rule001_gate(tmp_path: Path) -> None:
    repo = tmp_path / "sample_repo"
    (repo / "app").mkdir(parents=True)
    (repo / "app" / "inventory.py").write_text(
        '"""Inventory ledger module."""\n'
        "def reconcile_stock(qty: int) -> int:\n"
        "    return max(0, qty)\n",
        encoding="utf-8",
    )
    (repo / "app" / "main.py").write_text(
        "from fastapi import FastAPI\n"
        "app = FastAPI()\n"
        '@app.get("/api/v1/inventory")\n'
        "def list_inv():\n"
        "    return []\n",
        encoding="utf-8",
    )
    (repo / "LICENSE").write_text(
        "MIT License\nPermission is hereby granted, free of charge", encoding="utf-8"
    )

    # Build tiny catalog with 1 permissive + 1 copyleft repo
    cat = tmp_path / "catalog"
    (cat / "inventree").mkdir(parents=True)
    (cat / "inventree" / "capabilities.json").write_text(
        json.dumps(
            [
                {
                    "name": "inventory-ledger",
                    "license": "MIT",
                    "maturity": "L3",
                    "summary": "Stock ledger",
                }
            ]
        ),
        encoding="utf-8",
    )
    (cat / "erpnext").mkdir(parents=True)
    (cat / "erpnext" / "capabilities.json").write_text(
        json.dumps(
            [
                {
                    "name": "erp-inventory",
                    "license": "AGPL-3.0",
                    "maturity": "L3",
                    "summary": "Copyleft ERP",
                }
            ]
        ),
        encoding="utf-8",
    )

    bundle = gather_repo_intelligence_context(
        repo,
        "Fix inventory ledger reconciliation",
        envior_root=ROOT,
        catalog_root=cat,
        extra_memory_lessons=["Always verify raw SQL inventory balance"],
    )
    assert "Python" in bundle.languages
    assert bundle.license_spdx == "MIT"
    assert any(f.path == "app/inventory.py" for f in bundle.retrieved_files)
    assert any(c.source_repo == "inventree" for c in bundle.matched_capabilities)
    assert not any(c.source_repo == "erpnext" for c in bundle.matched_capabilities)
    assert any("erpnext" in b for b in bundle.blocked_copyleft_repos)
    assert "app/inventory.py" in bundle.prompt_context
    assert "Always verify raw SQL inventory balance" in bundle.prompt_context

    # Rule 001 catches dead button, '#' link, and unregistered fetch endpoint
    bad_html = repo / "bad.html"
    bad_html.write_text(
        "<html><body><button>Dead</button><a href='#'>Broken</a>"
        "<script>fetch('/api/v1/does-not-exist')</script></body></html>",
        encoding="utf-8",
    )
    res_bad = verify_rule001_html_files(repo, ["bad.html"])
    assert res_bad.passed is False
    assert len(res_bad.violations) == 3

    # Rule 001 also scans app/ui.py past module docstrings and blocks '../' path traversal
    (repo / "app" / "ui.py").write_text(
        '"""Module docstring that must NOT shadow UI_HTML."""\n\n'
        'UI_HTML = """<!doctype html><html><body>'
        "<button>DeadInUiPy</button>"
        "<script>fetch('/api/v1/missing-endpoint')</script>"
        '</body></html>"""\n',
        encoding="utf-8",
    )
    res_uipy = verify_rule001_html_files(repo, ["app/ui.py", "../../outside.html"])
    assert res_uipy.passed is False
    assert any("button #1 has no onclick" in v for v in res_uipy.violations)
    assert any("/api/v1/missing-endpoint" in v for v in res_uipy.violations)
    assert any("path traversal" in v.lower() for v in res_uipy.violations)

    # Rule 001 passes properly wired HTML
    good_html = repo / "good.html"
    good_html.write_text(
        "<html><body><button type='submit'>Save</button><a href='/docs'>Docs</a>"
        "<script>fetch('/api/v1/inventory')</script></body></html>",
        encoding="utf-8",
    )
    res_good = verify_rule001_html_files(repo, ["good.html"])
    assert res_good.passed is True
    assert res_good.violations == []


def test_v3_02_tier4_escalation_policy_redaction_and_budget() -> None:
    captured: list[tuple[str, str]] = []

    def _fake_provider(policy_model: str, prompt: str) -> str:
        captured.append((policy_model, prompt))
        return '{"summary": "repaired", "files": []}'

    client = Tier4EscalationClient(
        budget=RoutingBudget(max_calls=1, max_cost_usd=0.50),
        provider_fn=_fake_provider,
    )

    # Rejects any non-allowlisted model
    with pytest.raises(ValueError, match="not allowed"):
        client.escalate(task_type="repair", prompt="fix", explicit_policy_model="gpt-4o")

    # Redacts both sk-... and bare AIza... secrets before calling provider
    fake_sk = "sk-" + "supersecret1234567890"
    fake_gkey = "AIza" + "SyA1234567890" + "abcdefghijklmnopqrstuv"
    res = client.escalate(
        task_type="repair",
        prompt=f"Fix bug; leaked token={fake_sk} key={fake_gkey}",
    )
    assert res.escalated is True
    assert res.policy_model == "gemini-hydrogen-low"
    assert res.secrets_redacted is True
    assert captured[0][0] == "gemini-hydrogen-low"
    assert fake_sk not in captured[0][1]
    assert fake_gkey not in captured[0][1]
    assert "[REDACTED]" in captured[0][1]

    # Second call exceeds max_calls=1 budget cleanly
    res2 = client.escalate(task_type="planning", prompt="plan next")
    assert res2.escalated is False
    assert res2.policy_model == "gemini-neon-low"
    assert res2.skipped_reason == "tier4_call_budget_exceeded"

    # USD budget pre-check blocks overshoot BEFORE calling provider (est_cost=$0.01 > $0.005)
    tight_calls = {"n": 0}

    def _never_called(policy_model: str, prompt: str) -> str:
        tight_calls["n"] += 1
        return "{}"

    tight_client = Tier4EscalationClient(
        budget=RoutingBudget(max_calls=5, max_cost_usd=0.005),
        provider_fn=_never_called,
    )
    res_tight = tight_client.escalate(task_type="repair", prompt="small prompt")
    assert res_tight.escalated is False
    assert res_tight.skipped_reason == "tier4_usd_budget_exceeded"
    assert tight_calls["n"] == 0

    # Provider error redaction: ensure leaked key in provider exception never echoes back
    def _failing_provider(policy_model: str, prompt: str) -> str:
        raise RuntimeError(f"upstream failed with {fake_gkey}")

    err_client = Tier4EscalationClient(provider_fn=_failing_provider)
    res_err = err_client.escalate(task_type="repair", prompt="fix")
    assert res_err.escalated is False
    assert fake_gkey not in res_err.skipped_reason
    assert "[REDACTED]" in res_err.skipped_reason


def test_v3_01_02_03_bridge_3x_self_healing_tier4_escalation_and_brain_flywheel(
    tmp_path: Path, monkeypatch: Any
) -> None:
    ws_root = tmp_path / "workspaces"
    ws_root.mkdir()
    bridge_db = tmp_path / "bridge_runs.db"
    brain_db = tmp_path / "unified_brain.db"
    monkeypatch.setenv("ENVIOR_WORKSPACES_ROOT", str(ws_root))
    monkeypatch.setenv("ENVIOR_BRIDGE_DB_PATH", str(bridge_db))
    monkeypatch.setenv("ENVIOR_UNIFIED_BRAIN_DB", str(brain_db))
    monkeypatch.setenv("ENVIOR_BRIDGE_NO_AUTH", "true")

    import scripts.envior_local_bridge as bridge

    client = TestClient(bridge.app)

    # 1. Scaffold L3-composed inventory app via Local AI Bridge
    sc = client.post(
        "/projects/scaffold",
        json={
            "slug": "pantry-ops-v3",
            "name": "Pantry Ops v3",
            "prompt": "Inventory and pantry stock management with RBAC and audit trail",
            "init_git": True,
        },
    )
    assert sc.status_code == 200, sc.text
    sc_data = sc.json()
    assert sc_data["tests_passed"] is True, sc_data["test_output"]
    assert sc_data["domain"] == "inventory_ops"
    assert "rbac-auth" in sc_data["composed_modules"]
    assert "audit-trail" in sc_data["composed_modules"]
    repo_dir = ws_root / "pantry-ops-v3"
    assert (repo_dir / "sbom.cyclonedx.json").exists()
    assert (repo_dir / "PROVENANCE.md").exists()
    assert (repo_dir / "tests" / "test_ui_button_and_link_integrity.py").exists()

    monkeypatch.setenv("ENVIOR_EXTRA_REPOS_JSON", json.dumps({"pantry-ops-v3": str(repo_dir)}))

    # 2. Local 3x self-healing test: attempt 1 emits broken Python (ruff F401), repair 1 fixes it at $0
    ollama_prompts: list[str] = []
    call_counter = {"n": 0}

    def _self_healing_ollama(model: str, prompt: str, timeout: int = 90) -> str:
        ollama_prompts.append(prompt)
        call_counter["n"] += 1
        if call_counter["n"] == 1:
            return "- Add app/helper_v3.py utility"
        if call_counter["n"] == 2:
            # Deliberate ruff error (unused import os) so verification fails first pass
            return json.dumps(
                {
                    "summary": "Add helper with bug",
                    "files": [
                        {
                            "path": "app/helper_v3.py",
                            "content": "import os\n\ndef double_qty(x: int) -> int:\n    return x * 2\n",
                        }
                    ],
                }
            )
        # Repair pass fixes unused import cleanly
        return json.dumps(
            {
                "summary": "Remove unused import",
                "files": [
                    {
                        "path": "app/helper_v3.py",
                        "content": '"""Helper v3."""\n\n\ndef double_qty(x: int) -> int:\n    return x * 2\n',
                    }
                ],
            }
        )

    monkeypatch.setattr(bridge, "_ollama_models", lambda: (True, ["qwen3:8b", "qwen2.5-coder:14b"]))
    monkeypatch.setattr(bridge, "_ollama_generate", _self_healing_ollama)

    r_heal = client.post(
        "/ai/think-and-edit",
        json={"repo_slug": "pantry-ops-v3", "prompt": "Add helper_v3 quantity helper"},
    )
    assert r_heal.status_code == 200, r_heal.text
    d_heal = r_heal.json()
    assert d_heal["tests_passed"] is True
    assert d_heal["repair_attempts"] == 1
    assert d_heal["escalation_used"] is False
    # Verify retrieved repo files & Software DNA were injected into Ollama prompt
    assert any("TARGET REPO SOFTWARE DNA" in p for p in ollama_prompts)
    assert any("RELEVANT EXISTING REPOSITORY FILES" in p for p in ollama_prompts)

    # Approve & merge -> triggers LEARN_PROMOTE in UnifiedAutonomousBrain
    ap = client.post("/git/approve-push", json={"run_id": d_heal["run_id"], "push_remote": False})
    assert ap.status_code == 200, ap.text
    assert ap.json()["learned"]["promoted"] is True

    brain_stat = client.get("/brain/status").json()
    assert brain_stat["total_runs"] >= 1
    assert brain_stat["engineering_lessons_count"] >= 1
    assert brain_stat["promoted_capabilities_count"] >= 1
    assert "local_bridge" in brain_stat["engines_connected"]

    # 3. Deterministic loop-breaker + Tier-4 Escalation fallback test:
    # Local Ollama keeps returning identical broken code -> loop-breaker triggers early (attempt 1, not 3),
    # then escalates to gemini-hydrogen-low which fixes it cleanly.
    local_repair_calls = {"n": 0}

    def _failing_local_ollama(model: str, prompt: str, timeout: int = 90) -> str:
        if "Return ONLY" in prompt:
            local_repair_calls["n"] += 1
            return json.dumps(
                {
                    "summary": "Still broken",
                    "files": [
                        {
                            "path": "app/escalated_mod.py",
                            "content": "import sys\n\ndef ok() -> bool:\n    return True\n",
                        }
                    ],
                }
            )
        return "- Plan escalated_mod.py"

    def _tier4_fixer(policy_model: str, prompt: str) -> str:
        assert policy_model == "gemini-hydrogen-low"
        return json.dumps(
            {
                "summary": "Tier-4 repaired unused import",
                "files": [
                    {
                        "path": "app/escalated_mod.py",
                        "content": '"""Escalated module."""\n\n\ndef ok() -> bool:\n    return True\n',
                    }
                ],
            }
        )

    monkeypatch.setattr(bridge, "_ollama_generate", _failing_local_ollama)
    monkeypatch.setattr(
        bridge,
        "_TIER4_CLIENT",
        Tier4EscalationClient(provider_fn=_tier4_fixer),
    )

    r_esc = client.post(
        "/ai/think-and-edit",
        json={
            "repo_slug": "pantry-ops-v3",
            "prompt": "Add escalated_mod cleanly",
            "max_repair_attempts": 3,
            "allow_tier4_escalation": True,
        },
    )
    assert r_esc.status_code == 200, r_esc.text
    d_esc = r_esc.json()
    assert d_esc["tests_passed"] is True
    # Loop-breaker must stop local repairs after identical error repeats on attempt 1 (initial + 1 repair = 2)
    assert local_repair_calls["n"] == 2
    assert d_esc["repair_attempts"] == 1
    assert d_esc["escalation_used"] is True
    assert d_esc["escalation_model"] == "gemini-hydrogen-low"

    # Clean up temp branch via reject-revert and verify UnifiedAutonomousBrain marks rejected_reverted
    rej = client.post("/git/reject-revert", json={"run_id": d_esc["run_id"]})
    assert rej.status_code == 200
    brain_after_rej = UnifiedAutonomousBrain(brain_db)
    rej_runs = [
        r for r in brain_after_rej.get_status()["recent_runs"] if r["run_id"] == d_esc["run_id"]
    ]
    assert rej_runs and rej_runs[0]["status"] == "rejected_reverted"

    # Verify UnifiedAutonomousBrain releases all SQLite handles cleanly on Windows (0 WinError 32)
    from packages.network_orchestration.unified_autonomous_brain import UnifiedBrainRun

    ephemeral_db = tmp_path / "ephemeral_brain.db"
    ephemeral_brain = UnifiedAutonomousBrain(ephemeral_db)
    ephemeral_brain.upsert_run(
        UnifiedBrainRun(
            run_id="r-ephem",
            engine_source="local_bridge",
            repo_slug="demo",
            prompt="test",
        )
    )
    ephemeral_brain.record_approved_outcome(
        run_id="r-ephem",
        repo_slug="demo",
        domain="general",
        reused_components=[],
        fixes_summary=[],
        capability_name="demo-cap",
        tests_passed=True,
        rule001_passed=True,
    )
    ephemeral_db.unlink()
    assert not ephemeral_db.exists()


def test_v3_04_l3_scaffolder_blocks_copyleft_and_generates_valid_sbom(tmp_path: Path) -> None:
    cat = tmp_path / "catalog"
    (cat / "inventree").mkdir(parents=True)
    (cat / "inventree" / "capabilities.json").write_text(
        json.dumps(
            [
                {
                    "name": "stock-tracker",
                    "license": "MIT",
                    "maturity": "L3",
                    "summary": "Inventory tracking",
                }
            ]
        ),
        encoding="utf-8",
    )
    (cat / "paperless-ngx").mkdir(parents=True)
    (cat / "paperless-ngx" / "capabilities.json").write_text(
        json.dumps(
            [
                {
                    "name": "ocr-pipeline",
                    "license": "GPL-3.0",
                    "maturity": "L3",
                    "summary": "Inventory OCR",
                }
            ]
        ),
        encoding="utf-8",
    )

    ws_dir = tmp_path / "analytics-hub"
    report = compose_l3_domain_app(
        ws_dir,
        "analytics-hub",
        "Analytics Hub",
        "Telemetry and observability analytics dashboard for inventory tracking",
        catalog_root=cat,
    )
    assert report.domain == "analytics_telemetry"
    assert any(c.source_repo == "inventree" for c in report.composed_capabilities)
    assert not any(c.source_repo == "paperless-ngx" for c in report.composed_capabilities)
    assert any("paperless-ngx" in b for b in report.blocked_copyleft)

    sbom = json.loads((ws_dir / "sbom.cyclonedx.json").read_text(encoding="utf-8"))
    assert sbom["bomFormat"] == "CycloneDX"
    assert sbom["specVersion"] == "1.5"
    assert all("GPL" not in comp["licenses"][0]["license"]["id"] for comp in sbom["components"])


def test_v3_05_durable_control_plane_state_and_live_7_specialists(
    tmp_path: Path, monkeypatch: Any
) -> None:
    cp_dir = ROOT / "apps" / "control-plane"
    if str(cp_dir) not in sys.path:
        sys.path.insert(0, str(cp_dir))
    monkeypatch.setenv("ENVIOR_UNIFIED_BRAIN_DB", str(tmp_path / "cp_brain.db"))

    from app.durable_state import load_subsystem_snapshot, save_subsystem_snapshot

    from app.main import app

    # 1. Durable subsystem snapshot survives reload with SHA-256 verification
    saved = save_subsystem_snapshot("v3_restart_test", {"records": [1, 2, 3], "ok": True})
    assert len(saved["sha256"]) == 64
    reloaded = load_subsystem_snapshot("v3_restart_test")
    assert reloaded == {"records": [1, 2, 3], "ok": True}

    client = TestClient(app)
    dur = client.get("/api/v1/system/durability-status")
    assert dur.status_code == 200
    dur_data = dur.json()
    assert dur_data["all_checksums_valid"] is True
    assert any(s["subsystem_key"] == "v3_restart_test" for s in dur_data["subsystems"])

    # 2. Live 7-Specialist Discovery Orchestrator (with deterministic injected live adapters)
    orch = build_live_specialist_orchestrator(
        github_fetcher=lambda t: [
            {
                "source": "github",
                "title": "inventree/InvenTree",
                "url": "https://github.com/inventree/InvenTree",
                "summary": f"OSS inventory for {t}",
                "license": "MIT",
                "stars": "4500",
            }
        ],
        arxiv_fetcher=lambda t: [
            {
                "source": "arxiv",
                "title": f"Reliable {t} Systems",
                "url": "https://arxiv.org/abs/2501.00001",
                "summary": "Empirical study",
            }
        ],
        hn_fetcher=lambda t: [
            {
                "source": "hackernews",
                "title": f"Postmortem: {t} outage lessons",
                "url": "https://news.ycombinator.com/item?id=12345",
                "points": "210",
            }
        ],
        ollama_synth=lambda _p: "High-leverage modular opportunity verified by 3 live sources.",
    )
    dossier = orch.run_investigation("inv-v3-001", "cold-chain inventory alerts")
    assert len(dossier.contributions) == 7
    assert "https://github.com/inventree/InvenTree" in dossier.all_evidence_refs
    assert "https://arxiv.org/abs/2501.00001" in dossier.all_evidence_refs
    assert "https://news.ycombinator.com/item?id=12345" in dossier.all_evidence_refs
    # Authentic disagreements preserved (support vs caution)
    assert len(dossier.disagreements) >= 1

    # 3. Control Plane API endpoint enforces WriteRole auth (403 for read_only_viewer, 200 for platform_admin)
    resp_denied = client.post(
        "/api/v1/discovery/specialists/investigate",
        headers={"X-User-Role": "read_only_viewer"},
        json={"topic": "warehouse telemetry", "enable_live_network": False},
    )
    assert resp_denied.status_code == 403

    resp = client.post(
        "/api/v1/discovery/specialists/investigate",
        headers={"X-User-Role": "platform_admin"},
        json={"topic": "warehouse telemetry", "enable_live_network": False},
    )
    assert resp.status_code == 200, resp.text
    api_dossier = resp.json()
    assert len(api_dossier["contributions"]) == 7
    assert load_subsystem_snapshot("discovery_specialists_latest") is not None

    # 4. Restart survival tests for VerificationCenter, AutonomyApproval, and AgentObservatory
    import app.agent_observatory_routes as obs_routes
    import app.autonomy_approval_routes as auto_routes
    import app.verification_center_routes as vc_routes

    import workers.security.autonomy_approval_manager as auto_mgr_mod
    from packages.foundry_ui.agent_observatory import AgentObservatoryService
    from packages.foundry_ui.verification_center import VerificationCenterRegistry

    # 4a. VerificationCenter survives simulated process restart including _inputs (/invalidate -> 200)
    vc_routes.reset_verification_center_registry()
    create_vc = client.post(
        "/api/v1/verification-center/sessions",
        headers={"X-User-Role": "platform_admin"},
        json={
            "project_slug": "proj-v3-restart",
            "release_version": "1.0.0",
            "environment_identity": {"commit_sha": "abc1234", "build_id": "b1"},
        },
    )
    assert create_vc.status_code == 201, create_vc.text
    sid = create_vc.json()["session_id"]
    # Simulate cold process restart (wipe in-memory singleton without deleting DB snapshot)
    vc_routes._REGISTRY = VerificationCenterRegistry()
    vc_routes._HYDRATED_ID = None
    inv = client.post(
        f"/api/v1/verification-center/sessions/{sid}/invalidate",
        headers={"X-User-Role": "platform_admin"},
        json={"new_commit_sha": "def5678", "reason": "post-restart code change"},
    )
    assert inv.status_code == 200, inv.text
    assert inv.json()["environment_identity"]["commit_sha"] == "def5678"
    vc_routes.reset_verification_center_registry()

    # 4b. AutonomyApprovalManager survives simulated process restart
    auto_routes.reset_autonomy_approval_durable_state()
    auto_mgr_mod._default_manager = auto_mgr_mod.AutonomyApprovalManager()
    mode_resp = client.patch(
        "/api/v1/autonomy/projects/proj-v3-auto/mode",
        json={"mode": "trusted_autonomous", "updated_by": "v3-test"},
    )
    assert mode_resp.status_code == 200, mode_resp.text
    # Simulate process restart
    auto_mgr_mod._default_manager = auto_mgr_mod.AutonomyApprovalManager()
    auto_routes._AUTONOMY_HYDRATED_MGR_ID = None
    reloaded_settings = client.get("/api/v1/autonomy/projects/proj-v3-auto/settings")
    assert reloaded_settings.status_code == 200
    assert reloaded_settings.json()["mode"] == "trusted_autonomous"
    auto_routes.reset_autonomy_approval_durable_state()
    auto_mgr_mod._default_manager = auto_mgr_mod.AutonomyApprovalManager()

    # 4c. AgentObservatoryService survives simulated process restart
    obs_routes.reset_agent_observatory_service()
    up_obs = client.post(
        "/api/v1/agent-observatory/assignments",
        headers={"X-User-Role": "platform_admin"},
        json={
            "assignment_id": "assign-v3-restart",
            "agent_id": "agent-builder-1",
            "role": "builder",
            "task_title": "Verify durable observatory",
        },
    )
    assert up_obs.status_code == 201, up_obs.text
    # Simulate cold process restart
    obs_routes._SERVICE = AgentObservatoryService()
    obs_routes._OBSERVATORY_HYDRATED_ID = None
    reloaded_obs = client.get(
        "/api/v1/agent-observatory/assignments/assign-v3-restart",
        headers={"X-User-Role": "platform_admin"},
    )
    assert reloaded_obs.status_code == 200, reloaded_obs.text
    assert reloaded_obs.json()["agent_id"] == "agent-builder-1"
    obs_routes.reset_agent_observatory_service()

    # 5. Control Plane /api/v1/inbox/brain-status returns unified brain telemetry
    bs = client.get("/api/v1/inbox/brain-status")
    assert bs.status_code == 200
    assert "total_runs" in bs.json()
    assert UnifiedAutonomousBrain(tmp_path / "cp_brain.db").get_status()["total_runs"] == 0


def test_v3_06_intent_routing_github_harvester_and_honest_bridge_failure(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """Verify natural-language commands obey user intent (GitHub harvest vs honest code-edit failure)."""
    from packages.network_orchestration.live_github_harvester import (
        classify_user_intent,
        harvest_github_features,
    )

    assert (
        classify_user_intent("go online on github and get a bunch of features") == "github_harvest"
    )
    assert classify_user_intent("investigate realtime vector search") == "investigate"
    assert classify_user_intent("scaffold a new app for fleet dispatch") == "scaffold_app"
    assert classify_user_intent("add /ping health endpoint to app/main.py") == "code_edit"

    fake_items = [
        {
            "full_name": "tiangolo/fastapi",
            "html_url": "https://github.com/tiangolo/fastapi",
            "stargazers_count": 82000,
            "license": {"spdx_id": "MIT"},
            "language": "Python",
            "description": "FastAPI web framework",
            "topics": ["fastapi", "python", "api"],
            "default_branch": "master",
        },
        {
            "full_name": "copyleft-org/gpl-tool",
            "html_url": "https://github.com/copyleft-org/gpl-tool",
            "stargazers_count": 5000,
            "license": {"spdx_id": "GPL-3.0"},
            "language": "Python",
            "description": "Copyleft tool",
            "topics": ["gpl"],
            "default_branch": "main",
        },
    ]
    report = harvest_github_features(
        "go online on github and get a bunch of features",
        max_repos=5,
        fetcher=lambda _q, _n: fake_items,
    )
    assert len(report.admitted_features) == 1
    assert report.admitted_features[0].repo_full_name == "tiangolo/fastapi"
    assert len(report.blocked_repos) == 1
    assert report.blocked_repos[0].license_spdx == "GPL-3.0"

    # Control Plane AGY Terminal obeys plain-English GitHub harvest command
    cp_dir = ROOT / "apps" / "control-plane"
    if str(cp_dir) not in sys.path:
        sys.path.insert(0, str(cp_dir))
    import app.project_inbox_routes as inbox_routes

    from app.main import app as cp_app

    monkeypatch.setenv("ENVIOR_INBOX_ROOT", str(tmp_path / "inbox"))
    monkeypatch.setattr(
        inbox_routes,
        "harvest_github_features",
        lambda prompt, **kw: harvest_github_features(prompt, fetcher=lambda _q, _n: fake_items),
    )
    cp_client = TestClient(cp_app)
    term_resp = cp_client.post(
        "/api/v1/inbox/command",
        json={"command": "go online on github and get a bunch of features"},
    )
    assert term_resp.status_code == 200
    assert term_resp.json()["exit_code"] == 0
    assert "tiangolo/fastapi" in term_resp.json()["stdout"]

    # Local AI Bridge: honest failure (NO fake docs/refinements stub!) + /catalog/capabilities 200
    ws_root = tmp_path / "ws"
    ws_root.mkdir()
    monkeypatch.setenv("ENVIOR_WORKSPACES_ROOT", str(ws_root))
    monkeypatch.setenv("ENVIOR_BRIDGE_DB_PATH", str(tmp_path / "bridge.db"))
    monkeypatch.setenv("ENVIOR_UNIFIED_BRAIN_DB", str(tmp_path / "brain.db"))
    monkeypatch.setenv("ENVIOR_BRIDGE_NO_AUTH", "true")

    import scripts.envior_local_bridge as bridge

    b_client = TestClient(bridge.app)
    cat_resp = b_client.get("/catalog/capabilities")
    assert cat_resp.status_code == 200
    assert isinstance(cat_resp.json(), list)

    sc = b_client.post(
        "/projects/scaffold",
        json={
            "slug": "honest-repo",
            "name": "Honest Repo",
            "prompt": "Simple API",
            "init_git": True,
        },
    )
    assert sc.status_code == 200
    repo_dir = ws_root / "honest-repo"
    monkeypatch.setenv("ENVIOR_EXTRA_REPOS_JSON", json.dumps({"honest-repo": str(repo_dir)}))
    monkeypatch.setattr(bridge, "_ollama_models", lambda: (True, ["qwen2.5-coder:14b"]))
    monkeypatch.setattr(bridge, "_ollama_generate", lambda m, p, timeout=90: None)

    fail_resp = b_client.post(
        "/ai/think-and-edit",
        json={
            "repo_slug": "honest-repo",
            "prompt": "Add a /ping endpoint to app/main.py",
            "allow_tier4_escalation": False,
        },
    )
    assert fail_resp.status_code == 200
    fd = fail_resp.json()
    assert fd["status"] == "failed_no_edits"
    assert fd["tests_passed"] is False
    assert fd["changed_files"] == []
    assert not (repo_dir / "docs" / "refinements").exists()
