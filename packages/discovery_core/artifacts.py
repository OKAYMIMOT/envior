"""Immutable ingestion and content-addressed artifact storage (PR 1.5)."""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import status
from pydantic import BaseModel, Field

from packages.discovery_core.errors import DiscoveryServiceError


class IngestionLimits(BaseModel):
    """Limits enforced during artifact ingestion."""

    max_object_size_bytes: int = Field(default=10_000_000, ge=1)
    max_file_count: int = Field(default=100, ge=1)
    max_processing_seconds: float = Field(default=60.0, gt=0.0)


class RetentionPolicy(BaseModel):
    """Retention and legal-hold policy for an artifact snapshot."""

    retention_days: int = Field(default=90, ge=0)
    legal_hold: bool = False


class ArtifactSnapshot(BaseModel):
    """Immutable metadata record for an ingested source snapshot."""

    snapshot_id: str
    source_id: str
    version: int
    content_hash: str
    size_bytes: int
    file_count: int
    content_type: str
    retrieval_metadata: dict[str, Any] = Field(default_factory=dict)
    retention_policy: RetentionPolicy = Field(default_factory=RetentionPolicy)
    created_at: datetime
    is_deleted: bool = False
    deleted_at: datetime | None = None
    deletion_reason: str | None = None


class ArtifactStore:
    """Content-addressed immutable artifact store with versioning and retention."""

    def __init__(self, limits: IngestionLimits | None = None) -> None:
        self.limits = limits or IngestionLimits()
        self._blobs: dict[str, bytes] = {}
        self._snapshots: dict[str, ArtifactSnapshot] = {}
        self._source_versions: dict[str, list[str]] = {}

    def ingest_snapshot(
        self,
        source_id: str,
        content: bytes,
        content_type: str = "application/octet-stream",
        file_count: int = 1,
        processing_seconds: float = 0.0,
        retrieval_metadata: dict[str, Any] | None = None,
        retention_policy: RetentionPolicy | None = None,
    ) -> ArtifactSnapshot:
        """Ingest a source snapshot, enforcing limits and storing content immutably."""
        if len(content) > self.limits.max_object_size_bytes:
            raise DiscoveryServiceError(
                code="ARTIFACT_SIZE_LIMIT_EXCEEDED",
                message=(
                    f"Object size {len(content)} bytes exceeds limit of "
                    f"{self.limits.max_object_size_bytes} bytes"
                ),
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            )
        if file_count > self.limits.max_file_count:
            raise DiscoveryServiceError(
                code="ARTIFACT_FILE_COUNT_LIMIT_EXCEEDED",
                message=(
                    f"File count {file_count} exceeds limit of {self.limits.max_file_count}"
                ),
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            )
        if processing_seconds > self.limits.max_processing_seconds:
            raise DiscoveryServiceError(
                code="ARTIFACT_PROCESSING_LIMIT_EXCEEDED",
                message=(
                    f"Processing time {processing_seconds}s exceeds limit of "
                    f"{self.limits.max_processing_seconds}s"
                ),
                status_code=status.HTTP_408_REQUEST_TIMEOUT,
            )

        content_hash = hashlib.sha256(content).hexdigest()
        if content_hash not in self._blobs:
            self._blobs[content_hash] = content

        versions = self._source_versions.setdefault(source_id, [])
        version = len(versions) + 1
        snapshot_id = f"snap_{uuid.uuid4().hex[:12]}"

        snapshot = ArtifactSnapshot(
            snapshot_id=snapshot_id,
            source_id=source_id,
            version=version,
            content_hash=content_hash,
            size_bytes=len(content),
            file_count=file_count,
            content_type=content_type,
            retrieval_metadata=dict(retrieval_metadata or {}),
            retention_policy=retention_policy or RetentionPolicy(),
            created_at=datetime.now(timezone.utc),
        )
        self._snapshots[snapshot_id] = snapshot
        versions.append(snapshot_id)
        return snapshot

    def get_snapshot(self, snapshot_id: str) -> ArtifactSnapshot:
        """Retrieve snapshot metadata by ID."""
        snapshot = self._snapshots.get(snapshot_id)
        if snapshot is None:
            raise DiscoveryServiceError(
                code="ARTIFACT_NOT_FOUND",
                message=f"Artifact snapshot '{snapshot_id}' not found",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        return snapshot

    def get_snapshot_content(self, snapshot_id: str) -> bytes:
        """Retrieve raw immutable bytes for a non-deleted snapshot."""
        snapshot = self.get_snapshot(snapshot_id)
        if snapshot.is_deleted:
            raise DiscoveryServiceError(
                code="ARTIFACT_DELETED",
                message=f"Artifact snapshot '{snapshot_id}' has been deleted",
                status_code=status.HTTP_410_GONE,
            )
        return self._blobs[snapshot.content_hash]

    def list_snapshots(
        self,
        source_id: str | None = None,
        include_deleted: bool = False,
    ) -> list[ArtifactSnapshot]:
        """List snapshots, optionally filtered by source_id and deletion status."""
        if source_id is not None:
            ids = self._source_versions.get(source_id, [])
            items = [self._snapshots[sid] for sid in ids]
        else:
            items = list(self._snapshots.values())

        if not include_deleted:
            items = [s for s in items if not s.is_deleted]
        return items

    def set_retention_policy(
        self,
        snapshot_id: str,
        policy: RetentionPolicy,
    ) -> ArtifactSnapshot:
        """Update retention policy for a snapshot."""
        snapshot = self.get_snapshot(snapshot_id)
        updated = snapshot.model_copy(update={"retention_policy": policy})
        self._snapshots[snapshot_id] = updated
        return updated

    def delete_snapshot(
        self,
        snapshot_id: str,
        reason: str = "retention_expired",
    ) -> ArtifactSnapshot:
        """Soft-delete a snapshot and garbage-collect unreferenced blobs."""
        snapshot = self.get_snapshot(snapshot_id)
        if snapshot.retention_policy.legal_hold:
            raise DiscoveryServiceError(
                code="ARTIFACT_LEGAL_HOLD",
                message=f"Artifact snapshot '{snapshot_id}' is under legal hold",
                status_code=status.HTTP_409_CONFLICT,
            )
        if snapshot.is_deleted:
            return snapshot

        updated = snapshot.model_copy(
            update={
                "is_deleted": True,
                "deleted_at": datetime.now(timezone.utc),
                "deletion_reason": reason,
            }
        )
        self._snapshots[snapshot_id] = updated

        still_referenced = any(
            not s.is_deleted and s.content_hash == snapshot.content_hash
            for s in self._snapshots.values()
        )
        if not still_referenced:
            self._blobs.pop(snapshot.content_hash, None)

        return updated
