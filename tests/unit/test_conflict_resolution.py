"""Unit tests for conflict and disagreement resolution (PR 10.4)."""

from __future__ import annotations

import pytest

from packages.network_orchestration import (
    CompetingFinding,
    ConflictNotFoundError,
    ConflictResolver,
    EvidenceItem,
    MajorityVoteForbiddenError,
    ResolutionMethod,
    ResolutionStatus,
    ReviewRequestType,
    TaskProvenance,
    TaskResult,
    TaskStatus,
    TaskType,
)


def _sample_findings() -> list[CompetingFinding]:
    ev_a = EvidenceItem(
        source="sys-evidence",
        summary="Cohort study N=1200 shows positive latency reduction",
        confidence=0.82,
    )
    ev_b = EvidenceItem(
        source="sys-sim",
        summary="Monte Carlo simulation shows tail-latency regression under burst load",
        confidence=0.76,
    )
    return [
        CompetingFinding(
            system_id="sys-evidence",
            claim="Caching reduces p95 latency",
            stance="supports",
            evidence=(ev_a,),
            confidence=0.82,
        ),
        CompetingFinding(
            system_id="sys-sim",
            claim="Caching degrades p99 latency under bursts",
            stance="contradicts",
            evidence=(ev_b,),
            confidence=0.76,
        ),
    ]


def test_register_and_preserve_competing_findings() -> None:
    resolver = ConflictResolver()
    findings = _sample_findings()
    record = resolver.register_conflict(
        topic="cache-latency-impact",
        investigation_id="inv-104",
        findings=findings,
    )

    assert record.status == ResolutionStatus.OPEN
    assert record.has_contradiction is True
    assert record.distinct_stances == {"supports", "contradicts"}
    assert len(record.findings) == 2

    extra = CompetingFinding(
        system_id="sys-pattern",
        claim="Mixed results across regions",
        stance="inconclusive",
        evidence=(EvidenceItem(source="sys-pattern", summary="Regional variance", confidence=0.6),),
        confidence=0.6,
    )
    resolver.add_finding(record.conflict_id, extra)
    assert len(resolver.get_conflict(record.conflict_id).findings) == 3
    assert resolver.get_conflict(record.conflict_id).distinct_stances == {
        "supports",
        "contradicts",
        "inconclusive",
    }


def test_detect_and_register_from_task_results_preserves_provenance() -> None:
    resolver = ConflictResolver()
    prov = TaskProvenance(correlation_id="corr-1", investigation_id="inv-200")
    res_1 = TaskResult(
        task_id="task-1",
        task_type=TaskType.EVIDENCE_REVIEW,
        system_id="sys-a",
        contract_version="1.0.0",
        status=TaskStatus.COMPLETED,
        output={
            "claim": "Model A outperforms baseline",
            "stance": "supports",
            "confidence": 0.8,
            "evidence": [{"source": "paper-1", "summary": "Benchmark +4%", "confidence": 0.8}],
        },
        provenance=prov,
    )
    res_2 = TaskResult(
        task_id="task-2",
        task_type=TaskType.SIMULATION,
        system_id="sys-b",
        contract_version="1.0.0",
        status=TaskStatus.COMPLETED,
        output={
            "claim": "Model A underperforms on noisy data",
            "stance": "contradicts",
            "confidence": 0.75,
            "evidence": ["Noise stress test -6%"],
        },
        provenance=prov,
    )

    record = resolver.detect_and_register_from_results("model-a-performance", [res_1, res_2])
    assert record is not None
    assert record.investigation_id == "inv-200"
    assert len(record.findings) == 2
    assert record.findings[0].provenance == prov
    assert record.findings[1].task_id == "task-2"
    assert record.findings[0].evidence[0].source == "paper-1"
    assert record.findings[1].evidence[0].summary == "Noise stress test -6%"

    # Agreeing results should not create a conflict
    res_3 = TaskResult(
        task_id="task-3",
        task_type=TaskType.EVIDENCE_REVIEW,
        system_id="sys-c",
        contract_version="1.0.0",
        status=TaskStatus.COMPLETED,
        output={"claim": "Model A outperforms baseline", "stance": "supports"},
        provenance=prov,
    )
    assert resolver.detect_and_register_from_results("model-a-performance", [res_1, res_3]) is None


def test_request_evidence_and_independent_review_then_resolve() -> None:
    resolver = ConflictResolver()
    record = resolver.register_conflict(
        topic="cache-latency-impact",
        investigation_id="inv-104",
        findings=_sample_findings(),
    )

    ev_req = resolver.request_additional_evidence(
        record.conflict_id,
        reason="Need burst-load telemetry from production",
        requested_questions=["What is p99 under 5x traffic?"],
        target_system_id="sys-telemetry",
    )
    assert ev_req.request_type == ReviewRequestType.ADDITIONAL_EVIDENCE
    assert resolver.get_conflict(record.conflict_id).status == ResolutionStatus.EVIDENCE_REQUESTED

    rev_req = resolver.request_independent_review(
        record.conflict_id,
        reason="Independent domain audit of benchmark methodology",
        reviewer_system_id="sys-auditor",
    )
    assert rev_req.request_type == ReviewRequestType.INDEPENDENT_REVIEW
    assert (
        resolver.get_conflict(record.conflict_id).status
        == ResolutionStatus.INDEPENDENT_REVIEW_REQUESTED
    )

    audit_ev = EvidenceItem(
        source="sys-auditor",
        summary="Controlled A/B test confirmed p95 improves while p99 requires jittered TTL",
        confidence=0.91,
    )
    resolver.submit_follow_up_evidence(record.conflict_id, rev_req.request_id, [audit_ev])
    assert rev_req.fulfilled is True

    resolved = resolver.resolve_conflict(
        record.conflict_id,
        method=ResolutionMethod.INDEPENDENT_REVIEW,
        resolution_summary=(
            "Adopt caching with jittered TTL; both original findings remain valid in their regimes."
        ),
        supporting_evidence_ids=[audit_ev.evidence_id],
    )
    assert resolved.status == ResolutionStatus.RESOLVED_WITH_EVIDENCE
    # Competing findings must remain intact and visible after resolution
    assert len(resolved.findings) == 2

    report = resolver.get_visible_report(record.conflict_id)
    assert report["status"] == "resolved_with_evidence"
    assert len(report["competing_findings"]) == 2
    assert report["supporting_evidence_ids"] == [audit_ev.evidence_id]
    assert len(report["follow_up_requests"]) == 2


@pytest.mark.parametrize(
    "forbidden_method",
    ["majority_vote", "majority", "vote", "plurality", "forced_consensus", "simple_vote"],
)
def test_majority_vote_is_strictly_forbidden(forbidden_method: str) -> None:
    resolver = ConflictResolver()
    record = resolver.register_conflict(
        topic="policy-threshold",
        investigation_id="inv-105",
        findings=_sample_findings(),
    )

    with pytest.raises(MajorityVoteForbiddenError):
        resolver.resolve_conflict(
            record.conflict_id,
            method=forbidden_method,
            resolution_summary="2 out of 3 systems agreed",
        )

    # Conflict remains open and untouched
    assert resolver.get_conflict(record.conflict_id).status == ResolutionStatus.OPEN


def test_deferred_disagreement_and_validation_errors() -> None:
    resolver = ConflictResolver()
    record = resolver.register_conflict(
        topic="unresolved-hypothesis",
        investigation_id="inv-106",
        findings=_sample_findings(),
    )

    # Evidence-backed resolution requires valid supporting_evidence_ids
    with pytest.raises(ValueError, match="supporting_evidence_id"):
        resolver.resolve_conflict(
            record.conflict_id,
            method=ResolutionMethod.EVIDENCE_SYNTHESIS,
            resolution_summary="Missing evidence IDs",
        )

    with pytest.raises(ValueError, match="Unknown supporting_evidence_ids"):
        resolver.resolve_conflict(
            record.conflict_id,
            method=ResolutionMethod.EVIDENCE_SYNTHESIS,
            resolution_summary="Invalid evidence ID",
            supporting_evidence_ids=["ev-nonexistent"],
        )

    # Deferring disagreement preserves visibility without forcing resolution
    deferred = resolver.resolve_conflict(
        record.conflict_id,
        method=ResolutionMethod.DEFERRED_DISAGREEMENT,
        resolution_summary="Insufficient data; keeping both hypotheses open.",
    )
    assert deferred.status == ResolutionStatus.UNRESOLVED_DISAGREEMENT
    assert len(deferred.findings) == 2

    assert len(resolver.list_conflicts(investigation_id="inv-106")) == 1
    assert (
        len(resolver.list_conflicts(status=ResolutionStatus.UNRESOLVED_DISAGREEMENT)) == 1
    )

    with pytest.raises(ConflictNotFoundError):
        resolver.get_conflict("conf-does-not-exist")
