"""Unit tests for FRONTIER research question and hypothesis generation (PR 2.8)."""

from __future__ import annotations

from packages.discovery_contracts.models import Hypothesis, HypothesisStatus
from packages.frontier import (
    FrontierService,
    HypothesisGenerationInput,
    ResearchHypothesisGenerator,
)


def test_generate_hypotheses_has_predictions_assumptions_and_disconfirmation() -> None:
    generator = ResearchHypothesisGenerator()
    result = generator.generate(
        HypothesisGenerationInput(
            problem_id="prob-101",
            problem_statement="High tail latency in distributed cache invalidation",
            domain="distributed_systems",
            observed_symptoms=["p99 > 450ms during bursts", "stale reads across regions"],
            candidate_mechanisms=["lock contention on hot keys", "async replication lag"],
            known_constraints=["max 50ms cross-region RTT", "no strong-consistency lock"],
            confidence=0.72,
        )
    )

    assert result.problem_id == "prob-101"
    assert len(result.questions) == 2
    assert len(result.hypotheses) == 2
    assert len(result.discovery_hypotheses) == 2

    for question in result.questions:
        assert question.problem_id == "prob-101"
        assert "?" in question.question
        assert question.falsification_criteria

    for hyp in result.hypotheses:
        assert len(hyp.predictions) >= 1
        assert len(hyp.assumptions) >= 1
        assert len(hyp.disconfirmation_evidence) >= 1
        assert len(hyp.competing_explanations) >= 1
        assert len(hyp.distinguishing_evidence) >= 1
        assert hyp.confidence == 0.72
        assert hyp.status == HypothesisStatus.DRAFT


def test_hypotheses_register_as_discovery_core_contracts() -> None:
    service = FrontierService()
    result = service.generate_hypotheses(
        HypothesisGenerationInput(
            problem_id="prob-202",
            problem_statement="Model drift in low-resource sensor streams",
            domain="ml_ops",
            candidate_mechanisms=["covariate shift"],
        )
    )

    assert len(result.discovery_hypotheses) == 2
    for dh in result.discovery_hypotheses:
        assert isinstance(dh, Hypothesis)
        assert dh.problem_id == "prob-202"
        assert len(dh.assumptions) >= 1
        assert len(dh.predictions) >= 1
        assert len(dh.competing_explanations) >= 1
