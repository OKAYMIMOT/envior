"""API, event, and ENVIOR integration contracts for Discovery Network (PR 0.4)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from packages.discovery_contracts.models import SCHEMA_VERSION

API_VERSION = "v1"
CONTRACT_MAJOR_VERSION = int(SCHEMA_VERSION.split(".")[0])


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return str(uuid.uuid4())


def _validate_semver_major(version: str) -> str:
    parts = version.split(".")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        raise ValueError(f"Invalid semantic version: {version!r}")
    if int(parts[0]) != CONTRACT_MAJOR_VERSION:
        raise ValueError(
            f"Incompatible schema major version {parts[0]}; expected {CONTRACT_MAJOR_VERSION}.x.x"
        )
    return version


def is_schema_compatible(producer_version: str, consumer_version: str) -> bool:
    """Return True if producer and consumer share major semver and producer >= consumer."""
    p_parts = producer_version.split(".")
    c_parts = consumer_version.split(".")
    if len(p_parts) != 3 or len(c_parts) != 3:
        return False
    if not (all(p.isdigit() for p in p_parts) and all(c.isdigit() for c in c_parts)):
        return False
    p_major, p_minor, _ = (int(x) for x in p_parts)
    c_major, c_minor, _ = (int(x) for x in c_parts)
    return p_major == c_major and p_minor >= c_minor


class AuthScope(StrEnum):
    READ = "discovery:read"
    WRITE = "discovery:write"
    INGEST = "discovery:ingest"
    EXPERIMENT_RUN = "discovery:experiment:run"
    APPROVE = "discovery:approve"
    ADMIN = "discovery:admin"


class APIErrorCode(StrEnum):
    INVALID_REQUEST = "invalid_request"
    UNAUTHORIZED = "unauthorized"
    FORBIDDEN = "forbidden"
    NOT_FOUND = "not_found"
    CONFLICT = "conflict"
    IDEMPOTENCY_MISMATCH = "idempotency_mismatch"
    RATE_LIMITED = "rate_limited"
    INTERNAL_ERROR = "internal_error"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class DeliveryGuarantee(StrEnum):
    AT_LEAST_ONCE = "at_least_once"
    AT_MOST_ONCE = "at_most_once"


class EnviorTaskType(StrEnum):
    CAPABILITY_LOOKUP = "capability_lookup"
    COMPOSE_BLUEPRINT = "compose_blueprint"
    RUN_POC_LAB = "run_poc_lab"
    REGISTER_AND_ANALYZE = "register_and_analyze"


class APIError(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = SCHEMA_VERSION
    code: APIErrorCode
    message: str = Field(min_length=3)
    retryable: bool = False
    trace_id: str = Field(default_factory=_new_id)
    details: dict[str, Any] = Field(default_factory=dict)

    @field_validator("schema_version")
    @classmethod
    def _check_version(cls, value: str) -> str:
        return _validate_semver_major(value)


class RequestContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trace_id: str = Field(default_factory=_new_id, min_length=8)
    idempotency_key: str = Field(min_length=8, max_length=128)
    actor_id: str = Field(min_length=2)
    scopes: list[AuthScope] = Field(min_length=1)


class AsyncJobRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = SCHEMA_VERSION
    job_id: str = Field(default_factory=_new_id)
    job_type: str = Field(min_length=3)
    status: JobStatus = JobStatus.QUEUED
    idempotency_key: str = Field(min_length=8, max_length=128)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)
    result: dict[str, Any] | None = None
    error: APIError | None = None

    @field_validator("schema_version")
    @classmethod
    def _check_version(cls, value: str) -> str:
        return _validate_semver_major(value)


class EventEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = SCHEMA_VERSION
    event_id: str = Field(default_factory=_new_id)
    event_type: str = Field(min_length=3, pattern=r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
    producer: str = Field(min_length=2)
    occurred_at: datetime = Field(default_factory=_utcnow)
    correlation_id: str = Field(default_factory=_new_id)
    idempotency_key: str = Field(min_length=8, max_length=128)
    delivery_guarantee: DeliveryGuarantee = DeliveryGuarantee.AT_LEAST_ONCE
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("schema_version")
    @classmethod
    def _check_version(cls, value: str) -> str:
        return _validate_semver_major(value)


class EnviorRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = SCHEMA_VERSION
    request_id: str = Field(default_factory=_new_id)
    idempotency_key: str = Field(min_length=8, max_length=128)
    task_type: EnviorTaskType
    requester_service: str = Field(min_length=2)
    required_scopes: list[AuthScope] = Field(min_length=1)
    parameters: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=_utcnow)

    @field_validator("schema_version")
    @classmethod
    def _check_version(cls, value: str) -> str:
        return _validate_semver_major(value)


class EnviorResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = SCHEMA_VERSION
    request_id: str = Field(min_length=1)
    status: JobStatus
    job_id: str | None = None
    capability_refs: list[str] = Field(default_factory=list)
    artifacts: list[str] = Field(default_factory=list)
    output: dict[str, Any] = Field(default_factory=dict)
    error: APIError | None = None
    completed_at: datetime | None = None

    @field_validator("schema_version")
    @classmethod
    def _check_version(cls, value: str) -> str:
        return _validate_semver_major(value)


def generate_event_schemas() -> dict[str, Any]:
    """Generate canonical JSON schemas for event and integration contracts."""
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "DiscoveryNetworkEventAndIntegrationSchemas",
        "version": SCHEMA_VERSION,
        "definitions": {
            "APIError": APIError.model_json_schema(),
            "RequestContext": RequestContext.model_json_schema(),
            "AsyncJobRecord": AsyncJobRecord.model_json_schema(),
            "EventEnvelope": EventEnvelope.model_json_schema(),
            "EnviorRequest": EnviorRequest.model_json_schema(),
            "EnviorResponse": EnviorResponse.model_json_schema(),
        },
    }


def generate_openapi_schema() -> dict[str, Any]:
    """Generate canonical OpenAPI 3.1.0 specification for Discovery Network API & ENVIOR bridge."""
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "Discovery Network API & ENVIOR Integration Contract",
            "version": SCHEMA_VERSION,
        },
        "paths": {
            f"/api/{API_VERSION}/jobs/{{job_id}}": {
                "get": {
                    "operationId": "getAsyncJob",
                    "summary": "Retrieve async job status",
                    "responses": {
                        "200": {
                            "description": "Async job record",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/AsyncJobRecord"}
                                }
                            },
                        },
                        "404": {
                            "description": "Job not found",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/APIError"}
                                }
                            },
                        },
                    },
                }
            },
            f"/api/{API_VERSION}/events": {
                "post": {
                    "operationId": "publishEvent",
                    "summary": "Publish a versioned Discovery Network event envelope",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/EventEnvelope"}
                            }
                        },
                    },
                    "responses": {
                        "202": {"description": "Event accepted"},
                        "400": {
                            "description": "Invalid event envelope",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/APIError"}
                                }
                            },
                        },
                    },
                }
            },
            f"/api/{API_VERSION}/integrations/envior/requests": {
                "post": {
                    "operationId": "submitEnviorRequest",
                    "summary": "Submit an idempotent integration request to ENVIOR",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/EnviorRequest"}
                            }
                        },
                    },
                    "responses": {
                        "200": {
                            "description": "ENVIOR integration response",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/EnviorResponse"}
                                }
                            },
                        },
                        "400": {
                            "description": "Invalid request",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/APIError"}
                                }
                            },
                        },
                    },
                }
            },
        },
        "components": {
            "schemas": {
                "APIError": APIError.model_json_schema(),
                "RequestContext": RequestContext.model_json_schema(),
                "AsyncJobRecord": AsyncJobRecord.model_json_schema(),
                "EventEnvelope": EventEnvelope.model_json_schema(),
                "EnviorRequest": EnviorRequest.model_json_schema(),
                "EnviorResponse": EnviorResponse.model_json_schema(),
            }
        },
    }
