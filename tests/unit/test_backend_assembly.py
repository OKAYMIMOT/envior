"""Unit tests for PR 13.4 — Backend assembly."""

from __future__ import annotations

import pytest

from workers.foundry.backend_assembly import assemble_backend


def test_assemble_backend_reuses_l3_capabilities_and_satisfies_acceptance() -> None:
    result = assemble_backend("demo-backend")

    assert result.project_name == "demo-backend"
    assert result.contracts_present is True
    assert result.authorization_present is True
    assert result.error_handling_present is True

    selected = {d.capability_name for d in result.reuse_result.selected_components}
    assert "instructor-api-subsystem" in selected
    assert "instructor-data-models" in selected
    assert "stripe-python-api-subsystem" in selected
    assert "resend-python-container-blueprint" in selected

    assert len(result.apis) >= 2
    assert len(result.services) >= 2
    assert len(result.domain_logic) >= 1
    assert len(result.background_jobs) >= 1


def test_assemble_backend_to_dict_contains_all_sections() -> None:
    payload = assemble_backend("demo-backend").to_dict()

    assert payload["project_name"] == "demo-backend"
    assert payload["contracts_present"] is True
    assert payload["authorization_present"] is True
    assert payload["error_handling_present"] is True
    assert "reuse_result" in payload
    assert len(payload["apis"]) >= 2
    assert len(payload["services"]) >= 2
    assert len(payload["domain_logic"]) >= 1
    assert len(payload["background_jobs"]) >= 1


def test_assemble_backend_rejects_invalid_project_name() -> None:
    with pytest.raises(ValueError):
        assemble_backend("")
