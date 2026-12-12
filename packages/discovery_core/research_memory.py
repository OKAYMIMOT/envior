"""Research memory and learning records for Discovery Core (PR 1.14)."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

from packages.discovery_contracts.api_contracts import APIErrorCode
from packages.discovery_core.errors import DiscoveryServiceError


class MemoryKind(str, Enum):
    DOCUMENT = "document"
    KNOWLEDGE = "knowledge"
    EXPERIMENTAL = "experimental"


class OutcomeStatus(str, Enum):
    VALIDATED = "validated"
    FAILED = "failed"
    NULL_RESULT = "null_result"
    UNVERIFIED = "unverified"
    SUPERSEDED = "superseded"


class MemoryReference(BaseModel):
    ref_type: str
    ref_id: str
    uri: str | None = None
    notes: str = ""


class ContextOfValidity(BaseModel):
    domain: str = ""
    conditions: dict[str, Any] = Field(default_factory=dict)
    valid_from: str | None = None
    valid_until: str | None = None
    assumptions: list[str] = Field(default_factory=list)


class ProvenanceRecord(BaseModel):
    source_id: str = ""
    created_by: str = ""
    created_at: str
    references: list[MemoryReference] = Field(default_factory=list)


class LearningRecord(BaseModel):
    record_id: str
    tenant_id: str
    kind: MemoryKind
    title: str
    summary: str
    outcome_status: OutcomeStatus
    is_validated_rule: bool
    hypothesis_id: str | None = None
    experiment_id: str | None = None
    document_id: str | None = None
    knowledge_node_id: str | None = None
    failure_reason: str | None = None
    null_result_details: str | None = None
    superseded_by_id: str | None = None
    supersedes_id: str | None = None
    context_of_validity: ContextOfValidity = Field(default_factory=ContextOfValidity)
    provenance: ProvenanceRecord
    tags: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    updated_at: str


class CreateLearningRecordRequest(BaseModel):
    kind: MemoryKind
    title: str
    summary: str
    outcome_status: OutcomeStatus = OutcomeStatus.UNVERIFIED
    hypothesis_id: str | None = None
    experiment_id: str | None = None
    document_id: str | None = None
    knowledge_node_id: str | None = None
    failure_reason: str | None = None
    null_result_details: str | None = None
    supersedes_id: str | None = None
    context_of_validity: ContextOfValidity = Field(default_factory=ContextOfValidity)
    references: list[MemoryReference] = Field(default_factory=list)
    source_id: str = ""
    tags: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class SupersedeLearningRecordRequest(BaseModel):
    new_record: CreateLearningRecordRequest
    reason: str = ""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ResearchMemoryStore:
    """In-memory store for research memory and learning records with provenance."""

    def __init__(self) -> None:
        self._records: dict[str, LearningRecord] = {}

    def create_record(
        self,
        tenant_id: str,
        actor_id: str,
        req: CreateLearningRecordRequest,
    ) -> LearningRecord:
        if not req.title.strip():
            raise DiscoveryServiceError(
                code=APIErrorCode.INVALID_REQUEST,
                message="Learning record title must not be empty.",
                status_code=400,
            )
        if not req.summary.strip():
            raise DiscoveryServiceError(
                code=APIErrorCode.INVALID_REQUEST,
                message="Learning record summary must not be empty.",
                status_code=400,
            )

        now = _utc_now_iso()
        record_id = f"mem_{uuid4().hex[:12]}"

        if req.supersedes_id:
            target = self._get_for_tenant(tenant_id, req.supersedes_id)
            target.outcome_status = OutcomeStatus.SUPERSEDED
            target.is_validated_rule = False
            target.superseded_by_id = record_id
            target.updated_at = now

        is_validated = req.outcome_status == OutcomeStatus.VALIDATED

        record = LearningRecord(
            record_id=record_id,
            tenant_id=tenant_id,
            kind=req.kind,
            title=req.title,
            summary=req.summary,
            outcome_status=req.outcome_status,
            is_validated_rule=is_validated,
            hypothesis_id=req.hypothesis_id,
            experiment_id=req.experiment_id,
            document_id=req.document_id,
            knowledge_node_id=req.knowledge_node_id,
            failure_reason=req.failure_reason,
            null_result_details=req.null_result_details,
            supersedes_id=req.supersedes_id,
            context_of_validity=req.context_of_validity,
            provenance=ProvenanceRecord(
                source_id=req.source_id,
                created_by=actor_id,
                created_at=now,
                references=list(req.references),
            ),
            tags=list(req.tags),
            metadata=dict(req.metadata),
            updated_at=now,
        )
        self._records[record_id] = record
        return record

    def get_record(self, tenant_id: str, record_id: str) -> LearningRecord:
        return self._get_for_tenant(tenant_id, record_id)

    def list_records(
        self,
        tenant_id: str,
        kind: MemoryKind | None = None,
        outcome_status: OutcomeStatus | None = None,
        validated_only: bool = False,
        include_superseded: bool = True,
        tag: str | None = None,
        query: str | None = None,
    ) -> list[LearningRecord]:
        results: list[LearningRecord] = []
        q = query.strip().lower() if query else ""

        for rec in self._records.values():
            if rec.tenant_id != tenant_id:
                continue
            if kind is not None and rec.kind != kind:
                continue
            if outcome_status is not None and rec.outcome_status != outcome_status:
                continue
            if validated_only and not rec.is_validated_rule:
                continue
            if not include_superseded and rec.outcome_status == OutcomeStatus.SUPERSEDED:
                continue
            if tag and tag not in rec.tags:
                continue
            if q:
                haystack = " ".join(
                    [
                        rec.title,
                        rec.summary,
                        rec.failure_reason or "",
                        rec.null_result_details or "",
                        " ".join(rec.tags),
                    ]
                ).lower()
                if q not in haystack:
                    continue
            results.append(rec)

        return results

    def supersede_record(
        self,
        tenant_id: str,
        actor_id: str,
        target_record_id: str,
        req: SupersedeLearningRecordRequest,
    ) -> tuple[LearningRecord, LearningRecord]:
        target = self._get_for_tenant(tenant_id, target_record_id)
        new_req = req.new_record.model_copy(update={"supersedes_id": target_record_id})
        if req.reason:
            meta = dict(new_req.metadata)
            meta["supersession_reason"] = req.reason
            new_req = new_req.model_copy(update={"metadata": meta})
        new_record = self.create_record(tenant_id, actor_id, new_req)
        return target, new_record

    def _get_for_tenant(self, tenant_id: str, record_id: str) -> LearningRecord:
        rec = self._records.get(record_id)
        if rec is None or rec.tenant_id != tenant_id:
            raise DiscoveryServiceError(
                code=APIErrorCode.NOT_FOUND,
                message=f"Learning record '{record_id}' not found.",
                status_code=404,
            )
        return rec
