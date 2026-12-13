from workers.testing.test_generator import (
    GeneratedTestCase,
    RequirementSpec,
    TestGenerator,
    TestType,
)


def _sample_requirements() -> list[RequirementSpec]:
    return [
        RequirementSpec(
            id="REQ-1",
            title="User Billing",
            description="Process subscription payments via Stripe.",
            acceptance_criteria=[
                "Valid card charges succeed",
                "Declined card returns 402",
            ],
            endpoints=["POST /api/v1/billing/charge"],
            data_models=["instructor-data-models"],
            reused_capabilities=[
                "stripe-python-api-subsystem",
                "instructor-data-models",
            ],
        ),
        RequirementSpec(
            id="REQ-2",
            title="Vector Search",
            description="Query embeddings in Qdrant.",
            acceptance_criteria=["Returns top-k relevant results"],
            endpoints=["POST /api/v1/search"],
            reused_capabilities=["qdrant-client-data-models"],
        ),
    ]


def test_generate_for_requirement_includes_all_types_and_negative_cases():
    gen = TestGenerator()
    req = _sample_requirements()[0]
    cases = gen.generate_for_requirement(req)

    types = {c.test_type for c in cases}
    assert types == {
        TestType.UNIT,
        TestType.INTEGRATION,
        TestType.CONTRACT,
        TestType.ACCEPTANCE,
    }
    assert any(c.is_negative for c in cases)
    assert all(c.requirement_id == "REQ-1" for c in cases)


def test_review_against_requirements_detects_gaps():
    gen = TestGenerator()
    req = _sample_requirements()[0]
    incomplete = [
        GeneratedTestCase(
            test_id="t1",
            name="test_only_unit",
            test_type=TestType.UNIT,
            requirement_id="REQ-1",
            is_negative=False,
            description="Only positive unit test",
            code="def test_only_unit():\n    assert True\n",
        )
    ]
    review = gen.review_against_requirements(req, incomplete)
    assert review.passed is False
    assert review.has_negative_cases is False
    assert "Missing negative test cases" in review.gaps
    assert "Missing integration test" in review.gaps


def test_generate_suite_and_render_pytest_file():
    gen = TestGenerator()
    reqs = _sample_requirements()
    plan = gen.generate_suite("Discovery Network", reqs)

    assert plan.all_requirements_reviewed is True
    assert plan.all_include_negative_cases is True
    assert "stripe-python-api-subsystem" in plan.reused_capabilities
    assert "qdrant-client-data-models" in plan.reused_capabilities
    assert "instructor-data-models" in plan.reused_capabilities

    rendered = gen.render_pytest_file(plan)
    compile(rendered, "generated_tests.py", "exec")
    assert "def test_req_1_unit_valid():" in rendered
    assert "def test_req_2_acceptance():" in rendered
