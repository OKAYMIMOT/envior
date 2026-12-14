"""Live connector framework & deterministic synthetic fallback fixtures.

Implements PR 2.1 for autonomous-supply-chain-disrupti:
- Normalizes external supply chain records (ERP, Logistics, Supplier Portal,
  IoT Telemetry, Synthetic) into canonical `Signal` domain models.
- Provides deterministic synthetic fallback fixtures for offline testing.
- Persists normalized signals into `TenantStore` with tamper-evident hashes.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import UTC, datetime
from typing import Any

from app.models import Signal, SignalSource
from app.store import TenantStore, compute_content_hash

_DETERMINISTIC_TS = datetime(2026, 1, 15, 8, 0, 0, tzinfo=UTC)


def _parse_timestamp(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, str) and value.strip():
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return datetime.now(UTC)


def _clamp_tier(value: Any, default: int = 1) -> int:
    try:
        tier = int(value)
    except (TypeError, ValueError):
        return default
    return max(1, min(5, tier))


class BaseConnector(ABC):
    """Abstract base class for supply chain signal connectors."""

    source: SignalSource
    connector_name: str
    description: str

    @abstractmethod
    def normalize(self, tenant_id: str, raw_record: dict[str, Any]) -> Signal:
        """Transform a raw external record into a canonical `Signal`."""

    @abstractmethod
    def fetch_synthetic_fixtures(
        self, tenant_id: str, limit: int = 5
    ) -> list[dict[str, Any]]:
        """Return deterministic raw records for offline testing."""

    def _build_signal(
        self,
        *,
        tenant_id: str,
        vendor_id: str,
        tier: int,
        signal_type: str,
        payload: dict[str, Any],
        observed_at: datetime,
        record_id: str | None = None,
    ) -> Signal:
        kwargs: dict[str, Any] = {
            "tenant_id": tenant_id,
            "vendor_id": vendor_id,
            "tier": _clamp_tier(tier),
            "source": self.source,
            "signal_type": signal_type,
            "payload": payload,
            "observed_at": observed_at,
        }
        if record_id:
            kwargs["id"] = record_id
        signal = Signal(**kwargs)
        signal.content_hash = compute_content_hash(signal.model_dump(mode="json"))
        return signal


class ERPConnector(BaseConnector):
    """Normalizes ERP purchase order, lead-time, and inventory records."""

    source = SignalSource.ERP
    connector_name = "erp_connector"
    description = "Normalizes ERP purchase orders, lead-time slips, and inventory alerts."

    def normalize(self, tenant_id: str, raw_record: dict[str, Any]) -> Signal:
        vendor_id = str(
            raw_record.get("vendor_id")
            or raw_record.get("supplier_code")
            or "vendor-unknown"
        )
        tier = _clamp_tier(raw_record.get("tier", 1))
        signal_type = str(
            raw_record.get("signal_type")
            or raw_record.get("event_type")
            or "erp_lead_time_slip"
        )
        observed_at = _parse_timestamp(
            raw_record.get("observed_at") or raw_record.get("timestamp")
        )
        payload = {
            "po_number": raw_record.get("po_number", "PO-0000"),
            "sku": raw_record.get("sku", "SKU-GENERIC"),
            "delay_days": float(raw_record.get("delay_days", 0)),
            "quantity_at_risk": int(raw_record.get("quantity_at_risk", 0)),
            "plant_id": raw_record.get("plant_id", "PLANT-01"),
            "raw_metadata": raw_record.get("metadata", {}),
        }
        return self._build_signal(
            tenant_id=tenant_id,
            vendor_id=vendor_id,
            tier=tier,
            signal_type=signal_type,
            payload=payload,
            observed_at=observed_at,
            record_id=raw_record.get("id"),
        )

    def fetch_synthetic_fixtures(
        self, tenant_id: str, limit: int = 5
    ) -> list[dict[str, Any]]:
        fixtures = [
            {
                "id": f"sig-erp-{tenant_id}-001",
                "supplier_code": "VND-APEX-T1",
                "tier": 1,
                "event_type": "erp_lead_time_slip",
                "po_number": "PO-2026-1001",
                "sku": "SKU-MICRO-MCU-9",
                "delay_days": 14,
                "quantity_at_risk": 5000,
                "plant_id": "PLANT-AUSTIN",
                "observed_at": _DETERMINISTIC_TS.isoformat(),
            },
            {
                "id": f"sig-erp-{tenant_id}-002",
                "supplier_code": "VND-KOBE-T2",
                "tier": 2,
                "event_type": "erp_inventory_shortfall",
                "po_number": "PO-2026-1002",
                "sku": "SKU-WAFER-300MM",
                "delay_days": 9,
                "quantity_at_risk": 1200,
                "plant_id": "PLANT-OSAKA",
                "observed_at": _DETERMINISTIC_TS.isoformat(),
            },
        ]
        return fixtures[: max(1, limit)]


class LogisticsConnector(BaseConnector):
    """Normalizes freight, carrier, and port congestion telemetry."""

    source = SignalSource.LOGISTICS
    connector_name = "logistics_connector"
    description = "Normalizes carrier tracking, port delays, and customs hold events."

    def normalize(self, tenant_id: str, raw_record: dict[str, Any]) -> Signal:
        vendor_id = str(
            raw_record.get("vendor_id")
            or raw_record.get("carrier_vendor_id")
            or raw_record.get("carrier")
            or "carrier-unknown"
        )
        tier = _clamp_tier(raw_record.get("tier", 1))
        signal_type = str(
            raw_record.get("signal_type")
            or raw_record.get("event_type")
            or "logistics_port_congestion"
        )
        observed_at = _parse_timestamp(
            raw_record.get("observed_at") or raw_record.get("timestamp")
        )
        payload = {
            "shipment_id": raw_record.get("shipment_id", "SHP-0000"),
            "carrier": raw_record.get("carrier", "GLOBAL-FREIGHT"),
            "port_code": raw_record.get("port_code", "USLAX"),
            "eta_slip_hours": float(raw_record.get("eta_slip_hours", 0)),
            "status": raw_record.get("status", "delayed"),
        }
        return self._build_signal(
            tenant_id=tenant_id,
            vendor_id=vendor_id,
            tier=tier,
            signal_type=signal_type,
            payload=payload,
            observed_at=observed_at,
            record_id=raw_record.get("id"),
        )

    def fetch_synthetic_fixtures(
        self, tenant_id: str, limit: int = 5
    ) -> list[dict[str, Any]]:
        fixtures = [
            {
                "id": f"sig-log-{tenant_id}-001",
                "vendor_id": "VND-APEX-T1",
                "tier": 1,
                "event_type": "logistics_port_congestion",
                "shipment_id": "SHP-90412",
                "carrier": "MAERSK-LINE",
                "port_code": "USLAX",
                "eta_slip_hours": 72,
                "status": "anchored_waiting",
                "observed_at": _DETERMINISTIC_TS.isoformat(),
            },
            {
                "id": f"sig-log-{tenant_id}-002",
                "vendor_id": "VND-NORDIC-T2",
                "tier": 2,
                "event_type": "logistics_customs_hold",
                "shipment_id": "SHP-90419",
                "carrier": "DHL-GLOBAL",
                "port_code": "NLRTM",
                "eta_slip_hours": 36,
                "status": "customs_inspection",
                "observed_at": _DETERMINISTIC_TS.isoformat(),
            },
        ]
        return fixtures[: max(1, limit)]


class SupplierPortalConnector(BaseConnector):
    """Normalizes multi-tier vendor capacity and outage notifications."""

    source = SignalSource.SUPPLIER_PORTAL
    connector_name = "supplier_portal_connector"
    description = "Normalizes vendor capacity drops, factory outages, and recovery ETAs."

    def normalize(self, tenant_id: str, raw_record: dict[str, Any]) -> Signal:
        vendor_id = str(
            raw_record.get("vendor_id")
            or raw_record.get("vendor_code")
            or "vendor-unknown"
        )
        tier = _clamp_tier(raw_record.get("tier", 2))
        signal_type = str(
            raw_record.get("signal_type")
            or raw_record.get("notice_type")
            or "vendor_capacity_drop"
        )
        observed_at = _parse_timestamp(
            raw_record.get("observed_at") or raw_record.get("reported_at")
        )
        payload = {
            "capacity_pct": float(raw_record.get("capacity_pct", 100.0)),
            "outage_reason": raw_record.get("outage_reason", "unspecified"),
            "recovery_eta_hours": float(raw_record.get("recovery_eta_hours", 0)),
            "affected_lines": list(raw_record.get("affected_lines", [])),
        }
        return self._build_signal(
            tenant_id=tenant_id,
            vendor_id=vendor_id,
            tier=tier,
            signal_type=signal_type,
            payload=payload,
            observed_at=observed_at,
            record_id=raw_record.get("id"),
        )

    def fetch_synthetic_fixtures(
        self, tenant_id: str, limit: int = 5
    ) -> list[dict[str, Any]]:
        fixtures = [
            {
                "id": f"sig-sup-{tenant_id}-001",
                "vendor_code": "VND-SHENZHEN-T3",
                "tier": 3,
                "notice_type": "vendor_capacity_drop",
                "capacity_pct": 25.0,
                "outage_reason": "regional_power_rationing",
                "recovery_eta_hours": 120,
                "affected_lines": ["LINE-A", "LINE-C"],
                "observed_at": _DETERMINISTIC_TS.isoformat(),
            }
        ]
        return fixtures[: max(1, limit)]


class IoTTelemetryConnector(BaseConnector):
    """Normalizes factory, cold-chain, and warehouse IoT sensor alerts."""

    source = SignalSource.IOT_TELEMETRY
    connector_name = "iot_telemetry_connector"
    description = "Normalizes IoT sensor threshold breaches and equipment telemetry."

    def normalize(self, tenant_id: str, raw_record: dict[str, Any]) -> Signal:
        vendor_id = str(raw_record.get("vendor_id") or "vendor-iot-unknown")
        tier = _clamp_tier(raw_record.get("tier", 1))
        signal_type = str(
            raw_record.get("signal_type") or "iot_threshold_breach"
        )
        observed_at = _parse_timestamp(
            raw_record.get("observed_at") or raw_record.get("timestamp")
        )
        payload = {
            "device_id": raw_record.get("device_id", "DEV-000"),
            "metric": raw_record.get("metric", "temperature_c"),
            "value": float(raw_record.get("value", 0.0)),
            "threshold": float(raw_record.get("threshold", 0.0)),
        }
        return self._build_signal(
            tenant_id=tenant_id,
            vendor_id=vendor_id,
            tier=tier,
            signal_type=signal_type,
            payload=payload,
            observed_at=observed_at,
            record_id=raw_record.get("id"),
        )

    def fetch_synthetic_fixtures(
        self, tenant_id: str, limit: int = 5
    ) -> list[dict[str, Any]]:
        fixtures = [
            {
                "id": f"sig-iot-{tenant_id}-001",
                "vendor_id": "VND-COLDCHAIN-T1",
                "tier": 1,
                "signal_type": "iot_cold_chain_excursion",
                "device_id": "SENS-CC-882",
                "metric": "temperature_c",
                "value": 12.4,
                "threshold": 8.0,
                "observed_at": _DETERMINISTIC_TS.isoformat(),
            }
        ]
        return fixtures[: max(1, limit)]


class SyntheticConnector(BaseConnector):
    """Deterministic multi-tier supply chain fixture connector for offline testing."""

    source = SignalSource.SYNTHETIC
    connector_name = "synthetic_connector"
    description = "Provides deterministic multi-tier disruption fixtures for offline verification."

    def normalize(self, tenant_id: str, raw_record: dict[str, Any]) -> Signal:
        vendor_id = str(raw_record.get("vendor_id") or "VND-SYNTH-T1")
        tier = _clamp_tier(raw_record.get("tier", 1))
        signal_type = str(raw_record.get("signal_type") or "synthetic_disruption")
        observed_at = _parse_timestamp(raw_record.get("observed_at"))
        payload = dict(raw_record.get("payload") or {})
        if not payload:
            payload = {
                k: v
                for k, v in raw_record.items()
                if k not in {"id", "vendor_id", "tier", "signal_type", "observed_at"}
            }
        return self._build_signal(
            tenant_id=tenant_id,
            vendor_id=vendor_id,
            tier=tier,
            signal_type=signal_type,
            payload=payload,
            observed_at=observed_at,
            record_id=raw_record.get("id"),
        )

    def fetch_synthetic_fixtures(
        self, tenant_id: str, limit: int = 5
    ) -> list[dict[str, Any]]:
        fixtures = [
            {
                "id": f"sig-syn-{tenant_id}-001",
                "vendor_id": "VND-APEX-T1",
                "tier": 1,
                "signal_type": "lead_time_spike",
                "payload": {"delay_days": 12, "sku": "SKU-MCU-9", "severity_hint": "high"},
                "observed_at": _DETERMINISTIC_TS.isoformat(),
            },
            {
                "id": f"sig-syn-{tenant_id}-002",
                "vendor_id": "VND-KOBE-T2",
                "tier": 2,
                "signal_type": "port_congestion",
                "payload": {"eta_slip_hours": 64, "port_code": "JPUKB", "severity_hint": "high"},
                "observed_at": _DETERMINISTIC_TS.isoformat(),
            },
            {
                "id": f"sig-syn-{tenant_id}-003",
                "vendor_id": "VND-SHENZHEN-T3",
                "tier": 3,
                "signal_type": "vendor_capacity_drop",
                "payload": {"capacity_pct": 20.0, "outage_reason": "power_grid", "severity_hint": "critical"},
                "observed_at": _DETERMINISTIC_TS.isoformat(),
            },
        ]
        return fixtures[: max(1, limit)]


class ConnectorRegistry:
    """Registry of live & synthetic supply chain signal connectors."""

    def __init__(self) -> None:
        self._connectors: dict[SignalSource, BaseConnector] = {}
        for connector in (
            ERPConnector(),
            LogisticsConnector(),
            SupplierPortalConnector(),
            IoTTelemetryConnector(),
            SyntheticConnector(),
        ):
            self.register(connector)

    def register(self, connector: BaseConnector) -> None:
        self._connectors[connector.source] = connector

    def get(self, source: SignalSource | str) -> BaseConnector:
        key = source if isinstance(source, SignalSource) else SignalSource(source)
        if key not in self._connectors:
            raise KeyError(f"No connector registered for source '{key.value}'")
        return self._connectors[key]

    def list_connectors(self) -> list[dict[str, Any]]:
        return [
            {
                "name": conn.connector_name,
                "source": conn.source.value,
                "description": conn.description,
                "supports_synthetic_fallback": True,
            }
            for conn in self._connectors.values()
        ]

    def ingest_records(
        self,
        *,
        tenant_id: str,
        source: SignalSource | str,
        records: list[dict[str, Any]],
        store: TenantStore,
        actor: str = "connector",
        use_synthetic_fallback: bool = False,
        fallback_limit: int = 5,
    ) -> tuple[list[Signal], bool]:
        """Normalize and persist records into `TenantStore`.

        Returns `(persisted_signals, used_fallback)`.
        """
        connector = self.get(source)
        used_fallback = False
        raw_items = list(records)
        if not raw_items and use_synthetic_fallback:
            raw_items = connector.fetch_synthetic_fixtures(
                tenant_id=tenant_id, limit=fallback_limit
            )
            used_fallback = True

        persisted: list[Signal] = []
        for raw in raw_items:
            signal = connector.normalize(tenant_id=tenant_id, raw_record=raw)
            saved = store.save_signal(tenant_id, signal, actor=actor)
            signal.content_hash = saved["content_hash"]
            persisted.append(signal)

        return persisted, used_fallback


def build_default_registry() -> ConnectorRegistry:
    """Construct a `ConnectorRegistry` with all built-in supply chain connectors."""
    return ConnectorRegistry()
