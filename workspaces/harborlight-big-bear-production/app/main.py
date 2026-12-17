"""FastAPI entrypoint mounting Harborlight Big Bear API routes and UI views."""

from __future__ import annotations

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse

from app.ci_security import evaluate_security_checks, router as ci_security_router
from app.daily_ops import daily_ops_service
from app.monitoring import sanitize_correlation_id
from app.routes import router as household_intake_router
from app.routes_ai_assistant import (
    router as ai_assistant_router,
    ui_router as ai_assistant_ui_router,
)
from app.routes_audit import router as audit_router, ui_router as audit_ui_router
from app.routes_backup_dr import router as backup_dr_router
from app.routes_case_lifecycle import router as case_lifecycle_router
from app.routes_communications import router as communications_router
from app.routes_correctness import create_correctness_router
from app.routes_daily_ops import router as daily_ops_router
from app.routes_distribution import (
    distribution_ui_router,
    router as distribution_router,
)
from app.routes_director import router as director_router
from app.routes_donation_receiving import create_donation_receiving_router
from app.routes_donations_purchasing import (
    router as donations_purchasing_router,
    ui_router as donations_purchasing_ui_router,
)
from app.routes_environment_install import router as environment_install_router
from app.routes_execution_rules import router as execution_rules_router
from app.routes_inventory import create_inventory_router
from app.routes_inventory_integrity import create_inventory_integrity_router
from app.routes_food_safety import router as food_safety_router
from app.routes_go_live import router as go_live_router
from app.routes_low_connectivity import router as low_connectivity_router
from app.routes_security_privacy import router as security_privacy_router
from app.routes_monitoring import router as monitoring_router
from app.routes_migration_onboarding import router as migration_onboarding_router
from app.routes_multi_location import router as multi_location_router
from app.routes_phase0_discovery import router as phase0_discovery_router
from app.routes_phase1_identity_intake_case import (
    router as phase1_identity_intake_case_router,
)
from app.routes_phase2_inventory_safety_donations import (
    router as phase2_inventory_safety_donations_router,
)
from app.routes_phase3_distribution_fulfillment import (
    router as phase3_distribution_fulfillment_router,
)
from app.routes_purchasing_restocking import router as purchasing_restocking_router
from app.routes_referrals import create_referrals_routers
from app.routes_test_architecture import router as test_architecture_router
from app.routes_ux_accessibility import (
    router as ux_accessibility_router,
    ui_router as ux_accessibility_ui_router,
)
from app.routes_volunteers import router as volunteers_router
from app.routes_workflow_discovery import router as workflow_discovery_router
from app.routes_household_identity import router as household_identity_router
from app.routes_intake_workflow import router as intake_workflow_router
from app.ui import ui_router
from app.ui_backup_dr import router as backup_dr_ui_router
from app.ui_case_lifecycle import router as ui_case_lifecycle_router
from app.ui_daily_ops import router as daily_ops_ui_router
from app.ui_communications import router as communications_ui_router
from app.ui_director import router as director_ui_router
from app.ui_environment_install import router as environment_install_ui_router
from app.ui_execution_rules import router as execution_rules_ui_router
from app.ui_food_safety import router as food_safety_ui_router
from app.ui_go_live import router as go_live_ui_router
from app.ui_low_connectivity import router as low_connectivity_ui_router
from app.ui_security_privacy import router as security_privacy_ui_router
from app.ui_monitoring import router as monitoring_ui_router
from app.ui_migration_onboarding import router as migration_onboarding_ui_router
from app.ui_multi_location import router as multi_location_ui_router
from app.ui_phase0_discovery import router as phase0_discovery_ui_router
from app.ui_phase1_identity_intake_case import (
    router as phase1_identity_intake_case_ui_router,
)
from app.ui_phase2_inventory_safety_donations import (
    router as phase2_inventory_safety_donations_ui_router,
)
from app.ui_phase3_distribution_fulfillment import (
    router as phase3_distribution_fulfillment_ui_router,
)
from app.ui_purchasing_restocking import router as purchasing_restocking_ui_router
from app.ui_test_architecture import router as test_architecture_ui_router
from app.routes_ci_recovery import router as ci_recovery_router
from app.ui_ci_recovery import router as ci_recovery_ui_router
from app.ui_volunteers import router as volunteers_ui_router
from app.ui_workflow_discovery import router as workflow_discovery_ui_router
from app.ui_household_identity import router as household_identity_ui_router
from app.ui_donation_receiving import create_donation_receiving_ui_router
from app.ui_inventory_integrity import create_inventory_integrity_ui_router
from app.ui_intake_workflow import router as intake_workflow_ui_router


def create_app(rate_limit_max: int = 30, rate_limit_window: float = 60.0) -> FastAPI:
    app = FastAPI(
        title="Harborlight Big Bear Food Pantry",
        version="0.1.4",
        description="Harborlight Big Bear Food Pantry production API and UI.",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next) -> Response:
        correlation_id = sanitize_correlation_id(request.headers.get("X-Correlation-ID"))
        request.state.correlation_id = correlation_id
        response: Response = await call_next(request)
        response.headers["X-Correlation-ID"] = correlation_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "harborlight-big-bear-production"}

    @app.get("/ui/security", response_class=HTMLResponse)
    def security_ui() -> HTMLResponse:
        checks = evaluate_security_checks()
        rows = "".join(
            f"<tr><td><code>{c.id}</code></td><td>{c.name}</td><td>{c.status.upper()}</td><td>{c.detail}</td></tr>"
            for c in checks
        )
        return HTMLResponse(
            content=(
                "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'/>"
                "<title>Harborlight CI &amp; Security Gate (PR 1.1)</title></head>"
                f"<body><h1>Harborlight CI &amp; Security Gate (PR 1.1)</h1><table><tbody>{rows}</tbody></table></body></html>"
            )
        )

    correctness_router, correctness_engine = create_correctness_router(
        rate_limit_max=rate_limit_max,
        rate_limit_window=rate_limit_window,
    )
    app.state.correctness_engine = correctness_engine

    inventory_router, inventory_ledger = create_inventory_router()
    app.state.inventory_ledger = inventory_ledger
    daily_ops_service.bind_inventory(inventory_ledger)

    inventory_integrity_router, inventory_integrity_service = (
        create_inventory_integrity_router(inventory_ledger)
    )
    inventory_integrity_ui_router = create_inventory_integrity_ui_router(
        inventory_integrity_service
    )
    app.state.inventory_integrity_service = inventory_integrity_service

    donation_receiving_router, donation_receiving_service = (
        create_donation_receiving_router(inventory_ledger)
    )
    donation_receiving_ui_router = create_donation_receiving_ui_router(
        donation_receiving_service
    )
    app.state.donation_receiving_service = donation_receiving_service

    referrals_router, referrals_ui_router, referral_store = create_referrals_routers()
    app.state.referral_store = referral_store

    app.include_router(ci_security_router)
    app.include_router(audit_router)
    app.include_router(audit_ui_router)
    app.include_router(correctness_router)
    app.include_router(household_intake_router)
    app.include_router(case_lifecycle_router)
    app.include_router(ui_case_lifecycle_router)
    app.include_router(inventory_router)
    app.include_router(inventory_integrity_router)
    app.include_router(inventory_integrity_ui_router)
    app.include_router(food_safety_router)
    app.include_router(food_safety_ui_router)
    app.include_router(distribution_router)
    app.include_router(distribution_ui_router)
    app.include_router(donations_purchasing_router)
    app.include_router(donations_purchasing_ui_router)
    app.include_router(donation_receiving_router)
    app.include_router(donation_receiving_ui_router)
    app.include_router(volunteers_router)
    app.include_router(volunteers_ui_router)
    app.include_router(communications_router)
    app.include_router(communications_ui_router)
    app.include_router(referrals_router)
    app.include_router(referrals_ui_router)
    app.include_router(ai_assistant_router)
    app.include_router(ai_assistant_ui_router)
    app.include_router(daily_ops_router)
    app.include_router(daily_ops_ui_router)
    app.include_router(director_router)
    app.include_router(director_ui_router)
    app.include_router(ux_accessibility_router)
    app.include_router(ux_accessibility_ui_router)
    app.include_router(low_connectivity_router)
    app.include_router(low_connectivity_ui_router)
    app.include_router(multi_location_router)
    app.include_router(multi_location_ui_router)
    app.include_router(environment_install_router)
    app.include_router(environment_install_ui_router)
    app.include_router(backup_dr_router)
    app.include_router(backup_dr_ui_router)
    app.include_router(security_privacy_router)
    app.include_router(security_privacy_ui_router)
    app.include_router(monitoring_router)
    app.include_router(monitoring_ui_router)
    app.include_router(go_live_router)
    app.include_router(go_live_ui_router)
    app.include_router(migration_onboarding_router)
    app.include_router(migration_onboarding_ui_router)
    app.include_router(phase0_discovery_router)
    app.include_router(phase0_discovery_ui_router)
    app.include_router(phase1_identity_intake_case_router)
    app.include_router(phase1_identity_intake_case_ui_router)
    app.include_router(phase2_inventory_safety_donations_router)
    app.include_router(phase2_inventory_safety_donations_ui_router)
    app.include_router(phase3_distribution_fulfillment_router)
    app.include_router(phase3_distribution_fulfillment_ui_router)
    app.include_router(purchasing_restocking_router)
    app.include_router(purchasing_restocking_ui_router)
    app.include_router(execution_rules_router)
    app.include_router(execution_rules_ui_router)
    app.include_router(workflow_discovery_router)
    app.include_router(workflow_discovery_ui_router)
    app.include_router(ci_recovery_router)
    app.include_router(ci_recovery_ui_router)
    app.include_router(test_architecture_router)
    app.include_router(test_architecture_ui_router)
    app.include_router(household_identity_router)
    app.include_router(household_identity_ui_router)
    app.include_router(intake_workflow_router)
    app.include_router(intake_workflow_ui_router)
    app.include_router(ui_router)
    return app


app = create_app()
