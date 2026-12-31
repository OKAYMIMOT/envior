"""UI-15 — Repository Explorer unit, API, provenance, comparison, and DESIGN.md tests."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from app.capability_routes import CapabilityRecord
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db import Base, get_db
from app.main import app as control_plane_app
from packages.common_models.repository_explorer import (
    LicenseComplianceStatus,
    RepositoryAnalysisState,
)
from packages.foundry_ui.repository_explorer import (
    L3_VERIFIED_CAPABILITIES,
    classify_license_compliance,
    detect_frameworks,
    is_pinned_commit_sha,
    parse_source_host,
    resolve_analysis_state,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture()
def isolated_client(tmp_path: Path) -> Iterator[tuple[TestClient, sessionmaker[Session]]]:
    """Provide a FastAPI TestClient backed by an isolated SQLite database."""
    db_path = tmp_path / "ui15_repo_explorer.db"
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False},
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    def _override_get_db() -> Iterator[Session]:
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    control_plane_app.dependency_overrides[get_db] = _override_get_db
    try:
        client = TestClient(control_plane_app, headers={"X-User-Role": "platform_admin"})
        yield client, TestingSessionLocal
    finally:
        control_plane_app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def _create_sample_local_repo(root: Path, *, with_tests: bool = True, extra_dep: str = "") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "LICENSE").write_text(
        "MIT License\nPermission is hereby granted, free of charge.", encoding="utf-8"
    )
    deps = ["fastapi>=0.115.0", "pydantic>=2.0.0", "instructor>=1.0.0"]
    if extra_dep:
        deps.append(extra_dep)
    deps_toml = ", ".join(f'"{d}"' for d in deps)
    (root / "pyproject.toml").write_text(
        f'[project]\nname = "sample"\nversion = "0.1.0"\ndependencies = [{deps_toml}]\n',
        encoding="utf-8",
    )
    (root / "Dockerfile").write_text("FROM python:3.12-slim\n", encoding="utf-8")
    (root / "main.py").write_text(
        "from fastapi import FastAPI\n"
        "from pydantic import BaseModel\n"
        "app = FastAPI()\n"
        "class Item(BaseModel):\n"
        "    name: str\n"
        "@app.get('/items')\n"
        "def list_items():\n"
        "    return []\n",
        encoding="utf-8",
    )
    if with_tests:
        tests_dir = root / "tests"
        tests_dir.mkdir(exist_ok=True)
        (tests_dir / "test_main.py").write_text("def test_ok(): assert True\n", encoding="utf-8")
    return root


def test_l3_capabilities_reused_complete() -> None:
    expected = {
        "instructor-container-blueprint",
        "instructor-data-models",
        "instructor-api-subsystem",
        "resend-python-container-blueprint",
        "openai-swarm-data-models",
        "qdrant-client-data-models",
        "unleash-client-python-container-blueprint",
        "stripe-python-api-subsystem",
    }
    assert expected.issubset(set(L3_VERIFIED_CAPABILITIES.keys()))
    for cap_id in expected:
        assert L3_VERIFIED_CAPABILITIES[cap_id]["maturity"] == "L3"


def test_domain_helpers_host_sha_license_frameworks_and_state() -> None:
    assert parse_source_host("https://github.com/org/repo.git", "") == "github.com"
    assert parse_source_host("", "/workspace/local-repo") == "local"
    assert parse_source_host("", "") == "unknown"

    assert is_pinned_commit_sha("a1b2c3d4e5f67890") is True
    assert is_pinned_commit_sha("HEAD") is False
    assert is_pinned_commit_sha("main") is False

    assert classify_license_compliance("MIT") == LicenseComplianceStatus.PERMISSIVE
    assert classify_license_compliance("AGPL-3.0") == LicenseComplianceStatus.COPYLEFT_REVIEW
    assert classify_license_compliance("unknown") == LicenseComplianceStatus.UNKNOWN_REVIEW

    fws = detect_frameworks(["fastapi>=0.115", "qdrant-client==1.10"], ["Dockerfile"])
    assert fws == ["Docker", "FastAPI", "Qdrant"]

    state_disc, label_disc = resolve_analysis_state("REGISTERED", has_snapshots=False)
    assert state_disc == RepositoryAnalysisState.DISCOVERED
    assert "Not Analyzed" in label_disc

    state_an, label_an = resolve_analysis_state("ANALYZED", has_snapshots=True)
    assert state_an == RepositoryAnalysisState.ANALYZED
    assert label_an == "Analyzed"


def test_list_distinguishes_analyzed_from_discovered_and_supports_filters(
    isolated_client: tuple[TestClient, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    client, _ = isolated_client
    local_dir = _create_sample_local_repo(tmp_path / "repo_alpha")

    # 1. Register and analyze repo_alpha
    r1 = client.post(
        "/api/v1/repositories",
        json={
            "name": "alpha-service",
            "local_path": str(local_dir),
            "source_url": "https://github.com/acme/alpha-service",
            "commit_sha": "deadbeef12345678",
        },
    )
    assert r1.status_code == 201
    repo1_id = r1.json()["id"]

    an = client.post(f"/api/v1/repositories/{repo1_id}/analyze")
    assert an.status_code == 200

    # 2. Register repo_beta WITHOUT analyzing it (merely discovered)
    r2 = client.post(
        "/api/v1/repositories",
        json={
            "name": "beta-discovered",
            "source_url": "https://gitlab.com/acme/beta-discovered",
            "commit_sha": "HEAD",
        },
    )
    assert r2.status_code == 201

    # Full list distinguishes analyzed vs discovered
    res = client.get("/api/v1/ux/repository-explorer/repositories")
    assert res.status_code == 200
    body = res.json()
    assert body["total_count"] == 2
    assert body["analyzed_count"] == 1
    assert body["discovered_count"] == 1
    assert "github.com" in body["available_hosts"]
    assert "gitlab.com" in body["available_hosts"]
    assert "Python" in body["available_languages"]

    by_name = {c["name"]: c for c in body["repositories"]}
    assert by_name["alpha-service"]["analysis_state"] == "analyzed"
    assert by_name["alpha-service"]["is_pinned_commit"] is True
    assert by_name["alpha-service"]["license"] == "MIT"
    assert by_name["alpha-service"]["compliance_status"] == "permissive"
    assert "FastAPI" in by_name["alpha-service"]["frameworks"]

    assert by_name["beta-discovered"]["analysis_state"] == "discovered"
    assert by_name["beta-discovered"]["analysis_badge_label"] == "Discovered (Not Analyzed)"
    assert by_name["beta-discovered"]["is_pinned_commit"] is False

    # Filter by analysis_state=discovered
    f_disc = client.get("/api/v1/ux/repository-explorer/repositories?analysis_state=discovered")
    assert f_disc.status_code == 200
    assert f_disc.json()["total_count"] == 1
    assert f_disc.json()["repositories"][0]["name"] == "beta-discovered"

    # Search by framework / dependency / host
    f_q = client.get("/api/v1/ux/repository-explorer/repositories?q=instructor&language=Python")
    assert f_q.status_code == 200
    assert f_q.json()["total_count"] == 1
    assert f_q.json()["repositories"][0]["name"] == "alpha-service"


def test_detail_capabilities_findings_reingest_and_snapshot_compare(
    isolated_client: tuple[TestClient, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    client, SessionLocal = isolated_client
    local_dir = _create_sample_local_repo(tmp_path / "repo_gamma", with_tests=False)

    reg = client.post(
        "/api/v1/repositories",
        json={
            "name": "gamma-api",
            "local_path": str(local_dir),
            "commit_sha": "HEAD",
        },
    )
    assert reg.status_code == 201
    repo_id = reg.json()["id"]

    # Initial analyze
    assert client.post(f"/api/v1/repositories/{repo_id}/analyze").status_code == 200

    # Add a quarantined capability linked to gamma-api to verify security findings
    with SessionLocal() as db:
        db.add(
            CapabilityRecord(
                name="gamma-auth-module",
                level="subsystem",
                summary="Auth module",
                source_repo="gamma-api",
                source_commit="HEAD",
                license="MIT",
                maturity="L2",
                tests_passed=False,
                critical_findings=1,
                quarantined=True,
                quarantine_reason="Hardcoded secret detected",
            )
        )
        db.commit()

    detail_res = client.get(f"/api/v1/ux/repository-explorer/repositories/{repo_id}")
    assert detail_res.status_code == 200
    detail = detail_res.json()
    assert detail["card"]["extracted_capability_count"] == 1
    assert detail["card"]["critical_finding_count"] >= 2
    assert detail["card"]["warning_finding_count"] >= 2  # unpinned HEAD + no tests
    assert detail["actions"]["can_reingest"] is True
    assert detail["actions"]["can_compare_snapshots"] is False
    snap1_id = detail["snapshots"][0]["snapshot_id"]

    # Mutate repo (add stripe dep + test file) and trigger real re-ingest
    _create_sample_local_repo(local_dir, with_tests=True, extra_dep="stripe>=10.0.0")
    reingest = client.post(
        f"/api/v1/ux/repository-explorer/repositories/{repo_id}/re-ingest",
        json={"force": True},
    )
    assert reingest.status_code == 200
    snap2_id = reingest.json()["snapshot_id"]
    assert snap2_id != snap1_id
    assert reingest.json()["cached"] is False

    # Detail now has 2 snapshots and supports snapshot comparison
    detail2 = client.get(f"/api/v1/ux/repository-explorer/repositories/{repo_id}").json()
    assert len(detail2["snapshots"]) == 2
    assert detail2["actions"]["can_compare_snapshots"] is True

    # Compare snapshot 1 -> snapshot 2
    cmp_res = client.get(
        f"/api/v1/ux/repository-explorer/compare?left_snapshot_id={snap1_id}&right_snapshot_id={snap2_id}"
    )
    assert cmp_res.status_code == 200
    cmp_body = cmp_res.json()
    assert cmp_body["mode"] == "snapshots"
    assert "Stripe" in cmp_body["only_right_frameworks"]
    assert cmp_body["test_file_count_delta"] == 1


def test_compare_two_repositories_and_error_cases(
    isolated_client: tuple[TestClient, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    client, _ = isolated_client
    dir_a = _create_sample_local_repo(tmp_path / "cmp_a", extra_dep="resend>=2.0.0")
    dir_b = _create_sample_local_repo(tmp_path / "cmp_b", extra_dep="qdrant-client>=1.9.0")

    id_a = client.post(
        "/api/v1/repositories",
        json={"name": "repo-a", "local_path": str(dir_a), "commit_sha": "1111111"},
    ).json()["id"]
    id_b = client.post(
        "/api/v1/repositories",
        json={"name": "repo-b", "local_path": str(dir_b), "commit_sha": "2222222"},
    ).json()["id"]
    client.post(f"/api/v1/repositories/{id_a}/analyze")
    client.post(f"/api/v1/repositories/{id_b}/analyze")

    cmp_res = client.get(
        f"/api/v1/ux/repository-explorer/compare?left_repo_id={id_a}&right_repo_id={id_b}"
    )
    assert cmp_res.status_code == 200
    body = cmp_res.json()
    assert body["mode"] == "repositories"
    assert "Resend" in body["only_left_frameworks"]
    assert "Qdrant" in body["only_right_frameworks"]
    assert "FastAPI" in body["shared_frameworks"]

    # Missing params -> 422
    assert client.get("/api/v1/ux/repository-explorer/compare").status_code == 422
    # Missing repo -> 404
    assert (
        client.get("/api/v1/ux/repository-explorer/repositories/does-not-exist").status_code == 404
    )


def test_ui_html_renders_and_escapes_untrusted_repository_content(
    isolated_client: tuple[TestClient, sessionmaker[Session]],
) -> None:
    client, _ = isolated_client
    xss_name = '<script>alert("xss")</script>'
    reg = client.post(
        "/api/v1/repositories",
        json={
            "name": xss_name,
            "source_url": "https://github.com/untrusted/repo",
            "commit_sha": "HEAD",
        },
    )
    assert reg.status_code == 201
    repo_id = reg.json()["id"]

    ui_res = client.get(f"/api/v1/ux/repository-explorer/ui?repo_id={repo_id}")
    assert ui_res.status_code == 200
    html = ui_res.text
    assert "Repository Explorer" in html
    assert "Discovered (Not Analyzed)" in html
    assert xss_name not in html
    assert "&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;" in html

    # L3 capabilities endpoint
    l3_res = client.get("/api/v1/ux/repository-explorer/capabilities/l3")
    assert l3_res.status_code == 200
    assert "instructor-api-subsystem" in l3_res.json()


def test_design_md_documents_ui15_repository_explorer() -> None:
    design_md = (REPO_ROOT / "DESIGN.md").read_text(encoding="utf-8")
    assert "Repository Explorer (`UI-15`)" in design_md
    assert "/api/v1/ux/repository-explorer/ui" in design_md
    assert "--bg-canvas" in design_md
    assert "Discovered (Not Analyzed)" in design_md
