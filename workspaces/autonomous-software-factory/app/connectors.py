"""PR 2.1 — Live connector framework & signal ingestion normalizers.

Provides a pluggable connector registry that normalizes external records
(GitHub Actions CI runs, runtime telemetry, generic webhooks) into canonical
`Signal` domain models, plus deterministic synthetic fallback fixtures for
offline testing.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import UTC, datetime
from typing import Any

from app.models import Signal
from app.store import PersistentStore, compute_content_hash

SYNTHETIC_EPOCH = datetime(2026, 1, 15, 12, 0, 0, tzinfo=UTC)


def _parse_observed_at(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
        except ValueError:
            pass
    return datetime.now(UTC)


class BaseConnector(ABC):
    """Abstract base connector for normalizing external records into Signals."""

    name: str = "base"

    @abstractmethod
    def normalize(self, raw: dict[str, Any], tenant_id: str) -> Signal:
        """Convert a raw external record into a canonical Signal."""

    @abstractmethod
    def synthetic_fixtures(self, tenant_id: str) -> list[dict[str, Any]]:
        """Return deterministic raw records for offline fallback testing."""


class GitHubActionsConnector(BaseConnector):
    """Normalizes GitHub Actions workflow run payloads."""

    name = "github_actions"

    def normalize(self, raw: dict[str, Any], tenant_id: str) -> Signal:
        conclusion = str(raw.get("conclusion", "unknown")).lower()
        status = str(raw.get("status", "completed")).lower()
        signal_type = (
            "ci_failure"
            if conclusion in {"failure", "timed_out", "cancelled"}
            else "ci_run"
        )
        payload = {
            "repo": str(raw.get("repo", "unknown/repo")),
            "workflow": str(raw.get("workflow", "ci")),
            "branch": str(raw.get("branch", "main")),
            "commit_sha": str(raw.get("commit_sha", "0000000")),
            "status": status,
            "conclusion": conclusion,
            "duration_ms": int(raw.get("duration_ms", 0)),
        }
        return Signal(
            tenant_id=tenant_id,
            source=self.name,
            signal_type=signal_type,
            payload=payload,
            observed_at=_parse_observed_at(raw.get("observed_at")),
            content_hash=compute_content_hash(payload),
        )

    def synthetic_fixtures(self, tenant_id: str) -> list[dict[str, Any]]:
        return [
            {
                "repo": "envior/autonomous-software-factory",
                "workflow": "build-and-test",
                "branch": "main",
                "commit_sha": "a1b2c3d",
                "status": "completed",
                "conclusion": "failure",
                "duration_ms": 48200,
                "observed_at": SYNTHETIC_EPOCH.isoformat(),
            },
            {
                "repo": "envior/autonomous-software-factory",
                "workflow": "security-scan",
                "branch": "main",
                "commit_sha": "e4f5g6h",
                "status": "completed",
                "conclusion": "success",
                "duration_ms": 12400,
                "observed_at": SYNTHETIC_EPOCH.isoformat(),
            },
        ]


class TelemetryConnector(BaseConnector):
    """Normalizes service/pipeline telemetry and drift metrics."""

    name = "telemetry"

    def normalize(self, raw: dict[str, Any], tenant_id: str) -> Signal:
        metric = str(raw.get("metric", "latency_ms"))
        value = float(raw.get("value", 0.0))
        threshold = float(raw.get("threshold", 0.0))
        breached = threshold > 0 and value > threshold
        signal_type = "metric_drift" if breached else "metric_sample"
        payload = {
            "service": str(raw.get("service", "autonomous-software-factory")),
            "metric": metric,
            "value": value,
            "threshold": threshold,
            "breached": breached,
        }
        return Signal(
            tenant_id=tenant_id,
            source=self.name,
            signal_type=signal_type,
            payload=payload,
            observed_at=_parse_observed_at(raw.get("observed_at")),
            content_hash=compute_content_hash(payload),
        )

    def synthetic_fixtures(self, tenant_id: str) -> list[dict[str, Any]]:
        return [
            {
                "service": "autonomous-software-factory",
                "metric": "p99_latency_ms",
                "value": 850.0,
                "threshold": 500.0,
                "observed_at": SYNTHETIC_EPOCH.isoformat(),
            },
            {
                "service": "autonomous-software-factory",
                "metric": "error_rate_pct",
                "value": 0.4,
                "threshold": 1.0,
                "observed_at": SYNTHETIC_EPOCH.isoformat(),
            },
        ]


class GenericWebhookConnector(BaseConnector):
    """Fallback normalizer for generic external webhook records."""

    name = "webhook"

    def normalize(self, raw: dict[str, Any], tenant_id: str) -> Signal:
        signal_type = str(raw.get("signal_type") or raw.get("type") or "generic_event")
        source = str(raw.get("source") or self.name)
        raw_payload = raw.get("payload")
        if isinstance(raw_payload, dict):
            payload = dict(raw_payload)
        else:
            payload = {
                k: v
                for k, v in raw.items()
                if k not in {"signal_type", "type", "source", "observed_at"}
            }
        return Signal(
            tenant_id=tenant_id,
            source=source,
            signal_type=signal_type,
            payload=payload,
            observed_at=_parse_observed_at(raw.get("observed_at")),
            content_hash=compute_content_hash(payload),
        )

    def synthetic_fixtures(self, tenant_id: str) -> list[dict[str, Any]]:
        return [
            {
                "signal_type": "pipeline_obstruction",
                "payload": {
                    "stage": "verification",
                    "reason": "missing_artifact_checksum",
                    "tenant": tenant_id,
                },
                "observed_at": SYNTHETIC_EPOCH.isoformat(),
            }
        ]


class ConnectorRegistry:
    """Registry mapping connector source names to normalizer implementations."""

    def __init__(self) -> None:
        self._connectors: dict[str, BaseConnector] = {}
        self._fallback = GenericWebhookConnector()
        self.register(GitHubActionsConnector())
        self.register(TelemetryConnector())
        self.register(self._fallback)

    def register(self, connector: BaseConnector) -> None:
        self._connectors[connector.name] = connector

    def list_names(self) -> list[str]:
        return sorted(self._connectors.keys())

    def resolve(self, source: str) -> BaseConnector:
        return self._connectors.get(source, self._fallback)

    def normalize(self, source: str, raw: dict[str, Any], tenant_id: str) -> Signal:
        connector = self.resolve(source)
        signal = connector.normalize(raw, tenant_id=tenant_id)
        if connector is self._fallback and source and source != self._fallback.name:
            signal = signal.model_copy(update={"source": source})
        return signal

    def synthetic_signals(self, source: str, tenant_id: str) -> list[Signal]:
        connector = self.resolve(source)
        fixtures = connector.synthetic_fixtures(tenant_id=tenant_id)
        return [self.normalize(source, item, tenant_id=tenant_id) for item in fixtures]


def ingest_signals(
    store: PersistentStore,
    signals: list[Signal],
    *,
    actor: str = "connector",
) -> list[Signal]:
    """Persist normalized signals into the tenant-scoped store with content hashes."""
    persisted: list[Signal] = []
    for sig in signals:
        record = store.create_record(
            tenant_id=sig.tenant_id,
            entity_type="signal",
            payload={
                "source": sig.source,
                "signal_type": sig.signal_type,
                "payload": sig.payload,
                "observed_at": sig.observed_at.isoformat(),
            },
            record_id=sig.id,
            actor=actor,
        )
        persisted.append(sig.model_copy(update={"content_hash": record["content_hash"]}))
    return persisted
