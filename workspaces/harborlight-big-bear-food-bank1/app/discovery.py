"""Operational Discovery data loader and structured registry for PR QA-23.

Strictly separates publicly documented information (with sources) from
unverified items that require direct confirmation from Big Bear Food Bank.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent
DOCS_PRODUCTION_DIR = WORKSPACE_ROOT / "docs" / "production"

REQUIRED_DISCOVERY_DOCS: list[dict[str, str]] = [
    {
        "slug": "operational-requirements",
        "filename": "BIG_BEAR_OPERATIONAL_REQUIREMENTS.md",
        "title": "Big Bear Operational Requirements",
        "category": "operations",
    },
    {
        "slug": "role-matrix",
        "filename": "BIG_BEAR_ROLE_MATRIX.md",
        "title": "Big Bear Role Matrix",
        "category": "governance",
    },
    {
        "slug": "intake-specification",
        "filename": "BIG_BEAR_INTAKE_SPECIFICATION.md",
        "title": "Big Bear Intake Specification",
        "category": "intake",
    },
    {
        "slug": "distribution-specification",
        "filename": "BIG_BEAR_DISTRIBUTION_SPECIFICATION.md",
        "title": "Big Bear Distribution Specification",
        "category": "distribution",
    },
    {
        "slug": "inventory-specification",
        "filename": "BIG_BEAR_INVENTORY_SPECIFICATION.md",
        "title": "Big Bear Inventory Specification",
        "category": "inventory",
    },
    {
        "slug": "compliance-matrix",
        "filename": "BIG_BEAR_COMPLIANCE_MATRIX.md",
        "title": "Big Bear Compliance Matrix",
        "category": "compliance",
    },
    {
        "slug": "acceptance-criteria",
        "filename": "BIG_BEAR_ACCEPTANCE_CRITERIA.md",
        "title": "Big Bear Acceptance Criteria",
        "category": "acceptance",
    },
]

VERIFICATION_PUBLIC = "publicly_documented"
VERIFICATION_UNVERIFIED = "unverified_requires_org_confirmation"

DISCOVERY_REQUIREMENTS: list[dict[str, Any]] = [
    {
        "id": "REQ-01",
        "domain": "organization",
        "statement": "Service area covers Big Bear Valley in San Bernardino County, CA (America/Los_Angeles).",
        "verification_status": VERIFICATION_PUBLIC,
        "source": "sbcounty.gov, bvchd.com",
        "target_pr": "PR QA-24",
    },
    {
        "id": "REQ-02",
        "domain": "organization",
        "statement": "Official legal entity name, EIN, and primary Harborlight tenant operator.",
        "verification_status": VERIFICATION_UNVERIFIED,
        "source": "Pending organization confirmation",
        "target_pr": "PR QA-24",
    },
    {
        "id": "REQ-03",
        "domain": "distribution",
        "statement": "Known local distribution windows include Wednesday (The Journey Church / Foursquare) and Thursday/Sunday (Believer's Chapel), plus CAPSBC mobile drops.",
        "verification_status": VERIFICATION_PUBLIC,
        "source": "sbcounty.gov, bvchd.com, thejourneychurchbigbear.com, capsbc.org",
        "target_pr": "PR QA-24",
    },
    {
        "id": "REQ-04",
        "domain": "intake",
        "statement": "Pre-distribution walk-in sign-up windows occur ahead of food distribution (e.g., 9:00 AM / 11:00 AM).",
        "verification_status": VERIFICATION_PUBLIC,
        "source": "sbcounty.gov, thejourneychurchbigbear.com",
        "target_pr": "PR QA-25",
    },
    {
        "id": "REQ-05",
        "domain": "intake",
        "statement": "Photo ID, proof of residency, proxy pickup, and visit frequency policies.",
        "verification_status": VERIFICATION_UNVERIFIED,
        "source": "Pending organization confirmation (do not require ID unless confirmed)",
        "target_pr": "PR QA-25",
    },
    {
        "id": "REQ-06",
        "domain": "inventory",
        "statement": "Regional supply partnership via Community Action Partnership of San Bernardino County (CAPSBC).",
        "verification_status": VERIFICATION_PUBLIC,
        "source": "capsbc.org, ca.gov, cafoodbanks.org",
        "target_pr": "PR QA-26",
    },
    {
        "id": "REQ-07",
        "domain": "inventory",
        "statement": "On-site refrigeration/freezer units, storage locations, and weight vs. unit tracking preference.",
        "verification_status": VERIFICATION_UNVERIFIED,
        "source": "Pending organization confirmation",
        "target_pr": "PR QA-26 / PR QA-27",
    },
    {
        "id": "REQ-08",
        "domain": "distribution",
        "statement": "Distribution model (drive-thru, pre-packed box, or client choice) and household-size package rules.",
        "verification_status": VERIFICATION_UNVERIFIED,
        "source": "Pending organization confirmation",
        "target_pr": "PR QA-28",
    },
    {
        "id": "REQ-09",
        "domain": "compliance",
        "statement": "CAPSBC administers USDA TEFAP in San Bernardino County; California Retail Food Code governs perishable food safety.",
        "verification_status": VERIFICATION_PUBLIC,
        "source": "capsbc.org, ca.gov, sbcounty.gov",
        "target_pr": "PR QA-29",
    },
    {
        "id": "REQ-10",
        "domain": "compliance",
        "statement": "Active TEFAP sub-recipient agreement, record retention period, and San Bernardino County EHS permit class.",
        "verification_status": VERIFICATION_UNVERIFIED,
        "source": "Pending organization confirmation",
        "target_pr": "PR QA-29",
    },
]

IMPLEMENTATION_GAPS: list[dict[str, str]] = [
    {
        "id": "GAP-01",
        "area": "Organization Configuration",
        "target_pr": "PR QA-24",
        "severity": "high",
        "current_state": "Not yet configured in workspace",
        "target_state": "Configurable org profile, sites, schedules, categories, policies without hardcoded rules",
        "blocker": "Q-01: Confirm primary legal entity, sites, and operating hours",
    },
    {
        "id": "GAP-02",
        "area": "Household & Walk-In Intake",
        "target_pr": "PR QA-25",
        "severity": "high",
        "current_state": "Not yet implemented in workspace",
        "target_state": "Minimal-PII walk-in intake, household lookup, duplicate detection, consent preferences",
        "blocker": "Q-02: Confirm ID/residency and visit frequency policy",
    },
    {
        "id": "GAP-03",
        "area": "Inventory & FEFO Traceability",
        "target_pr": "PR QA-26",
        "severity": "high",
        "current_state": "Not yet implemented in workspace",
        "target_state": "Lot/expiration tracking, FEFO allocation, donations, adjustments, reconciliation",
        "blocker": "Q-03: Confirm storage locations and weight/unit tracking model",
    },
    {
        "id": "GAP-04",
        "area": "Food Safety & Cold Chain",
        "target_pr": "PR QA-27",
        "severity": "high",
        "current_state": "Not yet implemented in workspace",
        "target_state": "Refrigeration/freezer logs, out-of-range alerts, quarantine and recall workflows",
        "blocker": "Q-03: Confirm on-site equipment and county EHS inspection cadence",
    },
    {
        "id": "GAP-05",
        "area": "Distribution Package Builder",
        "target_pr": "PR QA-28",
        "severity": "medium",
        "current_state": "Not yet implemented in workspace",
        "target_state": "Household-sized package templates, shortage substitutions, atomic inventory deduction",
        "blocker": "Q-04: Confirm package sizing rules and distribution model",
    },
    {
        "id": "GAP-06",
        "area": "USDA, TEFAP & Compliance Support",
        "target_pr": "PR QA-29",
        "severity": "high",
        "current_state": "Not yet implemented in workspace",
        "target_state": "Configurable TEFAP self-attestation, monthly CAPSBC/EHS exports, audit logs",
        "blocker": "Q-05: Confirm active TEFAP sub-recipient agreement and report format",
    },
]

OPEN_QUESTIONS: list[dict[str, str]] = [
    {
        "id": "Q-01",
        "blocking_pr": "PR QA-24",
        "owner": "Big Bear Food Bank Leadership",
        "question": "What is the exact legal entity name, EIN, primary contact, and authoritative list of distribution sites?",
        "status": "open",
    },
    {
        "id": "Q-02",
        "blocking_pr": "PR QA-25",
        "owner": "Pantry Coordinator",
        "question": "Are photo ID or proof of Big Bear Valley residency required, optional, or prohibited under TEFAP?",
        "status": "open",
    },
    {
        "id": "Q-03",
        "blocking_pr": "PR QA-26 / PR QA-27",
        "owner": "Inventory & Food Safety Lead",
        "question": "What refrigeration, freezer, and dry-storage units exist on-site, and what temperature cadence is required?",
        "status": "open",
    },
    {
        "id": "Q-04",
        "blocking_pr": "PR QA-28",
        "owner": "Distribution Coordinator",
        "question": "How are household package quantities determined (flat box, tiered by household size, or client choice)?",
        "status": "open",
    },
    {
        "id": "Q-05",
        "blocking_pr": "PR QA-29",
        "owner": "Compliance / CAPSBC Liaison",
        "question": "Does the organization hold an active TEFAP sub-recipient agreement with CAPSBC, and which monthly report formats apply?",
        "status": "open",
    },
]


def list_discovery_documents() -> list[dict[str, Any]]:
    """Return metadata and presence status for all 7 required PR QA-23 documents."""
    results: list[dict[str, Any]] = []
    for doc in REQUIRED_DISCOVERY_DOCS:
        path = DOCS_PRODUCTION_DIR / doc["filename"]
        exists = path.is_file()
        size_bytes = path.stat().st_size if exists else 0
        results.append(
            {
                **doc,
                "path": f"docs/production/{doc['filename']}",
                "exists": exists,
                "size_bytes": size_bytes,
            }
        )
    return results


def get_discovery_document(slug: str) -> dict[str, Any] | None:
    """Load a single discovery document by slug."""
    for doc in REQUIRED_DISCOVERY_DOCS:
        if doc["slug"] == slug:
            path = DOCS_PRODUCTION_DIR / doc["filename"]
            if not path.is_file():
                return None
            return {
                **doc,
                "path": f"docs/production/{doc['filename']}",
                "content": path.read_text(encoding="utf-8"),
            }
    return None


def get_discovery_summary() -> dict[str, Any]:
    """Return high-level PR QA-23 operational discovery summary."""
    docs = list_discovery_documents()
    public_count = sum(
        1 for r in DISCOVERY_REQUIREMENTS if r["verification_status"] == VERIFICATION_PUBLIC
    )
    unverified_count = sum(
        1 for r in DISCOVERY_REQUIREMENTS if r["verification_status"] == VERIFICATION_UNVERIFIED
    )
    return {
        "pr_code": "PR QA-23",
        "title": "Big Bear Food Bank Operational Discovery",
        "phase": "Phase B — Big Bear Operational Discovery",
        "documents_total": len(docs),
        "documents_present": sum(1 for d in docs if d["exists"]),
        "requirements_total": len(DISCOVERY_REQUIREMENTS),
        "requirements_publicly_documented": public_count,
        "requirements_unverified": unverified_count,
        "gaps_total": len(IMPLEMENTATION_GAPS),
        "open_questions_total": len(OPEN_QUESTIONS),
        "assumptions_hardcoded": False,
    }
