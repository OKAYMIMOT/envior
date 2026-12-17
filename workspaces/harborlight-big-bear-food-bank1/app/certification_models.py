"""Pydantic models for PR QA-45 — Final Production Readiness Certification."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

CertificationStatus = Literal[
    "PASS",
    "FAIL",
    "BLOCKED",
    "NOT VERIFIED",
    "NOT APPLICABLE",
]

ReadinessDimension = Literal[
    "technical_readiness",
    "operational_readiness",
    "organizational_authorization",
]

RiskSeverity = Literal["low", "medium", "high", "critical"]
RiskStatus = Literal["open", "mitigated", "accepted"]

FinalRecommendation = Literal[
    "GO",
    "CONDITIONAL_GO",
    "BLOCKED_PENDING_APPROVAL",
    "NO_GO",
]


class EvidenceItem(BaseModel):
    evidence_id: str
    key: str
    title: str
    dimension: ReadinessDimension
    status: CertificationStatus
    summary: str
    evidence_ref: str = ""
    verified_by: str | None = None
    verified_at: datetime | None = None
    notes: str = ""


class EvidenceUpdateRequest(BaseModel):
    status: CertificationStatus
    summary: str | None = None
    evidence_ref: str | None = None
    verified_by: str | None = None
    notes: str | None = None


class OutstandingRisk(BaseModel):
    risk_id: str
    title: str
    dimension: ReadinessDimension
    severity: RiskSeverity
    status: RiskStatus = "open"
    mitigation: str = ""
    owner: str = ""
    created_at: datetime


class OutstandingRiskCreate(BaseModel):
    title: str = Field(..., min_length=3, max_length=200)
    dimension: ReadinessDimension
    severity: RiskSeverity = "medium"
    mitigation: str = ""
    owner: str = ""


class OutstandingRiskUpdate(BaseModel):
    status: RiskStatus | None = None
    severity: RiskSeverity | None = None
    mitigation: str | None = None
    owner: str | None = None


class ExternalApproval(BaseModel):
    approval_id: str
    authority: str
    approver_name: str
    approver_title: str
    status: CertificationStatus
    decision_notes: str = ""
    decided_at: datetime | None = None


class ExternalApprovalUpdate(BaseModel):
    status: CertificationStatus
    approver_name: str | None = None
    approver_title: str | None = None
    decision_notes: str | None = None


class MetadataUpdateRequest(BaseModel):
    candidate_commit_sha: str | None = None
    deployment_environment: str | None = None


class DimensionSummary(BaseModel):
    dimension: ReadinessDimension
    label: str
    total_items: int
    pass_count: int
    fail_count: int
    blocked_count: int
    not_verified_count: int
    not_applicable_count: int
    status: CertificationStatus


class CertificationReportSummary(BaseModel):
    candidate_commit_sha: str
    deployment_environment: str
    generated_at: datetime
    technical_readiness: DimensionSummary
    operational_readiness: DimensionSummary
    organizational_authorization: DimensionSummary
    open_risks_count: int
    critical_open_risks_count: int
    external_approvals_pending_count: int
    final_recommendation: FinalRecommendation
    recommendation_rationale: str
    evidence_items: list[EvidenceItem]
    outstanding_risks: list[OutstandingRisk]
    external_approvals: list[ExternalApproval]
