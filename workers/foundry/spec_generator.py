"""12-Document Architecture & Implementation Specification Generator (PR 6).

Generates a complete, internally consistent, dependency-ordered engineering
specification package for any validated, accepted Discovery opportunity.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict

from packages.frontier.opportunity_validation import (
    OpportunityCandidate,
    OpportunityValidationReport,
    ValidationDecision,
)

REQUIRED_SPEC_DOCUMENTS: tuple[str, ...] = (
    "PROBLEM_DOSSIER.md",
    "RESEARCH_EVIDENCE.md",
    "PRODUCT_REQUIREMENTS.md",
    "ARCHITECTURE.md",
    "DATA_MODEL.md",
    "SECURITY_AND_PRIVACY.md",
    "UI_UX_SPECIFICATION.md",
    "TEST_STRATEGY.md",
    "ROADMAP.md",
    "PRS.md",
    "ACCEPTANCE_CRITERIA.md",
    "KNOWN_RISKS.md",
)


class EngineeringSpecPackage(BaseModel):
    model_config = ConfigDict(frozen=True)

    opportunity_id: str
    title: str
    documents: dict[str, str]

    def write_to_directory(self, output_dir: Path) -> list[Path]:
        output_dir.mkdir(parents=True, exist_ok=True)
        written: list[Path] = []
        for name, content in self.documents.items():
            target = output_dir / name
            target.write_text(content, encoding="utf-8")
            written.append(target)
        return written


class EngineeringSpecGenerator:
    """Produces all 12 implementation-ready documents for an accepted opportunity."""

    def generate(
        self,
        candidate: OpportunityCandidate,
        report: OpportunityValidationReport,
    ) -> EngineeringSpecPackage:
        if report.decision != ValidationDecision.ACCEPTED:
            raise ValueError(
                f"Cannot generate engineering specs for rejected opportunity "
                f"'{candidate.opportunity_id}': {report.explanation}"
            )

        stakeholders = ", ".join(candidate.affected_stakeholders)
        sources_md = "\n".join(
            f"- `{s.source_id}` ({s.origin}) — reliability={s.reliability:.2f}, freshness={s.freshness_days}d"
            for s in candidate.sources
        )
        uncertainties_md = "\n".join(f"- {u}" for u in candidate.uncertainty_notes)
        counter_md = (
            "\n".join(f"- {c}" for c in candidate.counterevidence)
            if candidate.counterevidence
            else "- None recorded."
        )

        docs: dict[str, str] = {
            "PROBLEM_DOSSIER.md": (
                f"# Problem Dossier — {candidate.title}\n\n"
                f"- **Opportunity ID:** `{candidate.opportunity_id}`\n"
                f"- **Problem Statement:** {candidate.problem_statement}\n"
                f"- **Root Cause:** {candidate.root_cause}\n"
                f"- **Affected Stakeholders:** {stakeholders}\n"
                f"- **Rank Score:** `{report.rank_score}` | **ROI:** `{report.roi_ratio}x`\n"
            ),
            "RESEARCH_EVIDENCE.md": (
                f"# Research Evidence — {candidate.title}\n\n"
                f"## Independent Sources ({report.independent_source_count})\n{sources_md}\n\n"
                f"## Counterevidence\n{counter_md}\n\n"
                f"## Uncertainty Notes\n{uncertainties_md}\n"
            ),
            "PRODUCT_REQUIREMENTS.md": (
                f"# Product Requirements — {candidate.title}\n\n"
                f"- Target Users: {stakeholders}\n"
                f"- Core Workflow: Address '{candidate.problem_statement}' with auditable state and APIs.\n"
                f"- Measurable Value: Save ~{candidate.estimated_time_saved_hours_per_month:.1f} hrs/month "
                f"(~${candidate.estimated_annual_benefit_usd:,.0f}/yr).\n"
            ),
            "ARCHITECTURE.md": (
                f"# Architecture — {candidate.title}\n\n"
                "- **API Layer:** FastAPI versioned REST (`/api/v1/...`) with OpenAPI schema.\n"
                "- **Persistence:** SQLite WAL / PostgreSQL with atomic transactions.\n"
                "- **Isolation:** Fail-closed Docker sandbox for untrusted build/test execution.\n"
            ),
            "DATA_MODEL.md": (
                f"# Data Model — {candidate.title}\n\n"
                "- `records` (id, tenant_id, payload_json, sha256, created_at, updated_at)\n"
                "- `audit_events` (event_id, actor, tenant_id, action, status, timestamp)\n"
            ),
            "SECURITY_AND_PRIVACY.md": (
                f"# Security & Privacy — {candidate.title}\n\n"
                "- Server-side bearer token auth; reject caller-spoofed tenant headers (403).\n"
                "- Role-based least privilege (viewer / researcher / operator / admin).\n"
                "- Zero unsafe deserialization (`pickle` forbidden); secret redaction on all logs.\n"
            ),
            "UI_UX_SPECIFICATION.md": (
                f"# UI/UX Specification — {candidate.title}\n\n"
                "- Design tokens governed by root `DESIGN.md`.\n"
                "- Mandatory Rule 001 gate: every `<button>`, `<a>`, and `fetch('/api/...')` verified live.\n"
            ),
            "TEST_STRATEGY.md": (
                f"# Test Strategy — {candidate.title}\n\n"
                "- Unit tests: schema validation, authz, persistence restart recovery.\n"
                "- Integration tests: correlated API round trips & idempotency.\n"
                "- E2E tests: Playwright headless Chromium audit with 0 uncaught page errors.\n"
            ),
            "ROADMAP.md": (
                f"# Roadmap — {candidate.title}\n\n"
                "1. **Phase 1:** Core data model, SQLite WAL persistence, and authz.\n"
                "2. **Phase 2:** Domain workflows, API endpoints, and UI dashboard.\n"
                "3. **Phase 3:** Independent evaluation, security gate, and deployment.\n"
            ),
            "PRS.md": (
                f"# PR Execution Plan — {candidate.title}\n\n"
                "- **PR 1 (no deps):** Data model, migrations, and atomic persistence.\n"
                "- **PR 2 (depends on PR 1):** Authenticated REST API and RBAC.\n"
                "- **PR 3 (depends on PR 2):** UI implementation, `DESIGN.md`, and Playwright E2E.\n"
            ),
            "ACCEPTANCE_CRITERIA.md": (
                f"# Acceptance Criteria — {candidate.title}\n\n"
                "- [ ] All 12 specification documents present and internally consistent.\n"
                "- [ ] `ruff check`, `mypy --strict`, `pytest`, and UI integrity gates pass.\n"
                "- [ ] State survives full service restart with SHA-256 integrity verification.\n"
            ),
            "KNOWN_RISKS.md": (
                f"# Known Risks — {candidate.title}\n\n"
                f"## Uncertainties\n{uncertainties_md}\n\n"
                f"## Counterevidence & Mitigations\n{counter_md}\n"
            ),
        }

        return EngineeringSpecPackage(
            opportunity_id=candidate.opportunity_id,
            title=candidate.title,
            documents=docs,
        )
