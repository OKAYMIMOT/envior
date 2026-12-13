"""Causal model registry with provenance and validation status (PR 6.2)."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from packages.pattern.library import ProvenanceLink


class EdgeRelationType(str, Enum):
    """Distinguishes correlation from hypothesized or validated causation."""

    CORRELATION = "correlation"
    HYPOTHESIZED_CAUSAL = "hypothesized_causal"
    VALIDATED_CAUSAL = "validated_causal"
    CONFOUNDED = "confounded"


class ValidationStatus(str, Enum):
    """Evidence-backed validation status for causal models and edges."""

    UNVALIDATED = "unvalidated"
    OBSERVATIONAL_ONLY = "observational_only"
    QUASI_EXPERIMENTAL = "quasi_experimental"
    EXPERIMENTAL_VALIDATED = "experimental_validated"
    REFUTED = "refuted"


_CAUSAL_VALIDATION_STATUSES = frozenset(
    {ValidationStatus.QUASI_EXPERIMENTAL, ValidationStatus.EXPERIMENTAL_VALIDATED}
)


class CausalEdge(BaseModel):
    """Directed or associative edge in a causal diagram."""

    model_config = ConfigDict(extra="forbid")

    source: str = Field(..., min_length=1)
    target: str = Field(..., min_length=1)
    relation_type: EdgeRelationType
    validation_status: ValidationStatus = ValidationStatus.UNVALIDATED
    provenance: list[ProvenanceLink] = Field(default_factory=list)
    notes: str | None = None

    @model_validator(mode="after")
    def _enforce_no_silent_causation(self) -> CausalEdge:
        if self.source == self.target:
            raise ValueError(f"Self-loop not allowed on node '{self.source}'.")
        if (
            self.relation_type == EdgeRelationType.VALIDATED_CAUSAL
            and self.validation_status not in _CAUSAL_VALIDATION_STATUSES
        ):
            raise ValueError(
                "Correlation or unvalidated/observational edges cannot be marked as "
                "validated_causal without quasi_experimental or experimental_validated status."
            )
        return self


class CausalModel(BaseModel):
    """Versioned causal diagram/model with provenance and validation status."""

    model_config = ConfigDict(extra="forbid")

    model_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    version: str = Field(default="1.0.0", min_length=1)
    nodes: list[str] = Field(..., min_length=1)
    edges: list[CausalEdge] = Field(default_factory=list)
    validation_status: ValidationStatus = ValidationStatus.UNVALIDATED
    provenance: list[ProvenanceLink] = Field(..., min_length=1)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def _validate_graph_nodes(self) -> CausalModel:
        node_set = set(self.nodes)
        for edge in self.edges:
            if edge.source not in node_set:
                raise ValueError(f"Edge source '{edge.source}' is not in model nodes.")
            if edge.target not in node_set:
                raise ValueError(f"Edge target '{edge.target}' is not in model nodes.")
        return self


class CausalModelRegistry:
    """In-memory registry for causal models with provenance and validation guards."""

    def __init__(self) -> None:
        self._models: dict[str, dict[str, CausalModel]] = {}

    def register(self, model: CausalModel) -> CausalModel:
        """Register a new causal model version."""
        versions = self._models.setdefault(model.model_id, {})
        if model.version in versions:
            raise ValueError(
                f"CausalModel '{model.model_id}' version '{model.version}' is already registered."
            )
        versions[model.version] = model
        return model

    def get(self, model_id: str, version: str | None = None) -> CausalModel:
        """Retrieve a causal model by ID and optional version (defaults to latest)."""
        versions = self._models.get(model_id)
        if not versions:
            raise KeyError(f"CausalModel '{model_id}' not found.")
        if version is None:
            latest_version = list(versions.keys())[-1]
            return versions[latest_version]
        if version not in versions:
            raise KeyError(f"CausalModel '{model_id}' version '{version}' not found.")
        return versions[version]

    def list_models(
        self, validation_status: ValidationStatus | None = None
    ) -> list[CausalModel]:
        """List all registered causal models, optionally filtered by validation_status."""
        results: list[CausalModel] = []
        for versions in self._models.values():
            for model in versions.values():
                if validation_status is None or model.validation_status == validation_status:
                    results.append(model)
        return results

    def promote_edge(
        self,
        model_id: str,
        version: str,
        source: str,
        target: str,
        new_status: ValidationStatus,
        provenance: ProvenanceLink,
    ) -> CausalEdge:
        """Explicitly promote an edge to validated_causal with required evidence."""
        if new_status not in _CAUSAL_VALIDATION_STATUSES:
            raise ValueError(
                f"Cannot promote edge to validated_causal with status '{new_status.value}'."
            )
        model = self.get(model_id, version)
        for idx, edge in enumerate(model.edges):
            if edge.source == source and edge.target == target:
                updated = CausalEdge(
                    source=edge.source,
                    target=edge.target,
                    relation_type=EdgeRelationType.VALIDATED_CAUSAL,
                    validation_status=new_status,
                    provenance=[*edge.provenance, provenance],
                    notes=edge.notes,
                )
                model.edges[idx] = updated
                return updated
        raise KeyError(f"Edge '{source} -> {target}' not found in '{model_id}@{version}'.")
