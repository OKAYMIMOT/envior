"""Data models for the reproducible benchmark framework (PR 22.1)."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, model_validator


class ScoringDirection(StrEnum):
    HIGHER_IS_BETTER = "higher_is_better"
    LOWER_IS_BETTER = "lower_is_better"


class BenchmarkFixture(BaseModel):
    """A reproducible benchmark test case with deterministic seed and expected output."""

    fixture_id: str = Field(min_length=2)
    name: str = Field(min_length=2)
    domain: str = Field(default="general", min_length=2)
    input_data: dict[str, Any] = Field(default_factory=dict)
    expected_output: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)
    deterministic_seed: int = Field(default=42, ge=0)


class ScoringRule(BaseModel):
    """Rule for scoring a single metric against a threshold."""

    metric_id: str = Field(min_length=2)
    name: str = Field(min_length=2)
    direction: ScoringDirection = ScoringDirection.HIGHER_IS_BETTER
    threshold: float
    weight: float = Field(default=1.0, gt=0.0)

    def is_met(self, observed: float) -> bool:
        """Return True if observed satisfies the threshold."""
        if self.direction == ScoringDirection.HIGHER_IS_BETTER:
            return observed >= self.threshold
        return observed <= self.threshold


class BenchmarkCaseResult(BaseModel):
    """Result of running a single benchmark fixture."""

    fixture_id: str = Field(min_length=2)
    passed: bool
    score: float = Field(ge=0.0, le=1.0)
    metrics: dict[str, float] = Field(default_factory=dict)
    duration_ms: float = Field(default=0.0, ge=0.0)
    error: str | None = None
    raw_output: dict[str, Any] | None = None


class BenchmarkRun(BaseModel):
    """Complete record of a benchmark suite execution."""

    run_id: str = Field(min_length=2)
    suite_id: str = Field(min_length=2)
    suite_name: str = Field(min_length=2)
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    finished_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    deterministic_seed: int = Field(default=42, ge=0)
    results: list[BenchmarkCaseResult] = Field(default_factory=list)
    aggregate_score: float = Field(default=0.0, ge=0.0, le=1.0)
    passed: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_results_unique(self) -> BenchmarkRun:
        ids = [r.fixture_id for r in self.results]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate fixture_id values in BenchmarkRun results.")
        return self


class RunComparison(BaseModel):
    """Comparison between a baseline run and a candidate run."""

    baseline_run_id: str
    candidate_run_id: str
    score_delta: float
    regressions: list[str] = Field(default_factory=list)
    improvements: list[str] = Field(default_factory=list)
    passed: bool
