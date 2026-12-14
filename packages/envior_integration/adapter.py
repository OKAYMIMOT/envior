"""Dedicated Discovery Network integration adapter and service identity for ENVIOR."""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field

from packages.envior_integration.request_contract import (
    EngineeringRequest,
    EngineeringRequestValidator,
    EngineeringResult,
)


class PermissionScope(StrEnum):
    """Scoped permissions for Discovery Network -> ENVIOR integration."""

    HEALTH_READ = "health:read"
    CAPABILITY_READ = "capability:read"
    PLAN_CREATE = "plan:create"
    WORKSPACE_CREATE = "workspace:create"
    JOB_SUBMIT = "job:submit"
    JOB_READ = "job:read"
    ARTIFACT_READ = "artifact:read"


class EnviorIntegrationError(Exception):
    """Base error for ENVIOR integration adapter."""


class PermissionDeniedError(EnviorIntegrationError):
    """Raised when the service identity lacks the required permission scope."""


class CredentialProvider:
    """Holds ENVIOR credentials privately so they are never exposed to agents."""

    def __init__(self, token: str, token_ref: str = "envior-service-token") -> None:
        if not token or not token.strip():
            raise ValueError("ENVIOR credential token must be non-empty")
        self._token = token
        self.token_ref = token_ref

    def get_auth_header(self) -> dict[str, str]:
        """Return authorization header for internal HTTP client use only."""
        return {"Authorization": f"Bearer {self._token}"}

    def __repr__(self) -> str:
        return f"CredentialProvider(token_ref={self.token_ref!r}, token='[REDACTED]')"

    def __str__(self) -> str:
        return self.__repr__()


class ServiceIdentity(BaseModel):
    """Service identity for Discovery Network accessing ENVIOR."""

    model_config = ConfigDict(frozen=True)

    service_id: str = Field(..., min_length=1)
    tenant_id: str = Field(default="default", min_length=1)
    allowed_scopes: frozenset[PermissionScope] = Field(default_factory=frozenset)
    token_ref: str = Field(default="envior-service-token", min_length=1)

    def has_scope(self, scope: PermissionScope) -> bool:
        return scope in self.allowed_scopes


class RetryPolicy(BaseModel):
    """Retry configuration for transient ENVIOR API failures."""

    model_config = ConfigDict(frozen=True)

    max_attempts: int = Field(default=3, ge=1, le=10)
    backoff_seconds: float = Field(default=0.1, ge=0.0)
    retryable_status_codes: frozenset[int] = Field(
        default_factory=lambda: frozenset({429, 500, 502, 503, 504})
    )


class AuditEvent(BaseModel):
    """Immutable audit record for an ENVIOR integration call."""

    model_config = ConfigDict(frozen=True)

    event_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    service_id: str
    tenant_id: str
    action: str
    scope: PermissionScope
    idempotency_key: str | None = None
    correlation_id: str | None = None
    status: str
    attempt: int = 1
    details: dict[str, Any] = Field(default_factory=dict)


class AuditLogger:
    """Audit log collector with optional sink callback and SQLite durability."""

    def __init__(
        self,
        sink: Callable[[AuditEvent], None] | None = None,
        db_path: str | Path | None = None,
    ) -> None:
        self._events: list[AuditEvent] = []
        self._sink = sink
        self._db_path = Path(db_path) if db_path is not None else None
        if self._db_path is not None:
            self._init_db()
            self._load_db()

    def _init_db(self) -> None:
        assert self._db_path is not None
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS adapter_audit_events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    payload_json TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def _load_db(self) -> None:
        assert self._db_path is not None
        with sqlite3.connect(self._db_path) as conn:
            rows = conn.execute(
                "SELECT payload_json FROM adapter_audit_events ORDER BY seq ASC"
            ).fetchall()
        self._events = [AuditEvent.model_validate_json(row[0]) for row in rows]

    def record(self, event: AuditEvent) -> None:
        self._events.append(event)
        if self._db_path is not None:
            with sqlite3.connect(self._db_path) as conn:
                conn.execute(
                    "INSERT INTO adapter_audit_events (payload_json) VALUES (?)",
                    (event.model_dump_json(),),
                )
                conn.commit()
        if self._sink is not None:
            self._sink(event)

    @property
    def events(self) -> tuple[AuditEvent, ...]:
        return tuple(self._events)


class HealthCheckResult(BaseModel):
    """Sanitized health check response (never contains credentials)."""

    model_config = ConfigDict(frozen=True)

    status: str
    service: str = "envior-control-plane"
    version: str | None = None
    authenticated: bool = True


class CapabilityCheckResult(BaseModel):
    """Sanitized capability check response."""

    model_config = ConfigDict(frozen=True)

    available_capabilities: list[str] = Field(default_factory=list)
    missing_capabilities: list[str] = Field(default_factory=list)
    all_satisfied: bool = True


class EnviorIntegrationAdapter:
    """Authenticated, scoped, retryable, idempotent, and audited ENVIOR client."""

    def __init__(
        self,
        base_url: str,
        identity: ServiceIdentity,
        credentials: CredentialProvider,
        retry_policy: RetryPolicy | None = None,
        audit_logger: AuditLogger | None = None,
        http_client: httpx.Client | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        db_path: str | Path | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.identity = identity
        self._credentials = credentials
        self.retry_policy = retry_policy or RetryPolicy()
        self._db_path = Path(db_path) if db_path is not None else None
        self.audit_logger = audit_logger or AuditLogger(db_path=self._db_path)
        self._sleep = sleep_fn
        self._idempotency_cache: dict[str, Any] = {}
        if self._db_path is not None:
            self._init_idempotency_db()
            self._load_idempotency_db()
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(base_url=self.base_url, timeout=10.0)

    def _init_idempotency_db(self) -> None:
        assert self._db_path is not None
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS adapter_idempotency_cache (
                    idempotency_key TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def _load_idempotency_db(self) -> None:
        assert self._db_path is not None
        with sqlite3.connect(self._db_path) as conn:
            rows = conn.execute(
                "SELECT idempotency_key, payload_json FROM adapter_idempotency_cache"
            ).fetchall()
        self._idempotency_cache = {key: json.loads(raw) for key, raw in rows}

    def _save_idempotency_entry(self, key: str, payload: dict[str, Any]) -> None:
        self._idempotency_cache[key] = payload
        if self._db_path is not None:
            with sqlite3.connect(self._db_path) as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO adapter_idempotency_cache (idempotency_key, payload_json)
                    VALUES (?, ?)
                    """,
                    (key, json.dumps(payload)),
                )
                conn.commit()

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def _authorize(self, action: str, scope: PermissionScope, idempotency_key: str | None) -> None:
        if not self.identity.has_scope(scope):
            self.audit_logger.record(
                AuditEvent(
                    service_id=self.identity.service_id,
                    tenant_id=self.identity.tenant_id,
                    action=action,
                    scope=scope,
                    idempotency_key=idempotency_key,
                    status="denied",
                    details={"reason": f"Missing required scope: {scope.value}"},
                )
            )
            raise PermissionDeniedError(
                f"Service '{self.identity.service_id}' lacks required scope '{scope.value}'"
            )

    def _request_with_retries(
        self,
        method: str,
        path: str,
        action: str,
        scope: PermissionScope,
        idempotency_key: str | None = None,
        correlation_id: str | None = None,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        corr_id = correlation_id or f"corr_{uuid.uuid4().hex[:12]}"
        self._authorize(action=action, scope=scope, idempotency_key=idempotency_key)

        if idempotency_key and idempotency_key in self._idempotency_cache:
            self.audit_logger.record(
                AuditEvent(
                    service_id=self.identity.service_id,
                    tenant_id=self.identity.tenant_id,
                    action=action,
                    scope=scope,
                    idempotency_key=idempotency_key,
                    correlation_id=corr_id,
                    status="idempotent_hit",
                    details={"path": path},
                )
            )
            return self._idempotency_cache[idempotency_key]  # type: ignore[no-any-return]

        headers = {
            **self._credentials.get_auth_header(),
            "X-Service-Id": self.identity.service_id,
            "X-Tenant-Id": self.identity.tenant_id,
            "X-Correlation-Id": corr_id,
        }
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key

        last_exc: Exception | None = None
        for attempt in range(1, self.retry_policy.max_attempts + 1):
            try:
                response = self._client.request(
                    method=method,
                    url=f"{self.base_url}{path}",
                    headers=headers,
                    params=params,
                    json=json_body,
                )
                if response.status_code in self.retry_policy.retryable_status_codes:
                    raise httpx.HTTPStatusError(
                        f"Retryable status {response.status_code}",
                        request=response.request,
                        response=response,
                    )
                response.raise_for_status()
                payload: dict[str, Any] = response.json()
                if idempotency_key:
                    self._save_idempotency_entry(idempotency_key, payload)
                self.audit_logger.record(
                    AuditEvent(
                        service_id=self.identity.service_id,
                        tenant_id=self.identity.tenant_id,
                        action=action,
                        scope=scope,
                        idempotency_key=idempotency_key,
                        status="success",
                        attempt=attempt,
                        details={"path": path, "status_code": response.status_code},
                    )
                )
                return payload
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                last_exc = exc
                is_retryable = isinstance(exc, httpx.TransportError) or (
                    isinstance(exc, httpx.HTTPStatusError)
                    and exc.response.status_code in self.retry_policy.retryable_status_codes
                )
                if not is_retryable or attempt >= self.retry_policy.max_attempts:
                    self.audit_logger.record(
                        AuditEvent(
                            service_id=self.identity.service_id,
                            tenant_id=self.identity.tenant_id,
                            action=action,
                            scope=scope,
                            idempotency_key=idempotency_key,
                            status="error",
                            attempt=attempt,
                            details={"path": path, "error": type(exc).__name__},
                        )
                    )
                    raise EnviorIntegrationError(
                        f"ENVIOR request '{action}' failed after {attempt} attempt(s): {exc}"
                    ) from exc
                self._sleep(self.retry_policy.backoff_seconds * attempt)

        raise EnviorIntegrationError(f"ENVIOR request '{action}' failed: {last_exc}")

    def health_check(self, idempotency_key: str | None = None) -> HealthCheckResult:
        """Perform an authenticated health check against ENVIOR."""
        data = self._request_with_retries(
            method="GET",
            path="/api/v1/health",
            action="health_check",
            scope=PermissionScope.HEALTH_READ,
            idempotency_key=idempotency_key,
        )
        return HealthCheckResult(
            status=data.get("status", "ok"),
            service=data.get("service", "envior-control-plane"),
            version=data.get("version"),
            authenticated=True,
        )

    def check_capabilities(
        self,
        required_capabilities: list[str] | None = None,
        idempotency_key: str | None = None,
    ) -> CapabilityCheckResult:
        """Check available ENVIOR capabilities without exposing credentials."""
        data = self._request_with_retries(
            method="GET",
            path="/api/v1/capabilities",
            action="check_capabilities",
            scope=PermissionScope.CAPABILITY_READ,
            idempotency_key=idempotency_key,
        )
        available = list(data.get("capabilities", []))
        required = required_capabilities or []
        missing = [cap for cap in required if cap not in available]
        return CapabilityCheckResult(
            available_capabilities=available,
            missing_capabilities=missing,
            all_satisfied=len(missing) == 0,
        )

    def liveness_check(self, correlation_id: str | None = None) -> dict[str, Any]:
        """Check ENVIOR Discovery API liveness."""
        return self._request_with_retries(
            method="GET",
            path="/api/v1/discovery/health/live",
            action="liveness_check",
            scope=PermissionScope.HEALTH_READ,
            correlation_id=correlation_id,
        )

    def readiness_check(self, correlation_id: str | None = None) -> dict[str, Any]:
        """Check ENVIOR Discovery API readiness and persistence health."""
        return self._request_with_retries(
            method="GET",
            path="/api/v1/discovery/health/ready",
            action="readiness_check",
            scope=PermissionScope.HEALTH_READ,
            correlation_id=correlation_id,
        )

    def submit_engineering_request(
        self,
        request: EngineeringRequest,
        idempotency_key: str | None = None,
        correlation_id: str | None = None,
    ) -> EngineeringResult:
        """Validate and submit an EngineeringRequest to ENVIOR Control Plane."""
        validation = EngineeringRequestValidator().validate(request)
        if not validation.is_accepted:
            raise EnviorIntegrationError(
                f"Invalid EngineeringRequest ({validation.status.value}): {'; '.join(validation.reasons or validation.clarification_questions)}"
            )
        corr_id = correlation_id or request.correlation_id or f"corr_{uuid.uuid4().hex[:12]}"
        idem_key = idempotency_key or f"req_{request.request_id}"
        payload = {
            "schema_version": request.schema_version,
            "request_id": request.request_id,
            "correlation_id": corr_id,
            "investigation_id": request.investigation_id,
            "problem_id": request.problem_id,
            "project_id": request.project_id,
            "problem": request.problem,
            "requirements": list(request.requirements),
            "constraints": list(request.constraints),
            "acceptance_criteria": list(request.acceptance_criteria),
            "evidence_references": list(request.evidence_references),
            "confidence": request.confidence,
            "risk_class": request.risk_class,
            "data_classification": request.data_classification.value,
            "allowed_tools": list(request.allowed_tools),
            "budget": {
                "max_cost_usd": request.budget.max_cost_usd,
                "max_duration_seconds": request.budget.max_duration_seconds,
                "max_tokens": request.budget.max_tokens,
            },
            "approval": {
                "required": request.approval.required,
                "approver_roles": list(request.approval.approver_roles),
                "reason": request.approval.reason,
            },
            "requester_id": request.requester_id,
            "created_at": request.created_at or datetime.now(UTC).isoformat(),
            "metadata": dict(request.metadata),
        }
        data = self._request_with_retries(
            method="POST",
            path="/api/v1/discovery/engineering-requests",
            action="submit_engineering_request",
            scope=PermissionScope.JOB_SUBMIT,
            idempotency_key=idem_key,
            correlation_id=corr_id,
            json_body=payload,
        )
        return EngineeringResult(
            schema_version=data.get("schema_version", request.schema_version),
            request_id=data["request_id"],
            correlation_id=data.get("correlation_id", corr_id),
            project_id=data["project_id"],
            job_id=data["job_id"],
            status=data["status"],
            source_revision=data.get("source_revision"),
            plan_references=list(data.get("plan_references", [])),
            build_test_references=list(data.get("build_test_references", [])),
            artifacts=list(data.get("artifacts", [])),
            security_references=list(data.get("security_references", [])),
            verification_results=dict(data.get("verification_results", {})),
            errors=list(data.get("errors", [])),
            warnings=list(data.get("warnings", [])),
            retryable=bool(data.get("retryable", False)),
            completed_at=data.get("completed_at"),
        )

    def get_engineering_result(
        self,
        request_id: str,
        correlation_id: str | None = None,
    ) -> EngineeringResult:
        """Retrieve durable engineering result for a submitted request."""
        data = self._request_with_retries(
            method="GET",
            path=f"/api/v1/discovery/engineering-requests/{request_id}",
            action="get_engineering_result",
            scope=PermissionScope.JOB_READ,
            correlation_id=correlation_id,
        )
        return EngineeringResult(
            schema_version=data.get("schema_version", "1.0.0"),
            request_id=data["request_id"],
            correlation_id=data.get("correlation_id", ""),
            project_id=data["project_id"],
            job_id=data["job_id"],
            status=data["status"],
            source_revision=data.get("source_revision"),
            plan_references=list(data.get("plan_references", [])),
            build_test_references=list(data.get("build_test_references", [])),
            artifacts=list(data.get("artifacts", [])),
            security_references=list(data.get("security_references", [])),
            verification_results=dict(data.get("verification_results", {})),
            errors=list(data.get("errors", [])),
            warnings=list(data.get("warnings", [])),
            retryable=bool(data.get("retryable", False)),
            completed_at=data.get("completed_at"),
        )
