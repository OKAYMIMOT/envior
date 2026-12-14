"""Unit tests for PR 13.2 — Reuse-first assembly."""

from __future__ import annotations

import pytest

from workers.foundry.reuse_first_assembly import (
    DEFAULT_L3_VERIFIED_CAPABILITIES,
    assemble_reuse_first,
)


def test_default_l3_capabilities_all_selected_and_traceable() -> None:
    result = assemble_reuse_first(project_name="Discovery Network")

    assert result.summary["total_evaluated"] == len(DEFAULT_L3_VERIFIED_CAPABILITIES)
    assert result.summary["selected_count"] == 8
    assert result.summary["excluded_count"] == 0
    assert result.summary["adapters_generated"] == 8
    assert result.summary["reuse_ratio"] == 1.0

    selected_names = {c.capability_name for c in result.selected_components}
    assert "instructor-container-blueprint" in selected_names
    assert "stripe-python-api-subsystem" in selected_names
    assert all(
        c.trace_id.startswith("reuse-discovery-network-") for c in result.selected_components
    )
    assert all(
        a.trace_id == c.trace_id
        for a, c in zip(result.integration_adapters, result.selected_components, strict=True)
    )


def test_domain_filtering_explains_exclusions() -> None:
    result = assemble_reuse_first(
        project_name="Billing Service",
        required_domains={"billing", "notifications"},
    )

    assert result.summary["selected_count"] == 2
    assert result.summary["excluded_count"] == 6
    assert {c.capability_name for c in result.selected_components} == {
        "resend-python-container-blueprint",
        "stripe-python-api-subsystem",
    }
    for exc in result.excluded_components:
        assert exc.selected is False
        assert "not in required domains" in exc.reason
        assert exc.trace_id.startswith("reuse-billing-service-")


def test_policy_exclusions_maturity_license_and_deprecated() -> None:
    candidates = [
        {"name": "cap-low", "maturity": "L2", "domain": "api", "license": "MIT"},
        {"name": "cap-gpl", "maturity": "L3", "domain": "api", "license": "GPL-3.0"},
        {
            "name": "cap-old",
            "maturity": "L4",
            "domain": "api",
            "license": "MIT",
            "deprecated": True,
        },
        {"name": "cap-ok", "maturity": "L3", "domain": "api", "license": "Apache-2.0"},
    ]
    result = assemble_reuse_first(project_name="Policy Check", candidates=candidates)

    assert [c.capability_name for c in result.selected_components] == ["cap-ok"]
    reasons = {c.capability_name: c.reason for c in result.excluded_components}
    assert "below required L3" in reasons["cap-low"]
    assert "blocked policy set" in reasons["cap-gpl"]
    assert "deprecated" in reasons["cap-old"]


def test_adapter_code_and_serialization() -> None:
    result = assemble_reuse_first(
        project_name="Adapter Test",
        required_domains={"vector-search"},
    )
    assert len(result.integration_adapters) == 1
    adapter = result.integration_adapters[0]
    assert adapter.source_capability == "qdrant-client-data-models"
    assert "class QdrantClientDataModelsAdapter:" in adapter.code
    assert "vector_index_models" in adapter.code

    payload = result.to_dict()
    assert payload["project_name"] == "Adapter Test"
    assert len(payload["integration_adapters"]) == 1


def test_invalid_inputs_raise_value_error() -> None:
    with pytest.raises(ValueError):
        assemble_reuse_first(project_name="../bad")
    with pytest.raises(ValueError):
        assemble_reuse_first(project_name="Valid Name", min_maturity="L9")
