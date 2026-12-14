"""Live connector framework & deterministic synthetic fallback fixtures.

Implements PR 2.1 for autonomous-clinical-trial-protoc:
- Normalizes external clinical trial records (EDC, eTMF, Central Lab, generic webhooks)
  into canonical `Signal` domain models.
- Provides deterministic synthetic fallback fixtures for offline testing and POC Lab runs.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import UTC, datetime
from typing import Any

from app.models import Signal


def _parse_observed_at(value: Any) -> datetime:
    """Parse an ISO-8601 timestamp or return a UTC datetime."""
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    if isinstance(value, str) and value.strip():
        raw = value.strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(raw)
            return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
        except ValueError:
            pass
    return datetime.now(UTC)


class BaseConnector(ABC):
    """Abstract base class for clinical trial signal connectors."""

    connector_id: str
    source_system: str
    description: str

    @abstractmethod
    def normalize(self, raw_record: dict[str, Any], tenant_id: str) -> Signal:
        """Normalize a raw external record into a canonical Signal."""

    @abstractmethod
    def fetch_synthetic_fixtures(
        self, tenant_id: str, trial_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Return deterministic synthetic raw records for offline testing."""

    def metadata(self) -> dict[str, str]:
        return {
            "connector_id": self.connector_id,
            "source_system": self.source_system,
            "description": self.description,
        }


class EDCConnector(BaseConnector):
    """Electronic Data Capture (e.g., Medidata Rave / Veeva EDC) visit & CRF connector."""

    connector_id = "edc"
    source_system = "edc_medidata"
    description = "Normalizes EDC subject visit windows, dosing logs, and CRF protocol events."

    def normalize(self, raw_record: dict[str, Any], tenant_id: str) -> Signal:
        trial_id = str(raw_record.get("trial_id") or raw_record.get("study_id") or "TRIAL-001")
        site_id = str(raw_record.get("site_id") or raw_record.get("site") or "site-001")
        protocol_version = str(raw_record.get("protocol_version") or "v1.0")
        signal_type = str(raw_record.get("signal_type") or raw_record.get("event_type") or "edc_visit_event")
        observed_at = _parse_observed_at(raw_record.get("observed_at") or raw_record.get("visit_date"))

        payload = {
            "subject_id": raw_record.get("subject_id", "SUBJ-UNKNOWN"),
            "visit_name": raw_record.get("visit_name", "Scheduled Visit"),
            "expected_day": raw_record.get("expected_day"),
            "actual_day": raw_record.get("actual_day"),
            "window_tolerance_days": raw_record.get("window_tolerance_days", 2),
            "dose_administered_mg": raw_record.get("dose_administered_mg"),
            "protocol_dose_mg": raw_record.get("protocol_dose_mg"),
            "raw_source": self.source_system,
        }
        for key, val in raw_record.items():
            if key not in {
                "id",
                "tenant_id",
                "trial_id",
                "study_id",
                "site_id",
                "site",
                "protocol_version",
                "signal_type",
                "event_type",
                "observed_at",
                "visit_date",
            } and key not in payload:
                payload[key] = val

        kwargs: dict[str, Any] = {
            "tenant_id": tenant_id,
            "source": self.source_system,
            "trial_id": trial_id,
            "site_id": site_id,
            "protocol_version": protocol_version,
            "signal_type": signal_type,
            "payload": payload,
            "observed_at": observed_at,
        }
        if raw_record.get("id"):
            kwargs["id"] = str(raw_record["id"])
        return Signal(**kwargs)

    def fetch_synthetic_fixtures(
        self, tenant_id: str, trial_id: str | None = None
    ) -> list[dict[str, Any]]:
        tid = trial_id or "NCT-2026-001"
        return [
            {
                "id": f"sig-edc-{tid.lower()}-001",
                "trial_id": tid,
                "site_id": "site-101",
                "protocol_version": "v2.1",
                "event_type": "visit_window_deviation",
                "subject_id": "SUBJ-101-004",
                "visit_name": "Week 4 Efficacy Assessment",
                "expected_day": 28,
                "actual_day": 35,
                "window_tolerance_days": 3,
                "dose_administered_mg": 50,
                "protocol_dose_mg": 50,
                "observed_at": "2026-01-15T10:00:00Z",
            },
            {
                "id": f"sig-edc-{tid.lower()}-002",
                "trial_id": tid,
                "site_id": "site-102",
                "protocol_version": "v2.1",
                "event_type": "dosing_compliance_check",
                "subject_id": "SUBJ-102-011",
                "visit_name": "Week 8 Dosing",
                "expected_day": 56,
                "actual_day": 56,
                "window_tolerance_days": 3,
                "dose_administered_mg": 75,
                "protocol_dose_mg": 50,
                "observed_at": "2026-01-16T14:30:00Z",
            },
        ]


class ETMFConnector(BaseConnector):
    """Electronic Trial Master File (e.g., Veeva Vault eTMF) regulatory document connector."""

    connector_id = "etmf"
    source_system = "etmf_veeva"
    description = "Normalizes eTMF informed consent, IRB approval, and delegation log events."

    def normalize(self, raw_record: dict[str, Any], tenant_id: str) -> Signal:
        trial_id = str(raw_record.get("trial_id") or raw_record.get("study_id") or "TRIAL-001")
        site_id = str(raw_record.get("site_id") or "site-001")
        protocol_version = str(raw_record.get("protocol_version") or "v1.0")
        signal_type = str(raw_record.get("signal_type") or raw_record.get("document_type") or "etmf_compliance_event")
        observed_at = _parse_observed_at(raw_record.get("observed_at") or raw_record.get("signed_at"))

        payload = {
            "document_id": raw_record.get("document_id", "DOC-UNKNOWN"),
            "consent_signed": raw_record.get("consent_signed"),
            "irb_approval_status": raw_record.get("irb_approval_status", "unknown"),
            "amendment_acknowledged": raw_record.get("amendment_acknowledged"),
            "raw_source": self.source_system,
        }
        for key, val in raw_record.items():
            if key not in {
                "id",
                "tenant_id",
                "trial_id",
                "study_id",
                "site_id",
                "protocol_version",
                "signal_type",
                "document_type",
                "observed_at",
                "signed_at",
            } and key not in payload:
                payload[key] = val

        kwargs: dict[str, Any] = {
            "tenant_id": tenant_id,
            "source": self.source_system,
            "trial_id": trial_id,
            "site_id": site_id,
            "protocol_version": protocol_version,
            "signal_type": signal_type,
            "payload": payload,
            "observed_at": observed_at,
        }
        if raw_record.get("id"):
            kwargs["id"] = str(raw_record["id"])
        return Signal(**kwargs)

    def fetch_synthetic_fixtures(
        self, tenant_id: str, trial_id: str | None = None
    ) -> list[dict[str, Any]]:
        tid = trial_id or "NCT-2026-001"
        return [
            {
                "id": f"sig-etmf-{tid.lower()}-001",
                "trial_id": tid,
                "site_id": "site-101",
                "protocol_version": "v2.0",
                "document_type": "informed_consent_audit",
                "document_id": "ICF-101-2026-09",
                "consent_signed": False,
                "irb_approval_status": "expired",
                "amendment_acknowledged": False,
                "observed_at": "2026-01-17T09:15:00Z",
            }
        ]


class LabFeedConnector(BaseConnector):
    """Central Lab / HL7 safety biomarker feed connector."""

    connector_id = "lab_feed"
    source_system = "central_lab_hl7"
    description = "Normalizes central laboratory safety panels and out-of-range biomarker alerts."

    def normalize(self, raw_record: dict[str, Any], tenant_id: str) -> Signal:
        trial_id = str(raw_record.get("trial_id") or raw_record.get("study_id") or "TRIAL-001")
        site_id = str(raw_record.get("site_id") or "site-001")
        protocol_version = str(raw_record.get("protocol_version") or "v1.0")
        signal_type = str(raw_record.get("signal_type") or "lab_safety_result")
        observed_at = _parse_observed_at(raw_record.get("observed_at") or raw_record.get("collected_at"))

        payload = {
            "specimen_id": raw_record.get("specimen_id", "SPEC-UNKNOWN"),
            "lab_test": raw_record.get("lab_test", "ALT"),
            "value": raw_record.get("value"),
            "unit": raw_record.get("unit", "U/L"),
            "reference_max": raw_record.get("reference_max"),
            "out_of_range": bool(raw_record.get("out_of_range", False)),
            "raw_source": self.source_system,
        }
        for key, val in raw_record.items():
            if key not in {
                "id",
                "tenant_id",
                "trial_id",
                "study_id",
                "site_id",
                "protocol_version",
                "signal_type",
                "observed_at",
                "collected_at",
            } and key not in payload:
                payload[key] = val

        kwargs: dict[str, Any] = {
            "tenant_id": tenant_id,
            "source": self.source_system,
            "trial_id": trial_id,
            "site_id": site_id,
            "protocol_version": protocol_version,
            "signal_type": signal_type,
            "payload": payload,
            "observed_at": observed_at,
        }
        if raw_record.get("id"):
            kwargs["id"] = str(raw_record["id"])
        return Signal(**kwargs)

    def fetch_synthetic_fixtures(
        self, tenant_id: str, trial_id: str | None = None
    ) -> list[dict[str, Any]]:
        tid = trial_id or "NCT-2026-001"
        return [
            {
                "id": f"sig-lab-{tid.lower()}-001",
                "trial_id": tid,
                "site_id": "site-103",
                "protocol_version": "v2.1",
                "signal_type": "lab_safety_threshold_breach",
                "specimen_id": "SPEC-103-8841",
                "lab_test": "ALT",
                "value": 185.0,
                "unit": "U/L",
                "reference_max": 55.0,
                "out_of_range": True,
                "observed_at": "2026-01-18T11:45:00Z",
            }
        ]


class GenericConnector(BaseConnector):
    """Generic external webhook connector for arbitrary clinical trial records."""

    connector_id = "generic"
    source_system = "external_webhook"
    description = "Normalizes generic external JSON records into canonical clinical trial signals."

    def normalize(self, raw_record: dict[str, Any], tenant_id: str) -> Signal:
        trial_id = str(raw_record.get("trial_id") or "TRIAL-001")
        site_id = str(raw_record.get("site_id") or "site-001")
        protocol_version = str(raw_record.get("protocol_version") or "v1.0")
        signal_type = str(raw_record.get("signal_type") or "protocol_event")
        observed_at = _parse_observed_at(raw_record.get("observed_at"))
        payload = dict(raw_record.get("payload") or raw_record)
        payload.setdefault("raw_source", self.source_system)

        kwargs: dict[str, Any] = {
            "tenant_id": tenant_id,
            "source": str(raw_record.get("source") or self.source_system),
            "trial_id": trial_id,
            "site_id": site_id,
            "protocol_version": protocol_version,
            "signal_type": signal_type,
            "payload": payload,
            "observed_at": observed_at,
        }
        if raw_record.get("id"):
            kwargs["id"] = str(raw_record["id"])
        return Signal(**kwargs)

    def fetch_synthetic_fixtures(
        self, tenant_id: str, trial_id: str | None = None
    ) -> list[dict[str, Any]]:
        tid = trial_id or "NCT-2026-001"
        return [
            {
                "id": f"sig-gen-{tid.lower()}-001",
                "trial_id": tid,
                "site_id": "site-100",
                "protocol_version": "v2.1",
                "signal_type": "protocol_event",
                "payload": {"note": "Deterministic offline synthetic clinical trial event"},
                "observed_at": "2026-01-19T08:00:00Z",
            }
        ]


class ConnectorRegistry:
    """Registry of live connectors with deterministic synthetic fallback support."""

    def __init__(self) -> None:
        self._connectors: dict[str, BaseConnector] = {}
        for connector in (
            EDCConnector(),
            ETMFConnector(),
            LabFeedConnector(),
            GenericConnector(),
        ):
            self.register(connector)

    def register(self, connector: BaseConnector) -> None:
        self._connectors[connector.connector_id] = connector

    def get(self, connector_id: str) -> BaseConnector:
        if connector_id not in self._connectors:
            raise KeyError(
                f"Unknown connector '{connector_id}'. Available: {sorted(self._connectors)}"
            )
        return self._connectors[connector_id]

    def list_connectors(self) -> list[dict[str, str]]:
        return [self._connectors[k].metadata() for k in sorted(self._connectors)]

    def normalize_records(
        self,
        connector_id: str,
        records: list[dict[str, Any]],
        tenant_id: str,
    ) -> list[Signal]:
        connector = self.get(connector_id)
        return [connector.normalize(rec, tenant_id=tenant_id) for rec in records]

    def ingest_with_fallback(
        self,
        connector_id: str,
        records: list[dict[str, Any]] | None,
        tenant_id: str,
        use_synthetic_fallback: bool = True,
        trial_id: str | None = None,
    ) -> tuple[list[Signal], bool]:
        """Normalize supplied records or fall back to deterministic synthetic fixtures."""
        connector = self.get(connector_id)
        if records:
            return ([connector.normalize(rec, tenant_id=tenant_id) for rec in records], False)
        if use_synthetic_fallback:
            synthetic = connector.fetch_synthetic_fixtures(tenant_id=tenant_id, trial_id=trial_id)
            return ([connector.normalize(rec, tenant_id=tenant_id) for rec in synthetic], True)
        return ([], False)
