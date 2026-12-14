"""Evidence synthesis and contradiction mapping for EVIDENCE (PR 3.4)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from enum import StrEnum

from pydantic import BaseModel, Field


class EvidenceStance(StrEnum):
    """Stance of a claim with respect to its topic."""

    SUPPORTS = "supports"
    REFUTES = "refutes"
    NEUTRAL = "neutral"
    INCONCLUSIVE = "inconclusive"


class CorroborationStatus(StrEnum):
    """Synthesis classification distinguishing independent corroboration from repeated reporting."""

    INDEPENDENTLY_CORROBORATED = "independently_corroborated"
    REPEATED_REPORTING_ONLY = "repeated_reporting_only"
    CONTRADICTED = "contradicted"
    SINGLE_SOURCE = "single_source"
    INCONCLUSIVE = "inconclusive"


class SourceEvidenceRecord(BaseModel):
    """A claim or finding from a source with dataset and citation dependency metadata."""

    source_id: str
    claim_id: str
    claim_text: str
    topic: str
    stance: EvidenceStance = EvidenceStance.SUPPORTS
    dataset_ids: list[str] = Field(default_factory=list)
    cited_source_ids: list[str] = Field(default_factory=list)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    effect_value: float | None = None


class DuplicatedDatasetGroup(BaseModel):
    """Multiple sources/claims relying on the same underlying dataset."""

    dataset_id: str
    source_ids: list[str]
    claim_ids: list[str]


class DependentCitationLink(BaseModel):
    """A citation dependency between two sources in the synthesis."""

    citing_source_id: str
    cited_source_id: str
    claim_ids: list[str] = Field(default_factory=list)


class ContradictionRecord(BaseModel):
    """Preserved contradictory findings for a topic."""

    topic: str
    supporting_claim_ids: list[str]
    refuting_claim_ids: list[str]
    supporting_source_ids: list[str]
    refuting_source_ids: list[str]
    description: str


class TopicSynthesis(BaseModel):
    """Synthesized evidence summary for a single topic."""

    topic: str
    total_claims: int = Field(ge=0)
    total_sources: int = Field(ge=0)
    independent_supporting_groups: int = Field(ge=0)
    independent_refuting_groups: int = Field(ge=0)
    repeated_reporting_count: int = Field(ge=0)
    corroboration_status: CorroborationStatus
    contradictions: list[ContradictionRecord] = Field(default_factory=list)
    duplicated_datasets: list[DuplicatedDatasetGroup] = Field(default_factory=list)
    dependent_citations: list[DependentCitationLink] = Field(default_factory=list)


class SynthesisResult(BaseModel):
    """Full evidence synthesis and contradiction mapping output."""

    topics: list[TopicSynthesis] = Field(default_factory=list)
    total_claims: int = Field(ge=0)
    total_contradictions: int = Field(ge=0)
    independent_corroboration_topics: int = Field(ge=0)
    repeated_reporting_only_topics: int = Field(ge=0)


class _UnionFind:
    """Disjoint-set structure for grouping non-independent sources."""

    def __init__(self, items: Iterable[str]) -> None:
        self._parent: dict[str, str] = {item: item for item in items}

    def find(self, item: str) -> str:
        parent = self._parent[item]
        if parent != item:
            self._parent[item] = self.find(parent)
        return self._parent[item]

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self._parent[rb] = ra


def synthesize_evidence(records: Iterable[SourceEvidenceRecord]) -> SynthesisResult:
    """Compare results across sources, detect dependencies, and preserve contradictions."""
    all_records = list(records)
    by_topic: dict[str, list[SourceEvidenceRecord]] = defaultdict(list)
    for rec in all_records:
        topic_key = rec.topic.strip() or "unspecified"
        by_topic[topic_key].append(rec)

    topic_syntheses: list[TopicSynthesis] = []
    total_contradictions = 0
    independent_topics = 0
    repeated_only_topics = 0

    for topic, topic_records in sorted(by_topic.items()):
        source_ids = sorted({r.source_id for r in topic_records})
        uf = _UnionFind(source_ids)

        # 1. Detect duplicated underlying datasets across sources
        dataset_to_records: dict[str, list[SourceEvidenceRecord]] = defaultdict(list)
        for rec in topic_records:
            for ds in rec.dataset_ids:
                ds_clean = ds.strip()
                if ds_clean:
                    dataset_to_records[ds_clean].append(rec)

        duplicated_datasets: list[DuplicatedDatasetGroup] = []
        for ds_id, ds_recs in sorted(dataset_to_records.items()):
            ds_sources = sorted({r.source_id for r in ds_recs})
            if len(ds_sources) > 1:
                duplicated_datasets.append(
                    DuplicatedDatasetGroup(
                        dataset_id=ds_id,
                        source_ids=ds_sources,
                        claim_ids=[r.claim_id for r in ds_recs],
                    )
                )
                first = ds_sources[0]
                for other in ds_sources[1:]:
                    uf.union(first, other)

        # 2. Detect dependent citations among sources in this topic
        source_set = set(source_ids)
        citation_map: dict[tuple[str, str], list[str]] = defaultdict(list)
        for rec in topic_records:
            for cited in rec.cited_source_ids:
                cited_clean = cited.strip()
                if cited_clean and cited_clean in source_set and cited_clean != rec.source_id:
                    citation_map[(rec.source_id, cited_clean)].append(rec.claim_id)
                    uf.union(rec.source_id, cited_clean)

        dependent_citations = [
            DependentCitationLink(
                citing_source_id=citing,
                cited_source_id=cited,
                claim_ids=cids,
            )
            for (citing, cited), cids in sorted(citation_map.items())
        ]

        # 3. Count independent supporting/refuting groups and preserve contradictions
        supporting = [r for r in topic_records if r.stance == EvidenceStance.SUPPORTS]
        refuting = [r for r in topic_records if r.stance == EvidenceStance.REFUTES]

        supp_groups = {uf.find(r.source_id) for r in supporting}
        ref_groups = {uf.find(r.source_id) for r in refuting}

        contradictions: list[ContradictionRecord] = []
        if supporting and refuting:
            contradictions.append(
                ContradictionRecord(
                    topic=topic,
                    supporting_claim_ids=[r.claim_id for r in supporting],
                    refuting_claim_ids=[r.claim_id for r in refuting],
                    supporting_source_ids=sorted({r.source_id for r in supporting}),
                    refuting_source_ids=sorted({r.source_id for r in refuting}),
                    description=(
                        f"Topic '{topic}' has {len(supporting)} supporting claim(s) and "
                        f"{len(refuting)} refuting claim(s) preserved."
                    ),
                )
            )
            total_contradictions += len(contradictions)

        # Repeated reporting count: sources beyond 1 per connected component
        comp_sources: dict[str, set[str]] = defaultdict(set)
        for sid in source_ids:
            comp_sources[uf.find(sid)].add(sid)
        repeated_reporting_count = sum(max(0, len(sids) - 1) for sids in comp_sources.values())

        if contradictions:
            status = CorroborationStatus.CONTRADICTED
        elif len(supp_groups) >= 2 or len(ref_groups) >= 2:
            status = CorroborationStatus.INDEPENDENTLY_CORROBORATED
            independent_topics += 1
        elif len(source_ids) > 1 and (len(supp_groups) == 1 or len(ref_groups) == 1):
            status = CorroborationStatus.REPEATED_REPORTING_ONLY
            repeated_only_topics += 1
        elif len(source_ids) == 1 and (supp_groups or ref_groups):
            status = CorroborationStatus.SINGLE_SOURCE
        else:
            status = CorroborationStatus.INCONCLUSIVE

        topic_syntheses.append(
            TopicSynthesis(
                topic=topic,
                total_claims=len(topic_records),
                total_sources=len(source_ids),
                independent_supporting_groups=len(supp_groups),
                independent_refuting_groups=len(ref_groups),
                repeated_reporting_count=repeated_reporting_count,
                corroboration_status=status,
                contradictions=contradictions,
                duplicated_datasets=duplicated_datasets,
                dependent_citations=dependent_citations,
            )
        )

    return SynthesisResult(
        topics=topic_syntheses,
        total_claims=len(all_records),
        total_contradictions=total_contradictions,
        independent_corroboration_topics=independent_topics,
        repeated_reporting_only_topics=repeated_only_topics,
    )
