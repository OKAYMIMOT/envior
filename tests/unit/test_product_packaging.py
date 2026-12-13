"""Unit tests for PR 13.8 — Product packaging."""

from __future__ import annotations

import pytest

from workers.foundry.product_packaging import (
    PackageArtifactSpec,
    build_operator_runbook,
    package_product,
    verify_clean_env_readiness,
)


def test_package_product_reproducible_and_verified() -> None:
    result = package_product(project_name="Envior Demo", version="1.2.0")

    assert result.project_name == "Envior Demo"
    assert result.package_slug == "envior-demo"
    assert result.version == "1.2.0"
    assert result.reproducible is True
    assert result.verification.passed is True
    assert result.verification.missing_steps == ()
    assert "instructor-container-blueprint" in result.reused_capabilities
    assert "instructor-api-subsystem" in result.reused_capabilities

    artifact_types = {a.artifact_type for a in result.artifacts}
    assert artifact_types == {
        "wheel",
        "container_image",
        "env_template",
        "operator_guide",
        "checksum_manifest",
    }
    assert result.to_dict()["reproducible"] is True


def test_package_product_is_deterministic() -> None:
    first = package_product(project_name="Envior Demo", version="0.1.0")
    second = package_product(project_name="Envior Demo", version="0.1.0")

    assert first.to_dict() == second.to_dict()


def test_verify_clean_env_readiness_detects_missing_steps() -> None:
    runbook = build_operator_runbook(project_name="Envior Demo", package_slug="envior-demo")
    partial_artifacts = (
        PackageArtifactSpec(
            name="envior-demo.whl",
            artifact_type="wheel",
            relative_path="dist/envior-demo.whl",
            reused_capability="instructor-api-subsystem",
            sha256="a" * 64,
        ),
    )

    verification = verify_clean_env_readiness(artifacts=partial_artifacts, runbook=runbook)

    assert verification.passed is False
    assert verification.install_ready is True
    assert verification.configure_ready is False
    assert verification.run_ready is False
    assert verification.test_ready is False
    assert verification.missing_steps == ("configure", "run", "test")


def test_verify_clean_env_readiness_rejects_unknown_artifact_type() -> None:
    runbook = build_operator_runbook(project_name="Envior Demo", package_slug="envior-demo")
    bad_artifacts = (
        PackageArtifactSpec(
            name="bad.bin",
            artifact_type="unknown_type",
            relative_path="dist/bad.bin",
            reused_capability="instructor-api-subsystem",
            sha256="b" * 64,
        ),
    )

    with pytest.raises(ValueError, match="Unsupported artifact types"):
        verify_clean_env_readiness(artifacts=bad_artifacts, runbook=runbook)


def test_package_product_validation_errors() -> None:
    with pytest.raises(ValueError, match="version must be non-empty"):
        package_product(project_name="Envior Demo", version="   ")

    with pytest.raises(ValueError, match="L3\\+ verified capability"):
        package_product(
            project_name="Envior Demo",
            capabilities=[{"name": "draft-cap", "maturity": "L1"}],
        )

    with pytest.raises(ValueError, match="required_env_var"):
        package_product(project_name="Envior Demo", required_env_vars=())
