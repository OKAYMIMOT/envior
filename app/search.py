"""Semantic search service with Qdrant primary backend and SQLite LIKE fallback."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import app.db as app_db
from app.models import DiscrepancyRecord


def _embed_text(text: str, dims: int = 16) -> list[float]:
    """Generate a deterministic lightweight embedding vector for a text string."""
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    raw = [digest[i % len(digest)] / 255.0 for i in range(dims)]
    norm = sum(v * v for v in raw) ** 0.5 or 1.0
    return [v / norm for v in raw]


class SemanticSearchService:
    """Tenant-scoped semantic search with Qdrant and seamless SQLite LIKE fallback."""

    def __init__(
        self,
        qdrant_client: Any = None,
        collection_name: str = "discrepancies",
        db_path: str | Path | None = None,
    ) -> None:
        self.qdrant_client = qdrant_client
        self.collection_name = collection_name
        self.db_path = db_path

    def _get_conn(self):
        if self.db_path is None:
            return app_db.get_conn(app_db.DEFAULT_DB_PATH)
        return app_db.get_conn(self.db_path)

    def index(self, record: DiscrepancyRecord | dict[str, Any]) -> str:
        """Index a discrepancy record into Qdrant if available; otherwise rely on SQLite."""
        data = record.model_dump() if isinstance(record, DiscrepancyRecord) else dict(record)
        if self.qdrant_client is None:
            return "sqlite_fallback"

        text = f"{data.get('title', '')} {data.get('description', '')}".strip()
        vector = _embed_text(text)
        payload = {
            "id": data["id"],
            "tenant_id": data["tenant_id"],
            "title": data.get("title", ""),
            "description": data.get("description", ""),
            "severity": data.get("severity", "medium"),
            "status": data.get("status", "open"),
            "provenance_hash": data.get("provenance_hash", ""),
        }
        try:
            self.qdrant_client.upsert(
                collection_name=self.collection_name,
                points=[{"id": data["id"], "vector": vector, "payload": payload}],
            )
            return "qdrant"
        except Exception:
            return "sqlite_fallback"

    def query(self, tenant_id: str, q: str, limit: int = 10) -> dict[str, Any]:
        """Query discrepancies for a tenant, falling back to SQLite LIKE if Qdrant is offline."""
        tenant = tenant_id.strip()
        if not tenant:
            raise ValueError("tenant_id must not be empty")
        safe_limit = max(1, min(limit, 100))

        if self.qdrant_client is not None:
            try:
                vector = _embed_text(q)
                hits = self.qdrant_client.search(
                    collection_name=self.collection_name,
                    query_vector=vector,
                    query_filter={
                        "must": [{"key": "tenant_id", "match": {"value": tenant}}]
                    },
                    limit=safe_limit,
                )
                results = [
                    hit.payload if hasattr(hit, "payload") else hit.get("payload", hit)
                    for hit in hits
                ]
                return {"results": results, "backend": "qdrant"}
            except Exception:
                pass

        pattern = f"%{q}%"
        with self._get_conn() as conn:
            rows = conn.execute(
                """
                SELECT id, tenant_id, title, description, severity,
                       status, provenance_hash, created_at
                FROM discrepancies
                WHERE tenant_id = ? AND (title LIKE ? OR description LIKE ?)
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (tenant, pattern, pattern, safe_limit),
            ).fetchall()

        return {"results": [dict(row) for row in rows], "backend": "sqlite_fallback"}
