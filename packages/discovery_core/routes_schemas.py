"""FastAPI routes for the Canonical Schema Registry (PR 1.3)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from packages.discovery_core.schema_registry import SchemaDefinition, SchemaRegistry


class SchemaListResponse(BaseModel):
    schemas: list[SchemaDefinition]


class SchemaValidateRequest(BaseModel):
    version: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class SchemaValidateResponse(BaseModel):
    valid: bool
    schema_name: str
    schema_version: str
    normalized: dict[str, Any]


def build_schema_router(registry: SchemaRegistry) -> APIRouter:
    """Build the /api/v1/schemas router backed by SchemaRegistry."""
    router = APIRouter(prefix="/api/v1/schemas", tags=["schemas"])

    @router.get("", response_model=SchemaListResponse)
    def list_schemas() -> SchemaListResponse:
        return SchemaListResponse(schemas=registry.list_schemas())

    @router.get("/{name}", response_model=SchemaDefinition)
    def get_schema(
        name: str,
        version: str | None = Query(default=None),
    ) -> SchemaDefinition:
        return registry.get(name, version=version)

    @router.post("/{name}/validate", response_model=SchemaValidateResponse)
    def validate_schema_payload(
        name: str,
        body: SchemaValidateRequest,
    ) -> SchemaValidateResponse:
        validated = registry.validate_payload(name, body.payload, version=body.version)
        resolved_version = body.version or registry.get(name).version
        return SchemaValidateResponse(
            valid=True,
            schema_name=name,
            schema_version=resolved_version,
            normalized=validated.model_dump(mode="json"),
        )

    return router
