"""Unit tests for PR IA-12 — Shared Intelligence Memory Integration."""

from __future__ import annotations

import pytest

from packages.common_models.shared_intelligence_memory import (
    AccessControlPolicy,
    KnowledgeClass,
    MemoryDomain,
    MemoryQuery,
    MemoryRecord,
    ProductScope,
    RetentionPolicy,
    SourceReference,
    VerificationStatus,
)
from workers.intelligence.shared_intelligence_memory import (
    DuplicateMemoryRecordError,
    MemoryAccessDeniedError,
    RetentionPolicyViolationError,
    SharedIntelligenceMemoryStore,
    UnverifiedTrustEscalationError,
    VerifiedRecordOverwriteError,
)


def _ref(source_id: str = "src-1", source_type: str = "repo_commit") -> SourceReference:
    return SourceReference(
        source_id=source_id,
        source_type=source_type,
        uri="https://github.com/envior/repo",
        commit_sha="abc1234",
        excerpt="verified evidence",
    )


def test_all_seven_memory_domains_are_strictly_separated() -> None:
    store = SharedIntelligenceMemoryStore()
    for domain in MemoryDomain:
        rec = MemoryRecord(
            domain=domain,
            record_type=f"{domain.value}_entry",
            title=f"{domain.value} title",
            content=f"content for {domain.value}",
            project_id="proj-1",
        )
        store.store_record(rec, requester_product=ProductScope.ENVIOR)

    stats = store.get_domain_stats()
    assert set(stats.keys()) == {
        "research",
        "software",
        "project",
        "agent",
        "model",
        "execution",
        "evaluation",
    }
    for domain in MemoryDomain:
        found = store.query_records(
            MemoryQuery(requester_product=ProductScope.ENVIOR, domain=domain)
        )
        assert len(found) == 1
        assert found[0].domain == domain


def test_both_products_can_access_authorized_shared_memory() -> None:
    store = SharedIntelligenceMemoryStore()
    shared_record = MemoryRecord(
        domain=MemoryDomain.RESEARCH,
        record_type="finding",
        title="Latency benchmark",
        content="Qwen 2.5 Coder 14B achieves 45 tok/s on local GPU",
        source_refs=[_ref("bench-1", "benchmark")],
        project_id="proj-shared",
        access_control=AccessControlPolicy(
            owner_product=ProductScope.SHARED,
            read_products=[ProductScope.ENVIOR, ProductScope.DSCVRYSRCH],
            write_products=[ProductScope.ENVIOR, ProductScope.DSCVRYSRCH],
        ),
    )
    res = store.store_record(shared_record, requester_product=ProductScope.DSCVRYSRCH)

    envior_view = store.get_record(res.record.record_id, requester_product=ProductScope.ENVIOR)
    dscvry_view = store.get_record(res.record.record_id, requester_product=ProductScope.DSCVRYSRCH)
    assert envior_view.record_id == dscvry_view.record_id
    assert envior_view.content == shared_record.content


def test_product_specific_memory_remains_logically_separated() -> None:
    store = SharedIntelligenceMemoryStore()
    envior_private = MemoryRecord(
        domain=MemoryDomain.SOFTWARE,
        record_type="capability_secret",
        content="ENVIOR internal deployment topology",
        access_control=AccessControlPolicy(
            owner_product=ProductScope.ENVIOR,
            read_products=[ProductScope.ENVIOR],
            write_products=[ProductScope.ENVIOR],
        ),
    )
    stored = store.store_record(envior_private, requester_product=ProductScope.ENVIOR).record

    with pytest.raises(MemoryAccessDeniedError):
        store.get_record(stored.record_id, requester_product=ProductScope.DSCVRYSRCH)

    dscvry_results = store.query_records(
        MemoryQuery(requester_product=ProductScope.DSCVRYSRCH, domain=MemoryDomain.SOFTWARE)
    )
    assert dscvry_results == []

    envior_results = store.query_records(
        MemoryQuery(requester_product=ProductScope.ENVIOR, domain=MemoryDomain.SOFTWARE)
    )
    assert len(envior_results) == 1
    assert envior_results[0].record_id == stored.record_id


def test_unverified_information_is_distinguishable_and_cannot_escalate_silently() -> None:
    store = SharedIntelligenceMemoryStore()

    # Model suggestion cannot be stored directly as verified
    bad_record = MemoryRecord(
        domain=MemoryDomain.SOFTWARE,
        record_type="pattern",
        content="Unverified LLM claim",
        source_refs=[_ref()],
        knowledge_class=KnowledgeClass.MODEL_SUGGESTION,
        verification_status=VerificationStatus.VERIFIED,
    )
    with pytest.raises(UnverifiedTrustEscalationError):
        store.store_record(bad_record, requester_product=ProductScope.ENVIOR)

    # Store unverified suggestion and verified capability
    suggestion = store.store_record(
        MemoryRecord(
            domain=MemoryDomain.SOFTWARE,
            record_type="pattern",
            content="Suggested caching strategy",
            knowledge_class=KnowledgeClass.MODEL_SUGGESTION,
            verification_status=VerificationStatus.UNVERIFIED,
            confidence=0.4,
        ),
        requester_product=ProductScope.ENVIOR,
    ).record
    assert not suggestion.is_verified
    assert not suggestion.is_trusted

    verified_cap = store.store_record(
        MemoryRecord(
            domain=MemoryDomain.SOFTWARE,
            record_type="capability",
            content="L3 verified qdrant-client-data-models",
            source_refs=[_ref("l3-qdrant", "test_run")],
            knowledge_class=KnowledgeClass.VERIFIED_CAPABILITY,
            verification_status=VerificationStatus.VERIFIED,
            confidence=0.98,
        ),
        requester_product=ProductScope.ENVIOR,
    ).record
    assert verified_cap.is_verified
    assert verified_cap.is_trusted

    verified_only = store.query_records(
        MemoryQuery(
            requester_product=ProductScope.ENVIOR,
            domain=MemoryDomain.SOFTWARE,
            verified_only=True,
        )
    )
    assert [r.record_id for r in verified_only] == [verified_cap.record_id]


def test_duplicate_records_are_detected_and_can_be_rejected() -> None:
    store = SharedIntelligenceMemoryStore()
    first = store.store_record(
        MemoryRecord(
            domain=MemoryDomain.EXECUTION,
            record_type="test_outcome",
            content="  Pytest passed   with 100% coverage  ",
            project_id="proj-dup",
        ),
        requester_product=ProductScope.ENVIOR,
    )
    assert not first.duplicate_detected

    dup_check = store.detect_duplicates(
        domain=MemoryDomain.EXECUTION,
        record_type="test_outcome",
        content="pytest passed with 100% coverage",
        project_id="proj-dup",
    )
    assert dup_check.is_duplicate
    assert first.record.record_id in dup_check.matching_record_ids

    with pytest.raises(DuplicateMemoryRecordError):
        store.store_record(
            MemoryRecord(
                domain=MemoryDomain.EXECUTION,
                record_type="test_outcome",
                content="pytest passed with 100% coverage",
                project_id="proj-dup",
            ),
            requester_product=ProductScope.ENVIOR,
            reject_duplicates=True,
        )


def test_verified_records_cannot_be_silently_overwritten_and_supersession_preserves_provenance() -> (
    None
):
    store = SharedIntelligenceMemoryStore()
    v1 = store.store_record(
        MemoryRecord(
            domain=MemoryDomain.EVALUATION,
            record_type="benchmark_score",
            title="Routing accuracy v1",
            content="Accuracy 91.2%",
            source_refs=[_ref("eval-1", "benchmark")],
            knowledge_class=KnowledgeClass.INDEPENDENTLY_VERIFIED,
            verification_status=VerificationStatus.VERIFIED,
            confidence=0.95,
        ),
        requester_product=ProductScope.ENVIOR,
    ).record

    # Direct update must be blocked
    with pytest.raises(VerifiedRecordOverwriteError):
        store.update_record(
            v1.record_id,
            requester_product=ProductScope.ENVIOR,
            content="Accuracy 99.9%",
        )

    # Supersession creates v2 and preserves v1 + provenance
    v2 = store.supersede_record(
        v1.record_id,
        requester_product=ProductScope.ENVIOR,
        new_content="Accuracy 94.6% after calibration",
        new_source_refs=[_ref("eval-2", "benchmark")],
    )
    assert v2.version == 2
    assert v2.supersedes_record_id == v1.record_id

    old_v1 = store.get_record(v1.record_id, requester_product=ProductScope.ENVIOR)
    assert old_v1.verification_status == VerificationStatus.SUPERSEDED
    assert old_v1.superseded_by_record_id == v2.record_id

    chain = store.get_provenance_chain(v2.record_id, requester_product=ProductScope.ENVIOR)
    assert [r.record_id for r in chain.lineage] == [v1.record_id, v2.record_id]
    assert {ref.source_id for ref in chain.all_source_refs} == {"eval-1", "eval-2"}


def test_verify_record_and_retention_policy_removal() -> None:
    store = SharedIntelligenceMemoryStore()
    rec = store.store_record(
        MemoryRecord(
            domain=MemoryDomain.AGENT,
            record_type="lesson",
            content="Always run ruff before pytest",
            agent_id="qwen-w12",
            retention_policy=RetentionPolicy.AUDIT_LOCKED,
        ),
        requester_product=ProductScope.ENVIOR,
    ).record

    verified = store.verify_record(
        rec.record_id,
        verifier_id="eval-harness",
        evidence_ref=_ref("run-42", "test_run"),
        promoted_class=KnowledgeClass.HUMAN_APPROVED,
        requester_product=ProductScope.ENVIOR,
    )
    assert verified.is_verified
    assert verified.verified_by == "eval-harness"

    with pytest.raises(RetentionPolicyViolationError):
        store.remove_record(
            rec.record_id,
            requester_product=ProductScope.ENVIOR,
            reason="cleanup",
        )
