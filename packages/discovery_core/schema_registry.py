"""Canonical schema registry, compatibility policy, and migration support (PR 1.3)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
import re
from typing import Any

from fastapi import status
from pydantic import BaseModel, Field, ValidationError

from packages.discovery_contracts.api_contracts import APIErrorCode
from packages.discovery_contracts.models import (
    SCHEMA_VERSION,
    Claim,
    EvidenceItem,
    ExperimentProtocol,
    Hypothesis,
    ProblemCandidate,
    SourceRecord,
)
from packages.discovery_core.errors import DiscoveryServiceError

_SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")

MigrationFn = Callable[[dict[str, Any]], dict[str, Any]]


class CompatibilityPolicy(StrEnum):
    """Schema evolution compatibility modes."""

    BACKWARD = "backward"
    FORWARD = "forward"
    FULL = "full"
    STRICT = "strict"


@dataclass(frozen=True, order=True)
class SemVer:
    """Parsed semantic version (major.minor.patch)."""

    major: int
    minor: int
    patch: int

    @classmethod
    def parse(cls, raw: str) -> SemVer:
        match = _SEMVER_RE.match(raw.strip())
        if not match:
            raise DiscoveryServiceError(
                code=APIErrorCode.INVALID_REQUEST,
                message=f"Invalid semantic schema version: {raw!r}",
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            )
        return cls(int(match.group(1)), int(match.group(2)), int(match.group(3)))

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}"


def is_version_compatible(
    requested_version: str,
    target_version: str,
    policy: CompatibilityPolicy = CompatibilityPolicy.BACKWARD,
) -> bool:
    """Return True if requested_version is compatible with target_version under policy."""
    req = SemVer.parse(requested_version)
    tgt = SemVer.parse(target_version)

    if req.major != tgt.major:
        return False

    if policy == CompatibilityPolicy.STRICT:
        return req == tgt
    if policy == CompatibilityPolicy.BACKWARD:
        return req.minor <= tgt.minor
    if policy == CompatibilityPolicy.FORWARD:
        return req.minor >= tgt.minor
    if policy == CompatibilityPolicy.FULL:
        return True
    return False


class SchemaDefinition(BaseModel):
    """Registered canonical schema metadata and generated JSON Schema."""

    name: str
    version: str
    compatibility_policy: CompatibilityPolicy = CompatibilityPolicy.BACKWARD
    description: str = ""
    deprecated: bool = False
    json_schema: dict[str, Any] = Field(default_factory=dict)


class SchemaRegistry:
    """In-memory registry for versioned canonical research object schemas."""

    def __init__(self, register_defaults: bool = True) -> None:
        self._schemas: dict[str, dict[str, tuple[type[BaseModel], SchemaDefinition]]] = {}
        self._migrations: dict[tuple[str, str, str], MigrationFn] = {}
        if register_defaults:
            self._register_canonical_defaults()

    def _register_canonical_defaults(self) -> None:
        canonical_models: list[tuple[str, type[BaseModel], str]] = [
            ("SourceRecord", SourceRecord, "Canonical source provenance record."),
            ("EvidenceItem", EvidenceItem, "Canonical extracted evidence item."),
            ("Claim", Claim, "Canonical research claim linked to evidence."),
            ("ProblemCandidate", ProblemCandidate, "Canonical discovered problem candidate."),
            ("Hypothesis", Hypothesis, "Canonical falsifiable research hypothesis."),
            ("ExperimentProtocol", ExperimentProtocol, "Canonical experiment validation protocol."),
        ]
        for name, model_cls, desc in canonical_models:
            self.register(
                name=name,
                model_cls=model_cls,
                version=SCHEMA_VERSION,
                policy=CompatibilityPolicy.BACKWARD,
                description=desc,
            )

    def register(
        self,
        name: str,
        model_cls: type[BaseModel],
        version: str = SCHEMA_VERSION,
        policy: CompatibilityPolicy = CompatibilityPolicy.BACKWARD,
        description: str = "",
        deprecated: bool = False,
    ) -> SchemaDefinition:
        """Register a versioned Pydantic model as a canonical schema."""
        SemVer.parse(version)
        definition = SchemaDefinition(
            name=name,
            version=version,
            compatibility_policy=policy,
            description=description,
            deprecated=deprecated,
            json_schema=model_cls.model_json_schema(),
        )
        self._schemas.setdefault(name, {})[version] = (model_cls, definition)
        return definition

    def register_migration(
        self,
        name: str,
        from_version: str,
        to_version: str,
        fn: MigrationFn,
    ) -> None:
        """Register a payload migration function between two schema versions."""
        SemVer.parse(from_version)
        SemVer.parse(to_version)
        self._migrations[(name, from_version, to_version)] = fn

    def list_schemas(self) -> list[SchemaDefinition]:
        """Return all registered schema definitions ordered by name and version."""
        items: list[SchemaDefinition] = []
        for name in sorted(self._schemas):
            for version in sorted(self._schemas[name], key=SemVer.parse):
                items.append(self._schemas[name][version][1])
        return items

    def _latest_version(self, name: str) -> str:
        versions = self._schemas.get(name)
        if not versions:
            raise DiscoveryServiceError(
                code=APIErrorCode.NOT_FOUND,
                message=f"Unknown canonical schema: {name!r}",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        return str(max((SemVer.parse(v) for v in versions), key=lambda v: v))

    def get(self, name: str, version: str | None = None) -> SchemaDefinition:
        """Retrieve a schema definition by name and optional version."""
        target_version = version or self._latest_version(name)
        SemVer.parse(target_version)
        versions = self._schemas.get(name)
        if not versions:
            raise DiscoveryServiceError(
                code=APIErrorCode.NOT_FOUND,
                message=f"Unknown canonical schema: {name!r}",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        entry = versions.get(target_version)
        if not entry:
            raise DiscoveryServiceError(
                code=APIErrorCode.INVALID_REQUEST,
                message=f"Unknown version {target_version!r} for schema {name!r}",
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            )
        return entry[1]

    def validate_payload(
        self,
        name: str,
        payload: dict[str, Any],
        version: str | None = None,
    ) -> BaseModel:
        """Validate a payload against a registered schema and its compatibility policy."""
        target_version = version or self._latest_version(name)
        definition = self.get(name, target_version)
        model_cls, _ = self._schemas[name][target_version]

        payload_version = str(payload.get("schema_version") or target_version)
        if not is_version_compatible(
            requested_version=payload_version,
            target_version=target_version,
            policy=definition.compatibility_policy,
        ):
            raise DiscoveryServiceError(
                code=APIErrorCode.INVALID_REQUEST,
                message=(
                    f"Payload schema_version {payload_version!r} is incompatible with "
                    f"{name}@{target_version} under policy {definition.compatibility_policy.value!r}"
                ),
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            )

        try:
            return model_cls.model_validate(payload)
        except ValidationError as exc:
            raise DiscoveryServiceError(
                code=APIErrorCode.INVALID_REQUEST,
                message=f"Payload failed validation for {name}@{target_version}",
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                details={"errors": exc.errors()},
            ) from exc

    def migrate_payload(
        self,
        name: str,
        payload: dict[str, Any],
        from_version: str,
        to_version: str,
    ) -> dict[str, Any]:
        """Migrate a payload from one schema version to another and validate the result."""
        self.get(name, to_version)
        SemVer.parse(from_version)

        if from_version == to_version:
            validated = self.validate_payload(name, payload, version=to_version)
            return validated.model_dump(mode="json")

        fn = self._migrations.get((name, from_version, to_version))
        if fn is None:
            raise DiscoveryServiceError(
                code=APIErrorCode.INVALID_REQUEST,
                message=f"No migration path registered for {name} from {from_version} to {to_version}",
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            )

        migrated = fn(dict(payload))
        migrated["schema_version"] = to_version
        validated = self.validate_payload(name, migrated, version=to_version)
        return validated.model_dump(mode="json")

    def export_json_schemas(self) -> dict[str, dict[str, Any]]:
        """Generate JSON Schema definitions for all registered canonical objects."""
        return {
            f"{defn.name}@{defn.version}": defn.json_schema
            for defn in self.list_schemas()
        }
