"""Unit, API, RBAC, and Stitch UI tests for UI-24 Migration Completion & Release Sign-Off."""

from __future__ import annotations

from pathlib import Path

import pytest
from app.migration_completion_routes import (
    get_migration_completion_service,
    reset_migration_completion_service,
)
from app.migration_completion_routes import (
    router as migration_completion_router,
)
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.common_models.migration_completion import (
    CapabilityMaturityTag,
    DoDCriterionStatus,
    LegacyRouteLifecycleState,
    ParityStatus,
    SignOffDecision,
)
from packages.common_models.rbac import Role
from packages.common_models.ux_information_architecture import (
    RouteMigrationDisposition,
    TargetDestination,
)
from packages.foundry_ui.migration_completion import (
    L3_VERIFIED_CAPABILITIES,
    MigrationAuthorizationError,
    MigrationCompletionService,
    MigrationNotFoundError,
    MigrationParityGateError,
    MigrationStateError,
)

EXPECTED_L3_CAPABILITIES = {
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
}

ADMIN_HEADERS = {"X-User-Role": Role.PLATFORM_ADMIN.value}
INFRA_HEADERS = {"X-User-Role": Role.INFRA_ENGINEER.value}
VIEWER_HEADERS = {"X-User-Role": Role.READ_ONLY_VIEWER.value}


@pytest.fixture(autouse=True)
def _reset_service() -> None:
    reset_migration_completion_service()


@pytest.fixture
def client() -> TestClient:
    test_app = FastAPI()
    test_app.include_router(migration_completion_router)
    return TestClient(test_app)


def test_router_wired_into_control_plane_main() -> None:
    main_source = Path("apps/control-plane/app/main.py").read_text(encoding="utf-8")
    assert (
        "from app.migration_completion_routes import router as migration_completion_router"
        in main_source
    )
    assert "app.include_router(migration_completion_router)" in main_source


# ---------------------------------------------------------------------------
# Unit Tests — Service Logic & Fail-Closed Gates
# ---------------------------------------------------------------------------


def test_l3_capabilities_reused() -> None:
    assert set(L3_VERIFIED_CAPABILITIES.keys()) == EXPECTED_L3_CAPABILITIES
    for meta in L3_VERIFIED_CAPABILITIES.values():
        assert meta["maturity"] == "L3"
        assert meta["role"]


def test_service_initializes_all_23_routes_and_15_dod_as_not_run() -> None:
    svc = MigrationCompletionService()
    summary = svc.get_summary()

    assert summary.total_legacy_routes == 23
    assert summary.dashboard_routes_total == 17
    assert summary.server_ui_routes_total == 6
    assert summary.parity_not_run_count == 23
    assert summary.parity_passed_count == 0
    assert summary.dod_total_count == 15
    assert summary.dod_passed_count == 0
    assert summary.eligible_for_signoff is False
    assert len(summary.blocking_reasons) == 2
    assert summary.release_signoff.decision == SignOffDecision.PENDING


def test_parity_gate_blocks_pass_without_evidence_and_premature_retirement() -> None:
    svc = MigrationCompletionService()
    first_route = svc.list_route_dispositions()[0]

    with pytest.raises(MigrationParityGateError):
        svc.record_route_parity(
            first_route.route_id,
            status=ParityStatus.PASSED,
            evidence_ref="   ",
            actor="qa-lead",
        )

    with pytest.raises(MigrationParityGateError):
        svc.transition_route_lifecycle(
            first_route.route_id,
            target_state=LegacyRouteLifecycleState.FEATURE_FLAGGED_RETIREMENT,
            actor="qa-lead",
            role=Role.PROJECT_ADMIN,
        )

    with pytest.raises(MigrationParityGateError):
        svc.transition_route_lifecycle(
            first_route.route_id,
            target_state=LegacyRouteLifecycleState.RETIRED,
            actor="admin",
            role=Role.PLATFORM_ADMIN,
        )


def test_parity_pass_enables_reversible_feature_flagged_cutover_and_retirement() -> None:
    svc = MigrationCompletionService()
    route = svc.list_route_dispositions(disposition=RouteMigrationDisposition.CONSOLIDATE)[0]
    assert route.lifecycle_state == LegacyRouteLifecycleState.REDIRECT_WITH_COMPAT
    assert route.feature_flag_key.startswith("envior.ui.route.")

    verified = svc.record_route_parity(
        route.route_id,
        status=ParityStatus.PASSED,
        evidence_ref="pytest:tests/e2e/test_parity.py#L42",
        actor="qa-lead",
    )
    assert verified.parity_status == ParityStatus.PASSED
    assert verified.parity_evidence_ref == "pytest:tests/e2e/test_parity.py#L42"

    # Project admin can enable feature-flagged retirement once parity passes
    flagged = svc.transition_route_lifecycle(
        route.route_id,
        target_state=LegacyRouteLifecycleState.FEATURE_FLAGGED_RETIREMENT,
        actor="pm",
        role=Role.PROJECT_ADMIN,
        rationale="Canary cutover via Unleash",
    )
    assert flagged.lifecycle_state == LegacyRouteLifecycleState.FEATURE_FLAGGED_RETIREMENT
    assert flagged.feature_flag_enabled is True

    # Project admin cannot hard-retire (requires platform_admin)
    with pytest.raises(MigrationAuthorizationError):
        svc.transition_route_lifecycle(
            route.route_id,
            target_state=LegacyRouteLifecycleState.RETIRED,
            actor="pm",
            role=Role.PROJECT_ADMIN,
        )

    # Platform admin can retire and also reversibly roll back
    retired = svc.transition_route_lifecycle(
        route.route_id,
        target_state=LegacyRouteLifecycleState.RETIRED,
        actor="platform-admin",
        role=Role.PLATFORM_ADMIN,
        rationale="Parity proven across 100% traffic",
    )
    assert retired.lifecycle_state == LegacyRouteLifecycleState.RETIRED

    rolled_back = svc.transition_route_lifecycle(
        route.route_id,
        target_state=LegacyRouteLifecycleState.REDIRECT_WITH_COMPAT,
        actor="platform-admin",
        role=Role.PLATFORM_ADMIN,
        rationale="Emergency revert",
    )
    assert rolled_back.lifecycle_state == LegacyRouteLifecycleState.REDIRECT_WITH_COMPAT
    assert rolled_back.feature_flag_enabled is False


def test_deep_link_resolution_preserves_query_params_and_handles_unknown() -> None:
    svc = MigrationCompletionService()
    resolved = svc.resolve_deep_link(
        "#/environments",
        query_params={"project": "proj-42", "env": "staging"},
    )
    assert resolved.canonical_route == "#/previews"
    assert resolved.target_destination == TargetDestination.BUILD
    assert "project=proj-42" in resolved.resolved_url
    assert "env=staging" in resolved.resolved_url
    assert resolved.compat_shim_active is True

    server_resolved = svc.resolve_deep_link(
        "/ui/verification-center",
        query_params={"run": "run-99"},
    )
    assert server_resolved.canonical_route == "/ui/verification-center"
    assert server_resolved.resolved_url == "/ui/verification-center?run=run-99"

    with pytest.raises(MigrationNotFoundError):
        svc.resolve_deep_link("#/non-existent-route")


def test_full_signoff_lifecycle_and_reversible_rollback() -> None:
    svc = MigrationCompletionService()

    # Cannot approve before all routes + DoD pass
    with pytest.raises(MigrationParityGateError):
        svc.submit_release_signoff(
            decision=SignOffDecision.APPROVED,
            actor="release-mgr",
            role=Role.PLATFORM_ADMIN,
        )

    # Cannot submit PENDING explicitly
    with pytest.raises(MigrationStateError):
        svc.submit_release_signoff(
            decision=SignOffDecision.PENDING,
            actor="release-mgr",
            role=Role.PLATFORM_ADMIN,
        )

    # Pass parity on all 23 routes and retire one
    all_routes = svc.list_route_dispositions()
    for r in all_routes:
        svc.record_route_parity(
            r.route_id,
            status=ParityStatus.PASSED,
            evidence_ref=f"ci/parity/{r.route_id}.json",
            actor="ci-bot",
        )
    svc.transition_route_lifecycle(
        all_routes[0].route_id,
        target_state=LegacyRouteLifecycleState.RETIRED,
        actor="release-mgr",
        role=Role.PLATFORM_ADMIN,
    )

    # Pass all 15 DoD criteria
    for item in svc.list_dod_criteria():
        svc.update_dod_criterion(
            item.dod_id,
            status=DoDCriterionStatus.PASSED,
            evidence_ref=f"ci/dod/{item.dod_id}.md",
            actor="qa-lead",
        )

    summary = svc.get_summary()
    assert summary.eligible_for_signoff is True
    assert summary.blocking_reasons == []

    # Non-admin cannot approve
    with pytest.raises(MigrationAuthorizationError):
        svc.submit_release_signoff(
            decision=SignOffDecision.APPROVED,
            actor="pm",
            role=Role.PROJECT_ADMIN,
        )

    # Admin approves release
    approved = svc.submit_release_signoff(
        decision=SignOffDecision.APPROVED,
        actor="release-mgr",
        role=Role.PLATFORM_ADMIN,
        rationale="All 23 routes and 15 DoD gates verified",
    )
    assert approved.decision == SignOffDecision.APPROVED
    assert approved.signed_off_by == "release-mgr"
    assert approved.signed_off_at is not None

    # Rollback restores retired route and disables feature flag
    rolled_back = svc.submit_release_signoff(
        decision=SignOffDecision.ROLLED_BACK,
        actor="release-mgr",
        role=Role.PLATFORM_ADMIN,
        rationale="Post-release canary regression",
    )
    assert rolled_back.decision == SignOffDecision.ROLLED_BACK
    restored = svc.get_route_disposition(all_routes[0].route_id)
    assert restored.lifecycle_state != LegacyRouteLifecycleState.RETIRED
    assert restored.feature_flag_enabled is False


# ---------------------------------------------------------------------------
# FastAPI Control Plane API & RBAC Tests
# ---------------------------------------------------------------------------


def test_api_l3_capabilities_and_summary(client: TestClient) -> None:
    resp = client.get("/api/v1/ux/migration-completion/capabilities/l3", headers=INFRA_HEADERS)
    assert resp.status_code == 200
    assert set(resp.json().keys()) == EXPECTED_L3_CAPABILITIES

    summary_resp = client.get("/api/v1/ux/migration-completion/summary", headers=INFRA_HEADERS)
    assert summary_resp.status_code == 200
    body = summary_resp.json()
    assert body["pr_code"] == "UI-24"
    assert body["total_legacy_routes"] == 23
    assert body["dod_total_count"] == 15
    assert body["eligible_for_signoff"] is False


def test_api_routes_filtering_and_resolve(client: TestClient) -> None:
    resp = client.get(
        "/api/v1/ux/migration-completion/routes",
        params={"surface_type": "server_ui"},
        headers=INFRA_HEADERS,
    )
    assert resp.status_code == 200
    assert len(resp.json()) == 6

    resolve_resp = client.get(
        "/api/v1/ux/migration-completion/resolve",
        params={"legacy_route": "#/simulations", "project": "proj-1"},
        headers=INFRA_HEADERS,
    )
    assert resolve_resp.status_code == 200
    resolved = resolve_resp.json()
    assert resolved["canonical_route"] == "#/tests"
    assert "project=proj-1" in resolved["resolved_url"]

    missing_resp = client.get(
        "/api/v1/ux/migration-completion/resolve",
        params={"legacy_route": "#/does-not-exist"},
        headers=INFRA_HEADERS,
    )
    assert missing_resp.status_code == 404


def test_api_rbac_and_fail_closed_signoff(client: TestClient) -> None:
    routes = client.get("/api/v1/ux/migration-completion/routes", headers=INFRA_HEADERS).json()
    route_id = routes[0]["route_id"]

    # Read-only viewer and infra_engineer blocked from mutating parity (lacks project:create)
    viewer_write = client.post(
        f"/api/v1/ux/migration-completion/routes/{route_id}/parity",
        json={"status": "passed", "evidence_ref": "ci/1", "actor": "viewer"},
        headers=VIEWER_HEADERS,
    )
    assert viewer_write.status_code == 403

    infra_write = client.post(
        f"/api/v1/ux/migration-completion/routes/{route_id}/parity",
        json={"status": "passed", "evidence_ref": "ci/1", "actor": "infra"},
        headers=INFRA_HEADERS,
    )
    assert infra_write.status_code == 403

    # Missing evidence_ref returns 409 Conflict
    bad_parity = client.post(
        f"/api/v1/ux/migration-completion/routes/{route_id}/parity",
        json={"status": "passed", "evidence_ref": "", "actor": "admin"},
        headers=ADMIN_HEADERS,
    )
    assert bad_parity.status_code == 409

    # Valid parity succeeds
    ok_parity = client.post(
        f"/api/v1/ux/migration-completion/routes/{route_id}/parity",
        json={"status": "passed", "evidence_ref": "ci/parity-ok", "actor": "admin"},
        headers=ADMIN_HEADERS,
    )
    assert ok_parity.status_code == 200
    assert ok_parity.json()["parity_status"] == "passed"

    # Platform admin blocked from premature signoff approval (409)
    early_approve = client.post(
        "/api/v1/ux/migration-completion/signoff",
        json={"decision": "approved", "actor": "admin", "rationale": "too early"},
        headers=ADMIN_HEADERS,
    )
    assert early_approve.status_code == 409

    # Capability matrix endpoint returns all 24 UI slices
    cap_resp = client.get(
        "/api/v1/ux/migration-completion/capability-matrix", headers=INFRA_HEADERS
    )
    assert cap_resp.status_code == 200
    assert len(cap_resp.json()) == 24
    functional_resp = client.get(
        "/api/v1/ux/migration-completion/capability-matrix",
        params={"maturity": CapabilityMaturityTag.FUNCTIONAL.value},
        headers=INFRA_HEADERS,
    )
    assert functional_resp.status_code == 200
    assert len(functional_resp.json()) >= 20


def test_api_stitch_html_ui_accessibility_and_xss_escaping(client: TestClient) -> None:
    svc = get_migration_completion_service()
    svc.update_dod_criterion(
        "DOD-01",
        status=DoDCriterionStatus.PASSED,
        evidence_ref="<script>alert(1)</script>",
        actor="qa",
    )

    resp = client.get(
        "/api/v1/ux/migration-completion/ui",
        params={"experience_mode": "expert", "project_id": "proj-<b>xss</b>"},
        headers=INFRA_HEADERS,
    )
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    html = resp.text

    # WCAG 2.2 AA landmarks, skip-link, focus-visible, reduced-motion, aria-live
    assert 'class="skip-link"' in html
    assert '<header role="banner">' in html
    assert '<nav aria-label="Migration Completion Sections">' in html
    assert '<main id="main-content" role="main">' in html
    assert 'aria-live="polite"' in html
    assert ":focus-visible" in html
    assert "prefers-reduced-motion: reduce" in html
    assert "#0b0c0e" in html
    assert "#315c4b" in html
    assert "UI-24" in html

    # XSS escaping
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "proj-<b>xss</b>" not in html
    assert "proj-&lt;b&gt;xss&lt;/b&gt;" in html
