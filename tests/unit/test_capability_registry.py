"""Unit tests for PR 10.2 — System capability registry."""

from __future__ import annotations

import pytest

from packages.network_orchestration import (
    CapabilityContract,
    CapabilityRegistry,
    ContractMismatchError,
    SystemNotRegisteredError,
    SystemRegistration,
)


def _build_registry() -> CapabilityRegistry:
    registry = CapabilityRegistry()
    registry.register(
        SystemRegistration(
            system_id="sys-fast",
            name="Fast Analyzer",
            version="1.2.0",
            capabilities=[
                CapabilityContract(
                    capability="literature_search",
                    version="1.2.0",
                    input_schema={"required": ["query"]},
                    output_schema={
                        "properties": {"papers": {"type": "array"}, "score": {"type": "number"}}
                    },
                    cost_estimate=0.05,
                    constraints={"region": "us-east", "gpu": False},
                )
            ],
        )
    )
    registry.register(
        SystemRegistration(
            system_id="sys-deep",
            name="Deep Analyzer",
            version="2.0.0",
            capabilities=[
                CapabilityContract(
                    capability="literature_search",
                    version="2.0.0",
                    input_schema={"required": ["query", "domain"]},
                    output_schema={
                        "properties": {"papers": {"type": "array"}, "summary": {"type": "string"}}
                    },
                    cost_estimate=0.25,
                    constraints={"region": "us-east", "gpu": True},
                )
            ],
        )
    )
    return registry


def test_register_get_list_and_unregister() -> None:
    registry = _build_registry()
    assert len(registry.list_systems()) == 2
    assert registry.get("sys-fast").name == "Fast Analyzer"

    registry.unregister("sys-fast")
    assert len(registry.list_systems()) == 1
    with pytest.raises(SystemNotRegisteredError):
        registry.get("sys-fast")


def test_route_selects_lowest_cost_matching_contract() -> None:
    registry = _build_registry()
    selected = registry.route(
        "literature_search",
        input_payload={"query": "protein folding", "domain": "biology"},
        required_output_fields={"papers"},
        max_cost=0.50,
        min_version="1.0.0",
        required_constraints={"region": "us-east"},
    )
    assert selected.system_id == "sys-fast"


def test_route_filters_by_version_output_and_constraints() -> None:
    registry = _build_registry()
    selected = registry.route(
        "literature_search",
        input_payload={"query": "protein folding", "domain": "biology"},
        required_output_fields={"papers", "summary"},
        min_version="2.0.0",
        required_constraints={"gpu": True},
    )
    assert selected.system_id == "sys-deep"


def test_route_rejects_mismatched_input_or_cost_or_preferred() -> None:
    registry = _build_registry()

    with pytest.raises(ContractMismatchError):
        registry.route("literature_search", input_payload={})

    with pytest.raises(ContractMismatchError):
        registry.route("literature_search", max_cost=0.01)

    with pytest.raises(ContractMismatchError):
        registry.route(
            "literature_search",
            input_payload={"query": "x"},
            preferred_system_id="sys-deep",
        )


def test_to_system_descriptors_bridges_with_workflow_engine() -> None:
    registry = _build_registry()
    descriptors = registry.to_system_descriptors()
    assert len(descriptors) == 2
    assert {d.system_id for d in descriptors} == {"sys-fast", "sys-deep"}
    assert all("literature_search" in d.capabilities for d in descriptors)
