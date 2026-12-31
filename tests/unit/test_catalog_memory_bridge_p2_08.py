"""Unit and API tests for P2-08 Catalog-to-Memory Learning Bridge."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.common_models.catalog_memory_bridge import (
    CapabilityOutcomeStatus,
    CapabilityUseOutcome,
    ComplexityTier,
    DefectSeverity,
    IntegrationDefect,
    ProjectContext,
    RecommendationTier,
    RuntimeMetrics,
    VerifierOutcome,
)
from workers.intelligence.catalog_memory_bridge import (
    SINGLE_PROJECT_CONFIDENCE_FLOOR,
    SINGLE_PROJECT_MAX_FAILURE_PENALTY,
    CatalogMemoryBridge,
)
from workers.intelligence.durable_memory import DurableEngineeringMemory


def _load_routes_module():
    routes_path = (
        Path(__file__).resolve().parents[2]
        / "apps"
        / "control-plane"
        / "app"
        / "catalog_memory_bridge_routes.py"
    )
    spec = importlib.util.spec_from_file_location("catalog_memory_bridge_routes", routes_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _verified_pass(verifier_id: str = "ver_1", ref: str = "pytest://run/1") -> VerifierOutcome:
    return VerifierOutcome(
        verifier_id=verifier_id,
        passed=True,
        tests_passed=12,
        tests_failed=0,
        security_passed=True,
        evidence_refs=[ref],
        summary="All checks passed",
    )


def _verified_fail(
    verifier_id: str = "ver_fail", ref: str = "pytest://run/fail"
) -> VerifierOutcome:
    return VerifierOutcome(
        verifier_id=verifier_id,
        passed=False,
        tests_passed=4,
        tests_failed=3,
        security_passed=True,
        evidence_refs=[ref],
        summary="Integration tests failed",
    )


def test_record_all_outcome_statuses_and_filtering() -> None:
    bridge = CatalogMemoryBridge()
    cap_id = "instructor-api-subsystem"

    statuses = [
        ("proj_a", CapabilityOutcomeStatus.SELECTED, _verified_pass("v1", "ev://1")),
        ("proj_b", CapabilityOutcomeStatus.ADAPTED, _verified_pass("v2", "ev://2")),
        ("proj_c", CapabilityOutcomeStatus.REJECTED, None),
        ("proj_d", CapabilityOutcomeStatus.FAILED, _verified_fail("v4", "ev://4")),
    ]
    for proj_id, st, ver in statuses:
        bridge.record_outcome(
            CapabilityUseOutcome(
                capability_id=cap_id,
                project_context=ProjectContext(
                    project_id=proj_id, runtime="python3.12", framework="fastapi"
                ),
                status=st,
                verifier_outcome=ver,
                rejection_reason="Too heavy" if st == CapabilityOutcomeStatus.REJECTED else "",
                adaptation_notes="Added custom retry wrapper"
                if st == CapabilityOutcomeStatus.ADAPTED
                else "",
            )
        )

    assert len(bridge.list_outcomes(capability_id=cap_id)) == 4
    assert (
        len(bridge.list_outcomes(capability_id=cap_id, status=CapabilityOutcomeStatus.ADAPTED)) == 1
    )
    assert len(bridge.list_outcomes(project_id="proj_c")) == 1
    assert len(bridge.get_score_history(cap_id)) == 4

    snap = bridge.get_confidence_snapshot(cap_id)
    assert snap.total_outcomes == 4
    assert snap.distinct_projects == 4
    assert snap.reuse_summary["total_attempts"] == 3  # rejected excluded from reuse attempts
    assert snap.reuse_summary["verified_successes"] == 2
    assert snap.reuse_summary["failed_attempts"] == 1


def test_confidence_improves_with_repeatable_verified_evidence_not_unverified_selection() -> None:
    bridge = CatalogMemoryBridge()
    cap_id = "instructor-data-models"

    # Unverified selection must NOT inflate confidence
    snap_unverified = bridge.record_outcome(
        CapabilityUseOutcome(
            capability_id=cap_id,
            project_context=ProjectContext(project_id="proj_unverified", runtime="python3.12"),
            status=CapabilityOutcomeStatus.SELECTED,
        )
    )
    assert snap_unverified.updated_confidence == snap_unverified.base_confidence

    # 1st verified project
    snap_1 = bridge.record_outcome(
        CapabilityUseOutcome(
            capability_id=cap_id,
            project_context=ProjectContext(project_id="proj_1", runtime="python3.12"),
            status=CapabilityOutcomeStatus.SELECTED,
            verifier_outcome=_verified_pass("v1", "ev://1"),
        )
    )
    assert snap_1.updated_confidence > snap_unverified.updated_confidence

    # 2nd distinct verified project increases confidence further (repeatability)
    snap_2 = bridge.record_outcome(
        CapabilityUseOutcome(
            capability_id=cap_id,
            project_context=ProjectContext(project_id="proj_2", runtime="python3.12"),
            status=CapabilityOutcomeStatus.ADAPTED,
            verifier_outcome=_verified_pass("v2", "ev://2"),
        )
    )
    assert snap_2.updated_confidence > snap_1.updated_confidence
    assert snap_2.repeatable_verified_projects == 2
    assert snap_2.recommendation_tier == RecommendationTier.RECOMMENDED
    assert any(r.factor == "repeatable_verified_success" for r in snap_2.score_changes)


def test_single_project_failure_guardrail_prevents_condemnation() -> None:
    bridge = CatalogMemoryBridge()
    cap_id = "stripe-python-api-subsystem"
    bridge.register_capability(cap_id, base_confidence=0.65)

    # Even repeated failures within ONE project cannot condemn the capability
    for idx in range(3):
        snap = bridge.record_outcome(
            CapabilityUseOutcome(
                capability_id=cap_id,
                project_context=ProjectContext(
                    project_id="proj_outlier",
                    runtime="python3.12",
                    framework="custom_legacy",
                    complexity_tier=ComplexityTier.SIMPLE,
                ),
                status=CapabilityOutcomeStatus.FAILED,
                verifier_outcome=_verified_fail(f"v_fail_{idx}", f"ev://fail/{idx}"),
            )
        )

    assert snap.single_project_guardrail_applied is True
    assert snap.failed_projects == 1
    assert snap.updated_confidence >= max(
        SINGLE_PROJECT_CONFIDENCE_FLOOR,
        round(0.65 - SINGLE_PROJECT_MAX_FAILURE_PENALTY, 4),
    )
    assert snap.recommendation_tier != RecommendationTier.DISCOURAGED
    assert any(r.factor == "single_project_guardrail" for r in snap.score_changes)

    # Once failures repeat across MULTIPLE distinct projects, confidence drops and becomes discouraged
    for proj in ("proj_2", "proj_3"):
        snap_multi = bridge.record_outcome(
            CapabilityUseOutcome(
                capability_id=cap_id,
                project_context=ProjectContext(
                    project_id=proj,
                    runtime="python3.12",
                    complexity_tier=ComplexityTier.SIMPLE,
                ),
                status=CapabilityOutcomeStatus.FAILED,
                verifier_outcome=_verified_fail(f"v_{proj}", f"ev://{proj}"),
            )
        )

    assert snap_multi.single_project_guardrail_applied is False
    assert snap_multi.failed_projects == 3
    assert snap_multi.updated_confidence < 0.35
    assert snap_multi.recommendation_tier == RecommendationTier.DISCOURAGED


def test_outcomes_are_normalized_for_project_context() -> None:
    bridge = CatalogMemoryBridge()

    # Two capabilities with identical failures across 2 projects, differing only in complexity_tier
    for cap_id, tier in (
        ("cap_simple_fail", ComplexityTier.SIMPLE),
        ("cap_high_risk_fail", ComplexityTier.HIGH_RISK),
    ):
        bridge.register_capability(cap_id, base_confidence=0.6)
        for p in ("p1", "p2"):
            bridge.record_outcome(
                CapabilityUseOutcome(
                    capability_id=cap_id,
                    project_context=ProjectContext(project_id=p, complexity_tier=tier),
                    status=CapabilityOutcomeStatus.FAILED,
                    verifier_outcome=_verified_fail(f"v_{p}", f"ev://{p}"),
                )
            )

    simple_snap = bridge.get_confidence_snapshot("cap_simple_fail")
    high_risk_snap = bridge.get_confidence_snapshot("cap_high_risk_fail")
    # Failure in a high-risk project penalizes less than failure in a simple project
    assert high_risk_snap.updated_confidence > simple_snap.updated_confidence

    # Two capabilities with identical verified successes, differing in complexity_tier
    for cap_id, tier in (
        ("cap_simple_ok", ComplexityTier.SIMPLE),
        ("cap_complex_ok", ComplexityTier.COMPLEX),
    ):
        bridge.register_capability(cap_id, base_confidence=0.5)
        for p in ("p1", "p2"):
            bridge.record_outcome(
                CapabilityUseOutcome(
                    capability_id=cap_id,
                    project_context=ProjectContext(project_id=p, complexity_tier=tier),
                    status=CapabilityOutcomeStatus.SELECTED,
                    verifier_outcome=_verified_pass(f"v_{p}", f"ev://{p}"),
                )
            )

    assert (
        bridge.get_confidence_snapshot("cap_complex_ok").updated_confidence
        > bridge.get_confidence_snapshot("cap_simple_ok").updated_confidence
    )


def test_adapter_effort_integration_defects_and_runtime_metrics_are_explainable() -> None:
    bridge = CatalogMemoryBridge()
    cap_id = "qdrant-client-data-models"
    bridge.register_capability(cap_id, base_confidence=0.65)

    snap = bridge.record_outcome(
        CapabilityUseOutcome(
            capability_id=cap_id,
            project_context=ProjectContext(project_id="proj_rt", runtime="python3.12"),
            status=CapabilityOutcomeStatus.ADAPTED,
            adapter_effort_hours=10.0,
            integration_defects=[
                IntegrationDefect(
                    severity=DefectSeverity.HIGH,
                    category="schema_mismatch",
                    description="Payload vector dimension mismatch",
                    resolved=False,
                ),
                IntegrationDefect(
                    severity=DefectSeverity.LOW,
                    category="config",
                    description="Timeout env var renamed",
                    resolved=True,
                ),
            ],
            verifier_outcome=_verified_pass("v_rt", "ev://rt"),
            runtime_metrics=RuntimeMetrics(
                latency_p95_ms=1450.0,
                error_rate=0.09,
                availability=0.975,
            ),
        )
    )

    factors = {r.factor for r in snap.score_changes}
    assert "adapter_effort_penalty" in factors
    assert "integration_defect_penalty" in factors
    assert "runtime_health_adjustment" in factors
    assert snap.avg_adapter_effort_hours == 10.0
    assert snap.total_integration_defects == 2
    assert "adapter_effort_penalty" in snap.explanation_summary


def test_detect_project_specific_incompatibilities_and_contextual_recommendations() -> None:
    bridge = CatalogMemoryBridge()
    cap_a = "instructor-container-blueprint"
    cap_b = "resend-python-container-blueprint"

    # cap_a succeeds in fastapi across 2 projects, fails in django
    for proj in ("p_fast_1", "p_fast_2"):
        bridge.record_outcome(
            CapabilityUseOutcome(
                capability_id=cap_a,
                project_context=ProjectContext(
                    project_id=proj,
                    runtime="python3.12",
                    framework="fastapi",
                ),
                status=CapabilityOutcomeStatus.SELECTED,
                verifier_outcome=_verified_pass(f"v_{proj}", f"ev://{proj}"),
            )
        )
    bridge.record_outcome(
        CapabilityUseOutcome(
            capability_id=cap_a,
            project_context=ProjectContext(
                project_id="p_django_1",
                runtime="python3.12",
                framework="django",
            ),
            status=CapabilityOutcomeStatus.FAILED,
            verifier_outcome=_verified_fail("v_dj", "ev://dj"),
        )
    )

    # cap_b succeeds in django
    bridge.record_outcome(
        CapabilityUseOutcome(
            capability_id=cap_b,
            project_context=ProjectContext(
                project_id="p_django_2",
                runtime="python3.12",
                framework="django",
            ),
            status=CapabilityOutcomeStatus.SELECTED,
            verifier_outcome=_verified_pass("v_dj2", "ev://dj2"),
        )
    )

    incompats = bridge.detect_incompatibilities(cap_a)
    assert any(
        i.context_attribute == "framework" and i.context_value == "django" for i in incompats
    )

    # Global snapshot dampened the django failure because cap_a succeeds in fastapi
    snap_a = bridge.get_confidence_snapshot(cap_a)
    assert any(r.factor == "incompatibility_context_dampening" for r in snap_a.score_changes)

    # For a django target project, cap_b should rank above cap_a, and cap_a should carry a warning
    recs_django = bridge.recommend_for_context(
        [cap_a, cap_b],
        ProjectContext(project_id="new_django", runtime="python3.12", framework="django"),
    )
    assert recs_django[0].capability_id == cap_b
    cap_a_rec = next(r for r in recs_django if r.capability_id == cap_a)
    assert len(cap_a_rec.matched_incompatibilities) >= 1
    assert any("framework=django" in w for w in cap_a_rec.warnings)

    # For a fastapi target project, cap_a should rank first with no incompatibility warnings
    recs_fastapi = bridge.recommend_for_context(
        [cap_a, cap_b],
        ProjectContext(project_id="new_fastapi", runtime="python3.12", framework="fastapi"),
    )
    assert recs_fastapi[0].capability_id == cap_a
    assert recs_fastapi[0].matched_incompatibilities == []


def test_sync_to_durable_engineering_memory(tmp_path: Path) -> None:
    memory = DurableEngineeringMemory(tmp_path / "memory.db")
    bridge = CatalogMemoryBridge(memory=memory)

    # Verified success synced as verified=True
    bridge.record_outcome(
        CapabilityUseOutcome(
            capability_id="openai-swarm-data-models",
            project_context=ProjectContext(
                project_id="proj_ok", runtime="python3.12", framework="fastapi"
            ),
            status=CapabilityOutcomeStatus.ADAPTED,
            adaptation_notes="Mapped handoff schema",
            verifier_outcome=_verified_pass("v_ok", "pytest://ok"),
        )
    )

    # Failure synced as verified=False and never promoted to high confidence
    bridge.record_outcome(
        CapabilityUseOutcome(
            capability_id="openai-swarm-data-models",
            project_context=ProjectContext(
                project_id="proj_bad", runtime="python3.12", framework="flask"
            ),
            status=CapabilityOutcomeStatus.FAILED,
            rejection_reason="Async loop conflict in Flask WSGI",
            verifier_outcome=_verified_fail("v_bad", "pytest://bad"),
        )
    )

    verified_lessons = memory.query_lessons(query="openai-swarm-data-models", verified_only=True)
    all_lessons = memory.query_lessons(query="openai-swarm-data-models", verified_only=False)
    assert len(verified_lessons) == 1
    assert len(all_lessons) == 2
    failed_lessons = [lesson for lesson in all_lessons if not lesson["verified"]]
    assert len(failed_lessons) == 1
    assert failed_lessons[0]["confidence"] <= 0.5


def test_catalog_memory_bridge_api_routes() -> None:
    routes_mod = _load_routes_module()
    routes_mod.reset_catalog_memory_bridge()

    app = FastAPI()
    app.include_router(routes_mod.router)
    client = TestClient(app)

    # Register baseline
    reg_resp = client.post(
        "/api/v1/catalog-memory-bridge/capabilities/register",
        json={
            "capability_id": "unleash-client-python-container-blueprint",
            "base_confidence": 0.55,
        },
    )
    assert reg_resp.status_code == 200
    assert reg_resp.json()["base_confidence"] == 0.55

    # Record verified outcome
    out_resp = client.post(
        "/api/v1/catalog-memory-bridge/outcomes",
        json={
            "capability_id": "unleash-client-python-container-blueprint",
            "project_context": {
                "project_id": "proj_api_1",
                "runtime": "python3.12",
                "framework": "fastapi",
                "complexity_tier": "standard",
            },
            "status": "selected",
            "adapter_effort_hours": 1.5,
            "verifier_outcome": {
                "verifier_id": "ver_api_1",
                "passed": True,
                "tests_passed": 8,
                "tests_failed": 0,
                "security_passed": True,
                "evidence_refs": ["pytest://api/1"],
            },
            "runtime_metrics": {
                "latency_p95_ms": 42.0,
                "error_rate": 0.002,
                "availability": 0.9995,
            },
        },
    )
    assert out_resp.status_code == 201
    body = out_resp.json()
    assert body["updated_confidence"] > 0.55
    assert body["total_outcomes"] == 1

    # Query outcomes, confidence, history, incompatibilities, recommendations
    list_resp = client.get(
        "/api/v1/catalog-memory-bridge/outcomes",
        params={"capability_id": "unleash-client-python-container-blueprint"},
    )
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1

    conf_resp = client.get(
        "/api/v1/catalog-memory-bridge/capabilities/unleash-client-python-container-blueprint/confidence"
    )
    assert conf_resp.status_code == 200
    assert conf_resp.json()["updated_confidence"] == body["updated_confidence"]

    hist_resp = client.get(
        "/api/v1/catalog-memory-bridge/capabilities/unleash-client-python-container-blueprint/history"
    )
    assert hist_resp.status_code == 200
    assert len(hist_resp.json()) == 1

    incompat_resp = client.get(
        "/api/v1/catalog-memory-bridge/capabilities/unleash-client-python-container-blueprint/incompatibilities"
    )
    assert incompat_resp.status_code == 200
    assert incompat_resp.json() == []

    rec_resp = client.post(
        "/api/v1/catalog-memory-bridge/recommendations",
        json={
            "capability_ids": ["unleash-client-python-container-blueprint", "unknown-cap"],
            "project_context": {
                "project_id": "proj_target",
                "runtime": "python3.12",
                "framework": "fastapi",
            },
        },
    )
    assert rec_resp.status_code == 200
    recs = rec_resp.json()
    assert recs[0]["capability_id"] == "unleash-client-python-container-blueprint"
    assert recs[0]["effective_score"] > recs[1]["effective_score"]
