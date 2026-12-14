"""System capability registry for Discovery Network orchestration (PR 10.2).

Each system publishes capabilities, input/output schemas, versions, cost
estimates, and constraints. The orchestrator routes only to systems whose
declared contracts match.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from packages.network_orchestration.workflow_engine import SystemDescriptor


class SystemNotRegisteredError(KeyError):
    """Raised when a system_id is not found in the capability registry."""


class ContractMismatchError(ValueError):
    """Raised when no system (or a preferred system) matches the required contract."""


def _parse_version(version: str) -> tuple[int, ...]:
    parts: list[int] = []
    for token in version.strip().lstrip("v").split("."):
        digits = "".join(ch for ch in token if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


@dataclass(frozen=True)
class CapabilityContract:
    """Declared contract for a single system capability."""

    capability: str
    version: str = "1.0.0"
    input_schema: dict[str, Any] = field(default_factory=dict)
    output_schema: dict[str, Any] = field(default_factory=dict)
    cost_estimate: float = 0.0
    constraints: dict[str, Any] = field(default_factory=dict)


@dataclass
class SystemRegistration:
    """A system registered in the Discovery Network capability registry."""

    system_id: str
    name: str
    version: str = "1.0.0"
    capabilities: list[CapabilityContract] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    registered_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_descriptor(self) -> SystemDescriptor:
        """Convert to a workflow_engine SystemDescriptor."""
        return SystemDescriptor(
            system_id=self.system_id,
            capabilities=[c.capability for c in self.capabilities],
        )


class CapabilityRegistry:
    """In-memory registry of system capabilities and contract-based router."""

    def __init__(self) -> None:
        self._systems: dict[str, SystemRegistration] = {}

    def register(self, registration: SystemRegistration) -> SystemRegistration:
        """Register or update a system and its capability contracts."""
        if not registration.system_id:
            raise ValueError("system_id must be non-empty")
        self._systems[registration.system_id] = registration
        return registration

    def unregister(self, system_id: str) -> None:
        """Remove a system from the registry."""
        if system_id not in self._systems:
            raise SystemNotRegisteredError(f"System not registered: {system_id}")
        del self._systems[system_id]

    def get(self, system_id: str) -> SystemRegistration:
        """Retrieve a registered system by ID."""
        if system_id not in self._systems:
            raise SystemNotRegisteredError(f"System not registered: {system_id}")
        return self._systems[system_id]

    def list_systems(self) -> list[SystemRegistration]:
        """Return all registered systems."""
        return list(self._systems.values())

    @staticmethod
    def matches_contract(
        contract: CapabilityContract,
        required_capability: str,
        *,
        input_payload: dict[str, Any] | None = None,
        required_output_fields: set[str] | None = None,
        max_cost: float | None = None,
        min_version: str | None = None,
        required_constraints: dict[str, Any] | None = None,
    ) -> bool:
        """Return True iff the capability contract satisfies all requirements."""
        if contract.capability != required_capability:
            return False

        if max_cost is not None and contract.cost_estimate > max_cost:
            return False

        if min_version is not None and _parse_version(contract.version) < _parse_version(
            min_version
        ):
            return False

        if input_payload is not None and contract.input_schema:
            required_fields = contract.input_schema.get("required", [])
            for field_name in required_fields:
                if field_name not in input_payload:
                    return False

        if required_output_fields:
            output_props = contract.output_schema.get("properties", contract.output_schema)
            if not required_output_fields.issubset(set(output_props.keys())):
                return False

        if required_constraints:
            for key, expected in required_constraints.items():
                if contract.constraints.get(key) != expected:
                    return False

        return True

    def find_matching_systems(
        self,
        required_capability: str,
        *,
        input_payload: dict[str, Any] | None = None,
        required_output_fields: set[str] | None = None,
        max_cost: float | None = None,
        min_version: str | None = None,
        required_constraints: dict[str, Any] | None = None,
    ) -> list[tuple[SystemRegistration, CapabilityContract]]:
        """Find all (system, contract) pairs matching the requirements, ordered by cost."""
        matches: list[tuple[SystemRegistration, CapabilityContract]] = []
        for system in self._systems.values():
            for contract in system.capabilities:
                if self.matches_contract(
                    contract,
                    required_capability,
                    input_payload=input_payload,
                    required_output_fields=required_output_fields,
                    max_cost=max_cost,
                    min_version=min_version,
                    required_constraints=required_constraints,
                ):
                    matches.append((system, contract))
                    break
        matches.sort(key=lambda pair: (pair[1].cost_estimate, pair[0].system_id))
        return matches

    def route(
        self,
        required_capability: str,
        *,
        input_payload: dict[str, Any] | None = None,
        required_output_fields: set[str] | None = None,
        max_cost: float | None = None,
        min_version: str | None = None,
        required_constraints: dict[str, Any] | None = None,
        preferred_system_id: str | None = None,
    ) -> SystemRegistration:
        """Route to a system whose declared contract matches the request."""
        if preferred_system_id is not None:
            system = self.get(preferred_system_id)
            for contract in system.capabilities:
                if self.matches_contract(
                    contract,
                    required_capability,
                    input_payload=input_payload,
                    required_output_fields=required_output_fields,
                    max_cost=max_cost,
                    min_version=min_version,
                    required_constraints=required_constraints,
                ):
                    return system
            raise ContractMismatchError(
                f"Preferred system '{preferred_system_id}' does not match contract for '{required_capability}'"
            )

        matches = self.find_matching_systems(
            required_capability,
            input_payload=input_payload,
            required_output_fields=required_output_fields,
            max_cost=max_cost,
            min_version=min_version,
            required_constraints=required_constraints,
        )
        if not matches:
            raise ContractMismatchError(
                f"No registered system matches contract for '{required_capability}'"
            )
        return matches[0][0]

    def to_system_descriptors(self) -> list[SystemDescriptor]:
        """Export all registered systems as workflow_engine SystemDescriptors."""
        return [system.to_descriptor() for system in self._systems.values()]
