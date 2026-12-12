"""FastAPI routes for Document Extraction and Full-Text Indexing (PR 1.8)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from packages.discovery_core.document_index import (
    DocumentExtractionRecord,
    DocumentIndexStore,
    ExtractionStatus,
    SearchHit,
)


class ExtractDocumentRequest(BaseModel):
    project_id: str
    source_id: str
    source_version: str
    media_type: str
    content: str
    filename: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


def build_document_router(store: DocumentIndexStore) -> APIRouter:
    router = APIRouter(prefix="/api/v1/documents", tags=["documents"])

    @router.post(
        "/extract",
        response_model=DocumentExtractionRecord,
        status_code=status.HTTP_201_CREATED,
    )
    def extract_document(
        payload: ExtractDocumentRequest, request: Request
    ) -> DocumentExtractionRecord:
        _ = request
        return store.extract_and_index(
            project_id=payload.project_id,
            source_id=payload.source_id,
            source_version=payload.source_version,
            media_type=payload.media_type,
            content=payload.content,
            filename=payload.filename,
            metadata=payload.metadata,
        )

    @router.get("/search", response_model=list[SearchHit])
    def search_documents(
        project_id: str = Query(...),
        q: str = Query(...),
        limit: int = Query(default=10, ge=1, le=100),
        source_id: str | None = Query(default=None),
    ) -> list[SearchHit]:
        return store.search(
            project_id=project_id,
            query=q,
            limit=limit,
            source_id=source_id,
        )

    @router.get("", response_model=list[DocumentExtractionRecord])
    def list_documents(
        project_id: str | None = Query(default=None),
        source_id: str | None = Query(default=None),
        extraction_status: Annotated[
            ExtractionStatus | None, Query(alias="status")
        ] = None,
    ) -> list[DocumentExtractionRecord]:
        return store.list_documents(
            project_id=project_id,
            source_id=source_id,
            status=extraction_status,
        )

    @router.get("/{document_id}", response_model=DocumentExtractionRecord)
    def get_document(document_id: str) -> DocumentExtractionRecord:
        record = store.get_document(document_id)
        if record is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Document not found: {document_id}",
            )
        return record

    return router
