"""Unit tests for PR 13.3 — Missing capability generation."""

from workers.foundry.missing_capability_generator import (
    VERIFIED_LIBRARY_CAPABILITIES,
    CapabilityRequirement,
    generate_missing_capabilities,
)


def test_reuses_all_l3_verified_capabilities_without_rebuilding() -> None:
    reqs = [CapabilityRequirement(name=cap) for cap in VERIFIED_LIBRARY_CAPABILITIES]
    plan = generate_missing_capabilities(reqs)

    assert len(plan.reused_assets) == len(VERIFIED_LIBRARY_CAPABILITIES)
    assert len(plan.generated_assets) == 0
    assert plan.all_verified is True
    for asset in plan.reused_assets:
        assert asset.origin == "reused"
        assert asset.reused_from == asset.name
        assert asset.all_gates_passed is True


def test_generates_only_missing_capabilities_and_distinguishes_origins() -> None:
    reqs = [
        CapabilityRequirement(name="instructor-data-models"),
        CapabilityRequirement(name="stripe-python-api-subsystem"),
        CapabilityRequirement(name="custom-discovery-crawler", description="Domain crawler"),
    ]
    plan = generate_missing_capabilities(reqs)

    assert [a.name for a in plan.reused_assets] == [
        "instructor-data-models",
        "stripe-python-api-subsystem",
    ]
    assert [a.name for a in plan.generated_assets] == ["custom-discovery-crawler"]
    assert plan.generated_assets[0].origin == "generated"
    assert plan.generated_assets[0].reused_from is None
    assert plan.generated_assets[0].all_gates_passed is True
    assert plan.all_verified is True


def test_generated_asset_gate_failure_marks_plan_unverified() -> None:
    reqs = [
        CapabilityRequirement(name="qdrant-client-data-models"),
        CapabilityRequirement(name="custom-broken-module"),
    ]

    def failing_gate_runner(req: CapabilityRequirement) -> dict[str, bool]:
        return {"lint": True, "typecheck": False, "unit_tests": True}

    plan = generate_missing_capabilities(reqs, gate_runner=failing_gate_runner)

    assert len(plan.reused_assets) == 1
    assert len(plan.generated_assets) == 1
    assert plan.generated_assets[0].all_gates_passed is False
    assert plan.generated_assets[0].verification_gates["typecheck"] is False
    assert plan.all_verified is False
