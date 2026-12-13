"""PR 13.1 — Application blueprint.

Define app structure, runtime, data model, interfaces, integrations, and quality targets.
"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

from workers.foundry.intake import parse_requirements


class AppStructureSpec(BaseModel):
    """Directory and module layout for the target application."""

    root_dirs: list[str] = Field(default_factory=lambda: ["app", "tests", "docs"])
    source_dirs: list[str] = Field(
        default_factory=lambda: ["app/api", "app/models", "app/services"]
    )
    test_dirs: list[str] = Field(default_factory=lambda: ["tests/unit", "tests/integration"])


class RuntimeSpec(BaseModel):
    """Runtime and framework configuration."""

    language: str = "python"
    framework: str = "fastapi"
    python_version: str = "3.11"
    entrypoint: str = "app/main.py"
    package_manager: str = "pip"


class DataModelField(BaseModel):
    """Field definition for an application data model."""

    name: str
    field_type: str = "str"
    required: bool = True
    description: str = ""


class DataModelSpec(BaseModel):
    """Data model specification."""

    name: str
    fields: list[DataModelField] = Field(default_factory=list)
    persistence: str = "sqlite"


class InterfaceSpec(BaseModel):
    """External or internal interface exposed by the application."""

    name: str
    kind: str = "http_api"
    protocol: str = "REST"
    endpoints: list[str] = Field(default_factory=list)
    auth_required: bool = True


class IntegrationSpec(BaseModel):
    """External or verified capability integration."""

    name: str
    capability_id: str
    purpose: str = ""
    secrets_required: list[str] = Field(default_factory=list)


class QualityTargets(BaseModel):
    """Quality gates and targets for the generated application."""

    min_test_coverage: float = 0.80
    max_lint_errors: int = 0
    require_type_hints: bool = True
    require_healthcheck: bool = True


class ApplicationBlueprint(BaseModel):
    """Complete application blueprint mapped to approved requirements and architecture."""

    blueprint_id: str = Field(default_factory=lambda: f"bp-{uuid4().hex[:12]}")
    app_name: str
    requirement_id: str
    architecture_id: str
    approved: bool = True
    structure: AppStructureSpec = Field(default_factory=AppStructureSpec)
    runtime: RuntimeSpec = Field(default_factory=RuntimeSpec)
    data_models: list[DataModelSpec] = Field(default_factory=list)
    interfaces: list[InterfaceSpec] = Field(default_factory=list)
    integrations: list[IntegrationSpec] = Field(default_factory=list)
    quality_targets: QualityTargets = Field(default_factory=QualityTargets)
    reused_capabilities: list[str] = Field(default_factory=list)
    requirement_mappings: dict[str, list[str]] = Field(default_factory=dict)


def build_application_blueprint(
    *,
    app_name: str,
    requirements: dict[str, Any] | str,
    architecture: dict[str, Any],
    approved: bool = True,
    reused_capabilities: list[str] | None = None,
) -> ApplicationBlueprint:
    """Build an ApplicationBlueprint from approved requirements and architecture."""
    if not approved:
        raise ValueError("Cannot build blueprint from unapproved requirements or architecture.")

    cleaned_name = app_name.strip()
    if not cleaned_name:
        raise ValueError("app_name must be a non-empty string.")

    req_dict = (
        parse_requirements(cleaned_name, requirements)
        if isinstance(requirements, str)
        else dict(requirements)
    )
    requirement_id = str(req_dict.get("requirement_id") or req_dict.get("id") or "req-default")
    architecture_id = str(
        architecture.get("architecture_id")
        or architecture.get("id")
        or architecture.get("selected_architecture")
        or ""
    ).strip()
    if not architecture_id:
        raise ValueError(
            "architecture must include an architecture_id, id, or selected_architecture."
        )

    raw_runtime = architecture.get("runtime")
    runtime_cfg = raw_runtime if isinstance(raw_runtime, dict) else {}
    runtime = RuntimeSpec(
        language=str(runtime_cfg.get("language", "python")),
        framework=str(runtime_cfg.get("framework", "fastapi")),
        python_version=str(runtime_cfg.get("python_version", "3.11")),
        entrypoint=str(runtime_cfg.get("entrypoint", "app/main.py")),
        package_manager=str(runtime_cfg.get("package_manager", "pip")),
    )

    raw_entities = req_dict.get("entities") or req_dict.get("data_models") or ["Item"]
    data_models = [
        DataModelSpec(
            name=str(entity),
            fields=[
                DataModelField(
                    name="id",
                    field_type="str",
                    required=True,
                    description="Primary identifier",
                ),
                DataModelField(
                    name="name",
                    field_type="str",
                    required=True,
                    description="Display name",
                ),
            ],
            persistence=str(architecture.get("persistence", "sqlite")),
        )
        for entity in raw_entities
    ]

    raw_endpoints = req_dict.get("endpoints") or ["/health", "/api/v1/items"]
    interfaces = [
        InterfaceSpec(
            name=f"{cleaned_name}-api",
            kind=str(architecture.get("interface_kind", "http_api")),
            protocol=str(architecture.get("protocol", "REST")),
            endpoints=[str(ep) for ep in raw_endpoints],
            auth_required=bool(req_dict.get("auth_required", True)),
        )
    ]

    caps = list(reused_capabilities or req_dict.get("capabilities") or [])
    integrations = [
        IntegrationSpec(
            name=cap,
            capability_id=cap,
            purpose=f"Reused verified capability: {cap}",
        )
        for cap in caps
    ]

    raw_quality = req_dict.get("quality_targets")
    quality_cfg = raw_quality if isinstance(raw_quality, dict) else {}
    quality_targets = QualityTargets(
        min_test_coverage=float(quality_cfg.get("min_test_coverage", 0.80)),
        max_lint_errors=int(quality_cfg.get("max_lint_errors", 0)),
        require_type_hints=bool(quality_cfg.get("require_type_hints", True)),
        require_healthcheck=bool(quality_cfg.get("require_healthcheck", True)),
    )

    requirement_mappings: dict[str, list[str]] = {}
    for entity in raw_entities:
        requirement_mappings[f"entity:{entity}"] = [f"data_model:{entity}"]
    for ep in raw_endpoints:
        requirement_mappings[f"endpoint:{ep}"] = [f"interface:{cleaned_name}-api"]
    for cap in caps:
        requirement_mappings[f"capability:{cap}"] = [f"integration:{cap}"]

    return ApplicationBlueprint(
        app_name=cleaned_name,
        requirement_id=requirement_id,
        architecture_id=architecture_id,
        approved=approved,
        structure=AppStructureSpec(),
        runtime=runtime,
        data_models=data_models,
        interfaces=interfaces,
        integrations=integrations,
        quality_targets=quality_targets,
        reused_capabilities=caps,
        requirement_mappings=requirement_mappings,
    )


def validate_blueprint_alignment(
    blueprint: ApplicationBlueprint,
    requirements: dict[str, Any],
    architecture: dict[str, Any],
) -> dict[str, Any]:
    """Verify that the blueprint maps to approved requirements and architecture."""
    errors: list[str] = []
    missing_mappings: list[str] = []

    if not blueprint.approved:
        errors.append("Blueprint is not marked as approved.")

    expected_req_id = str(
        requirements.get("requirement_id") or requirements.get("id") or "req-default"
    )
    if blueprint.requirement_id != expected_req_id:
        errors.append(f"requirement_id mismatch: {blueprint.requirement_id} != {expected_req_id}")

    expected_arch_id = str(
        architecture.get("architecture_id")
        or architecture.get("id")
        or architecture.get("selected_architecture")
        or ""
    ).strip()
    if expected_arch_id and blueprint.architecture_id != expected_arch_id:
        errors.append(
            f"architecture_id mismatch: {blueprint.architecture_id} != {expected_arch_id}"
        )

    for entity in requirements.get("entities") or []:
        key = f"entity:{entity}"
        if key not in blueprint.requirement_mappings:
            missing_mappings.append(key)

    for cap in requirements.get("capabilities") or []:
        key = f"capability:{cap}"
        if key not in blueprint.requirement_mappings:
            missing_mappings.append(key)

    aligned = len(errors) == 0 and len(missing_mappings) == 0
    return {
        "aligned": aligned,
        "missing_mappings": missing_mappings,
        "errors": errors,
    }
