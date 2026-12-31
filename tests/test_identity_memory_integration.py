"""End-to-end verification tests for ENVIOR Identity Constitution & Memory Integration (PR-ID-01..03)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from packages.common_models.identity_memory import (  # noqa: E402
    IDENTITY_DOC_REL_PATH,
    IDENTITY_MEMORY_TITLE,
    IDENTITY_MEMORY_TYPE,
    build_identity_memory_record,
    format_identity_prompt_block,
    load_envior_identity_context,
)
from workers.intelligence.dna_analyzer import analyze_repository  # noqa: E402


def test_identity_constitution_loader_reads_repo_file_and_fallback(tmp_path: Path) -> None:
    ctx = load_envior_identity_context(ROOT)
    assert ctx.loaded_from_file is True
    assert ctx.title == IDENTITY_MEMORY_TITLE
    assert ctx.source_path == IDENTITY_DOC_REL_PATH
    assert ctx.pillars == ["People", "Process", "Technology"]
    assert len(ctx.sha256) == 64
    assert "PEOPLE" in ctx.prompt_digest
    assert "PROCESS" in ctx.prompt_digest
    assert "TECHNOLOGY" in ctx.prompt_digest
    assert (
        "14 Verification Gates" in ctx.full_markdown
        or "14 verification gates" in ctx.full_markdown.lower()
    )

    prompt_block = format_identity_prompt_block(ROOT)
    assert ctx.sha256[:16] in prompt_block
    assert IDENTITY_DOC_REL_PATH in prompt_block

    # Fallback when file is absent (minimal worker runtime)
    fallback = load_envior_identity_context(tmp_path)
    assert fallback.loaded_from_file is False
    assert len(fallback.sha256) == 64
    assert "PEOPLE" in fallback.prompt_digest

    # Memory record shape satisfies P0-03 quality gates
    mem_rec = build_identity_memory_record(ROOT)
    assert mem_rec["category"] == "governance"
    assert mem_rec["memory_type"] == IDENTITY_MEMORY_TYPE
    assert mem_rec["scope"] == "shared"
    assert mem_rec["reviewed"] is True
    assert mem_rec["confidence"] == 1.0
    assert len(mem_rec["evidence_refs"]) >= 2
    assert len(mem_rec["outcome_links"]) >= 1


def test_control_plane_identity_memory_seed_idempotency_and_raw_parity(
    monkeypatch: Any,
) -> None:
    cp_dir = ROOT / "apps" / "control-plane"
    if str(cp_dir) not in sys.path:
        sys.path.insert(0, str(cp_dir))
    monkeypatch.setenv("ENVIOR_AUTH_MODE", "dev")

    from app.db import Base, get_db
    from app.main import app

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    def _override_db() -> Any:
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    headers = {"X-User-Role": "platform_admin"}
    try:
        client = TestClient(app)

        # 0. Fail-closed RBAC check: developer lacks project:create permission -> 403
        denied = client.post(
            "/api/v1/engineering-memory/seed-identity",
            headers={"X-User-Role": "developer"},
        )
        assert denied.status_code == 403

        # 1. Explicit seed creates exactly one canonical governance record
        s1 = client.post("/api/v1/engineering-memory/seed-identity", headers=headers)
        assert s1.status_code == 200, s1.text
        d1 = s1.json()
        assert d1["seeded"] is True
        assert d1["created"] is True
        rec_id = d1["record"]["id"]

        # 2. Second seed is idempotent (no duplicate created)
        s2 = client.post("/api/v1/engineering-memory/seed-identity", headers=headers)
        assert s2.status_code == 200
        d2 = s2.json()
        assert d2["created"] is False
        assert d2["record"]["id"] == rec_id

        # 3. GET /identity matches raw GET /api/v1/engineering-memory parity
        ident = client.get("/api/v1/engineering-memory/identity")
        assert ident.status_code == 200
        ident_data = ident.json()
        assert ident_data["persisted"] is True
        assert ident_data["memory_record"]["id"] == rec_id
        assert ident_data["loaded_from_file"] is True

        raw_list = client.get(
            "/api/v1/engineering-memory",
            params={"category": "governance"},
        ).json()
        matching = [r for r in raw_list if r["memory_type"] == IDENTITY_MEMORY_TYPE]
        assert len(matching) == 1
        assert matching[0]["id"] == rec_id
        assert matching[0]["reviewed"] is True
        assert matching[0]["confidence"] == 1.0

        # 4. P0-03 Audit reports zero duplicates and zero unsupported entries for this record
        audit = client.get("/api/v1/engineering-memory/audit").json()
        assert audit["duplicates"] == []
        assert audit["unsupported_entries"] == []
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_local_bridge_identity_sqlite_durability_and_clean_git_hygiene(
    tmp_path: Path, monkeypatch: Any
) -> None:
    ws_root = tmp_path / "workspaces"
    ws_root.mkdir()
    bridge_db = tmp_path / "bridge_runs.db"
    monkeypatch.setenv("ENVIOR_WORKSPACES_ROOT", str(ws_root))
    monkeypatch.setenv("ENVIOR_BRIDGE_DB_PATH", str(bridge_db))
    monkeypatch.setenv("ENVIOR_BRIDGE_NO_AUTH", "true")

    import scripts.envior_local_bridge as bridge

    client = TestClient(bridge.app)

    # 1. Health & /identity expose loaded constitution + SQLite run store path
    h = client.get("/health").json()
    assert h["identity_loaded"] is True
    assert len(h["identity_sha256"]) == 64
    assert h["runs_db_path"] == str(bridge_db)

    ident = client.get("/identity").json()
    assert ident["loaded_from_file"] is True
    assert ident["pillars"] == ["People", "Process", "Technology"]

    # 2. Scaffold repo & add an unrelated dirty file to verify surgical git hygiene
    sc = client.post(
        "/projects/scaffold",
        json={
            "slug": "hygiene-proof",
            "name": "Hygiene Proof",
            "prompt": "Verify SQLite durability and surgical git hygiene",
            "init_git": True,
        },
    )
    assert sc.status_code == 200
    assert sc.json()["tests_passed"] is True
    repo_dir = ws_root / "hygiene-proof"
    monkeypatch.setenv("ENVIOR_EXTRA_REPOS_JSON", json.dumps({"hygiene-proof": str(repo_dir)}))

    unrelated_dirty = repo_dir / "LOCAL_USER_SCRATCH.txt"
    unrelated_dirty.write_text("do not delete or commit me\n", encoding="utf-8")

    # 3. Verify Ollama prompt injection includes ENVIOR Identity Constitution
    captured_prompts: list[str] = []

    def _fake_ollama(model: str, prompt: str, timeout: int = 90) -> str:
        captured_prompts.append(prompt)
        if "Return ONLY a JSON object" in prompt:
            return json.dumps(
                {
                    "summary": "Add identity verification note",
                    "lesson": "Always enforce identity constitution",
                    "files": [{"path": "IDENTITY_CHECK.md", "content": "# Verified\n"}],
                }
            )
        return "- Refine repo with identity check"

    monkeypatch.setattr(bridge, "_ollama_models", lambda: (True, ["qwen3:8b", "qwen2.5-coder:14b"]))
    monkeypatch.setattr(bridge, "_ollama_generate", _fake_ollama)

    r1 = client.post(
        "/ai/think-and-edit",
        json={"repo_slug": "hygiene-proof", "prompt": "Add identity note", "use_ollama": True},
    )
    assert r1.status_code == 200, r1.text
    run1 = r1.json()
    assert len(captured_prompts) == 2
    assert all("ENVIOR IDENTITY CONSTITUTION" in p for p in captured_prompts)
    assert run1["identity_sha256"] == ident["sha256"]

    # 4. Simulate bridge restart: verify run persisted in SQLite via fresh BridgeRunStore & /runs
    reloaded = bridge.BridgeRunStore(bridge_db).get(run1["run_id"])
    assert reloaded is not None
    assert reloaded["run_id"] == run1["run_id"]
    listed = client.get("/runs").json()
    assert any(item["run_id"] == run1["run_id"] for item in listed["runs"])

    # 5. Reject & Revert removes ONLY IDENTITY_CHECK.md and preserves LOCAL_USER_SCRATCH.txt
    rej = client.post("/git/reject-revert", json={"run_id": run1["run_id"]})
    assert rej.status_code == 200
    assert not (repo_dir / "IDENTITY_CHECK.md").exists()
    assert unrelated_dirty.exists()
    assert unrelated_dirty.read_text(encoding="utf-8") == "do not delete or commit me\n"

    # 6. Approve & Merge commits ONLY the run's explicit file (not LOCAL_USER_SCRATCH.txt)
    r2 = client.post(
        "/ai/think-and-edit",
        json={
            "repo_slug": "hygiene-proof",
            "prompt": "Add APPROVED_NOTE.md",
            "use_ollama": False,
            "explicit_edits": [{"path": "APPROVED_NOTE.md", "content": "# Approved\n"}],
        },
    )
    assert r2.status_code == 200
    run2 = r2.json()
    app_res = client.post(
        "/git/approve-push",
        json={"run_id": run2["run_id"], "push_remote": False},
    )
    assert app_res.status_code == 200
    assert app_res.json()["status"] == "approved_merged"
    assert (repo_dir / "APPROVED_NOTE.md").exists()
    assert unrelated_dirty.exists()
    # Confirm LOCAL_USER_SCRATCH.txt was NOT committed to git
    rc_ls, _ = bridge._run_proc(
        ["git", "ls-files", "--error-unmatch", "LOCAL_USER_SCRATCH.txt"], repo_dir
    )
    assert rc_ls != 0

    # 7. Pre-staged unrelated file in git index does NOT break approve-push and stays staged
    (repo_dir / "DESIGN.md").write_text("# Updated local design draft\n", encoding="utf-8")
    bridge._run_proc(["git", "add", "DESIGN.md"], repo_dir)
    r3 = client.post(
        "/ai/think-and-edit",
        json={
            "repo_slug": "hygiene-proof",
            "prompt": "Add SECOND_NOTE.md while DESIGN.md is pre-staged",
            "use_ollama": False,
            "explicit_edits": [{"path": "SECOND_NOTE.md", "content": "# Second\n"}],
        },
    )
    assert r3.status_code == 200
    app_res3 = client.post(
        "/git/approve-push",
        json={"run_id": r3.json()["run_id"], "push_remote": False},
    )
    assert app_res3.status_code == 200, app_res3.text
    assert app_res3.json()["status"] == "approved_merged"
    assert (repo_dir / "SECOND_NOTE.md").exists()
    _, staged_after = bridge._run_proc(["git", "diff", "--cached", "--name-only"], repo_dir)
    assert "DESIGN.md" in staged_after

    # 8. BridgeRunStore closes SQLite connections cleanly (unlink succeeds on Windows)
    temp_db = tmp_path / "closable_store.db"
    st = bridge.BridgeRunStore(temp_db)
    st.save({"run_id": "close-test", "repo_slug": "hygiene-proof", "status": "ok"})
    assert st.get("close-test") is not None
    temp_db.unlink()
    assert not temp_db.exists()


def test_local_bridge_auth_rejects_forged_jwt_and_accepts_signed_jwt(
    tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setenv("ENVIOR_BRIDGE_NO_AUTH", "false")
    monkeypatch.setenv("ENVIOR_API_TOKEN", "unit-test-bridge-secret")
    monkeypatch.setenv("ENVIOR_JWT_SECRET", "unit-test-jwt-secret")
    monkeypatch.setenv("ENVIOR_BRIDGE_DB_PATH", str(tmp_path / "auth_bridge.db"))

    cp_dir = ROOT / "apps" / "control-plane"
    if str(cp_dir) not in sys.path:
        sys.path.insert(0, str(cp_dir))
    from app.auth import sign_hs256_jwt

    import scripts.envior_local_bridge as bridge

    client = TestClient(bridge.app)
    assert client.get("/health").status_code == 401
    assert client.get("/health", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/health", headers={"Authorization": "Bearer a.b.c"}).status_code == 401
    assert (
        client.get(
            "/health", headers={"Authorization": "Bearer unit-test-bridge-secret"}
        ).status_code
        == 200
    )

    signed = sign_hs256_jwt({"sub": "miles", "role": "platform_admin"}, "unit-test-jwt-secret")
    assert client.get("/health", headers={"Authorization": f"Bearer {signed}"}).status_code == 200


def test_dna_analyzer_detects_electron_ipc_and_playwright_vitest(tmp_path: Path) -> None:
    (tmp_path / "electron").mkdir()
    (tmp_path / "electron" / "main.ts").write_text(
        "import { ipcMain } from 'electron';\n"
        "export interface FilmProject { id: string; }\n"
        "ipcMain.handle('project:list', async () => []);\n"
        "ipcMain.on('app:notify', (_ev, msg) => console.log(msg));\n",
        encoding="utf-8",
    )
    (tmp_path / "playwright.config.ts").write_text("export default {};\n", encoding="utf-8")
    (tmp_path / "vitest.config.ts").write_text("export default {};\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "dashboard.spec.ts").write_text(
        "test('loads', () => {});\n", encoding="utf-8"
    )
    (tmp_path / "tests" / "store.test.ts").write_text(
        "test('saves', () => {});\n", encoding="utf-8"
    )

    dna = analyze_repository(tmp_path, name="filmbrain-sample")
    routes = dna["interfaces"]["routes"]
    ipc_routes = [r for r in routes if r["method"] == "IPC"]
    assert len(ipc_routes) == 2
    assert {r["path"] for r in ipc_routes} == {"project:list", "app:notify"}
    assert {r["handler"] for r in ipc_routes} == {"ipcMain.handle", "ipcMain.on"}
    assert "playwright" in dna["quality"]["test_frameworks"]
    assert "vitest" in dna["quality"]["test_frameworks"]
    assert dna["quality"]["test_file_count"] == 2


def test_ensure_columns_migrates_legacy_engineering_memory_schema() -> None:
    """Verify legacy engineering_memory tables missing P0-03 columns migrate cleanly before seeding."""
    cp_dir = ROOT / "apps" / "control-plane"
    if str(cp_dir) not in sys.path:
        sys.path.insert(0, str(cp_dir))

    from app.memory_routes import ensure_identity_memory_seeded
    from sqlalchemy import inspect as sa_inspect
    from sqlalchemy import text

    from app.db import Base
    from app.main import _ensure_columns

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    # Create all other tables (e.g. audit_events), then drop and recreate legacy engineering_memory
    Base.metadata.create_all(bind=eng)
    with eng.begin() as conn:
        conn.execute(text("DROP TABLE engineering_memory"))
        conn.execute(
            text(
                """
                CREATE TABLE engineering_memory (
                    id VARCHAR(36) PRIMARY KEY,
                    category VARCHAR(32) NOT NULL,
                    title VARCHAR(200) NOT NULL,
                    summary TEXT NOT NULL,
                    evidence_refs_json TEXT NOT NULL DEFAULT '[]',
                    confidence FLOAT NOT NULL DEFAULT 0.5,
                    status VARCHAR(32) NOT NULL DEFAULT 'ACTIVE',
                    reviewed BOOLEAN NOT NULL DEFAULT 0,
                    created_at DATETIME
                )
                """
            )
        )

    _ensure_columns(eng)
    cols = {c["name"] for c in sa_inspect(eng).get_columns("engineering_memory")}
    for expected_col in (
        "memory_type",
        "source",
        "scope",
        "outcome_links_json",
        "expires_at",
        "revalidated_at",
    ):
        assert expected_col in cols

    session_factory = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    with session_factory() as db:
        record, created = ensure_identity_memory_seeded(db)
        assert created is True
        assert record["memory_type"] == IDENTITY_MEMORY_TYPE
        assert record["reviewed"] is True
        assert record["confidence"] == 1.0
