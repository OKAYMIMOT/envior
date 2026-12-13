"""Unit tests for Pattern Explorer (PR 19.6)."""

import pytest

from packages.foundry_ui.pattern_explorer import (
    CrossDomainMatch,
    EvidenceStatus,
    Mechanism,
    PatternExplorerService,
    TransferAssumption,
    TransferTest,
    TransferTestStatus,
)


def test_register_and_list_mechanisms() -> None:
    svc = PatternExplorerService()
    m1 = Mechanism(
        mechanism_id="mech-1",
        name="Backpressure Queueing",
        source_domain="distributed_systems",
        description="Bounded queues shed load when downstream saturates.",
        evidence_status=EvidenceStatus.OBSERVED,
        confidence_score=0.9,
        evidence_refs=["paper:10.1145/example"],
    )
    m2 = Mechanism(
        mechanism_id="mech-2",
        name="Triage Protocol",
        source_domain="emergency_medicine",
        confidence_score=0.85,
    )
    svc.register_mechanism(m1)
    svc.register_mechanism(m2)

    assert svc.get_mechanism("mech-1") == m1
    assert len(svc.list_mechanisms()) == 2
    assert svc.list_mechanisms(source_domain="distributed_systems") == [m1]


def test_cross_domain_match_requires_known_mechanism() -> None:
    svc = PatternExplorerService()
    match = CrossDomainMatch(
        match_id="match-1",
        mechanism_id="missing",
        target_domain="supply_chain",
        target_problem="warehouse overflow",
    )
    with pytest.raises(ValueError, match="Unknown mechanism_id"):
        svc.add_cross_domain_match(match)


def test_predictive_match_requires_passed_test() -> None:
    svc = PatternExplorerService()
    svc.register_mechanism(
        Mechanism(mechanism_id="mech-1", name="Circuit Breaker", source_domain="software")
    )
    match = CrossDomainMatch(
        match_id="match-1",
        mechanism_id="mech-1",
        target_domain="energy_grid",
        target_problem="cascading substation trip",
        is_predictive=True,
    )
    with pytest.raises(ValueError, match="cannot be marked predictive"):
        svc.add_cross_domain_match(match)


def test_assumptions_and_test_results() -> None:
    svc = PatternExplorerService()
    svc.register_mechanism(
        Mechanism(mechanism_id="mech-1", name="Backpressure", source_domain="software")
    )
    match = CrossDomainMatch(
        match_id="match-1",
        mechanism_id="mech-1",
        target_domain="healthcare_ops",
        target_problem="ED intake bottleneck",
        similarity_score=0.72,
    )
    svc.add_cross_domain_match(match)

    svc.add_assumption(
        "match-1",
        TransferAssumption(
            assumption_id="a-1",
            statement="Diversion capacity exists at neighboring clinics.",
            criticality="high",
        ),
    )
    assert len(svc.get_match("match-1").assumptions) == 1

    svc.record_test_result(
        "match-1",
        TransferTest(
            test_id="t-1",
            title="Simulation replay",
            hypothesis="Bounded intake reduces wait time by 15%",
            status=TransferTestStatus.PASSED,
            outcome_summary="Observed 18% reduction in replay.",
            evidence_refs=["sim:run-42"],
        ),
    )
    updated = svc.get_match("match-1")
    assert updated.evidence_status == EvidenceStatus.OBSERVED
    assert len(updated.tests) == 1
    assert svc.list_matches(target_domain="healthcare_ops") == [updated]
