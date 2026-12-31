"""Unit and FastAPI Control Plane API tests for P10-04 — Product-Pattern Intelligence."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
CONTROL_PLANE_DIR = ROOT / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))

from app.product_pattern_intelligence_routes import (  # noqa: E402
    reset_pattern_intelligence_store,
)

from app.main import app  # noqa: E402
from packages.common_models.pattern_library import (  # noqa: E402
    AdaptationPointSpec,
    ContractSpec,
    DomainEntitySpec,
    IntegrationPointSpec,
    PatternCategory,
    PatternFieldSpec,
    PermissionModelSpec,
    PermissionRuleSpec,
    ProjectAssumption,
    TestEvidenceSpec,
    UIPatternSpec,
    UserJourneySpec,
    UserJourneyStep,
    VerificationStatus,
    WorkflowStateMachineSpec,
    WorkflowTransitionSpec,
)
from packages.common_models.product_pattern_intelligence import (  # noqa: E402
    L3_VERIFIED_CAPABILITIES,
    AdaptPatternRequest,
    ExtractPatternRequest,
    LeakageCategory,
    PatternRecommendationRequest,
    VerifyAdaptationRequest,
)
from workers.intelligence.product_pattern_intelligence import (  # noqa: E402
    PatternIsolationError,
    PatternVerificationError,
    ProductPatternIntelligenceEngine,
    evaluate_pattern_completeness,
    scan_hidden_assumptions,
)


def _sample_extract_request(
    *,
    pattern_id: str = "partner-portal-onboarding",
    summary: str = "Reusable partner portal onboarding for AcmeCorp at https://api.acmecorp.internal",
    auto_sanitize: bool = True,
    extra_secret: str = "",
) -> ExtractPatternRequest:
    return ExtractPatternRequest(
        pattern_id=pattern_id,
        name="Partner Portal Onboarding",
        version="1.0.0",
        category=PatternCategory.MULTI_TENANT_ONBOARDING,
        summary=summary + (f" token={extra_secret}" if extra_secret else ""),
        source_project_id="proj-acmecorp",
        source_project_name="AcmeCorp",
        source_forbidden_terms=["acmecorp", "acme-prod"],
        domain_model=[
            DomainEntitySpec(
                name="PartnerAccount",
                fields=[
                    PatternFieldSpec(name="partner_id", field_type="uuid"),
                    PatternFieldSpec(name="tenant_id", field_type="str"),
                ],
            )
        ],
        user_journeys=[
            UserJourneySpec(
                name="Onboard partner organization",
                actor="partner_admin",
                goal="Activate isolated partner workspace",
                steps=[
                    UserJourneyStep(
                        step_number=1,
                        actor="partner_admin",
                        action="Accept invite from support@acmecorp.com",
                        expected_outcome="Workspace activated",
                        ui_view="PartnerOnboardingWizard",
                    )
                ],
            )
        ],
        contracts=[
            ContractSpec(
                name="ActivatePartner",
                kind="http_api",
                method_or_topic="POST",
                path_or_channel="/api/v1/partners/activate",
            )
        ],
        ui_patterns=[
            UIPatternSpec(
                name="PartnerOnboardingWizard",
                view_type="wizard",
                components=["OrgProfileStep", "RoleSetupStep"],
            )
        ],
        permission_model=PermissionModelSpec(
            roles=["partner_admin", "partner_member"],
            rules=[
                PermissionRuleSpec(
                    role="partner_admin",
                    resource="partner_account",
                    actions=["read", "update"],
                    scope="tenant",
                )
            ],
        ),
        workflow=WorkflowStateMachineSpec(
            name="PartnerOnboardingFlow",
            initial_state="invited",
            terminal_states=["active", "revoked"],
            states=["invited", "verifying", "active", "revoked"],
            transitions=[
                WorkflowTransitionSpec(
                    from_state="invited",
                    to_state="active",
                    trigger="complete_verification",
                )
            ],
        ),
        integration_points=[
            IntegrationPointSpec(
                name="InviteEmail",
                capability_id="resend-python-container-blueprint",
                direction="outbound",
            )
        ],
        tests_and_evidence=[
            TestEvidenceSpec(
                test_id="partner-onboarding-unit",
                kind="unit",
                description="Validates partner state transitions",
                command_or_ref="pytest tests/partner/test_flow.py",
            ),
            TestEvidenceSpec(
                test_id="partner-onboarding-security",
                kind="security",
                description="Ensures cross-tenant partner isolation",
                command_or_ref="pytest tests/partner/test_isolation.py",
            ),
        ],
        adaptation_points=[
            AdaptationPointSpec(
                key="require_mfa",
                description="Require MFA for partner admins",
                param_type="bool",
                default_value=True,
                impact_scope="security",
            )
        ],
        reused_capabilities=["resend-python-container-blueprint"],
        assumptions=[
            ProjectAssumption(
                assumption_id="asm-partner-oidc",
                category="security",
                statement="Target project uses OIDC SSO for partner admins.",
                severity="high",
            )
        ],
        tags=["partner", "onboarding", "multi-tenant"],
        auto_sanitize=auto_sanitize,
    )


def test_builtin_catalog_covers_all_10_domain_patterns_and_l3_capabilities() -> None:
    engine = ProductPatternIntelligenceEngine()
    patterns = engine.list_patterns()
    pattern_ids = {p.pattern_id for p in patterns}

    expected_10 = {
        "multi-tenant-onboarding",
        "approval-workflows",
        "inventory-resource-allocation",
        "case-management",
        "audit-compliance-trails",
        "subscription-billing-lifecycle",
        "ai-assisted-review",
        "search-knowledge-retrieval",
        "scheduling-dispatch",
        "offline-capable-workflows",
    }
    assert expected_10.issubset(pattern_ids)

    reused_across_catalog: set[str] = set()
    for pattern in patterns:
        completeness = evaluate_pattern_completeness(pattern)
        assert completeness.complete, (
            f"{pattern.pattern_id} missing {completeness.missing_dimensions}"
        )
        scan = scan_hidden_assumptions(pattern)
        assert scan.sanitized_ready, f"{pattern.pattern_id} has blocking leakage: {scan.findings}"
        reused_across_catalog.update(pattern.reused_capabilities)

    # All 8 L3-verified ENVIOR capabilities are reused across the domain pattern catalog
    assert set(L3_VERIFIED_CAPABILITIES.keys()).issubset(reused_across_catalog)


def test_hidden_assumption_scanner_detects_leakage_categories() -> None:
    engine = ProductPatternIntelligenceEngine()
    pattern = engine.get_pattern("subscription-billing-lifecycle")
    # Inject synthetic hidden assumptions into a copy
    dirty = pattern.model_copy(deep=True)
    dirty.summary = (
        "Built for AcmeCorp using https://billing.acme.internal, "
        "tenant-prod-99, key sk_live_1234567890abcdef, path C:\\Users\\dev\\billing"
    )
    report = scan_hidden_assumptions(dirty, source_project_terms=["AcmeCorp"])

    assert not report.clean
    assert not report.sanitized_ready
    assert report.blocking_count >= 5
    categories = {f.category for f in report.findings}
    assert LeakageCategory.PROJECT_IDENTIFIER in categories
    assert LeakageCategory.HARDCODED_URL_OR_DOMAIN in categories
    assert LeakageCategory.HARDCODED_SECRET_OR_ENV in categories
    assert LeakageCategory.TENANT_ASSUMPTION in categories


def test_extract_pattern_sanitizes_source_project_assumptions_and_blocks_secrets() -> None:
    engine = ProductPatternIntelligenceEngine()

    # Auto-sanitization removes AcmeCorp, URL, and email into neutral placeholders
    result = engine.extract_pattern_from_project(_sample_extract_request(auto_sanitize=True))
    assert result.registered is True
    assert result.sanitized_replacements >= 3
    assert result.completeness.complete is True
    assert result.leakage_scan.sanitized_ready is True
    assert "acmecorp" not in result.pattern.summary.lower()
    assert "https://" not in result.pattern.summary.lower()

    # Without auto_sanitize, hidden source-project assumptions are blocked
    with pytest.raises(PatternIsolationError):
        engine.extract_pattern_from_project(
            _sample_extract_request(pattern_id="dirty-partner-pattern", auto_sanitize=False)
        )

    # Hardcoded secrets are ALWAYS blocked even when auto_sanitize=True
    with pytest.raises(PatternIsolationError):
        engine.extract_pattern_from_project(
            _sample_extract_request(
                pattern_id="secret-leaking-pattern",
                auto_sanitize=True,
                extra_secret="sk_live_ABCDEF1234567890",
            )
        )


def test_recommend_patterns_ranks_best_domain_match_first() -> None:
    engine = ProductPatternIntelligenceEngine()
    recs = engine.recommend_patterns(
        PatternRecommendationRequest(
            target_project_id="proj-fintech",
            domain_keywords=["billing", "stripe", "subscriptions"],
            required_workflows=["subscription"],
            required_entities=["InvoiceRecord"],
            preferred_capabilities=["stripe-python-api-subsystem"],
            top_k=3,
        )
    )
    assert len(recs) == 3
    assert recs[0].pattern_id == "subscription-billing-lifecycle"
    assert recs[0].relevance_score > recs[1].relevance_score
    assert "stripe-python-api-subsystem" in recs[0].reused_l3_capabilities


def test_cross_project_adaptation_isolation_and_mandatory_verification() -> None:
    engine = ProductPatternIntelligenceEngine()
    engine.extract_pattern_from_project(_sample_extract_request(auto_sanitize=True))

    # Trying to pass source-project terms in target parameters is blocked under strict isolation
    with pytest.raises(PatternIsolationError):
        engine.adapt_pattern_to_project(
            "partner-portal-onboarding",
            AdaptPatternRequest(
                target_project_id="proj-beta",
                target_project_name="Beta Logistics",
                parameters={"project_slug": "acmecorp-clone"},
                strict_isolation=True,
            ),
        )

    # Clean adaptation to a completely different project succeeds, starting UNVERIFIED
    plan = engine.adapt_pattern_to_project(
        "partner-portal-onboarding",
        AdaptPatternRequest(
            target_project_id="proj-beta",
            target_project_name="Beta Logistics",
            parameters={"project_slug": "beta-logistics", "require_mfa": True},
            synthesize_blueprint=True,
        ),
    )
    assert plan.target_project_id == "proj-beta"
    assert plan.leakage_scan.sanitized_ready is True
    assert plan.mandatory_verification_required is True
    assert plan.verification_status == VerificationStatus.UNVERIFIED
    assert plan.production_ready is False
    assert plan.blueprint_id is not None

    # Cross-project test evidence from source project MUST be rejected
    with pytest.raises(PatternVerificationError, match="Cross-project evidence rejected"):
        engine.verify_adapted_pattern(
            plan.adaptation_id,
            VerifyAdaptationRequest(
                target_project_id="proj-beta",
                evidence_project_id="proj-acmecorp",
                evidence=[
                    TestEvidenceSpec(
                        test_id="partner-onboarding-unit",
                        kind="unit",
                        description="Stale source project test",
                        command_or_ref="pytest",
                        passed=True,
                        evidence_hash="sha256:aaa111",
                    )
                ],
                verified_assumptions=[a.assumption_id for a in plan.assumptions_to_verify],
            ),
        )

    # Submitting only unit evidence without security evidence leaves it UNVERIFIED
    partial = engine.verify_adapted_pattern(
        plan.adaptation_id,
        VerifyAdaptationRequest(
            target_project_id="proj-beta",
            evidence_project_id="proj-beta",
            evidence=[
                TestEvidenceSpec(
                    test_id="partner-onboarding-unit",
                    kind="unit",
                    description="Beta unit tests",
                    command_or_ref="pytest tests/unit/test_beta_partner.py",
                    passed=True,
                    evidence_hash="sha256:beta-unit-1",
                )
            ],
            verified_assumptions=[a.assumption_id for a in plan.assumptions_to_verify],
        ),
    )
    assert partial.verification_status == VerificationStatus.UNVERIFIED
    assert partial.production_ready is False
    assert any("security" in b for b in partial.readiness_blockers)

    # Full target-project evidence + assumption sign-off marks it PROJECT_VERIFIED & production_ready
    verified = engine.verify_adapted_pattern(
        plan.adaptation_id,
        VerifyAdaptationRequest(
            target_project_id="proj-beta",
            evidence_project_id="proj-beta",
            evidence=[
                TestEvidenceSpec(
                    test_id="partner-onboarding-unit",
                    kind="unit",
                    description="Beta unit tests",
                    command_or_ref="pytest tests/unit/test_beta_partner.py",
                    passed=True,
                    evidence_hash="sha256:beta-unit-1",
                ),
                TestEvidenceSpec(
                    test_id="partner-onboarding-security",
                    kind="security",
                    description="Beta tenant isolation security tests",
                    command_or_ref="pytest tests/security/test_beta_isolation.py",
                    passed=True,
                    evidence_hash="sha256:beta-sec-2",
                ),
            ],
            verified_assumptions=[a.assumption_id for a in plan.assumptions_to_verify],
        ),
    )
    assert verified.verification_status == VerificationStatus.PROJECT_VERIFIED
    assert verified.production_ready is True
    assert verified.readiness_blockers == []
    assert verified.verified_at is not None

    report = engine.get_intelligence_report()
    assert report.total_adaptations == 1
    assert report.verified_adaptations == 1
    assert report.distinct_target_projects == 1


def test_fastapi_control_plane_pattern_intelligence_routes() -> None:
    reset_pattern_intelligence_store()
    client = TestClient(app)

    # 1. List L3-verified capabilities
    resp_caps = client.get("/api/v1/pattern-intelligence/capabilities/l3")
    assert resp_caps.status_code == 200
    assert "stripe-python-api-subsystem" in resp_caps.json()

    # 2. List built-in domain patterns
    resp_list = client.get("/api/v1/pattern-intelligence/patterns")
    assert resp_list.status_code == 200
    assert len(resp_list.json()) >= 10

    # 3. Recommend patterns for AI review use case
    resp_rec = client.post(
        "/api/v1/pattern-intelligence/recommend",
        json={
            "target_project_id": "proj-medreview",
            "domain_keywords": ["ai", "review", "human-in-the-loop"],
            "preferred_capabilities": ["instructor-api-subsystem"],
            "top_k": 3,
        },
    )
    assert resp_rec.status_code == 200
    recs = resp_rec.json()
    assert recs[0]["pattern_id"] == "ai-assisted-review"

    # 4. Scan pattern assumptions
    resp_scan = client.post(
        "/api/v1/pattern-intelligence/patterns/ai-assisted-review/scan-assumptions",
        json={"source_project_terms": ["legacy-app"]},
    )
    assert resp_scan.status_code == 200
    assert resp_scan.json()["sanitized_ready"] is True

    # 5. Adapt pattern to a target project
    resp_adapt = client.post(
        "/api/v1/pattern-intelligence/patterns/ai-assisted-review/adapt",
        json={
            "target_project_id": "proj-medreview",
            "target_project_name": "MedReview Clinical",
            "parameters": {"min_confidence_threshold": 90, "require_dual_review": True},
        },
    )
    assert resp_adapt.status_code == 201
    adapt_data = resp_adapt.json()
    adaptation_id = adapt_data["adaptation_id"]
    assert adapt_data["production_ready"] is False
    assert adapt_data["verification_status"] == "unverified"

    # 6. Verify adapted pattern in target project
    assumption_ids = [a["assumption_id"] for a in adapt_data["assumptions_to_verify"]]
    resp_verify = client.post(
        f"/api/v1/pattern-intelligence/adaptations/{adaptation_id}/verify",
        json={
            "target_project_id": "proj-medreview",
            "evidence_project_id": "proj-medreview",
            "evidence": [
                {
                    "test_id": "ai-review-schema-validation",
                    "kind": "unit",
                    "description": "MedReview schema validation",
                    "command_or_ref": "pytest tests/test_med_schema.py",
                    "passed": True,
                    "evidence_hash": "sha256:med-1",
                },
                {
                    "test_id": "ai-review-human-gate",
                    "kind": "security",
                    "description": "MedReview human approval gate",
                    "command_or_ref": "pytest tests/test_med_gate.py",
                    "passed": True,
                    "evidence_hash": "sha256:med-2",
                },
            ],
            "verified_assumptions": assumption_ids,
        },
    )
    assert resp_verify.status_code == 200
    assert resp_verify.json()["production_ready"] is True
    assert resp_verify.json()["verification_status"] == "project_verified"

    # 7. Fetch aggregate report
    resp_report = client.get("/api/v1/pattern-intelligence/report")
    assert resp_report.status_code == 200
    report = resp_report.json()
    assert report["total_patterns"] >= 10
    assert report["verified_adaptations"] == 1
