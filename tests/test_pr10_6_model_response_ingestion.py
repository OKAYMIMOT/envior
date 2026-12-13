"""Tests for PR 10.6 — Model response ingestion."""

from __future__ import annotations

import pytest

from workers.intelligence.model_response_ingestion import (
    ModelResponseStore,
    extract_structured_payload,
    ingest_model_response,
    to_telemetry_event,
)


def test_ingest_redacts_secrets_and_computes_deterministic_provenance() -> None:
    raw = "Result using key sk-1234567890abcdefghijklmno and token ghp_1234567890abcdefghij"
    r1 = ingest_model_response(
        response_id="resp-1",
        task_id="task-1",
        project_id="proj-1",
        provider="ollama",
        model_id="qwen2.5-coder:7b",
        raw_text=raw,
        input_tokens=100,
        output_tokens=50,
        latency_ms=120.5,
        spend_usd=0.0,
    )
    r2 = ingest_model_response(
        response_id="resp-2",
        task_id="task-1",
        project_id="proj-1",
        provider="ollama",
        model_id="qwen2.5-coder:7b",
        raw_text=raw,
    )

    assert "sk-" not in r1.sanitized_text
    assert "ghp_" not in r1.sanitized_text
    assert "[REDACTED]" in r1.sanitized_text
    assert len(r1.provenance_hash) == 64
    assert r1.provenance_hash == r2.provenance_hash


def test_extract_structured_payload_supports_raw_and_fenced_json() -> None:
    raw_json = '{"status": "ok", "count": 2}'
    assert extract_structured_payload(raw_json) == {"status": "ok", "count": 2}
    fenced = "Here is the output:\n```json\n[1, 2, 3]\n```\n"
    assert extract_structured_payload(fenced) == [1, 2, 3]
    assert extract_structured_payload("plain text response") is None
    assert extract_structured_payload("   ") is None


def test_ingest_validation_rejects_empty_ids_and_negative_metrics() -> None:
    with pytest.raises(ValueError, match="response_id"):
        ingest_model_response(
            response_id=" ",
            task_id="t1",
            project_id="p1",
            provider="ollama",
            model_id="qwen2.5-coder:7b",
            raw_text="ok",
        )

    with pytest.raises(ValueError, match="latency_ms"):
        ingest_model_response(
            response_id="r1",
            task_id="t1",
            project_id="p1",
            provider="ollama",
            model_id="qwen2.5-coder:7b",
            raw_text="ok",
            latency_ms=-1.0,
        )


def test_to_telemetry_event_and_store_deduplication() -> None:
    r1 = ingest_model_response(
        response_id="resp-10",
        task_id="task-a",
        project_id="proj-x",
        provider="ollama",
        model_id="qwen2.5-coder:7b",
        raw_text='```json\n{"ok": true}\n```',
        input_tokens=40,
        output_tokens=10,
        latency_ms=55.0,
        spend_usd=0.0,
    )
    r2 = ingest_model_response(
        response_id="resp-11",
        task_id="task-a",
        project_id="proj-x",
        provider="ollama",
        model_id="qwen2.5-coder:7b",
        raw_text='```json\n{"ok": true}\n```',
    )

    event = to_telemetry_event(r1, retries=1, accepted_quality=0.95)
    assert event.event_id == "tel-resp-10"
    assert event.retries == 1
    assert event.accepted_quality == 0.95
    assert event.metadata["provenance_hash"] == r1.provenance_hash

    store = ModelResponseStore()
    stored1 = store.record(r1)
    stored2 = store.record(r2, deduplicate=True)
    assert stored1.response_id == "resp-10"
    assert stored2.response_id == "resp-10"
    assert len(store.list_by_task("task-a")) == 1
    assert len(store.list_by_project("proj-x")) == 1
