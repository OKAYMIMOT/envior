"""Unit tests for FRONTIER problem clustering and taxonomy (PR 2.4)."""

from packages.frontier import (
    FrontierService,
    ProblemClusterer,
    ProblemStatement,
    ProblemTaxonomy,
    ProblemTaxonomyNode,
)


def test_taxonomy_core_and_domain_extension() -> None:
    taxonomy = ProblemTaxonomy()
    taxonomy.register_extension(
        ProblemTaxonomyNode(
            node_id="prior_auth_delay",
            label="Prior Authorization Delay",
            description="Insurer prior authorization slows clinical care.",
            parent_id="process_bottleneck",
            domain="healthcare",
            keywords=["prior authorization", "insurer approval"],
        )
    )

    healthcare_matches = taxonomy.classify(
        "Insurer approval and prior authorization delay oncology treatment.",
        domain="healthcare",
    )
    assert "prior_auth_delay" in healthcare_matches
    assert "process_bottleneck" in healthcare_matches

    civic_matches = taxonomy.classify(
        "Rural residents face an access barrier due to clinic distance.",
        domain="civic",
    )
    assert "access_barrier" in civic_matches
    assert "prior_auth_delay" not in civic_matches


def test_clustering_and_duplicate_detection() -> None:
    service = FrontierService()
    problems = [
        ProblemStatement(
            problem_id="p1",
            statement="Small clinics face staffing shortage during winter intake.",
            mechanism="staffing_shortage",
            affected_group="small_clinics",
            geography="midwest",
            process="patient_intake",
        ),
        ProblemStatement(
            problem_id="p2",
            statement="Small clinics face a staffing shortage during winter intake!",
            mechanism="staffing_shortage",
            affected_group="small_clinics",
            geography="midwest",
            process="patient_intake",
        ),
        ProblemStatement(
            problem_id="p3",
            statement="Permit backlog causes 90-day construction delay for builders.",
            mechanism="approval_backlog",
            affected_group="builders",
            geography="southwest",
            process="permitting",
        ),
    ]

    result = service.cluster_problems(problems, duplicate_threshold=0.75)
    assert len(result.clusters) == 2
    assert len(result.duplicates) == 1
    assert result.duplicates[0].problem_id_a == "p1"
    assert result.duplicates[0].problem_id_b == "p2"
    assert result.duplicates[0].similarity >= 0.75
    assert "resource_shortage" in result.taxonomy_assignments["p1"]
    assert "process_bottleneck" in result.taxonomy_assignments["p3"]


def test_benchmark_evaluation_purity_and_duplicates() -> None:
    clusterer = ProblemClusterer()
    problems = [
        ProblemStatement(
            problem_id="a1",
            statement="Rural clinics lack broadband access for telehealth.",
            mechanism="infrastructure_gap",
            affected_group="rural_clinics",
            geography="appalachia",
            process="telehealth_delivery",
        ),
        ProblemStatement(
            problem_id="a2",
            statement="Rural clinics lack broadband access for telehealth visits.",
            mechanism="infrastructure_gap",
            affected_group="rural_clinics",
            geography="appalachia",
            process="telehealth_delivery",
        ),
        ProblemStatement(
            problem_id="b1",
            statement="Municipal water billing errors overcharge low-income households.",
            mechanism="billing_defect",
            affected_group="low_income_households",
            geography="detroit",
            process="utility_billing",
        ),
    ]
    expected_labels = {"a1": "telehealth_access", "a2": "telehealth_access", "b1": "billing_errors"}
    expected_duplicates = {("a1", "a2")}

    benchmark = clusterer.evaluate_benchmark(
        problems=problems,
        expected_labels=expected_labels,
        expected_duplicates=expected_duplicates,
        duplicate_threshold=0.75,
    )
    assert benchmark.total_items == 3
    assert benchmark.predicted_clusters == 2
    assert benchmark.expected_clusters == 2
    assert benchmark.purity == 1.0
    assert benchmark.duplicate_precision == 1.0
    assert benchmark.duplicate_recall == 1.0
