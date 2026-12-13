"""Cross-source research planning and execution for EVIDENCE (PR 3.4)."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from packages.evidence.claims import ExtractedClaim
from packages.evidence.gaps import ResearchGap


class ResearchTaskStatus(str, Enum):
    """Lifecycle status of a bounded cross-source research task."""

    PLANNED = "planned"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED_BUDGET = "skipped_budget"


class ResearchTask(BaseModel):
    """A bounded follow-up search task linked to unresolved claims and gaps."""

    task_id: str
    query: str
    target_sources: list[str] = Field(default_factory=lambda: ["arxiv", "pubmed"])
    linked_claim_ids: list[str] = Field(default_factory=list)
    linked_gap_ids: list[str] = Field(default_factory=list)
    max_results: int = Field(default=5, ge=1, le=50)
    status: ResearchTaskStatus = ResearchTaskStatus.PLANNED
    created_at: str = Field(
        default_factory=lambda: datetime.now(UTC).isoformat()
    )


class ResearchLogEntry(BaseModel):
    """Structured audit log entry for cross-source research execution."""

    timestamp: str = Field(
        default_factory=lambda: datetime.now(UTC).isoformat()
    )
    task_id: str
    event: str
    source: str | None = None
    results_count: int = Field(default=0, ge=0)
    detail: str = ""


class CrossSourceFinding(BaseModel):
    """A search result returned by a cross-source research task."""

    finding_id: str
    task_id: str
    source: str
    title: str
    snippet: str = ""
    url: str | None = None
    linked_claim_ids: list[str] = Field(default_factory=list)
    linked_gap_ids: list[str] = Field(default_factory=list)


class ResearchPlanResult(BaseModel):
    """Aggregated outcome of planning and executing cross-source research."""

    tasks: list[ResearchTask] = Field(default_factory=list)
    findings: list[CrossSourceFinding] = Field(default_factory=list)
    logs: list[ResearchLogEntry] = Field(default_factory=list)
    total_queries_executed: int = Field(default=0, ge=0)
    budget_exhausted: bool = False


def _stable_id(prefix: str, *parts: str) -> str:
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:12]
    return f"{prefix}_{digest}"


class CrossSourceResearcher:
    """Plans and executes bounded, logged follow-up searches for claims and gaps."""

    def __init__(
        self,
        *,
        max_tasks: int = 10,
        max_results_per_task: int = 5,
        confidence_threshold: float = 0.7,
    ) -> None:
        if max_tasks < 1:
            raise ValueError("max_tasks must be >= 1")
        if max_results_per_task < 1:
            raise ValueError("max_results_per_task must be >= 1")
        self.max_tasks = max_tasks
        self.max_results_per_task = max_results_per_task
        self.confidence_threshold = confidence_threshold

    def plan_follow_ups(
        self,
        claims: Sequence[ExtractedClaim],
        gaps: Sequence[ResearchGap] = (),
        target_sources: Sequence[str] = ("arxiv", "pubmed"),
    ) -> list[ResearchTask]:
        """Plan bounded follow-up tasks for unresolved claims and research gaps."""
        sources = list(target_sources) or ["arxiv"]
        tasks: list[ResearchTask] = []

        for claim in claims:
            if len(tasks) >= self.max_tasks:
                break
            is_unresolved = (
                claim.citation is None or claim.confidence < self.confidence_threshold
            )
            if not is_unresolved:
                continue
            query = claim.text.strip()
            if not query:
                continue
            tasks.append(
                ResearchTask(
                    task_id=_stable_id("rtask", claim.claim_id, query),
                    query=query,
                    target_sources=sources,
                    linked_claim_ids=[claim.claim_id],
                    max_results=self.max_results_per_task,
                )
            )

        for gap in gaps:
            if len(tasks) >= self.max_tasks:
                break
            query = f"{gap.topic}: {gap.unanswered_question}".strip()
            tasks.append(
                ResearchTask(
                    task_id=_stable_id("rtask", gap.gap_id, query),
                    query=query,
                    target_sources=sources,
                    linked_gap_ids=[gap.gap_id],
                    max_results=self.max_results_per_task,
                )
            )

        return tasks

    def execute_plan(
        self,
        tasks: Sequence[ResearchTask],
        search_fn: Callable[[str, str, int], list[dict[str, Any]]],
    ) -> ResearchPlanResult:
        """Execute planned research tasks within bounds and log every step."""
        executed_tasks: list[ResearchTask] = []
        findings: list[CrossSourceFinding] = []
        logs: list[ResearchLogEntry] = []
        total_queries = 0
        budget_exhausted = False

        for idx, task in enumerate(tasks):
            if idx >= self.max_tasks:
                budget_exhausted = True
                skipped = task.model_copy(
                    update={"status": ResearchTaskStatus.SKIPPED_BUDGET}
                )
                executed_tasks.append(skipped)
                logs.append(
                    ResearchLogEntry(
                        task_id=task.task_id,
                        event="skipped_budget",
                        detail=f"Exceeded max_tasks={self.max_tasks}",
                    )
                )
                continue

            if not task.linked_claim_ids and not task.linked_gap_ids:
                failed = task.model_copy(update={"status": ResearchTaskStatus.FAILED})
                executed_tasks.append(failed)
                logs.append(
                    ResearchLogEntry(
                        task_id=task.task_id,
                        event="failed",
                        detail="ResearchTask must link to at least one claim or gap",
                    )
                )
                continue

            logs.append(
                ResearchLogEntry(
                    task_id=task.task_id,
                    event="planned",
                    detail=f"Query={task.query!r}",
                )
            )

            task_failed = False
            bounded_limit = min(task.max_results, self.max_results_per_task)

            for source in task.target_sources:
                try:
                    raw_results = search_fn(source, task.query, bounded_limit)
                    total_queries += 1
                    capped = raw_results[:bounded_limit]
                    logs.append(
                        ResearchLogEntry(
                            task_id=task.task_id,
                            event="executed",
                            source=source,
                            results_count=len(capped),
                        )
                    )
                    for item in capped:
                        title = str(item.get("title", "")).strip() or "Untitled"
                        url = item.get("url")
                        snippet = str(item.get("snippet", ""))
                        findings.append(
                            CrossSourceFinding(
                                finding_id=_stable_id(
                                    "find", task.task_id, source, title, str(url or "")
                                ),
                                task_id=task.task_id,
                                source=source,
                                title=title,
                                snippet=snippet,
                                url=url,
                                linked_claim_ids=list(task.linked_claim_ids),
                                linked_gap_ids=list(task.linked_gap_ids),
                            )
                        )
                except Exception as exc:
                    task_failed = True
                    logs.append(
                        ResearchLogEntry(
                            task_id=task.task_id,
                            event="failed",
                            source=source,
                            detail=str(exc),
                        )
                    )

            final_status = (
                ResearchTaskStatus.FAILED
                if task_failed and not any(
                    f.task_id == task.task_id for f in findings
                )
                else ResearchTaskStatus.COMPLETED
            )
            executed_tasks.append(task.model_copy(update={"status": final_status}))

        return ResearchPlanResult(
            tasks=executed_tasks,
            findings=findings,
            logs=logs,
            total_queries_executed=total_queries,
            budget_exhausted=budget_exhausted,
        )
