"""ENVIOR Assembly Floor service for composing architectures from verified capabilities."""

from __future__ import annotations

from enum import StrEnum
from pydantic import BaseModel, Field


class CapabilityMaturity(StrEnum):
    """Evidence-backed capability maturity levels."""

    L0 = "L0"
    L1 = "L1"
    L2 = "L2"
    L3 = "L3"
    L4 = "L4"
    L5 = "L5"


_MATURITY_ORDER: dict[CapabilityMaturity, int] = {
    CapabilityMaturity.L0: 0,
    CapabilityMaturity.L1: 1,
    CapabilityMaturity.L2: 2,
    CapabilityMaturity.L3: 3,
    CapabilityMaturity.L4: 4,
    CapabilityMaturity.L5: 5,
}


class CompatibilityStatus(StrEnum):
    """Compatibility outcome between capabilities or slots."""

    COMPATIBLE = "compatible"
    PARTIAL = "partial"
    INCOMPATIBLE = "incompatible"
    UNKNOWN = "unknown"


class CapabilitySpec(BaseModel):
    """Persisted capability specification available on the Assembly Floor."""

    capability_id: str
    name: str
    maturity: CapabilityMaturity = CapabilityMaturity.L0
    provides: list[str] = Field(default_factory=list)
    requires: list[str] = Field(default_factory=list)
    verified: bool = False


class AssemblySlot(BaseModel):
    """A target architectural slot to be filled by a verified capability."""

    slot_id: str
    role: str
    required_interfaces: list[str] = Field(default_factory=list)
    assigned_capability_id: str | None = None


class CompatibilityIssue(BaseModel):
    """Exposed compatibility issue within a composed architecture."""

    source_id: str
    target_id: str
    status: CompatibilityStatus
    reason: str


class MissingPiece(BaseModel):
    """Exposed gap where a slot is unassigned, unknown, or lacks required interfaces."""

    slot_id: str
    role: str
    missing_interfaces: list[str] = Field(default_factory=list)
    reason: str


class AssemblyComposition(BaseModel):
    """Composed architecture with compatibility and missing-piece diagnostics."""

    composition_id: str
    name: str
    slots: list[AssemblySlot] = Field(default_factory=list)
    capabilities: list[CapabilitySpec] = Field(default_factory=list)
    compatibility_issues: list[CompatibilityIssue] = Field(default_factory=list)
    missing_pieces: list[MissingPiece] = Field(default_factory=list)
    is_complete: bool = False
    is_compatible: bool = False


class AssemblyFloorService:
    """Service for composing architectures from real verified capabilities."""

    def __init__(self) -> None:
        self._catalog: dict[str, CapabilitySpec] = {}
        self._compositions: dict[str, AssemblyComposition] = {}

    def register_capability(self, capability: CapabilitySpec) -> CapabilitySpec:
        """Register or update a capability in the Assembly Floor catalog."""
        self._catalog[capability.capability_id] = capability
        return capability

    def list_capabilities(
        self,
        min_maturity: CapabilityMaturity | None = None,
    ) -> list[CapabilitySpec]:
        """List registered capabilities, optionally filtered by minimum maturity."""
        caps = list(self._catalog.values())
        if min_maturity is not None:
            min_rank = _MATURITY_ORDER[min_maturity]
            caps = [c for c in caps if _MATURITY_ORDER[c.maturity] >= min_rank]
        return caps

    def compose(
        self,
        composition_id: str,
        name: str,
        slots: list[AssemblySlot],
    ) -> AssemblyComposition:
        """Compose an architecture from slots and expose compatibility and missing pieces."""
        assigned_caps: list[CapabilitySpec] = []
        missing_pieces: list[MissingPiece] = []
        compatibility_issues: list[CompatibilityIssue] = []

        for slot in slots:
            if not slot.assigned_capability_id:
                missing_pieces.append(
                    MissingPiece(
                        slot_id=slot.slot_id,
                        role=slot.role,
                        missing_interfaces=list(slot.required_interfaces),
                        reason="slot has no assigned capability",
                    )
                )
                continue

            cap = self._catalog.get(slot.assigned_capability_id)
            if cap is None:
                missing_pieces.append(
                    MissingPiece(
                        slot_id=slot.slot_id,
                        role=slot.role,
                        missing_interfaces=list(slot.required_interfaces),
                        reason=f"capability '{slot.assigned_capability_id}' not found in catalog",
                    )
                )
                continue

            assigned_caps.append(cap)

            provided = set(cap.provides)
            lacking = [iface for iface in slot.required_interfaces if iface not in provided]
            if lacking:
                missing_pieces.append(
                    MissingPiece(
                        slot_id=slot.slot_id,
                        role=slot.role,
                        missing_interfaces=lacking,
                        reason=f"capability '{cap.capability_id}' lacks required interfaces",
                    )
                )

            if not cap.verified:
                compatibility_issues.append(
                    CompatibilityIssue(
                        source_id=cap.capability_id,
                        target_id=slot.slot_id,
                        status=CompatibilityStatus.PARTIAL,
                        reason=f"capability '{cap.capability_id}' is not verified",
                    )
                )

        all_provided: set[str] = set()
        for cap in assigned_caps:
            all_provided.update(cap.provides)

        for cap in assigned_caps:
            unmet = [req for req in cap.requires if req not in all_provided]
            if unmet:
                compatibility_issues.append(
                    CompatibilityIssue(
                        source_id=cap.capability_id,
                        target_id="composition",
                        status=CompatibilityStatus.INCOMPATIBLE,
                        reason=f"unmet dependencies: {', '.join(unmet)}",
                    )
                )

        is_complete = len(missing_pieces) == 0
        is_compatible = not any(
            issue.status == CompatibilityStatus.INCOMPATIBLE
            for issue in compatibility_issues
        )

        composition = AssemblyComposition(
            composition_id=composition_id,
            name=name,
            slots=slots,
            capabilities=assigned_caps,
            compatibility_issues=compatibility_issues,
            missing_pieces=missing_pieces,
            is_complete=is_complete,
            is_compatible=is_compatible,
        )
        self._compositions[composition_id] = composition
        return composition

    def get_composition(self, composition_id: str) -> AssemblyComposition | None:
        """Retrieve a persisted composition by ID."""
        return self._compositions.get(composition_id)

    def list_compositions(self) -> list[AssemblyComposition]:
        """List all persisted compositions."""
        return list(self._compositions.values())
