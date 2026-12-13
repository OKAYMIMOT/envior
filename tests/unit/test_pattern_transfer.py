"""Unit tests for PATTERN transfer hypothesis generation (PR 5.4)."""

from __future__ import annotations

from packages.pattern import (
    Constraint,
    ConstraintType,
    CrossDomainRetriever,
    FeedbackLoop,
    FeedbackPolarity,
    Incentive,
    IncentiveType,
    MechanismRepresentation,
    ProcessStep,
    TransferHypothesis,
    TransferHypothesisGenerator,
    TransferabilityEvaluation,
    TransferabilityEvaluator,
)


def _make_source_mechanism() -> MechanismRepresentation:
    return MechanismRepresentation(
        mechanism_id="mech-eco-1",
        name="Predator-Prey Carrying Capacity",
        domain="ecology",
        summary="Population oscillates under resource cap and negative feedback.",
        processes=[
            ProcessStep(step_id="s1", name="consume", description="Consume resource"),
            ProcessStep(step_id="s2", name="reproduce", description="Reproduce"),
            ProcessStep(step_id="s3", name="regulate", description="Mortality regulates"),
        ],
        constraints=[
            Constraint(
                constraint_id="c1",
                name="carrying_capacity",
                constraint_type=ConstraintType.RESOURCE,
                rule="Finite habitat carrying capacity",
            ),
            Constraint(
                constraint_id="c2",
                name="reproductive_lag",
                constraint_type=ConstraintType.PHYSICAL,
                rule="Reproductive lag",
            ),
        ],
        feedback_loops=[
            FeedbackLoop(
                loop_id="f1",
                name="starvation_damping",
                polarity=FeedbackPolarity.BALANCING,
                variables=["population", "resource"],
                description="Scarcity reduces growth",
            ),
        ],
        incentives=[
            Incentive(
                incentive_id="i1",
                actor="predator",
                incentive_type=IncentiveType.PENALTY,
                target_behavior="Avoid wasteful hunting when prey is scarce",
            ),
        ],
    )


def _make_target_mechanism() -> MechanismRepresentation:
    return MechanismRepresentation(
        mechanism_id="mech-sys-1",
        name="Adaptive Rate Limiter",
        domain="distributed_systems",
        summary="Throttle requests when queue depth exceeds capacity.",
        processes=[
            ProcessStep(step_id="t1", name="measure", description="Measure queue"),
            ProcessStep(step_id="t2", name="throttle", description="Drop excess"),
        ],
        constraints=[
            Constraint(
                constraint_id="tc1",
                name="worker_pool_cap",
                constraint_type=ConstraintType.RESOURCE,
                rule="Bounded worker pool",
            ),
        ],
        feedback_loops=[
            FeedbackLoop(
                loop_id="tf1",
                name="backpressure",
                polarity=FeedbackPolarity.BALANCING,
                variables=["queue_depth", "admission_rate"],
                description="High queue reduces admission",
            ),
        ],
        incentives=[],
    )


def test_generate_transfer_hypothesis_has_conditions_and_failure_modes() -> None:
    source = _make_source_mechanism()
    target = _make_target_mechanism()
    gen = TransferHypothesisGenerator()

    hyp = gen.generate(source, target, structural_score=0.72)

    assert isinstance(hyp, TransferHypothesis)
    assert hyp.source_mechanism_id == "mech-eco-1"
    assert hyp.target_mechanism_id == "mech-sys-1"
    assert hyp.structural_score == 0.72
    assert len(hyp.transfer_conditions) >= 1
    assert len(hyp.boundary_conditions) >= 1
    assert len(hyp.disconfirming_tests) >= 1
    assert len(hyp.failure_modes) >= 1

    # Missing physical constraint, penalty incentive, and process step count mismatch
    aspects = {a.aspect for a in hyp.required_adaptations}
    assert "constraints" in aspects
    assert "incentives" in aspects
    assert "processes" in aspects


def test_generate_from_retriever_match_and_batch() -> None:
    source = _make_source_mechanism()
    target = _make_target_mechanism()
    retriever = CrossDomainRetriever([source])
    matches = retriever.retrieve(target, top_k=3, exclude_same_domain=True)
    assert len(matches) == 1

    gen = TransferHypothesisGenerator()
    batch = gen.generate_batch(target, matches)
    assert len(batch) == 1
    hyp = batch[0]
    assert hyp.source_domain == "ecology"
    assert hyp.target_domain == "distributed_systems"
    assert hyp.structural_score == matches[0].structural_score
    assert any(c.category != "structural" for c in hyp.transfer_conditions)


def test_generate_minimal_mechanisms_still_produces_explicit_fields() -> None:
    source = MechanismRepresentation(
        mechanism_id="m-src",
        name="Minimal Source",
        domain="finance",
        summary="Minimal source mechanism.",
        processes=[ProcessStep(step_id="p1", name="step1", description="Step 1")],
    )
    target = MechanismRepresentation(
        mechanism_id="m-tgt",
        name="Minimal Target",
        domain="logistics",
        summary="Minimal target mechanism.",
        processes=[ProcessStep(step_id="p2", name="step2", description="Step 2")],
    )
    gen = TransferHypothesisGenerator()
    hyp = gen.generate(source, target)

    assert len(hyp.transfer_conditions) == 1
    assert len(hyp.boundary_conditions) == 1
    assert len(hyp.disconfirming_tests) == 1
    assert len(hyp.failure_modes) == 1


def test_transferability_evaluator_outputs_assumptions_disanalogies_risks_uncertainty() -> None:
    source = _make_source_mechanism()
    target = _make_target_mechanism()
    evaluator = TransferabilityEvaluator()

    evaluation = evaluator.evaluate(source, target, structural_score=0.65)

    assert isinstance(evaluation, TransferabilityEvaluation)
    assert evaluation.automatic_transfer_claimed is False
    assert evaluation.requires_empirical_validation is True
    assert len(evaluation.enabling_conditions) >= 1
    assert any(ec.present_in_target for ec in evaluation.enabling_conditions)
    assert len(evaluation.assumptions) >= 1
    assert len(evaluation.disanalogies) >= 1
    assert len(evaluation.risks) >= 1
    assert evaluation.uncertainty_level == "high"
    assert evaluation.uncertainty_rationale


def test_transferability_evaluator_from_match() -> None:
    source = _make_source_mechanism()
    target = _make_target_mechanism()
    retriever = CrossDomainRetriever([source])
    matches = retriever.retrieve(target, min_score=0.1)
    assert matches

    evaluator = TransferabilityEvaluator()
    evaluation = evaluator.evaluate_from_match(target, matches[0])

    assert evaluation.source_mechanism_id == source.mechanism_id
    assert evaluation.target_mechanism_id == target.mechanism_id
    assert evaluation.automatic_transfer_claimed is False

