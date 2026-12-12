"""FastAPI routes for the Source Registry and Connector Framework (PR 1.4)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, status
from pydantic import BaseModel, Field

from packages.discovery_core.sources import (
    ProvenanceMetadata,
    SourceRecord,
    SourceRegistry,
)


class SourceRegisterRequest(BaseModel):
    name: str = Field(min_length=1)
    connector_type: str = Field(min_length=1)
    uri: str = Field(min_length=1)
    provenance: ProvenanceMetadata
    content_type: str = "application/octet-stream"
    size_bytes: int = 0
    metadata: dict[str, Any] = Field(default_factory=dict)


class SourceIngestRequest(BaseModel):
    connector_type: str = Field(min_length=1)
    uri: str = Field(min_length=1)
    name: str = Field(min_length=1)
    source_owner: str = Field(min_length=1)
    license_id: str = Field(min_length=1)
    source_version: str = Field(min_length=1)
    access_level: str = "public"
    metadata: dict[str, Any] = Field(default_factory=dict)


class SourceListResponse(BaseModel):
    sources: list[SourceRecord]


class ConnectorListResponse(BaseModel):
    connectors: list[dict[str, Any]]


def build_source_router(registry: SourceRegistry) -> APIRouter:
    """Build the /api/v1/sources router backed by SourceRegistry."""
    router = APIRouter(prefix="/api/v1/sources", tags=["sources"])

    @router.get("/connectors", response_model=ConnectorListResponse)
    def list_connectors() -> ConnectorListResponse:
        return ConnectorListResponse(connectors=registry.connector_registry.list_connectors())

    @router.get("", response_model=SourceListResponse)
    def list_sources(
        connector_type: str | None = Query(default=None),
    ) -> SourceListResponse:
        return SourceListResponse(sources=registry.list_sources(connector_type=connector_type))

    @router.post("", response_model=SourceRecord, status_code=status.HTTP_201_CREATED)
    def register_source(body: SourceRegisterRequest) -> SourceRecord:
        return registry.register_source(
            name=body.name,
            connector_type=body.connector_type,
            uri=body.uri,
            provenance=body.provenance,
            content_type=body.content_type,
            size_bytes=body.size_bytes,
            metadata=body.metadata,
        )

    @router.post("/ingest", response_model=SourceRecord, status_code=status.HTTP_201_CREATED)
    def ingest_source(body: SourceIngestRequest) -> SourceRecord:
        return registry.ingest_from_connector(
            connector_type=body.connector_type,
            uri=body.uri,
            name=body.name,
            source_owner=body.source_owner,
            license_id=body.license_id,
            source_version=body.source_version,
            access_level=body.access_level,
            metadata=body.metadata,
        )

    @router.get("/{source_id}", response_model=SourceRecord)
    def get_source(source_id: str) -> SourceRecord:
        return registry.get_source(source_id)

    return router
