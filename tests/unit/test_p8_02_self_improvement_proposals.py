"""Unit and API tests for P8-02 — Self-improvement proposal and prioritization engine."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from packages.common_models.self_improvement_proposals import (
    ApprovalGate,
    ApprovalRecord,
    ApprovalStatus,
    CandidateIntervention,
    HumanApprovalPolicy,
    MetricTarget,
    ProposalGenerationRequest,
    ProtectedControlCategory,
)
from packages.common_models.self_improvement_signals import (
    ConfidenceEstimate,
    ConfidenceLevel,
    DetectionRequest,
    EffortEstimate,
    EffortSize,
    EstimateBreakdown,
    EvidenceSourceSystem,
    ImpactEstimate,
    ImprovementProposal,
    MeasuredEvidence,
    RiskEstimate,
    SeverityLevel,
    SignalCategory,
    SignalObservation,
)
from workers.intelligence.self_improvement_proposal_engine import (
    ProposalEngineRegistry,
    SelfImprovementProposalEngine,
    detect_protected_controls,
)
from workers.intelligence.self_improvement_signal_detector import (
    SelfImprovementSignalDetector,
)

# Ensure apps/control-plane is importable for FastAPI route tests
_CONTROL_PLANE_DIR = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
if _CONTROL_PLANE_DIR not in sys.path:
    sys.path.insert(0, _CONTROL_PLANE_DIR)

from app.self_improvement_proposal_routes import (  # noqa: E402
    reset_proposal_engine_registry,
)
from app.self_improvement_proposal_routes import (  # noqa: E402
    router as proposal_router,
)


def _make_proposal(
    *,
    proposal_id: str = "prop-001",
    cluster_id: str = "cluster-001",
    category: SignalCategory = SignalCategory.LOW_RETRIEVAL_PRECISION,
    title: str = "Low retrieval precision in context pack builder",
    components: list[str] | None = None,
    metric_name: str = "retrieval_precision",
    observed_value: float = 0.52,
    threshold_value: float = 0.70,
    unit: str = "ratio",
    impact_score: float = 0.75,
    confidence_score: float = 0.85,
    risk_score: float = 0.25,
    risk_level: SeverityLevel = SeverityLevel.LOW,
    protected_path_touched: bool = False,
    effort_score: float = 0.30,
    effort_size: EffortSize = EffortSize.S,
) -> ImprovementProposal:
    affected = components or ["workers/intelligence/context_pack_builder.py"]
    evidence = MeasuredEvidence(
        evidence_id=f"ev-{proposal_id}",
        source_system=EvidenceSourceSystem.CONTEXT_PACK_RETRIEVAL,
        metric_name=metric_name,
        observed_value=observed_value,
        threshold_value=threshold_value,
        unit=unit,
        sample_size=25,
        summary=f"{metric_name}={observed_value} breached {threshold_value}",
    )
    estimates = EstimateBreakdown(
        impact=ImpactEstimate(
            score=impact_score,
            level=SeverityLevel.HIGH if impact_score >= 0.6 else SeverityLevel.MEDIUM,
            rationale="Measured benchmark impact.",
        ),
        confidence=ConfidenceEstimate(
            score=confidence_score,
            level=ConfidenceLevel.HIGH if confidence_score >= 0.75 else ConfidenceLevel.MEDIUM,
            sample_size=25,
            evidence_count=1,
            rationale="Consistent across 25 samples.",
        ),
        risk=RiskEstimate(
            score=risk_score,
            level=risk_level,
            protected_path_touched=protected_path_touched,
            rationale="Estimated regression risk.",
        ),
        effort=EffortEstimate(
            score=effort_score,
            size=effort_size,
            estimated_hours=6.0,
            rationale="Bounded engineering effort.",
        ),
        priority_score=0.72,
    )
    return ImprovementProposal(
        proposal_id=proposal_id,
        cluster_id=cluster_id,
        category=category,
        title=title,
        problem_statement=f"Detected {category.value} in {affected[0]}.",
        recommended_focus="Tighten ranking weights and add unit regression coverage.",
        affected_components=affected,
        evidence_links=[evidence],
        estimates=estimates,
    )


def test_metric_target_validates_direction_and_delta() -> None:
    """MetricTarget requires target_value to improve on baseline_value in the stated direction."""
    valid_inc = MetricTarget(
        metric_name="retrieval_precision",
        baseline_value=0.55,
        target_value=0.75,
        unit="ratio",
        direction="increase",
        minimum_improvement_delta=0.20,
        measurement_source="context_pack_retrieval",
    )
    assert valid_inc.target_value > valid_inc.baseline_value

    with pytest.raises(ValidationError):
        MetricTarget(
            metric_name="retrieval_precision",
            baseline_value=0.75,
            target_value=0.70,
            unit="ratio",
            direction="increase",
            minimum_improvement_delta=0.05,
            measurement_source="context_pack_retrieval",
        )

    with pytest.raises(ValidationError):
        MetricTarget(
            metric_name="repair_rework_rate",
            baseline_value=0.30,
            target_value=0.35,
            unit="ratio",
            direction="decrease",
            minimum_improvement_delta=0.05,
            measurement_source="task_ledger",
        )


def test_rejected_intervention_requires_reason() -> None:
    """Rejected candidate interventions must document why they were rejected."""
    with pytest.raises(ValidationError):
        CandidateIntervention(
            intervention_id="intv-bad",
            title="Rewrite everything",
            description="Full rewrite.",
            selected=False,
            rejection_reason="",
            estimated_effort=EffortSize.XL,
            estimated_risk=SeverityLevel.CRITICAL,
            expected_impact_score=0.5,
        )


def test_approval_gate_forbids_auto_approve_for_protected_controls() -> None:
    """Protected-control gates can never be auto-approved or executed without review."""
    with pytest.raises(ValidationError):
        ApprovalGate(
            requires_human_approval=True,
            required_approvals=2,
            status=ApprovalStatus.AUTO_APPROVED,
            protected_control_review_required=True,
            can_execute=True,
        )

    with pytest.raises(ValidationError):
        ApprovalGate(
            requires_human_approval=True,
            required_approvals=1,
            status=ApprovalStatus.PENDING_REVIEW,
            can_execute=True,
        )


def test_end_to_end_p8_01_detector_to_p8_02_proposal_engine_all_8_categories() -> None:
    """All 8 P8-01 weakness categories produce complete, valid P8-02 bounded work packages."""
    observations = [
        SignalObservation(
            observation_id="obs-1",
            category=SignalCategory.REPEATED_FAILED_TASKS,
            component="workers/foundry/task_runner.py",
            title="Repeated build failures on schema export",
            source_system=EvidenceSourceSystem.TASK_LEDGER,
            metric_name="failed_task_count",
            observed_value=6.0,
            unit="count",
            sample_size=20,
        ),
        SignalObservation(
            observation_id="obs-2",
            category=SignalCategory.HIGH_REPAIR_REWORK_RATE,
            component="workers/foundry/repair_loop.py",
            title="High repair loop rework rate",
            source_system=EvidenceSourceSystem.ENGINEERING_BENCHMARK,
            metric_name="repair_rework_rate",
            observed_value=0.42,
            unit="ratio",
            sample_size=30,
        ),
        SignalObservation(
            observation_id="obs-3",
            category=SignalCategory.LOW_RETRIEVAL_PRECISION,
            component="workers/intelligence/context_pack_builder.py",
            title="Low retrieval precision on Python symbols",
            source_system=EvidenceSourceSystem.CONTEXT_PACK_RETRIEVAL,
            metric_name="retrieval_precision",
            observed_value=0.51,
            unit="ratio",
            sample_size=40,
        ),
        SignalObservation(
            observation_id="obs-4",
            category=SignalCategory.EXPENSIVE_MODEL_ROUTING,
            component="workers/intelligence/adaptive_router_tuning.py",
            title="Expensive model routing on simple tasks",
            source_system=EvidenceSourceSystem.COST_TELEMETRY,
            metric_name="cost_multiplier",
            observed_value=2.1,
            unit="multiplier",
            sample_size=50,
        ),
        SignalObservation(
            observation_id="obs-5",
            category=SignalCategory.UI_TASK_ABANDONMENT,
            component="apps/dashboard/project_wizard.tsx",
            title="UI task abandonment on step 2",
            source_system=EvidenceSourceSystem.UX_TELEMETRY,
            metric_name="abandonment_rate",
            observed_value=0.34,
            unit="ratio",
            sample_size=60,
        ),
        SignalObservation(
            observation_id="obs-6",
            category=SignalCategory.VERIFIER_FALSE_POSITIVE_NEGATIVE,
            component="workers/verification/claim_verifier.py",
            title="Verifier false negatives on contract checks",
            source_system=EvidenceSourceSystem.VERIFICATION_CENTER,
            metric_name="verifier_error_rate",
            observed_value=0.12,
            unit="ratio",
            sample_size=35,
        ),
        SignalObservation(
            observation_id="obs-7",
            category=SignalCategory.PRODUCTION_INCIDENT,
            component="apps/control-plane/app/webhook_worker.py",
            title="Production timeout spike in webhook worker",
            source_system=EvidenceSourceSystem.PRODUCTION_MONITORING,
            metric_name="incident_count",
            observed_value=2.0,
            unit="count",
            sample_size=10,
            severity_hint=SeverityLevel.HIGH,
        ),
        SignalObservation(
            observation_id="obs-8",
            category=SignalCategory.USER_FEEDBACK,
            component="packages/envior_cli/status_formatter.py",
            title="Low user satisfaction on CLI status output",
            source_system=EvidenceSourceSystem.USER_FEEDBACK_CHANNEL,
            metric_name="satisfaction_score",
            observed_value=2.3,
            unit="score_5",
            sample_size=18,
        ),
    ]

    detection_report = SelfImprovementSignalDetector().detect(
        DetectionRequest(run_label="e2e-p8-02", observations=observations)
    )
    assert len(detection_report.proposals) == 8

    engine = SelfImprovementProposalEngine()
    result = engine.generate(
        ProposalGenerationRequest(
            run_label="e2e-p8-02",
            detection_report=detection_report,
        )
    )

    assert result.total_packages == 8
    assert [pkg.priority_rank for pkg in result.work_packages] == list(range(1, 9))
    assert len(result.reused_l3_capabilities) == 8

    for pkg in result.work_packages:
        assert pkg.root_cause_analysis.primary_cause
        assert pkg.root_cause_analysis.evidence_ids
        assert pkg.selected_intervention.selected is True
        assert len(pkg.rejected_alternatives) >= 2
        assert all(not alt.selected and alt.rejection_reason for alt in pkg.rejected_alternatives)
        assert pkg.expected_outcome.baseline_value != pkg.expected_outcome.target_value
        assert pkg.regression_risk.guardrail_metrics
        assert pkg.rollback_plan.steps
        assert pkg.dependencies

    verifier_pkg = next(
        p
        for p in result.work_packages
        if p.category == SignalCategory.VERIFIER_FALSE_POSITIVE_NEGATIVE
    )
    assert verifier_pkg.regression_risk.touches_protected_control is True
    assert (
        ProtectedControlCategory.VERIFICATION_GATE
        in verifier_pkg.regression_risk.protected_controls_touched
    )
    assert verifier_pkg.approval_gate.status == ApprovalStatus.BLOCKED_PROTECTED_CONTROL
    assert verifier_pkg.approval_gate.can_execute is False


def test_prioritization_ranks_high_value_low_risk_above_low_value_high_risk() -> None:
    """Prioritization engine ranks high-impact, low-risk, small-effort packages first."""
    high_priority = _make_proposal(
        proposal_id="prop-fast-win",
        impact_score=0.90,
        confidence_score=0.95,
        risk_score=0.15,
        risk_level=SeverityLevel.LOW,
        effort_score=0.20,
        effort_size=EffortSize.S,
    )
    low_priority = _make_proposal(
        proposal_id="prop-risky-heavy",
        impact_score=0.35,
        confidence_score=0.40,
        risk_score=0.80,
        risk_level=SeverityLevel.HIGH,
        effort_score=0.85,
        effort_size=EffortSize.XL,
    )

    result = SelfImprovementProposalEngine().generate(
        ProposalGenerationRequest(
            run_label="ranking-test",
            proposals=[low_priority, high_priority],
        )
    )

    assert result.work_packages[0].source_proposal_id == "prop-fast-win"
    assert result.work_packages[0].priority_rank == 1
    assert result.work_packages[1].source_proposal_id == "prop-risky-heavy"
    assert result.work_packages[1].priority_rank == 2
    assert result.work_packages[0].priority_score > result.work_packages[1].priority_score


def test_high_risk_and_protected_control_approval_enforcement() -> None:
    """High-risk and protected-control packages cannot execute until explicit reviews pass."""
    high_risk_prop = _make_proposal(
        proposal_id="prop-high-risk",
        components=["workers/foundry/composer.py"],
        risk_score=0.72,
        risk_level=SeverityLevel.HIGH,
    )
    protected_prop = _make_proposal(
        proposal_id="prop-protected-auth",
        components=["apps/control-plane/app/auth_rbac.py"],
        risk_score=0.25,
        risk_level=SeverityLevel.LOW,
    )
    low_risk_prop = _make_proposal(
        proposal_id="prop-low-risk",
        components=["workers/intelligence/context_pack_builder.py"],
        risk_score=0.20,
        risk_level=SeverityLevel.LOW,
        effort_size=EffortSize.S,
    )

    registry = ProposalEngineRegistry()
    plan = registry.generate_and_store(
        ProposalGenerationRequest(
            run_label="gate-test",
            proposals=[high_risk_prop, protected_prop, low_risk_prop],
            approval_policy=HumanApprovalPolicy(
                high_risk_threshold=0.60,
                min_approvers_for_high_risk=1,
                min_approvers_for_protected_control=2,
                allow_auto_approve_low_risk=True,
            ),
        )
    )

    by_source = {pkg.source_proposal_id: pkg for pkg in plan.work_packages}

    # 1. Low-risk non-protected small-effort package is auto-approved
    low_pkg = by_source["prop-low-risk"]
    assert low_pkg.approval_gate.status == ApprovalStatus.AUTO_APPROVED
    assert low_pkg.approval_gate.can_execute is True
    assert registry.assert_executable(low_pkg.package_id).package_id == low_pkg.package_id

    # 2. High-risk package is blocked until 1 human approval
    hr_pkg = by_source["prop-high-risk"]
    assert hr_pkg.approval_gate.requires_human_approval is True
    assert hr_pkg.approval_gate.status == ApprovalStatus.PENDING_REVIEW
    assert hr_pkg.approval_gate.can_execute is False
    with pytest.raises(PermissionError):
        registry.assert_executable(hr_pkg.package_id)

    approved_hr = registry.record_approval(
        hr_pkg.package_id,
        ApprovalRecord(
            reviewer_id="alice-eng",
            decision="approved",
            rationale="Verified blast radius and rollback steps.",
        ),
    )
    assert approved_hr.approval_gate.status == ApprovalStatus.APPROVED
    assert approved_hr.approval_gate.can_execute is True

    # 3. Protected-control package requires 2 reviewers with reviewed_protected_controls=True
    prot_pkg = by_source["prop-protected-auth"]
    assert prot_pkg.regression_risk.touches_protected_control is True
    assert (
        ProtectedControlCategory.AUTHENTICATION_RBAC
        in prot_pkg.regression_risk.protected_controls_touched
    )
    assert prot_pkg.approval_gate.status == ApprovalStatus.BLOCKED_PROTECTED_CONTROL
    assert prot_pkg.approval_gate.required_approvals == 2
    with pytest.raises(PermissionError):
        registry.assert_executable(prot_pkg.package_id)

    # Missing reviewed_protected_controls=True must be rejected
    with pytest.raises(ValueError, match="reviewed_protected_controls"):
        registry.record_approval(
            prot_pkg.package_id,
            ApprovalRecord(
                reviewer_id="bob-sec",
                decision="approved",
                rationale="Looks fine.",
                reviewed_protected_controls=False,
            ),
        )

    # First valid protected-control approval still keeps it blocked (1/2)
    after_first = registry.record_approval(
        prot_pkg.package_id,
        ApprovalRecord(
            reviewer_id="bob-sec",
            decision="approved",
            rationale="Reviewed RBAC invariants.",
            reviewed_protected_controls=True,
        ),
    )
    assert after_first.approval_gate.can_execute is False
    assert after_first.approval_gate.status == ApprovalStatus.BLOCKED_PROTECTED_CONTROL

    # Duplicate reviewer is rejected
    with pytest.raises(ValueError, match="already submitted"):
        registry.record_approval(
            prot_pkg.package_id,
            ApprovalRecord(
                reviewer_id="bob-sec",
                decision="approved",
                rationale="Second attempt.",
                reviewed_protected_controls=True,
            ),
        )

    # Second distinct reviewer unlocks execution (2/2)
    after_second = registry.record_approval(
        prot_pkg.package_id,
        ApprovalRecord(
            reviewer_id="carol-lead",
            decision="approved",
            rationale="Independent security sign-off.",
            reviewed_protected_controls=True,
        ),
    )
    assert after_second.approval_gate.status == ApprovalStatus.APPROVED
    assert after_second.approval_gate.can_execute is True
    assert registry.assert_executable(prot_pkg.package_id).package_id == prot_pkg.package_id


def test_detect_protected_controls_matches_all_sensitive_surfaces() -> None:
    """Protected control detector identifies auth, sandbox, verifier, routing, migrations, main.py."""
    controls = detect_protected_controls(
        [
            "apps/control-plane/app/auth.py",
            "workers/intelligence/model_routing.py",
            "apps/control-plane/app/main.py",
            "db/migrations/001_init.sql",
        ]
    )
    assert ProtectedControlCategory.AUTHENTICATION_RBAC in controls
    assert ProtectedControlCategory.MODEL_ROUTING_POLICY in controls
    assert ProtectedControlCategory.CONTROL_PLANE_ENTRYPOINT in controls
    assert ProtectedControlCategory.DATABASE_MIGRATIONS in controls


def test_control_plane_proposal_api_routes() -> None:
    """FastAPI P8-02 routes support generation, inspection, approval, and execution checks."""
    reset_proposal_engine_registry()
    app = FastAPI()
    app.include_router(proposal_router)
    client = TestClient(app)

    caps_resp = client.get("/api/v1/self-improvement/proposals/capabilities/l3")
    assert caps_resp.status_code == 200
    assert "instructor-data-models" in caps_resp.json()

    protected_prop = _make_proposal(
        proposal_id="api-prop-1",
        components=["workers/intelligence/model_routing.py"],
        risk_score=0.70,
        risk_level=SeverityLevel.HIGH,
    )
    gen_resp = client.post(
        "/api/v1/self-improvement/proposals/generate",
        json={
            "run_label": "api-test",
            "proposals": [protected_prop.model_dump(mode="json")],
            "approval_policy": {
                "min_approvers_for_protected_control": 1,
            },
        },
    )
    assert gen_resp.status_code == 201
    plan = gen_resp.json()
    plan_id = plan["plan_id"]
    pkg_id = plan["work_packages"][0]["package_id"]

    assert client.get(f"/api/v1/self-improvement/proposals/plans/{plan_id}").status_code == 200
    assert client.get("/api/v1/self-improvement/proposals/plans/missing").status_code == 404

    list_resp = client.get("/api/v1/self-improvement/proposals/packages?protected_only=true")
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1

    # Execution check must return 403 while blocked
    blocked_resp = client.get(
        f"/api/v1/self-improvement/proposals/packages/{pkg_id}/execution-check"
    )
    assert blocked_resp.status_code == 403

    # Approving without reviewed_protected_controls returns 422
    bad_approve = client.post(
        f"/api/v1/self-improvement/proposals/packages/{pkg_id}/approve",
        json={
            "reviewer_id": "sec-reviewer",
            "decision": "approved",
            "rationale": "Forgot flag",
            "reviewed_protected_controls": False,
        },
    )
    assert bad_approve.status_code == 422

    # Valid protected-control approval unlocks execution
    good_approve = client.post(
        f"/api/v1/self-improvement/proposals/packages/{pkg_id}/approve",
        json={
            "reviewer_id": "sec-reviewer",
            "decision": "approved",
            "rationale": "Verified model routing policy invariants.",
            "reviewed_protected_controls": True,
        },
    )
    assert good_approve.status_code == 200
    assert good_approve.json()["approval_gate"]["can_execute"] is True

    ok_resp = client.get(
        f"/api/v1/self-improvement/proposals/packages/{pkg_id}/execution-check"
    )
    assert ok_resp.status_code == 200
    assert ok_resp.json()["can_execute"] is True
