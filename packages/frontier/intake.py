"""Research area and investigation intake planner for FRONTIER (PR 2.2)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from pydantic import BaseModel, Field

from packages.frontier.contracts import FrontierInvestigationInput

_GENERIC_DOMAINS = frozenset(
    {"general", "all", "anything", "everything", "unspecified", "misc", "other"}
)
_LOCATION_SENSITIVE_DOMAINS = frozenset(
    {
        "healthcare",
        "housing",
        "education",
        "transit",
        "transportation",
        "water",
        "energy",
        "agriculture",
        "labor",
        "policing",
        "zoning",
        "public_health",
    }
)
_TIME_SENSITIVE_DOMAINS = frozenset(
    {
        "ai",
        "artificial_intelligence",
        "software",
        "cybersecurity",
        "supply_chain",
        "finance",
        "fintech",
    }
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return str(uuid.uuid4())


def _is_unspecified(value: str) -> bool:
    return value.strip().lower() in {"", "unspecified", "unknown", "any", "none", "n/a"}


class ClarificationPrompt(BaseModel):
    """Clarification requested only when a missing variable materially changes the investigation."""

    variable: str = Field(min_length=1)
    question: str = Field(min_length=5)
    reason: str = Field(min_length=5)


class SourceStrategy(BaseModel):
    """Planned source types, search queries, and evidence standards."""

    primary_sources: list[str] = Field(min_length=1)
    secondary_sources: list[str] = Field(default_factory=list)
    search_queries: list[str] = Field(min_length=1)
    evidence_standards: list[str] = Field(min_length=1)


class InvestigationScope(BaseModel):
    """Bounded research scope derived from the intake request."""

    domain: str = Field(min_length=2)
    geography: str = Field(min_length=2)
    population: str = Field(min_length=2)
    timeframe: str = Field(min_length=2)
    constraints: list[str] = Field(default_factory=list)
    bounded_objective: str = Field(min_length=10)


class InvestigationPlan(BaseModel):
    """Structured investigation plan with scope, source strategy, exclusions, and clarifications."""

    plan_id: str = Field(default_factory=_new_id)
    investigation_id: str = Field(min_length=1)
    scope: InvestigationScope
    source_strategy: SourceStrategy
    exclusions: list[str] = Field(min_length=1)
    clarifications_needed: list[ClarificationPrompt] = Field(default_factory=list)
    needs_clarification: bool = False
    created_at: datetime = Field(default_factory=_utcnow)


class InvestigationIntakePlanner:
    """Converts broad research requests into bounded FRONTIER investigation plans."""

    def plan(self, investigation: FrontierInvestigationInput) -> InvestigationPlan:
        """Build a bounded InvestigationPlan from a FrontierInvestigationInput."""
        domain_norm = investigation.domain.strip().lower().replace(" ", "_")
        clarifications: list[ClarificationPrompt] = []

        if domain_norm in _GENERIC_DOMAINS or len(investigation.domain.strip()) < 3:
            clarifications.append(
                ClarificationPrompt(
                    variable="domain",
                    question="Which specific problem domain should this investigation focus on?",
                    reason="A generic or underspecified domain prevents targeted source selection.",
                )
            )

        geo_missing = _is_unspecified(investigation.geography)
        pop_missing = _is_unspecified(investigation.population)
        time_missing = _is_unspecified(investigation.timeframe)

        if geo_missing and domain_norm in _LOCATION_SENSITIVE_DOMAINS:
            clarifications.append(
                ClarificationPrompt(
                    variable="geography",
                    question=f"Which country, region, or jurisdiction should the {investigation.domain} investigation cover?",
                    reason=f"'{investigation.domain}' outcomes and regulations vary materially by geography.",
                )
            )

        if time_missing and domain_norm in _TIME_SENSITIVE_DOMAINS:
            clarifications.append(
                ClarificationPrompt(
                    variable="timeframe",
                    question=f"What timeframe (e.g., last 12 months, 2023-2026) should be used for {investigation.domain}?",
                    reason=f"'{investigation.domain}' evolves rapidly; timeframe materially changes valid evidence.",
                )
            )

        if geo_missing and pop_missing and not clarifications:
            clarifications.append(
                ClarificationPrompt(
                    variable="population",
                    question="Which affected population or stakeholder group should be prioritized?",
                    reason="Both geography and population are unspecified, leaving the target group unbounded.",
                )
            )

        bounded_geo = (
            "global (publicly accessible English-language records)"
            if geo_missing
            else investigation.geography.strip()
        )
        bounded_pop = (
            "general affected population" if pop_missing else investigation.population.strip()
        )
        bounded_time = (
            "last 5 years (2021-2026)" if time_missing else investigation.timeframe.strip()
        )

        scope = InvestigationScope(
            domain=investigation.domain.strip(),
            geography=bounded_geo,
            population=bounded_pop,
            timeframe=bounded_time,
            constraints=list(investigation.constraints),
            bounded_objective=(
                f"Identify and validate recurring, evidence-supported problems in {investigation.domain.strip()} "
                f"affecting {bounded_pop} within {bounded_geo} during {bounded_time}."
            ),
        )

        source_strategy = SourceStrategy(
            primary_sources=[
                "peer-reviewed literature",
                "government and public-record datasets",
                "regulatory and institutional reports",
            ],
            secondary_sources=[
                "industry and NGO field evaluations",
                "documented practitioner and community reports",
            ],
            search_queries=[
                f'"{scope.domain}" "{scope.geography}" problem OR gap OR failure',
                f'"{scope.domain}" "{scope.population}" unmet need OR barrier {scope.timeframe}',
            ],
            evidence_standards=[
                "Require traceable source provenance and citation locators",
                "Distinguish independent corroboration from repeated reporting",
                "Preserve uncertainty and contradictory findings",
            ],
        )

        exclusions = [
            "Unverified social media rumors without corroborating primary evidence",
            "Sources outside the bounded timeframe unless needed for historical baseline",
        ]
        if geo_missing:
            exclusions.append(
                "Non-public or non-English regional records excluded by default global bound"
            )
        for constraint in investigation.constraints:
            exclusions.append(f"Constraint enforced: {constraint}")

        return InvestigationPlan(
            investigation_id=investigation.investigation_id,
            scope=scope,
            source_strategy=source_strategy,
            exclusions=exclusions,
            clarifications_needed=clarifications,
            needs_clarification=bool(clarifications),
        )
