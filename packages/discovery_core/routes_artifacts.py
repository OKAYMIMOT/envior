"""FastAPI routes for Immutable Ingestion and Artifact Storage (PR 1.5)."""

from __future__ import annotations

import base64
from typing import Any

from fastapi import APIRouter, Query, Response, status
from pydantic import BaseModel, Field

from packages.discovery_core.artifacts import (
    ArtifactSnapshot,
    ArtifactStore,
    RetentionPolicy,
)


class ArtifactIngestRequest(BaseModel):
    source_id: str = Field(min_length=1)
    content_base64: str = Field(min_length=1)
    content_type: str = "application/octet-stream"
    file_count: int = Field(default=1, ge=1)
    processing_seconds: float = Field(default=0.0, ge=0.0)
    retrieval_metadata: dict[str, Any] = Field(default_factory=dict)
    retention_policy: RetentionPolicy | None = None


class ArtifactListResponse(BaseModel):
    snapshots: list[ArtifactSnapshot]


class ArtifactDeleteRequest(BaseModel):
    reason: str = "retention_expired"


def build_artifact_router(store: ArtifactStore) -> APIRouter:
    """Build the /api/v1/artifacts router backed by ArtifactStore."""
    router = APIRouter(prefix="/api/v1/artifacts", tags=["artifacts"])

    @router.post("/ingest", response_model=ArtifactSnapshot, status_code=status.HTTP_201_CREATED)
    def ingest_artifact(body: ArtifactIngestRequest) -> ArtifactSnapshot:
        raw = base64.b64decode(body.content_base64)
        return store.ingest_snapshot(
            source_id=body.source_id,
            content=raw,
            content_type=body.content_type,
            file_count=body.file_count,
            processing_seconds=body.processing_seconds,
            retrieval_metadata=body.retrieval_metadata,
            retention_policy=body.retention_policy,
        )

    @router.get("", response_model=ArtifactListResponse)
    def list_artifacts(
        source_id: str | None = Query(default=None),
        include_deleted: bool = Query(default=False),
    ) -> ArtifactListResponse:
        return ArtifactListResponse(
            snapshots=store.list_snapshots(
                source_id=source_id,
                include_deleted=include_deleted,
            )
        )

    @router.get("/{snapshot_id}", response_model=ArtifactSnapshot)
    def get_artifact(snapshot_id: str) -> ArtifactSnapshot:
        return store.get_snapshot(snapshot_id)

    @router.get("/{snapshot_id}/content")
    def get_artifact_content(snapshot_id: str) -> Response:
        snapshot = store.get_snapshot(snapshot_id)
        data = store.get_snapshot_content(snapshot_id)
        return Response(content=data, media_type=snapshot.content_type)

    @router.put("/{snapshot_id}/retention", response_model=ArtifactSnapshot)
    def update_retention(snapshot_id: str, policy: RetentionPolicy) -> ArtifactSnapshot:
        return store.set_retention_policy(snapshot_id, policy)

    @router.delete("/{snapshot_id}", response_model=ArtifactSnapshot)
    def delete_artifact(
        snapshot_id: str,
        reason: str = Query(default="retention_expired"),
    ) -> ArtifactSnapshot:
        return store.delete_snapshot(snapshot_id, reason=reason)

    return router
