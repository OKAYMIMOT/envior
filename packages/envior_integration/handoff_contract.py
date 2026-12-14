"""Formal versioned Discovery-to-ENVIOR Integration Handoff Contract (PR 3).

Carries full provenance, validation assessments, architecture documents, PR
dependencies, and governance policies from Discovery to ENVIOR, and correlates
ENVIOR's receipt, durable project/job IDs, progress, and final result back to
the original investigation and opportunity IDs.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

HANDOFF_CONTRACT_VERSION = "2.0.0"

_FORBIDDEN_PLACEHOLDERS = ("placeholder", "todo", "tbd", "dummy", "fake", "xxx")


def _reject_placeholder(value: str, field_name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be empty")
    lower = cleaned.lower()
    if any(tok in lower for tok in _FORBIDDEN_PLACEHOLDERS):
        raise ValueError(f"{field_name} contains forbidden placeholder token: {value!r}")
    return cleaned


class HandoffStatus(StrEnum):
    RECEIVED = "received"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"


class SourceEvidenceRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    source_id: str
    evidence_id: str
    uri: str
    reliability_score: float = Field(ge=0.0, le=1.0)


class ValidationAssessment(BaseModel):
    model_config = ConfigDict(frozen=True)

    confidence_score: float = Field(ge=0.0, le=1.0)
    triangulated_sources: int = Field(ge=1)
    uncertainty_notes: list[str] = Field(min_length=1)
    verdict: str = "validated"


class GovernancePolicies(BaseModel):
    model_config = ConfigDict(frozen=True)

    allowed_planning_model: str = "gemini-neon-low"
    allowed_task_model: str = "gemini-hydrogen-low"
    max_budget_usd: float = Field(gt=0.0)
    max_duration_minutes: int = Field(ge=1)
    require_human_approval: bool = True


class DiscoveryHandoffContract(BaseModel):
    """Formal versioned handoff payload from Discovery to ENVIOR."""

    model_config = ConfigDict(frozen=True)

    schema_version: str = HANDOFF_CONTRACT_VERSION
    investigation_id: str
    opportunity_id: str
    research_questions: list[str] = Field(min_length=1)
    evidence_refs: list[SourceEvidenceRef] = Field(min_length=1)
    validation: ValidationAssessment
    problem_statement: str = Field(min_length=15)
    affected_users: list[str] = Field(min_length=1)
    requirements: list[str] = Field(min_length=1)
    acceptance_criteria: list[str] = Field(min_length=1)
    architecture_docs: dict[str, str] = Field(min_length=1)
    pr_dependencies: dict[str, list[str]] = Field(default_factory=dict)
    execution_constraints: list[str] = Field(default_factory=list)
    policies: GovernancePolicies

    @field_validator("investigation_id", "opportunity_id")
    @classmethod
    def _validate_ids(cls, v: str, info: Any) -> str:
        return _reject_placeholder(v, str(info.field_name))


class HandoffReceipt(BaseModel):
    model_config = ConfigDict(frozen=True)

    schema_version: str = HANDOFF_CONTRACT_VERSION
    investigation_id: str
    opportunity_id: str
    envior_project_id: str
    envior_job_id: str
    status: HandoffStatus
    received_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class HandoffResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    schema_version: str = HANDOFF_CONTRACT_VERSION
    investigation_id: str
    opportunity_id: str
    envior_project_id: str
    envior_job_id: str
    status: HandoffStatus
    progress_pct: int = Field(ge=0, le=100)
    summary: str
    artifacts: list[str] = Field(default_factory=list)
    completed_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class DiscoveryEnviorHandoffBroker:
    """Tracks Discovery -> ENVIOR handoffs, progress, and correlated final results."""

    def __init__(self) -> None:
        self._receipts: dict[str, HandoffReceipt] = {}
        self._results: dict[str, HandoffResult] = {}

    def submit(self, handoff: DiscoveryHandoffContract) -> HandoffReceipt:
        key = f"{handoff.investigation_id}:{handoff.opportunity_id}"
        if key in self._receipts:
            return self._receipts[key]
        receipt = HandoffReceipt(
            investigation_id=handoff.investigation_id,
            opportunity_id=handoff.opportunity_id,
            envior_project_id=f"proj-{uuid.uuid4().hex[:10]}",
            envior_job_id=f"job-{uuid.uuid4().hex[:10]}",
            status=HandoffStatus.RECEIVED,
        )
        self._receipts[key] = receipt
        self._results[receipt.envior_job_id] = HandoffResult(
            investigation_id=receipt.investigation_id,
            opportunity_id=receipt.opportunity_id,
            envior_project_id=receipt.envior_project_id,
            envior_job_id=receipt.envior_job_id,
            status=HandoffStatus.RECEIVED,
            progress_pct=0,
            summary="Handoff acknowledged by ENVIOR.",
        )
        return receipt

    def record_progress(
        self,
        job_id: str,
        *,
        status: HandoffStatus,
        progress_pct: int,
        summary: str,
        artifacts: list[str] | None = None,
    ) -> HandoffResult:
        prev = self._results[job_id]
        updated = HandoffResult(
            investigation_id=prev.investigation_id,
            opportunity_id=prev.opportunity_id,
            envior_project_id=prev.envior_project_id,
            envior_job_id=prev.envior_job_id,
            status=status,
            progress_pct=progress_pct,
            summary=summary,
            artifacts=list(artifacts or prev.artifacts),
        )
        self._results[job_id] = updated
        return updated

    def get_result(self, job_id: str) -> HandoffResult:
        return self._results[job_id]
