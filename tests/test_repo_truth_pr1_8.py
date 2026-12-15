"""PR 1.8 — Repository Truth Over Assumptions unit and control-plane API tests."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

from workers.intelligence.repo_truth import (
    ClaimActionType,
    FeatureVerificationStatus,
    RepoTruthEngine,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
CONTROL_PLANE_DIR = REPO_ROOT / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))


def test_inspect_repository_returns_authoritative_git_and_file_counts() -> None:
    engine = RepoTruthEngine(repo_path=REPO_ROOT)
    snapshot = engine.inspect_repository()

    assert snapshot.branch != "unknown"
    assert snapshot.head_sha != "unknown"
    assert snapshot.python_file_count > 0
    assert snapshot.test_file_count > 0
    assert snapshot.dashboard_component_count > 0
    assert len(snapshot.recent_commits) >= 1


def test_audit_feature_classifications(tmp_path: Path) -> None:
    (tmp_path / "feature_a.py").write_text("def run(): return True\n", encoding="utf-8")
    (tmp_path / "test_feature_a.py").write_text("def test_run(): assert True\n", encoding="utf-8")
    (tmp_path / "feature_sim.py").write_text("MODE = 'SIMULATED_ONLY'\n", encoding="utf-8")

    engine = RepoTruthEngine(repo_path=tmp_path)

    # 1. Implemented
    res_impl = engine.audit_feature(
        feature_id="feat-a",
        name="Feature A",
        expected_files=["feature_a.py"],
        expected_tests=["test_feature_a.py"],
    )
    assert res_impl.status == FeatureVerificationStatus.IMPLEMENTED

    # 2. Partial (missing test file)
    res_partial = engine.audit_feature(
        feature_id="feat-partial",
        name="Feature Partial",
        expected_files=["feature_a.py"],
        expected_tests=["test_missing.py"],
    )
    assert res_partial.status == FeatureVerificationStatus.PARTIAL
    assert "test_missing.py" in res_partial.missing_tests

    # 3. Simulated
    res_sim = engine.audit_feature(
        feature_id="feat-sim",
        name="Feature Sim",
        expected_files=["feature_sim.py"],
    )
    assert res_sim.status == FeatureVerificationStatus.SIMULATED
    assert len(res_sim.simulated_hits) == 1

    # 4. Not implemented
    res_none = engine.audit_feature(
        feature_id="feat-none",
        name="Feature None",
        expected_files=["does_not_exist.py"],
    )
    assert res_none.status == FeatureVerificationStatus.NOT_IMPLEMENTED

    # 5. Broken when execution evidence failed
    ev_fail = engine.record_evidence(
        kind=ClaimActionType.EXECUTED.value,
        target="feat-a",
        summary="pytest failed",
        exit_code=1,
    )
    res_broken = engine.audit_feature(
        feature_id="feat-broken",
        name="Feature Broken",
        expected_files=["feature_a.py"],
        expected_tests=["test_feature_a.py"],
        evidence_ids=[ev_fail.evidence_id],
    )
    assert res_broken.status == FeatureVerificationStatus.BROKEN

    # 6. Production verified only when verified evidence exists
    ev_verified = engine.record_evidence(
        kind=ClaimActionType.VERIFIED.value,
        target="feat-a",
        summary="Verified in staging & production",
        exit_code=0,
    )
    res_prod = engine.audit_feature(
        feature_id="feat-prod",
        name="Feature Prod",
        expected_files=["feature_a.py"],
        expected_tests=["test_feature_a.py"],
        evidence_ids=[ev_verified.evidence_id],
    )
    assert res_prod.status == FeatureVerificationStatus.PRODUCTION_VERIFIED


def test_verify_agent_claim_rejects_unsubstantiated_claims_and_accepts_evidenced() -> None:
    engine = RepoTruthEngine(repo_path=REPO_ROOT)

    rejected = engine.verify_agent_claim(
        claim_type="verified",
        target="PR 1.8",
    )
    assert rejected.allowed is False
    assert "Rejected unverified claim" in rejected.reason

    ev = engine.record_evidence(
        kind="executed",
        target="pytest tests/test_repo_truth_pr1_8.py",
        summary="All tests passed",
        exit_code=0,
    )
    accepted = engine.verify_agent_claim(
        claim_type="executed",
        target="pytest tests/test_repo_truth_pr1_8.py",
        evidence_ids=[ev.evidence_id],
    )
    assert accepted.allowed is True
    assert ev.evidence_id in accepted.matched_evidence_ids


def test_control_plane_repo_truth_routes_live() -> None:
    from app.main import app  # noqa: PLC0415

    client = TestClient(app)

    snap_res = client.get("/api/v1/repo-truth/snapshot")
    assert snap_res.status_code == 200
    snap = snap_res.json()
    assert snap["python_file_count"] > 0

    audit_res = client.post(
        "/api/v1/repo-truth/audit-feature",
        json={
            "feature_id": "pr-1-8-repo-truth",
            "name": "PR 1.8 Repository Truth",
            "expected_files": [
                "workers/intelligence/repo_truth.py",
                "apps/control-plane/app/repo_truth_routes.py",
                "apps/dashboard/src/components/RepoTruthView.tsx",
            ],
            "expected_tests": ["tests/test_repo_truth_pr1_8.py"],
        },
    )
    assert audit_res.status_code == 200
    assert audit_res.json()["status"] == "implemented"

    ev_res = client.post(
        "/api/v1/repo-truth/evidence",
        json={
            "kind": "inspected",
            "target": "workers/intelligence/repo_truth.py",
            "summary": "Inspected live module",
        },
    )
    assert ev_res.status_code == 200
    ev_id = ev_res.json()["evidence_id"]

    claim_ok = client.post(
        "/api/v1/repo-truth/verify-claim",
        json={
            "claim_type": "inspected",
            "target": "workers/intelligence/repo_truth.py",
            "evidence_ids": [ev_id],
        },
    )
    assert claim_ok.status_code == 200
    assert claim_ok.json()["allowed"] is True

    claim_bad = client.post(
        "/api/v1/repo-truth/verify-claim",
        json={
            "claim_type": "deployed",
            "target": "production-cluster",
        },
    )
    assert claim_bad.status_code == 200
    assert claim_bad.json()["allowed"] is False

    report_res = client.get("/api/v1/repo-truth/report")
    assert report_res.status_code == 200
    report = report_res.json()
    assert report["summary"]["total_audits"] >= 1
    assert report["summary"]["total_evidence"] >= 1
