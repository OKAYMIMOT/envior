"""Unit tests for CausalModelRegistry (PR 6.2)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from packages.causal.registry import (
    CausalEdge,
    CausalModel,
    CausalModelRegistry,
    EdgeRelationType,
    ValidationStatus,
)
from packages.pattern.library import ProvenanceLink


def _prov(source_id: str = "study-001") -> ProvenanceLink:
    return ProvenanceLink(
        source_id=source_id, source_type="paper", reference_uri="https://example.org/p1"
    )


def test_register_and_get_causal_model() -> None:
    registry = CausalModelRegistry()
    model = CausalModel(
        model_id="cm-1",
        name="Latency-Throughput Model",
        version="1.0.0",
        nodes=["batch_size", "latency_ms"],
        edges=[
            CausalEdge(
                source="batch_size",
                target="latency_ms",
                relation_type=EdgeRelationType.CORRELATION,
                validation_status=ValidationStatus.OBSERVATIONAL_ONLY,
                provenance=[_prov()],
            )
        ],
        validation_status=ValidationStatus.OBSERVATIONAL_ONLY,
        provenance=[_prov()],
    )
    registry.register(model)
    assert registry.get("cm-1").version == "1.0.0"
    assert registry.get("cm-1", "1.0.0").name == "Latency-Throughput Model"

    with pytest.raises(ValueError, match="already registered"):
        registry.register(model)


def test_correlation_not_silently_promoted_to_causation() -> None:
    with pytest.raises(ValidationError, match="validated_causal"):
        CausalEdge(
            source="a",
            target="b",
            relation_type=EdgeRelationType.VALIDATED_CAUSAL,
            validation_status=ValidationStatus.OBSERVATIONAL_ONLY,
        )

    with pytest.raises(ValidationError, match="validated_causal"):
        CausalEdge(
            source="a",
            target="b",
            relation_type=EdgeRelationType.VALIDATED_CAUSAL,
            validation_status=ValidationStatus.UNVALIDATED,
        )


def test_promote_edge_requires_experimental_or_quasi_experimental() -> None:
    registry = CausalModelRegistry()
    model = CausalModel(
        model_id="cm-2",
        name="Cache Hit Model",
        nodes=["ttl", "hit_rate"],
        edges=[
            CausalEdge(
                source="ttl",
                target="hit_rate",
                relation_type=EdgeRelationType.CORRELATION,
                validation_status=ValidationStatus.OBSERVATIONAL_ONLY,
            )
        ],
        provenance=[_prov()],
    )
    registry.register(model)

    with pytest.raises(ValueError, match="Cannot promote edge"):
        registry.promote_edge(
            "cm-2",
            "1.0.0",
            "ttl",
            "hit_rate",
            ValidationStatus.OBSERVATIONAL_ONLY,
            _prov("obs-2"),
        )

    promoted = registry.promote_edge(
        "cm-2",
        "1.0.0",
        "ttl",
        "hit_rate",
        ValidationStatus.EXPERIMENTAL_VALIDATED,
        _prov("exp-1"),
    )
    assert promoted.relation_type == EdgeRelationType.VALIDATED_CAUSAL
    assert promoted.validation_status == ValidationStatus.EXPERIMENTAL_VALIDATED
    assert len(promoted.provenance) == 1


def test_graph_validation_and_listing() -> None:
    with pytest.raises(ValidationError, match="Self-loop"):
        CausalEdge(source="a", target="a", relation_type=EdgeRelationType.CORRELATION)

    with pytest.raises(ValidationError, match="not in model nodes"):
        CausalModel(
            model_id="cm-bad",
            name="Bad Graph",
            nodes=["a"],
            edges=[
                CausalEdge(
                    source="a",
                    target="missing",
                    relation_type=EdgeRelationType.CORRELATION,
                )
            ],
            provenance=[_prov()],
        )

    registry = CausalModelRegistry()
    registry.register(
        CausalModel(
            model_id="cm-a",
            name="Model A",
            nodes=["x", "y"],
            validation_status=ValidationStatus.UNVALIDATED,
            provenance=[_prov()],
        )
    )
    registry.register(
        CausalModel(
            model_id="cm-b",
            name="Model B",
            nodes=["x", "y"],
            validation_status=ValidationStatus.EXPERIMENTAL_VALIDATED,
            provenance=[_prov()],
        )
    )
    assert len(registry.list_models()) == 2
    assert len(registry.list_models(ValidationStatus.EXPERIMENTAL_VALIDATED)) == 1
