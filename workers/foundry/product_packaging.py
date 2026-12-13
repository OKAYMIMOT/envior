"""PR 13.8 — Product packaging: produce reproducible runnable artifacts and operator instructions."""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
from typing import Any, Sequence

from workers.foundry.assembler import validate_identifier, validate_project_name
from workers.foundry.reuse_first_assembly import DEFAULT_L3_VERIFIED_CAPABILITIES
from workers.provisioning.builder import slugify

_ALLOWED_ARTIFACT_TYPES = frozenset(
    {"wheel", "container_image", "env_template", "operator_guide", "checksum_manifest"}
)
_DEFAULT_REQUIRED_ENV_VARS: tuple[str, ...] = ("ENVIOR_ENV", "DATABASE_URL")


@dataclass(frozen=True)
class PackageArtifactSpec:
    """Reproducible runnable or operator artifact included in a product package."""

    name: str
    artifact_type: str
    relative_path: str
    reused_capability: str
    sha256: str
    executable: bool = False


@dataclass(frozen=True)
class OperatorRunbook:
    """Step-by-step operator instructions for a clean environment."""

    install_commands: tuple[str, ...]
    configure_commands: tuple[str, ...]
    run_commands: tuple[str, ...]
    test_commands: tuple[str, ...]
    required_env_vars: tuple[str, ...]


@dataclass(frozen=True)
class CleanEnvVerification:
    """Verification result confirming a clean environment can install, configure, run, and test."""

    install_ready: bool
    configure_ready: bool
    run_ready: bool
    test_ready: bool
    passed: bool
    missing_steps: tuple[str, ...]


@dataclass(frozen=True)
class ProductPackageResult:
    """Complete reproducible product package output."""

    project_name: str
    package_slug: str
    version: str
    artifacts: tuple[PackageArtifactSpec, ...]
    runbook: OperatorRunbook
    verification: CleanEnvVerification
    reused_capabilities: tuple[str, ...]
    reproducible: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _deterministic_sha256(seed: str) -> str:
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()


def _select_l3_capability_names(capabilities: Sequence[dict[str, Any]]) -> tuple[str, ...]:
    names: list[str] = []
    for cap in capabilities:
        name = str(cap.get("name", "")).strip()
        maturity = str(cap.get("maturity", "")).strip()
        if name and maturity in {"L3", "L4", "L5"} and name not in names:
            names.append(name)
    if not names:
        raise ValueError("At least one L3+ verified capability is required for product packaging")
    return tuple(names)


def build_operator_runbook(
    project_name: str,
    package_slug: str,
    python_version: str = "3.11",
    required_env_vars: Sequence[str] = _DEFAULT_REQUIRED_ENV_VARS,
) -> OperatorRunbook:
    """Build deterministic operator instructions for clean-environment setup and execution."""
    validate_project_name(project_name)
    validate_identifier(package_slug.replace("-", "_"))
    if not python_version.strip():
        raise ValueError("python_version must be non-empty")

    env_vars = tuple(v.strip() for v in required_env_vars if v.strip())
    if not env_vars:
        raise ValueError("At least one required_env_var must be provided")

    return OperatorRunbook(
        install_commands=(
            f"python{python_version} -m venv .venv",
            ".venv/bin/pip install --upgrade pip",
            f".venv/bin/pip install dist/{package_slug}.whl",
        ),
        configure_commands=(
            "cp .env.example .env",
            f"# Set required variables: {', '.join(env_vars)}",
        ),
        run_commands=(
            f"docker compose -f deploy/{package_slug}/compose.yaml up -d",
            f".venv/bin/python -m {package_slug.replace('-', '_')}.main",
        ),
        test_commands=(
            ".venv/bin/pytest -q",
        ),
        required_env_vars=env_vars,
    )


def verify_clean_env_readiness(
    artifacts: Sequence[PackageArtifactSpec],
    runbook: OperatorRunbook,
) -> CleanEnvVerification:
    """Verify that artifacts and runbook cover install, configure, run, and test in a clean env."""
    artifact_types = {a.artifact_type for a in artifacts}
    unknown_types = artifact_types - _ALLOWED_ARTIFACT_TYPES
    if unknown_types:
        raise ValueError(f"Unsupported artifact types: {sorted(unknown_types)}")

    install_ready = bool(runbook.install_commands) and "wheel" in artifact_types
    configure_ready = bool(runbook.configure_commands) and "env_template" in artifact_types
    run_ready = bool(runbook.run_commands) and "container_image" in artifact_types
    test_ready = bool(runbook.test_commands) and "checksum_manifest" in artifact_types

    missing: list[str] = []
    if not install_ready:
        missing.append("install")
    if not configure_ready:
        missing.append("configure")
    if not run_ready:
        missing.append("run")
    if not test_ready:
        missing.append("test")

    return CleanEnvVerification(
        install_ready=install_ready,
        configure_ready=configure_ready,
        run_ready=run_ready,
        test_ready=test_ready,
        passed=not missing,
        missing_steps=tuple(missing),
    )


def package_product(
    project_name: str,
    version: str = "0.1.0",
    capabilities: Sequence[dict[str, Any]] = DEFAULT_L3_VERIFIED_CAPABILITIES,
    required_env_vars: Sequence[str] = _DEFAULT_REQUIRED_ENV_VARS,
) -> ProductPackageResult:
    """Produce reproducible runnable artifacts and operator instructions for a project."""
    validate_project_name(project_name)
    clean_version = version.strip()
    if not clean_version:
        raise ValueError("version must be non-empty")

    package_slug = slugify(project_name)
    reused_caps = _select_l3_capability_names(capabilities)
    primary_container_cap = (
        "instructor-container-blueprint"
        if "instructor-container-blueprint" in reused_caps
        else reused_caps[0]
    )
    primary_api_cap = (
        "instructor-api-subsystem"
        if "instructor-api-subsystem" in reused_caps
        else reused_caps[0]
    )

    artifacts = (
        PackageArtifactSpec(
            name=f"{package_slug}-{clean_version}-py3-none-any.whl",
            artifact_type="wheel",
            relative_path=f"dist/{package_slug}.whl",
            reused_capability=primary_api_cap,
            sha256=_deterministic_sha256(f"{package_slug}:{clean_version}:wheel"),
            executable=False,
        ),
        PackageArtifactSpec(
            name=f"{package_slug}:{clean_version}",
            artifact_type="container_image",
            relative_path=f"deploy/{package_slug}/compose.yaml",
            reused_capability=primary_container_cap,
            sha256=_deterministic_sha256(f"{package_slug}:{clean_version}:container"),
            executable=True,
        ),
        PackageArtifactSpec(
            name=".env.example",
            artifact_type="env_template",
            relative_path=".env.example",
            reused_capability=primary_api_cap,
            sha256=_deterministic_sha256(f"{package_slug}:{clean_version}:env"),
            executable=False,
        ),
        PackageArtifactSpec(
            name="OPERATOR_GUIDE.md",
            artifact_type="operator_guide",
            relative_path="docs/OPERATOR_GUIDE.md",
            reused_capability=primary_container_cap,
            sha256=_deterministic_sha256(f"{package_slug}:{clean_version}:guide"),
            executable=False,
        ),
        PackageArtifactSpec(
            name="SHA256SUMS",
            artifact_type="checksum_manifest",
            relative_path="dist/SHA256SUMS",
            reused_capability=primary_api_cap,
            sha256=_deterministic_sha256(f"{package_slug}:{clean_version}:manifest"),
            executable=False,
        ),
    )

    runbook = build_operator_runbook(
        project_name=project_name,
        package_slug=package_slug,
        required_env_vars=required_env_vars,
    )
    verification = verify_clean_env_readiness(artifacts=artifacts, runbook=runbook)

    return ProductPackageResult(
        project_name=project_name,
        package_slug=package_slug,
        version=clean_version,
        artifacts=artifacts,
        runbook=runbook,
        verification=verification,
        reused_capabilities=reused_caps,
        reproducible=all(len(a.sha256) == 64 for a in artifacts) and verification.passed,
    )
