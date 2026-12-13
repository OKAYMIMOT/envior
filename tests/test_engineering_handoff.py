"""Unit tests for Engineering Handoff service (PR 19.12)."""

import pytest

from packages.foundry_ui.engineering_handoff import (
    ArtifactKind,
    EngineeringHandoffService,
    EnviorArtifact,
    HandoffReviewStatus,
)


def test_submit_and_approve_engineering_request() -> None:
    svc = EngineeringHandoffService()
    req = svc.submit_request(
        request_id="er-001",
        title="Add rate limiter to ingestion API",
        problem_statement="Prevent burst traffic from exhausting worker pool.",
        evidence_refs=["ev-101"],
    )
    assert req.status == HandoffReviewStatus.PENDING
    assert "not imply production readiness" in req.uncertainty_caveat

    approved = svc.approve_request(
        request_id="er-001",
        reviewer="alice",
        rationale="Scope and evidence verified.",
    )
    assert approved.status == HandoffReviewStatus.APPROVED
    assert approved.reviewer == "alice"
    assert approved.rationale == "Scope and evidence verified."


def test_review_validation_errors() -> None:
    svc = EngineeringHandoffService()
    svc.submit_request("er-002", "Title", "Problem")

    with pytest.raises(ValueError, match="already exists"):
        svc.submit_request("er-002", "Dup", "Problem")

    with pytest.raises(ValueError, match="Reviewer"):
        svc.approve_request("er-002", reviewer="   ")

    with pytest.raises(KeyError, match="not found"):
        svc.get_request("er-missing")


def test_inspect_envior_progress_and_artifacts() -> None:
    svc = EngineeringHandoffService()
    svc.submit_request("er-003", "Build connector", "Need data connector.")

    artifacts = [
        EnviorArtifact(
            artifact_id="art-1",
            kind=ArtifactKind.TEST_REPORT,
            title="Unit test report",
            uri="artifacts/test_report.xml",
            verified=True,
            evidence_summary="42/42 tests passed",
        ),
        EnviorArtifact(
            artifact_id="art-2",
            kind=ArtifactKind.SECURITY_SCAN,
            title="Bandit scan",
            uri="artifacts/bandit.json",
            verified=False,
        ),
    ]
    snapshot = svc.update_progress(
        request_id="er-003",
        stage="validate",
        completion_pct=120.0,
        artifacts=artifacts,
        blockers=["Awaiting security scan verification"],
    )
    assert snapshot.completion_pct == 100.0
    assert svc.inspect_progress("er-003") is snapshot
    assert len(svc.list_artifacts("er-003")) == 2
    assert [a.artifact_id for a in svc.list_artifacts("er-003", verified_only=True)] == [
        "art-1"
    ]


def test_summary_and_filtering() -> None:
    svc = EngineeringHandoffService()
    svc.submit_request("er-1", "Req 1", "P1")
    svc.submit_request("er-2", "Req 2", "P2")
    svc.approve_request("er-1", reviewer="bob")
    svc.update_progress(
        "er-1",
        stage="execute",
        completion_pct=50.0,
        artifacts=[
            EnviorArtifact("a1", ArtifactKind.DIFF, "Patch", "patch.diff", verified=True)
        ],
    )

    assert len(svc.list_requests(status=HandoffReviewStatus.APPROVED)) == 1
    assert len(svc.list_requests(status=HandoffReviewStatus.PENDING)) == 1

    summary = svc.summary()
    assert summary["total_requests"] == 2
    assert summary["total_artifacts"] == 1
    assert summary["verified_artifacts"] == 1
    assert "uncertainty_caveat" in summary
