"""Unit tests for PR 5.1 — Mechanism representation."""

import pytest
from pydantic import ValidationError

from packages.pattern import (
    Constraint,
    ConstraintType,
    FeedbackLoop,
    FeedbackPolarity,
    Incentive,
    IncentiveType,
    MechanismRepresentation,
    ProcessStep,
    ResourceFlow,
    SystemDynamic,
)


def _supply_chain_mechanism() -> MechanismRepresentation:
    return MechanismRepresentation(
        mechanism_id="mech-sc-001",
        name="Kanban Pull Replenishment",
        domain="Supply_Chain",
        summary="Pull-based inventory replenishment bounded by WIP limits.",
        processes=[
            ProcessStep(
                step_id="p1",
                name="Consume Stock",
                description="Downstream station consumes buffer inventory.",
                actors=["assembly_line"],
                inputs=["buffer_inventory"],
                outputs=["consumption_signal"],
            ),
            ProcessStep(
                step_id="p2",
                name="Replenish Buffer",
                description="Upstream supplier replenishes up to kanban cap.",
                actors=["supplier"],
                inputs=["consumption_signal", "raw_materials"],
                outputs=["buffer_inventory"],
            ),
        ],
        constraints=[
            Constraint(
                constraint_id="c1",
                name="WIP Cap",
                constraint_type=ConstraintType.RESOURCE,
                rule="in_flight_orders <= kanban_card_limit",
            )
        ],
        feedback_loops=[
            FeedbackLoop(
                loop_id="f1",
                name="Inventory Balancing Loop",
                polarity=FeedbackPolarity.BALANCING,
                variables=["buffer_level", "replenishment_rate"],
                delay_description="Supplier lead time",
                description="Lower buffer triggers replenishment until target is restored.",
            )
        ],
        incentives=[
            Incentive(
                incentive_id="i1",
                actor="supplier",
                incentive_type=IncentiveType.PENALTY,
                target_behavior="Meet replenishment SLA without overproducing",
                misalignment_risk="Batching deliveries to reduce transport cost",
            )
        ],
        resource_flows=[
            ResourceFlow(
                flow_id="rf1",
                resource_name="component_units",
                source="supplier",
                sink="assembly_line",
                rate_or_unit="units/day",
                is_conserved=True,
            )
        ],
        system_dynamics=[
            SystemDynamic(
                dynamic_id="sd1",
                name="Buffer Stock Level",
                stock_or_state="buffer_inventory",
                inflows=["replenishment_rate"],
                outflows=["consumption_rate"],
                equilibrium_behavior="Oscillates around target buffer within lead-time bounds",
            )
        ],
        boundary_conditions=["Demand variance remains within 2x nominal"],
        assumptions=["Lead time is stationary"],
    )


def _software_engineering_mechanism() -> MechanismRepresentation:
    return MechanismRepresentation(
        mechanism_id="mech-se-001",
        name="Adaptive Circuit Breaker",
        domain="software_engineering",
        summary="Sheds load when downstream error rate exceeds threshold.",
        processes=[
            ProcessStep(
                step_id="p1",
                name="Monitor Error Rate",
                description="Track sliding-window failure ratio on outbound calls.",
                actors=["proxy"],
                inputs=["request_outcomes"],
                outputs=["error_ratio"],
            ),
            ProcessStep(
                step_id="p2",
                name="Trip Circuit",
                description="Open circuit and fail fast when threshold is breached.",
                actors=["proxy"],
                inputs=["error_ratio"],
                outputs=["fast_fail_responses"],
            ),
        ],
        constraints=[
            Constraint(
                constraint_id="c1",
                name="Error Threshold",
                constraint_type=ConstraintType.HARD,
                rule="error_ratio <= 0.05",
            )
        ],
        feedback_loops=[
            FeedbackLoop(
                loop_id="f1",
                name="Load Shedding Recovery Loop",
                polarity=FeedbackPolarity.BALANCING,
                variables=["downstream_load", "error_ratio", "circuit_open_ratio"],
                delay_description="Half-open probe interval",
                description="Opening circuit reduces downstream load, allowing recovery.",
            )
        ],
        incentives=[
            Incentive(
                incentive_id="i1",
                actor="caller_service",
                incentive_type=IncentiveType.OPERATIONAL,
                target_behavior="Respect backoff instead of aggressive retries",
                misalignment_risk="Retry storms if jitter is omitted",
            )
        ],
        resource_flows=[
            ResourceFlow(
                flow_id="rf1",
                resource_name="worker_threads",
                source="thread_pool",
                sink="outbound_requests",
                rate_or_unit="threads/sec",
                is_conserved=True,
                bottleneck_risk="Pool exhaustion under slow-tail latency",
            )
        ],
        system_dynamics=[
            SystemDynamic(
                dynamic_id="sd1",
                name="Queue Saturation",
                stock_or_state="in_flight_requests",
                inflows=["arrival_rate"],
                outflows=["completion_rate", "shed_rate"],
                equilibrium_behavior="Stabilizes below saturation when fast-fail is active",
                non_linearities=["Latency spikes super-linearly near 100% utilization"],
            )
        ],
    )


def test_mechanism_supports_two_distinct_domains() -> None:
    sc = _supply_chain_mechanism()
    se = _software_engineering_mechanism()

    assert sc.domain == "supply_chain"
    assert se.domain == "software_engineering"
    assert sc.domain != se.domain

    sc_sig = sc.structural_signature()
    se_sig = se.structural_signature()
    assert sc_sig["feedback_polarities"] == ["balancing"]
    assert se_sig["feedback_polarities"] == ["balancing"]
    assert sc_sig["process_count"] == 2
    assert se_sig["system_dynamic_count"] == 1


def test_mechanism_validation_rejects_invalid_inputs() -> None:
    with pytest.raises(ValidationError):
        FeedbackLoop(
            loop_id="f_bad",
            name="Too Few Vars",
            polarity=FeedbackPolarity.REINFORCING,
            variables=["only_one"],
            description="Invalid loop",
        )

    with pytest.raises(ValidationError):
        MechanismRepresentation(
            mechanism_id="mech-bad",
            name="Empty Processes",
            domain="ecology",
            summary="Missing processes",
            processes=[],
        )
