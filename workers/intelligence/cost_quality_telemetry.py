"""PR 20.7: Cost and quality telemetry — track spend, tokens, latency, retries, accepted output quality, and downstream rework."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any


@dataclass(frozen=True)
class TelemetryEvent:
    """A single model-execution telemetry record."""

    event_id: str
    task_id: str
    project_id: str
    provider: str
    model_id: str
    spend_usd: float
    input_tokens: int
    output_tokens: int
    latency_ms: float
    retries: int = 0
    accepted_quality: float | None = None
    rework_required: bool = False
    rework_reason: str | None = None
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name, val in (
            ("event_id", self.event_id),
            ("task_id", self.task_id),
            ("project_id", self.project_id),
            ("provider", self.provider),
            ("model_id", self.model_id),
        ):
            if not val or not val.strip():
                raise ValueError(f"{name} must be non-empty.")

        if self.spend_usd < 0:
            raise ValueError("spend_usd must be non-negative.")
        if self.input_tokens < 0:
            raise ValueError("input_tokens must be non-negative.")
        if self.output_tokens < 0:
            raise ValueError("output_tokens must be non-negative.")
        if self.latency_ms < 0:
            raise ValueError("latency_ms must be non-negative.")
        if self.retries < 0:
            raise ValueError("retries must be non-negative.")
        if self.accepted_quality is not None and not (0.0 <= self.accepted_quality <= 1.0):
            raise ValueError("accepted_quality must be between 0.0 and 1.0.")

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "task_id": self.task_id,
            "project_id": self.project_id,
            "provider": self.provider,
            "model_id": self.model_id,
            "spend_usd": round(self.spend_usd, 6),
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
            "latency_ms": round(self.latency_ms, 2),
            "retries": self.retries,
            "accepted_quality": (
                round(self.accepted_quality, 4) if self.accepted_quality is not None else None
            ),
            "rework_required": self.rework_required,
            "rework_reason": self.rework_reason,
            "timestamp": self.timestamp.isoformat(),
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True)
class TelemetrySummary:
    """Aggregated cost and quality telemetry metrics."""

    total_events: int
    total_spend_usd: float
    total_input_tokens: int
    total_output_tokens: int
    total_tokens: int
    avg_latency_ms: float
    p95_latency_ms: float
    total_retries: int
    avg_accepted_quality: float | None
    rework_count: int
    rework_rate: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_events": self.total_events,
            "total_spend_usd": round(self.total_spend_usd, 6),
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
            "total_tokens": self.total_tokens,
            "avg_latency_ms": round(self.avg_latency_ms, 2),
            "p95_latency_ms": round(self.p95_latency_ms, 2),
            "total_retries": self.total_retries,
            "avg_accepted_quality": (
                round(self.avg_accepted_quality, 4)
                if self.avg_accepted_quality is not None
                else None
            ),
            "rework_count": self.rework_count,
            "rework_rate": round(self.rework_rate, 4),
        }


def _percentile(values: Sequence[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return float(ordered[idx])


def summarize_events(events: Sequence[TelemetryEvent]) -> TelemetrySummary:
    """Compute a TelemetrySummary over a sequence of TelemetryEvent records."""
    if not events:
        return TelemetrySummary(
            total_events=0,
            total_spend_usd=0.0,
            total_input_tokens=0,
            total_output_tokens=0,
            total_tokens=0,
            avg_latency_ms=0.0,
            p95_latency_ms=0.0,
            total_retries=0,
            avg_accepted_quality=None,
            rework_count=0,
            rework_rate=0.0,
        )

    total_events = len(events)
    total_spend = sum(e.spend_usd for e in events)
    total_in = sum(e.input_tokens for e in events)
    total_out = sum(e.output_tokens for e in events)
    latencies = [e.latency_ms for e in events]
    total_retries = sum(e.retries for e in events)
    qualities = [e.accepted_quality for e in events if e.accepted_quality is not None]
    rework_count = sum(1 for e in events if e.rework_required)

    return TelemetrySummary(
        total_events=total_events,
        total_spend_usd=total_spend,
        total_input_tokens=total_in,
        total_output_tokens=total_out,
        total_tokens=total_in + total_out,
        avg_latency_ms=sum(latencies) / total_events,
        p95_latency_ms=_percentile(latencies, 95.0),
        total_retries=total_retries,
        avg_accepted_quality=(sum(qualities) / len(qualities)) if qualities else None,
        rework_count=rework_count,
        rework_rate=rework_count / total_events,
    )


class CostQualityTelemetryStore:
    """In-memory store for tracking cost, latency, retries, quality, and downstream rework."""

    def __init__(self) -> None:
        self._events: list[TelemetryEvent] = []
        self._index: dict[str, int] = {}

    def record(self, event: TelemetryEvent) -> TelemetryEvent:
        if event.event_id in self._index:
            raise ValueError(f"Duplicate event_id: {event.event_id}")
        self._index[event.event_id] = len(self._events)
        self._events.append(event)
        return event

    def get(self, event_id: str) -> TelemetryEvent | None:
        idx = self._index.get(event_id)
        if idx is None:
            return None
        return self._events[idx]

    def record_quality(self, event_id: str, quality: float) -> TelemetryEvent:
        if not (0.0 <= quality <= 1.0):
            raise ValueError("quality must be between 0.0 and 1.0.")
        idx = self._index.get(event_id)
        if idx is None:
            raise KeyError(f"Unknown event_id: {event_id}")
        updated = replace(self._events[idx], accepted_quality=quality)
        self._events[idx] = updated
        return updated

    def record_rework(self, event_id: str, reason: str | None = None) -> TelemetryEvent:
        idx = self._index.get(event_id)
        if idx is None:
            raise KeyError(f"Unknown event_id: {event_id}")
        updated = replace(self._events[idx], rework_required=True, rework_reason=reason)
        self._events[idx] = updated
        return updated

    def list_events(
        self,
        *,
        project_id: str | None = None,
        provider: str | None = None,
        model_id: str | None = None,
        task_id: str | None = None,
    ) -> list[TelemetryEvent]:
        return [
            e
            for e in self._events
            if (project_id is None or e.project_id == project_id)
            and (provider is None or e.provider == provider)
            and (model_id is None or e.model_id == model_id)
            and (task_id is None or e.task_id == task_id)
        ]

    def summarize(
        self,
        *,
        project_id: str | None = None,
        provider: str | None = None,
        model_id: str | None = None,
        task_id: str | None = None,
    ) -> TelemetrySummary:
        filtered = self.list_events(
            project_id=project_id,
            provider=provider,
            model_id=model_id,
            task_id=task_id,
        )
        return summarize_events(filtered)

    def summarize_by_provider(
        self, *, project_id: str | None = None
    ) -> dict[str, TelemetrySummary]:
        events = self.list_events(project_id=project_id)
        grouped: dict[str, list[TelemetryEvent]] = {}
        for event in events:
            grouped.setdefault(event.provider, []).append(event)
        return {provider: summarize_events(items) for provider, items in grouped.items()}
