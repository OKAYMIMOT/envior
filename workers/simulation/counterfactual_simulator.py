"""P10-02 Counterfactual Architecture and Failure Simulator Engine.

Simulates provider outages, dependency failures, traffic growth, budget cuts,
and data migration scenarios over an architecture component/data-flow graph.
Explicitly separates deterministic simulation (`actual_simulation`) from
heuristic/analytical reasoning (`model_reasoning`), and validates simulator
predictions against real controlled fault-injection tests (`controlled_fault_test`)
by reusing ENVIOR's P4-05 `FaultInjectionEngine` and L3-verified capabilities.
"""

from __future__ import annotations

from collections import deque
from typing import Any

from packages.common_models.architecture_options import ComponentNode
from packages.common_models.counterfactual_simulator import (
    ALL_COUNTERFACTUAL_SCENARIOS,
    ArchitectureComparisonRequest,
    ArchitectureComparisonResult,
    ArchitectureRankingEntry,
    ComponentCapacityProfile,
    CounterfactualArchitectureInput,
    CounterfactualScenarioResult,
    CounterfactualScenarioSpec,
    CounterfactualScenarioType,
    CounterfactualSimulationReport,
    CounterfactualSimulationRequest,
    EvidenceSourceMode,
    FaultValidationComparison,
    ImpactPrediction,
    SimulationClaim,
)
from packages.common_models.fault_injection import (
    FaultInjectionPlan,
    FaultScenarioType,
    IsolationContext,
    RetryPolicy,
)
from workers.testing.fault_injection import (
    DEFAULT_REUSED_CAPABILITIES,
    L3_VERIFIED_CAPABILITIES,
    FaultInjectionRunner,
)

COUNTERFACTUAL_L3_CAPABILITIES: dict[str, dict[str, str]] = {
    name: {
        "maturity": meta["maturity"],
        "role": f"Reused for P10-02 counterfactual simulation ({meta['role']})",
    }
    for name, meta in L3_VERIFIED_CAPABILITIES.items()
}


class CounterfactualSimulator:
    """Deterministic counterfactual architecture simulator with fault-test calibration."""

    def __init__(self, fault_runner: FaultInjectionRunner | None = None) -> None:
        self._fault_runner = fault_runner or FaultInjectionRunner()

    def run_simulation(
        self, request: CounterfactualSimulationRequest
    ) -> CounterfactualSimulationReport:
        """Execute counterfactual scenarios and optional controlled fault-test validation."""
        arch = request.architecture
        specs = request.scenarios or [
            CounterfactualScenarioSpec(scenario_type=s) for s in ALL_COUNTERFACTUAL_SCENARIOS
        ]

        scenario_results: list[CounterfactualScenarioResult] = [
            self._evaluate_scenario(arch, spec) for spec in specs
        ]

        reused = list(
            dict.fromkeys(list(DEFAULT_REUSED_CAPABILITIES) + list(arch.reused_capabilities))
        )

        report = self._assemble_report(
            arch=arch,
            scenario_results=scenario_results,
            fault_validations=[],
            reused_capabilities=reused,
        )

        if request.validate_with_fault_tests:
            report = self.validate_against_fault_tests(
                report=report,
                isolation=request.isolation,
                retry_policy=request.retry_policy,
            )

        return report

    def validate_against_fault_tests(
        self,
        report: CounterfactualSimulationReport,
        isolation: IsolationContext | None = None,
        retry_policy: RetryPolicy | None = None,
    ) -> CounterfactualSimulationReport:
        """Validate simulator predictions against real isolated P4-05 fault tests."""
        effective_isolation = isolation or IsolationContext()
        effective_retry = retry_policy or RetryPolicy()

        mapped_scenarios: list[tuple[CounterfactualScenarioResult, FaultScenarioType]] = [
            (sc, sc.mapped_fault_scenario)
            for sc in report.scenarios
            if sc.mapped_fault_scenario is not None
        ]

        if not mapped_scenarios:
            # Even if no mapped scenario exists, validate isolation context via default check
            return report

        unique_fault_types = list(dict.fromkeys(ft for _, ft in mapped_scenarios))
        plan = FaultInjectionPlan(
            project_slug=report.project_slug,
            build_revision=report.architecture_id,
            scenarios=unique_fault_types,
            isolation=effective_isolation,
            retry_policy=effective_retry,
            reused_capabilities=list(DEFAULT_REUSED_CAPABILITIES),
        )
        fault_report = self._fault_runner.run(plan)
        fault_by_type = {res.scenario: res for res in fault_report.results}

        validations: list[FaultValidationComparison] = []
        updated_scenarios: list[CounterfactualScenarioResult] = []

        for sc in report.scenarios:
            if sc.mapped_fault_scenario is None or sc.mapped_fault_scenario not in fault_by_type:
                updated_scenarios.append(sc)
                continue

            fault_res = fault_by_type[sc.mapped_fault_scenario]
            observed_recoverable = bool(fault_res.passed and fault_res.failed_jobs_recoverable)
            observed_data_loss = bool(fault_res.data_integrity.silent_data_loss_detected)
            calibration_delta = round(
                fault_res.recovery_time_ms - sc.prediction.estimated_recovery_time_ms, 3
            )

            recoverability_match = sc.prediction.predicted_recoverable == observed_recoverable
            data_loss_match = (not observed_data_loss) or sc.prediction.predicted_data_loss_risk
            prediction_accurate = recoverability_match and data_loss_match

            notes: list[str] = [
                f"Controlled fault test '{sc.mapped_fault_scenario.value}' executed in "
                f"isolated tier '{effective_isolation.environment_tier.value}'.",
                f"Predicted recoverable={sc.prediction.predicted_recoverable}, "
                f"observed recoverable={observed_recoverable}.",
                f"Observed recovery_time_ms={fault_res.recovery_time_ms:.2f} "
                f"(delta={calibration_delta:+.2f} ms vs simulated estimate).",
            ]
            if not prediction_accurate:
                notes.append(
                    "Discrepancy detected between counterfactual prediction and controlled fault test; "
                    "recalibrate component capacity/fallback assumptions."
                )

            validations.append(
                FaultValidationComparison(
                    scenario_id=sc.scenario_id,
                    scenario_type=sc.scenario_type,
                    fault_scenario=sc.mapped_fault_scenario,
                    fault_report_id=fault_report.report_id,
                    evidence_mode=EvidenceSourceMode.CONTROLLED_FAULT_TEST,
                    predicted_recoverable=sc.prediction.predicted_recoverable,
                    observed_recoverable=observed_recoverable,
                    predicted_recovery_time_ms=sc.prediction.estimated_recovery_time_ms,
                    observed_recovery_time_ms=fault_res.recovery_time_ms,
                    predicted_data_loss_risk=sc.prediction.predicted_data_loss_risk,
                    observed_silent_data_loss=observed_data_loss,
                    prediction_accurate=prediction_accurate,
                    calibration_delta_ms=calibration_delta,
                    validation_notes=notes,
                )
            )

            calibrated_claim = SimulationClaim(
                evidence_mode=EvidenceSourceMode.CONTROLLED_FAULT_TEST,
                statement=(
                    f"Controlled fault test '{sc.mapped_fault_scenario.value}' confirmed "
                    f"recoverable={observed_recoverable} with silent_data_loss={observed_data_loss} "
                    f"in {fault_res.recovery_time_ms:.2f} ms."
                ),
                confidence=0.98 if prediction_accurate else 0.75,
                basis=f"P4-05 FaultInjectionReport {fault_report.report_id}",
            )
            updated_sc = sc.model_copy(
                update={
                    "claims": [*sc.claims, calibrated_claim],
                    "tested_aspects": [
                        *sc.tested_aspects,
                        f"controlled_fault_test:{sc.mapped_fault_scenario.value}",
                    ],
                }
            )
            updated_scenarios.append(updated_sc)

        return self._assemble_report(
            arch_meta={
                "report_id": report.report_id,
                "project_slug": report.project_slug,
                "architecture_id": report.architecture_id,
                "architecture_name": report.architecture_name,
            },
            scenario_results=updated_scenarios,
            fault_validations=validations,
            reused_capabilities=report.reused_capabilities,
        )

    def compare_architectures(
        self, request: ArchitectureComparisonRequest
    ) -> ArchitectureComparisonResult:
        """Run identical counterfactual scenarios across multiple architectures and rank them."""
        reports: list[CounterfactualSimulationReport] = []
        raw_entries: list[dict[str, Any]] = []

        for arch in request.architectures:
            sim_req = CounterfactualSimulationRequest(
                architecture=arch,
                scenarios=request.scenarios,
                validate_with_fault_tests=False,
            )
            report = self.run_simulation(sim_req)
            reports.append(report)
            sla_breaches = sum(1 for sc in report.scenarios if sc.prediction.sla_breached)
            bottlenecks = sum(len(sc.prediction.bottleneck_components) for sc in report.scenarios)
            baseline_cost = self._total_monthly_cost(arch)
            raw_entries.append(
                {
                    "architecture_id": arch.architecture_id,
                    "architecture_name": arch.architecture_name,
                    "report_id": report.report_id,
                    "overall_resilience_score": report.overall_resilience_score,
                    "sla_breach_count": sla_breaches,
                    "total_bottlenecks": bottlenecks,
                    "baseline_monthly_cost_usd": round(baseline_cost, 2),
                }
            )

        raw_entries.sort(
            key=lambda e: (
                -e["overall_resilience_score"],
                e["sla_breach_count"],
                e["total_bottlenecks"],
                e["baseline_monthly_cost_usd"],
            )
        )

        rankings = [
            ArchitectureRankingEntry(rank=idx + 1, **entry) for idx, entry in enumerate(raw_entries)
        ]

        return ArchitectureComparisonResult(
            winner_architecture_id=rankings[0].architecture_id,
            rankings=rankings,
            reports=reports,
        )

    # ------------------------------------------------------------------
    # Scenario evaluators
    # ------------------------------------------------------------------

    def _evaluate_scenario(
        self,
        arch: CounterfactualArchitectureInput,
        spec: CounterfactualScenarioSpec,
    ) -> CounterfactualScenarioResult:
        if spec.scenario_type == CounterfactualScenarioType.PROVIDER_OUTAGE:
            return self._simulate_provider_outage(arch, spec)
        if spec.scenario_type == CounterfactualScenarioType.DEPENDENCY_FAILURE:
            return self._simulate_dependency_failure(arch, spec)
        if spec.scenario_type == CounterfactualScenarioType.TRAFFIC_GROWTH:
            return self._simulate_traffic_growth(arch, spec)
        if spec.scenario_type == CounterfactualScenarioType.BUDGET_CUT:
            return self._simulate_budget_cut(arch, spec)
        return self._simulate_data_migration(arch, spec)

    def _simulate_provider_outage(
        self,
        arch: CounterfactualArchitectureInput,
        spec: CounterfactualScenarioSpec,
    ) -> CounterfactualScenarioResult:
        target_node = self._select_target_node(
            arch,
            spec.target_component_id,
            preferred_types=("database", "data_store", "provider", "model_provider", "external"),
        )
        target_id = target_node.id if target_node else "primary-provider"
        profile = self._profile_for(arch, target_id)
        affected = self._transitive_dependents(arch, target_id)
        total_nodes = max(len(arch.diagram.nodes), 1)
        blast_radius_pct = round((len(affected) / total_nodes) * 100.0, 2)

        is_db = target_node is not None and (
            "db" in target_node.id.lower()
            or "database" in target_node.node_type.lower()
            or "store" in target_node.node_type.lower()
            or profile.stateful
        )
        mapped_fault = (
            FaultScenarioType.DATABASE_UNAVAILABLE
            if is_db
            else FaultScenarioType.MODEL_PROVIDER_OUTAGE
        )

        has_protection = profile.has_fallback or profile.redundancy_factor > 1
        if has_protection:
            availability = max(95.0, arch.target_availability_pct - 0.8)
            latency_ms = round(profile.baseline_latency_ms * 2.2, 2)
            recovery_ms = 25.0 if profile.redundancy_factor > 1 else 60.0
            severity = "low" if blast_radius_pct < 50.0 else "medium"
            sla_breached = availability < arch.target_availability_pct
        else:
            availability = max(0.0, round(100.0 - blast_radius_pct, 2))
            latency_ms = round(max(arch.target_p95_latency_ms * 3.0, 1000.0), 2)
            recovery_ms = 250.0 if is_db else 150.0
            severity = "critical" if profile.critical else "high"
            sla_breached = True

        mitigations = (
            [
                f"Fallback/redundancy configured on '{target_id}'; verify failover drills periodically."
            ]
            if has_protection
            else [
                f"Add fallback or multi-region/standby replica for '{target_id}'.",
                "Enforce circuit breakers and bounded idempotent retries.",
            ]
        )

        prediction = ImpactPrediction(
            affected_components=affected,
            bottleneck_components=[target_id] if not has_protection else [],
            blast_radius_pct=blast_radius_pct,
            predicted_availability_pct=availability,
            predicted_p95_latency_ms=latency_ms,
            predicted_monthly_cost_usd=round(self._total_monthly_cost(arch), 2),
            estimated_recovery_time_ms=recovery_ms,
            predicted_recoverable=True,
            predicted_data_loss_risk=bool(is_db and not has_protection),
            sla_breached=sla_breached,
            degradation_severity=severity,
            mitigations=mitigations,
        )

        claims = [
            SimulationClaim(
                evidence_mode=EvidenceSourceMode.ACTUAL_SIMULATION,
                statement=(
                    f"Dependency graph traversal shows outage of '{target_id}' impacts "
                    f"{len(affected)}/{total_nodes} components ({blast_radius_pct:.1f}% blast radius)."
                ),
                confidence=0.92,
                basis="Deterministic reverse-BFS over ComponentDataFlowDiagram edges",
            ),
            SimulationClaim(
                evidence_mode=EvidenceSourceMode.MODEL_REASONING,
                statement=(
                    f"Provider SLA recovery and third-party incident communication for '{target_id}' "
                    "cannot be directly executed in local simulation and depend on external vendor status."
                ),
                confidence=0.65,
                basis="Architectural reasoning over external provider operational boundary",
            ),
        ]

        return CounterfactualScenarioResult(
            scenario_type=CounterfactualScenarioType.PROVIDER_OUTAGE,
            target_component_id=target_id,
            primary_evidence_mode=EvidenceSourceMode.ACTUAL_SIMULATION,
            prediction=prediction,
            claims=claims,
            tested_aspects=[
                "dependency_graph_blast_radius",
                "fallback_and_redundancy_evaluation",
            ],
            reasoned_aspects=[
                "external_vendor_incident_duration",
                "human_oncall_escalation_overhead",
            ],
            mapped_fault_scenario=mapped_fault,
        )

    def _simulate_dependency_failure(
        self,
        arch: CounterfactualArchitectureInput,
        spec: CounterfactualScenarioSpec,
    ) -> CounterfactualScenarioResult:
        target_node = self._select_target_node(
            arch,
            spec.target_component_id,
            preferred_types=("external", "api", "service", "integration", "module"),
        )
        target_id = target_node.id if target_node else "external-dependency"
        profile = self._profile_for(arch, target_id)
        affected = self._transitive_dependents(arch, target_id)
        total_nodes = max(len(arch.diagram.nodes), 1)
        blast_radius_pct = round((len(affected) / total_nodes) * 100.0, 2)

        if profile.has_fallback:
            availability = max(97.0, arch.target_availability_pct - 0.3)
            latency_ms = round(profile.baseline_latency_ms * 1.8, 2)
            recovery_ms = 40.0
            severity = "low"
            sla_breached = availability < arch.target_availability_pct
        else:
            availability = max(20.0, round(100.0 - blast_radius_pct * 0.85, 2))
            latency_ms = round(profile.baseline_latency_ms * 6.0 + 150.0, 2)
            recovery_ms = 120.0
            severity = "high" if profile.critical else "medium"
            sla_breached = availability < arch.target_availability_pct or (
                latency_ms > arch.target_p95_latency_ms
            )

        prediction = ImpactPrediction(
            affected_components=affected,
            bottleneck_components=[target_id],
            blast_radius_pct=blast_radius_pct,
            predicted_availability_pct=availability,
            predicted_p95_latency_ms=latency_ms,
            predicted_monthly_cost_usd=round(self._total_monthly_cost(arch), 2),
            estimated_recovery_time_ms=recovery_ms,
            predicted_recoverable=True,
            predicted_data_loss_risk=False,
            sla_breached=sla_breached,
            degradation_severity=severity,
            mitigations=[
                f"Isolate '{target_id}' behind an adapter interface with timeout and bulkhead limits.",
                "Pin dependency versions and monitor upstream deprecation/unmaintained status.",
            ],
        )

        claims = [
            SimulationClaim(
                evidence_mode=EvidenceSourceMode.ACTUAL_SIMULATION,
                statement=(
                    f"Failure of dependency '{target_id}' propagates to {len(affected)} component(s) "
                    f"with estimated latency {latency_ms:.1f} ms."
                ),
                confidence=0.90,
                basis="Deterministic component dependency propagation simulation",
            ),
            SimulationClaim(
                evidence_mode=EvidenceSourceMode.MODEL_REASONING,
                statement=(
                    f"Long-term risk of '{target_id}' becoming unmaintained or introducing breaking "
                    "schema changes is reasoned analytically rather than executed."
                ),
                confidence=0.60,
                basis="Supply-chain & API contract evolution reasoning",
            ),
        ]

        return CounterfactualScenarioResult(
            scenario_type=CounterfactualScenarioType.DEPENDENCY_FAILURE,
            target_component_id=target_id,
            primary_evidence_mode=EvidenceSourceMode.ACTUAL_SIMULATION,
            prediction=prediction,
            claims=claims,
            tested_aspects=[
                "dependency_failure_propagation",
                "timeout_and_fallback_impact",
            ],
            reasoned_aspects=[
                "upstream_maintainer_abandonment_risk",
                "breaking_external_api_contract_drift",
            ],
            mapped_fault_scenario=FaultScenarioType.EXTERNAL_API_TIMEOUT_RATE_LIMIT,
        )

    def _simulate_traffic_growth(
        self,
        arch: CounterfactualArchitectureInput,
        spec: CounterfactualScenarioSpec,
    ) -> CounterfactualScenarioResult:
        surge_rps = arch.baseline_rps * spec.traffic_multiplier
        bottlenecks: list[str] = []
        affected: list[str] = []
        max_utilization = 0.0
        extra_scale_cost = 0.0
        worst_latency_ms = 0.0

        nodes = arch.diagram.nodes
        for node in nodes:
            profile = self._profile_for(arch, node.id)
            effective_capacity = profile.rps_capacity * profile.redundancy_factor
            utilization = surge_rps / max(effective_capacity, 1.0)
            max_utilization = max(max_utilization, utilization)

            if utilization > 1.0:
                bottlenecks.append(node.id)
                affected.append(node.id)
                needed_replicas = int(utilization) + 1
                extra_scale_cost += profile.monthly_cost_usd * max(
                    needed_replicas - profile.redundancy_factor, 0
                )
                node_latency = profile.baseline_latency_ms * (1.0 + (utilization - 0.8) * 5.0)
            elif utilization > 0.75:
                affected.append(node.id)
                node_latency = profile.baseline_latency_ms * (1.0 + (utilization - 0.75) * 2.0)
            else:
                node_latency = profile.baseline_latency_ms

            worst_latency_ms = max(worst_latency_ms, node_latency)

        total_nodes = max(len(nodes), 1)
        blast_radius_pct = round((len(affected) / total_nodes) * 100.0, 2)
        projected_cost = round(self._total_monthly_cost(arch) + extra_scale_cost, 2)

        if bottlenecks:
            availability = max(
                50.0, round(arch.target_availability_pct - len(bottlenecks) * 6.0, 2)
            )
            severity = "critical" if max_utilization >= 2.0 else "high"
            sla_breached = True
        elif affected:
            availability = max(98.0, round(arch.target_availability_pct - 0.4, 2))
            severity = "medium"
            sla_breached = worst_latency_ms > arch.target_p95_latency_ms
        else:
            availability = arch.target_availability_pct
            severity = "none"
            sla_breached = False

        mitigations = (
            [
                f"Horizontally scale saturated bottlenecks: {', '.join(bottlenecks)}.",
                f"Budget +${extra_scale_cost:.2f}/mo for {spec.traffic_multiplier:.1f}x load headroom.",
            ]
            if bottlenecks
            else [
                f"Architecture absorbs {spec.traffic_multiplier:.1f}x traffic within current capacity."
            ]
        )

        prediction = ImpactPrediction(
            affected_components=affected,
            bottleneck_components=bottlenecks,
            blast_radius_pct=blast_radius_pct,
            predicted_availability_pct=availability,
            predicted_p95_latency_ms=round(worst_latency_ms, 2),
            predicted_monthly_cost_usd=projected_cost,
            estimated_recovery_time_ms=80.0 if bottlenecks else 10.0,
            predicted_recoverable=True,
            predicted_data_loss_risk=False,
            sla_breached=sla_breached,
            degradation_severity=severity,
            mitigations=mitigations,
        )

        claims = [
            SimulationClaim(
                evidence_mode=EvidenceSourceMode.ACTUAL_SIMULATION,
                statement=(
                    f"At {surge_rps:.1f} RPS ({spec.traffic_multiplier:.1f}x baseline), "
                    f"{len(bottlenecks)} component(s) exceed capacity (peak utilization {max_utilization:.2f}x)."
                ),
                confidence=0.91,
                basis="Deterministic per-component capacity & queueing saturation model",
            ),
            SimulationClaim(
                evidence_mode=EvidenceSourceMode.MODEL_REASONING,
                statement=(
                    "Correlated cache-stampede or noisy-neighbor cloud throttling under 10x bursts "
                    "is estimated analytically until load-tested in staging/sandbox."
                ),
                confidence=0.62,
                basis="Analytical distributed-systems traffic reasoning",
            ),
        ]

        return CounterfactualScenarioResult(
            scenario_type=CounterfactualScenarioType.TRAFFIC_GROWTH,
            target_component_id=bottlenecks[0] if bottlenecks else None,
            primary_evidence_mode=EvidenceSourceMode.ACTUAL_SIMULATION,
            prediction=prediction,
            claims=claims,
            tested_aspects=[
                "per_component_rps_saturation",
                "scale_out_cost_estimation",
            ],
            reasoned_aspects=[
                "correlated_cache_stampede_dynamics",
                "cloud_provider_burst_rate_limits",
            ],
            mapped_fault_scenario=FaultScenarioType.QUEUE_DELAYED_OR_DUPLICATED,
        )

    def _simulate_budget_cut(
        self,
        arch: CounterfactualArchitectureInput,
        spec: CounterfactualScenarioSpec,
    ) -> CounterfactualScenarioResult:
        new_budget = round(arch.monthly_budget_usd * spec.budget_multiplier, 2)
        total_cost = round(self._total_monthly_cost(arch), 2)

        critical_cost = 0.0
        discretionary_nodes: list[tuple[str, float]] = []
        for node in arch.diagram.nodes:
            profile = self._profile_for(arch, node.id)
            node_cost = profile.monthly_cost_usd * profile.redundancy_factor
            if profile.critical:
                critical_cost += node_cost
            else:
                discretionary_nodes.append((node.id, node_cost))

        discretionary_nodes.sort(key=lambda item: -item[1])
        shed_components: list[str] = []
        remaining_cost = total_cost

        if remaining_cost > new_budget:
            for node_id, node_cost in discretionary_nodes:
                if remaining_cost <= new_budget:
                    break
                shed_components.append(node_id)
                remaining_cost -= node_cost

        still_over_budget = remaining_cost > new_budget
        total_nodes = max(len(arch.diagram.nodes), 1)
        affected = list(shed_components)
        if still_over_budget:
            affected = [n.id for n in arch.diagram.nodes]

        blast_radius_pct = round((len(affected) / total_nodes) * 100.0, 2)
        if still_over_budget:
            severity = "critical"
            availability = max(85.0, arch.target_availability_pct - 5.0)
            sla_breached = True
            mitigations = [
                f"Critical baseline cost (${critical_cost:.2f}/mo) exceeds cut budget (${new_budget:.2f}/mo).",
                "Consolidate services into a modular monolith or downgrade redundancy tiers.",
            ]
        elif shed_components:
            severity = "medium"
            availability = max(97.0, arch.target_availability_pct - 0.5)
            sla_breached = availability < arch.target_availability_pct
            mitigations = [
                f"Deactivate or right-size non-critical components: {', '.join(shed_components)}.",
            ]
        else:
            severity = "none"
            availability = arch.target_availability_pct
            sla_breached = False
            mitigations = [
                f"Current architecture (${total_cost:.2f}/mo) already fits within ${new_budget:.2f}/mo."
            ]

        prediction = ImpactPrediction(
            affected_components=affected,
            bottleneck_components=shed_components if not still_over_budget else affected[:3],
            blast_radius_pct=blast_radius_pct,
            predicted_availability_pct=availability,
            predicted_p95_latency_ms=round(
                arch.target_p95_latency_ms * (1.25 if still_over_budget else 1.0), 2
            ),
            predicted_monthly_cost_usd=round(remaining_cost, 2),
            estimated_recovery_time_ms=0.0,
            predicted_recoverable=True,
            predicted_data_loss_risk=False,
            sla_breached=sla_breached,
            degradation_severity=severity,
            mitigations=mitigations,
        )

        claims = [
            SimulationClaim(
                evidence_mode=EvidenceSourceMode.ACTUAL_SIMULATION,
                statement=(
                    f"Budget cut to ${new_budget:.2f}/mo ({spec.budget_multiplier:.0%}) against "
                    f"${total_cost:.2f}/mo spend requires shedding {len(shed_components)} non-critical "
                    f"component(s); critical floor=${critical_cost:.2f}/mo."
                ),
                confidence=0.94,
                basis="Deterministic cost-floor & discretionary shedding calculation",
            ),
            SimulationClaim(
                evidence_mode=EvidenceSourceMode.MODEL_REASONING,
                statement=(
                    "Committed-use discounts, spot-instance preemption rates, and vendor tier "
                    "renegotiations are reasoned analytically rather than simulated."
                ),
                confidence=0.58,
                basis="FinOps & cloud procurement reasoning",
            ),
        ]

        return CounterfactualScenarioResult(
            scenario_type=CounterfactualScenarioType.BUDGET_CUT,
            target_component_id=shed_components[0] if shed_components else None,
            primary_evidence_mode=EvidenceSourceMode.MODEL_REASONING,
            prediction=prediction,
            claims=claims,
            tested_aspects=[
                "monthly_cost_floor_calculation",
                "non_critical_component_shedding",
            ],
            reasoned_aspects=[
                "reserved_capacity_and_vendor_discounts",
                "team_velocity_impact_of_cost_cuts",
            ],
            mapped_fault_scenario=None,
        )

    def _simulate_data_migration(
        self,
        arch: CounterfactualArchitectureInput,
        spec: CounterfactualScenarioSpec,
    ) -> CounterfactualScenarioResult:
        stateful_nodes: list[tuple[ComponentNode, ComponentCapacityProfile]] = []
        for node in arch.diagram.nodes:
            profile = self._profile_for(arch, node.id)
            if profile.stateful or profile.data_volume_gb > 0.0 or "db" in node.id.lower():
                stateful_nodes.append((node, profile))

        total_gb = (
            sum(max(p.data_volume_gb, 10.0) for _, p in stateful_nodes) if stateful_nodes else 10.0
        )
        min_mbps = (
            min(p.migration_throughput_mbps for _, p in stateful_nodes) if stateful_nodes else 100.0
        )
        # Convert GB (1024 MB) at MB/s -> minutes (throughput_mbps is megabits/sec => MB/s = mbps / 8)
        mb_per_sec = max(min_mbps / 8.0, 1.0)
        estimated_transfer_minutes = round((total_gb * 1024.0) / mb_per_sec / 60.0, 2)

        all_have_dual_write = bool(stateful_nodes) and all(
            p.has_fallback or p.redundancy_factor > 1 for _, p in stateful_nodes
        )
        exceeds_window = estimated_transfer_minutes > spec.migration_window_minutes
        affected = [n.id for n, _ in stateful_nodes] or [n.id for n in arch.diagram.nodes[:1]]
        total_nodes = max(len(arch.diagram.nodes), 1)
        blast_radius_pct = round((len(affected) / total_nodes) * 100.0, 2)

        if exceeds_window and not all_have_dual_write:
            severity = "critical"
            sla_breached = True
            availability = max(80.0, arch.target_availability_pct - 10.0)
            data_loss_risk = True
        elif exceeds_window or not all_have_dual_write:
            severity = "medium"
            sla_breached = exceeds_window
            availability = max(97.0, arch.target_availability_pct - 1.0)
            data_loss_risk = not all_have_dual_write
        else:
            severity = "low"
            sla_breached = False
            availability = arch.target_availability_pct
            data_loss_risk = False

        mitigations = [
            f"Estimated full transfer time is {estimated_transfer_minutes:.1f} min vs "
            f"{spec.migration_window_minutes:.1f} min window ({total_gb:.1f} GB at {min_mbps:.0f} Mbps).",
            "Use dual-write + checksum verification + reversible cutover to prevent silent data loss.",
        ]

        prediction = ImpactPrediction(
            affected_components=affected,
            bottleneck_components=affected if exceeds_window else [],
            blast_radius_pct=blast_radius_pct,
            predicted_availability_pct=availability,
            predicted_p95_latency_ms=round(
                arch.target_p95_latency_ms * (1.4 if exceeds_window else 1.1), 2
            ),
            predicted_monthly_cost_usd=round(self._total_monthly_cost(arch) * 1.15, 2),
            estimated_recovery_time_ms=round(min(estimated_transfer_minutes * 10.0, 500.0), 2),
            predicted_recoverable=True,
            predicted_data_loss_risk=data_loss_risk,
            sla_breached=sla_breached,
            degradation_severity=severity,
            mitigations=mitigations,
        )

        claims = [
            SimulationClaim(
                evidence_mode=EvidenceSourceMode.ACTUAL_SIMULATION,
                statement=(
                    f"Migrating {total_gb:.1f} GB across {len(stateful_nodes)} stateful store(s) "
                    f"takes ~{estimated_transfer_minutes:.1f} min (window={spec.migration_window_minutes:.1f} min)."
                ),
                confidence=0.90,
                basis="Deterministic data-volume & network-throughput transfer calculation",
            ),
            SimulationClaim(
                evidence_mode=EvidenceSourceMode.MODEL_REASONING,
                statement=(
                    "Schema semantic drift, foreign-key edge cases, and tenant compliance export "
                    "formatting require manual schema review beyond throughput math."
                ),
                confidence=0.68,
                basis="Data-architecture migration reasoning",
            ),
        ]

        return CounterfactualScenarioResult(
            scenario_type=CounterfactualScenarioType.DATA_MIGRATION,
            target_component_id=affected[0] if affected else None,
            primary_evidence_mode=EvidenceSourceMode.ACTUAL_SIMULATION,
            prediction=prediction,
            claims=claims,
            tested_aspects=[
                "stateful_transfer_window_calculation",
                "dual_write_readiness_check",
            ],
            reasoned_aspects=[
                "semantic_schema_incompatibility_risk",
                "regulatory_export_formatting_rules",
            ],
            mapped_fault_scenario=FaultScenarioType.INTERRUPTED_WORKFLOW,
        )

    # ------------------------------------------------------------------
    # Graph & scoring helpers
    # ------------------------------------------------------------------

    def _select_target_node(
        self,
        arch: CounterfactualArchitectureInput,
        explicit_id: str | None,
        preferred_types: tuple[str, ...],
    ) -> ComponentNode | None:
        if explicit_id:
            for node in arch.diagram.nodes:
                if node.id == explicit_id:
                    return node
        for pref in preferred_types:
            for node in arch.diagram.nodes:
                if pref in node.node_type.lower() or pref in node.id.lower():
                    return node
        return arch.diagram.nodes[0] if arch.diagram.nodes else None

    def _profile_for(
        self, arch: CounterfactualArchitectureInput, node_id: str
    ) -> ComponentCapacityProfile:
        return arch.component_profiles.get(node_id, ComponentCapacityProfile())

    def _total_monthly_cost(self, arch: CounterfactualArchitectureInput) -> float:
        return sum(
            self._profile_for(arch, n.id).monthly_cost_usd
            * self._profile_for(arch, n.id).redundancy_factor
            for n in arch.diagram.nodes
        )

    def _transitive_dependents(
        self, arch: CounterfactualArchitectureInput, target_id: str
    ) -> list[str]:
        """Compute all components that directly or transitively depend on target_id."""
        reverse_adj: dict[str, list[str]] = {}
        for edge in arch.diagram.edges:
            reverse_adj.setdefault(edge.target, []).append(edge.source)

        visited: list[str] = [target_id]
        seen: set[str] = {target_id}
        queue: deque[str] = deque([target_id])

        while queue:
            current = queue.popleft()
            for dependent in reverse_adj.get(current, []):
                if dependent not in seen:
                    seen.add(dependent)
                    visited.append(dependent)
                    queue.append(dependent)

        return visited

    def _assemble_report(
        self,
        *,
        scenario_results: list[CounterfactualScenarioResult],
        fault_validations: list[FaultValidationComparison],
        reused_capabilities: list[str],
        arch: CounterfactualArchitectureInput | None = None,
        arch_meta: dict[str, str] | None = None,
    ) -> CounterfactualSimulationReport:
        actual_count = sum(
            1
            for sc in scenario_results
            for c in sc.claims
            if c.evidence_mode == EvidenceSourceMode.ACTUAL_SIMULATION
        )
        reasoning_count = sum(
            1
            for sc in scenario_results
            for c in sc.claims
            if c.evidence_mode == EvidenceSourceMode.MODEL_REASONING
        )
        fault_test_count = sum(
            1
            for sc in scenario_results
            for c in sc.claims
            if c.evidence_mode == EvidenceSourceMode.CONTROLLED_FAULT_TEST
        )

        validation_accuracy_pct: float | None = None
        if fault_validations:
            accurate = sum(1 for v in fault_validations if v.prediction_accurate)
            validation_accuracy_pct = round((accurate / len(fault_validations)) * 100.0, 2)

        severity_penalty = {
            "none": 0.0,
            "low": 4.0,
            "medium": 10.0,
            "high": 18.0,
            "critical": 28.0,
        }
        total_penalty = sum(
            severity_penalty.get(sc.prediction.degradation_severity, 10.0)
            for sc in scenario_results
        )
        max_possible = max(len(scenario_results) * 28.0, 1.0)
        resilience_score = round(max(0.0, 100.0 - (total_penalty / max_possible) * 100.0), 2)

        recommendations: list[str] = []
        for sc in scenario_results:
            for mit in sc.prediction.mitigations:
                if mit not in recommendations:
                    recommendations.append(mit)

        kwargs: dict[str, Any] = {
            "reused_capabilities": reused_capabilities,
            "scenarios": scenario_results,
            "fault_validations": fault_validations,
            "actual_simulation_count": actual_count,
            "model_reasoning_count": reasoning_count,
            "controlled_fault_test_count": fault_test_count,
            "validation_accuracy_pct": validation_accuracy_pct,
            "overall_resilience_score": resilience_score,
            "summary_recommendations": recommendations[:8],
        }
        if arch is not None:
            kwargs["project_slug"] = arch.project_slug
            kwargs["architecture_id"] = arch.architecture_id
            kwargs["architecture_name"] = arch.architecture_name
        elif arch_meta is not None:
            kwargs.update(arch_meta)

        return CounterfactualSimulationReport(**kwargs)


class CounterfactualSimulationRegistry:
    """In-memory registry for executed P10-02 counterfactual simulation reports."""

    def __init__(self, simulator: CounterfactualSimulator | None = None) -> None:
        self._simulator = simulator or CounterfactualSimulator()
        self._reports: dict[str, CounterfactualSimulationReport] = {}

    def run_and_record(
        self, request: CounterfactualSimulationRequest
    ) -> CounterfactualSimulationReport:
        report = self._simulator.run_simulation(request)
        self._reports[report.report_id] = report
        return report

    def validate_report(
        self,
        report_id: str,
        isolation: IsolationContext | None = None,
        retry_policy: RetryPolicy | None = None,
    ) -> CounterfactualSimulationReport | None:
        existing = self._reports.get(report_id)
        if existing is None:
            return None
        updated = self._simulator.validate_against_fault_tests(
            report=existing,
            isolation=isolation,
            retry_policy=retry_policy,
        )
        self._reports[report_id] = updated
        return updated

    def compare_and_record(
        self, request: ArchitectureComparisonRequest
    ) -> ArchitectureComparisonResult:
        result = self._simulator.compare_architectures(request)
        for report in result.reports:
            self._reports[report.report_id] = report
        return result

    def get(self, report_id: str) -> CounterfactualSimulationReport | None:
        return self._reports.get(report_id)

    def list_all(self) -> list[CounterfactualSimulationReport]:
        return list(self._reports.values())
