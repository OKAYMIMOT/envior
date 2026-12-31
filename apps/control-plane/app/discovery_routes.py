"""PR 1.8: Versioned Discovery API (/api/v1/discovery) for sources, claims,
evidence, investigations, graph queries, and memory."""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.auth import require_permission
from app.durable_state import save_subsystem_snapshot
from packages.common_models.rbac import Permission, Role
from packages.discovery_contracts.api_contracts import API_VERSION, APIErrorCode
from packages.discovery_contracts.models import SCHEMA_VERSION
from packages.network_orchestration.live_discovery_specialists import (
    run_live_specialist_investigation,
)

router = APIRouter(
    prefix="/api/v1/discovery",
    tags=["discovery"],
    responses={
        401: {"description": "Unauthorized"},
        403: {"description": "Forbidden"},
        404: {"description": "Not Found"},
        409: {"description": "Conflict"},
    },
)


class SpecialistInvestigateRequest(BaseModel):
    topic: str = Field(min_length=3, max_length=300)
    enable_live_network: bool = True


@router.post("/specialists/investigate")
def run_live_discovery_specialists(
    payload: SpecialistInvestigateRequest,
    _role: WriteRole,
) -> dict[str, Any]:
    """Run all 7 live Discovery specialists (GitHub/arXiv/HN + L3 Catalog + Ollama)."""
    inv_id = f"inv-{uuid.uuid4().hex[:10]}"
    dossier = run_live_specialist_investigation(
        inv_id,
        payload.topic.strip(),
        enable_live_network=payload.enable_live_network,
    )
    data = dossier.model_dump(mode="json")
    with contextlib.suppress(Exception):
        save_subsystem_snapshot("discovery_specialists_latest", data)
    return data


ReadRole = Annotated[Role, Depends(require_permission(Permission.ENV_CREATE))]
WriteRole = Annotated[Role, Depends(require_permission(Permission.ENV_CREATE))]


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _api_error(status_code: int, code: APIErrorCode, message: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"code": code.value, "message": message},
    )


def _paginate(items: list[Any], limit: int, offset: int) -> dict[str, Any]:
    total = len(items)
    sliced = items[offset : offset + limit]
    return {
        "items": sliced,
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(sliced) < total,
    }


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class PaginatedResponse(BaseModel):
    items: list[dict[str, Any]]
    total: int
    limit: int
    offset: int
    has_more: bool


class SourceCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    uri: str = Field(min_length=1, max_length=2000)
    source_type: str = Field(default="web", min_length=1, max_length=64)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ClaimCreate(BaseModel):
    statement: str = Field(min_length=1, max_length=2000)
    source_id: str = Field(min_length=1)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    status: str = Field(default="proposed", min_length=1, max_length=32)


class EvidenceCreate(BaseModel):
    claim_id: str = Field(min_length=1)
    source_id: str = Field(min_length=1)
    excerpt: str = Field(min_length=1, max_length=5000)
    support_type: str = Field(default="supports", min_length=1, max_length=32)


class InvestigationCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    hypothesis: str = Field(min_length=1, max_length=2000)
    status: str = Field(default="open", min_length=1, max_length=32)


class GraphNodeCreate(BaseModel):
    label: str = Field(min_length=1, max_length=200)
    node_type: str = Field(min_length=1, max_length=64)
    properties: dict[str, Any] = Field(default_factory=dict)


class GraphEdgeCreate(BaseModel):
    source_node_id: str = Field(min_length=1)
    target_node_id: str = Field(min_length=1)
    relation: str = Field(min_length=1, max_length=64)
    properties: dict[str, Any] = Field(default_factory=dict)


class MemoryEntryCreate(BaseModel):
    key: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=10000)
    category: str = Field(default="finding", min_length=1, max_length=64)
    evidence_ids: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# In-memory store (resettable for tests)
# ---------------------------------------------------------------------------

_STORE: dict[str, dict[str, dict[str, Any]]] = {
    "sources": {},
    "claims": {},
    "evidence": {},
    "investigations": {},
    "graph_nodes": {},
    "graph_edges": {},
    "memory": {},
}


def reset_discovery_store() -> None:
    """Clear all in-memory discovery API state (used in tests)."""
    for bucket in _STORE.values():
        bucket.clear()


# ---------------------------------------------------------------------------
# Contract / Metadata
# ---------------------------------------------------------------------------


@router.get("/contract", summary="Get Discovery API contract metadata")
def get_contract(_role: ReadRole) -> dict[str, str]:
    """Return the active Discovery API version and schema version."""
    return {"api_version": API_VERSION, "schema_version": SCHEMA_VERSION}


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------


@router.post("/sources", status_code=status.HTTP_201_CREATED, summary="Register a discovery source")
def create_source(payload: SourceCreate, _role: WriteRole) -> dict[str, Any]:
    record = {
        "id": _new_id("src"),
        "title": payload.title,
        "uri": payload.uri,
        "source_type": payload.source_type,
        "metadata": payload.metadata,
        "created_at": _utcnow().isoformat(),
    }
    _STORE["sources"][record["id"]] = record
    return record


@router.get("/sources", response_model=PaginatedResponse, summary="List discovery sources")
def list_sources(
    _role: ReadRole,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    return _paginate(list(_STORE["sources"].values()), limit, offset)


@router.get("/sources/{source_id}", summary="Get a discovery source by ID")
def get_source(source_id: str, _role: ReadRole) -> dict[str, Any]:
    record = _STORE["sources"].get(source_id)
    if record is None:
        raise _api_error(
            status.HTTP_404_NOT_FOUND, APIErrorCode.NOT_FOUND, f"Source {source_id!r} not found."
        )
    return record


# ---------------------------------------------------------------------------
# Claims
# ---------------------------------------------------------------------------


@router.post("/claims", status_code=status.HTTP_201_CREATED, summary="Create a discovery claim")
def create_claim(payload: ClaimCreate, _role: WriteRole) -> dict[str, Any]:
    if payload.source_id not in _STORE["sources"]:
        raise _api_error(
            status.HTTP_404_NOT_FOUND,
            APIErrorCode.NOT_FOUND,
            f"Source {payload.source_id!r} not found.",
        )
    record = {
        "id": _new_id("clm"),
        "statement": payload.statement,
        "source_id": payload.source_id,
        "confidence": payload.confidence,
        "status": payload.status,
        "created_at": _utcnow().isoformat(),
    }
    _STORE["claims"][record["id"]] = record
    return record


@router.get("/claims", response_model=PaginatedResponse, summary="List discovery claims")
def list_claims(
    _role: ReadRole,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    return _paginate(list(_STORE["claims"].values()), limit, offset)


@router.get("/claims/{claim_id}", summary="Get a discovery claim by ID")
def get_claim(claim_id: str, _role: ReadRole) -> dict[str, Any]:
    record = _STORE["claims"].get(claim_id)
    if record is None:
        raise _api_error(
            status.HTTP_404_NOT_FOUND, APIErrorCode.NOT_FOUND, f"Claim {claim_id!r} not found."
        )
    return record


# ---------------------------------------------------------------------------
# Evidence
# ---------------------------------------------------------------------------


@router.post("/evidence", status_code=status.HTTP_201_CREATED, summary="Attach evidence to a claim")
def create_evidence(payload: EvidenceCreate, _role: WriteRole) -> dict[str, Any]:
    if payload.claim_id not in _STORE["claims"]:
        raise _api_error(
            status.HTTP_404_NOT_FOUND,
            APIErrorCode.NOT_FOUND,
            f"Claim {payload.claim_id!r} not found.",
        )
    if payload.source_id not in _STORE["sources"]:
        raise _api_error(
            status.HTTP_404_NOT_FOUND,
            APIErrorCode.NOT_FOUND,
            f"Source {payload.source_id!r} not found.",
        )
    record = {
        "id": _new_id("evd"),
        "claim_id": payload.claim_id,
        "source_id": payload.source_id,
        "excerpt": payload.excerpt,
        "support_type": payload.support_type,
        "created_at": _utcnow().isoformat(),
    }
    _STORE["evidence"][record["id"]] = record
    return record


@router.get("/evidence", response_model=PaginatedResponse, summary="List evidence items")
def list_evidence(
    _role: ReadRole,
    claim_id: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    items = list(_STORE["evidence"].values())
    if claim_id is not None:
        items = [item for item in items if item["claim_id"] == claim_id]
    return _paginate(items, limit, offset)


@router.get("/evidence/{evidence_id}", summary="Get an evidence item by ID")
def get_evidence(evidence_id: str, _role: ReadRole) -> dict[str, Any]:
    record = _STORE["evidence"].get(evidence_id)
    if record is None:
        raise _api_error(
            status.HTTP_404_NOT_FOUND,
            APIErrorCode.NOT_FOUND,
            f"Evidence {evidence_id!r} not found.",
        )
    return record


# ---------------------------------------------------------------------------
# Investigations
# ---------------------------------------------------------------------------


@router.post(
    "/investigations", status_code=status.HTTP_201_CREATED, summary="Create an investigation"
)
def create_investigation(payload: InvestigationCreate, _role: WriteRole) -> dict[str, Any]:
    record = {
        "id": _new_id("inv"),
        "title": payload.title,
        "hypothesis": payload.hypothesis,
        "status": payload.status,
        "created_at": _utcnow().isoformat(),
    }
    _STORE["investigations"][record["id"]] = record
    return record


@router.get("/investigations", response_model=PaginatedResponse, summary="List investigations")
def list_investigations(
    _role: ReadRole,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    return _paginate(list(_STORE["investigations"].values()), limit, offset)


@router.get("/investigations/{investigation_id}", summary="Get an investigation by ID")
def get_investigation(investigation_id: str, _role: ReadRole) -> dict[str, Any]:
    record = _STORE["investigations"].get(investigation_id)
    if record is None:
        raise _api_error(
            status.HTTP_404_NOT_FOUND,
            APIErrorCode.NOT_FOUND,
            f"Investigation {investigation_id!r} not found.",
        )
    return record


# ---------------------------------------------------------------------------
# Graph Queries
# ---------------------------------------------------------------------------


@router.post(
    "/graph/nodes", status_code=status.HTTP_201_CREATED, summary="Create a knowledge graph node"
)
def create_graph_node(payload: GraphNodeCreate, _role: WriteRole) -> dict[str, Any]:
    record = {
        "id": _new_id("nod"),
        "label": payload.label,
        "node_type": payload.node_type,
        "properties": payload.properties,
        "created_at": _utcnow().isoformat(),
    }
    _STORE["graph_nodes"][record["id"]] = record
    return record


@router.post(
    "/graph/edges", status_code=status.HTTP_201_CREATED, summary="Create a knowledge graph edge"
)
def create_graph_edge(payload: GraphEdgeCreate, _role: WriteRole) -> dict[str, Any]:
    if payload.source_node_id not in _STORE["graph_nodes"]:
        raise _api_error(
            status.HTTP_404_NOT_FOUND,
            APIErrorCode.NOT_FOUND,
            f"Source node {payload.source_node_id!r} not found.",
        )
    if payload.target_node_id not in _STORE["graph_nodes"]:
        raise _api_error(
            status.HTTP_404_NOT_FOUND,
            APIErrorCode.NOT_FOUND,
            f"Target node {payload.target_node_id!r} not found.",
        )
    record = {
        "id": _new_id("edg"),
        "source_node_id": payload.source_node_id,
        "target_node_id": payload.target_node_id,
        "relation": payload.relation,
        "properties": payload.properties,
        "created_at": _utcnow().isoformat(),
    }
    _STORE["graph_edges"][record["id"]] = record
    return record


@router.get("/graph/query", response_model=PaginatedResponse, summary="Query knowledge graph nodes")
def query_graph(
    _role: ReadRole,
    node_type: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    nodes = list(_STORE["graph_nodes"].values())
    if node_type is not None:
        nodes = [n for n in nodes if n["node_type"] == node_type]
    return _paginate(nodes, limit, offset)


# ---------------------------------------------------------------------------
# Memory
# ---------------------------------------------------------------------------


@router.post(
    "/memory", status_code=status.HTTP_201_CREATED, summary="Store a discovery memory entry"
)
def create_memory_entry(payload: MemoryEntryCreate, _role: WriteRole) -> dict[str, Any]:
    record = {
        "id": _new_id("mem"),
        "key": payload.key,
        "content": payload.content,
        "category": payload.category,
        "evidence_ids": payload.evidence_ids,
        "created_at": _utcnow().isoformat(),
    }
    _STORE["memory"][record["id"]] = record
    return record


@router.get("/memory", response_model=PaginatedResponse, summary="List discovery memory entries")
def list_memory_entries(
    _role: ReadRole,
    category: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    items = list(_STORE["memory"].values())
    if category is not None:
        items = [item for item in items if item["category"] == category]
    return _paginate(items, limit, offset)


@router.get("/memory/{entry_id}", summary="Get a discovery memory entry by ID")
def get_memory_entry(entry_id: str, _role: ReadRole) -> dict[str, Any]:
    record = _STORE["memory"].get(entry_id)
    if record is None:
        raise _api_error(
            status.HTTP_404_NOT_FOUND,
            APIErrorCode.NOT_FOUND,
            f"Memory entry {entry_id!r} not found.",
        )
    return record


# ---------------------------------------------------------------------------
# PR 3.0: Durable Engineering Intake, Results & Health Separation
# ---------------------------------------------------------------------------


def _get_discovery_db_path() -> Path:
    raw = os.environ.get("ENVIOR_DISCOVERY_DB_PATH", "data/discovery_integration.db")
    path = Path(raw)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _db_connect() -> sqlite3.Connection:
    conn = sqlite3.connect(_get_discovery_db_path())
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS engineering_requests (
            request_id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            idempotency_key TEXT,
            correlation_id TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            result_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


class EngineeringRequestIntakePayload(BaseModel):
    schema_version: str = Field(default="1.0.0", min_length=1)
    request_id: str = Field(..., min_length=1, max_length=128)
    correlation_id: str = Field(default="", max_length=128)
    investigation_id: str = Field(default="", max_length=128)
    problem_id: str = Field(default="", max_length=128)
    project_id: str | None = Field(default=None, max_length=128)
    problem: str = Field(..., min_length=10)
    requirements: list[str] = Field(..., min_length=1)
    constraints: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(..., min_length=1)
    evidence_references: list[str] = Field(default_factory=list)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    risk_class: str = Field(default="standard", min_length=1, max_length=32)
    data_classification: str = Field(default="internal", min_length=1, max_length=32)
    allowed_tools: list[str] = Field(..., min_length=1)
    budget: dict[str, Any] = Field(default_factory=dict)
    approval: dict[str, Any] = Field(default_factory=dict)
    requester_id: str = Field(default="", max_length=128)
    created_at: str = Field(default="")
    metadata: dict[str, Any] = Field(default_factory=dict)


@router.get("/health/live", summary="Discovery API liveness probe")
def discovery_health_live() -> dict[str, str]:
    """Liveness check: process is up."""
    return {"status": "live", "service": "envior-discovery-api"}


@router.get("/health/ready", summary="Discovery API readiness probe")
def discovery_health_ready() -> dict[str, Any]:
    """Readiness check: durable persistence is reachable."""
    try:
        with _db_connect() as conn:
            conn.execute("SELECT 1").fetchone()
        return {"status": "ready", "persistence": "ok"}
    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "SERVICE_UNAVAILABLE", "message": f"Persistence unavailable: {exc}"},
        ) from exc


@router.post(
    "/engineering-requests",
    status_code=status.HTTP_201_CREATED,
    summary="Submit a Discovery engineering request to ENVIOR",
)
def submit_engineering_request(
    payload: EngineeringRequestIntakePayload,
    _role: WriteRole,
    x_tenant_id: str = Header(default="default", alias="X-Tenant-Id"),
    x_correlation_id: str = Header(default="", alias="X-Correlation-Id"),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict[str, Any]:
    corr_id = x_correlation_id or payload.correlation_id or _new_id("corr")
    idem_key = idempotency_key or f"req_{payload.request_id}"
    with _db_connect() as conn:
        existing = conn.execute(
            "SELECT result_json, tenant_id FROM engineering_requests WHERE request_id = ? OR (idempotency_key = ? AND tenant_id = ?)",
            (payload.request_id, idem_key, x_tenant_id),
        ).fetchone()
        if existing is not None:
            if existing["tenant_id"] != x_tenant_id:
                raise _api_error(
                    status.HTTP_403_FORBIDDEN,
                    APIErrorCode.FORBIDDEN,
                    "Cross-tenant access to engineering request is forbidden.",
                )
            return json.loads(existing["result_json"])

        project_id = payload.project_id or _new_id("prj")
        job_id = _new_id("job")
        now_iso = _utcnow().isoformat()
        result = {
            "schema_version": payload.schema_version,
            "request_id": payload.request_id,
            "correlation_id": corr_id,
            "project_id": project_id,
            "job_id": job_id,
            "status": "queued",
            "source_revision": None,
            "plan_references": [],
            "build_test_references": [],
            "artifacts": [],
            "security_references": [],
            "verification_results": {},
            "errors": [],
            "warnings": [],
            "retryable": False,
            "completed_at": None,
        }
        conn.execute(
            """
            INSERT INTO engineering_requests (
                request_id, tenant_id, idempotency_key, correlation_id,
                payload_json, result_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.request_id,
                x_tenant_id,
                idem_key,
                corr_id,
                json.dumps(payload.model_dump()),
                json.dumps(result),
                now_iso,
            ),
        )
        conn.commit()
    return result


@router.get(
    "/engineering-requests/{request_id}",
    summary="Get durable engineering result for a Discovery request",
)
def get_engineering_request_result(
    request_id: str,
    _role: ReadRole,
    x_tenant_id: str = Header(default="default", alias="X-Tenant-Id"),
) -> dict[str, Any]:
    with _db_connect() as conn:
        row = conn.execute(
            "SELECT result_json, tenant_id FROM engineering_requests WHERE request_id = ?",
            (request_id,),
        ).fetchone()
    if row is None:
        raise _api_error(
            status.HTTP_404_NOT_FOUND,
            APIErrorCode.NOT_FOUND,
            f"Engineering request {request_id!r} not found.",
        )
    if row["tenant_id"] != x_tenant_id:
        raise _api_error(
            status.HTTP_403_FORBIDDEN,
            APIErrorCode.FORBIDDEN,
            "Cross-tenant access to engineering request is forbidden.",
        )
    return json.loads(row["result_json"])
