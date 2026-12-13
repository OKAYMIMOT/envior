"""Specialist collaboration benchmark (PR 22.4).

Tests workflow, pattern, consequence, and Failure Lab handoffs using the
reproducible benchmark framework (`packages.benchmarks`).
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from packages.benchmarks import (
    BenchmarkFixture,
    BenchmarkHarness,
    BenchmarkRun,
    BenchmarkSuite,
    ScoringDirection,
    ScoringRule,
)


class SpecialistDomain(StrEnum):
    """Specialist domains participating in collaboration handoffs."""

    WORKFLOW = "workflow"
    PATTERN = "pattern"
    CONSEQUENCE = "consequence"
    FAILURE_LAB = "failure_lab"


class HandoffEnvelope(BaseModel):
    """Structured handoff payload passed between specialists."""

    handoff_id: str = Field(min_length=2)
    source_specialist: str = Field(min_length=2)
    target_specialist: SpecialistDomain
    required_artifacts: list[str] = Field(default_factory=list)
    provided_artifacts: list[str] = Field(default_factory=list)
    context_keys: list[str] = Field(default_factory=list)
    expected_context_keys: list[str] = Field(default_factory=list)
    acknowledged: bool = True
    escalation_triggered: bool = False


def evaluate_handoff(envelope: HandoffEnvelope) -> dict[str, float]:
    """Compute deterministic handoff quality metrics for a single specialist handoff."""
    req_set = set(envelope.required_artifacts)
    prov_set = set(envelope.provided_artifacts)
    artifact_completeness = (
        len(req_set & prov_set) / len(req_set) if req_set else 1.0
    )

    exp_ctx = set(envelope.expected_context_keys)
    got_ctx = set(envelope.context_keys)
    context_preservation = (
        len(exp_ctx & got_ctx) / len(exp_ctx) if exp_ctx else 1.0
    )

    handoff_ack = 1.0 if envelope.acknowledged else 0.0
    return {
        "artifact_completeness": round(artifact_completeness, 4),
        "context_preservation": round(context_preservation, 4),
        "handoff_acknowledged": handoff_ack,
    }


def _collaboration_evaluator(
    fixture: BenchmarkFixture,
    seed: int,
) -> tuple[dict[str, float], dict[str, Any] | None]:
    """Evaluate a multi-specialist collaboration fixture."""
    raw_handoffs = fixture.input_data.get("handoffs", [])
    if not raw_handoffs:
        return (
            {
                "artifact_completeness": 0.0,
                "context_preservation": 0.0,
                "handoff_acknowledged": 0.0,
                "domain_coverage": 0.0,
            },
            {"seed": seed, "handoff_count": 0},
        )

    envelopes = [HandoffEnvelope.model_validate(item) for item in raw_handoffs]
    per_handoff = [evaluate_handoff(env) for env in envelopes]

    n = len(per_handoff)
    mean_artifact = sum(m["artifact_completeness"] for m in per_handoff) / n
    mean_context = sum(m["context_preservation"] for m in per_handoff) / n
    mean_ack = sum(m["handoff_acknowledged"] for m in per_handoff) / n

    expected_domains = set(fixture.expected_output.get("domains", []))
    observed_domains = {env.target_specialist.value for env in envelopes}
    domain_coverage = (
        len(expected_domains & observed_domains) / len(expected_domains)
        if expected_domains
        else 1.0
    )

    metrics = {
        "artifact_completeness": round(mean_artifact, 4),
        "context_preservation": round(mean_context, 4),
        "handoff_acknowledged": round(mean_ack, 4),
        "domain_coverage": round(domain_coverage, 4),
    }
    raw_output = {
        "seed": seed,
        "handoff_count": n,
        "observed_domains": sorted(observed_domains),
    }
    return metrics, raw_output


def default_collaboration_fixtures() -> list[BenchmarkFixture]:
    """Return canonical fixtures covering workflow, pattern, consequence, and Failure Lab handoffs."""
    return [
        BenchmarkFixture(
            fixture_id="collab-workflow-01",
            name="Workflow specialist handoff",
            domain="workflow",
            input_data={
                "handoffs": [
                    {
                        "handoff_id": "ho-wf-1",
                        "source_specialist": "planner",
                        "target_specialist": SpecialistDomain.WORKFLOW.value,
                        "required_artifacts": ["execution_plan", "task_graph"],
                        "provided_artifacts": ["execution_plan", "task_graph"],
                        "expected_context_keys": ["run_id", "budget_limit"],
                        "context_keys": ["run_id", "budget_limit"],
                        "acknowledged": True,
                    }
                ]
            },
            expected_output={"domains": [SpecialistDomain.WORKFLOW.value]},
            tags=["workflow", "handoff"],
        ),
        BenchmarkFixture(
            fixture_id="collab-pattern-02",
            name="Pattern specialist handoff",
            domain="pattern",
            input_data={
                "handoffs": [
                    {
                        "handoff_id": "ho-pat-1",
                        "source_specialist": "workflow",
                        "target_specialist": SpecialistDomain.PATTERN.value,
                        "required_artifacts": ["candidate_patterns", "repo_signature"],
                        "provided_artifacts": ["candidate_patterns", "repo_signature"],
                        "expected_context_keys": ["domain", "constraints"],
                        "context_keys": ["domain", "constraints"],
                        "acknowledged": True,
                    }
                ]
            },
            expected_output={"domains": [SpecialistDomain.PATTERN.value]},
            tags=["pattern", "handoff"],
        ),
        BenchmarkFixture(
            fixture_id="collab-consequence-03",
            name="Consequence specialist handoff",
            domain="consequence",
            input_data={
                "handoffs": [
                    {
                        "handoff_id": "ho-con-1",
                        "source_specialist": "pattern",
                        "target_specialist": SpecialistDomain.CONSEQUENCE.value,
                        "required_artifacts": ["change_plan", "blast_radius"],
                        "provided_artifacts": ["change_plan", "blast_radius"],
                        "expected_context_keys": ["risk_tier", "rollback_plan"],
                        "context_keys": ["risk_tier", "rollback_plan"],
                        "acknowledged": True,
                    }
                ]
            },
            expected_output={"domains": [SpecialistDomain.CONSEQUENCE.value]},
            tags=["consequence", "handoff"],
        ),
        BenchmarkFixture(
            fixture_id="collab-failure-lab-04",
            name="Failure Lab specialist handoff",
            domain="failure_lab",
            input_data={
                "handoffs": [
                    {
                        "handoff_id": "ho-fl-1",
                        "source_specialist": "consequence",
                        "target_specialist": SpecialistDomain.FAILURE_LAB.value,
                        "required_artifacts": ["failure_hypotheses", "adversarial_cases"],
                        "provided_artifacts": ["failure_hypotheses", "adversarial_cases"],
                        "expected_context_keys": ["severity_threshold", "sandbox_id"],
                        "context_keys": ["severity_threshold", "sandbox_id"],
                        "acknowledged": True,
                        "escalation_triggered": True,
                    }
                ]
            },
            expected_output={"domains": [SpecialistDomain.FAILURE_LAB.value]},
            tags=["failure_lab", "handoff"],
        ),
    ]


def default_collaboration_scoring_rules() -> list[ScoringRule]:
    """Return scoring rules for specialist collaboration benchmarks."""
    return [
        ScoringRule(
            metric_id="artifact_completeness",
            name="Artifact Completeness",
            direction=ScoringDirection.HIGHER_IS_BETTER,
            threshold=0.9,
            weight=1.0,
        ),
        ScoringRule(
            metric_id="context_preservation",
            name="Context Preservation",
            direction=ScoringDirection.HIGHER_IS_BETTER,
            threshold=0.9,
            weight=1.0,
        ),
        ScoringRule(
            metric_id="handoff_acknowledged",
            name="Handoff Acknowledged",
            direction=ScoringDirection.HIGHER_IS_BETTER,
            threshold=1.0,
            weight=1.0,
        ),
        ScoringRule(
            metric_id="domain_coverage",
            name="Domain Coverage",
            direction=ScoringDirection.HIGHER_IS_BETTER,
            threshold=1.0,
            weight=1.0,
        ),
    ]


def build_specialist_collaboration_suite(
    fixtures: list[BenchmarkFixture] | None = None,
    scoring_rules: list[ScoringRule] | None = None,
) -> BenchmarkSuite:
    """Build the PR 22.4 specialist collaboration benchmark suite."""
    return BenchmarkSuite(
        suite_id="specialist-collaboration-v1",
        name="Specialist Collaboration Benchmark (PR 22.4)",
        fixtures=fixtures if fixtures is not None else default_collaboration_fixtures(),
        scoring_rules=scoring_rules if scoring_rules is not None else default_collaboration_scoring_rules(),
        evaluator=_collaboration_evaluator,
        metadata={"pr": "22.4"},
    )


def run_specialist_collaboration_benchmark(
    harness: BenchmarkHarness | None = None,
    suite: BenchmarkSuite | None = None,
    seed: int = 42,
) -> BenchmarkRun:
    """Execute the specialist collaboration benchmark suite and return the BenchmarkRun."""
    active_harness = harness or BenchmarkHarness()
    active_suite = suite or build_specialist_collaboration_suite()
    return active_harness.run_suite(active_suite, seed=seed)
