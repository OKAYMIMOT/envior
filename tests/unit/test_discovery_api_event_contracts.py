"""PR 0.4 contract tests for API, event, and ENVIOR integration schemas."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from packages.discovery_contracts import (
    SCHEMA_VERSION,
    APIError,
    APIErrorCode,
    AsyncJobRecord,
    AuthScope,
    DeliveryGuarantee,
    EnviorRequest,
    EnviorResponse,
    EnviorTaskType,
    EventEnvelope,
    JobStatus,
    RequestContext,
    generate_event_schemas,
    generate_openapi_schema,
    is_schema_compatible,
)

SCHEMAS_DIR = Path(__file__).resolve().parents[2] / "packages" / "discovery_contracts" / "schemas"


def test_api_conventions_auth_scopes_and_async_job_contract() -> None:
    ctx = RequestContext(
        idempotency_key="idem-job-2026-0001",
        actor_id="service:evidence-ingestor",
        scopes=[AuthScope.INGEST, AuthScope.WRITE],
    )
    job = AsyncJobRecord(
        job_type="ingest_public_dataset",
        idempotency_key=ctx.idempotency_key,
        status=JobStatus.RUNNING,
    )
    err = APIError(
        code=APIErrorCode.RATE_LIMITED,
        message="Upstream rate limit exceeded; retry with backoff.",
        retryable=True,
        trace_id=ctx.trace_id,
    )

    assert job.schema_version == SCHEMA_VERSION
    assert job.status == JobStatus.RUNNING
    assert err.retryable is True
    assert err.trace_id == ctx.trace_id


def test_event_envelope_producer_consumer_roundtrip() -> None:
    produced = EventEnvelope(
        event_type="evidence.item.created",
        producer="discovery.evidence",
        idempotency_key="idem-evt-2026-0001",
        delivery_guarantee=DeliveryGuarantee.AT_LEAST_ONCE,
        payload={"evidence_id": "ev-123", "quality_score": 0.91},
    )
    wire_json = produced.model_dump_json()
    consumed = EventEnvelope.model_validate_json(wire_json)

    assert consumed.event_id == produced.event_id
    assert consumed.event_type == "evidence.item.created"
    assert consumed.delivery_guarantee == DeliveryGuarantee.AT_LEAST_ONCE
    assert consumed.payload["evidence_id"] == "ev-123"


def test_envior_request_response_integration_contract() -> None:
    req = EnviorRequest(
        idempotency_key="idem-envior-2026-0001",
        task_type=EnviorTaskType.CAPABILITY_LOOKUP,
        requester_service="discovery.foundry_bridge",
        required_scopes=[AuthScope.READ, AuthScope.EXPERIMENT_RUN],
        parameters={"query": "pydantic contract validation"},
    )
    resp = EnviorResponse(
        request_id=req.request_id,
        status=JobStatus.SUCCEEDED,
        capability_refs=["cap:discovery-contracts@1.0.0"],
        artifacts=["schemas/openapi.json"],
        output={"matched": 1},
    )

    roundtrip = EnviorResponse.model_validate_json(resp.model_dump_json())
    assert roundtrip.request_id == req.request_id
    assert roundtrip.status == JobStatus.SUCCEEDED
    assert roundtrip.capability_refs == ["cap:discovery-contracts@1.0.0"]


def test_rejects_incompatible_schemas_and_unknown_fields() -> None:
    # Reject incompatible major schema version
    with pytest.raises(ValidationError):
        EventEnvelope(
            schema_version="2.0.0",
            event_type="evidence.item.created",
            producer="discovery.evidence",
            idempotency_key="idem-evt-2026-0002",
        )

    # Reject unknown/extra fields (strict consumer contract)
    with pytest.raises(ValidationError):
        EventEnvelope.model_validate(
            {
                "event_type": "evidence.item.created",
                "producer": "discovery.evidence",
                "idempotency_key": "idem-evt-2026-0003",
                "unexpected_breaking_field": True,
            }
        )

    # Reject malformed event_type naming convention
    with pytest.raises(ValidationError):
        EventEnvelope(
            event_type="InvalidEventName",
            producer="discovery.evidence",
            idempotency_key="idem-evt-2026-0004",
        )

    # Reject invalid auth scope in ENVIOR request
    with pytest.raises(ValidationError):
        EnviorRequest.model_validate(
            {
                "idempotency_key": "idem-envior-2026-0002",
                "task_type": "capability_lookup",
                "requester_service": "discovery.core",
                "required_scopes": ["invalid:scope"],
            }
        )

    assert is_schema_compatible("1.2.0", "1.0.0") is True
    assert is_schema_compatible("1.0.0", "1.2.0") is False
    assert is_schema_compatible("2.0.0", "1.0.0") is False


def test_generated_openapi_and_event_schemas_match_committed_files() -> None:
    openapi_path = SCHEMAS_DIR / "openapi.json"
    events_path = SCHEMAS_DIR / "events.schema.json"

    assert openapi_path.is_file()
    assert events_path.is_file()

    committed_openapi = json.loads(openapi_path.read_text(encoding="utf-8"))
    committed_events = json.loads(events_path.read_text(encoding="utf-8"))

    assert committed_openapi == generate_openapi_schema()
    assert committed_events == generate_event_schemas()
    assert committed_openapi["openapi"] == "3.1.0"
    assert "/api/v1/integrations/envior/requests" in committed_openapi["paths"]
    assert "EventEnvelope" in committed_events["definitions"]
    assert "EnviorRequest" in committed_events["definitions"]
    assert "EnviorResponse" in committed_events["definitions"]
