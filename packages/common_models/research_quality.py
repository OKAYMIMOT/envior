"""Canonical Pydantic data models for P5-03 Research Quality Evaluator.

Reuses existing ENVIOR Discovery contracts (`packages/discovery_contracts/models.py`,
`packages/discovery_contracts/benchmarks.py`) and P5-01 live-source primitives
(`packages/common_models/live_source_adapters.py`).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, field_validator

from packages.common_models.live_source_adapters import SourceClass
from packages.discovery_contracts.benchmarks import BenchmarkEvaluationResult
from packages.discovery_contracts.models import SCHEMA_VERSION, VersionedResearchModel


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class BenchmarkTaskType(StrEnum):
    """The six core P5-03 research quality benchmark tasks."""

    AUTHORITATIVE_SOURCE_FINDING = "authoritative_source_finding"
    FACT_EXTRACTION = "fact_extraction"
    CONTRADICTION_IDENTIFICATION = "contradiction_identification"
    FRESHNESS_DISCRIMINATION = "freshness_discrimination"
    STATEMENT_CLASSIFICATION = "statement_classification"
    CONFIDENCE_CALIBRATION = "confidence_calibration"


class StatementCategory(StrEnum):
    """Epistemic classification separating fact, vendor claim, opinion, and inference."""

    FACT = "fact"
    VENDOR_CLAIM = "vendor_claim"
    OPINION = "opinion"
    INFERENCE = "inference"


class FreshnessLabel(StrEnum):
    """Temporal validity classification for a research source or fact."""

    CURRENT = "current"
    STALE = "stale"


class AuthorityTier(StrEnum):
    """Source authority hierarchy for authoritative-source evaluation."""

    PRIMARY_STANDARD = "primary_standard"
    OFFICIAL_DOCS = "official_docs"
    PEER_REVIEWED = "peer_reviewed"
    INDEPENDENT_BENCHMARK = "independent_benchmark"
    VENDOR_MARKETING = "vendor_marketing"
    COMMUNITY_OPINION = "community_opinion"
    UNKNOWN = "unknown"


class RegressionGateVerdict(StrEnum):
    """Outcome of the P5-03 pre-change regression gate for research models/prompts."""

    PASS = "pass"
    FAIL = "fail"
    BLOCKED = "blocked"


class EvaluatedSource(BaseModel):
    """Source returned by a Discovery run during quality evaluation."""

    source_id: str = Field(min_length=1)
    url: str = Field(min_length=4, max_length=4000)
    source_class: SourceClass = SourceClass.OFFICIAL_DOCS
    authority_tier: AuthorityTier = AuthorityTier.UNKNOWN
    published_at: datetime | None = None
    retrieved_at: datetime = Field(default_factory=_utcnow)

    @field_validator("published_at", "retrieved_at")
    @classmethod
    def _ensure_utc(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


class ExtractedClaimPrediction(BaseModel):
    """A single claim produced by a Discovery research run."""

    claim_id: str = Field(min_length=1)
    statement: str = Field(min_length=1, max_length=2000)
    predicted_category: StatementCategory
    cited_source_ids: list[str] = Field(default_factory=list)
    citation_excerpt: str = ""
    confidence: float = Field(ge=0.0, le=1.0)
    predicted_freshness: FreshnessLabel = FreshnessLabel.CURRENT
    predicted_contradicts_claim_ids: list[str] = Field(default_factory=list)


class HumanLabelledExample(VersionedResearchModel):
    """A single human-labelled benchmark example for P5-03 research quality evaluation."""

    example_id: str = Field(min_length=2)
    domain: str = Field(min_length=2)
    query: str = Field(min_length=5)
    annotator_id: str = Field(min_length=2)
    labelled_at: datetime = Field(default_factory=_utcnow)
    reference_time: datetime = Field(default_factory=_utcnow)
    known_valid_source_ids: list[str] = Field(min_length=1)
    expected_authoritative_source_ids: list[str] = Field(default_factory=list)
    expected_facts: list[str] = Field(default_factory=list)
    expected_contradiction_pairs: list[tuple[str, str]] = Field(default_factory=list)
    expected_freshness_by_source: dict[str, FreshnessLabel] = Field(default_factory=dict)
    expected_statement_categories: dict[str, StatementCategory] = Field(default_factory=dict)
    expected_claim_truthfulness: dict[str, bool] = Field(default_factory=dict)
    supported_claim_sources: dict[str, list[str]] = Field(default_factory=dict)
    notes: str = ""
    schema_version: str = SCHEMA_VERSION

    @field_validator("labelled_at", "reference_time")
    @classmethod
    def _ensure_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


class ExamplePrediction(BaseModel):
    """Outputs of a Discovery model/prompt run on one human-labelled example."""

    returned_source_ids: list[str] = Field(default_factory=list)
    returned_sources: list[EvaluatedSource] = Field(default_factory=list)
    extracted_facts: list[str] = Field(default_factory=list)
    detected_contradiction_pairs: list[tuple[str, str]] = Field(default_factory=list)
    predicted_freshness_by_source: dict[str, FreshnessLabel] = Field(default_factory=dict)
    claims: list[ExtractedClaimPrediction] = Field(default_factory=list)


class ResearchRunSubmission(VersionedResearchModel):
    """Complete prediction payload submitted for P5-03 quality evaluation."""

    run_id: str = Field(default_factory=lambda: _new_id("rqrun"))
    model_id: str = Field(min_length=1)
    prompt_version: str = Field(min_length=1)
    dataset_id: str = Field(default="p5_03_human_labelled_v1", min_length=2)
    submitted_at: datetime = Field(default_factory=_utcnow)
    predictions_by_example: dict[str, ExamplePrediction] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)
    schema_version: str = SCHEMA_VERSION


class TaskMetricSummary(BaseModel):
    """Precision, recall, F1, and accuracy summary for a single benchmark task."""

    task_type: BenchmarkTaskType
    precision: float = Field(ge=0.0, le=1.0)
    recall: float = Field(ge=0.0, le=1.0)
    f1: float = Field(ge=0.0, le=1.0)
    accuracy: float = Field(ge=0.0, le=1.0)
    sample_count: int = Field(ge=0)
    details: dict[str, Any] = Field(default_factory=dict)


class CalibrationBin(BaseModel):
    """Single reliability-diagram bin for confidence calibration."""

    bin_index: int = Field(ge=0)
    lower_bound: float = Field(ge=0.0, le=1.0)
    upper_bound: float = Field(ge=0.0, le=1.0)
    count: int = Field(ge=0)
    avg_confidence: float = Field(ge=0.0, le=1.0)
    empirical_accuracy: float = Field(ge=0.0, le=1.0)
    calibration_gap: float = Field(ge=0.0, le=1.0)


class CalibrationMetrics(BaseModel):
    """Confidence calibration metrics (ECE, Brier score, overconfidence)."""

    sample_count: int = Field(ge=0)
    expected_calibration_error: float = Field(ge=0.0, le=1.0)
    brier_score: float = Field(ge=0.0, le=1.0)
    mean_confidence: float = Field(ge=0.0, le=1.0)
    empirical_accuracy: float = Field(ge=0.0, le=1.0)
    overconfidence_rate: float = Field(ge=0.0, le=1.0)
    bins: list[CalibrationBin] = Field(default_factory=list)


class HallucinationAudit(BaseModel):
    """Audit results for hallucinated sources, unsupported claims, and citation support."""

    total_citations: int = Field(ge=0)
    hallucinated_citations: int = Field(ge=0)
    hallucinated_source_rate: float = Field(ge=0.0, le=1.0)
    hallucinated_source_ids: list[str] = Field(default_factory=list)
    total_claims: int = Field(ge=0)
    unsupported_claims: int = Field(ge=0)
    unsupported_claim_rate: float = Field(ge=0.0, le=1.0)
    unsupported_claim_ids: list[str] = Field(default_factory=list)
    citation_support_precision: float = Field(ge=0.0, le=1.0)
    citation_support_recall: float = Field(ge=0.0, le=1.0)


class ResearchQualityReport(VersionedResearchModel):
    """Full P5-03 research quality evaluation report."""

    report_id: str = Field(default_factory=lambda: _new_id("rqrep"))
    run_id: str
    model_id: str
    prompt_version: str
    dataset_id: str
    evaluated_at: datetime = Field(default_factory=_utcnow)
    example_count: int = Field(ge=0)
    authoritative_source_metrics: TaskMetricSummary
    fact_extraction_metrics: TaskMetricSummary
    contradiction_metrics: TaskMetricSummary
    freshness_metrics: TaskMetricSummary
    statement_classification_metrics: TaskMetricSummary
    calibration: CalibrationMetrics
    hallucination_audit: HallucinationAudit
    overall_quality_score: float = Field(ge=0.0, le=1.0)
    benchmark_evaluation: BenchmarkEvaluationResult
    passed: bool
    schema_version: str = SCHEMA_VERSION


class RegressionGateThresholds(BaseModel):
    """Policy thresholds for blocking model/prompt changes on quality regressions."""

    max_metric_regression: float = Field(default=0.02, ge=0.0, le=1.0)
    max_hallucinated_source_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    max_unsupported_claim_rate: float = Field(default=0.05, ge=0.0, le=1.0)
    max_expected_calibration_error: float = Field(default=0.12, ge=0.0, le=1.0)
    require_candidate_benchmark_pass: bool = True


class RegressionDelta(BaseModel):
    """Metric-by-metric comparison between baseline and candidate research runs."""

    metric_id: str
    baseline_value: float
    candidate_value: float
    delta: float
    higher_is_better: bool
    regressed: bool
    reason: str = ""


class RegressionGateDecision(VersionedResearchModel):
    """Go/no-go decision before promoting a research model or prompt change."""

    gate_id: str = Field(default_factory=lambda: _new_id("rqgate"))
    baseline_report_id: str
    candidate_report_id: str
    baseline_model_id: str
    candidate_model_id: str
    baseline_prompt_version: str
    candidate_prompt_version: str
    verdict: RegressionGateVerdict
    passed: bool
    deltas: list[RegressionDelta] = Field(default_factory=list)
    blocking_reasons: list[str] = Field(default_factory=list)
    evaluated_at: datetime = Field(default_factory=_utcnow)
    schema_version: str = SCHEMA_VERSION


class RegressionGateRequest(BaseModel):
    """API request payload to run the P5-03 regression gate on two reports or submissions."""

    baseline_report_id: str | None = None
    candidate_report_id: str | None = None
    baseline_submission: ResearchRunSubmission | None = None
    candidate_submission: ResearchRunSubmission | None = None
    thresholds: RegressionGateThresholds = Field(default_factory=RegressionGateThresholds)
