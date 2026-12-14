"""FRONTIER benchmark and pilot evaluation (PR 2.10)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return str(uuid.uuid4())


class BenchmarkSourceKind(StrEnum):
    """Origin of a benchmark test-set item."""

    REAL_PUBLIC = "real_public"
    SYNTHETIC_CONTROL = "synthetic_control"


class BenchmarkCandidate(BaseModel):
    """A labelled problem candidate used in the FRONTIER benchmark."""

    candidate_id: str
    title: str
    domain: str
    source_kind: BenchmarkSourceKind
    is_valid_problem: bool
    rank: int = Field(ge=1)
    claims: list[str] = Field(default_factory=list)
    supported_claims: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    human_reviewed_valid: bool | None = None


class BenchmarkSystemOutput(BaseModel):
    """Candidate output produced by a system under evaluation."""

    system_name: str
    candidates: list[BenchmarkCandidate] = Field(default_factory=list)


class BenchmarkThresholds(BaseModel):
    """Quality thresholds that must be met for benchmark success."""

    min_high_ranked_precision: float = Field(default=0.75, ge=0.0, le=1.0)
    min_evidence_traceability: float = Field(default=0.85, ge=0.0, le=1.0)
    max_unsupported_claim_rate: float = Field(default=0.15, ge=0.0, le=1.0)
    min_coverage: float = Field(default=0.70, ge=0.0, le=1.0)
    min_shortlist_size: int = Field(default=1, ge=1)


class BenchmarkMetrics(BaseModel):
    """Computed quality metrics for a single system output."""

    system_name: str
    total_candidates: int
    high_ranked_count: int
    high_ranked_precision: float = Field(ge=0.0, le=1.0)
    evidence_traceability: float = Field(ge=0.0, le=1.0)
    unsupported_claim_rate: float = Field(ge=0.0, le=1.0)
    coverage: float = Field(ge=0.0, le=1.0)
    thresholds_met: bool
    failed_thresholds: list[str] = Field(default_factory=list)


class BenchmarkReport(BaseModel):
    """Published benchmark report comparing FRONTIER against baseline and human sample."""

    report_id: str = Field(default_factory=_new_id)
    generated_at: datetime = Field(default_factory=_utcnow)
    dataset_size: int
    real_public_count: int
    synthetic_control_count: int
    thresholds: BenchmarkThresholds
    frontier_metrics: BenchmarkMetrics
    baseline_metrics: BenchmarkMetrics
    human_sample_metrics: BenchmarkMetrics | None = None
    frontier_outperforms_baseline: bool
    quality_gate_passed: bool
    summary: str


def build_default_benchmark_dataset() -> list[BenchmarkCandidate]:
    """Build a labelled test set with real public source examples and synthetic controls."""
    return [
        BenchmarkCandidate(
            candidate_id="pub-001",
            title="Rural clinic cold-chain vaccine spoilage",
            domain="public_health",
            source_kind=BenchmarkSourceKind.REAL_PUBLIC,
            is_valid_problem=True,
            rank=1,
            claims=[
                "18% of rural clinics report temperature excursions",
                "Solar fridges reduce spoilage",
            ],
            supported_claims=[
                "18% of rural clinics report temperature excursions",
                "Solar fridges reduce spoilage",
            ],
            evidence_ids=["ev-pub-001a", "ev-pub-001b"],
            human_reviewed_valid=True,
        ),
        BenchmarkCandidate(
            candidate_id="pub-002",
            title="Municipal water main leak detection lag",
            domain="infrastructure",
            source_kind=BenchmarkSourceKind.REAL_PUBLIC,
            is_valid_problem=True,
            rank=2,
            claims=["Non-revenue water loss exceeds 25% in aging districts"],
            supported_claims=["Non-revenue water loss exceeds 25% in aging districts"],
            evidence_ids=["ev-pub-002a"],
            human_reviewed_valid=True,
        ),
        BenchmarkCandidate(
            candidate_id="pub-003",
            title="Smallholder post-harvest grain moisture loss",
            domain="agriculture",
            source_kind=BenchmarkSourceKind.REAL_PUBLIC,
            is_valid_problem=True,
            rank=3,
            claims=["Post-harvest losses reach 15-20% during monsoon"],
            supported_claims=["Post-harvest losses reach 15-20% during monsoon"],
            evidence_ids=["ev-pub-003a"],
            human_reviewed_valid=True,
        ),
        BenchmarkCandidate(
            candidate_id="pub-004",
            title="Grid interconnection queue delays for community solar",
            domain="energy",
            source_kind=BenchmarkSourceKind.REAL_PUBLIC,
            is_valid_problem=True,
            rank=4,
            claims=["Median interconnection wait exceeds 36 months"],
            supported_claims=["Median interconnection wait exceeds 36 months"],
            evidence_ids=["ev-pub-004a"],
            human_reviewed_valid=True,
        ),
        BenchmarkCandidate(
            candidate_id="syn-001",
            title="Synthetic control: unverified social media rumor",
            domain="general",
            source_kind=BenchmarkSourceKind.SYNTHETIC_CONTROL,
            is_valid_problem=False,
            rank=5,
            claims=["Unverified viral claim with no primary source"],
            supported_claims=[],
            evidence_ids=[],
            human_reviewed_valid=False,
        ),
        BenchmarkCandidate(
            candidate_id="syn-002",
            title="Synthetic control: duplicate restated water-loss problem",
            domain="infrastructure",
            source_kind=BenchmarkSourceKind.SYNTHETIC_CONTROL,
            is_valid_problem=False,
            rank=6,
            claims=["Restatement of pub-002 without new evidence"],
            supported_claims=[],
            evidence_ids=[],
            human_reviewed_valid=False,
        ),
    ]


def evaluate_system_output(
    output: BenchmarkSystemOutput,
    ground_truth: list[BenchmarkCandidate],
    thresholds: BenchmarkThresholds | None = None,
    top_k: int = 5,
) -> BenchmarkMetrics:
    """Evaluate a system's ranked candidates against labelled ground truth."""
    active_thresholds = thresholds or BenchmarkThresholds()
    candidates = sorted(output.candidates, key=lambda c: c.rank)
    total = len(candidates)

    high_ranked = [c for c in candidates if c.rank <= top_k]
    high_ranked_count = len(high_ranked)
    if high_ranked_count > 0:
        valid_high_ranked = sum(1 for c in high_ranked if c.is_valid_problem)
        high_ranked_precision = round(valid_high_ranked / high_ranked_count, 4)
    else:
        high_ranked_precision = 0.0

    if total > 0:
        traceable = sum(1 for c in candidates if len(c.evidence_ids) > 0)
        evidence_traceability = round(traceable / total, 4)
    else:
        evidence_traceability = 0.0

    total_claims = sum(len(c.claims) for c in candidates)
    if total_claims > 0:
        supported_count = sum(len(c.supported_claims) for c in candidates)
        unsupported_count = max(0, total_claims - supported_count)
        unsupported_claim_rate = round(unsupported_count / total_claims, 4)
    else:
        unsupported_claim_rate = 0.0

    gt_valid_ids = {c.candidate_id for c in ground_truth if c.is_valid_problem}
    if gt_valid_ids:
        recovered_ids = {c.candidate_id for c in candidates if c.candidate_id in gt_valid_ids}
        coverage = round(len(recovered_ids) / len(gt_valid_ids), 4)
    else:
        coverage = 1.0

    failed: list[str] = []
    if total < active_thresholds.min_shortlist_size:
        failed.append(f"shortlist_size {total} < {active_thresholds.min_shortlist_size}")
    if high_ranked_precision < active_thresholds.min_high_ranked_precision:
        failed.append(
            f"high_ranked_precision {high_ranked_precision} < {active_thresholds.min_high_ranked_precision}"
        )
    if evidence_traceability < active_thresholds.min_evidence_traceability:
        failed.append(
            f"evidence_traceability {evidence_traceability} < {active_thresholds.min_evidence_traceability}"
        )
    if unsupported_claim_rate > active_thresholds.max_unsupported_claim_rate:
        failed.append(
            f"unsupported_claim_rate {unsupported_claim_rate} > {active_thresholds.max_unsupported_claim_rate}"
        )
    if coverage < active_thresholds.min_coverage:
        failed.append(f"coverage {coverage} < {active_thresholds.min_coverage}")

    return BenchmarkMetrics(
        system_name=output.system_name,
        total_candidates=total,
        high_ranked_count=high_ranked_count,
        high_ranked_precision=high_ranked_precision,
        evidence_traceability=evidence_traceability,
        unsupported_claim_rate=unsupported_claim_rate,
        coverage=coverage,
        thresholds_met=len(failed) == 0,
        failed_thresholds=failed,
    )


class FrontierBenchmarkRunner:
    """Runs the FRONTIER benchmark and produces a comparative report."""

    def run_benchmark(
        self,
        frontier_output: BenchmarkSystemOutput,
        baseline_output: BenchmarkSystemOutput,
        ground_truth: list[BenchmarkCandidate] | None = None,
        human_sample: BenchmarkSystemOutput | None = None,
        thresholds: BenchmarkThresholds | None = None,
        top_k: int = 5,
    ) -> BenchmarkReport:
        dataset = ground_truth if ground_truth is not None else build_default_benchmark_dataset()
        active_thresholds = thresholds or BenchmarkThresholds()

        frontier_metrics = evaluate_system_output(
            frontier_output, dataset, active_thresholds, top_k=top_k
        )
        baseline_metrics = evaluate_system_output(
            baseline_output, dataset, active_thresholds, top_k=top_k
        )
        human_metrics = (
            evaluate_system_output(human_sample, dataset, active_thresholds, top_k=top_k)
            if human_sample is not None
            else None
        )

        outperforms = (
            frontier_metrics.high_ranked_precision >= baseline_metrics.high_ranked_precision
            and frontier_metrics.evidence_traceability >= baseline_metrics.evidence_traceability
            and frontier_metrics.unsupported_claim_rate <= baseline_metrics.unsupported_claim_rate
        )
        quality_gate_passed = frontier_metrics.thresholds_met

        real_count = sum(1 for c in dataset if c.source_kind == BenchmarkSourceKind.REAL_PUBLIC)
        synthetic_count = sum(
            1 for c in dataset if c.source_kind == BenchmarkSourceKind.SYNTHETIC_CONTROL
        )

        status_label = "PASSED" if quality_gate_passed else "FAILED"
        summary = (
            f"FRONTIER benchmark {status_label}: "
            f"precision={frontier_metrics.high_ranked_precision:.2f} "
            f"(baseline={baseline_metrics.high_ranked_precision:.2f}), "
            f"traceability={frontier_metrics.evidence_traceability:.2f}, "
            f"unsupported_rate={frontier_metrics.unsupported_claim_rate:.2f}, "
            f"coverage={frontier_metrics.coverage:.2f}."
        )

        return BenchmarkReport(
            dataset_size=len(dataset),
            real_public_count=real_count,
            synthetic_control_count=synthetic_count,
            thresholds=active_thresholds,
            frontier_metrics=frontier_metrics,
            baseline_metrics=baseline_metrics,
            human_sample_metrics=human_metrics,
            frontier_outperforms_baseline=outperforms,
            quality_gate_passed=quality_gate_passed,
            summary=summary,
        )
