"""Unit tests for cross-source research planning and execution (PR 3.4)."""

from __future__ import annotations

from packages.evidence.claims import CitationSpan, ClaimType, ExtractedClaim
from packages.evidence.cross_source import (
    CrossSourceResearcher,
    ResearchTask,
    ResearchTaskStatus,
)
from packages.evidence.gaps import GapReason, ResearchGap


def _make_claim(
    claim_id: str,
    text: str,
    *,
    confidence: float = 0.5,
    with_citation: bool = False,
) -> ExtractedClaim:
    citation = (
        CitationSpan(
            source_id="src_1",
            start_char=0,
            end_char=10,
            line_start=1,
            line_end=1,
            matched_text=text[:10],
            context_snippet=text,
        )
        if with_citation
        else None
    )
    return ExtractedClaim(
        claim_id=claim_id,
        text=text,
        claim_type=ClaimType.EMPIRICAL,
        source_id="src_1",
        citation=citation,
        confidence=confidence,
    )


def test_plan_follow_ups_targets_unresolved_claims_and_gaps() -> None:
    researcher = CrossSourceResearcher(max_tasks=5, confidence_threshold=0.7)
    claims = [
        _make_claim("c1", "Unverified causal link", confidence=0.5, with_citation=False),
        _make_claim("c2", "Well-cited claim", confidence=0.95, with_citation=True),
        _make_claim("c3", "Low confidence cited claim", confidence=0.6, with_citation=True),
    ]
    gaps = [
        ResearchGap(
            gap_id="g1",
            topic="Sleep",
            unanswered_question="Does REM sleep affect recall?",
            needed_evidence="Randomized trial",
            reason=GapReason.INSUFFICIENT_EVIDENCE,
            linked_hypothesis_id="hyp_1",
        )
    ]

    tasks = researcher.plan_follow_ups(claims, gaps=gaps, target_sources=["arxiv", "pubmed"])

    assert len(tasks) == 3
    assert tasks[0].linked_claim_ids == ["c1"]
    assert tasks[1].linked_claim_ids == ["c3"]
    assert tasks[2].linked_gap_ids == ["g1"]
    assert all(t.status == ResearchTaskStatus.PLANNED for t in tasks)


def test_execute_plan_is_bounded_logged_and_linked() -> None:
    researcher = CrossSourceResearcher(max_tasks=1, max_results_per_task=2)
    tasks = [
        ResearchTask(
            task_id="t1",
            query="rem sleep recall",
            target_sources=["arxiv"],
            linked_claim_ids=["c1"],
            max_results=5,
        ),
        ResearchTask(
            task_id="t2",
            query="extra query",
            target_sources=["arxiv"],
            linked_claim_ids=["c2"],
        ),
    ]

    def fake_search(source: str, query: str, limit: int) -> list[dict]:
        return [
            {"title": f"Paper {i}", "url": f"https://example.com/{i}", "snippet": "text"}
            for i in range(10)
        ]

    result = researcher.execute_plan(tasks, fake_search)

    assert result.budget_exhausted is True
    assert result.total_queries_executed == 1
    assert len(result.findings) == 2
    assert all(f.linked_claim_ids == ["c1"] for f in result.findings)
    assert result.tasks[0].status == ResearchTaskStatus.COMPLETED
    assert result.tasks[1].status == ResearchTaskStatus.SKIPPED_BUDGET
    events = [entry.event for entry in result.logs]
    assert "planned" in events
    assert "executed" in events
    assert "skipped_budget" in events


def test_execute_plan_rejects_unlinked_task_and_handles_search_error() -> None:
    researcher = CrossSourceResearcher(max_tasks=5)
    tasks = [
        ResearchTask(task_id="t_unlinked", query="orphan query"),
        ResearchTask(
            task_id="t_fail",
            query="failing query",
            target_sources=["arxiv"],
            linked_claim_ids=["c1"],
        ),
    ]

    def failing_search(source: str, query: str, limit: int) -> list[dict]:
        raise RuntimeError("network timeout")

    result = researcher.execute_plan(tasks, failing_search)

    assert result.tasks[0].status == ResearchTaskStatus.FAILED
    assert result.tasks[1].status == ResearchTaskStatus.FAILED
    assert any(
        log.task_id == "t_fail" and log.event == "failed" and "network timeout" in log.detail
        for log in result.logs
    )
