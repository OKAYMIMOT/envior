"""PR 10.6: Model response ingestion — sanitize, parse, hash provenance, and emit telemetry."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from workers.intelligence.cost_quality_telemetry import TelemetryEvent
from workers.intelligence.model_gateway import redact_secrets

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.IGNORECASE)


def _compute_provenance_hash(
    task_id: str,
    project_id: str,
    provider: str,
    model_id: str,
    sanitized_text: str,
) -> str:
    payload = json.dumps(
        {
            "task_id": task_id,
            "project_id": project_id,
            "provider": provider,
            "model_id": model_id,
            "sanitized_text": sanitized_text,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def extract_structured_payload(text: str) -> dict[str, Any] | list[Any] | None:
    """Best-effort extraction of a JSON object or array from model output."""
    stripped = text.strip()
    if not stripped:
        return None

    candidates = [stripped]
    match = _JSON_FENCE_RE.search(stripped)
    if match:
        candidates.insert(0, match.group(1).strip())

    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, (dict, list)):
                return parsed
        except json.JSONDecodeError:
            continue
    return None


@dataclass(frozen=True)
class IngestedModelResponse:
    """Normalized, secret-redacted model response with SHA-256 provenance."""

    response_id: str
    task_id: str
    project_id: str
    provider: str
    model_id: str
    raw_text: str
    sanitized_text: str
    structured_payload: dict[str, Any] | list[Any] | None
    provenance_hash: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0
    spend_usd: float = 0.0
    ingested_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name, val in (
            ("response_id", self.response_id),
            ("task_id", self.task_id),
            ("project_id", self.project_id),
            ("provider", self.provider),
            ("model_id", self.model_id),
        ):
            if not val or not val.strip():
                raise ValueError(f"{name} must be non-empty.")
        if self.input_tokens < 0:
            raise ValueError("input_tokens must be non-negative.")
        if self.output_tokens < 0:
            raise ValueError("output_tokens must be non-negative.")
        if self.latency_ms < 0:
            raise ValueError("latency_ms must be non-negative.")
        if self.spend_usd < 0:
            raise ValueError("spend_usd must be non-negative.")


def ingest_model_response(
    *,
    response_id: str,
    task_id: str,
    project_id: str,
    provider: str,
    model_id: str,
    raw_text: str,
    input_tokens: int = 0,
    output_tokens: int = 0,
    latency_ms: float = 0.0,
    spend_usd: float = 0.0,
    parse_json: bool = True,
    metadata: dict[str, Any] | None = None,
) -> IngestedModelResponse:
    """Sanitize a raw model response, extract optional JSON, and compute provenance."""
    sanitized = redact_secrets(raw_text)
    structured = extract_structured_payload(sanitized) if parse_json else None
    provenance = _compute_provenance_hash(
        task_id=task_id,
        project_id=project_id,
        provider=provider,
        model_id=model_id,
        sanitized_text=sanitized,
    )
    return IngestedModelResponse(
        response_id=response_id,
        task_id=task_id,
        project_id=project_id,
        provider=provider,
        model_id=model_id,
        raw_text=raw_text,
        sanitized_text=sanitized,
        structured_payload=structured,
        provenance_hash=provenance,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        latency_ms=latency_ms,
        spend_usd=spend_usd,
        metadata=dict(metadata or {}),
    )


def to_telemetry_event(
    response: IngestedModelResponse,
    *,
    retries: int = 0,
    accepted_quality: float | None = None,
) -> TelemetryEvent:
    """Convert an IngestedModelResponse into a TelemetryEvent."""
    return TelemetryEvent(
        event_id=f"tel-{response.response_id}",
        task_id=response.task_id,
        project_id=response.project_id,
        provider=response.provider,
        model_id=response.model_id,
        spend_usd=response.spend_usd,
        input_tokens=response.input_tokens,
        output_tokens=response.output_tokens,
        latency_ms=response.latency_ms,
        retries=retries,
        accepted_quality=accepted_quality,
        metadata={"provenance_hash": response.provenance_hash, **response.metadata},
    )


class ModelResponseStore:
    """In-memory store for ingested model responses with provenance deduplication."""

    def __init__(self) -> None:
        self._by_id: dict[str, IngestedModelResponse] = {}
        self._by_provenance: dict[str, str] = {}

    def record(
        self, response: IngestedModelResponse, *, deduplicate: bool = True
    ) -> IngestedModelResponse:
        if deduplicate and response.provenance_hash in self._by_provenance:
            existing_id = self._by_provenance[response.provenance_hash]
            return self._by_id[existing_id]
        self._by_id[response.response_id] = response
        self._by_provenance[response.provenance_hash] = response.response_id
        return response

    def get(self, response_id: str) -> IngestedModelResponse | None:
        return self._by_id.get(response_id)

    def list_by_task(self, task_id: str) -> list[IngestedModelResponse]:
        return [r for r in self._by_id.values() if r.task_id == task_id]

    def list_by_project(self, project_id: str) -> list[IngestedModelResponse]:
        return [r for r in self._by_id.values() if r.project_id == project_id]
