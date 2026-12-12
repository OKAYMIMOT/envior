"""Unit and API tests for Immutable Ingestion and Artifact Storage (PR 1.5)."""

from __future__ import annotations

import base64
import hashlib

import pytest
from fastapi.testclient import TestClient

from packages.discovery_core.app import create_app
from packages.discovery_core.artifacts import (
    ArtifactStore,
    IngestionLimits,
    RetentionPolicy,
)
from packages.discovery_core.errors import DiscoveryServiceError


def test_ingest_and_versioning_preserves_old_evidence() -> None:
    store = ArtifactStore()
    v1_bytes = b"initial dataset v1"
    v2_bytes = b"updated dataset v2"

    snap1 = store.ingest_snapshot(
        source_id="src_1",
        content=v1_bytes,
        content_type="text/plain",
        retrieval_metadata={"uri": "https://example.org/data.txt", "etag": "v1"},
    )
    snap2 = store.ingest_snapshot(
        source_id="src_1",
        content=v2_bytes,
        content_type="text/plain",
        retrieval_metadata={"uri": "https://example.org/data.txt", "etag": "v2"},
    )

    assert snap1.version == 1
    assert snap2.version == 2
    assert snap1.content_hash == hashlib.sha256(v1_bytes).hexdigest()
    assert snap2.content_hash == hashlib.sha256(v2_bytes).hexdigest()
    assert snap1.content_hash != snap2.content_hash
    assert snap1.retrieval_metadata["etag"] == "v1"
    assert snap2.retrieval_metadata["etag"] == "v2"

    # Old evidence remains traceable and readable
    assert store.get_snapshot_content(snap1.snapshot_id) == v1_bytes
    assert store.get_snapshot_content(snap2.snapshot_id) == v2_bytes
    assert len(store.list_snapshots(source_id="src_1")) == 2


def test_ingestion_limits_enforced() -> None:
    store = ArtifactStore(
        limits=IngestionLimits(
            max_object_size_bytes=10,
            max_file_count=2,
            max_processing_seconds=5.0,
        )
    )

    with pytest.raises(DiscoveryServiceError) as exc_size:
        store.ingest_snapshot(source_id="src_lim", content=b"0123456789abcdef")
    assert exc_size.value.code == "ARTIFACT_SIZE_LIMIT_EXCEEDED"

    with pytest.raises(DiscoveryServiceError) as exc_files:
        store.ingest_snapshot(source_id="src_lim", content=b"ok", file_count=3)
    assert exc_files.value.code == "ARTIFACT_FILE_COUNT_LIMIT_EXCEEDED"

    with pytest.raises(DiscoveryServiceError) as exc_time:
        store.ingest_snapshot(source_id="src_lim", content=b"ok", processing_seconds=6.0)
    assert exc_time.value.code == "ARTIFACT_PROCESSING_LIMIT_EXCEEDED"


def test_retention_legal_hold_and_deletion() -> None:
    store = ArtifactStore()
    snap = store.ingest_snapshot(
        source_id="src_ret",
        content=b"important evidence",
        retention_policy=RetentionPolicy(retention_days=30, legal_hold=True),
    )

    with pytest.raises(DiscoveryServiceError) as exc_hold:
        store.delete_snapshot(snap.snapshot_id)
    assert exc_hold.value.code == "ARTIFACT_LEGAL_HOLD"

    # Lift legal hold and delete
    store.set_retention_policy(
        snap.snapshot_id,
        RetentionPolicy(retention_days=30, legal_hold=False),
    )
    deleted = store.delete_snapshot(snap.snapshot_id, reason="manual_cleanup")
    assert deleted.is_deleted is True
    assert deleted.deletion_reason == "manual_cleanup"

    with pytest.raises(DiscoveryServiceError) as exc_gone:
        store.get_snapshot_content(snap.snapshot_id)
    assert exc_gone.value.code == "ARTIFACT_DELETED"

    assert store.list_snapshots(source_id="src_ret", include_deleted=False) == []
    assert len(store.list_snapshots(source_id="src_ret", include_deleted=True)) == 1


def test_artifact_api_endpoints() -> None:
    app = create_app()
    client = TestClient(app)

    payload_b64 = base64.b64encode(b"hello artifact").decode("ascii")
    resp = client.post(
        "/api/v1/artifacts/ingest",
        json={
            "source_id": "src_api",
            "content_base64": payload_b64,
            "content_type": "text/plain",
            "retrieval_metadata": {"connector": "http"},
        },
    )
    assert resp.status_code == 201
    snap = resp.json()
    snap_id = snap["snapshot_id"]
    assert snap["version"] == 1

    content_resp = client.get(f"/api/v1/artifacts/{snap_id}/content")
    assert content_resp.status_code == 200
    assert content_resp.content == b"hello artifact"

    list_resp = client.get("/api/v1/artifacts", params={"source_id": "src_api"})
    assert list_resp.status_code == 200
    assert len(list_resp.json()["snapshots"]) == 1

    del_resp = client.delete(f"/api/v1/artifacts/{snap_id}", params={"reason": "test_done"})
    assert del_resp.status_code == 200
    assert del_resp.json()["is_deleted"] is True
