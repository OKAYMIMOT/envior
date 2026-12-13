"""Transparent source-quality assessment for EVIDENCE (PR 3.3).

Evaluates source authority, methodology, recency, conflicts of interest,
directness, and limitations as explicit, inspectable factors—without
collapsing them into an opaque universal trust score.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum


class FactorLevel(StrEnum):
    """Transparent qualitative level for an individual quality factor."""

    STRONG = "strong"
    ADEQUATE = "adequate"
    WEAK = "weak"
    INSUFFICIENT = "insufficient"
    UNKNOWN = "unknown"


class SourceAuthorityType(StrEnum):
    """Category of source authority."""

    PEER_REVIEWED = "peer_reviewed"
    GOVERNMENT_OR_STANDARDS = "government_or_standards"
    INSTITUTIONAL_RESEARCH = "institutional_research"
    INDUSTRY_TECHNICAL = "industry_technical"
    NEWS_OR_JOURNALISM = "news_or_journalism"
    BLOG_OR_OPINION = "blog_or_opinion"
    SOCIAL_OR_FORUM = "social_or_forum"
    UNKNOWN = "unknown"


class DirectnessLevel(StrEnum):
    """How directly the source reports the underlying evidence."""

    PRIMARY = "primary"
    SECONDARY = "secondary"
    TERTIARY = "tertiary"
    UNKNOWN = "unknown"


class ConflictOfInterestStatus(StrEnum):
    """Conflict-of-interest disclosure and presence status."""

    NONE_DISCLOSED = "none_disclosed"
    DISCLOSED_MANAGED = "disclosed_managed"
    DISCLOSED_PRESENT = "disclosed_present"
    UNDISCLOSED_SUSPECTED = "undisclosed_suspected"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class SourceQualityInput:
    """Input metadata and signals for assessing a single source's quality."""

    source_id: str
    title: str = ""
    authority_type: SourceAuthorityType = SourceAuthorityType.UNKNOWN
    publisher: str = ""
    peer_reviewed: bool = False
    methodology_described: bool = False
    methodology_notes: str = ""
    published_date: date | None = None
    coi_status: ConflictOfInterestStatus = ConflictOfInterestStatus.UNKNOWN
    coi_details: str = ""
    directness: DirectnessLevel = DirectnessLevel.UNKNOWN
    stated_limitations: tuple[str, ...] = ()
    metadata: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class FactorAssessment:
    """Transparent assessment of a single source-quality factor."""

    factor: str
    level: FactorLevel
    rationale: str
    signals: tuple[str, ...] = ()
    caveats: tuple[str, ...] = ()


@dataclass(frozen=True)
class SourceQualityAssessment:
    """Transparent multi-factor source-quality assessment (no opaque trust score)."""

    source_id: str
    authority: FactorAssessment
    methodology: FactorAssessment
    recency: FactorAssessment
    conflicts_of_interest: FactorAssessment
    directness: FactorAssessment
    limitations: FactorAssessment
    strengths: tuple[str, ...] = ()
    concerns: tuple[str, ...] = ()
    is_opaque_score_omitted: bool = True

    def factors(self) -> dict[str, FactorAssessment]:
        """Return all six quality factors keyed by factor name."""
        return {
            "authority": self.authority,
            "methodology": self.methodology,
            "recency": self.recency,
            "conflicts_of_interest": self.conflicts_of_interest,
            "directness": self.directness,
            "limitations": self.limitations,
        }


_AUTHORITY_LEVELS: dict[SourceAuthorityType, FactorLevel] = {
    SourceAuthorityType.PEER_REVIEWED: FactorLevel.STRONG,
    SourceAuthorityType.GOVERNMENT_OR_STANDARDS: FactorLevel.STRONG,
    SourceAuthorityType.INSTITUTIONAL_RESEARCH: FactorLevel.ADEQUATE,
    SourceAuthorityType.INDUSTRY_TECHNICAL: FactorLevel.ADEQUATE,
    SourceAuthorityType.NEWS_OR_JOURNALISM: FactorLevel.WEAK,
    SourceAuthorityType.BLOG_OR_OPINION: FactorLevel.WEAK,
    SourceAuthorityType.SOCIAL_OR_FORUM: FactorLevel.INSUFFICIENT,
    SourceAuthorityType.UNKNOWN: FactorLevel.UNKNOWN,
}


def _assess_authority(src: SourceQualityInput) -> FactorAssessment:
    level = _AUTHORITY_LEVELS.get(src.authority_type, FactorLevel.UNKNOWN)
    signals: list[str] = [f"authority_type={src.authority_type.value}"]
    caveats: list[str] = []

    if src.peer_reviewed:
        signals.append("peer_reviewed=True")
        if level in (FactorLevel.WEAK, FactorLevel.UNKNOWN):
            level = FactorLevel.ADEQUATE
    if src.publisher:
        signals.append(f"publisher={src.publisher}")
    else:
        caveats.append("No publisher or issuing body specified.")

    rationale = (
        f"Source authority classified as {src.authority_type.value}"
        + (" (peer-reviewed)" if src.peer_reviewed else "")
        + "."
    )
    return FactorAssessment(
        factor="authority",
        level=level,
        rationale=rationale,
        signals=tuple(signals),
        caveats=tuple(caveats),
    )


def _assess_methodology(src: SourceQualityInput) -> FactorAssessment:
    signals: list[str] = [f"methodology_described={src.methodology_described}"]
    caveats: list[str] = []

    if src.methodology_described and src.methodology_notes.strip():
        level = FactorLevel.STRONG
        signals.append("methodology_notes_present")
        rationale = f"Methodology is explicitly described: {src.methodology_notes.strip()}"
    elif src.methodology_described:
        level = FactorLevel.ADEQUATE
        rationale = "Methodology is marked as described, but detailed notes are absent."
        caveats.append("Detailed methodology notes not provided.")
    else:
        level = FactorLevel.INSUFFICIENT
        rationale = "No methodology description provided; replicability cannot be verified."
        caveats.append("Missing methodology description.")

    return FactorAssessment(
        factor="methodology",
        level=level,
        rationale=rationale,
        signals=tuple(signals),
        caveats=tuple(caveats),
    )


def _assess_recency(
    src: SourceQualityInput,
    reference_date: date,
    max_age_days_strong: int = 365,
    max_age_days_adequate: int = 1825,
) -> FactorAssessment:
    if src.published_date is None:
        return FactorAssessment(
            factor="recency",
            level=FactorLevel.UNKNOWN,
            rationale="Publication date is missing; recency cannot be determined.",
            signals=("published_date=None",),
            caveats=("Missing publication date.",),
        )

    age_days = (reference_date - src.published_date).days
    signals = (f"published_date={src.published_date.isoformat()}", f"age_days={age_days}")
    caveats: list[str] = []

    if age_days < 0:
        level = FactorLevel.UNKNOWN
        rationale = (
            f"Publication date {src.published_date.isoformat()} is in the future "
            f"relative to {reference_date.isoformat()}."
        )
        caveats.append("Future publication date.")
    elif age_days <= max_age_days_strong:
        level = FactorLevel.STRONG
        rationale = (
            f"Published {age_days} days ago "
            f"(within {max_age_days_strong}-day strong recency window)."
        )
    elif age_days <= max_age_days_adequate:
        level = FactorLevel.ADEQUATE
        rationale = (
            f"Published {age_days} days ago "
            f"(within {max_age_days_adequate}-day adequate recency window)."
        )
    else:
        level = FactorLevel.WEAK
        rationale = f"Published {age_days} days ago (older than {max_age_days_adequate} days)."
        caveats.append("Source may be outdated depending on domain velocity.")

    return FactorAssessment(
        factor="recency",
        level=level,
        rationale=rationale,
        signals=signals,
        caveats=tuple(caveats),
    )


def _assess_coi(src: SourceQualityInput) -> FactorAssessment:
    signals: list[str] = [f"coi_status={src.coi_status.value}"]
    caveats: list[str] = []

    if src.coi_details.strip():
        signals.append("coi_details_present")

    if src.coi_status == ConflictOfInterestStatus.NONE_DISCLOSED:
        level = FactorLevel.STRONG
        rationale = "No conflicts of interest disclosed."
    elif src.coi_status == ConflictOfInterestStatus.DISCLOSED_MANAGED:
        level = FactorLevel.ADEQUATE
        rationale = "Conflicts of interest disclosed and managed."
        caveats.append("Reviewers should still account for disclosed COI.")
    elif src.coi_status == ConflictOfInterestStatus.DISCLOSED_PRESENT:
        level = FactorLevel.WEAK
        rationale = "Material conflict of interest disclosed."
        caveats.append("Material conflict of interest present.")
    elif src.coi_status == ConflictOfInterestStatus.UNDISCLOSED_SUSPECTED:
        level = FactorLevel.INSUFFICIENT
        rationale = "Potential undisclosed conflict of interest suspected."
        caveats.append("Suspected undisclosed conflict of interest.")
    else:
        level = FactorLevel.UNKNOWN
        rationale = "Conflict-of-interest status is unknown."
        caveats.append("No COI disclosure information.")

    return FactorAssessment(
        factor="conflicts_of_interest",
        level=level,
        rationale=rationale,
        signals=tuple(signals),
        caveats=tuple(caveats),
    )


def _assess_directness(src: SourceQualityInput) -> FactorAssessment:
    signals = (f"directness={src.directness.value}",)
    caveats: list[str] = []

    if src.directness == DirectnessLevel.PRIMARY:
        level = FactorLevel.STRONG
        rationale = "Primary source directly reporting original data or observations."
    elif src.directness == DirectnessLevel.SECONDARY:
        level = FactorLevel.ADEQUATE
        rationale = "Secondary source summarizing or analyzing primary evidence."
        caveats.append("Verify claims against cited primary sources.")
    elif src.directness == DirectnessLevel.TERTIARY:
        level = FactorLevel.WEAK
        rationale = (
            "Tertiary source (e.g., aggregator or encyclopedia) "
            "removed from primary evidence."
        )
        caveats.append("Indirect reporting; trace back to primary evidence.")
    else:
        level = FactorLevel.UNKNOWN
        rationale = "Directness of reporting is unknown."
        caveats.append("Directness not specified.")

    return FactorAssessment(
        factor="directness",
        level=level,
        rationale=rationale,
        signals=signals,
        caveats=tuple(caveats),
    )


def _assess_limitations(src: SourceQualityInput) -> FactorAssessment:
    count = len(src.stated_limitations)
    signals = (f"stated_limitations_count={count}",)
    caveats: list[str] = []

    if count >= 2:
        level = FactorLevel.STRONG
        rationale = f"Source explicitly states {count} limitations, aiding bounded interpretation."
    elif count == 1:
        level = FactorLevel.ADEQUATE
        rationale = "Source states 1 limitation."
    else:
        level = FactorLevel.WEAK
        rationale = "Source does not state any explicit limitations."
        caveats.append("Absence of stated limitations may indicate incomplete self-critique.")

    return FactorAssessment(
        factor="limitations",
        level=level,
        rationale=rationale,
        signals=signals,
        caveats=tuple(caveats),
    )


def assess_source_quality(
    source: SourceQualityInput,
    reference_date: date | None = None,
    max_age_days_strong: int = 365,
    max_age_days_adequate: int = 1825,
) -> SourceQualityAssessment:
    """Assess a source across six transparent quality factors.

    No opaque universal trust score is computed; each factor is returned
    with its own level, rationale, signals, and caveats.
    """
    ref_date = reference_date or datetime.now().date()

    authority = _assess_authority(source)
    methodology = _assess_methodology(source)
    recency = _assess_recency(
        source,
        reference_date=ref_date,
        max_age_days_strong=max_age_days_strong,
        max_age_days_adequate=max_age_days_adequate,
    )
    coi = _assess_coi(source)
    directness = _assess_directness(source)
    limitations = _assess_limitations(source)

    all_factors = (authority, methodology, recency, coi, directness, limitations)
    strengths = tuple(
        f"{f.factor}: {f.rationale}"
        for f in all_factors
        if f.level in (FactorLevel.STRONG, FactorLevel.ADEQUATE)
    )
    concerns = tuple(
        f"{f.factor}: {caveat}"
        for f in all_factors
        for caveat in f.caveats
    )

    return SourceQualityAssessment(
        source_id=source.source_id,
        authority=authority,
        methodology=methodology,
        recency=recency,
        conflicts_of_interest=coi,
        directness=directness,
        limitations=limitations,
        strengths=strengths,
        concerns=concerns,
        is_opaque_score_omitted=True,
    )


def assess_sources_quality(
    sources: Sequence[SourceQualityInput],
    reference_date: date | None = None,
) -> list[SourceQualityAssessment]:
    """Assess a sequence of sources, preserving input order."""
    ref_date = reference_date or datetime.now().date()
    return [assess_source_quality(src, reference_date=ref_date) for src in sources]
