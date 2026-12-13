"""Tests for PR 12.2: Architecture alternatives."""

from __future__ import annotations

from workers.foundry.architecture_alternatives import (
    L3_VERIFIED_CAPABILITIES,
    generate_architecture_alternatives,
)


def test_generate_alternatives_with_l3_envior_capabilities() -> None:
    result = generate_architecture_alternatives(
        requirements=["llm structured-output", "billing", "vector-db", "email"],
    )

    assert result["verified_pool_size"] == len(L3_VERIFIED_CAPABILITIES)
    alternatives = result["alternatives"]
    assert len(alternatives) == 3

    for alt in alternatives:
        assert "reuse_opportunities" in alt
        assert "dependencies" in alt
        assert "risks" in alt and len(alt["risks"]) >= 1
        assert "trade_offs" in alt and "reuse_ratio" in alt["trade_offs"]
        assert "assumptions" in alt and len(alt["assumptions"]) >= 1

    modular = next(a for a in alternatives if a["style"] == "modular_reuse")
    reused_names = {c["name"] for c in modular["reuse_opportunities"]}
    assert "stripe-python-api-subsystem" in reused_names
    assert "qdrant-client-data-models" in reused_names
    assert "resend-python-container-blueprint" in reused_names
    assert "instructor-data-models" in reused_names
    assert modular["custom_components"] == []


def test_filters_unverified_or_low_maturity_capabilities() -> None:
    custom_pool = [
        {
            "name": "unverified-cap",
            "maturity": "L3",
            "verified": False,
            "kind": "api_subsystem",
            "tags": ["billing"],
            "dependencies": [],
        },
        {
            "name": "low-maturity-cap",
            "maturity": "L1",
            "verified": True,
            "kind": "data_models",
            "tags": ["billing"],
            "dependencies": [],
        },
        {
            "name": "stripe-python-api-subsystem",
            "maturity": "L3",
            "verified": True,
            "kind": "api_subsystem",
            "tags": ["billing"],
            "dependencies": [],
        },
    ]

    result = generate_architecture_alternatives(
        requirements=["billing"],
        verified_capabilities=custom_pool,
        min_maturity="L3",
    )

    assert result["verified_pool_size"] == 1
    modular = result["alternatives"][0]
    assert [c["name"] for c in modular["reuse_opportunities"]] == [
        "stripe-python-api-subsystem"
    ]


def test_uncovered_requirements_become_custom_components_and_risk() -> None:
    result = generate_architecture_alternatives(
        requirements=["billing", "quantum-telemetry"],
    )
    modular = next(a for a in result["alternatives"] if a["style"] == "modular_reuse")
    assert "quantum-telemetry" in modular["custom_components"]
    assert any("quantum-telemetry" in r for r in modular["risks"])
