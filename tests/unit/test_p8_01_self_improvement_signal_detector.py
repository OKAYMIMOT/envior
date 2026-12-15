"""Unit and API tests for P8-01 Self-Improvement Signal Detector."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from packages.common_models.self_improvement_signals import (
    L3_VERIFIED_CAPABILITIES,
    DetectionRequest,
    EvidenceSourceSystem,
    ImprovementProposal,
    ImprovementSignal,
    ReadOnlySafetyAudit,
    SeverityLevel,
    SignalCategory,
    SignalObservation,
    SignalThresholds,
)
from workers.intelligence.self_improvement_signal_detector import (
    SelfImprovementSignalDetector,
)

# Ensure apps/control-plane is importable for FastAPI TestClient
_CONTROL_PLANE_DIR = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
if _CONTROL_PLANE_DIR not in sys.path:
    sys.path.insert(0, _CONTROL_PLANE_DIR)

from app.self_improvement_signal_routes import (  # noqa: E402
    reset_signal_detector_registry,
)

from app.main import app  # noqa: E402


def _all_eight_signal_observations() -> list[SignalObservation]:
    """Build one breaching observation for each of the 8 required P8-01 signals."""
    return [
        SignalObservation(
            observation_id="obs-1",
            category=SignalCategory.REPEATED_FAILED_TASKS,
            component="workers/foundry/composer.py",
            symptom_key="adapter_import_timeout",
            title="Repeated task failures during adapter composition",
            source_system=EvidenceSourceSystem.TASK_LEDGER,
            metric_name="consecutive_task_failures",
            observed_value=5.0,
            unit="count",
            sample_size=12,
            artifact_ref="run-ledger-101",
        ),
        SignalObservation(
            observation_id="obs-2",
            category=SignalCategory.HIGH_REPAIR_REWORK_RATE,
            component="workers/intelligence/engineering_task_benchmark.py",
            symptom_key="high_lint_repair_loops",
            title="High repair/rework rate on Python PR builds",
            source_system=EvidenceSourceSystem.ENGINEERING_BENCHMARK,
            metric_name="repair_rework_rate",
            observed_value=0.42,
            unit="ratio",
            sample_size=40,
            artifact_ref="bench-202",
        ),
        SignalObservation(
            observation_id="obs-3",
            category=SignalCategory.LOW_RETRIEVAL_PRECISION,
            component="workers/intelligence/context_pack_builder.py",
            symptom_key="noisy_symbol_retrieval",
            title="Low retrieval precision for multi-module context packs",
            source_system=EvidenceSourceSystem.CONTEXT_PACK_RETRIEVAL,
            metric_name="retrieval_precision",
            observed_value=0.48,
            unit="ratio",
            sample_size=35,
            artifact_ref="pack-303",
        ),
        SignalObservation(
            observation_id="obs-4",
            category=SignalCategory.EXPENSIVE_MODEL_ROUTING,
            component="workers/intelligence/adaptive_router.py",
            symptom_key="over_escalation_premium_tier",
            title="Expensive model routing on routine lint tasks",
            source_system=EvidenceSourceSystem.ADAPTIVE_MODEL_ROUTER,
            metric_name="model_cost_multiplier",
            observed_value=2.4,
            unit="multiplier",
            sample_size=60,
            artifact_ref="cost-404",
        ),
        SignalObservation(
            observation_id="obs-5",
            category=SignalCategory.UI_TASK_ABANDONMENT,
            component="apps/dashboard/src/views/architecture_sandbox.tsx",
            symptom_key="sandbox_checkout_dropoff",
            title="Elevated UI task abandonment in Architecture Sandbox",
            source_system=EvidenceSourceSystem.UX_TELEMETRY,
            metric_name="ui_abandonment_rate",
            observed_value=0.36,
            unit="ratio",
            sample_size=85,
            artifact_ref="ux-505",
        ),
        SignalObservation(
            observation_id="obs-6",
            category=SignalCategory.VERIFIER_FALSE_POSITIVE_NEGATIVE,
            component="workers/verification/verification_center.py",
            symptom_key="flaky_false_positive_gate",
            title="Verifier false positives blocking clean builds",
            source_system=EvidenceSourceSystem.VERIFICATION_CENTER,
            metric_name="verifier_false_positive_rate",
            observed_value=0.14,
            unit="ratio",
            sample_size=50,
            artifact_ref="verif-606",
            metadata={"error_type": "false_positive"},
        ),
        SignalObservation(
            observation_id="obs-7",
            category=SignalCategory.PRODUCTION_INCIDENT,
            component="apps/control-plane/app/auth.py",
            symptom_key="token_refresh_500_spike",
            title="Production 500 spike during token refresh",
            source_system=EvidenceSourceSystem.PRODUCTION_MONITORING,
            metric_name="incident_count",
            observed_value=2.0,
            unit="count",
            sample_size=150,
            artifact_ref="inc-707",
            severity_hint=SeverityLevel.CRITICAL,
        ),
        SignalObservation(
            observation_id="obs-8",
            category=SignalCategory.USER_FEEDBACK,
            component="apps/dashboard/src/views/foundry_home.tsx",
            symptom_key="confusing_readiness_badges",
            title="Users report readiness explanations are hard to interpret",
            source_system=EvidenceSourceSystem.USER_FEEDBACK_CHANNEL,
            metric_name="user_satisfaction_score",
            observed_value=2.1,
            unit="score_1_to_5",
            sample_size=28,
            artifact_ref="fb-808",
        ),
    ]


def test_detects_all_eight_signal_categories_with_measured_evidence() -> None:
    """All 8 required P8-01 signal categories are detected and backed by evidence."""
    detector = SelfImprovementSignalDetector()
    report = detector.detect(
        DetectionRequest(
            run_label="all-8-signals",
            observations=_all_eight_signal_observations(),
        )
    )

    assert report.total_observations_ingested == 8
    assert report.signals_detected_count == 8
    assert report.clusters_count == 8
    assert report.duplicates_collapsed_count == 0

    detected_categories = {sig.category for sig in report.signals}
    assert detected_categories == set(SignalCategory)

    for proposal in report.proposals:
        assert len(proposal.evidence_links) >= 1
        assert proposal.code_changes_made is False
        ev = proposal.evidence_links[0]
        assert ev.evidence_id.startswith("ev-")
        assert ev.artifact_ref is not None
        assert ev.sample_size >= 1


def test_healthy_observations_do_not_trigger_false_signals() -> None:
    """Observations within healthy thresholds produce zero signals."""
    detector = SelfImprovementSignalDetector()
    healthy = [
        SignalObservation(
            observation_id="ok-1",
            category=SignalCategory.REPEATED_FAILED_TASKS,
            component="workers/foundry/composer.py",
            title="Single transient failure",
            source_system=EvidenceSourceSystem.TASK_LEDGER,
            metric_name="consecutive_task_failures",
            observed_value=1.0,
            unit="count",
            sample_size=20,
        ),
        SignalObservation(
            observation_id="ok-2",
            category=SignalCategory.LOW_RETRIEVAL_PRECISION,
            component="workers/intelligence/context_pack_builder.py",
            title="Strong retrieval precision",
            source_system=EvidenceSourceSystem.CONTEXT_PACK_RETRIEVAL,
            metric_name="retrieval_precision",
            observed_value=0.91,
            unit="ratio",
            sample_size=50,
        ),
        SignalObservation(
            observation_id="ok-3",
            category=SignalCategory.USER_FEEDBACK,
            component="apps/dashboard/src/views/foundry_home.tsx",
            title="Positive user satisfaction",
            source_system=EvidenceSourceSystem.USER_FEEDBACK_CHANNEL,
            metric_name="user_satisfaction_score",
            observed_value=4.6,
            unit="score_1_to_5",
            sample_size=30,
        ),
        SignalObservation(
            observation_id="ok-4",
            category=SignalCategory.PRODUCTION_INCIDENT,
            component="apps/control-plane/app/health.py",
            title="Low severity informational blip",
            source_system=EvidenceSourceSystem.PRODUCTION_MONITORING,
            metric_name="incident_count",
            observed_value=1.0,
            severity_hint=SeverityLevel.LOW,
        ),
    ]

    report = detector.detect(
        DetectionRequest(run_label="healthy-run", observations=healthy)
    )
    assert report.signals_detected_count == 0
    assert report.clusters_count == 0
    assert report.proposals == []


def test_duplicate_proposals_are_clustered_by_symptom_and_similarity() -> None:
    """Duplicate signals collapse into one cluster with merged measured evidence."""
    detector = SelfImprovementSignalDetector()
    observations = [
        # Two exact symptom_key duplicates
        SignalObservation(
            observation_id="dup-1",
            category=SignalCategory.LOW_RETRIEVAL_PRECISION,
            component="workers/intelligence/context_pack_builder.py",
            symptom_key="noisy_symbol_retrieval",
            title="Low retrieval precision for symbol graph lookup",
            source_system=EvidenceSourceSystem.CONTEXT_PACK_RETRIEVAL,
            metric_name="retrieval_precision",
            observed_value=0.52,
            sample_size=25,
            artifact_ref="pack-1",
        ),
        SignalObservation(
            observation_id="dup-2",
            category=SignalCategory.LOW_RETRIEVAL_PRECISION,
            component="workers/intelligence/context_pack_builder.py",
            symptom_key="noisy_symbol_retrieval",
            title="Low retrieval precision for symbol graph lookup (repeat)",
            source_system=EvidenceSourceSystem.ENGINEERING_BENCHMARK,
            metric_name="retrieval_precision",
            observed_value=0.49,
            sample_size=30,
            artifact_ref="bench-2",
        ),
        # Third observation without symptom_key, clustered via token Jaccard similarity
        SignalObservation(
            observation_id="dup-3",
            category=SignalCategory.LOW_RETRIEVAL_PRECISION,
            component="workers/intelligence/context_pack_builder.py",
            symptom_key="",
            title="Low retrieval precision for symbol graph lookup in context packs",
            source_system=EvidenceSourceSystem.CONTEXT_PACK_RETRIEVAL,
            metric_name="retrieval_precision",
            observed_value=0.50,
            sample_size=15,
            artifact_ref="pack-3",
        ),
        # Distinct symptom on same component stays in separate cluster
        SignalObservation(
            observation_id="distinct-1",
            category=SignalCategory.LOW_RETRIEVAL_PRECISION,
            component="workers/intelligence/context_pack_builder.py",
            symptom_key="stale_memory_embeddings",
            title="Stale embeddings returning outdated architecture decisions",
            source_system=EvidenceSourceSystem.CONTEXT_PACK_RETRIEVAL,
            metric_name="memory_precision",
            observed_value=0.40,
            sample_size=20,
            artifact_ref="pack-4",
        ),
    ]

    report = detector.detect(
        DetectionRequest(
            run_label="clustering-test",
            observations=observations,
            thresholds=SignalThresholds(cluster_similarity_threshold=0.35),
        )
    )

    assert report.signals_detected_count == 4
    assert report.clusters_count == 2
    assert report.duplicates_collapsed_count == 2

    largest_cluster = max(report.clusters, key=lambda c: len(c.member_signal_ids))
    assert len(largest_cluster.member_signal_ids) == 3
    assert largest_cluster.duplicate_count == 2
    assert len(largest_cluster.evidence_links) == 3
    assert largest_cluster.representative_proposal.estimates.confidence.sample_size == 70


def test_estimates_impact_confidence_risk_and_effort_with_protected_path_risk() -> None:
    """Protected paths receive higher risk/effort and all four estimates are populated."""
    detector = SelfImprovementSignalDetector()
    observations = [
        SignalObservation(
            observation_id="prot-1",
            category=SignalCategory.PRODUCTION_INCIDENT,
            component="apps/control-plane/app/auth.py",
            symptom_key="jwt_validation_crash",
            title="Auth JWT validation crash in production",
            source_system=EvidenceSourceSystem.PRODUCTION_MONITORING,
            metric_name="incident_count",
            observed_value=3.0,
            sample_size=200,
            artifact_ref="inc-99",
            severity_hint=SeverityLevel.CRITICAL,
        ),
        SignalObservation(
            observation_id="nonprot-1",
            category=SignalCategory.USER_FEEDBACK,
            component="apps/dashboard/src/views/tooltip.tsx",
            symptom_key="tooltip_alignment",
            title="Tooltip obscures button on narrow screens",
            source_system=EvidenceSourceSystem.USER_FEEDBACK_CHANNEL,
            metric_name="user_satisfaction_score",
            observed_value=2.8,
            sample_size=5,
            artifact_ref="fb-11",
        ),
    ]

    report = detector.detect(
        DetectionRequest(run_label="estimates-test", observations=observations)
    )
    by_comp = {p.affected_components[0]: p for p in report.proposals}

    auth_est = by_comp["apps/control-plane/app/auth.py"].estimates
    ui_est = by_comp["apps/dashboard/src/views/tooltip.tsx"].estimates

    assert auth_est.risk.protected_path_touched is True
    assert ui_est.risk.protected_path_touched is False
    assert auth_est.risk.score > ui_est.risk.score
    assert auth_est.impact.score > ui_est.impact.score
    assert auth_est.confidence.score > ui_est.confidence.score
    assert auth_est.effort.estimated_hours > ui_est.effort.estimated_hours
    assert 0.0 <= auth_est.priority_score <= 1.0
    assert 0.0 <= ui_est.priority_score <= 1.0


def test_read_only_invariants_and_evidence_validation() -> None:
    """Detector enforces read-only invariant and models forbid evidence-less proposals."""
    assert SelfImprovementSignalDetector.READ_ONLY_MODE is True

    with pytest.raises(ValidationError):
        ReadOnlySafetyAudit(mutated_files=["apps/control-plane/app/main.py"])

    with pytest.raises(ValidationError):
        ImprovementSignal(
            signal_id="sig-bad",
            category=SignalCategory.USER_FEEDBACK,
            component="apps/dashboard/home.tsx",
            symptom_key="bad",
            title="No evidence",
            summary="Should fail",
            evidence_links=[],
        )

    with pytest.raises(ValidationError):
        ImprovementProposal(
            proposal_id="prop-bad",
            cluster_id="cluster-bad",
            category=SignalCategory.USER_FEEDBACK,
            title="No evidence",
            problem_statement="Should fail",
            recommended_focus="None",
            affected_components=["apps/dashboard/home.tsx"],
            evidence_links=[],
            estimates=None,  # type: ignore[arg-type]
        )


def test_p7_telemetry_adapters_feed_detector_cleanly() -> None:
    """P7-03 context pack and P7-02/P7-06 cost adapters produce valid signals."""
    detector = SelfImprovementSignalDetector()
    obs = [
        detector.observation_from_context_benchmark(
            observation_id="ctx-1",
            component="workers/intelligence/context_pack_builder.py",
            precision_score=0.55,
            sample_size=24,
            pack_id="pack-abc",
        ),
        detector.observation_from_cost_telemetry(
            observation_id="cost-1",
            component="workers/intelligence/adaptive_router.py",
            actual_cost_usd=1.25,
            baseline_cost_usd=0.50,
            sample_size=45,
            run_id="router-run-9",
        ),
    ]
    report = detector.detect(DetectionRequest(run_label="p7-adapters", observations=obs))
    assert report.signals_detected_count == 2
    assert set(report.signals_by_category.keys()) == {
        SignalCategory.LOW_RETRIEVAL_PRECISION.value,
        SignalCategory.EXPENSIVE_MODEL_ROUTING.value,
    }


def test_control_plane_api_routes_end_to_end() -> None:
    """FastAPI Control Plane P8-01 routes detect, list, inspect, and enforce 404."""
    reset_signal_detector_registry()
    client = TestClient(app)

    l3_resp = client.get("/api/v1/self-improvement/signals/capabilities/l3")
    assert l3_resp.status_code == 200
    assert set(l3_resp.json().keys()) == set(L3_VERIFIED_CAPABILITIES.keys())
    assert len(L3_VERIFIED_CAPABILITIES) == 8

    cat_resp = client.get("/api/v1/self-improvement/signals/categories")
    assert cat_resp.status_code == 200
    assert len(cat_resp.json()) == 8

    payload = DetectionRequest(
        run_label="api-e2e",
        observations=_all_eight_signal_observations(),
    ).model_dump(mode="json")
    detect_resp = client.post("/api/v1/self-improvement/signals/detect", json=payload)
    assert detect_resp.status_code == 201
    report_data = detect_resp.json()
    report_id = report_data["report_id"]
    assert report_data["signals_detected_count"] == 8
    assert report_data["safety_audit"]["read_only_enforced"] is True
    assert report_data["safety_audit"]["code_changes_made"] is False
    assert report_data["safety_audit"]["mutated_files"] == []

    list_resp = client.get("/api/v1/self-improvement/signals/reports")
    assert list_resp.status_code == 200
    assert any(item["report_id"] == report_id for item in list_resp.json())

    get_resp = client.get(f"/api/v1/self-improvement/signals/reports/{report_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["report_id"] == report_id

    clusters_resp = client.get(
        f"/api/v1/self-improvement/signals/reports/{report_id}/clusters"
    )
    assert clusters_resp.status_code == 200
    assert len(clusters_resp.json()) == 8

    missing_resp = client.get("/api/v1/self-improvement/signals/reports/does-not-exist")
    assert missing_resp.status_code == 404
