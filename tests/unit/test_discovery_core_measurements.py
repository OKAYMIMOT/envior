"""Unit and API tests for Discovery Core measurement framework (PR 1.12)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from packages.discovery_core.app import create_app
from packages.discovery_core.errors import DiscoveryServiceError
from packages.discovery_core.measurements import MeasurementStore


def test_metric_versioning_aggregation_and_uncertainty() -> None:
    store = MeasurementStore()
    m1 = store.register_metric(
        metric_id="latency_ms",
        name="API Latency",
        unit="ms",
        aggregation_rule="mean",
        uncertainty_method="ci95",
        dimensions=["region", "tier"],
    )
    assert m1.version == 1

    m2 = store.register_metric(
        metric_id="latency_ms",
        name="API Latency P95",
        unit="ms",
        aggregation_rule="p95",
        uncertainty_method="stddev",
        dimensions=["region", "tier"],
    )
    assert m2.version == 2
    assert store.get_metric("latency_ms", 1).aggregation_rule == "mean"
    assert store.get_metric("latency_ms", 2).aggregation_rule == "p95"

    rec = store.record_measurement(
        experiment_id="exp-1",
        metric_id="latency_ms",
        metric_version=1,
        values=[100.0, 110.0, 90.0, 100.0],
        dimensions={"region": "us-west"},
    )
    assert rec.aggregated_value == pytest.approx(100.0)
    assert rec.uncertainty is not None and rec.uncertainty > 0
    assert rec.dimensions == {"region": "us-west"}

    with pytest.raises(DiscoveryServiceError) as exc_info:
        store.record_measurement(
            experiment_id="exp-1",
            metric_id="latency_ms",
            metric_version=1,
            values=[100.0],
            dimensions={"unknown_dim": "x"},
        )
    assert exc_info.value.code == "invalid_request"


def test_success_criteria_prevents_post_hoc_mutation_without_versioning() -> None:
    store = MeasurementStore()
    m = store.register_metric(
        name="Conversion Rate",
        unit="percent",
        aggregation_rule="rate",
        uncertainty_method="stderr",
    )
    b = store.create_baseline(
        metric_id=m.metric_id,
        metric_version=m.version,
        value=10.0,
    )
    c1 = store.register_success_criteria(
        criteria_id="crit-conv",
        experiment_id="exp-2",
        metric_id=m.metric_id,
        metric_version=m.version,
        baseline_id=b.baseline_id,
        target_operator="delta_pct_gte",
        target_value=20.0,
    )
    assert c1.version == 1
    assert c1.locked is True

    with pytest.raises(DiscoveryServiceError) as exc_info:
        store.update_success_criteria_in_place("crit-conv", target_value=5.0)
    assert exc_info.value.code == "conflict"

    c2 = store.register_success_criteria(
        criteria_id="crit-conv",
        experiment_id="exp-2",
        metric_id=m.metric_id,
        metric_version=m.version,
        baseline_id=b.baseline_id,
        target_operator="delta_pct_gte",
        target_value=15.0,
    )
    assert c2.version == 2
    assert store.get_success_criteria("crit-conv", 1).target_value == 20.0
    assert store.get_success_criteria("crit-conv", 2).target_value == 15.0


def test_measurement_baseline_comparison_via_api() -> None:
    app = create_app()
    client = TestClient(app)

    m_resp = client.post(
        "/v1/measurements/metrics",
        json={
            "name": "Error Rate",
            "unit": "percent",
            "aggregation_rule": "mean",
            "uncertainty_method": "stddev",
            "dimensions": ["env"],
        },
    )
    assert m_resp.status_code == 201
    metric = m_resp.json()

    b_resp = client.post(
        "/v1/measurements/baselines",
        json={
            "metric_id": metric["metric_id"],
            "metric_version": metric["version"],
            "value": 5.0,
            "dimensions": {"env": "prod"},
            "label": "q4-baseline",
        },
    )
    assert b_resp.status_code == 201
    baseline = b_resp.json()

    c_resp = client.post(
        "/v1/measurements/criteria",
        json={
            "experiment_id": "exp-api-1",
            "metric_id": metric["metric_id"],
            "metric_version": metric["version"],
            "baseline_id": baseline["baseline_id"],
            "target_operator": "lt",
            "target_value": 4.0,
        },
    )
    assert c_resp.status_code == 201
    criteria = c_resp.json()

    # Post-hoc in-place update must be rejected
    put_resp = client.put(f"/v1/measurements/criteria/{criteria['criteria_id']}")
    assert put_resp.status_code == 409

    r_resp = client.post(
        "/v1/measurements/records",
        json={
            "experiment_id": "exp-api-1",
            "metric_id": metric["metric_id"],
            "metric_version": metric["version"],
            "values": [2.0, 3.0, 4.0],
            "dimensions": {"env": "prod"},
        },
    )
    assert r_resp.status_code == 201
    record = r_resp.json()

    cmp_resp = client.post(
        "/v1/measurements/compare",
        json={
            "measurement_id": record["measurement_id"],
            "baseline_id": baseline["baseline_id"],
            "criteria_id": criteria["criteria_id"],
        },
    )
    assert cmp_resp.status_code == 200
    cmp_data = cmp_resp.json()
    assert cmp_data["observed_value"] == pytest.approx(3.0)
    assert cmp_data["absolute_delta"] == pytest.approx(-2.0)
    assert cmp_data["relative_delta_pct"] == pytest.approx(-40.0)
    assert cmp_data["criteria_met"] is True
