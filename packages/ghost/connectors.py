"""Authorized data connectors for GHOST workflow archaeology."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from packages.ghost.event_model import RecordOrigin, WorkflowEvent


class ConnectorSourceType(StrEnum):
    """Supported authorized data source types for workflow event ingestion."""

    AUDIT_LOG = "audit_log"
    TICKET_SYSTEM = "ticket_system"
    CI_CD = "ci_cd"
    CALENDAR_METADATA = "calendar_metadata"
    DOCUMENT_REPO = "document_repo"


class AuthorizationError(PermissionError):
    """Raised when a connector lacks valid authorization for an operation."""


class ConnectorAuthorization(BaseModel):
    """Explicit authorization grant for a workflow data connector."""

    model_config = ConfigDict(extra="forbid")

    connector_id: str = Field(..., min_length=1, max_length=128)
    source_type: ConnectorSourceType
    scopes: list[str] = Field(default_factory=lambda: ["read:workflow_events"])
    authorized_by: str = Field(..., min_length=1, max_length=128)
    authorized_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    expires_at: datetime | None = None
    revoked: bool = False

    def is_active(self, now: datetime | None = None) -> bool:
        """Return True if the authorization is not revoked and not expired."""
        if self.revoked:
            return False
        if self.expires_at is not None:
            check_time = now or datetime.now(timezone.utc)
            if check_time >= self.expires_at:
                return False
        return True

    def has_scope(self, scope: str) -> bool:
        """Return True if the requested scope is granted."""
        return scope in self.scopes


class ConnectorIngestionResult(BaseModel):
    """Result of ingesting raw records through an authorized connector."""

    model_config = ConfigDict(extra="forbid")

    connector_id: str
    source_type: ConnectorSourceType
    events: list[WorkflowEvent] = Field(default_factory=list)
    rejected_count: int = Field(default=0, ge=0)
    ingested_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class AuthorizedDataConnector:
    """Ingests workflow records from an authorized source into WorkflowEvent instances."""

    REQUIRED_SCOPE = "read:workflow_events"

    def __init__(self, authorization: ConnectorAuthorization) -> None:
        self.authorization = authorization

    def validate_access(self, now: datetime | None = None) -> None:
        """Ensure the connector is active and holds the required read scope."""
        if not self.authorization.is_active(now=now):
            raise AuthorizationError(
                f"Connector '{self.authorization.connector_id}' authorization is inactive or expired."
            )
        if not self.authorization.has_scope(self.REQUIRED_SCOPE):
            raise AuthorizationError(
                f"Connector '{self.authorization.connector_id}' lacks required scope '{self.REQUIRED_SCOPE}'."
            )

    def ingest(
        self,
        raw_records: list[dict[str, Any]],
        *,
        now: datetime | None = None,
    ) -> ConnectorIngestionResult:
        """Validate authorization and normalize raw records into WorkflowEvent objects."""
        self.validate_access(now=now)
        events: list[WorkflowEvent] = []
        rejected = 0

        for record in raw_records:
            try:
                event = WorkflowEvent(
                    event_id=str(record["event_id"]),
                    process_instance_id=str(record["process_instance_id"]),
                    event_type=str(record["event_type"]),
                    actor_role=str(record["actor_role"]),
                    actor_pseudonym=record.get("actor_pseudonym"),
                    timestamp=record["timestamp"],
                    state_from=record.get("state_from"),
                    state_to=str(record["state_to"]),
                    resource_id=record.get("resource_id"),
                    resource_type=record.get("resource_type"),
                    record_origin=RecordOrigin(
                        record.get("record_origin", RecordOrigin.AUTHORIZED_LIVE)
                    ),
                    observed=bool(record.get("observed", True)),
                    attributes={
                        **dict(record.get("attributes", {})),
                        "source_system": self.authorization.source_type.value,
                    },
                )
                events.append(event)
            except (KeyError, ValueError, TypeError):
                rejected += 1

        return ConnectorIngestionResult(
            connector_id=self.authorization.connector_id,
            source_type=self.authorization.source_type,
            events=events,
            rejected_count=rejected,
        )


class ConnectorRegistry:
    """Registry managing authorized data connectors."""

    def __init__(self) -> None:
        self._connectors: dict[str, AuthorizedDataConnector] = {}

    def register(self, authorization: ConnectorAuthorization) -> AuthorizedDataConnector:
        """Register a connector using its authorization grant."""
        connector = AuthorizedDataConnector(authorization)
        connector.validate_access()
        self._connectors[authorization.connector_id] = connector
        return connector

    def revoke(self, connector_id: str) -> None:
        """Revoke an existing connector's authorization."""
        if connector_id in self._connectors:
            self._connectors[connector_id].authorization.revoked = True

    def list_active(self, now: datetime | None = None) -> list[str]:
        """Return IDs of all currently active connectors."""
        return [
            cid
            for cid, conn in self._connectors.items()
            if conn.authorization.is_active(now=now)
        ]

    def ingest(
        self,
        connector_id: str,
        raw_records: list[dict[str, Any]],
        *,
        now: datetime | None = None,
    ) -> ConnectorIngestionResult:
        """Ingest records through a registered, authorized connector."""
        if connector_id not in self._connectors:
            raise AuthorizationError(f"Connector '{connector_id}' is not registered.")
        return self._connectors[connector_id].ingest(raw_records, now=now)
