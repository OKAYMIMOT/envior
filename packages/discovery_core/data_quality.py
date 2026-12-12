"""Data quality checks and source assessment for Discovery Core (PR 1.6)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field

QualityStatus = Literal["verified", "flagged", "rejected"]
AuthorityLevel = Literal["primary", "secondary", "unverified"]
FitnessLevel = Literal["fit", "conditional", "unfit"]
CheckSeverity = Literal["info", "warning", "error"]


class CheckResult(BaseModel):
    """Outcome of a single data quality check."""

    name: str
    passed: bool
    severity: CheckSeverity
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class CoverageLimitation(BaseModel):
    """Explicitly recorded coverage gap or limitation."""

    scope: str
    description: str
    missingness_ratio: float = Field(default=0.0, ge=0.0, le=1.0)


class DataQualityAssessment(BaseModel):
    """Assessment separating source authority from question-specific data fitness."""

    assessment_id: str
    source_id: str
    artifact_id: str | None = None
    question_context: str = "general"
    source_authority: AuthorityLevel
    data_fitness: FitnessLevel
    status: QualityStatus
    checks: list[CheckResult]
    missingness: dict[str, float] = Field(default_factory=dict)
    coverage_limitations: list[CoverageLimitation] = Field(default_factory=list)
    assessed_at: datetime


def _parse_iso_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


class DataQualityAssessor:
    """Runs schema, completeness, freshness, duplicate, and anomaly checks."""

    def assess(
        self,
        source_id: str,
        records: list[dict[str, Any]],
        *,
        required_fields: list[str] | None = None,
        max_age_hours: float | None = 24.0,
        timestamp_field: str | None = None,
        unique_key: str | None = None,
        numeric_bounds: dict[str, tuple[float | None, float | None]] | None = None,
        source_authority: AuthorityLevel = "secondary",
        question_context: str = "general",
        coverage_limitations: list[CoverageLimitation] | None = None,
        artifact_id: str | None = None,
        now: datetime | None = None,
    ) -> DataQualityAssessment:
        current_time = now or datetime.now(timezone.utc)
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=timezone.utc)

        checks: list[CheckResult] = []
        missingness: dict[str, float] = {}
        req_fields = required_fields or []

        # 1. Schema & non-empty check
        if not records:
            checks.append(
                CheckResult(
                    name="schema_non_empty",
                    passed=False,
                    severity="error",
                    message="Dataset contains no records.",
                )
            )
        else:
            missing_schema_fields = [
                f for f in req_fields if all(f not in r for r in records)
            ]
            if missing_schema_fields:
                checks.append(
                    CheckResult(
                        name="schema_validation",
                        passed=False,
                        severity="error",
                        message=f"Missing required fields: {missing_schema_fields}",
                        details={"missing_fields": missing_schema_fields},
                    )
                )
            else:
                checks.append(
                    CheckResult(
                        name="schema_validation",
                        passed=True,
                        severity="info",
                        message="All required schema fields present.",
                    )
                )

        # 2. Completeness & missingness
        if records:
            all_keys = sorted({k for r in records for k in r.keys()} | set(req_fields))
            total = len(records)
            incomplete_required: dict[str, float] = {}
            for key in all_keys:
                missing_count = sum(
                    1 for r in records if r.get(key) is None or r.get(key) == ""
                )
                ratio = round(missing_count / total, 4)
                missingness[key] = ratio
                if key in req_fields and ratio > 0.0:
                    incomplete_required[key] = ratio

            if incomplete_required:
                checks.append(
                    CheckResult(
                        name="completeness",
                        passed=False,
                        severity="warning",
                        message="Required fields contain missing values.",
                        details={"incomplete_required": incomplete_required},
                    )
                )
            else:
                checks.append(
                    CheckResult(
                        name="completeness",
                        passed=True,
                        severity="info",
                        message="Required fields are complete.",
                    )
                )

        # 3. Freshness check
        if timestamp_field and max_age_hours is not None and records:
            stale_count = 0
            invalid_ts = 0
            for r in records:
                dt = _parse_iso_datetime(r.get(timestamp_field))
                if dt is None:
                    invalid_ts += 1
                    continue
                age_hours = (current_time - dt).total_seconds() / 3600.0
                if age_hours > max_age_hours:
                    stale_count += 1
            if stale_count > 0 or invalid_ts > 0:
                checks.append(
                    CheckResult(
                        name="freshness",
                        passed=False,
                        severity="warning",
                        message=f"Found {stale_count} stale and {invalid_ts} invalid timestamps.",
                        details={
                            "stale_count": stale_count,
                            "invalid_timestamps": invalid_ts,
                            "max_age_hours": max_age_hours,
                        },
                    )
                )
            else:
                checks.append(
                    CheckResult(
                        name="freshness",
                        passed=True,
                        severity="info",
                        message="All records within freshness threshold.",
                    )
                )

        # 4. Duplicate check
        if unique_key and records:
            seen: set[Any] = set()
            duplicates: list[Any] = []
            for r in records:
                val = r.get(unique_key)
                if val is None:
                    continue
                if val in seen:
                    duplicates.append(val)
                else:
                    seen.add(val)
            if duplicates:
                checks.append(
                    CheckResult(
                        name="duplicates",
                        passed=False,
                        severity="warning",
                        message=f"Detected {len(duplicates)} duplicate '{unique_key}' values.",
                        details={"duplicate_count": len(duplicates)},
                    )
                )
            else:
                checks.append(
                    CheckResult(
                        name="duplicates",
                        passed=True,
                        severity="info",
                        message=f"No duplicates found for '{unique_key}'.",
                    )
                )

        # 5. Anomaly check (numeric bounds)
        if numeric_bounds and records:
            anomalies: list[dict[str, Any]] = []
            for idx, r in enumerate(records):
                for field, (low, high) in numeric_bounds.items():
                    val = r.get(field)
                    if val is None:
                        continue
                    if not isinstance(val, (int, float)) or isinstance(val, bool):
                        anomalies.append({"row": idx, "field": field, "reason": "non_numeric"})
                        continue
                    if (low is not None and val < low) or (high is not None and val > high):
                        anomalies.append(
                            {"row": idx, "field": field, "value": val, "bounds": [low, high]}
                        )
            if anomalies:
                checks.append(
                    CheckResult(
                        name="anomalies",
                        passed=False,
                        severity="warning",
                        message=f"Detected {len(anomalies)} numeric anomalies.",
                        details={"anomalies": anomalies[:20]},
                    )
                )
            else:
                checks.append(
                    CheckResult(
                        name="anomalies",
                        passed=True,
                        severity="info",
                        message="No numeric anomalies detected.",
                    )
                )

        # Determine status & data_fitness (authority is kept strictly separate)
        has_error = any(not c.passed and c.severity == "error" for c in checks)
        has_warning = any(not c.passed and c.severity == "warning" for c in checks)

        if has_error:
            status: QualityStatus = "rejected"
            data_fitness: FitnessLevel = "unfit"
        elif has_warning:
            status = "flagged"
            data_fitness = "conditional"
        else:
            status = "verified"
            data_fitness = "fit"

        return DataQualityAssessment(
            assessment_id=f"dqa_{uuid.uuid4().hex[:12]}",
            source_id=source_id,
            artifact_id=artifact_id,
            question_context=question_context,
            source_authority=source_authority,
            data_fitness=data_fitness,
            status=status,
            checks=checks,
            missingness=missingness,
            coverage_limitations=coverage_limitations or [],
            assessed_at=current_time,
        )


class DataQualityStore:
    """In-memory store for data quality assessments."""

    def __init__(self) -> None:
        self._assessments: dict[str, DataQualityAssessment] = {}

    def save(self, assessment: DataQualityAssessment) -> DataQualityAssessment:
        self._assessments[assessment.assessment_id] = assessment
        return assessment

    def get(self, assessment_id: str) -> DataQualityAssessment | None:
        return self._assessments.get(assessment_id)

    def list_for_source(self, source_id: str) -> list[DataQualityAssessment]:
        return [a for a in self._assessments.values() if a.source_id == source_id]
