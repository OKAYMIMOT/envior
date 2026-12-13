"""PR 13.2 — Reuse-first assembly: select verified components and generate integration adapters."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from workers.foundry.assembler import validate_identifier, validate_project_name
from workers.provisioning.builder import slugify

_MATURITY_ORDER = {"L0": 0, "L1": 1, "L2": 2, "L3": 3, "L4": 4, "L5": 5}

DEFAULT_L3_VERIFIED_CAPABILITIES: tuple[dict[str, Any], ...] = (
    {
        "name": "instructor-container-blueprint",
        "maturity": "L3",
        "domain": "container",
        "license": "MIT",
        "interface": "container_runtime",
    },
    {
        "name": "instructor-data-models",
        "maturity": "L3",
        "domain": "data-models",
        "license": "MIT",
        "interface": "pydantic_models",
    },
    {
        "name": "instructor-api-subsystem",
        "maturity": "L3",
        "domain": "api",
        "license": "MIT",
        "interface": "rest_api",
    },
    {
        "name": "resend-python-container-blueprint",
        "maturity": "L3",
        "domain": "notifications",
        "license": "MIT",
        "interface": "email_delivery",
    },
    {
        "name": "openai-swarm-data-models",
        "maturity": "L3",
        "domain": "orchestration",
        "license": "MIT",
        "interface": "agent_handoff_models",
    },
    {
        "name": "qdrant-client-data-models",
        "maturity": "L3",
        "domain": "vector-search",
        "license": "Apache-2.0",
        "interface": "vector_index_models",
    },
    {
        "name": "unleash-client-python-container-blueprint",
        "maturity": "L3",
        "domain": "feature-flags",
        "license": "Apache-2.0",
        "interface": "feature_toggle_client",
    },
    {
        "name": "stripe-python-api-subsystem",
        "maturity": "L3",
        "domain": "billing",
        "license": "MIT",
        "interface": "billing_api",
    },
)


@dataclass(frozen=True)
class ReuseDecision:
    """Traceable decision for a candidate capability."""

    capability_name: str
    maturity: str
    domain: str
    selected: bool
    reason: str
    trace_id: str


@dataclass(frozen=True)
class IntegrationAdapter:
    """Generated integration adapter specification for a reused capability."""

    adapter_id: str
    source_capability: str
    adapter_module: str
    target_interface: str
    trace_id: str
    code: str


@dataclass(frozen=True)
class ReuseAssemblyResult:
    """Complete traceable output of reuse-first assembly."""

    project_name: str
    min_maturity: str
    selected_components: list[ReuseDecision] = field(default_factory=list)
    excluded_components: list[ReuseDecision] = field(default_factory=list)
    integration_adapters: list[IntegrationAdapter] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _generate_adapter_code(capability_name: str, adapter_module: str, interface: str) -> str:
    """Generate a minimal, traceable Python integration adapter stub."""
    class_prefix = "".join(part.capitalize() for part in slugify(capability_name).split("-"))
    return (
        f'"""Auto-generated integration adapter for {capability_name}."""\n\n'
        f"class {class_prefix}Adapter:\n"
        f'    source_capability = "{capability_name}"\n'
        f'    target_interface = "{interface}"\n\n'
        f"    def connect(self) -> dict[str, str]:\n"
        f'        return {{"capability": self.source_capability, "interface": self.target_interface, "module": "{adapter_module}"}}\n'
    )


def assemble_reuse_first(
    *,
    project_name: str,
    candidates: list[dict[str, Any]] | None = None,
    required_domains: set[str] | None = None,
    min_maturity: str = "L3",
    blocked_licenses: set[str] | None = None,
) -> ReuseAssemblyResult:
    """Select verified components and generate integration adapters with traceable decisions."""
    safe_project = validate_project_name(project_name)
    if min_maturity not in _MATURITY_ORDER:
        raise ValueError(f"Unsupported maturity level: {min_maturity!r}")

    min_rank = _MATURITY_ORDER[min_maturity]
    blocked = {lic.upper() for lic in (blocked_licenses or {"GPL-3.0", "AGPL-3.0"})}
    pool = candidates if candidates is not None else list(DEFAULT_L3_VERIFIED_CAPABILITIES)

    selected: list[ReuseDecision] = []
    excluded: list[ReuseDecision] = []
    adapters: list[IntegrationAdapter] = []

    for idx, item in enumerate(pool, start=1):
        name = validate_identifier(str(item.get("name", "")), field="capability_name")
        maturity = str(item.get("maturity", "L0")).upper()
        domain = str(item.get("domain", "general"))
        license_name = str(item.get("license", "UNKNOWN")).upper()
        interface = str(item.get("interface", "generic_adapter"))
        deprecated = bool(item.get("deprecated", False))
        trace_id = f"reuse-{slugify(safe_project)}-{idx:03d}"

        if deprecated:
            excluded.append(
                ReuseDecision(
                    capability_name=name,
                    maturity=maturity,
                    domain=domain,
                    selected=False,
                    reason="Excluded: capability is marked deprecated.",
                    trace_id=trace_id,
                )
            )
            continue

        if _MATURITY_ORDER.get(maturity, -1) < min_rank:
            excluded.append(
                ReuseDecision(
                    capability_name=name,
                    maturity=maturity,
                    domain=domain,
                    selected=False,
                    reason=f"Excluded: maturity {maturity} is below required {min_maturity}.",
                    trace_id=trace_id,
                )
            )
            continue

        if license_name in blocked:
            excluded.append(
                ReuseDecision(
                    capability_name=name,
                    maturity=maturity,
                    domain=domain,
                    selected=False,
                    reason=f"Excluded: license {license_name} is in blocked policy set.",
                    trace_id=trace_id,
                )
            )
            continue

        if required_domains is not None and domain not in required_domains:
            excluded.append(
                ReuseDecision(
                    capability_name=name,
                    maturity=maturity,
                    domain=domain,
                    selected=False,
                    reason=f"Excluded: domain '{domain}' not in required domains {sorted(required_domains)}.",
                    trace_id=trace_id,
                )
            )
            continue

        selected.append(
            ReuseDecision(
                capability_name=name,
                maturity=maturity,
                domain=domain,
                selected=True,
                reason=f"Selected: verified {maturity} capability in domain '{domain}' with {license_name} license.",
                trace_id=trace_id,
            )
        )
        adapter_slug = slugify(name).replace("-", "_")
        adapter_module = f"adapters.{adapter_slug}_adapter"
        adapters.append(
            IntegrationAdapter(
                adapter_id=f"adapter-{slugify(name)}",
                source_capability=name,
                adapter_module=adapter_module,
                target_interface=interface,
                trace_id=trace_id,
                code=_generate_adapter_code(name, adapter_module, interface),
            )
        )

    total = len(pool)
    reuse_ratio = round(len(selected) / total, 4) if total else 0.0
    summary = {
        "total_evaluated": total,
        "selected_count": len(selected),
        "excluded_count": len(excluded),
        "adapters_generated": len(adapters),
        "reuse_ratio": reuse_ratio,
    }
    return ReuseAssemblyResult(
        project_name=safe_project,
        min_maturity=min_maturity,
        selected_components=selected,
        excluded_components=excluded,
        integration_adapters=adapters,
        summary=summary,
    )
