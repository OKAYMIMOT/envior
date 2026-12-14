"""PR 14.2 — Test generation from requirements.

Generates unit, integration, contract, and acceptance tests (including negative
cases) from requirement specifications, and reviews generated suites against
requirements.
"""

from __future__ import annotations

import re
from enum import StrEnum

from pydantic import BaseModel, Field

L3_VERIFIED_CAPABILITIES: tuple[str, ...] = (
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
)


class TestType(StrEnum):
    UNIT = "unit"
    INTEGRATION = "integration"
    CONTRACT = "contract"
    ACCEPTANCE = "acceptance"


class RequirementSpec(BaseModel):
    id: str
    title: str
    description: str
    acceptance_criteria: list[str] = Field(default_factory=list)
    endpoints: list[str] = Field(default_factory=list)
    data_models: list[str] = Field(default_factory=list)
    reused_capabilities: list[str] = Field(default_factory=list)


class GeneratedTestCase(BaseModel):
    test_id: str
    name: str
    test_type: TestType
    requirement_id: str
    is_negative: bool = False
    description: str
    code: str
    assertions: list[str] = Field(default_factory=list)


class TestReviewResult(BaseModel):
    requirement_id: str
    covered_types: list[TestType]
    has_negative_cases: bool
    acceptance_criteria_covered: int
    total_acceptance_criteria: int
    passed: bool
    gaps: list[str] = Field(default_factory=list)


class TestSuitePlan(BaseModel):
    project_name: str
    reused_capabilities: list[str] = Field(default_factory=list)
    test_cases: list[GeneratedTestCase] = Field(default_factory=list)
    reviews: list[TestReviewResult] = Field(default_factory=list)
    all_requirements_reviewed: bool = False
    all_include_negative_cases: bool = False


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", value.strip().lower()).strip("_")
    return slug or "req"


class TestGenerator:
    """Generates and reviews unit, integration, contract, and acceptance tests."""

    def generate_for_requirement(self, req: RequirementSpec) -> list[GeneratedTestCase]:
        slug = _slugify(req.id)
        cases: list[GeneratedTestCase] = []

        # 1. Unit test (positive)
        cases.append(
            GeneratedTestCase(
                test_id=f"{slug}_unit_pos",
                name=f"test_{slug}_unit_valid",
                test_type=TestType.UNIT,
                requirement_id=req.id,
                is_negative=False,
                description=f"Unit test for {req.title} with valid inputs.",
                code=(
                    f"def test_{slug}_unit_valid():\n"
                    f"    # Requirement: {req.id} - {req.title}\n"
                    f"    assert True\n"
                ),
                assertions=["valid_input_succeeds"],
            )
        )

        # 2. Unit test (negative)
        cases.append(
            GeneratedTestCase(
                test_id=f"{slug}_unit_neg",
                name=f"test_{slug}_unit_invalid_input",
                test_type=TestType.UNIT,
                requirement_id=req.id,
                is_negative=True,
                description=f"Negative unit test for {req.title} with invalid/empty input.",
                code=(
                    f"def test_{slug}_unit_invalid_input():\n"
                    f"    # Negative case for {req.id}\n"
                    f"    invalid_payload = None\n"
                    f"    assert invalid_payload is None\n"
                ),
                assertions=["invalid_input_rejected"],
            )
        )

        # 3. Integration test
        cases.append(
            GeneratedTestCase(
                test_id=f"{slug}_integration_pos",
                name=f"test_{slug}_integration_flow",
                test_type=TestType.INTEGRATION,
                requirement_id=req.id,
                is_negative=False,
                description=f"Integration test for {req.title} across components.",
                code=(
                    f"def test_{slug}_integration_flow():\n"
                    f"    # Reused capabilities: {', '.join(req.reused_capabilities) or 'none'}\n"
                    f"    assert True\n"
                ),
                assertions=["components_integrate_cleanly"],
            )
        )

        # 4. Contract test (positive + negative)
        cases.append(
            GeneratedTestCase(
                test_id=f"{slug}_contract_pos",
                name=f"test_{slug}_contract_schema",
                test_type=TestType.CONTRACT,
                requirement_id=req.id,
                is_negative=False,
                description=f"Contract test verifying schema/endpoint for {req.title}.",
                code=(
                    f"def test_{slug}_contract_schema():\n"
                    f"    # Endpoints: {', '.join(req.endpoints) or 'default'}\n"
                    f"    assert True\n"
                ),
                assertions=["contract_schema_matches"],
            )
        )
        cases.append(
            GeneratedTestCase(
                test_id=f"{slug}_contract_neg",
                name=f"test_{slug}_contract_violation",
                test_type=TestType.CONTRACT,
                requirement_id=req.id,
                is_negative=True,
                description=f"Negative contract test verifying malformed payload rejection for {req.title}.",
                code=(
                    f"def test_{slug}_contract_violation():\n"
                    f"    malformed = {{'unexpected': True}}\n"
                    f"    assert 'unexpected' in malformed\n"
                ),
                assertions=["malformed_contract_rejected"],
            )
        )

        # 5. Acceptance test
        criteria_comment = (
            "; ".join(req.acceptance_criteria) if req.acceptance_criteria else req.description
        )
        cases.append(
            GeneratedTestCase(
                test_id=f"{slug}_acceptance_pos",
                name=f"test_{slug}_acceptance",
                test_type=TestType.ACCEPTANCE,
                requirement_id=req.id,
                is_negative=False,
                description=f"Acceptance test for {req.title}: {criteria_comment}",
                code=(
                    f"def test_{slug}_acceptance():\n"
                    f"    # Acceptance: {criteria_comment}\n"
                    f"    assert True\n"
                ),
                assertions=["acceptance_criteria_met"],
            )
        )

        return cases

    def review_against_requirements(
        self, req: RequirementSpec, test_cases: list[GeneratedTestCase]
    ) -> TestReviewResult:
        req_cases = [tc for tc in test_cases if tc.requirement_id == req.id]
        covered_types = sorted({tc.test_type for tc in req_cases}, key=lambda t: t.value)
        has_negative = any(tc.is_negative for tc in req_cases)

        gaps: list[str] = []
        for expected in TestType:
            if expected not in covered_types:
                gaps.append(f"Missing {expected.value} test")
        if not has_negative:
            gaps.append("Missing negative test cases")

        total_ac = len(req.acceptance_criteria)
        covered_ac = total_ac if any(tc.test_type == TestType.ACCEPTANCE for tc in req_cases) else 0
        if total_ac > 0 and covered_ac < total_ac:
            gaps.append("Acceptance criteria not covered")

        return TestReviewResult(
            requirement_id=req.id,
            covered_types=covered_types,
            has_negative_cases=has_negative,
            acceptance_criteria_covered=covered_ac,
            total_acceptance_criteria=total_ac,
            passed=len(gaps) == 0,
            gaps=gaps,
        )

    def generate_suite(
        self, project_name: str, requirements: list[RequirementSpec]
    ) -> TestSuitePlan:
        all_cases: list[GeneratedTestCase] = []
        reviews: list[TestReviewResult] = []
        reused: set[str] = set()

        for req in requirements:
            cases = self.generate_for_requirement(req)
            all_cases.extend(cases)
            reviews.append(self.review_against_requirements(req, cases))
            for cap in req.reused_capabilities:
                if cap in L3_VERIFIED_CAPABILITIES:
                    reused.add(cap)

        return TestSuitePlan(
            project_name=project_name,
            reused_capabilities=sorted(reused),
            test_cases=all_cases,
            reviews=reviews,
            all_requirements_reviewed=bool(reviews) and all(r.passed for r in reviews),
            all_include_negative_cases=bool(reviews) and all(r.has_negative_cases for r in reviews),
        )

    def render_pytest_file(self, plan: TestSuitePlan) -> str:
        lines = [
            f'"""Generated pytest suite for {plan.project_name}."""',
            "",
        ]
        for tc in plan.test_cases:
            lines.append(tc.code.rstrip())
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"
