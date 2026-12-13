"""Unit tests for PR 20.7: Cost and quality telemetry."""

import pytest

from workers.intelligence.cost_quality_telemetry import (
    CostQualityTelemetryStore,
    TelemetryEvent,
    summarize_events,
)


def _make_event(
    event_id: str = "evt-1",
    task_id: str = "task-1",
    project_id: str = "proj-1",
    provider: str = "ollama",
    model_id: str = "qwen2.5-coder:7b",
    spend_usd: float = 0.0,
    input_tokens: int = 100,
    output_tokens: int = 50,
    latency_ms: float = 120.0,
    retries: int = 0,
    accepted_quality: float | None = None,
    rework_required: bool = False,
) -> TelemetryEvent:
    return TelemetryEvent(
        event_id=event_id,
        task_id=task_id,
        project_id=project_id,
        provider=provider,
        model_id=model_id,
        spend_usd=spend_usd,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        latency_ms=latency_ms,
        retries=retries,
        accepted_quality=accepted_quality,
        rework_required=rework_required,
    )


def test_telemetry_event_validation_and_to_dict() -> None:
    evt = _make_event(spend_usd=0.0125, accepted_quality=0.92)
    assert evt.total_tokens == 150
    payload = evt.to_dict()
    assert payload["total_tokens"] == 150
    assert payload["spend_usd"] == 0.0125
    assert payload["accepted_quality"] == 0.92

    with pytest.raises(ValueError):
        _make_event(event_id=" ")
    with pytest.raises(ValueError):
        _make_event(spend_usd=-0.1)
    with pytest.raises(ValueError):
        _make_event(accepted_quality=1.5)


def test_store_record_quality_and_rework() -> None:
    store = CostQualityTelemetryStore()
    evt = _make_event(event_id="evt-1")
    store.record(evt)

    with pytest.raises(ValueError):
        store.record(evt)

    updated_q = store.record_quality("evt-1", 0.85)
    assert updated_q.accepted_quality == 0.85

    updated_r = store.record_rework("evt-1", reason="failed lint")
    assert updated_r.rework_required is True
    assert updated_r.rework_reason == "failed lint"

    with pytest.raises(KeyError):
        store.record_rework("missing")
    with pytest.raises(ValueError):
        store.record_quality("evt-1", -0.2)


def test_summarize_events_and_by_provider() -> None:
    empty = summarize_events([])
    assert empty.total_events == 0
    assert empty.avg_accepted_quality is None
    assert empty.rework_rate == 0.0

    store = CostQualityTelemetryStore()
    store.record(
        _make_event(
            event_id="e1",
            provider="ollama",
            spend_usd=0.0,
            input_tokens=100,
            output_tokens=50,
            latency_ms=100.0,
            retries=0,
            accepted_quality=0.9,
            rework_required=False,
        )
    )
    store.record(
        _make_event(
            event_id="e2",
            provider="ollama",
            spend_usd=0.0,
            input_tokens=200,
            output_tokens=100,
            latency_ms=300.0,
            retries=1,
            accepted_quality=0.7,
            rework_required=True,
        )
    )
    store.record(
        _make_event(
            event_id="e3",
            provider="gemini",
            spend_usd=0.05,
            input_tokens=500,
            output_tokens=250,
            latency_ms=200.0,
            retries=0,
            accepted_quality=1.0,
            rework_required=False,
        )
    )

    overall = store.summarize()
    assert overall.total_events == 3
    assert overall.total_spend_usd == pytest.approx(0.05)
    assert overall.total_tokens == 1200
    assert overall.avg_latency_ms == pytest.approx(200.0)
    assert overall.p95_latency_ms == pytest.approx(300.0)
    assert overall.total_retries == 1
    assert overall.avg_accepted_quality == pytest.approx((0.9 + 0.7 + 1.0) / 3)
    assert overall.rework_count == 1
    assert overall.rework_rate == pytest.approx(1 / 3)

    by_provider = store.summarize_by_provider()
    assert set(by_provider.keys()) == {"ollama", "gemini"}
    assert by_provider["ollama"].total_events == 2
    assert by_provider["ollama"].rework_rate == pytest.approx(0.5)
    assert by_provider["gemini"].total_spend_usd == pytest.approx(0.05)
