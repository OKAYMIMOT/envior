"""Unit tests for Product Viewer / Launch Deck (PR 18.8)."""

import pytest

from packages.foundry_ui.launch_deck import (
    CheckStatus,
    LaunchDeckService,
    ProductArtifact,
    ProductRunState,
    ReadinessLevel,
    RunnableProduct,
    SecurityScanRecord,
    TestRunRecord,
)


def _artifact(artifact_id: str = "art-1") -> ProductArtifact:
    return ProductArtifact(
        artifact_id=artifact_id,
        name="envior-api.tar.gz",
        artifact_type="container_image",
        uri="oci://registry.enviorlab.app/envior-api:1.0.0",
        sha256="a" * 64,
        size_bytes=1024,
    )


def _passing_tests() -> TestRunRecord:
    return TestRunRecord(
        run_id="test-1",
        suite_name="unit",
        status=CheckStatus.PASSED,
        passed_count=42,
        failed_count=0,
        duration_seconds=1.5,
    )


def _clean_scan() -> SecurityScanRecord:
    return SecurityScanRecord(
        scan_id="scan-1",
        scanner="trivy",
        status=CheckStatus.PASSED,
        critical_findings=0,
        high_findings=0,
        medium_findings=1,
    )


def test_ready_product_and_snapshot() -> None:
    svc = LaunchDeckService()
    product = RunnableProduct(
        product_id="prod-1",
        name="Envior API",
        version="1.0.0",
        run_state=ProductRunState.RUNNING,
        entrypoint="uvicorn apps.api.main:app",
        artifacts=[_artifact()],
        test_runs=[_passing_tests()],
        security_scans=[_clean_scan()],
    )
    stored = svc.register_product(product)
    assert stored.readiness is not None
    assert stored.readiness.level == ReadinessLevel.READY
    assert stored.readiness.blocking_reasons == []
    assert all(g.passed for g in stored.readiness.gates)

    snapshot = svc.get_snapshot()
    assert snapshot.total_products == 1
    assert snapshot.ready_count == 1
    assert snapshot.blocked_count == 0


def test_blocked_product_missing_gates() -> None:
    svc = LaunchDeckService()
    product = RunnableProduct(
        product_id="prod-2",
        name="Broken Worker",
        version="0.1.0",
        run_state=ProductRunState.FAILED,
        entrypoint="python worker.py",
        artifacts=[],
        test_runs=[
            TestRunRecord(
                run_id="test-2",
                suite_name="integration",
                status=CheckStatus.FAILED,
                passed_count=3,
                failed_count=2,
            )
        ],
        security_scans=[
            SecurityScanRecord(
                scan_id="scan-2",
                scanner="bandit",
                status=CheckStatus.FAILED,
                critical_findings=1,
                high_findings=0,
            )
        ],
    )
    stored = svc.register_product(product)
    assert stored.readiness is not None
    assert stored.readiness.level == ReadinessLevel.BLOCKED
    assert len(stored.readiness.blocking_reasons) == 3

    failed_only = svc.list_products(run_state=ProductRunState.FAILED)
    assert [p.product_id for p in failed_only] == ["prod-2"]


def test_evaluate_readiness_unknown_product_raises() -> None:
    svc = LaunchDeckService()
    with pytest.raises(KeyError):
        svc.evaluate_readiness("missing-id")
