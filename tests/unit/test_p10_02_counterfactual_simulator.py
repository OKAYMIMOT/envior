"""Unit and API tests for P10-02 Counterfactual Architecture and Failure Simulator."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

_CONTROL_PLANE_DIR = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
if _CONTROL_PLANE_DIR not in sys.path:
    sys.path.insert(0, _CONTROL_PLANE_DIR)

from app.counterfactual_simulator_routes import reset_counterfactual_registry  # noqa: E402

from app.main import app  # noqa: E402
from packages.common_models.architecture_options import (  # noqa: E402
    ComponentDataFlowDiagram,
    ComponentNode,
    DataFlowEdge,
)
from packages.common_models.counterfactual_simulator import (  # noqa: E402
    ALL_COUNTERFACTUAL_SCENARIOS,
    ArchitectureComparisonRequest,
    ComponentCapacityProfile,
    CounterfactualArchitectureInput,
    CounterfactualScenarioSpec,
    CounterfactualScenarioType,
    CounterfactualSimulationRequest,
    EvidenceSourceMode,
)
from packages.common_models.fault_injection import (  # noqa: E402
    ExecutionEnvironmentTier,
    FaultScenarioType,
    IsolationContext,
)
from workers.simulation.counterfactual_simulator import (  # noqa: E402
    COUNTERFACTUAL_L3_CAPABILITIES,
    CounterfactualSimulator,
)
from workers.testing.fault_injection import IsolationGuardError  # noqa: E402

REQUIRED_L3_CAPABILITIES = {
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
}


def _sample_diagram() -> ComponentDataFlowDiagram:
    return ComponentDataFlowDiagram(
        nodes=[
            ComponentNode(id="web-ui", name="Web UI", node_type="frontend"),
            ComponentNode(id="api-gw", name="API Gateway", node_type="api"),
            ComponentNode(id="llm-provider", name="Model Provider", node_type="model_provider"),
            ComponentNode(id="primary-db", name="Primary Postgres", node_type="database"),
            ComponentNode(id="analytics-worker", name="Analytics Worker", node_type="worker"),
        ],
        edges=[
            DataFlowEdge(source="web-ui", target="api-gw", relation="calls"),
            DataFlowEdge(source="api-gw", target="llm-provider", relation="invokes"),
            DataFlowEdge(source="api-gw", target="primary-db", relation="queries"),
            DataFlowEdge(source="analytics-worker", target="primary-db", relation="reads"),
        ],
    )


def _fragile_architecture() -> CounterfactualArchitectureInput:
    return CounterfactualArchitectureInput(
        project_slug="envior-demo",
        architecture_id="arch-fragile",
        architecture_name="Single-Region Fragile",
        diagram=_sample_diagram(),
        component_profiles={
            "web-ui": ComponentCapacityProfile(
                rps_capacity=800, monthly_cost_usd=60, critical=True
            ),
            "api-gw": ComponentCapacityProfile(
                rps_capacity=300, monthly_cost_usd=200, critical=True, has_fallback=False
            ),
            "llm-provider": ComponentCapacityProfile(
                rps_capacity=250, monthly_cost_usd=300, critical=True, has_fallback=False
            ),
            "primary-db": ComponentCapacityProfile(
                rps_capacity=400,
                monthly_cost_usd=350,
                critical=True,
                has_fallback=False,
                stateful=True,
                data_volume_gb=120.0,
                migration_throughput_mbps=100.0,
            ),
            "analytics-worker": ComponentCapacityProfile(
                rps_capacity=600, monthly_cost_usd=150, critical=False
            ),
        },
        baseline_rps=100.0,
        monthly_budget_usd=1000.0,
    )


def _resilient_architecture() -> CounterfactualArchitectureInput:
    return CounterfactualArchitectureInput(
        project_slug="envior-demo",
        architecture_id="arch-resilient",
        architecture_name="Multi-AZ Resilient",
        diagram=_sample_diagram(),
        component_profiles={
            "web-ui": ComponentCapacityProfile(
                rps_capacity=1500, monthly_cost_usd=60, critical=True, redundancy_factor=2
            ),
            "api-gw": ComponentCapacityProfile(
                rps_capacity=1200,
                monthly_cost_usd=120,
                critical=True,
                has_fallback=True,
                redundancy_factor=2,
            ),
            "llm-provider": ComponentCapacityProfile(
                rps_capacity=1200,
                monthly_cost_usd=150,
                critical=True,
                has_fallback=True,
                redundancy_factor=2,
            ),
            "primary-db": ComponentCapacityProfile(
                rps_capacity=1500,
                monthly_cost_usd=180,
                critical=True,
                has_fallback=True,
                stateful=True,
                data_volume_gb=20.0,
                migration_throughput_mbps=400.0,
                redundancy_factor=2,
            ),
            "analytics-worker": ComponentCapacityProfile(
                rps_capacity=1200, monthly_cost_usd=80, critical=False
            ),
        },
        baseline_rps=100.0,
        monthly_budget_usd=1500.0,
    )


@pytest.fixture(autouse=True)
def _reset_registry() -> None:
    reset_counterfactual_registry()


def test_reuses_all_eight_l3_verified_capabilities() -> None:
    assert REQUIRED_L3_CAPABILITIES.issubset(set(COUNTERFACTUAL_L3_CAPABILITIES.keys()))
    for cap in REQUIRED_L3_CAPABILITIES:
        assert COUNTERFACTUAL_L3_CAPABILITIES[cap]["maturity"] == "L3"


def test_default_suite_runs_all_five_counterfactual_scenarios_and_distinguishes_evidence_modes() -> (
    None
):
    simulator = CounterfactualSimulator()
    report = simulator.run_simulation(
        CounterfactualSimulationRequest(architecture=_fragile_architecture())
    )

    scenario_types = {sc.scenario_type for sc in report.scenarios}
    assert scenario_types == set(ALL_COUNTERFACTUAL_SCENARIOS)
    assert report.actual_simulation_count >= 5
    assert report.model_reasoning_count >= 5
    assert report.controlled_fault_test_count == 0
    assert report.validation_accuracy_pct is None
    assert REQUIRED_L3_CAPABILITIES.issubset(set(report.reused_capabilities))

    for sc in report.scenarios:
        modes = {c.evidence_mode for c in sc.claims}
        assert EvidenceSourceMode.ACTUAL_SIMULATION in modes
        assert EvidenceSourceMode.MODEL_REASONING in modes
        assert len(sc.tested_aspects) >= 1
        assert len(sc.reasoned_aspects) >= 1


def test_provider_outage_computes_transitive_blast_radius_and_fault_mapping() -> None:
    simulator = CounterfactualSimulator()
    report = simulator.run_simulation(
        CounterfactualSimulationRequest(
            architecture=_fragile_architecture(),
            scenarios=[
                CounterfactualScenarioSpec(
                    scenario_type=CounterfactualScenarioType.PROVIDER_OUTAGE,
                    target_component_id="primary-db",
                ),
                CounterfactualScenarioSpec(
                    scenario_type=CounterfactualScenarioType.PROVIDER_OUTAGE,
                    target_component_id="llm-provider",
                ),
            ],
        )
    )

    db_sc, llm_sc = report.scenarios
    # primary-db -> api-gw -> web-ui, and primary-db -> analytics-worker
    assert set(db_sc.prediction.affected_components) == {
        "primary-db",
        "api-gw",
        "web-ui",
        "analytics-worker",
    }
    assert db_sc.mapped_fault_scenario == FaultScenarioType.DATABASE_UNAVAILABLE
    assert db_sc.prediction.sla_breached is True
    assert db_sc.prediction.predicted_data_loss_risk is True

    # llm-provider -> api-gw -> web-ui
    assert set(llm_sc.prediction.affected_components) == {"llm-provider", "api-gw", "web-ui"}
    assert llm_sc.mapped_fault_scenario == FaultScenarioType.MODEL_PROVIDER_OUTAGE


def test_traffic_growth_and_budget_cut_and_data_migration_predictions() -> None:
    simulator = CounterfactualSimulator()
    report = simulator.run_simulation(
        CounterfactualSimulationRequest(
            architecture=_fragile_architecture(),
            scenarios=[
                CounterfactualScenarioSpec(
                    scenario_type=CounterfactualScenarioType.TRAFFIC_GROWTH,
                    traffic_multiplier=10.0,
                ),
                CounterfactualScenarioSpec(
                    scenario_type=CounterfactualScenarioType.BUDGET_CUT,
                    budget_multiplier=0.5,
                ),
                CounterfactualScenarioSpec(
                    scenario_type=CounterfactualScenarioType.DATA_MIGRATION,
                    migration_window_minutes=60.0,
                ),
            ],
        )
    )

    traffic_sc, budget_sc, migration_sc = report.scenarios
    # 10x of 100 RPS = 1000 RPS exceeds all fragile components (<1000)
    assert "api-gw" in traffic_sc.prediction.bottleneck_components
    assert "primary-db" in traffic_sc.prediction.bottleneck_components
    assert traffic_sc.prediction.sla_breached is True

    # 50% of $1000 = $500, critical floor is $910 -> still over budget -> critical
    assert budget_sc.prediction.degradation_severity == "critical"
    assert budget_sc.primary_evidence_mode == EvidenceSourceMode.MODEL_REASONING

    # 120 GB at 100 Mbps (12.5 MB/s) = ~163.8 min > 60 min window without dual-write
    assert migration_sc.prediction.sla_breached is True
    assert migration_sc.prediction.predicted_data_loss_risk is True
    assert migration_sc.mapped_fault_scenario == FaultScenarioType.INTERRUPTED_WORKFLOW


def test_validate_predictions_against_controlled_fault_tests() -> None:
    simulator = CounterfactualSimulator()
    report = simulator.run_simulation(
        CounterfactualSimulationRequest(
            architecture=_fragile_architecture(),
            validate_with_fault_tests=True,
            isolation=IsolationContext(
                environment_tier=ExecutionEnvironmentTier.ISOLATED_TEST,
                isolated=True,
            ),
        )
    )

    # 4 of 5 scenarios map to P4-05 fault tests (provider_outage, dependency_failure,
    # traffic_growth, data_migration)
    assert len(report.fault_validations) == 4
    assert report.controlled_fault_test_count == 4
    assert report.validation_accuracy_pct == 100.0
    for val in report.fault_validations:
        assert val.evidence_mode == EvidenceSourceMode.CONTROLLED_FAULT_TEST
        assert val.observed_recoverable is True
        assert val.observed_silent_data_loss is False
        assert val.fault_report_id.startswith("fi-")


def test_isolation_guard_blocks_fault_validation_in_production() -> None:
    simulator = CounterfactualSimulator()
    with pytest.raises(IsolationGuardError):
        simulator.run_simulation(
            CounterfactualSimulationRequest(
                architecture=_fragile_architecture(),
                validate_with_fault_tests=True,
                isolation=IsolationContext(
                    environment_tier=ExecutionEnvironmentTier.PRODUCTION,
                    isolated=True,
                ),
            )
        )


def test_compare_architectures_ranks_resilient_above_fragile() -> None:
    simulator = CounterfactualSimulator()
    comparison = simulator.compare_architectures(
        ArchitectureComparisonRequest(
            architectures=[_fragile_architecture(), _resilient_architecture()]
        )
    )

    assert comparison.winner_architecture_id == "arch-resilient"
    assert len(comparison.rankings) == 2
    assert comparison.rankings[0].architecture_id == "arch-resilient"
    assert (
        comparison.rankings[0].overall_resilience_score
        > comparison.rankings[1].overall_resilience_score
    )


def test_control_plane_api_routes_end_to_end() -> None:
    client = TestClient(app)

    caps_resp = client.get("/api/v1/simulation/counterfactual/capabilities/l3")
    assert caps_resp.status_code == 200
    assert REQUIRED_L3_CAPABILITIES.issubset(set(caps_resp.json().keys()))

    sc_resp = client.get("/api/v1/simulation/counterfactual/scenarios")
    assert sc_resp.status_code == 200
    assert set(sc_resp.json()) == {s.value for s in ALL_COUNTERFACTUAL_SCENARIOS}

    run_resp = client.post(
        "/api/v1/simulation/counterfactual/run",
        json=CounterfactualSimulationRequest(
            architecture=_fragile_architecture(),
            validate_with_fault_tests=False,
        ).model_dump(mode="json"),
    )
    assert run_resp.status_code == 201
    report_data = run_resp.json()
    report_id = report_data["report_id"]
    assert report_data["actual_simulation_count"] >= 5
    assert report_data["model_reasoning_count"] >= 5
    assert report_data["controlled_fault_test_count"] == 0

    # Validate report against controlled P4-05 fault tests
    val_resp = client.post(
        f"/api/v1/simulation/counterfactual/reports/{report_id}/validate",
        json={},
    )
    assert val_resp.status_code == 200
    validated = val_resp.json()
    assert validated["controlled_fault_test_count"] == 4
    assert validated["validation_accuracy_pct"] == 100.0

    # Production isolation must be rejected with HTTP 403
    forbidden_resp = client.post(
        f"/api/v1/simulation/counterfactual/reports/{report_id}/validate",
        json={
            "isolation": {
                "environment_tier": "production",
                "isolated": True,
            }
        },
    )
    assert forbidden_resp.status_code == 403
    assert forbidden_resp.json()["detail"]["error"] == "isolation_guard_violation"

    # List & Get reports
    list_resp = client.get("/api/v1/simulation/counterfactual/reports")
    assert list_resp.status_code == 200
    assert any(item["report_id"] == report_id for item in list_resp.json())

    get_resp = client.get(f"/api/v1/simulation/counterfactual/reports/{report_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["report_id"] == report_id

    missing_resp = client.get("/api/v1/simulation/counterfactual/reports/does-not-exist")
    assert missing_resp.status_code == 404

    # Compare endpoint
    cmp_resp = client.post(
        "/api/v1/simulation/counterfactual/compare",
        json=ArchitectureComparisonRequest(
            architectures=[_fragile_architecture(), _resilient_architecture()]
        ).model_dump(mode="json"),
    )
    assert cmp_resp.status_code == 201
    assert cmp_resp.json()["winner_architecture_id"] == "arch-resilient"
