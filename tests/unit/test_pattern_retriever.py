"""Unit tests for PR 5.3: Cross-domain structural mechanism retrieval."""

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
    ResourceFlow,
)


def _make_mechanism(
    mechanism_id: str,
    domain: str,
    name: str,
    *,
    constraint_types: list[ConstraintType] | None = None,
    polarities: list[FeedbackPolarity] | None = None,
    incentive_types: list[IncentiveType] | None = None,
    process_count: int = 2,
    flow_count: int = 1,
) -> MechanismRepresentation:
    return MechanismRepresentation(
        mechanism_id=mechanism_id,
        domain=domain,
        name=name,
        summary=f"Mechanism {name} in {domain}",
        processes=[
            ProcessStep(
                step_id=f"s{i}",
                name=f"Step {i}",
                description=f"Step {i} description",
            )
            for i in range(process_count)
        ],
        constraints=[
            Constraint(
                constraint_id=f"c{i}",
                name=f"Constraint {i}",
                constraint_type=ct,
                rule="Must hold",
            )
            for i, ct in enumerate(constraint_types or [])
        ],
        feedback_loops=[
            FeedbackLoop(
                loop_id=f"f{i}",
                name=f"Loop {i}",
                polarity=pol,
                variables=["a", "b"],
                description="Loop description",
            )
            for i, pol in enumerate(polarities or [])
        ],
        incentives=[
            Incentive(
                incentive_id=f"inc{i}",
                actor="actor",
                incentive_type=it,
                target_behavior="comply",
            )
            for i, it in enumerate(incentive_types or [])
        ],
        resource_flows=[
            ResourceFlow(
                flow_id=f"rf{i}",
                resource_name="resource",
                source="src",
                sink="dst",
                rate_or_unit="units/s",
            )
            for i in range(flow_count)
        ],
    )


def test_cross_domain_retrieval_returns_interpretable_reasons() -> None:
    query = _make_mechanism(
        "m-bio",
        "biology",
        "Homeostatic Thermoregulation",
        constraint_types=[ConstraintType.PHYSICAL, ConstraintType.RESOURCE],
        polarities=[FeedbackPolarity.BALANCING],
        incentive_types=[IncentiveType.INTRINSIC],
    )
    econ_match = _make_mechanism(
        "m-econ",
        "economics",
        "Central Bank Rate Stabilization",
        constraint_types=[ConstraintType.REGULATORY, ConstraintType.RESOURCE],
        polarities=[FeedbackPolarity.BALANCING],
        incentive_types=[IncentiveType.MONETARY],
    )
    same_domain = _make_mechanism(
        "m-bio-2",
        "biology",
        "Glucose Regulation",
        constraint_types=[ConstraintType.PHYSICAL, ConstraintType.RESOURCE],
        polarities=[FeedbackPolarity.BALANCING],
        incentive_types=[IncentiveType.INTRINSIC],
    )
    unrelated = _make_mechanism(
        "m-soc",
        "sociology",
        "Viral Rumor Cascade",
        constraint_types=[ConstraintType.INFORMATIONAL],
        polarities=[FeedbackPolarity.REINFORCING],
        incentive_types=[IncentiveType.REPUTATIONAL],
        process_count=5,
        flow_count=0,
    )

    retriever = CrossDomainRetriever([econ_match, same_domain, unrelated])
    results = retriever.retrieve(query, top_k=2)

    assert len(results) == 2
    assert results[0].mechanism_id == "m-econ"
    assert results[0].domain == "economics"
    assert results[0].structural_score > results[1].structural_score
    dims = {r.dimension for r in results[0].reasons}
    assert "constraint_types" in dims
    assert "feedback_polarities" in dims
    assert all(r.explanation for r in results[0].reasons)


def test_exclude_same_domain_false_and_min_score() -> None:
    query = _make_mechanism(
        "m-1",
        "biology",
        "Query",
        constraint_types=[ConstraintType.PHYSICAL],
        polarities=[FeedbackPolarity.BALANCING],
    )
    same_domain = _make_mechanism(
        "m-2",
        "biology",
        "Same Domain",
        constraint_types=[ConstraintType.PHYSICAL],
        polarities=[FeedbackPolarity.BALANCING],
    )
    retriever = CrossDomainRetriever([same_domain])

    assert retriever.retrieve(query, exclude_same_domain=True) == []
    results = retriever.retrieve(query, exclude_same_domain=False, min_score=0.5)
    assert len(results) == 1
    assert results[0].mechanism_id == "m-2"


def test_benchmark_precision_on_labelled_cross_domain_pairs() -> None:
    q1 = _make_mechanism(
        "q1",
        "ecology",
        "Predator-Prey Cycle",
        constraint_types=[ConstraintType.RESOURCE],
        polarities=[FeedbackPolarity.BALANCING, FeedbackPolarity.REINFORCING],
        process_count=3,
    )
    m1 = _make_mechanism(
        "m1",
        "macroeconomics",
        "Inventory-Price Cycle",
        constraint_types=[ConstraintType.RESOURCE],
        polarities=[FeedbackPolarity.BALANCING, FeedbackPolarity.REINFORCING],
        process_count=3,
    )
    q2 = _make_mechanism(
        "q2",
        "distributed_systems",
        "Circuit Breaker",
        constraint_types=[ConstraintType.HARD],
        polarities=[FeedbackPolarity.BALANCING],
        incentive_types=[IncentiveType.PENALTY],
    )
    m2 = _make_mechanism(
        "m2",
        "finance",
        "Trading Halt",
        constraint_types=[ConstraintType.HARD],
        polarities=[FeedbackPolarity.BALANCING],
        incentive_types=[IncentiveType.PENALTY],
    )
    noise = _make_mechanism(
        "noise",
        "linguistics",
        "Phoneme Shift",
        constraint_types=[ConstraintType.SOFT],
        polarities=[FeedbackPolarity.REINFORCING],
        process_count=6,
        flow_count=0,
    )

    retriever = CrossDomainRetriever([m1, m2, noise])
    precision = retriever.evaluate_precision([(q1, {"m1"}), (q2, {"m2"})], top_k=1)
    assert precision == 1.0


def test_cross_domain_retrieval_explains_contextual_differences() -> None:
    query = _make_mechanism(
        "m-bio",
        "biology",
        "Homeostatic Thermoregulation",
        constraint_types=[ConstraintType.PHYSICAL, ConstraintType.RESOURCE],
        polarities=[FeedbackPolarity.BALANCING],
        incentive_types=[IncentiveType.INTRINSIC],
    )
    econ_match = _make_mechanism(
        "m-econ",
        "economics",
        "Central Bank Rate Stabilization",
        constraint_types=[ConstraintType.REGULATORY, ConstraintType.RESOURCE],
        polarities=[FeedbackPolarity.BALANCING],
        incentive_types=[IncentiveType.MONETARY],
    )

    retriever = CrossDomainRetriever([econ_match])
    results = retriever.retrieve(query, top_k=1)
    assert len(results) == 1
    match = results[0]
    assert match.reasons
    dims = {d.dimension: d for d in match.contextual_differences}
    assert "domain" in dims
    assert dims["domain"].query_only == ["biology"]
    assert dims["domain"].candidate_only == ["economics"]
    assert "constraint_types" in dims
    assert dims["constraint_types"].query_only == ["physical"]
    assert dims["constraint_types"].candidate_only == ["regulatory"]
    assert "incentive_types" in dims
