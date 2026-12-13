"""Unit tests for PR 18.4 — Assembly Floor."""

from packages.foundry_ui import (
    AssemblyFloorService,
    AssemblySlot,
    CapabilityMaturity,
    CapabilitySpec,
    CompatibilityStatus,
)


def _seed_service() -> AssemblyFloorService:
    svc = AssemblyFloorService()
    svc.register_capability(
        CapabilitySpec(
            capability_id="instructor-data-models",
            name="Instructor Data Models",
            maturity=CapabilityMaturity.L3,
            provides=["schema.validation", "structured.output"],
            requires=[],
            verified=True,
        )
    )
    svc.register_capability(
        CapabilitySpec(
            capability_id="instructor-api-subsystem",
            name="Instructor API Subsystem",
            maturity=CapabilityMaturity.L3,
            provides=["api.extraction"],
            requires=["schema.validation"],
            verified=True,
        )
    )
    svc.register_capability(
        CapabilitySpec(
            capability_id="experimental-cache",
            name="Experimental Cache",
            maturity=CapabilityMaturity.L1,
            provides=["cache.kv"],
            requires=["redis.cluster"],
            verified=False,
        )
    )
    return svc


def test_list_capabilities_filters_by_min_maturity() -> None:
    svc = _seed_service()
    all_caps = svc.list_capabilities()
    assert len(all_caps) == 3

    l3_caps = svc.list_capabilities(min_maturity=CapabilityMaturity.L3)
    assert {c.capability_id for c in l3_caps} == {
        "instructor-data-models",
        "instructor-api-subsystem",
    }


def test_compose_complete_and_compatible_architecture() -> None:
    svc = _seed_service()
    comp = svc.compose(
        composition_id="comp-1",
        name="Extraction Pipeline",
        slots=[
            AssemblySlot(
                slot_id="slot-models",
                role="data-models",
                required_interfaces=["schema.validation"],
                assigned_capability_id="instructor-data-models",
            ),
            AssemblySlot(
                slot_id="slot-api",
                role="api-subsystem",
                required_interfaces=["api.extraction"],
                assigned_capability_id="instructor-api-subsystem",
            ),
        ],
    )

    assert comp.is_complete is True
    assert comp.is_compatible is True
    assert comp.missing_pieces == []
    assert comp.compatibility_issues == []
    assert svc.get_composition("comp-1") == comp
    assert len(svc.list_compositions()) == 1


def test_compose_exposes_missing_pieces() -> None:
    svc = _seed_service()
    comp = svc.compose(
        composition_id="comp-missing",
        name="Incomplete Pipeline",
        slots=[
            AssemblySlot(
                slot_id="slot-unassigned",
                role="container-blueprint",
                required_interfaces=["container.runtime"],
                assigned_capability_id=None,
            ),
            AssemblySlot(
                slot_id="slot-unknown",
                role="vector-store",
                required_interfaces=["vector.search"],
                assigned_capability_id="nonexistent-cap",
            ),
            AssemblySlot(
                slot_id="slot-lacking",
                role="api-subsystem",
                required_interfaces=["api.extraction", "api.streaming"],
                assigned_capability_id="instructor-api-subsystem",
            ),
        ],
    )

    assert comp.is_complete is False
    assert len(comp.missing_pieces) == 3
    by_slot = {m.slot_id: m for m in comp.missing_pieces}
    assert by_slot["slot-unassigned"].missing_interfaces == ["container.runtime"]
    assert "not found in catalog" in by_slot["slot-unknown"].reason
    assert by_slot["slot-lacking"].missing_interfaces == ["api.streaming"]


def test_compose_exposes_compatibility_issues() -> None:
    svc = _seed_service()
    comp = svc.compose(
        composition_id="comp-incompat",
        name="Incompatible Pipeline",
        slots=[
            AssemblySlot(
                slot_id="slot-cache",
                role="cache",
                required_interfaces=["cache.kv"],
                assigned_capability_id="experimental-cache",
            ),
        ],
    )

    assert comp.is_complete is True
    assert comp.is_compatible is False
    statuses = {issue.status for issue in comp.compatibility_issues}
    assert CompatibilityStatus.PARTIAL in statuses
    assert CompatibilityStatus.INCOMPATIBLE in statuses
