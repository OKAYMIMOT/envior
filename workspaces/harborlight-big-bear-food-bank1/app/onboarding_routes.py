"""Onboarding & User Documentation API routes (PR QA-41)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/v1/onboarding", tags=["onboarding"])

DOCS_USER_DIR = Path(__file__).resolve().parent.parent / "docs" / "user"

GUIDE_CATALOG: list[dict[str, str]] = [
    {
        "slug": "administrator",
        "filename": "ADMINISTRATOR_GUIDE.md",
        "title": "Administrator Guide",
        "audience": "Organization Administrator / Pantry Director",
        "primary_routes": "/, /monitoring, /security, /compliance, /reporting, /disaster-recovery",
    },
    {
        "slug": "staff",
        "filename": "STAFF_GUIDE.md",
        "title": "Staff Guide",
        "audience": "All Big Bear Food Bank Staff & Shift Leads",
        "primary_routes": "/, /ui, /intake, /distributions, /referrals, /training, /onboarding",
    },
    {
        "slug": "intake",
        "filename": "INTAKE_GUIDE.md",
        "title": "Intake Guide",
        "audience": "Intake Volunteers & Check-In Staff",
        "primary_routes": "/intake, /ui/intake",
    },
    {
        "slug": "inventory",
        "filename": "INVENTORY_GUIDE.md",
        "title": "Inventory Guide",
        "audience": "Inventory & Receiving Specialists, Food Safety Lead",
        "primary_routes": "/donations",
    },
    {
        "slug": "distribution",
        "filename": "DISTRIBUTION_GUIDE.md",
        "title": "Distribution Guide",
        "audience": "Distribution Coordinators / Shift Leads & Packing Volunteers",
        "primary_routes": "/distributions, /ui/distributions",
    },
    {
        "slug": "volunteer",
        "filename": "VOLUNTEER_GUIDE.md",
        "title": "Volunteer Guide",
        "audience": "All Rotating & Regular Volunteers",
        "primary_routes": "/training, /ui/training, /onboarding, /intake, /distributions",
    },
    {
        "slug": "troubleshooting",
        "filename": "TROUBLESHOOTING_GUIDE.md",
        "title": "Troubleshooting Guide",
        "audience": "All Staff, Shift Leads, and Administrators",
        "primary_routes": "/health, /monitoring, /ui/monitoring, /disaster-recovery",
    },
    {
        "slug": "emergency",
        "filename": "EMERGENCY_PROCEDURES.md",
        "title": "Emergency Procedures",
        "audience": "All Staff, Volunteers, Shift Leads, and Administrators",
        "primary_routes": "/disaster-recovery, /monitoring, /communications, /security",
    },
]

ROLE_CHECKLISTS: dict[str, list[str]] = {
    "administrator": [
        "Verify /health and /monitoring report healthy status",
        "Review organization profile and sites in /api/v1/organization",
        "Assign least-privilege roles via /security (/ui/security)",
        "Verify backup and restore readiness in /disaster-recovery",
        "Review compliance and reporting dashboards (/compliance, /reporting)",
    ],
    "staff": [
        "Activate individual staff account (no shared credentials)",
        "Verify assigned role matches shift responsibilities",
        "Complete required modules in /training (/ui/training)",
        "Review daily pre-opening, service, and end-of-day reconciliation workflow",
    ],
    "intake": [
        "Complete Intake Guide and Client Privacy & Dignity module",
        "Practice returning household lookup in /intake (/ui/intake)",
        "Practice new walk-in household registration with minimal PII",
        "Know how to escalate frequency exceptions to the Shift Lead",
    ],
    "inventory": [
        "Complete Inventory Guide and Food Safety Basics module",
        "Practice logging CAPSBC deliveries and local donations (/donations)",
        "Verify FEFO rotation pull workflow and daily temperature logs",
        "Practice quarantine flagging and physical isolation procedure",
    ],
    "distribution": [
        "Open and close a distribution session in /distributions (/ui/distributions)",
        "Fulfill household packages with dietary/allergy checks",
        "Log substitutions and verify end-of-day reconciliation",
    ],
    "volunteer": [
        "Complete Volunteer Orientation and Food Safety Basics in /training",
        "Confirm assigned station (Intake, Sorting, or Packing) with Shift Lead",
        "Review least-privilege privacy boundaries and emergency escalation",
    ],
}


@router.get("/guides")
def list_guides() -> dict[str, Any]:
    """List all available user documentation guides and their availability."""
    items = []
    for entry in GUIDE_CATALOG:
        path = DOCS_USER_DIR / entry["filename"]
        items.append(
            {
                **entry,
                "exists": path.is_file(),
                "path": f"docs/user/{entry['filename']}",
            }
        )
    return {"total": len(items), "guides": items}


@router.get("/guides/{slug}")
def get_guide(slug: str) -> dict[str, Any]:
    """Return the full markdown content of a specific user guide."""
    match = next((g for g in GUIDE_CATALOG if g["slug"] == slug), None)
    if match is None:
        raise HTTPException(status_code=404, detail=f"Guide '{slug}' not found")
    path = DOCS_USER_DIR / match["filename"]
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"Guide file '{match['filename']}' missing")
    return {
        **match,
        "path": f"docs/user/{match['filename']}",
        "content": path.read_text(encoding="utf-8"),
    }


@router.get("/checklists")
def list_checklists() -> dict[str, Any]:
    """Return role-based onboarding checklists for Big Bear Food Bank staff."""
    return {"roles": list(ROLE_CHECKLISTS.keys()), "checklists": ROLE_CHECKLISTS}


@router.get("/checklists/{role}")
def get_role_checklist(role: str) -> dict[str, Any]:
    """Return the onboarding checklist for a specific operational role."""
    normalized = role.strip().lower()
    if normalized not in ROLE_CHECKLISTS:
        raise HTTPException(status_code=404, detail=f"Checklist for role '{role}' not found")
    return {"role": normalized, "steps": ROLE_CHECKLISTS[normalized]}
