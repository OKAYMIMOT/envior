"""Service layer for PR QA-40 — Big Bear Staff Experience and Accessibility."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any
from uuid import uuid4

from app.staff_ux_models import (
    AccessibilityAuditReport,
    AccessibilityCheckItem,
    FriendlyFeedbackMessage,
    FormSmartDefaults,
    NavItem,
    StaffDashboardSummary,
    StaffRole,
    StaffWorkflow,
    StaffWorkflowStep,
    UsabilityBlocker,
    UsabilityBlockerCreate,
)

# Simplified navigation: keeps ordinary staff screens to 5-6 clear destinations
_NAV_CATALOG: list[NavItem] = [
    NavItem(
        id="staff_hub",
        label="Staff Home",
        href="/staff",
        description="Your daily tasks, quick actions, and guided checklists.",
        roles=[
            "pantry_staff",
            "intake_worker",
            "distribution_lead",
            "inventory_clerk",
            "case_manager",
            "volunteer",
            "admin",
        ],
        shortcut_key="Alt+1",
        priority=1,
    ),
    NavItem(
        id="intake",
        label="Check In Household",
        href="/ui/intake",
        description="Register or check in a visiting household with minimal typing.",
        roles=["pantry_staff", "intake_worker", "case_manager", "volunteer", "admin"],
        shortcut_key="Alt+2",
        priority=2,
    ),
    NavItem(
        id="inventory",
        label="Food Inventory",
        href="/ui",
        description="Receive food lots and check what is expiring soon (FEFO).",
        roles=["pantry_staff", "inventory_clerk", "distribution_lead", "admin"],
        shortcut_key="Alt+3",
        priority=3,
    ),
    NavItem(
        id="distributions",
        label="Pack & Distribute",
        href="/ui/distributions",
        description="Prepare household food boxes and complete pickup handoffs.",
        roles=["pantry_staff", "distribution_lead", "volunteer", "admin"],
        shortcut_key="Alt+4",
        priority=4,
    ),
    NavItem(
        id="referrals",
        label="Partner Referrals",
        href="/referrals",
        description="Connect households with community partners when they consent.",
        roles=["pantry_staff", "case_manager", "intake_worker", "admin"],
        shortcut_key="Alt+5",
        priority=5,
    ),
    NavItem(
        id="training",
        label="Staff & Training",
        href="/ui/training",
        description="Check food safety and civil rights training status.",
        roles=["pantry_staff", "volunteer", "admin"],
        shortcut_key="Alt+6",
        priority=6,
    ),
]

_WORKFLOW_CATALOG: list[StaffWorkflow] = [
    StaffWorkflow(
        workflow_id="wf-checkin-household",
        title="Check In a Visiting Household",
        summary="Record a household visit in under 60 seconds using smart defaults.",
        roles=["pantry_staff", "intake_worker", "volunteer", "admin"],
        reduces_entry_notes=(
            "Pre-fills today's date, Big Bear Main Pantry site, and household size = 1."
        ),
        steps=[
            StaffWorkflowStep(
                step_number=1,
                title="Confirm household name or ID",
                action_label="Open Check-In",
                route="/ui/intake",
                estimated_seconds=20,
                required_fields=["household_name"],
                auto_filled_fields=["visit_date", "site_location", "household_size"],
            ),
            StaffWorkflowStep(
                step_number=2,
                title="Save visit and review confirmation",
                action_label="Save Check-In",
                route="/ui/intake",
                estimated_seconds=15,
                required_fields=[],
                auto_filled_fields=["recorded_by", "status"],
            ),
        ],
    ),
    StaffWorkflow(
        workflow_id="wf-receive-food",
        title="Receive a Food Delivery",
        summary="Log incoming pantry stock so oldest items are used first (FEFO).",
        roles=["pantry_staff", "inventory_clerk", "admin"],
        reduces_entry_notes=(
            "Pre-fills Dry Pantry location, unit = lbs, and today's receive date."
        ),
        steps=[
            StaffWorkflowStep(
                step_number=1,
                title="Enter item name, quantity, and expiration date",
                action_label="Open Inventory",
                route="/ui",
                estimated_seconds=30,
                required_fields=["item_name", "quantity", "expiration_date"],
                auto_filled_fields=["storage_location", "unit", "received_date"],
            ),
            StaffWorkflowStep(
                step_number=2,
                title="Confirm lot appears in FEFO list",
                action_label="Verify Lot",
                route="/ui",
                estimated_seconds=10,
                required_fields=[],
                auto_filled_fields=["lot_status"],
            ),
        ],
    ),
    StaffWorkflow(
        workflow_id="wf-pack-box",
        title="Pack & Hand Off a Food Box",
        summary="Build a household package and mark pickup complete.",
        roles=["pantry_staff", "distribution_lead", "volunteer", "admin"],
        reduces_entry_notes=(
            "Pre-selects standard family template and active distribution event."
        ),
        steps=[
            StaffWorkflowStep(
                step_number=1,
                title="Select household and standard box template",
                action_label="Open Pack & Distribute",
                route="/ui/distributions",
                estimated_seconds=25,
                required_fields=["household_id"],
                auto_filled_fields=["distribution_date", "box_template", "site_location"],
            ),
            StaffWorkflowStep(
                step_number=2,
                title="Click Complete when handed to household",
                action_label="Mark Complete",
                route="/ui/distributions",
                estimated_seconds=10,
                required_fields=[],
                auto_filled_fields=["completed_at"],
            ),
        ],
    ),
]

_ERROR_MAP: dict[str, tuple[str, str, str]] = {
    "missing_required_field": (
        "A required detail is missing",
        "Please fill in the highlighted box before saving.",
        "Check the field marked Required and try saving again.",
    ),
    "insufficient_stock": (
        "Not enough food on hand for that amount",
        "The quantity requested is higher than what is currently available in the pantry.",
        "Lower the quantity or pick a different available item.",
    ),
    "permission_denied": (
        "Your current role cannot make this change",
        "This action is limited to a supervisor or another staff role.",
        "Switch to the right role if authorized, or ask the shift lead for help.",
    ),
    "not_found": (
        "We could not find that record",
        "The item or household may have already been removed or the ID has a typo.",
        "Refresh the list and select the record again.",
    ),
    "network_error": (
        "Connection hiccup — nothing was lost",
        "The pantry server did not respond right away.",
        "Wait a few seconds and click Save again.",
    ),
    "missing_consent": (
        "Client permission is required first",
        "External referrals cannot be shared without the household's explicit consent.",
        "Confirm consent with the client and check the Consent box before submitting.",
    ),
}

_BLOCKERS: list[UsabilityBlocker] = [
    UsabilityBlocker(
        blocker_id="ux-001",
        area="navigation",
        description="Too many technical module links made it hard for volunteers to find check-in.",
        severity="high",
        status="resolved",
        resolution="Added simplified role-based Staff Home navigation with 4-6 plain-language links and Alt+1..6 shortcuts.",
    ),
    UsabilityBlocker(
        blocker_id="ux-002",
        area="error_messages",
        description="Raw HTTP 422/500 JSON errors confused pantry staff during form entry.",
        severity="high",
        status="resolved",
        resolution="Added plain-language error translator with clear next steps and hidden technical details.",
    ),
    UsabilityBlocker(
        blocker_id="ux-003",
        area="accessibility",
        description="Keyboard users lacked a skip-to-content link and visible focus indicators.",
        severity="high",
        status="resolved",
        resolution="Added skip-to-main-content link, 3px :focus-visible rings, and ARIA live regions.",
    ),
]


def get_simplified_navigation(role: StaffRole = "pantry_staff") -> list[NavItem]:
    """Return role-filtered, plain-language navigation items ordered by priority."""
    items = [item for item in _NAV_CATALOG if role in item.roles]
    return sorted(items, key=lambda i: i.priority)


def list_staff_workflows(role: StaffRole | None = None) -> list[StaffWorkflow]:
    """Return guided workflows filtered by role when provided."""
    if role is None:
        return list(_WORKFLOW_CATALOG)
    return [wf for wf in _WORKFLOW_CATALOG if role in wf.roles]


def get_form_defaults(form_id: str, staff_name: str = "Pantry Staff") -> FormSmartDefaults:
    """Return smart defaults to minimize repetitive data entry for ordinary tasks."""
    today = date.today().isoformat()
    catalog: dict[str, FormSmartDefaults] = {
        "quick_checkin": FormSmartDefaults(
            form_id="quick_checkin",
            title="Quick Household Check-In",
            defaults={
                "visit_date": today,
                "site_location": "Big Bear Main Pantry",
                "household_size": 1,
                "recorded_by": staff_name,
            },
            field_hints={
                "household_name": "Enter first and last name (or household ID).",
                "household_size": "Defaults to 1 — change only if more people are in the household.",
                "visit_date": "Automatically set to today.",
            },
            required_fields=["household_name"],
            optional_fields=["notes", "dietary_preference"],
        ),
        "receive_lot": FormSmartDefaults(
            form_id="receive_lot",
            title="Receive Food Delivery",
            defaults={
                "received_date": today,
                "storage_location": "Dry Pantry",
                "unit": "lbs",
                "recorded_by": staff_name,
            },
            field_hints={
                "item_name": "Common food name, e.g., Canned Black Beans.",
                "quantity": "Number of units received.",
                "expiration_date": "Use the earliest date printed on the case.",
            },
            required_fields=["item_name", "quantity", "expiration_date"],
            optional_fields=["donor_name", "lot_number"],
        ),
        "pack_box": FormSmartDefaults(
            form_id="pack_box",
            title="Pack Household Food Box",
            defaults={
                "distribution_date": today,
                "site_location": "Big Bear Main Pantry",
                "box_template": "Standard Family Box",
                "packed_by": staff_name,
            },
            field_hints={
                "household_id": "Scan or type the household ID from Check-In.",
                "box_template": "Pre-selected for fastest packing.",
            },
            required_fields=["household_id"],
            optional_fields=["special_notes"],
        ),
    }
    if form_id not in catalog:
        raise KeyError(f"Unknown form_id: {form_id}")
    return catalog[form_id]


def translate_error(
    error_code: str,
    field: str | None = None,
    context: str | None = None,
) -> FriendlyFeedbackMessage:
    """Convert a technical error code into calm, actionable staff language."""
    title, message, next_step = _ERROR_MAP.get(
        error_code,
        (
            "Something did not save",
            "We ran into an unexpected issue while completing your request.",
            "Please try once more. If it happens again, let the shift lead know.",
        ),
    )
    if field:
        message = f"{message} (Field: {field.replace('_', ' ').title()})"
    if context:
        next_step = f"{next_step} ({context})"
    return FriendlyFeedbackMessage(
        code=error_code,
        severity="error",
        title=title,
        plain_language_message=message,
        next_step=next_step,
        technical_details_hidden=True,
    )


def build_confirmation(
    action: str,
    subject: str,
    next_step: str | None = None,
) -> FriendlyFeedbackMessage:
    """Build a clear, reassuring confirmation message after a staff action."""
    clean_action = action.replace("_", " ").strip().capitalize()
    return FriendlyFeedbackMessage(
        code=f"confirmed_{action}",
        severity="success",
        title=f"{clean_action} saved",
        plain_language_message=f"{subject} has been recorded successfully.",
        next_step=next_step or "You are ready for the next household or task.",
        technical_details_hidden=True,
    )


def list_usability_blockers() -> list[UsabilityBlocker]:
    """Return all tracked usability blockers."""
    return list(_BLOCKERS)


def report_usability_blocker(payload: UsabilityBlockerCreate) -> UsabilityBlocker:
    """Log a new usability blocker from staff testing."""
    blocker = UsabilityBlocker(
        blocker_id=f"ux-{uuid4().hex[:6]}",
        area=payload.area,
        description=payload.description,
        severity=payload.severity,
        status="open",
    )
    _BLOCKERS.append(blocker)
    return blocker


def resolve_usability_blocker(blocker_id: str, resolution: str) -> UsabilityBlocker:
    """Mark an existing usability blocker as resolved."""
    for blocker in _BLOCKERS:
        if blocker.blocker_id == blocker_id:
            blocker.status = "resolved"
            blocker.resolution = resolution
            blocker.updated_at = datetime.now(timezone.utc)
            return blocker
    raise KeyError(f"Usability blocker not found: {blocker_id}")


def run_accessibility_audit(html_content: str) -> AccessibilityAuditReport:
    """Verify key WCAG 2.1 AA and staff-usability markers in rendered HTML."""
    checks_spec: list[tuple[str, Any, str, str, bool, str]] = [
        (
            "a11y-lang",
            "screen_reader",
            "Document specifies primary language",
            "WCAG 3.1.1",
            'lang="en"' in html_content,
            'Found <html lang="en">',
        ),
        (
            "a11y-skip-link",
            "keyboard",
            "Skip-to-main-content link present for keyboard navigation",
            "WCAG 2.4.1",
            'href="#main-content"' in html_content and 'id="main-content"' in html_content,
            "Skip link targets #main-content landmark",
        ),
        (
            "a11y-focus-visible",
            "keyboard",
            "High-visibility keyboard focus indicator defined",
            "WCAG 2.4.7",
            ":focus-visible" in html_content,
            "CSS :focus-visible outline rule present",
        ),
        (
            "a11y-nav-landmark",
            "screen_reader",
            "Primary navigation has accessible aria-label",
            "WCAG 1.3.1",
            "<nav" in html_content and "aria-label=" in html_content,
            "Semantic <nav aria-label=...> present",
        ),
        (
            "a11y-live-regions",
            "feedback",
            "Status and error banners announce updates to screen readers",
            "WCAG 4.1.3",
            'role="status"' in html_content
            and 'aria-live="polite"' in html_content
            and 'role="alert"' in html_content,
            "Live status and alert regions present",
        ),
        (
            "a11y-loading-state",
            "feedback",
            "Loading state communicates busy status via aria-busy",
            "WCAG 4.1.2",
            "aria-busy" in html_content,
            "aria-busy loading state handling present",
        ),
        (
            "a11y-form-labels",
            "forms",
            "Form controls have explicit associated labels",
            "WCAG 3.3.2",
            "<label for=" in html_content and "aria-describedby=" in html_content,
            "Explicit <label for=...> and aria-describedby hints present",
        ),
        (
            "a11y-responsive",
            "responsive",
            "Responsive layout adapts for tablets and mobile screens",
            "WCAG 1.4.10",
            "@media (max-width:" in html_content and "min-height: 44px" in html_content,
            "Responsive breakpoint and 44px touch targets present",
        ),
    ]

    checks = [
        AccessibilityCheckItem(
            check_id=cid,
            category=cat,
            criterion=crit,
            wcag_ref=wcag,
            passed=passed,
            evidence=ev if passed else f"Missing requirement: {crit}",
        )
        for cid, cat, crit, wcag, passed, ev in checks_spec
    ]
    passed_count = sum(1 for c in checks if c.passed)
    blockers = [c.criterion for c in checks if not c.passed]
    return AccessibilityAuditReport(
        overall_passed=len(blockers) == 0,
        total_checks=len(checks),
        passed_checks=passed_count,
        blockers=blockers,
        checks=checks,
    )


def get_staff_dashboard(
    role: StaffRole = "pantry_staff",
    staff_name: str = "Pantry Staff",
    html_content: str = "",
) -> StaffDashboardSummary:
    """Assemble a clear, low-clutter dashboard summary for pantry staff."""
    nav = get_simplified_navigation(role)
    primary = [item for item in nav if item.id != "staff_hub"][:3]
    workflows = list_staff_workflows(role)
    open_blockers = sum(1 for b in _BLOCKERS if b.status == "open")
    audit = run_accessibility_audit(html_content) if html_content else None
    return StaffDashboardSummary(
        role=role,
        greeting=f"Welcome, {staff_name}. Choose a task below to get started.",
        primary_actions=primary,
        simplified_nav=nav,
        quick_workflows=workflows,
        open_blockers_count=open_blockers,
        accessibility_ready=audit.overall_passed if audit else True,
    )
