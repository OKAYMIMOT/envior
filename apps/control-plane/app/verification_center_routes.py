"""FastAPI Control Plane API and HTML UI routes for P6-07 Verification Center."""

from __future__ import annotations

import contextlib
from typing import Any

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import HTMLResponse

from app.durable_state import (
    delete_subsystem_snapshot,
    load_subsystem_snapshot,
    save_subsystem_snapshot,
)
from packages.common_models.verification_center import (
    DefectSeverity,
    EvidenceArtifactKind,
    InvalidateEvidenceRequest,
    VerificationCenterInput,
    VerificationCenterSnapshot,
    WaiverCreateRequest,
)
from packages.foundry_ui.verification_center import (
    L3_VERIFIED_CAPABILITIES,
    VerificationCenterRegistry,
    build_project_baseline_snapshot,
    render_verification_center_html,
)

router = APIRouter(tags=["verification-center"])

_REGISTRY = VerificationCenterRegistry()
_HYDRATED_ID: int | None = None
_SUBSYSTEM_KEY = "verification_center"


def _persist_registry(reg: VerificationCenterRegistry) -> None:
    with contextlib.suppress(Exception):
        sessions = [s.model_dump(mode="json") for s in reg.list_sessions()]
        inputs = {k: v.model_dump(mode="json") for k, v in reg._inputs.items()}
        save_subsystem_snapshot(_SUBSYSTEM_KEY, {"sessions": sessions, "inputs": inputs})


def _hydrate_registry(reg: VerificationCenterRegistry) -> None:
    global _HYDRATED_ID
    if id(reg) == _HYDRATED_ID:
        return
    _HYDRATED_ID = id(reg)
    with contextlib.suppress(Exception):
        snap = load_subsystem_snapshot(_SUBSYSTEM_KEY)
        if not snap or not isinstance(snap.get("sessions"), list):
            return
        for raw in snap["sessions"]:
            item = VerificationCenterSnapshot.model_validate(raw)
            reg._sessions[item.session_id] = item
        raw_inputs = snap.get("inputs")
        if isinstance(raw_inputs, dict):
            for sid, raw_inp in raw_inputs.items():
                reg._inputs[str(sid)] = VerificationCenterInput.model_validate(raw_inp)


def get_verification_center_registry() -> VerificationCenterRegistry:
    """Return the active VerificationCenterRegistry, hydrating from RDS/SQLite on startup."""
    _hydrate_registry(_REGISTRY)
    return _REGISTRY


def reset_verification_center_registry() -> VerificationCenterRegistry:
    """Reset the VerificationCenterRegistry and persisted snapshot (used in tests)."""
    global _REGISTRY, _HYDRATED_ID
    _REGISTRY = VerificationCenterRegistry()
    _HYDRATED_ID = id(_REGISTRY)
    with contextlib.suppress(Exception):
        delete_subsystem_snapshot(_SUBSYSTEM_KEY)
    return _REGISTRY


@router.get("/api/v1/verification-center/capabilities/l3")
def list_verification_center_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P6-07 Verification Center."""
    return L3_VERIFIED_CAPABILITIES


@router.post("/api/v1/verification-center/sessions", status_code=status.HTTP_201_CREATED)
def create_verification_center_session(payload: VerificationCenterInput) -> dict[str, Any]:
    """Create a Verification Center session strictly from independent verifier records."""
    reg = get_verification_center_registry()
    snapshot = reg.create_session(payload)
    _persist_registry(reg)
    return snapshot.model_dump(mode="json")


@router.get("/api/v1/verification-center/sessions")
def list_verification_center_sessions() -> list[dict[str, Any]]:
    """List summaries of all Verification Center sessions."""
    sessions = get_verification_center_registry().list_sessions()
    return [
        {
            "session_id": s.session_id,
            "project_slug": s.project_slug,
            "release_version": s.release_version,
            "evaluated_at": s.evaluated_at,
            "decision": s.readiness.decision.value,
            "headline_state": s.readiness.headline_state.value,
            "is_ready": s.readiness.is_ready,
            "critical_failures_present": s.readiness.critical_failures_present,
            "aggregate_score_suppressed": s.readiness.aggregate_score_suppressed,
            "gate_counts": s.gate_counts.model_dump(mode="json"),
            "evidence_count": len(s.evidence_items),
            "defect_count": len(s.defects),
        }
        for s in sessions
    ]


@router.get("/api/v1/verification-center/sessions/{session_id}")
def get_verification_center_session(session_id: str) -> dict[str, Any]:
    """Retrieve a full Verification Center snapshot by session ID."""
    snapshot = get_verification_center_registry().get_session(session_id)
    if snapshot is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Verification Center session '{session_id}' not found.",
        )
    return snapshot.model_dump(mode="json")


@router.get("/api/v1/verification-center/sessions/{session_id}/matrix")
def get_requirement_gate_matrix(session_id: str) -> dict[str, Any]:
    """Return the requirement-to-gate matrix and explicit state counts."""
    snapshot = get_verification_center_registry().get_session(session_id)
    if snapshot is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Verification Center session '{session_id}' not found.",
        )
    return {
        "session_id": snapshot.session_id,
        "backed_by_independent_verifier": snapshot.backed_by_independent_verifier,
        "untrusted_builder_claims_ignored": snapshot.untrusted_builder_claims_ignored,
        "gate_counts": snapshot.gate_counts.model_dump(mode="json"),
        "requirement_counts": snapshot.requirement_counts.model_dump(mode="json"),
        "matrix_gate_ids": snapshot.matrix_gate_ids,
        "rows": [row.model_dump(mode="json") for row in snapshot.requirement_matrix],
    }


@router.get("/api/v1/verification-center/sessions/{session_id}/evidence")
def list_session_evidence(
    session_id: str,
    kind: EvidenceArtifactKind | None = Query(default=None),
    gate_id: str | None = Query(default=None),
) -> dict[str, Any]:
    """List inspectable evidence artifacts (screenshots, traces, logs, reports)."""
    try:
        items = get_verification_center_registry().list_evidence(
            session_id, kind=kind, gate_id=gate_id
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return {
        "session_id": session_id,
        "count": len(items),
        "items": [item.model_dump(mode="json") for item in items],
    }


@router.get("/api/v1/verification-center/sessions/{session_id}/evidence/{artifact_id}")
def open_evidence_artifact(session_id: str, artifact_id: str) -> dict[str, Any]:
    """Open the underlying evidence record, metadata, and provenance behind a result."""
    try:
        detail = get_verification_center_registry().open_evidence(session_id, artifact_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return detail.model_dump(mode="json")


@router.get("/api/v1/verification-center/sessions/{session_id}/defects")
def list_session_defects(
    session_id: str,
    severity: DefectSeverity | None = Query(default=None),
) -> dict[str, Any]:
    """List defects with severity classification and remediation links."""
    snapshot = get_verification_center_registry().get_session(session_id)
    if snapshot is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Verification Center session '{session_id}' not found.",
        )
    defects = snapshot.defects
    if severity is not None:
        defects = [d for d in defects if d.severity == severity]
    return {
        "session_id": session_id,
        "count": len(defects),
        "defects": [d.model_dump(mode="json") for d in defects],
    }


@router.get("/api/v1/verification-center/sessions/{session_id}/readiness")
def get_release_readiness_explanation(session_id: str) -> dict[str, Any]:
    """Return the transparent release readiness explanation (never hiding critical failures)."""
    snapshot = get_verification_center_registry().get_session(session_id)
    if snapshot is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Verification Center session '{session_id}' not found.",
        )
    return snapshot.readiness.model_dump(mode="json")


@router.post("/api/v1/verification-center/sessions/{session_id}/waivers")
def record_verification_waiver(
    session_id: str,
    payload: WaiverCreateRequest,
) -> dict[str, Any]:
    """Record an explicit, time-bound waiver with rationale and server-enforced policy checks."""
    reg = get_verification_center_registry()
    try:
        snapshot = reg.record_waiver(session_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    _persist_registry(reg)
    return snapshot.model_dump(mode="json")


@router.post("/api/v1/verification-center/sessions/{session_id}/invalidate")
def invalidate_verification_evidence(
    session_id: str,
    payload: InvalidateEvidenceRequest,
) -> dict[str, Any]:
    """Mark prior session evidence STALE against a new commit/build identity."""
    reg = get_verification_center_registry()
    try:
        snapshot = reg.invalidate_session(session_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    _persist_registry(reg)
    return snapshot.model_dump(mode="json")


@router.get("/api/v1/projects/{project_id}/verification-center")
def get_project_verification_center(project_id: str) -> dict[str, Any]:
    """Return the canonical UI-12 Verification Center snapshot for a project.

    If no independent verifier session has been recorded yet, returns an honest NOT_RUN
    baseline snapshot (never collapsing NOT_RUN into PASS).
    """
    registry = get_verification_center_registry()
    snapshot = registry.get_latest_for_project(project_id)
    if snapshot is None:
        snapshot = build_project_baseline_snapshot(project_id)
    return snapshot.model_dump(mode="json")


@router.get("/ui/verification-center", response_class=HTMLResponse)
def verification_center_ui(session_id: str | None = Query(default=None)) -> HTMLResponse:
    """Serve the Verification Center HTML UI."""
    registry = get_verification_center_registry()
    snapshot = registry.get_session(session_id) if session_id else None
    if snapshot is None:
        all_sessions = registry.list_sessions()
        snapshot = all_sessions[0] if all_sessions else None
    return HTMLResponse(content=render_verification_center_html(snapshot))


@router.get("/ui/projects/{project_id}/verification", response_class=HTMLResponse)
def project_verification_center_ui(project_id: str) -> HTMLResponse:
    """Serve the canonical UI-12 project-scoped Verification Center HTML view."""
    registry = get_verification_center_registry()
    snapshot = registry.get_latest_for_project(project_id)
    if snapshot is None:
        snapshot = build_project_baseline_snapshot(project_id)
    return HTMLResponse(content=render_verification_center_html(snapshot))
