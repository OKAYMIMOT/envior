"""Unit tests for PR 9.3: Capability discovery and architecture plan."""

from packages.envior_integration import (
    ArchitecturePlanner,
    BudgetLimit,
    CapabilityCatalog,
    CapabilityRecord,
    DataClassification,
    ElementDisposition,
    EngineeringRequest,
)


def _sample_request() -> EngineeringRequest:
    return EngineeringRequest(
        request_id="req-9301",
        problem="Build prototype API with structured LLM output and email alerts",
        requirements=["Structured LLM output", "Email notifications"],
        constraints=["Reuse L3 capabilities first"],
        acceptance_criteria=["Unit tests pass"],
        data_classification=DataClassification.PUBLIC,
        allowed_tools=["pytest"],
        budget=BudgetLimit(max_cost_usd=5.0, max_duration_seconds=300),
    )


def _sample_catalog() -> CapabilityCatalog:
    return CapabilityCatalog(
        [
            CapabilityRecord(
                capability_id="instructor-api-subsystem",
                name="Instructor API Subsystem",
                version="1.4.0",
                maturity_level="L3",
                license_id="MIT",
                source_commit="abc1234",
                provenance_uri="https://github.com/jxnl/instructor",
                tags=("llm", "structured-output", "api"),
            ),
            CapabilityRecord(
                capability_id="resend-python-container-blueprint",
                name="Resend Python Container Blueprint",
                version="2.0.0",
                maturity_level="L3",
                license_id="MIT",
                source_commit="def5678",
                provenance_uri="https://github.com/resend/resend-python",
                tags=("email", "notifications"),
            ),
            CapabilityRecord(
                capability_id="legacy-email-adapter",
                name="Legacy Email Adapter",
                version="0.2.0",
                maturity_level="L1",
                license_id="Apache-2.0",
                source_commit="old9999",
                provenance_uri="https://example.com/legacy-email",
                tags=("email",),
                incompatible_with=("instructor-api-subsystem",),
            ),
        ]
    )


def test_plan_identifies_reused_adapted_and_generated_with_evidence() -> None:
    catalog = _sample_catalog()
    planner = ArchitecturePlanner()
    req = _sample_request()

    plan = planner.build_plan(
        request=req,
        required_components=[
            {"name": "Structured Output API", "tags": ["llm", "api"]},
            {"name": "Email Notifier", "tags": ["email"], "prefer_adapt": True},
            {"name": "Custom Domain Scorer", "tags": ["scoring-xyz"]},
        ],
        catalog=catalog,
        min_maturity="L2",
    )

    assert plan.request_id == req.request_id
    assert plan.problem == req.problem
    assert len(plan.reused_elements) == 1
    assert len(plan.adapted_elements) == 1
    assert len(plan.generated_elements) == 1

    reused = plan.reused_elements[0]
    assert reused.capability_id == "instructor-api-subsystem"
    assert reused.license_id == "MIT"
    assert reused.source_commit == "abc1234"
    assert reused.provenance_uri == "https://github.com/jxnl/instructor"
    assert "maturity:L3" in reused.evidence

    adapted = plan.adapted_elements[0]
    assert adapted.disposition == ElementDisposition.ADAPTED
    assert adapted.capability_id == "resend-python-container-blueprint"
    assert "license:MIT" in adapted.evidence

    generated = plan.generated_elements[0]
    assert generated.disposition == ElementDisposition.GENERATED
    assert generated.capability_id is None
    assert "no_matching_catalog_capability" in generated.evidence

    assert not plan.has_incompatibilities
    assert len(plan.compatibility_findings) == 1
    assert plan.compatibility_findings[0].compatible is True


def test_plan_records_incompatibility_findings() -> None:
    catalog = CapabilityCatalog(
        [
            CapabilityRecord(
                capability_id="instructor-api-subsystem",
                name="Instructor API",
                version="1.4.0",
                maturity_level="L3",
                license_id="MIT",
                source_commit="abc1234",
                provenance_uri="https://github.com/jxnl/instructor",
                tags=("llm",),
            ),
            CapabilityRecord(
                capability_id="legacy-email-adapter",
                name="Legacy Email",
                version="0.2.0",
                maturity_level="L1",
                license_id="Apache-2.0",
                source_commit="old9999",
                provenance_uri="https://example.com/legacy-email",
                tags=("email",),
                incompatible_with=("instructor-api-subsystem",),
            ),
        ]
    )
    planner = ArchitecturePlanner()
    plan = planner.build_plan(
        request=_sample_request(),
        required_components=[
            {"name": "LLM", "tags": ["llm"]},
            {"name": "Email", "tags": ["email"]},
        ],
        catalog=catalog,
    )

    assert plan.has_incompatibilities is True
    assert len(plan.compatibility_findings) == 1
    assert plan.compatibility_findings[0].compatible is False
    assert "compat:" in plan.compatibility_findings[0].evidence_ref
