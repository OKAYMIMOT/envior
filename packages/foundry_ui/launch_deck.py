"""Product Viewer / Launch Deck backend models and service (PR 18.8)."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class ProductRunState(str, Enum):
    READY = "ready"
    RUNNING = "running"
    STOPPED = "stopped"
    FAILED = "failed"


class CheckStatus(str, Enum):
    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"
    PENDING = "pending"


class ReadinessLevel(str, Enum):
    READY = "ready"
    BLOCKED = "blocked"
    NEEDS_REVIEW = "needs_review"


class ProductArtifact(BaseModel):
    artifact_id: str
    name: str
    artifact_type: str
    uri: str
    sha256: str
    size_bytes: int = Field(ge=0)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class TestRunRecord(BaseModel):
    run_id: str
    suite_name: str
    status: CheckStatus
    passed_count: int = Field(ge=0)
    failed_count: int = Field(ge=0)
    skipped_count: int = Field(ge=0, default=0)
    duration_seconds: float = Field(ge=0.0, default=0.0)
    executed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class SecurityScanRecord(BaseModel):
    scan_id: str
    scanner: str
    status: CheckStatus
    critical_findings: int = Field(ge=0, default=0)
    high_findings: int = Field(ge=0, default=0)
    medium_findings: int = Field(ge=0, default=0)
    low_findings: int = Field(ge=0, default=0)
    scanned_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ReadinessGate(BaseModel):
    gate_name: str
    passed: bool
    detail: str


class DeploymentReadiness(BaseModel):
    level: ReadinessLevel
    gates: list[ReadinessGate] = Field(default_factory=list)
    blocking_reasons: list[str] = Field(default_factory=list)


class RunnableProduct(BaseModel):
    product_id: str
    name: str
    version: str
    run_state: ProductRunState = ProductRunState.READY
    entrypoint: str
    environment: str = "staging"
    artifacts: list[ProductArtifact] = Field(default_factory=list)
    test_runs: list[TestRunRecord] = Field(default_factory=list)
    security_scans: list[SecurityScanRecord] = Field(default_factory=list)
    readiness: Optional[DeploymentReadiness] = None
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class LaunchDeckSnapshot(BaseModel):
    products: list[RunnableProduct] = Field(default_factory=list)
    total_products: int = 0
    ready_count: int = 0
    blocked_count: int = 0


class LaunchDeckService:
    """Service for inspecting runnable products, artifacts, tests, scans, and deployment readiness."""

    def __init__(self) -> None:
        self._products: dict[str, RunnableProduct] = {}

    def register_product(self, product: RunnableProduct) -> RunnableProduct:
        readiness = self._compute_readiness(product)
        stored = product.model_copy(update={"readiness": readiness})
        self._products[stored.product_id] = stored
        return stored

    def get_product(self, product_id: str) -> Optional[RunnableProduct]:
        return self._products.get(product_id)

    def list_products(
        self, run_state: Optional[ProductRunState] = None
    ) -> list[RunnableProduct]:
        items = list(self._products.values())
        if run_state is not None:
            items = [p for p in items if p.run_state == run_state]
        return items

    def evaluate_readiness(self, product_id: str) -> DeploymentReadiness:
        product = self._products.get(product_id)
        if product is None:
            raise KeyError(f"Unknown product_id: {product_id}")
        readiness = self._compute_readiness(product)
        self._products[product_id] = product.model_copy(update={"readiness": readiness})
        return readiness

    def get_snapshot(self) -> LaunchDeckSnapshot:
        products = list(self._products.values())
        ready_count = sum(
            1
            for p in products
            if p.readiness is not None and p.readiness.level == ReadinessLevel.READY
        )
        blocked_count = sum(
            1
            for p in products
            if p.readiness is not None and p.readiness.level == ReadinessLevel.BLOCKED
        )
        return LaunchDeckSnapshot(
            products=products,
            total_products=len(products),
            ready_count=ready_count,
            blocked_count=blocked_count,
        )

    @staticmethod
    def _compute_readiness(product: RunnableProduct) -> DeploymentReadiness:
        gates: list[ReadinessGate] = []
        blocking_reasons: list[str] = []

        has_artifacts = len(product.artifacts) > 0
        gates.append(
            ReadinessGate(
                gate_name="artifacts_present",
                passed=has_artifacts,
                detail=f"{len(product.artifacts)} artifact(s) attached",
            )
        )
        if not has_artifacts:
            blocking_reasons.append("No build artifacts attached")

        if product.test_runs:
            latest_test = max(product.test_runs, key=lambda t: t.executed_at)
            tests_ok = (
                latest_test.status == CheckStatus.PASSED
                and latest_test.failed_count == 0
            )
            detail = (
                f"{latest_test.suite_name}: {latest_test.passed_count} passed, "
                f"{latest_test.failed_count} failed"
            )
        else:
            tests_ok = False
            detail = "No test runs recorded"
        gates.append(
            ReadinessGate(gate_name="tests_passed", passed=tests_ok, detail=detail)
        )
        if not tests_ok:
            blocking_reasons.append(detail)

        if product.security_scans:
            latest_scan = max(product.security_scans, key=lambda s: s.scanned_at)
            scan_ok = (
                latest_scan.status == CheckStatus.PASSED
                and latest_scan.critical_findings == 0
                and latest_scan.high_findings == 0
            )
            scan_detail = (
                f"{latest_scan.scanner}: {latest_scan.critical_findings} critical, "
                f"{latest_scan.high_findings} high"
            )
        else:
            scan_ok = False
            scan_detail = "No security scans recorded"
        gates.append(
            ReadinessGate(
                gate_name="security_scan_passed", passed=scan_ok, detail=scan_detail
            )
        )
        if not scan_ok:
            blocking_reasons.append(scan_detail)

        level = ReadinessLevel.READY if not blocking_reasons else ReadinessLevel.BLOCKED
        return DeploymentReadiness(
            level=level, gates=gates, blocking_reasons=blocking_reasons
        )
