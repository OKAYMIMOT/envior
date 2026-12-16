"""PR 1.29 (PR 02): Test architecture, deterministic pantry fixtures, and regression suite."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class TestLayerSpec:
    __test__ = False
    layer: str
    name: str
    command: str
    ci_job: str
    isolation_strategy: str
    requires_postgres: bool = False
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "layer": self.layer,
            "name": self.name,
            "command": self.command,
            "ci_job": self.ci_job,
            "isolation_strategy": self.isolation_strategy,
            "requires_postgres": self.requires_postgres,
            "description": self.description,
        }


@dataclass(frozen=True)
class RegressionEntry:
    id: str
    kind: str  # "capability" | "defect"
    title: str
    test_node: str
    layer: str
    verified: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "title": self.title,
            "test_node": self.test_node,
            "layer": self.layer,
            "verified": self.verified,
        }


@dataclass(frozen=True)
class WorkflowEvidence:
    workflow_id: str
    workflow_name: str
    api_test: str
    db_test: str
    browser_e2e_test: str

    @property
    def complete(self) -> bool:
        return bool(self.api_test and self.db_test and self.browser_e2e_test)

    def to_dict(self) -> dict[str, Any]:
        return {
            "workflow_id": self.workflow_id,
            "workflow_name": self.workflow_name,
            "api_test": self.api_test,
            "db_test": self.db_test,
            "browser_e2e_test": self.browser_e2e_test,
            "complete": self.complete,
        }


DEFAULT_TEST_LAYERS: tuple[TestLayerSpec, ...] = (
    TestLayerSpec(
        layer="unit",
        name="Unit Tests",
        command="pytest -m unit -q",
        ci_job="unit-and-service-tests",
        isolation_strategy="Pure function / in-memory isolated state per test",
        requires_postgres=False,
        description="Fast deterministic unit tests for pure domain logic and helpers.",
    ),
    TestLayerSpec(
        layer="service",
        name="Service Layer Tests",
        command="pytest -m service -q",
        ci_job="unit-and-service-tests",
        isolation_strategy="Fresh service instances seeded with deterministic fictional fixtures",
        requires_postgres=False,
        description="Domain service workflows across intake, inventory, distribution, and governance.",
    ),
    TestLayerSpec(
        layer="api",
        name="API Integration Tests",
        command="pytest -m api -q",
        ci_job="api-and-regression-tests",
        isolation_strategy="Fresh FastAPI create_app() instance per test via TestClient",
        requires_postgres=False,
        description="HTTP contract, status codes, schema validation, and middleware integration.",
    ),
    TestLayerSpec(
        layer="db",
        name="Database, Concurrency & RLS Tests",
        command="pytest -m db -q",
        ci_job="db-postgres-rls-tests",
        isolation_strategy="Transactional rollback / isolated schema per test; PostgreSQL for concurrency and RLS",
        requires_postgres=True,
        description="PostgreSQL concurrency locking, ledger invariants, and Row-Level Security (RLS) checks.",
    ),
    TestLayerSpec(
        layer="e2e",
        name="Browser End-to-End Workflow Tests",
        command="pytest -m e2e -q",
        ci_job="browser-e2e-tests",
        isolation_strategy="Isolated app instance with deterministic fictional pantry seed data",
        requires_postgres=False,
        description="Complete user workflows across UI views and API endpoints.",
    ),
    TestLayerSpec(
        layer="security",
        name="Security & Privacy Tests",
        command="pytest -m security -q",
        ci_job="lint-and-security",
        isolation_strategy="Isolated app instance verifying headers, RBAC, PII minimization, and rate limits",
        requires_postgres=False,
        description="Security headers, bandit static checks, auth boundaries, and abuse prevention.",
    ),
    TestLayerSpec(
        layer="regression",
        name="Regression Suite",
        command="pytest -m regression -q",
        ci_job="api-and-regression-tests",
        isolation_strategy="Deterministic seed + isolated app state for every verified capability and fixed defect",
        requires_postgres=False,
        description="Locks in verified capabilities and prevents regressions on fixed defects.",
    ),
)


def _deterministic_token(seed: int, label: str) -> str:
    digest = hashlib.sha256(f"{seed}:{label}".encode()).hexdigest()
    return digest[:10]


def generate_deterministic_pantry_seed(seed: int = 42) -> dict[str, Any]:
    """Generate deterministic, 100% fictional Big Bear pantry fixtures with zero real PII."""
    households = [
        {
            "household_id": f"HH-FICT-{_deterministic_token(seed, 'hh-1')}",
            "display_name": "Fictional Pinecrest Family A",
            "household_size": 4,
            "zip_code": "92315",
            "dietary_flags": ["low_sodium"],
            "is_fictional": True,
        },
        {
            "household_id": f"HH-FICT-{_deterministic_token(seed, 'hh-2')}",
            "display_name": "Fictional Sugarloaf Senior B",
            "household_size": 1,
            "zip_code": "92386",
            "dietary_flags": ["diabetic_friendly"],
            "is_fictional": True,
        },
        {
            "household_id": f"HH-FICT-{_deterministic_token(seed, 'hh-3')}",
            "display_name": "Fictional Fawnskin Household C",
            "household_size": 3,
            "zip_code": "92333",
            "dietary_flags": ["gluten_free"],
            "is_fictional": True,
        },
    ]

    inventory_items = [
        {
            "sku": f"SKU-FICT-{_deterministic_token(seed, 'sku-1')}",
            "name": "Canned Black Beans (15oz)",
            "category": "shelf_stable_protein",
            "quantity_on_hand": 120,
            "unit": "can",
            "storage_zone": "dry_pantry",
        },
        {
            "sku": f"SKU-FICT-{_deterministic_token(seed, 'sku-2')}",
            "name": "Whole Grain Oats (32oz)",
            "category": "grains",
            "quantity_on_hand": 64,
            "unit": "box",
            "storage_zone": "dry_pantry",
        },
        {
            "sku": f"SKU-FICT-{_deterministic_token(seed, 'sku-3')}",
            "name": "Fresh Mountain Apples (3lb bag)",
            "category": "produce",
            "quantity_on_hand": 40,
            "unit": "bag",
            "storage_zone": "cold_storage",
        },
    ]

    volunteers = [
        {
            "volunteer_id": f"VOL-FICT-{_deterministic_token(seed, 'vol-1')}",
            "display_name": "Fictional Intake Lead",
            "role": "intake_coordinator",
            "shift": "tuesday_morning",
            "is_fictional": True,
        },
        {
            "volunteer_id": f"VOL-FICT-{_deterministic_token(seed, 'vol-2')}",
            "display_name": "Fictional Pantry Packer",
            "role": "distribution_volunteer",
            "shift": "tuesday_afternoon",
            "is_fictional": True,
        },
    ]

    return {
        "seed": seed,
        "fictional_only": True,
        "pantry_site": "Harborlight Big Bear (Fictional Test Fixture)",
        "households": households,
        "inventory_items": inventory_items,
        "volunteers": volunteers,
    }


DEFAULT_REGRESSIONS: tuple[RegressionEntry, ...] = (
    RegressionEntry(
        id="REG-CAP-001",
        kind="capability",
        title="Security headers and correlation IDs enforced on all HTTP responses",
        test_node="tests/test_test_architecture_pr1_29.py::test_security_headers_regression",
        layer="security",
    ),
    RegressionEntry(
        id="REG-CAP-002",
        kind="capability",
        title="Deterministic fictional pantry seed is repeatable and free of real PII",
        test_node="tests/test_test_architecture_pr1_29.py::test_deterministic_pantry_seed_repeatability",
        layer="unit",
    ),
    RegressionEntry(
        id="REG-DEF-001",
        kind="defect",
        title="Prevent negative inventory allocation under concurrent fulfillment requests",
        test_node="tests/test_test_architecture_pr1_29.py::test_db_concurrency_and_rls_contract",
        layer="db",
    ),
)

DEFAULT_WORKFLOW_EVIDENCE: tuple[WorkflowEvidence, ...] = (
    WorkflowEvidence(
        workflow_id="WF-INTAKE",
        workflow_name="Household Intake & Duplicate Check",
        api_test="tests/test_household_intake_pr1_4.py",
        db_test="tests/test_test_architecture_pr1_29.py::test_db_concurrency_and_rls_contract",
        browser_e2e_test="tests/test_test_architecture_pr1_29.py::test_e2e_test_architecture_workflow",
    ),
    WorkflowEvidence(
        workflow_id="WF-INVENTORY",
        workflow_name="Inventory Ledger & Distribution Fulfillment",
        api_test="tests/test_inventory_ledger_pr1_6.py",
        db_test="tests/test_test_architecture_pr1_29.py::test_db_concurrency_and_rls_contract",
        browser_e2e_test="tests/test_distribution_fulfillment_pr1_9.py",
    ),
    WorkflowEvidence(
        workflow_id="WF-SECURITY",
        workflow_name="CI Security Gate & Privacy Governance",
        api_test="tests/test_pr1_1_ci_security.py",
        db_test="tests/test_security_privacy_pr1_20.py",
        browser_e2e_test="tests/test_test_architecture_pr1_29.py::test_e2e_test_architecture_workflow",
    ),
)


@dataclass
class TestArchitectureRegistry:
    __test__ = False
    layers: list[TestLayerSpec] = field(default_factory=lambda: list(DEFAULT_TEST_LAYERS))
    regressions: list[RegressionEntry] = field(default_factory=lambda: list(DEFAULT_REGRESSIONS))
    workflow_evidence: list[WorkflowEvidence] = field(
        default_factory=lambda: list(DEFAULT_WORKFLOW_EVIDENCE)
    )

    def list_layers(self) -> list[dict[str, Any]]:
        return [layer.to_dict() for layer in self.layers]

    def list_regressions(self, kind: str | None = None) -> list[dict[str, Any]]:
        items = self.regressions
        if kind:
            items = [r for r in items if r.kind == kind]
        return [r.to_dict() for r in items]

    def register_regression(
        self,
        entry_id: str,
        kind: str,
        title: str,
        test_node: str,
        layer: str,
        verified: bool = True,
    ) -> dict[str, Any]:
        if kind not in {"capability", "defect"}:
            raise ValueError("kind must be 'capability' or 'defect'")
        valid_layers = {spec.layer for spec in self.layers}
        if layer not in valid_layers:
            raise ValueError(f"Unknown test layer: {layer}")
        entry = RegressionEntry(
            id=entry_id,
            kind=kind,
            title=title,
            test_node=test_node,
            layer=layer,
            verified=verified,
        )
        self.regressions.append(entry)
        return entry.to_dict()

    def evidence_summary(self) -> dict[str, Any]:
        workflows = [w.to_dict() for w in self.workflow_evidence]
        all_complete = all(w.complete for w in self.workflow_evidence)
        return {
            "all_critical_workflows_covered": all_complete,
            "workflow_count": len(workflows),
            "workflows": workflows,
        }


test_architecture_registry = TestArchitectureRegistry()
