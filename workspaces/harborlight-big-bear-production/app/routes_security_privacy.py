"""FastAPI routes for Security and Privacy Approval (PR 1.20 — 9.2)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.security_privacy import (
    ApprovalType,
    FlowReviewStatus,
    MfaRequiredError,
    UnreviewedExternalTransferError,
    redact_sensitive_payload,
    security_privacy_service,
)

router = APIRouter(prefix="/api/v1/security-privacy", tags=["security-privacy"])


class ReviewDataFlowRequest(BaseModel):
    status: FlowReviewStatus
    reviewer: str = Field(..., min_length=1, max_length=128)
    dpa_in_place: bool | None = None
    notes: str = Field(default="", max_length=500)


class CreateSessionRequest(BaseModel):
    user_id: str = Field(..., min_length=1, max_length=128)
    role: str = Field(..., min_length=1, max_length=64)
    mfa_verified: bool = False
    ttl_minutes: int | None = Field(default=None, ge=1, le=480)


class RevokeSessionRequest(BaseModel):
    actor: str = Field(..., min_length=1, max_length=128)
    reason: str = Field(default="manual_revocation", max_length=256)


class OffboardStaffRequest(BaseModel):
    user_id: str = Field(..., min_length=1, max_length=128)
    actor: str = Field(..., min_length=1, max_length=128)
    reason: str = Field(default="staff_offboarding", max_length=256)


class RedactPayloadRequest(BaseModel):
    payload: dict[str, Any]


class RecordApprovalRequest(BaseModel):
    approval_type: ApprovalType
    approver_name: str = Field(..., min_length=1, max_length=128)
    approver_role: str = Field(..., min_length=1, max_length=128)
    organization: str = Field(..., min_length=1, max_length=128)
    approved: bool
    notes: str = Field(default="", max_length=500)
    commit_sha: str | None = Field(default=None, max_length=64)


@router.get("/readiness")
def get_live_data_readiness() -> dict[str, Any]:
    return security_privacy_service.evaluate_live_data_readiness()


@router.get("/inventory")
def get_data_inventory() -> dict[str, Any]:
    items = security_privacy_service.get_inventory()
    return {"items": [i.model_dump(mode="json") for i in items], "count": len(items)}


@router.get("/data-flows")
def get_data_flows() -> dict[str, Any]:
    flows = security_privacy_service.get_data_flows()
    return {"flows": [f.model_dump(mode="json") for f in flows], "count": len(flows)}


@router.post("/data-flows/{flow_id}/review")
def review_data_flow(flow_id: str, req: ReviewDataFlowRequest) -> dict[str, Any]:
    try:
        flow = security_privacy_service.review_data_flow(
            flow_id=flow_id,
            status=req.status,
            reviewer=req.reviewer,
            dpa_in_place=req.dpa_in_place,
            notes=req.notes,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return flow.model_dump(mode="json")


@router.post("/data-flows/{flow_id}/check-transfer")
def check_external_transfer(flow_id: str, actor: str = "system") -> dict[str, Any]:
    try:
        flow = security_privacy_service.assert_external_transfer_allowed(flow_id, actor=actor)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except UnreviewedExternalTransferError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return {"allowed": True, "flow_id": flow.flow_id, "vendor": flow.vendor}


@router.get("/threat-model")
def get_threat_model() -> dict[str, Any]:
    threats = security_privacy_service.get_threat_model()
    return {"threats": [t.model_dump(mode="json") for t in threats], "count": len(threats)}


@router.get("/access-matrix")
def get_access_matrix() -> dict[str, Any]:
    roles = security_privacy_service.get_access_matrix()
    return {"roles": [r.model_dump(mode="json") for r in roles], "count": len(roles)}


@router.get("/encryption")
def get_encryption_posture() -> dict[str, Any]:
    posture = security_privacy_service.get_encryption_posture()
    return {"components": [e.model_dump(mode="json") for e in posture], "count": len(posture)}


@router.get("/privacy-notice")
def get_privacy_notice_and_incident_plan() -> dict[str, Any]:
    return {
        "privacy_notice": security_privacy_service.get_privacy_notice().model_dump(mode="json"),
        "incident_response_plan": security_privacy_service.get_incident_plan().model_dump(mode="json"),
    }


@router.post("/sessions", status_code=status.HTTP_201_CREATED)
def create_staff_session(req: CreateSessionRequest) -> dict[str, Any]:
    try:
        session = security_privacy_service.create_session(
            user_id=req.user_id,
            role=req.role,
            mfa_verified=req.mfa_verified,
            ttl_minutes=req.ttl_minutes,
        )
    except KeyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except MfaRequiredError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return session.model_dump(mode="json")


@router.post("/sessions/{session_id}/revoke")
def revoke_staff_session(session_id: str, req: RevokeSessionRequest) -> dict[str, Any]:
    try:
        session = security_privacy_service.revoke_session(
            session_id=session_id,
            actor=req.actor,
            reason=req.reason,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return session.model_dump(mode="json")


@router.post("/offboard")
def offboard_staff(req: OffboardStaffRequest) -> dict[str, Any]:
    return security_privacy_service.offboard_staff(
        user_id=req.user_id,
        actor=req.actor,
        reason=req.reason,
    )


@router.post("/redact")
def redact_payload(req: RedactPayloadRequest) -> dict[str, Any]:
    return {"redacted": redact_sensitive_payload(req.payload)}


@router.post("/approvals", status_code=status.HTTP_201_CREATED)
def record_approval(req: RecordApprovalRequest) -> dict[str, Any]:
    record = security_privacy_service.record_approval(
        approval_type=req.approval_type,
        approver_name=req.approver_name,
        approver_role=req.approver_role,
        organization=req.organization,
        approved=req.approved,
        notes=req.notes,
        commit_sha=req.commit_sha,
    )
    return record.model_dump(mode="json")


@router.get("/approvals")
def list_approvals() -> dict[str, Any]:
    approvals = security_privacy_service.get_approvals()
    return {"approvals": [a.model_dump(mode="json") for a in approvals], "count": len(approvals)}


@router.get("/audit")
def list_security_audit() -> dict[str, Any]:
    events = security_privacy_service.get_audit_log()
    return {"events": [e.model_dump(mode="json") for e in events], "count": len(events)}
