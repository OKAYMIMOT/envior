"""PR 4.5 — Workflow opportunity generator from evidenced friction."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from packages.ghost.analysis import (
    FindingEpistemicStatus,
    OverheadAnalysisReport,
    OverheadCategory,
    OverheadFinding,
)


class MeasurableOutcome(BaseModel):
    """Quantifiable target outcome for a workflow improvement opportunity."""

    metric_name: str = Field(..., min_length=1)
    target_direction: Literal["decrease", "increase"]
    baseline_value: float = Field(..., ge=0.0)
    target_description: str = Field(..., min_length=1)


class WorkflowOpportunity(BaseModel):
    """A testable improvement opportunity linked to evidenced workflow friction."""

    opportunity_id: str = Field(..., min_length=1)
    workflow_step: str = Field(..., min_length=1)
    category: OverheadCategory
    epistemic_status: FindingEpistemicStatus
    title: str = Field(..., min_length=1)
    intervention: str = Field(..., min_length=1)
    evidence: list[str] = Field(..., min_length=1)
    instance_ids: list[str] = Field(default_factory=list)
    event_ids: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(..., min_length=1)
    measurable_outcome: MeasurableOutcome
    testable_hypothesis: str = Field(..., min_length=1)
    priority_score: float = Field(..., ge=0.0)


class WorkflowOpportunityReport(BaseModel):
    """Report of testable workflow improvement opportunities."""

    log_id: str = Field(..., min_length=1)
    total_findings_evaluated: int = Field(default=0, ge=0)
    opportunities: list[WorkflowOpportunity] = Field(default_factory=list)
    skipped_low_occurrence_count: int = Field(default=0, ge=0)


_CATEGORY_TEMPLATES: dict[OverheadCategory, dict[str, str]] = {
    OverheadCategory.WAIT_STATE: {
        "title": "Reduce queue wait time at '{step}'",
        "intervention": (
            "Introduce WIP limits, automated triage, or parallel capacity at '{step}' "
            "to reduce idle waiting between handoffs."
        ),
        "metric_name": "total_waiting_seconds",
        "target_direction": "decrease",
        "target_description": "Reduce total waiting seconds at '{step}' by at least 25%.",
        "assumption_1": "Waiting time at '{step}' is driven by queue/capacity contention rather than external SLA holds.",
        "assumption_2": "Upstream steps can supply work without creating downstream starvation.",
        "hypothesis": (
            "If we add capacity or automated triage at '{step}', then total_waiting_seconds "
            "will decrease from {baseline:.1f}s without increasing failure rates."
        ),
    },
    OverheadCategory.DUPLICATE_WORK: {
        "title": "Deduplicate repeated work at '{step}'",
        "intervention": (
            "Introduce idempotency keys or shared state caching before '{step}' "
            "to prevent duplicate execution."
        ),
        "metric_name": "duplicate_occurrence_count",
        "target_direction": "decrease",
        "target_description": "Reduce duplicate executions of '{step}' by at least 50%.",
        "assumption_1": "Duplicate executions at '{step}' produce redundant rather than distinct value.",
        "assumption_2": "A shared deduplication key is available prior to '{step}'.",
        "hypothesis": (
            "If we enforce idempotency before '{step}', then duplicate_occurrence_count "
            "will decrease from {baseline:.0f} occurrences."
        ),
    },
    OverheadCategory.RE_ENTRY: {
        "title": "Reduce workflow re-entry at '{step}'",
        "intervention": (
            "Clarify exit criteria and upstream handoff contracts before '{step}' "
            "to prevent items from bouncing back."
        ),
        "metric_name": "re_entry_occurrence_count",
        "target_direction": "decrease",
        "target_description": "Reduce re-entry occurrences at '{step}' by at least 30%.",
        "assumption_1": "Re-entry into '{step}' is caused by incomplete upstream handoffs.",
        "assumption_2": "Upstream teams can validate exit criteria before transition.",
        "hypothesis": (
            "If we enforce handoff exit criteria before '{step}', then re_entry_occurrence_count "
            "will decrease from {baseline:.0f} occurrences."
        ),
    },
    OverheadCategory.REWORK: {
        "title": "Eliminate rework loop at '{step}'",
        "intervention": (
            "Add upfront validation gates or clearer acceptance criteria before '{step}' "
            "to catch defects on the first pass."
        ),
        "metric_name": "rework_occurrence_count",
        "target_direction": "decrease",
        "target_description": "Reduce repeated executions of '{step}' by at least 30%.",
        "assumption_1": "Rework at '{step}' is caused by preventable input or specification gaps.",
        "assumption_2": "Adding an upstream check takes less time than a full rework cycle.",
        "hypothesis": (
            "If we enforce an entry checklist before '{step}', then rework_occurrence_count "
            "will decrease from {baseline:.0f} occurrences."
        ),
    },
    OverheadCategory.MANUAL_RECONCILIATION: {
        "title": "Automate manual reconciliation at '{step}'",
        "intervention": (
            "Replace manual reconciliation or override at '{step}' with a deterministic "
            "scripted integration or API sync."
        ),
        "metric_name": "manual_occurrence_count",
        "target_direction": "decrease",
        "target_description": "Eliminate or halve manual interventions at '{step}'.",
        "assumption_1": "The manual rules applied at '{step}' are consistent enough to codify.",
        "assumption_2": "System APIs or connectors exist to automate the data transfer.",
        "hypothesis": (
            "If we automate the manual step at '{step}', then manual_occurrence_count "
            "will decrease from {baseline:.0f} occurrences and reduce cycle variance."
        ),
    },
    OverheadCategory.FAILURE_POINT: {
        "title": "Harden reliability and error handling at '{step}'",
        "intervention": (
            "Add idempotent retries, circuit breakers, or pre-flight dependency checks "
            "at '{step}' to prevent transient failures."
        ),
        "metric_name": "failure_occurrence_count",
        "target_direction": "decrease",
        "target_description": "Reduce failure/retry occurrences at '{step}' by at least 50%.",
        "assumption_1": "Failures at '{step}' stem from identifiable transient or input-validation issues.",
        "assumption_2": "Pre-flight checks can fail fast without side effects.",
        "hypothesis": (
            "If we add pre-flight validation and idempotent handling at '{step}', then "
            "failure_occurrence_count will decrease from {baseline:.0f} occurrences."
        ),
    },
}


def _build_opportunity(finding: OverheadFinding, index: int) -> WorkflowOpportunity:
    template = _CATEGORY_TEMPLATES[finding.category]
    step = finding.state
    baseline = (
        finding.total_waiting_seconds
        if finding.category == OverheadCategory.WAIT_STATE
        else float(finding.occurrence_count)
    )
    priority = round(finding.occurrence_count * 10.0 + finding.total_waiting_seconds / 60.0, 2)

    evidence_items = [finding.evidence]
    if finding.instance_ids:
        evidence_items.append(f"Observed across instances: {', '.join(finding.instance_ids)}")
    if finding.event_ids:
        evidence_items.append(f"Supporting events: {', '.join(finding.event_ids)}")

    return WorkflowOpportunity(
        opportunity_id=f"opp-{index:03d}-{finding.category.value}",
        workflow_step=step,
        category=finding.category,
        epistemic_status=finding.epistemic_status,
        title=template["title"].format(step=step),
        intervention=template["intervention"].format(step=step),
        evidence=evidence_items,
        instance_ids=list(finding.instance_ids),
        event_ids=list(finding.event_ids),
        assumptions=[
            template["assumption_1"].format(step=step),
            template["assumption_2"].format(step=step),
        ],
        measurable_outcome=MeasurableOutcome(
            metric_name=template["metric_name"],
            target_direction=template["target_direction"],  # type: ignore[arg-type]
            baseline_value=baseline,
            target_description=template["target_description"].format(step=step),
        ),
        testable_hypothesis=template["hypothesis"].format(step=step, baseline=baseline),
        priority_score=priority,
    )


def generate_workflow_opportunities(
    report: OverheadAnalysisReport,
    *,
    include_inferred: bool = True,
    min_occurrences: int = 1,
) -> WorkflowOpportunityReport:
    """Generate testable workflow improvement opportunities from evidenced friction."""
    findings: list[OverheadFinding] = list(report.observed_facts)
    if include_inferred:
        findings.extend(report.inferred_friction)

    opportunities: list[WorkflowOpportunity] = []
    skipped = 0

    for idx, finding in enumerate(findings, start=1):
        if finding.occurrence_count < min_occurrences:
            skipped += 1
            continue
        opportunities.append(_build_opportunity(finding, idx))

    opportunities.sort(key=lambda opp: (-opp.priority_score, opp.workflow_step))

    return WorkflowOpportunityReport(
        log_id=report.log_id,
        total_findings_evaluated=len(findings),
        opportunities=opportunities,
        skipped_low_occurrence_count=skipped,
    )
