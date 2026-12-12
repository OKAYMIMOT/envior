"""Reproducible research report generation and verification (PR 3.7)."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

from pydantic import BaseModel, Field

from packages.evidence.claims import ExtractedClaim
from packages.evidence.methodology import (
    CandidateSource,
    InclusionExclusionCriteria,
    ResearchProtocol,
    ReviewOutput,
)
from packages.evidence.synthesis import SynthesisResult


class RetrievalVariability(BaseModel):
    """Declared retrieval variability bounds for reproducibility checks."""

    max_source_drift_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    expected_deterministic: bool = True
    variability_notes: str = ""


class ReportSourceEntry(BaseModel):
    """Structured source entry in a reproducible research report."""

    source_id: str
    title: str
    document_type: str
    publication_year: int | None = None
    included: bool
    exclusion_reason: str | None = None
    evidence_grade: str | None = None


class ReportClaimEntry(BaseModel):
    """Structured claim entry in a reproducible research report."""

    claim_id: str
    source_id: str
    text: str
    claim_type: str
    confidence: float


class ReportContradictionEntry(BaseModel):
    """Structured contradiction entry in a reproducible research report."""

    topic: str
    supporting_source_ids: list[str]
    contradicting_source_ids: list[str]
    summary: str


class ReproducibilityCheckResult(BaseModel):
    """Result of comparing two report runs for source-set reproducibility."""

    reproduced: bool
    source_set_overlap_ratio: float
    drift_ratio: float
    missing_source_ids: list[str]
    extra_source_ids: list[str]
    within_declared_variability: bool


class ResearchReport(BaseModel):
    """Structured, reproducible research report (PR 3.7)."""

    report_id: str
    protocol_id: str
    title: str
    research_question: str
    search_strategy: str
    search_date_start: str
    search_date_end: str
    generated_at: str
    inclusion_criteria: InclusionExclusionCriteria
    sources: list[ReportSourceEntry]
    claims: list[ReportClaimEntry]
    contradictions: list[ReportContradictionEntry]
    limitations: list[str]
    retrieval_variability: RetrievalVariability
    source_set_hash: str
    report_hash: str


def _sha256_json(payload: object) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


def generate_research_report(
    report_id: str,
    protocol: ResearchProtocol,
    review_output: ReviewOutput,
    candidate_sources: list[CandidateSource],
    search_date_start: str,
    search_date_end: str,
    claims: list[ExtractedClaim] | None = None,
    synthesis: SynthesisResult | None = None,
    limitations: list[str] | None = None,
    retrieval_variability: RetrievalVariability | None = None,
    generated_at: str | None = None,
) -> ResearchReport:
    """Produce a structured, deterministic research report from review artifacts."""
    source_map = {s.source_id: s for s in candidate_sources}
    grade_map = {g.source_id: g.grade.value for g in review_output.graded_evidence}
    included_map = {d.source_id: d for d in review_output.included_sources}
    excluded_map = {d.source_id: d for d in review_output.excluded_sources}

    all_source_ids = sorted(
        set(source_map.keys()) | set(included_map.keys()) | set(excluded_map.keys())
    )
    report_sources: list[ReportSourceEntry] = []
    included_ids: list[str] = []

    for sid in all_source_ids:
        src = source_map.get(sid)
        is_included = sid in included_map
        if is_included:
            included_ids.append(sid)
        excl = excluded_map.get(sid)
        report_sources.append(
            ReportSourceEntry(
                source_id=sid,
                title=src.title if src else sid,
                document_type=src.document_type if src else "unknown",
                publication_year=src.publication_year if src else None,
                included=is_included,
                exclusion_reason="; ".join(excl.reasons) if excl else None,
                evidence_grade=grade_map.get(sid),
            )
        )

    ordered_claims = sorted(claims or [], key=lambda c: (c.source_id, c.claim_id))
    report_claims = [
        ReportClaimEntry(
            claim_id=c.claim_id,
            source_id=c.source_id,
            text=c.text,
            claim_type=c.claim_type.value,
            confidence=c.confidence,
        )
        for c in ordered_claims
    ]

    report_contradictions: list[ReportContradictionEntry] = []
    if synthesis is not None:
        all_contradictions = [
            ctr for topic in synthesis.topics for ctr in topic.contradictions
        ]
        for ctr in sorted(all_contradictions, key=lambda x: x.topic):
            report_contradictions.append(
                ReportContradictionEntry(
                    topic=ctr.topic,
                    supporting_source_ids=sorted(ctr.supporting_source_ids),
                    contradicting_source_ids=sorted(ctr.refuting_source_ids),
                    summary=ctr.description,
                )
            )

    variability = retrieval_variability or RetrievalVariability()
    report_limitations = list(limitations or [])
    ts = generated_at or datetime.now(UTC).isoformat()

    source_set_hash = _sha256_json(sorted(included_ids))
    hash_payload = {
        "report_id": report_id,
        "protocol_id": protocol.protocol_id,
        "title": protocol.title,
        "research_question": protocol.research_question,
        "search_strategy": protocol.search_strategy,
        "search_date_start": search_date_start,
        "search_date_end": search_date_end,
        "inclusion_criteria": protocol.criteria.model_dump(),
        "sources": [s.model_dump() for s in report_sources],
        "claims": [c.model_dump() for c in report_claims],
        "contradictions": [c.model_dump() for c in report_contradictions],
        "limitations": report_limitations,
        "retrieval_variability": variability.model_dump(),
        "source_set_hash": source_set_hash,
    }
    report_hash = _sha256_json(hash_payload)

    return ResearchReport(
        report_id=report_id,
        protocol_id=protocol.protocol_id,
        title=protocol.title,
        research_question=protocol.research_question,
        search_strategy=protocol.search_strategy,
        search_date_start=search_date_start,
        search_date_end=search_date_end,
        generated_at=ts,
        inclusion_criteria=protocol.criteria,
        sources=report_sources,
        claims=report_claims,
        contradictions=report_contradictions,
        limitations=report_limitations,
        retrieval_variability=variability,
        source_set_hash=source_set_hash,
        report_hash=report_hash,
    )


def verify_report_reproducibility(
    first_report: ResearchReport,
    second_report: ResearchReport,
) -> ReproducibilityCheckResult:
    """Verify whether a second run reproduces the source set within declared variability."""
    first_included = {s.source_id for s in first_report.sources if s.included}
    second_included = {s.source_id for s in second_report.sources if s.included}

    union = first_included | second_included
    overlap_ratio = 1.0 if not union else len(first_included & second_included) / len(union)

    drift_ratio = round(1.0 - overlap_ratio, 6)
    missing = sorted(first_included - second_included)
    extra = sorted(second_included - first_included)
    within_variability = (
        drift_ratio <= first_report.retrieval_variability.max_source_drift_ratio
    )

    return ReproducibilityCheckResult(
        reproduced=(first_included == second_included),
        source_set_overlap_ratio=round(overlap_ratio, 6),
        drift_ratio=drift_ratio,
        missing_source_ids=missing,
        extra_source_ids=extra,
        within_declared_variability=within_variability,
    )


def render_report_markdown(report: ResearchReport) -> str:
    """Render a ResearchReport into a structured markdown document."""
    lines = [
        f"# {report.title}",
        "",
        f"- **Report ID:** {report.report_id}",
        f"- **Protocol ID:** {report.protocol_id}",
        f"- **Research Question:** {report.research_question}",
        f"- **Search Dates:** {report.search_date_start} to {report.search_date_end}",
        f"- **Source Set Hash:** `{report.source_set_hash}`",
        f"- **Report Hash:** `{report.report_hash}`",
        "",
        "## Search Strategy",
        report.search_strategy or "N/A",
        "",
        "## Inclusion Criteria",
        f"- Min Publication Year: {report.inclusion_criteria.min_publication_year}",
        (
            "- Required Document Types: "
            f"{', '.join(report.inclusion_criteria.required_document_types) or 'any'}"
        ),
        "",
        "## Sources",
    ]
    for src in report.sources:
        status = (
            f"included ({src.evidence_grade})"
            if src.included
            else f"excluded ({src.exclusion_reason})"
        )
        lines.append(f"- **{src.source_id}** — {src.title} [{status}]")

    lines.extend(["", "## Claims"])
    if report.claims:
        for claim in report.claims:
            lines.append(
                f"- [{claim.source_id}] ({claim.claim_type}, conf={claim.confidence:.2f}): "
                f"{claim.text}"
            )
    else:
        lines.append("- None recorded.")

    lines.extend(["", "## Contradictions"])
    if report.contradictions:
        for ctr in report.contradictions:
            lines.append(f"- **{ctr.topic}**: {ctr.summary}")
    else:
        lines.append("- None recorded.")

    lines.extend(["", "## Limitations"])
    if report.limitations:
        for lim in report.limitations:
            lines.append(f"- {lim}")
    else:
        lines.append("- None recorded.")

    return "\n".join(lines)
