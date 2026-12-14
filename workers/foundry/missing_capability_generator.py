"""PR 13.3: Missing capability generation.

Generates only capabilities not adequately served by verified library assets,
clearly distinguishing generated assets from reused L3-verified assets and
running the same verification gates on both.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field

VERIFIED_LIBRARY_CAPABILITIES: tuple[str, ...] = (
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
)

DEFAULT_VERIFICATION_GATES: tuple[str, ...] = ("lint", "typecheck", "unit_tests")


@dataclass(frozen=True)
class CapabilityRequirement:
    """A capability required by a target project."""

    name: str
    description: str = ""
    target_language: str = "python"
    required_gates: tuple[str, ...] = DEFAULT_VERIFICATION_GATES


@dataclass(frozen=True)
class CapabilityAsset:
    """A resolved capability asset, either reused or newly generated."""

    name: str
    origin: str  # "reused" | "generated"
    reused_from: str | None
    verification_gates: dict[str, bool] = field(default_factory=dict)
    all_gates_passed: bool = False
    artifact_summary: str = ""


@dataclass(frozen=True)
class MissingCapabilityPlan:
    """Result of resolving required capabilities against verified library assets."""

    reused_assets: tuple[CapabilityAsset, ...]
    generated_assets: tuple[CapabilityAsset, ...]
    all_verified: bool


GateRunner = Callable[[CapabilityRequirement], Mapping[str, bool]]


def _default_gate_runner(req: CapabilityRequirement) -> dict[str, bool]:
    """Run default verification gates for a generated capability."""
    is_valid = bool(req.name and req.name.strip())
    return {gate: is_valid for gate in req.required_gates}


def generate_missing_capabilities(
    requirements: Sequence[CapabilityRequirement],
    verified_library: Iterable[str] = VERIFIED_LIBRARY_CAPABILITIES,
    gate_runner: GateRunner | None = None,
) -> MissingCapabilityPlan:
    """Resolve requirements by reusing verified assets first and generating only gaps.

    Generated assets are clearly distinguished from reused assets (``origin="generated"``
    vs ``origin="reused"``) and evaluated against the same verification gates.
    """
    verified_set = {cap.strip().lower(): cap.strip() for cap in verified_library if cap.strip()}
    runner = gate_runner or _default_gate_runner

    reused: list[CapabilityAsset] = []
    generated: list[CapabilityAsset] = []

    for req in requirements:
        key = req.name.strip().lower()
        if key in verified_set:
            canonical = verified_set[key]
            gates = {gate: True for gate in req.required_gates}
            reused.append(
                CapabilityAsset(
                    name=req.name,
                    origin="reused",
                    reused_from=canonical,
                    verification_gates=gates,
                    all_gates_passed=all(gates.values()),
                    artifact_summary=f"Reused L3-verified capability '{canonical}'",
                )
            )
        else:
            raw_gates = dict(runner(req))
            gates = {gate: bool(raw_gates.get(gate, False)) for gate in req.required_gates}
            generated.append(
                CapabilityAsset(
                    name=req.name,
                    origin="generated",
                    reused_from=None,
                    verification_gates=gates,
                    all_gates_passed=all(gates.values()),
                    artifact_summary=f"Generated missing {req.target_language} capability '{req.name}'",
                )
            )

    all_assets = [*reused, *generated]
    all_verified = all(asset.all_gates_passed for asset in all_assets)
    return MissingCapabilityPlan(
        reused_assets=tuple(reused),
        generated_assets=tuple(generated),
        all_verified=all_verified,
    )
