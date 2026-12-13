"""Unit tests for PR 6.1 — Intervention model."""

import pytest
from pydantic import ValidationError

from packages.aftermath import (
    Assumption,
    CostItem,
    EpistemicStatus,
    EvidenceRef,
    ExpectedOutcome,
    InterventionModel,
    RiskItem,
)


def _sample_intervention() -> InterventionModel:
    return InterventionModel(
        intervention_id="int-001",
        title="Add connection pooling",
        description="Introduce bounded DB connection pool to reduce tail latency.",
        target_mechanism_id="mech-db-pool",
        target_mechanism_summary="Pool reuse eliminates per-request TCP/TLS handshake overhead.",
        evidence=[
            EvidenceRef(
                source_id="ev-1",
                description="Benchmark showing 35% p99 latency drop under 200 RPS.",
                confidence=0.9,
            )
        ],
        assumptions=[
            Assumption(
                assumption_id="as-1",
                statement="Workload remains read-heavy with short transactions.",
                rationale="Long-held transactions would exhaust the pool.",
                falsifiable_by="Monitor transaction duration p99 > 500ms.",
            )
        ],
        expected_outcomes=[
            ExpectedOutcome(
                outcome_id="out-1",
                description="Reduce p99 query latency",
                metric="p99_latency_ms",
                direction="decrease",
                magnitude_estimate="~35%",
                epistemic_status=EpistemicStatus.EVIDENCE,
                supporting_evidence_ids=["ev-1"],
            ),
            ExpectedOutcome(
                outcome_id="out-2",
                description="Lower DB CPU utilization",
                metric="db_cpu_pct",
                direction="decrease",
                epistemic_status=EpistemicStatus.ASSUMPTION,
                assumption_ids=["as-1"],
            ),
        ],
        costs=[
            CostItem(
                cost_id="cost-1",
                category="engineering",
                description="2 days implementation and load testing",
                estimate="16 hours",
                epistemic_status=EpistemicStatus.ASSUMPTION,
            )
        ],
        risks=[
            RiskItem(
                risk_id="risk-1",
                description="Pool exhaustion during traffic spike",
                severity="high",
                likelihood="medium",
                mitigation="Set acquire timeout and circuit breaker.",
                epistemic_status=EpistemicStatus.ASSUMPTION,
            )
        ],
    )


def test_intervention_distinguishes_evidence_from_assumptions():
    model = _sample_intervention()

    assert len(model.evidence_summary()) == 1
    assert model.evidence_summary()[0].status == EpistemicStatus.EVIDENCE
    assert len(model.assumption_summary()) == 1
    assert model.assumption_summary()[0].status == EpistemicStatus.ASSUMPTION

    ungrounded = model.ungrounded_outcomes()
    assert [o.outcome_id for o in ungrounded] == ["out-2"]

    breakdown = model.epistemic_breakdown()
    assert breakdown["evidence_count"] == 1
    assert breakdown["assumption_count"] == 1
    assert breakdown["outcomes_grounded_in_evidence"] == 1
    assert breakdown["outcomes_based_on_assumptions"] == 1


def test_evidence_outcome_requires_supporting_evidence_ids():
    with pytest.raises(ValidationError, match="supporting_evidence_ids"):
        InterventionModel(
            intervention_id="int-bad-1",
            title="Invalid evidence outcome",
            description="Claims evidence without linking any.",
            target_mechanism_id="mech-1",
            expected_outcomes=[
                ExpectedOutcome(
                    outcome_id="out-1",
                    description="Claimed as evidence",
                    epistemic_status=EpistemicStatus.EVIDENCE,
                )
            ],
        )


def test_outcome_rejects_unknown_evidence_or_assumption_ids():
    with pytest.raises(ValidationError, match="unknown evidence IDs"):
        InterventionModel(
            intervention_id="int-bad-2",
            title="Unknown evidence ID",
            description="References missing evidence.",
            target_mechanism_id="mech-1",
            expected_outcomes=[
                ExpectedOutcome(
                    outcome_id="out-1",
                    description="Bad link",
                    epistemic_status=EpistemicStatus.EVIDENCE,
                    supporting_evidence_ids=["ev-missing"],
                )
            ],
        )

    with pytest.raises(ValidationError, match="unknown assumption IDs"):
        InterventionModel(
            intervention_id="int-bad-3",
            title="Unknown assumption ID",
            description="References missing assumption.",
            target_mechanism_id="mech-1",
            expected_outcomes=[
                ExpectedOutcome(
                    outcome_id="out-1",
                    description="Bad assumption link",
                    epistemic_status=EpistemicStatus.ASSUMPTION,
                    assumption_ids=["as-missing"],
                )
            ],
        )
