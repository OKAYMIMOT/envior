"""Existing solution and prior-art investigation engine for FRONTIER (PR 2.6)."""

from __future__ import annotations

import re
from enum import Enum

from pydantic import BaseModel, Field

_STOP_WORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "in",
        "into",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "to",
        "with",
    }
)


class SolutionCategory(str, Enum):
    """Categories of existing solutions and prior art."""

    INTERVENTION = "intervention"
    PROGRAM = "program"
    PRODUCT = "product"
    SERVICE = "service"
    POLICY = "policy"
    RESEARCH = "research"
    WORKAROUND = "workaround"


class EffectivenessLevel(str, Enum):
    """Reported effectiveness level of an existing solution."""

    HIGH = "high"
    MODERATE = "moderate"
    LOW = "low"
    MIXED = "mixed"
    UNKNOWN = "unknown"


class SearchCoverageStatus(str, Enum):
    """Coverage level of a prior-art search."""

    COMPREHENSIVE = "comprehensive"
    PARTIAL = "partial"
    MINIMAL = "minimal"
    NONE = "none"


class PriorArtRecord(BaseModel):
    """A sourced existing solution, intervention, program, product, or research item."""

    solution_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    category: SolutionCategory
    summary: str = Field(min_length=1)
    source_url: str | None = None
    source_title: str | None = None
    effectiveness: EffectivenessLevel = EffectivenessLevel.UNKNOWN
    effectiveness_evidence: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    access_barriers: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)


class PriorArtMatch(BaseModel):
    """A matched prior-art record with relevance and comparison details."""

    record: PriorArtRecord
    relevance_score: float = Field(ge=0.0, le=1.0)
    matched_terms: list[str] = Field(default_factory=list)
    comparison_summary: str = Field(min_length=1)


class SearchCoverageStatement(BaseModel):
    """Explicit statement of search scope, coverage, and epistemic limits."""

    queries_executed: list[str] = Field(default_factory=list)
    sources_searched: list[str] = Field(default_factory=list)
    categories_searched: list[SolutionCategory] = Field(default_factory=list)
    total_records_inspected: int = Field(ge=0)
    matches_found: int = Field(ge=0)
    coverage_status: SearchCoverageStatus
    epistemic_note: str = Field(min_length=1)
    unsearched_areas: list[str] = Field(default_factory=list)


class PriorArtInvestigationResult(BaseModel):
    """Structured prior-art investigation output for a problem dossier."""

    problem_id: str = Field(min_length=1)
    problem_title: str = Field(min_length=1)
    matches: list[PriorArtMatch] = Field(default_factory=list)
    known_solutions: list[PriorArtMatch] = Field(default_factory=list)
    partial_solutions: list[PriorArtMatch] = Field(default_factory=list)
    coverage_statement: SearchCoverageStatement
    effectiveness_comparison: list[str] = Field(default_factory=list)
    key_gaps_and_barriers: list[str] = Field(default_factory=list)
    unresolved_questions: list[str] = Field(default_factory=list)
    claims_novelty: bool = False


def _tokenize(text: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    return [t for t in tokens if len(t) > 2 and t not in _STOP_WORDS]


class PriorArtInvestigator:
    """Searches and compares existing interventions, programs, products, and research."""

    DEFAULT_EPISTEMIC_NOTE = (
        "Not found does not mean does not exist: absence of matching prior art in the "
        "searched sources reflects only the inspected corpus and query scope."
    )

    def investigate(
        self,
        problem_id: str,
        problem_title: str,
        problem_description: str,
        catalog: list[PriorArtRecord],
        sources_searched: list[str] | None = None,
        categories: list[SolutionCategory] | None = None,
        min_relevance: float = 0.15,
    ) -> PriorArtInvestigationResult:
        """Investigate prior art for a problem and produce a sourced comparison."""
        target_categories = categories or list(SolutionCategory)
        query_terms = list(dict.fromkeys(_tokenize(f"{problem_title} {problem_description}")))
        query_set = set(query_terms)

        inspected = [r for r in catalog if r.category in target_categories]
        matches: list[PriorArtMatch] = []

        for record in inspected:
            record_text = " ".join(
                [
                    record.title,
                    record.summary,
                    " ".join(record.tags),
                    " ".join(record.effectiveness_evidence),
                    " ".join(record.limitations),
                    " ".join(record.access_barriers),
                ]
            )
            record_tokens = set(_tokenize(record_text))
            overlap = sorted(query_set & record_tokens)
            if not query_set or not overlap:
                continue

            relevance = round(len(overlap) / len(query_set), 4)
            if relevance < min_relevance:
                continue

            comparison_summary = (
                f"{record.title} ({record.category.value}): effectiveness={record.effectiveness.value}; "
                f"limitations={len(record.limitations)}; access_barriers={len(record.access_barriers)}."
            )
            matches.append(
                PriorArtMatch(
                    record=record,
                    relevance_score=min(1.0, relevance),
                    matched_terms=overlap,
                    comparison_summary=comparison_summary,
                )
            )

        matches.sort(key=lambda m: (-m.relevance_score, m.record.title))

        effectiveness_comparison = [
            (
                f"{m.record.title} [{m.record.category.value}] — effectiveness: "
                f"{m.record.effectiveness.value}"
                + (
                    f" ({'; '.join(m.record.effectiveness_evidence)})"
                    if m.record.effectiveness_evidence
                    else " (no effectiveness evidence cited)"
                )
            )
            for m in matches
        ]

        key_gaps_and_barriers: list[str] = []
        known_solutions: list[PriorArtMatch] = []
        partial_solutions: list[PriorArtMatch] = []
        unresolved_questions: list[str] = []
        for m in matches:
            for lim in m.record.limitations:
                key_gaps_and_barriers.append(f"[{m.record.title}] Limitation: {lim}")
            for barrier in m.record.access_barriers:
                key_gaps_and_barriers.append(f"[{m.record.title}] Access barrier: {barrier}")
            is_known = (
                m.record.effectiveness == EffectivenessLevel.HIGH
                and not m.record.limitations
                and not m.record.access_barriers
            )
            if is_known:
                known_solutions.append(m)
            else:
                partial_solutions.append(m)
            if (
                m.record.effectiveness == EffectivenessLevel.UNKNOWN
                or not m.record.effectiveness_evidence
            ):
                unresolved_questions.append(
                    f"[{m.record.title}] Effectiveness and real-world impact remain unverified."
                )

        searched_sources = sources_searched or []
        if not inspected or not searched_sources:
            coverage_status = SearchCoverageStatus.NONE
        elif len(target_categories) == len(SolutionCategory) and len(inspected) >= 4:
            coverage_status = SearchCoverageStatus.COMPREHENSIVE
        elif len(inspected) >= 1:
            coverage_status = SearchCoverageStatus.PARTIAL
        else:
            coverage_status = SearchCoverageStatus.MINIMAL

        unsearched = [
            f"category:{c.value}" for c in SolutionCategory if c not in target_categories
        ]
        if not searched_sources:
            unsearched.append("no_external_sources_specified")
        if not matches:
            unresolved_questions.append(
                "No prior art matched the inspected corpus; external sources may still contain existing solutions."
            )
        elif unsearched:
            unresolved_questions.append(
                f"Unsearched areas remain: {', '.join(unsearched)}."
            )

        coverage_statement = SearchCoverageStatement(
            queries_executed=[" ".join(query_terms)] if query_terms else [],
            sources_searched=searched_sources,
            categories_searched=target_categories,
            total_records_inspected=len(inspected),
            matches_found=len(matches),
            coverage_status=coverage_status,
            epistemic_note=self.DEFAULT_EPISTEMIC_NOTE,
            unsearched_areas=unsearched,
        )

        return PriorArtInvestigationResult(
            problem_id=problem_id,
            problem_title=problem_title,
            matches=matches,
            known_solutions=known_solutions,
            partial_solutions=partial_solutions,
            coverage_statement=coverage_statement,
            effectiveness_comparison=effectiveness_comparison,
            key_gaps_and_barriers=key_gaps_and_barriers,
            unresolved_questions=unresolved_questions,
            claims_novelty=False,
        )
