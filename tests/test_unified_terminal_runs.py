"""End-to-end tests for Envior Command Terminal unified 4-mode runs, restart recovery,
self-healing repair loop, Local Bridge (/runs, /exec, /stream), Control Plane, and MDS CLI.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
CONTROL_PLANE_DIR = ROOT / "apps" / "control-plane"
for p in (str(ROOT), str(CONTROL_PLANE_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from packages.envior_cli.mds import execute_mds  # noqa: E402
from packages.network_orchestration.mds_workflow_engine import (  # noqa: E402
    STAGE_ORDER,
    UnifiedMDSWorkflowEngine,
    WorkflowJobStatus,
    WorkflowStage,
)
from packages.network_orchestration.unified_terminal_runner import (  # noqa: E402
    RunMode,
    UnifiedRunRequest,
    UnifiedTerminalRunner,
    compute_phase_budgets,
    detect_run_mode,
)


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _init_sample_repo(repo_dir: Path, *, broken: bool = False) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    (repo_dir / "tests").mkdir(exist_ok=True)
    (repo_dir / "calc.py").write_text(
        "def add(a: int, b: int) -> int:\n"
        + ("    return a - b\n" if broken else "    return a + b\n"),
        encoding="utf-8",
    )
    (repo_dir / "tests" / "test_calc.py").write_text(
        "from calc import add\n\n"
        "def test_add_positive() -> None:\n"
        "    assert add(2, 3) == 5\n",
        encoding="utf-8",
    )
    _git(repo_dir, "init", "-b", "main")
    _git(repo_dir, "config", "user.email", "test@envior.local")
    _git(repo_dir, "config", "user.name", "Envior Test")
    _git(repo_dir, "add", ".")
    _git(repo_dir, "commit", "-m", "initial commit")


def test_workflow_engine_restart_recovery_never_duplicates_completed_stages(
    tmp_path: Path,
) -> None:
    """Prove an interrupted job resumes from its exact stage without re-executing completed stages."""
    db_path = tmp_path / "restart.db"
    engine1 = UnifiedMDSWorkflowEngine(db_path)
    engine1.start_project("proj-restart", idempotency_key="idem-restart-1")

    call_counts: dict[str, int] = {s.value: 0 for s in STAGE_ORDER}

    def _make_executors() -> dict[WorkflowStage, object]:
        return {
            stage: (
                lambda _job, st=stage: (
                    call_counts.__setitem__(st.value, call_counts[st.value] + 1)
                    or {"stage": st.value, "runs": call_counts[st.value]}
                )
            )
            for stage in STAGE_ORDER
        }

    executors = _make_executors()
    # Execute first 3 stages, then simulate abrupt process crash / pause
    for _ in range(3):
        engine1.execute_stage("proj-restart", executors=executors)  # type: ignore[arg-type]

    # Simulate partial crash where stage 4 output was persisted before job pointer advanced
    job_mid = engine1.get_job("proj-restart")
    assert job_mid.stage == WorkflowStage.BUILD_REPAIR
    engine1._save_stage_output(
        "proj-restart",
        WorkflowStage.BUILD_REPAIR,
        {"stage": "BUILD_REPAIR", "runs": 1, "from_prior_process": True},
        0.12,
    )
    call_counts[WorkflowStage.BUILD_REPAIR.value] = 1
    engine1.pause("proj-restart")

    # Fresh engine instance after restart
    engine2 = UnifiedMDSWorkflowEngine(db_path)
    done_job, outputs = engine2.resume_from_checkpoint(
        "proj-restart", executors=executors  # type: ignore[arg-type]
    )

    assert done_job.status == WorkflowJobStatus.COMPLETED
    assert len(done_job.completed_stages) == 7
    # Every single stage ran EXACTLY ONCE — zero duplicate work!
    assert all(count == 1 for count in call_counts.values()), call_counts
    assert outputs["BUILD_REPAIR"]["from_prior_process"] is True


def test_mode_detection_and_60_min_phase_budgets() -> None:
    assert (
        detect_run_mode(
            "Run DscvrySrch to find the next overlooked workflow or industry to help.",
            RunMode.AUTO,
        )
        == RunMode.DISCOVERY_ONLY.value
    )
    assert (
        detect_run_mode(
            "Find an overlooked workflow in food donation logistics. Build the strongest prototype you can verify in one hour. Use synthetic data. Begin.",
            RunMode.AUTO,
        )
        == RunMode.DISCOVERY_TO_MVP.value
    )
    assert (
        detect_run_mode(
            "Build a check-in app for a community tool library. Begin.",
            RunMode.AUTO,
        )
        == RunMode.NEW_PROJECT.value
    )
    assert (
        detect_run_mode(
            "Test Harborlight's intake on mobile. Fix clear regressions in a branch and open a draft PR.",
            RunMode.AUTO,
        )
        == RunMode.EXISTING_PROJECT_TEST_REPAIR.value
    )
    assert (
        detect_run_mode(
            "Improve Envior's restart recovery. Prove an interrupted job resumes without duplicating work.",
            RunMode.AUTO,
        )
        == RunMode.SELF_BUILD.value
    )
    disc_budget = compute_phase_budgets(RunMode.DISCOVERY_TO_MVP.value, 60)
    assert disc_budget == {
        "DISCOVERY": 8.0,
        "INTAKE": 5.0,
        "BUILD_REPAIR": 25.0,
        "VERIFY": 15.0,
        "PREVIEW": 7.0,
    }
    assert sum(disc_budget.values()) == 60.0


def test_new_project_and_discovery_to_mvp_end_to_end(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    ws_root = tmp_path / "workspaces"
    ws_root.mkdir()
    monkeypatch.setenv("ENVIOR_WORKSPACES_ROOT", str(ws_root))
    runner = UnifiedTerminalRunner(
        db_path=tmp_path / "terminal_runs.db",
        workspaces_root=ws_root,
        brain_db_path=tmp_path / "brain.db",
    )

    # Mode 1: New Project (one-prompt build)
    rec1 = runner.start_run(
        UnifiedRunRequest(
            prompt="Build a check-in app for a community tool library. Begin.",
            mode=RunMode.AUTO,
            project_slug="tool-library-checkin",
            use_ollama=False,
            sync=True,
        )
    )
    assert rec1.mode == RunMode.NEW_PROJECT.value
    assert rec1.status == "awaiting_decision"
    assert rec1.tests_passed is True
    assert rec1.rule001_passed is True
    assert rec1.preview_url == "/api/v1/preview/tool-library-checkin/"
    assert (ws_root / "tool-library-checkin" / "ROADMAP.md").is_file()
    assert (ws_root / "tool-library-checkin" / "DRAFT_PR.md").is_file()
    assert len(rec1.acceptance_checks) >= 3
    assert all(c.passed for c in rec1.acceptance_checks)
    assert rec1.production_deploy_approved is False

    # Approve Draft PR -> merges cleanly; production deploy stays separate!
    approved = runner.approve_run(rec1.run_id, push_remote=False)
    assert approved["status"] == "approved_merged"
    assert approved["production_deploy_approved"] is False

    # Separate Production Deploy Approval gate
    prod = runner.approve_production_deploy(rec1.run_id, actor="miles", notes="Ready for prod")
    assert prod["status"] == "production_approved"
    assert prod["production_deploy_approved"] is True

    # Mode 2b: Discovery-only ("just run DscvrySrch looking for the next workflow or industry to help")
    rec_disc = runner.start_run(
        UnifiedRunRequest(
            prompt="Run DscvrySrch to find the next overlooked workflow in cold-chain clinic logistics.",
            mode=RunMode.AUTO,
            model="qwen2.5-coder:14b",
            use_ollama=False,
            enable_live_network=False,
            sync=True,
        )
    )
    assert rec_disc.mode == RunMode.DISCOVERY_ONLY.value
    assert rec_disc.model_used == "qwen2.5-coder:14b"
    assert rec_disc.tests_passed is True
    assert len(rec_disc.opportunities) == 3
    assert all(opp.get("launch_prompt") for opp in rec_disc.opportunities)
    assert rec_disc.roadmap_markdown

    # Mode 2: Discovery -> 1h MVP with synthetic data
    rec2 = runner.start_run(
        UnifiedRunRequest(
            prompt="Find an overlooked workflow in food donation logistics. Build the strongest prototype you can verify in one hour. Use synthetic data. Begin.",
            mode=RunMode.AUTO,
            project_slug="food-donation-dispatch",
            use_ollama=False,
            enable_live_network=False,
            sync=True,
        )
    )
    assert rec2.mode == RunMode.DISCOVERY_TO_MVP.value
    assert rec2.tests_passed is True
    assert rec2.discovery_evidence is not None
    assert rec2.phase_budgets_min["DISCOVERY"] == 8.0
    assert (ws_root / "food-donation-dispatch" / "app" / "seed_data.py").is_file()
    assert (ws_root / "food-donation-dispatch" / "ROADMAP.md").is_file()
    assert (ws_root / "food-donation-dispatch" / "DRAFT_PR.md").is_file()
    assert rec2.preview_url == "/api/v1/preview/food-donation-dispatch/"


def test_existing_repo_repair_self_healing_loop_and_checkpoint_resume(
    tmp_path: Path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    repo_dir = tmp_path / "harborlight"
    _init_sample_repo(repo_dir, broken=True)
    monkeypatch.setenv("ENVIOR_EXTRA_REPOS_JSON", json.dumps({"harborlight": str(repo_dir)}))

    runner = UnifiedTerminalRunner(
        db_path=tmp_path / "repair_runs.db",
        workspaces_root=tmp_path / "workspaces",
        brain_db_path=tmp_path / "brain.db",
    )

    # 1. Self-healing targeted repair fixes failing baseline -> reruns failed check -> regression passes
    def _fix_hook(_work_dir: Path, failed, _attempt: int):  # type: ignore[no-untyped-def]
        assert failed.check_id == "repo-pytest"
        return [{"path": "calc.py", "search": "return a - b", "replace": "return a + b"}]

    fixed = runner.start_run(
        UnifiedRunRequest(
            prompt="Test Harborlight's intake on mobile. Fix clear regressions in a branch and open a draft PR.",
            mode=RunMode.EXISTING_PROJECT_TEST_REPAIR,
            repo_slug="harborlight",
            use_ollama=False,
            sync=True,
        ),
        repair_hook=_fix_hook,
    )
    assert fixed.before_evidence is not None and fixed.before_evidence["passed"] is False
    assert fixed.after_evidence is not None and fixed.after_evidence["passed"] is True
    assert fixed.tests_passed is True
    assert fixed.repair_attempts == 1
    assert fixed.status == "awaiting_decision"
    assert "return a + b" in fixed.git_diff
    assert any(c.before_passed is False and c.passed is True for c in fixed.acceptance_checks)

    # Reject cleans up branch and restores original file
    rej = runner.reject_run(fixed.run_id)
    assert rej["status"] == "rejected_reverted"
    assert "return a - b" in (repo_dir / "calc.py").read_text(encoding="utf-8")

    # 2. Repeated failure triggers loop breaker -> resumable checkpoint with exact failed check
    def _noop_bad_repair(_work_dir: Path, _failed, _attempt: int):  # type: ignore[no-untyped-def]
        return [{"path": "calc.py", "search": "return a - b", "replace": "return a - b  # still wrong"}]

    chk = runner.start_run(
        UnifiedRunRequest(
            prompt="Fix clear regressions in harborlight",
            mode=RunMode.EXISTING_PROJECT_TEST_REPAIR,
            repo_slug="harborlight",
            use_ollama=False,
            max_repair_attempts=3,
            sync=True,
        ),
        repair_hook=_noop_bad_repair,
    )
    assert chk.status == "checkpointed"
    assert chk.resumable is True
    assert chk.failed_check is not None
    assert chk.failed_check["check_id"] == "repo-pytest"

    # Resume checkpoint with targeted fix -> passes!
    resumed = runner.resume_run(
        chk.run_id,
        explicit_edits=[
            {"path": "calc.py", "search": "return a - b  # still wrong", "replace": "return a + b"}
        ],
        use_ollama=False,
        sync=True,
    )
    assert resumed.tests_passed is True
    assert resumed.status == "awaiting_decision"


def test_self_build_isolated_worktree_and_interrupt_resume(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    repo_dir = tmp_path / "sample_envior"
    _init_sample_repo(repo_dir, broken=False)
    monkeypatch.setenv("ENVIOR_EXTRA_REPOS_JSON", json.dumps({"sample_envior": str(repo_dir)}))

    runner = UnifiedTerminalRunner(
        db_path=tmp_path / "self_build.db",
        repo_root=tmp_path,
        workspaces_root=tmp_path / "workspaces",
        brain_db_path=tmp_path / "brain.db",
    )

    # Interrupt right after INTAKE, then resume from a brand-new runner instance
    interrupted = runner.start_run(
        UnifiedRunRequest(
            prompt="Improve Envior's restart recovery. Prove an interrupted job resumes without duplicating work.",
            mode=RunMode.SELF_BUILD,
            repo_slug="sample_envior",
            use_ollama=False,
            explicit_edits=[{"path": "RECOVERY_PROOF.md", "content": "# Verified Restart Recovery\n"}],
            sync=True,
        ),
        interrupt_after_stage=WorkflowStage.INTAKE,
    )
    assert interrupted.status == "checkpointed"
    assert interrupted.resumable is True
    assert interrupted.worktree_path is not None
    assert Path(interrupted.worktree_path).exists()
    # Main checkout remains completely untouched while self-build runs in isolated worktree
    assert not (repo_dir / "RECOVERY_PROOF.md").exists()

    # Simulate process restart with new UnifiedTerminalRunner pointing to same SQLite DB
    runner2 = UnifiedTerminalRunner(
        db_path=tmp_path / "self_build.db",
        repo_root=tmp_path,
        workspaces_root=tmp_path / "workspaces",
        brain_db_path=tmp_path / "brain.db",
    )
    resumed = runner2.resume_run(
        interrupted.run_id,
        explicit_edits=[{"path": "RECOVERY_PROOF.md", "content": "# Verified Restart Recovery\n"}],
        use_ollama=False,
        sync=True,
    )
    assert resumed.tests_passed is True
    assert resumed.status == "awaiting_decision"
    assert "RECOVERY_PROOF.md" in resumed.changed_files
    assert not (repo_dir / "RECOVERY_PROOF.md").exists()

    # Approve merges worktree branch into main repo and cleans up worktree
    merged = runner2.approve_run(interrupted.run_id, push_remote=False)
    assert merged["status"] == "approved_merged"
    assert (repo_dir / "RECOVERY_PROOF.md").exists()
    assert not Path(interrupted.worktree_path).exists()


def test_local_bridge_control_plane_and_mds_cli_unified_contract(
    tmp_path: Path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    ws_root = tmp_path / "workspaces"
    ws_root.mkdir()
    monkeypatch.setenv("ENVIOR_WORKSPACES_ROOT", str(ws_root))
    monkeypatch.setenv("ENVIOR_BRIDGE_DB_PATH", str(tmp_path / "bridge.db"))
    monkeypatch.setenv("ENVIOR_TERMINAL_RUNS_DB", str(tmp_path / "bridge.db"))
    monkeypatch.setenv("ENVIOR_UNIFIED_BRAIN_DB", str(tmp_path / "brain.db"))
    monkeypatch.setenv("ENVIOR_BRIDGE_NO_AUTH", "true")
    monkeypatch.setenv("ENVIOR_INBOX_ROOT", str(tmp_path / "inbox"))

    # 1. Local Bridge: POST /runs, GET /runs, GET /runs/{id}/stream, POST /exec
    import scripts.envior_local_bridge as bridge

    b_client = TestClient(bridge.app)
    r_create = b_client.post(
        "/runs",
        json={
            "prompt": "Build a check-in app for a community tool library. Begin.",
            "project_slug": "bridge-tool-lib",
            "use_ollama": False,
            "sync": True,
        },
    )
    assert r_create.status_code == 200
    created = r_create.json()
    run_id = created["run_id"]
    assert created["tests_passed"] is True
    assert created["preview_url"] == "/api/v1/preview/bridge-tool-lib/"
    assert created["local_preview_url"] == "/preview/bridge-tool-lib/"
    assert len(created["events"]) >= 5

    # Local Bridge serves live interactive preview + proxied API writes directly!
    local_prev = b_client.get(created["local_preview_url"])
    assert local_prev.status_code == 200
    assert "Create Record" in local_prev.text
    assert "/preview/bridge-tool-lib" in local_prev.text
    local_post = b_client.post(
        "/preview/bridge-tool-lib/api/v1/records",
        json={"title": "Saw #09", "category": "tools", "quantity": 1},
    )
    assert local_post.status_code == 201

    # Cross-endpoint parity: GET /runs, GET /runs/{id}, and GET /brain/status all agree
    r_list = b_client.get("/runs").json()
    assert any(r["run_id"] == run_id for r in r_list["runs"])
    r_one = b_client.get(f"/runs/{run_id}").json()
    assert r_one["run_id"] == run_id and r_one["status"] == "awaiting_decision"
    brain_st = b_client.get("/brain/status").json()
    assert any(r["run_id"] == run_id for r in brain_st["recent_runs"])

    # SSE Stream endpoint returns real persisted events
    r_stream = b_client.get(f"/runs/{run_id}/stream")
    assert r_stream.status_code == 200
    assert "event: stage" in r_stream.text
    assert "event: snapshot" in r_stream.text

    # /exec endpoint no longer 404s and wires directly into the unified runner
    r_exec = b_client.post("/exec", json={"command": "runs"})
    assert r_exec.status_code == 200
    assert run_id in r_exec.json()["stdout"]

    # 2. Control Plane: /api/v1/inbox/terminal-runs + live preview rendering
    from app.main import app as cp_app

    cp_client = TestClient(cp_app)
    cp_run = cp_client.post(
        "/api/v1/inbox/terminal-runs",
        json={
            "prompt": "Build a check-in app for a community tool library. Begin.",
            "project_slug": "cp-tool-lib",
            "use_ollama": False,
            "sync": True,
        },
    )
    assert cp_run.status_code == 200
    cp_data = cp_run.json()
    assert cp_data["tests_passed"] is True
    assert cp_data["preview_url"] == "/api/v1/preview/cp-tool-lib/"
    # Verify preview actually renders live HTML from the scaffolded app!
    prev_res = cp_client.get(cp_data["preview_url"])
    assert prev_res.status_code == 200
    assert "Create Record" in prev_res.text

    # 3. MDS CLI uses the exact same unified run request & store
    mds_db = tmp_path / "mds_unified.db"
    code, mds_run = execute_mds(
        [
            "--db-path",
            str(mds_db),
            "run",
            "Build a check-in app for a community tool library. Begin.",
            "--project-slug",
            "mds-tool-lib",
            "--no-ollama",
        ]
    )
    assert code == 0
    assert mds_run["tests_passed"] is True
    assert mds_run["preview_url"] == "/api/v1/preview/mds-tool-lib/"

    code_list, mds_runs = execute_mds(["--db-path", str(mds_db), "runs"])
    assert code_list == 0
    assert any(r["run_id"] == mds_run["run_id"] for r in mds_runs["runs"])
