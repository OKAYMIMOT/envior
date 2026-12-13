"""Claim extraction and citation localization for EVIDENCE (PR 3.3)."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from enum import Enum
from typing import Iterable

from pydantic import BaseModel, Field


class ClaimType(str, Enum):
    """Category of an extracted scientific or evidentiary claim."""

    EMPIRICAL = "empirical"
    STATISTICAL = "statistical"
    CAUSAL = "causal"
    METHODOLOGICAL = "methodological"
    NORMATIVE = "normative"
    GENERAL = "general"


class SourceDocument(BaseModel):
    """A source document from which claims are extracted and localized."""

    source_id: str
    title: str = ""
    text: str
    url: str | None = None


class CitationSpan(BaseModel):
    """Exact localized span of a claim or quote within a source document."""

    source_id: str
    start_char: int = Field(ge=0)
    end_char: int = Field(ge=0)
    line_start: int = Field(ge=1)
    line_end: int = Field(ge=1)
    matched_text: str
    context_snippet: str
    match_type: str = "exact"
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class ExtractionProvenance(BaseModel):
    """Provenance metadata recording how and when a claim was extracted."""

    extractor: str = "envior.evidence.claims.ClaimExtractor"
    extractor_version: str = "1.0.0"
    method: str = "rule_based"
    source_url: str | None = None
    extracted_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


class ExtractedClaim(BaseModel):
    """A structured claim extracted from a source document with citation provenance."""

    claim_id: str
    text: str
    claim_type: ClaimType
    source_id: str
    citation: CitationSpan | None = None
    confidence: float = Field(ge=0.0, le=1.0)
    entities_or_metrics: list[str] = Field(default_factory=list)
    dates: list[str] = Field(default_factory=list)
    geography: list[str] = Field(default_factory=list)
    qualifiers: list[str] = Field(default_factory=list)
    extraction_provenance: ExtractionProvenance | None = None


class ClaimExtractionResult(BaseModel):
    """Result of running claim extraction and citation localization on a document."""

    source_id: str
    claims: list[ExtractedClaim] = Field(default_factory=list)
    total_sentences: int = Field(ge=0)
    localized_count: int = Field(ge=0)


_STAT_PATTERN = re.compile(
    r"(?:\b\d+(?:\.\d+)?%|\bp\s*[<=>]\s*0?\.\d+|\bn\s*=\s*\d+|\b\d+(?:\.\d+)?\s*(?:mg|kg|ms|s|hz|gb|mb)\b)",
    re.IGNORECASE,
)

_CAUSAL_CUES = (
    "causes",
    "caused by",
    "leads to",
    "results in",
    "reduces",
    "increases",
    "improves",
    "decreases",
    "drives",
    "triggers",
)

_EMPIRICAL_CUES = (
    "observed",
    "measured",
    "found that",
    "demonstrated",
    "showed that",
    "experiments show",
    "data indicate",
    "results show",
    "we found",
)

_METHOD_CUES = (
    "we propose",
    "we introduce",
    "we present",
    "algorithm",
    "protocol",
    "methodology",
    "pipeline",
    "architecture",
)

_NORMATIVE_CUES = (
    "should",
    "must",
    "ought to",
    "is required to",
    "recommended",
)


def _compute_line_numbers(text: str, start_char: int, end_char: int) -> tuple[int, int]:
    """Return 1-indexed (line_start, line_end) for a character span."""
    line_start = text.count("\n", 0, start_char) + 1
    line_end = text.count("\n", 0, max(start_char, end_char - 1)) + 1
    return line_start, line_end


def _build_context_snippet(text: str, start_char: int, end_char: int, context_chars: int) -> str:
    """Extract a surrounding context window around [start_char, end_char)."""
    ctx_start = max(0, start_char - context_chars)
    ctx_end = min(len(text), end_char + context_chars)
    snippet = text[ctx_start:ctx_end].strip()
    if ctx_start > 0:
        snippet = "..." + snippet
    if ctx_end < len(text):
        snippet = snippet + "..."
    return snippet


def localize_citation(
    quote_or_claim: str,
    document: SourceDocument,
    *,
    context_chars: int = 80,
) -> CitationSpan | None:
    """Locate a quote or claim within a SourceDocument and return exact span metadata."""
    needle = quote_or_claim.strip()
    if not needle or not document.text:
        return None

    text = document.text

    # 1. Exact case-sensitive match
    idx = text.find(needle)
    if idx != -1:
        end_idx = idx + len(needle)
        line_start, line_end = _compute_line_numbers(text, idx, end_idx)
        return CitationSpan(
            source_id=document.source_id,
            start_char=idx,
            end_char=end_idx,
            line_start=line_start,
            line_end=line_end,
            matched_text=text[idx:end_idx],
            context_snippet=_build_context_snippet(text, idx, end_idx, context_chars),
            match_type="exact",
            confidence=1.0,
        )

    # 2. Case-insensitive exact match
    lower_idx = text.lower().find(needle.lower())
    if lower_idx != -1:
        end_idx = lower_idx + len(needle)
        line_start, line_end = _compute_line_numbers(text, lower_idx, end_idx)
        return CitationSpan(
            source_id=document.source_id,
            start_char=lower_idx,
            end_char=end_idx,
            line_start=line_start,
            line_end=line_end,
            matched_text=text[lower_idx:end_idx],
            context_snippet=_build_context_snippet(text, lower_idx, end_idx, context_chars),
            match_type="case_insensitive",
            confidence=0.95,
        )

    # 3. Whitespace-normalized match mapped back to original offsets
    tokens = needle.split()
    if not tokens:
        return None
    pattern = r"\s+".join(re.escape(tok) for tok in tokens)
    match = re.search(pattern, text, flags=re.IGNORECASE)
    if match:
        start_idx, end_idx = match.span()
        line_start, line_end = _compute_line_numbers(text, start_idx, end_idx)
        return CitationSpan(
            source_id=document.source_id,
            start_char=start_idx,
            end_char=end_idx,
            line_start=line_start,
            line_end=line_end,
            matched_text=text[start_idx:end_idx],
            context_snippet=_build_context_snippet(text, start_idx, end_idx, context_chars),
            match_type="normalized",
            confidence=0.85,
        )

    return None


def _split_sentences(text: str) -> list[str]:
    """Split text into candidate sentences while preserving decimals."""
    # Split on sentence-ending punctuation followed by whitespace and a capital/digit/quote
    raw = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])", text.strip())
    return [s.strip() for s in raw if s.strip()]


def _classify_claim(sentence: str) -> tuple[ClaimType, float, list[str]]:
    """Classify a sentence into a ClaimType with a confidence score and metric markers."""
    lower = sentence.lower()
    metrics = _STAT_PATTERN.findall(sentence)

    if metrics:
        return ClaimType.STATISTICAL, 0.9, metrics
    if any(cue in lower for cue in _CAUSAL_CUES):
        return ClaimType.CAUSAL, 0.8, metrics
    if any(cue in lower for cue in _EMPIRICAL_CUES):
        return ClaimType.EMPIRICAL, 0.8, metrics
    if any(cue in lower for cue in _METHOD_CUES):
        return ClaimType.METHODOLOGICAL, 0.7, metrics
    if any(cue in lower for cue in _NORMATIVE_CUES):
        return ClaimType.NORMATIVE, 0.65, metrics

    # Declarative sentences of reasonable length are general claims with lower confidence
    word_count = len(sentence.split())
    if word_count >= 6 and not sentence.endswith("?"):
        return ClaimType.GENERAL, 0.45, metrics
    return ClaimType.GENERAL, 0.15, metrics


_DATE_PATTERN = re.compile(
    r"\b(?:\d{4}-\d{2}-\d{2}|Q[1-4]\s+\d{4}|(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+(?:\d{1,2},?\s+)?\d{4}|(?:19|20)\d{2})\b",
    re.IGNORECASE,
)

_GEOGRAPHY_PATTERN = re.compile(
    r"\b(?:United States|U\.S\.A?\.|US|United Kingdom|UK|European Union|EU|North America|South America|Europe|Asia|Africa|Australia|China|India|Japan|Germany|France|Canada|Brazil|California|New York|Texas|London|Beijing|Tokyo|global|globally|worldwide)\b"
)

_QUALIFIER_CUES = (
    "in some cases",
    "under certain conditions",
    "at least",
    "up to",
    "more than",
    "less than",
    "approximately",
    "around",
    "typically",
    "generally",
    "usually",
    "often",
    "rarely",
    "partially",
    "mainly",
    "primarily",
    "may",
    "might",
    "could",
)


def _dedupe_preserve_order(items: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        key = item.strip()
        if key and key not in seen:
            seen.add(key)
            result.append(key)
    return result


def _extract_dates(sentence: str) -> list[str]:
    return _dedupe_preserve_order(_DATE_PATTERN.findall(sentence))


def _extract_geography(sentence: str) -> list[str]:
    return _dedupe_preserve_order(_GEOGRAPHY_PATTERN.findall(sentence))


def _extract_qualifiers(sentence: str) -> list[str]:
    lowered = sentence.lower()
    found: list[str] = []
    for cue in _QUALIFIER_CUES:
        if re.search(rf"\b{re.escape(cue)}\b", lowered):
            found.append(cue)
    return found


def _make_claim_id(source_id: str, index: int, text: str) -> str:
    digest = hashlib.sha256(f"{source_id}:{index}:{text}".encode("utf-8")).hexdigest()[:12]
    return f"claim-{digest}"


class ClaimExtractor:
    """Extracts structured claims from SourceDocuments and localizes their citations."""

    def __init__(self, *, min_confidence: float = 0.3, context_chars: int = 80) -> None:
        self.min_confidence = min_confidence
        self.context_chars = context_chars

    def extract(self, document: SourceDocument) -> ClaimExtractionResult:
        """Extract and localize claims from a single SourceDocument."""
        sentences = _split_sentences(document.text)
        claims: list[ExtractedClaim] = []
        localized_count = 0

        for idx, sentence in enumerate(sentences):
            claim_type, confidence, metrics = _classify_claim(sentence)
            if confidence < self.min_confidence:
                continue

            citation = localize_citation(
                sentence,
                document,
                context_chars=self.context_chars,
            )
            if citation is not None:
                localized_count += 1

            claims.append(
                ExtractedClaim(
                    claim_id=_make_claim_id(document.source_id, idx, sentence),
                    text=sentence,
                    claim_type=claim_type,
                    source_id=document.source_id,
                    citation=citation,
                    confidence=confidence,
                    entities_or_metrics=metrics,
                    dates=_extract_dates(sentence),
                    geography=_extract_geography(sentence),
                    qualifiers=_extract_qualifiers(sentence),
                    extraction_provenance=ExtractionProvenance(
                        source_url=document.url,
                    ),
                )
            )

        return ClaimExtractionResult(
            source_id=document.source_id,
            claims=claims,
            total_sentences=len(sentences),
            localized_count=localized_count,
        )

    def extract_batch(self, documents: Iterable[SourceDocument]) -> list[ClaimExtractionResult]:
        """Extract and localize claims across multiple SourceDocuments."""
        return [self.extract(doc) for doc in documents]


def extract_claims(
    document: SourceDocument,
    *,
    min_confidence: float = 0.3,
    context_chars: int = 80,
) -> ClaimExtractionResult:
    """Convenience function to extract and localize claims from a SourceDocument."""
    return ClaimExtractor(
        min_confidence=min_confidence,
        context_chars=context_chars,
    ).extract(document)
