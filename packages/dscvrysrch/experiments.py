"""Experiment registry and protocol model (PR 1.11)."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


class ProtocolNotFoundError(KeyError):
    """Raised when a requested protocol or version does not exist."""


class ExperimentNotFoundError(KeyError):
    """Raised when a requested experiment does not exist."""


class ExperimentValidationError(ValueError):
    """Raised when an experiment or protocol fails validation."""


class InvalidExperimentTransitionError(ValueError):
    """Raised when an experiment status transition is not allowed."""


class ProtocolStatus(StrEnum):
    DRAFT = "draft"
    REGISTERED = "registered"
    ARCHIVED = "archived"


class ExperimentStatus(StrEnum):
    CREATED = "created"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ProtocolVariable(BaseModel):
    name: str
    kind: str = "independent"
    description: str = ""
    unit: str = ""


class ProtocolMeasure(BaseModel):
    name: str
    unit: str = ""
    description: str = ""
    aggregation: str = "mean"


class SuccessCriterion(BaseModel):
    measure_name: str
    operator: str = ">="
    threshold: float
    description: str = ""


class ExperimentProtocolRecord(BaseModel):
    protocol_id: str
    tenant_id: str = "default"
    version: int = 1
    title: str
    hypothesis_id: str | None = None
    dataset_version: str = ""
    baseline: str = ""
    variables: list[ProtocolVariable] = Field(default_factory=list)
    measures: list[ProtocolMeasure] = Field(default_factory=list)
    success_criteria: list[SuccessCriterion] = Field(default_factory=list)
    scope: str = ""
    approval_metadata: dict[str, Any] = Field(default_factory=dict)
    status: ProtocolStatus = ProtocolStatus.REGISTERED
    created_by: str = "system"
    created_at: str = Field(default_factory=_utc_now)


class ExperimentAuditEntry(BaseModel):
    from_status: ExperimentStatus | None = None
    to_status: ExperimentStatus
    actor: str = "system"
    reason: str = ""
    timestamp: str = Field(default_factory=_utc_now)


class ExperimentRecord(BaseModel):
    experiment_id: str
    tenant_id: str = "default"
    protocol_id: str
    protocol_version: int
    title: str
    status: ExperimentStatus = ExperimentStatus.CREATED
    scope: str = ""
    approval_metadata: dict[str, Any] = Field(default_factory=dict)
    created_by: str = "system"
    created_at: str = Field(default_factory=_utc_now)
    started_at: str | None = None
    completed_at: str | None = None
    audit_trail: list[ExperimentAuditEntry] = Field(default_factory=list)


_VALID_TRANSITIONS: dict[ExperimentStatus, set[ExperimentStatus]] = {
    ExperimentStatus.CREATED: {ExperimentStatus.RUNNING, ExperimentStatus.CANCELLED},
    ExperimentStatus.RUNNING: {
        ExperimentStatus.COMPLETED,
        ExperimentStatus.FAILED,
        ExperimentStatus.CANCELLED,
    },
    ExperimentStatus.COMPLETED: set(),
    ExperimentStatus.FAILED: set(),
    ExperimentStatus.CANCELLED: set(),
}


def validate_protocol_for_run(
    protocol: ExperimentProtocolRecord,
    experiment_scope: str = "",
    experiment_approval: dict[str, Any] | None = None,
) -> None:
    """Ensure protocol and required scope/approval metadata are valid before starting."""
    if protocol.status == ProtocolStatus.ARCHIVED:
        raise ExperimentValidationError("Cannot start experiment with an archived protocol.")
    if not protocol.dataset_version.strip():
        raise ExperimentValidationError("Protocol must define a non-empty dataset_version.")
    if not protocol.baseline.strip():
        raise ExperimentValidationError("Protocol must define a non-empty baseline.")
    if not protocol.variables:
        raise ExperimentValidationError("Protocol must define at least one variable.")
    if not protocol.measures:
        raise ExperimentValidationError("Protocol must define at least one measure.")
    if not protocol.success_criteria:
        raise ExperimentValidationError("Protocol must define at least one success criterion.")

    effective_scope = experiment_scope.strip() or protocol.scope.strip()
    if not effective_scope:
        raise ExperimentValidationError(
            "Experiment or protocol must define non-empty scope metadata."
        )

    approval = {**protocol.approval_metadata, **(experiment_approval or {})}
    approved_by = str(approval.get("approved_by", "")).strip()
    is_approved = bool(approval.get("approved")) or approval.get("status") == "approved"
    if not approved_by or not is_approved:
        raise ExperimentValidationError(
            "Experiment requires approval_metadata with 'approved_by' and 'approved': true (or 'status': 'approved')."
        )


class ExperimentRegistryStore:
    """In-memory store for versioned experiment protocols and experiments."""

    def __init__(self) -> None:
        self._protocols: dict[str, list[ExperimentProtocolRecord]] = {}
        self._experiments: dict[str, ExperimentRecord] = {}

    def register_protocol(
        self,
        *,
        title: str,
        tenant_id: str = "default",
        hypothesis_id: str | None = None,
        dataset_version: str = "",
        baseline: str = "",
        variables: list[ProtocolVariable] | None = None,
        measures: list[ProtocolMeasure] | None = None,
        success_criteria: list[SuccessCriterion] | None = None,
        scope: str = "",
        approval_metadata: dict[str, Any] | None = None,
        status: ProtocolStatus = ProtocolStatus.REGISTERED,
        created_by: str = "system",
    ) -> ExperimentProtocolRecord:
        protocol_id = f"proto_{uuid4().hex[:12]}"
        record = ExperimentProtocolRecord(
            protocol_id=protocol_id,
            tenant_id=tenant_id,
            version=1,
            title=title,
            hypothesis_id=hypothesis_id,
            dataset_version=dataset_version,
            baseline=baseline,
            variables=list(variables or []),
            measures=list(measures or []),
            success_criteria=list(success_criteria or []),
            scope=scope,
            approval_metadata=dict(approval_metadata or {}),
            status=status,
            created_by=created_by,
        )
        self._protocols[protocol_id] = [record]
        return record

    def create_protocol_version(
        self,
        protocol_id: str,
        *,
        title: str | None = None,
        hypothesis_id: str | None = None,
        dataset_version: str | None = None,
        baseline: str | None = None,
        variables: list[ProtocolVariable] | None = None,
        measures: list[ProtocolMeasure] | None = None,
        success_criteria: list[SuccessCriterion] | None = None,
        scope: str | None = None,
        approval_metadata: dict[str, Any] | None = None,
        status: ProtocolStatus | None = None,
        created_by: str = "system",
    ) -> ExperimentProtocolRecord:
        versions = self._protocols.get(protocol_id)
        if not versions:
            raise ProtocolNotFoundError(f"Protocol '{protocol_id}' not found.")
        latest = versions[-1]
        new_record = ExperimentProtocolRecord(
            protocol_id=protocol_id,
            tenant_id=latest.tenant_id,
            version=latest.version + 1,
            title=title if title is not None else latest.title,
            hypothesis_id=hypothesis_id if hypothesis_id is not None else latest.hypothesis_id,
            dataset_version=dataset_version
            if dataset_version is not None
            else latest.dataset_version,
            baseline=baseline if baseline is not None else latest.baseline,
            variables=list(variables) if variables is not None else list(latest.variables),
            measures=list(measures) if measures is not None else list(latest.measures),
            success_criteria=(
                list(success_criteria)
                if success_criteria is not None
                else list(latest.success_criteria)
            ),
            scope=scope if scope is not None else latest.scope,
            approval_metadata=(
                dict(approval_metadata)
                if approval_metadata is not None
                else dict(latest.approval_metadata)
            ),
            status=status if status is not None else latest.status,
            created_by=created_by,
        )
        versions.append(new_record)
        return new_record

    def get_protocol(
        self, protocol_id: str, version: int | None = None
    ) -> ExperimentProtocolRecord:
        versions = self._protocols.get(protocol_id)
        if not versions:
            raise ProtocolNotFoundError(f"Protocol '{protocol_id}' not found.")
        if version is None:
            return versions[-1]
        for rec in versions:
            if rec.version == version:
                return rec
        raise ProtocolNotFoundError(f"Protocol '{protocol_id}' version {version} not found.")

    def list_protocol_versions(self, protocol_id: str) -> list[ExperimentProtocolRecord]:
        versions = self._protocols.get(protocol_id)
        if not versions:
            raise ProtocolNotFoundError(f"Protocol '{protocol_id}' not found.")
        return list(versions)

    def list_protocols(self, tenant_id: str | None = None) -> list[ExperimentProtocolRecord]:
        latest_list = [versions[-1] for versions in self._protocols.values()]
        if tenant_id is not None:
            return [p for p in latest_list if p.tenant_id == tenant_id]
        return latest_list

    def create_experiment(
        self,
        *,
        title: str,
        protocol_id: str,
        protocol_version: int | None = None,
        tenant_id: str = "default",
        scope: str = "",
        approval_metadata: dict[str, Any] | None = None,
        created_by: str = "system",
    ) -> ExperimentRecord:
        protocol = self.get_protocol(protocol_id, version=protocol_version)
        experiment_id = f"exp_{uuid4().hex[:12]}"
        record = ExperimentRecord(
            experiment_id=experiment_id,
            tenant_id=tenant_id,
            protocol_id=protocol.protocol_id,
            protocol_version=protocol.version,
            title=title,
            status=ExperimentStatus.CREATED,
            scope=scope or protocol.scope,
            approval_metadata=dict(approval_metadata or {}),
            created_by=created_by,
            audit_trail=[
                ExperimentAuditEntry(
                    from_status=None,
                    to_status=ExperimentStatus.CREATED,
                    actor=created_by,
                    reason="Experiment created with registered protocol.",
                )
            ],
        )
        self._experiments[experiment_id] = record
        return record

    def start_experiment(self, experiment_id: str, *, actor: str = "system") -> ExperimentRecord:
        exp = self.get_experiment(experiment_id)
        if ExperimentStatus.RUNNING not in _VALID_TRANSITIONS[exp.status]:
            raise InvalidExperimentTransitionError(
                f"Cannot start experiment in status '{exp.status.value}'."
            )
        protocol = self.get_protocol(exp.protocol_id, version=exp.protocol_version)
        validate_protocol_for_run(
            protocol,
            experiment_scope=exp.scope,
            experiment_approval=exp.approval_metadata,
        )
        prev = exp.status
        exp.status = ExperimentStatus.RUNNING
        exp.started_at = _utc_now()
        exp.audit_trail.append(
            ExperimentAuditEntry(
                from_status=prev,
                to_status=ExperimentStatus.RUNNING,
                actor=actor,
                reason="Experiment started after protocol and scope/approval validation.",
            )
        )
        return exp

    def complete_experiment(
        self,
        experiment_id: str,
        *,
        to_status: ExperimentStatus = ExperimentStatus.COMPLETED,
        actor: str = "system",
        reason: str = "",
    ) -> ExperimentRecord:
        exp = self.get_experiment(experiment_id)
        if to_status not in _VALID_TRANSITIONS[exp.status]:
            raise InvalidExperimentTransitionError(
                f"Cannot transition experiment from '{exp.status.value}' to '{to_status.value}'."
            )
        prev = exp.status
        exp.status = to_status
        exp.completed_at = _utc_now()
        exp.audit_trail.append(
            ExperimentAuditEntry(
                from_status=prev,
                to_status=to_status,
                actor=actor,
                reason=reason or f"Experiment transitioned to {to_status.value}.",
            )
        )
        return exp

    def get_experiment(self, experiment_id: str) -> ExperimentRecord:
        exp = self._experiments.get(experiment_id)
        if exp is None:
            raise ExperimentNotFoundError(f"Experiment '{experiment_id}' not found.")
        return exp

    def list_experiments(
        self,
        *,
        tenant_id: str | None = None,
        protocol_id: str | None = None,
    ) -> list[ExperimentRecord]:
        items = list(self._experiments.values())
        if tenant_id is not None:
            items = [e for e in items if e.tenant_id == tenant_id]
        if protocol_id is not None:
            items = [e for e in items if e.protocol_id == protocol_id]
        return items
