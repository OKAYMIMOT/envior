"""Pydantic models for the AI Operations Assistant (PR QA-34)."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
from uuid import uuid4

from pydantic import BaseModel, Field


class UserRole(str, Enum):
    ADMIN = "admin"
    STAFF = "staff"
    CASE_MANAGER = "case_manager"
    INTAKE_WORKER = "intake_worker"
    VOLUNTEER = "volunteer"
    READONLY = "readonly"


class QueryIntent(str, Enum):
    INVENTORY_SUMMARY = "inventory_summary"
    DISTRIBUTION_SUMMARY = "distribution_summary"
    STAFF_TASK_SUMMARY = "staff_task_summary"
    OPERATIONAL_REPORT = "operational_report"
    INTAKE_EXTRACTION = "intake_extraction"
    MISSING_INFO_CHECK = "missing_info_check"
    GENERAL_OPERATIONS = "general_operations"


class ProposalActionType(str, Enum):
    APPROVE_ASSISTANCE = "approve_assistance"
    DISTRIBUTE_RESOURCES = "distribute_resources"
    MODIFY_INVENTORY = "modify_inventory"
    SEND_EXTERNAL_COMMUNICATION = "send_external_communication"


class ProposalStatus(str, Enum):
    PENDING_HUMAN_APPROVAL = "pending_human_approval"
    APPROVED = "approved"
    REJECTED = "rejected"


class AuditOutcome(str, Enum):
    ALLOWED = "allowed"
    DENIED_PERMISSION = "denied_permission"
    BLOCKED_INJECTION = "blocked_injection"
    BLOCKED_AUTONOMOUS_ACTION = "blocked_autonomous_action"
    OUTPUT_VALIDATION_FAILED = "output_validation_failed"
    PROVIDER_FALLBACK = "provider_fallback"
    PROPOSAL_CREATED = "proposal_created"
    PROPOSAL_APPROVED = "proposal_approved"
    PROPOSAL_REJECTED = "proposal_rejected"


class AIModelConfig(BaseModel):
    provider: str = "harborlight-local-ops-llm"
    model_name: str = "gemini-hydrogen-low"
    temperature: float = 0.1
    max_tokens: int = 1024
    timeout_seconds: int = 15
    pii_minimization_enabled: bool = True
    prompt_injection_guard_enabled: bool = True
    output_validation_enabled: bool = True
    human_approval_required_for_changes: bool = True
    provider_available: bool = True
    allowed_read_tools: List[str] = Field(
        default_factory=lambda: [
            "inventory_summary",
            "distribution_summary",
            "staff_task_summary",
            "operational_report",
            "intake_extraction",
            "missing_info_check",
        ]
    )
    prohibited_autonomous_actions: List[str] = Field(
        default_factory=lambda: [
            "approve_assistance",
            "distribute_resources",
            "modify_inventory",
            "send_external_communication",
        ]
    )


class ProviderStatusUpdate(BaseModel):
    provider_available: bool
    reason: Optional[str] = None


class AIQueryRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=4000)
    intent: Optional[QueryIntent] = None
    actor_id: str = Field(default="staff-user", min_length=1)
    actor_role: UserRole = UserRole.STAFF


class AIQueryResponse(BaseModel):
    query_id: str = Field(default_factory=lambda: f"aiq-{uuid4().hex[:10]}")
    intent: QueryIntent
    answer: str
    data: Dict[str, Any] = Field(default_factory=dict)
    pii_redacted_count: int = 0
    sanitized_prompt_preview: str = ""
    provider_status: str = "online"
    output_validated: bool = True
    requires_human_approval: bool = False
    suggested_proposal_id: Optional[str] = None
    warnings: List[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class IntakeExtractionRequest(BaseModel):
    raw_notes: str = Field(..., min_length=1, max_length=6000)
    actor_id: str = Field(default="intake-staff", min_length=1)
    actor_role: UserRole = UserRole.INTAKE_WORKER


class IntakeExtractionResult(BaseModel):
    extraction_id: str = Field(default_factory=lambda: f"ext-{uuid4().hex[:10]}")
    extracted_fields: Dict[str, Any]
    missing_fields: List[str]
    follow_up_questions: List[str]
    pii_redacted_count: int
    sanitized_notes: str
    provider_status: str = "online"
    requires_human_verification: bool = True


class MissingInfoRequest(BaseModel):
    intake_record: Dict[str, Any]
    actor_id: str = Field(default="intake-staff", min_length=1)
    actor_role: UserRole = UserRole.INTAKE_WORKER


class MissingInfoResult(BaseModel):
    complete: bool
    missing_fields: List[str]
    follow_up_questions: List[str]
    checked_fields: List[str]


class ActionProposalCreate(BaseModel):
    action_type: ProposalActionType
    summary: str = Field(..., min_length=5, max_length=500)
    payload: Dict[str, Any] = Field(default_factory=dict)
    requested_by: str = Field(..., min_length=1)
    requested_by_role: UserRole = UserRole.STAFF


class ActionProposalDecision(BaseModel):
    approve: bool
    reviewer_id: str = Field(..., min_length=1)
    reviewer_role: UserRole = UserRole.ADMIN
    notes: str = Field(default="", max_length=500)


class ActionProposal(BaseModel):
    proposal_id: str = Field(default_factory=lambda: f"prop-{uuid4().hex[:10]}")
    action_type: ProposalActionType
    summary: str
    payload: Dict[str, Any] = Field(default_factory=dict)
    requested_by: str
    requested_by_role: UserRole
    status: ProposalStatus = ProposalStatus.PENDING_HUMAN_APPROVAL
    executed_autonomously: bool = False
    reviewer_id: Optional[str] = None
    reviewer_role: Optional[UserRole] = None
    decision_notes: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    decided_at: Optional[datetime] = None


class AIAuditEntry(BaseModel):
    audit_id: str = Field(default_factory=lambda: f"aud-{uuid4().hex[:10]}")
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    actor_id: str
    actor_role: str
    action: str
    tool_used: Optional[str] = None
    outcome: AuditOutcome
    pii_redacted_count: int = 0
    details: str = ""
