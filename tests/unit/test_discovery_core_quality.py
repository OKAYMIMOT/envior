"""Unit and API tests for PR 1.6 — Data quality and source assessment."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from packages.discovery_core.app import create_app
from packages.discovery_core.data_quality import (
    CoverageLimitation,
    DataQualityAssessor,
)


def test_verified_assessment_for_clean_fresh_data() -> None:
    now = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
    assessor = DataQualityAssessor()
    records = [
        {"id": "1", "temp": 22.5, "ts": (now - timedelta(hours=1)).isoformat()},
        {"id": "2", "temp": 23.0, "ts": (now - timedelta(hours=2)).isoformat()},
    ]
    result = assessor.assess(
        source_id="src_weather",
        records=records,
        required_fields=["id", "temp", "ts"],
        max_age_hours=24.0,
        timestamp_field="ts",
        unique_key="id",
        numeric_bounds={"temp": (-50.0, 60.0)},
        source_authority="primary",
        question_context="daily_temp_avg",
        now=now,
    )
    assert result.status == "verified"
    assert result.data_fitness == "fit"
    assert result.source_authority == "primary"
    assert all(c.passed for c in result.checks)
    assert result.missingness == {"id": 0.0, "temp": 0.0, "ts": 0.0}


def test_stale_primary_source_is_flagged_not_verified() -> None:
    now = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
    assessor = DataQualityAssessor()
    records = [
        {"id": "1", "ts": (now - timedelta(hours=72)).isoformat()},
    ]
    result = assessor.assess(
        source_id="src_gov_archive",
        records=records,
        required_fields=["id", "ts"],
        max_age_hours=24.0,
        timestamp_field="ts",
        source_authority="primary",
        question_context="realtime_alerting",
        now=now,
    )
    assert result.source_authority == "primary"
    assert result.status == "flagged"
    assert result.data_fitness == "conditional"
    freshness_check = next(c for c in result.checks if c.name == "freshness")
    assert freshness_check.passed is False


def test_missing_schema_fields_rejected() -> None:
    assessor = DataQualityAssessor()
    result = assessor.assess(
        source_id="src_bad",
        records=[{"id": "1"}],
        required_fields=["id", "required_metric"],
    )
    assert result.status == "rejected"
    assert result.data_fitness == "unfit"


def test_duplicates_anomalies_and_missingness_flagged() -> None:
    assessor = DataQualityAssessor()
    records = [
        {"id": "dup", "score": 10.0},
        {"id": "dup", "score": 150.0},
        {"id": "ok", "score": None},
    ]
    limitation = CoverageLimitation(
        scope="region=apac",
        description="APAC sensors offline during maintenance",
        missingness_ratio=0.33,
    )
    result = assessor.assess(
        source_id="src_metrics",
        records=records,
        required_fields=["id", "score"],
        unique_key="id",
        numeric_bounds={"score": (0.0, 100.0)},
        coverage_limitations=[limitation],
    )
    assert result.status == "flagged"
    assert result.missingness["score"] == 0.3333
    assert len(result.coverage_limitations) == 1
    failed = {c.name for c in result.checks if not c.passed}
    assert {"completeness", "duplicates", "anomalies"} <= failed


def test_quality_api_endpoints() -> None:
    client = TestClient(create_app())
    resp = client.post(
        "/api/v1/quality/assess",
        json={
            "source_id": "src_api_1",
            "records": [{"id": "a", "val": 5}],
            "required_fields": ["id", "val"],
            "source_authority": "secondary",
            "question_context": "baseline_check",
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assessment_id = data["assessment_id"]
    assert data["status"] == "verified"

    get_resp = client.get(f"/api/v1/quality/assessments/{assessment_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["assessment_id"] == assessment_id

    list_resp = client.get("/api/v1/quality/sources/src_api_1/assessments")
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1

    missing_resp = client.get("/api/v1/quality/assessments/dqa_does_not_exist")
    assert missing_resp.status_code == 404
