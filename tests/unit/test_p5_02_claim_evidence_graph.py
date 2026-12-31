"""Unit and API tests for P5-02 — Claim and Evidence Graph."""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from packages.common_models.claim_evidence_graph import (
    ClaimLifecycleStage,
    ClaimRecord,
    ContradictionType,
    EvidenceEdge,
    EvidenceRelation,
    FreshnessPolicy,
    FreshnessStatus,
    SourceClass,
    SourceNode,
    StructuredFact,
)
from packages.discovery_contracts.claim_verification import ClaimStatus
from packages.evidence.claim_graph import (
    L3_VERIFIED_CAPABILITIES,
    ClaimEvidenceGraph,
    LifecycleTransitionError,
    canonicalize_url,
    normalize_text_fingerprint,
)

# Ensure apps/control-plane is importable for API route tests
_CONTROL_PLANE_DIR = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
if _CONTROL_PLANE_DIR not in sys.path:
    sys.path.insert(0, _CONTROL_PLANE_DIR)


def _base_time() -> datetime:
    return datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


def _make_source(
    source_id: str,
    url: str,
    *,
    title: str = "Technical Benchmark",
    publisher: str = "Independent Lab",
    source_class: SourceClass = SourceClass.PEER_REVIEWED_RESEARCH,
    origin_group: str | None = None,
    published_at: datetime | None = None,
    captured_at: datetime | None = None,
    methodology_described: bool = True,
    methodology_notes: str = "Reproducible benchmark harness",
    stated_limitations: list[str] | None = None,
) -> SourceNode:
    t0 = _base_time()
    return SourceNode(
        source_id=source_id,
        url=url,
        title=title,
        publisher=publisher,
        source_class=source_class,
        origin_group=origin_group,
        published_at=published_at or (t0 - timedelta(days=10)),
        captured_at=captured_at or t0,
        methodology_described=methodology_described,
        methodology_notes=methodology_notes,
        stated_limitations=stated_limitations or ["Single region test", "Synthetic traffic"],
    )


# ---------------------------------------------------------------------------
# 1. Claim records & lifecycle guards
# ---------------------------------------------------------------------------


def test_unsupported_claim_defaults_to_hypothesis_and_blocks_premature_promotion() -> None:
    graph = ClaimEvidenceGraph()
    claim = graph.add_claim(
        ClaimRecord(
            claim_id="clm_unsup",
            statement="Zero-copy IPC cuts worker latency by 40%.",
            original_question="Does zero-copy IPC reduce latency?",
            search_intent="benchmark IPC latency",
            lifecycle_stage=ClaimLifecycleStage.OBSERVATION,
        )
    )
    assert claim.is_hypothesis is True
    assert claim.verification_status == ClaimStatus.UNVERIFIED
    assert claim.confidence <= 0.25
    assert claim.uncertainty >= 0.75

    # Cannot create a claim directly in an evidence-gated stage
    with pytest.raises(LifecycleTransitionError):
        graph.add_claim(
            ClaimRecord(
                claim_id="clm_bad",
                statement="Claimed verified without evidence",
                lifecycle_stage=ClaimLifecycleStage.VERIFIED_FINDING,
            )
        )

    # Cannot promote to source_supported_fact without supporting evidence
    with pytest.raises(LifecycleTransitionError):
        graph.transition_claim("clm_unsup", ClaimLifecycleStage.SOURCE_SUPPORTED_FACT)


def test_full_7_stage_claim_lifecycle_progression_with_independent_evidence() -> None:
    t0 = _base_time()
    graph = ClaimEvidenceGraph(min_independent_corroboration=2)

    graph.add_source(
        _make_source("src_1", "https://lab-a.org/ipc-study", publisher="Lab A"),
        reference_date=t0,
    )
    graph.add_source(
        _make_source("src_2", "https://lab-b.edu/ipc-replication", publisher="Lab B"),
        reference_date=t0,
    )
    graph.add_claim(
        ClaimRecord(
            claim_id="clm_life",
            statement="Zero-copy shared memory reduces p95 IPC latency by >= 35%.",
            lifecycle_stage=ClaimLifecycleStage.OBSERVATION,
            created_at=t0,
            updated_at=t0,
        )
    )

    # 1 independent source -> allows source_supported_fact, NOT verified_finding
    graph.link_evidence(
        EvidenceEdge(
            edge_id="ev_1",
            source_id="src_1",
            claim_id="clm_life",
            relation=EvidenceRelation.SUPPORTS,
            excerpt="Lab A measured a 38% reduction in p95 IPC latency using shared memory.",
            structured_facts=[
                StructuredFact(subject="zero-copy-ipc", predicate="p95_reduction", value="38%")
            ],
            captured_at=t0,
        ),
        as_of=t0,
    )
    c1 = graph.transition_claim("clm_life", ClaimLifecycleStage.SOURCE_SUPPORTED_FACT, as_of=t0)
    assert c1.lifecycle_stage == ClaimLifecycleStage.SOURCE_SUPPORTED_FACT
    assert c1.is_hypothesis is False

    # Still blocked from verified_finding with only 1 independent source
    with pytest.raises(LifecycleTransitionError):
        graph.transition_claim("clm_life", ClaimLifecycleStage.VERIFIED_FINDING, as_of=t0)

    # Progress through candidate_problem -> hypothesis -> tested_hypothesis -> verified_finding -> real_world_outcome
    graph.transition_claim("clm_life", ClaimLifecycleStage.CANDIDATE_PROBLEM, as_of=t0)
    graph.transition_claim("clm_life", ClaimLifecycleStage.HYPOTHESIS, as_of=t0)
    graph.transition_claim("clm_life", ClaimLifecycleStage.TESTED_HYPOTHESIS, as_of=t0)

    # Add 2nd independent source
    graph.link_evidence(
        EvidenceEdge(
            edge_id="ev_2",
            source_id="src_2",
            claim_id="clm_life",
            relation=EvidenceRelation.SUPPORTS,
            excerpt="Independent replication at Lab B observed 41% lower p95 latency.",
            captured_at=t0,
        ),
        as_of=t0,
    )
    verified = graph.transition_claim("clm_life", ClaimLifecycleStage.VERIFIED_FINDING, as_of=t0)
    assert verified.lifecycle_stage == ClaimLifecycleStage.VERIFIED_FINDING
    assert verified.verification_status == ClaimStatus.VERIFIED

    outcome = graph.transition_claim("clm_life", ClaimLifecycleStage.REAL_WORLD_OUTCOME, as_of=t0)
    assert outcome.lifecycle_stage == ClaimLifecycleStage.REAL_WORLD_OUTCOME
    assert len(outcome.lifecycle_history) == 6


# ---------------------------------------------------------------------------
# 2. Source quality & strict source independence (no repetition inflation)
# ---------------------------------------------------------------------------


def test_repeated_copies_of_one_source_never_count_as_independent_corroboration() -> None:
    t0 = _base_time()
    graph = ClaimEvidenceGraph(min_independent_corroboration=2)

    # 5 different news/blog sites syndicating the exact same press release
    for idx in range(1, 6):
        graph.add_source(
            _make_source(
                f"src_pr_{idx}",
                f"https://news-site-{idx}.example/acme-press-release?utm_source=feed{idx}",
                title=f"Acme Press Release Copy {idx}",
                publisher=f"News Site {idx}",
                source_class=SourceClass.NEWS_JOURNALISM,
                origin_group="acme-press-release-2026-05",
            ),
            reference_date=t0,
        )

    graph.add_claim(
        ClaimRecord(
            claim_id="clm_pr",
            statement="Acme DB achieves 1M writes/sec on a single laptop.",
            lifecycle_stage=ClaimLifecycleStage.HYPOTHESIS,
            created_at=t0,
            updated_at=t0,
        )
    )

    for idx in range(1, 6):
        graph.link_evidence(
            EvidenceEdge(
                edge_id=f"ev_pr_{idx}",
                source_id=f"src_pr_{idx}",
                claim_id="clm_pr",
                relation=EvidenceRelation.SUPPORTS,
                excerpt="Acme announced today that Acme DB reaches 1M writes/sec on a laptop.",
                captured_at=t0,
            ),
            as_of=t0,
        )

    ev = graph.evaluate_claim("clm_pr", as_of=t0)
    assert ev.raw_supporting_count == 5
    assert ev.independent_supporting_count == 1
    assert ev.duplicate_sources_collapsed == 4
    assert ev.verification_status == ClaimStatus.UNVERIFIED
    assert any("Collapsed 4" in r for r in ev.uncertainty_reasons)


def test_verbatim_content_fingerprint_collapses_untagged_copies_and_utm_urls() -> None:
    t0 = _base_time()
    graph = ClaimEvidenceGraph(min_independent_corroboration=2)

    # Two distinct domains with NO origin_group, but identical copied excerpt text
    graph.add_source(
        _make_source(
            "src_copy_a", "https://blog-a.example/post", source_class=SourceClass.COMMUNITY_REPORT
        ),
        reference_date=t0,
    )
    graph.add_source(
        _make_source(
            "src_copy_b", "https://blog-b.example/repost", source_class=SourceClass.COMMUNITY_REPORT
        ),
        reference_date=t0,
    )
    # Same URL with different UTM parameters
    graph.add_source(
        _make_source(
            "src_copy_c",
            "https://blog-a.example/post?utm_source=twitter&utm_medium=social",
            source_class=SourceClass.COMMUNITY_REPORT,
        ),
        reference_date=t0,
    )

    graph.add_claim(
        ClaimRecord(
            claim_id="clm_fp",
            statement="Library X leaks file descriptors on timeout.",
            created_at=t0,
            updated_at=t0,
        )
    )
    copied_excerpt = "We observed Library X leaking 64 file descriptors whenever a timeout fires."
    for i, sid in enumerate(["src_copy_a", "src_copy_b", "src_copy_c"], start=1):
        graph.link_evidence(
            EvidenceEdge(
                edge_id=f"ev_fp_{i}",
                source_id=sid,
                claim_id="clm_fp",
                relation=EvidenceRelation.SUPPORTS,
                excerpt=copied_excerpt if i < 3 else "Different phrasing from same URL.",
                captured_at=t0,
            ),
            as_of=t0,
        )

    ev = graph.evaluate_claim("clm_fp", as_of=t0)
    assert ev.raw_supporting_count == 3
    assert ev.independent_supporting_count == 1
    assert ev.duplicate_sources_collapsed == 2
    assert (
        canonicalize_url("https://Blog-A.example/post/?utm_source=x")
        == "https://blog-a.example/post"
    )
    assert normalize_text_fingerprint("Hello,  World!") == normalize_text_fingerprint("hello world")


def test_source_quality_weights_peer_reviewed_higher_than_vendor_and_community() -> None:
    t0 = _base_time()
    graph = ClaimEvidenceGraph()
    peer = graph.add_source(
        _make_source(
            "s_peer", "https://acm.org/paper", source_class=SourceClass.PEER_REVIEWED_RESEARCH
        ),
        reference_date=t0,
    )
    vendor = graph.add_source(
        _make_source(
            "s_vendor",
            "https://vendor.example/blog",
            source_class=SourceClass.VENDOR_CLAIM,
            methodology_described=False,
            stated_limitations=[],
        ),
        reference_date=t0,
    )
    community = graph.add_source(
        _make_source(
            "s_comm",
            "https://forum.example/thread/1",
            source_class=SourceClass.COMMUNITY_REPORT,
            methodology_described=False,
            stated_limitations=[],
        ),
        reference_date=t0,
    )
    assert peer.quality_summary is not None
    assert vendor.quality_summary is not None
    assert community.quality_summary is not None
    assert peer.quality_summary.quality_weight > vendor.quality_summary.quality_weight
    assert vendor.quality_summary.quality_weight > community.quality_summary.quality_weight


# ---------------------------------------------------------------------------
# 3. Contradiction detection (source-level & cross-claim)
# ---------------------------------------------------------------------------


def test_source_level_and_cross_claim_contradictions_are_detected_and_shown() -> None:
    t0 = _base_time()
    graph = ClaimEvidenceGraph()

    graph.add_source(_make_source("s1", "https://bench-a.org/r1"), reference_date=t0)
    graph.add_source(_make_source("s2", "https://bench-b.org/r2"), reference_date=t0)
    graph.add_source(_make_source("s3", "https://bench-c.org/r3"), reference_date=t0)

    graph.add_claim(
        ClaimRecord(
            claim_id="clm_a",
            statement="Postgres 17 improves vacuum throughput by 30%.",
            created_at=t0,
            updated_at=t0,
        )
    )
    graph.add_claim(
        ClaimRecord(
            claim_id="clm_b",
            statement="Postgres 17 improves vacuum throughput by 5%.",
            created_at=t0,
            updated_at=t0,
        )
    )

    # Support clm_a with s1 and challenge clm_a with s2
    graph.link_evidence(
        EvidenceEdge(
            edge_id="ev_sup_a",
            source_id="s1",
            claim_id="clm_a",
            relation=EvidenceRelation.SUPPORTS,
            excerpt="Bench A recorded 30% higher vacuum throughput on Postgres 17.",
            structured_facts=[
                StructuredFact(
                    subject="postgres-17", predicate="vacuum_throughput_gain", value="30%"
                )
            ],
            captured_at=t0,
        ),
        as_of=t0,
    )
    graph.link_evidence(
        EvidenceEdge(
            edge_id="ev_chl_a",
            source_id="s2",
            claim_id="clm_a",
            relation=EvidenceRelation.CHALLENGES,
            excerpt="Bench B saw no statistically significant gain under heavy write contention.",
            captured_at=t0,
        ),
        as_of=t0,
    )
    # Support clm_b with conflicting structured fact for (postgres-17, vacuum_throughput_gain)
    graph.link_evidence(
        EvidenceEdge(
            edge_id="ev_sup_b",
            source_id="s3",
            claim_id="clm_b",
            relation=EvidenceRelation.SUPPORTS,
            excerpt="Bench C measured only a 5% gain in vacuum throughput.",
            structured_facts=[
                StructuredFact(
                    subject="postgres-17", predicate="vacuum_throughput_gain", value="5%"
                )
            ],
            captured_at=t0,
        ),
        as_of=t0,
    )

    eval_a = graph.evaluate_claim("clm_a", as_of=t0)
    assert eval_a.verification_status == ClaimStatus.CONTESTED
    assert eval_a.confidence <= 0.55
    assert eval_a.uncertainty >= 0.45

    contradictions = graph.detect_contradictions(as_of=t0)
    types = {c.contradiction_type for c in contradictions}
    assert ContradictionType.SOURCE_CHALLENGE in types
    assert ContradictionType.CROSS_CLAIM_CONFLICT in types

    cross = [
        c for c in contradictions if c.contradiction_type == ContradictionType.CROSS_CLAIM_CONFLICT
    ][0]
    assert set(cross.claim_ids) == {"clm_a", "clm_b"}
    assert set(cross.conflicting_values) == {"30%", "5%"}


# ---------------------------------------------------------------------------
# 4. Freshness, expiry, and confidence decay
# ---------------------------------------------------------------------------


def test_freshness_expiry_decays_confidence_and_blocks_verification() -> None:
    t0 = _base_time()
    graph = ClaimEvidenceGraph(min_independent_corroboration=2)

    graph.add_source(
        _make_source("sf1", "https://docs-1.dev/spec", published_at=t0), reference_date=t0
    )
    graph.add_source(
        _make_source("sf2", "https://docs-2.dev/spec", published_at=t0), reference_date=t0
    )
    graph.add_claim(
        ClaimRecord(
            claim_id="clm_fresh",
            statement="Framework Z defaults to HTTP/3.",
            freshness_policy=FreshnessPolicy(ttl_days=60, review_after_days=30),
            created_at=t0,
            updated_at=t0,
        )
    )
    graph.link_evidence(
        EvidenceEdge(
            edge_id="ev_f1",
            source_id="sf1",
            claim_id="clm_fresh",
            relation=EvidenceRelation.SUPPORTS,
            excerpt="Framework Z enables HTTP/3 by default.",
            published_at=t0,
            captured_at=t0,
        ),
        as_of=t0,
    )
    graph.link_evidence(
        EvidenceEdge(
            edge_id="ev_f2",
            source_id="sf2",
            claim_id="clm_fresh",
            relation=EvidenceRelation.SUPPORTS,
            excerpt="Independent audit confirmed HTTP/3 is active by default.",
            published_at=t0,
            captured_at=t0,
        ),
        as_of=t0,
    )

    ev_fresh = graph.evaluate_claim("clm_fresh", as_of=t0 + timedelta(days=5))
    ev_stale = graph.evaluate_claim("clm_fresh", as_of=t0 + timedelta(days=35))
    ev_expired = graph.evaluate_claim("clm_fresh", as_of=t0 + timedelta(days=65))

    assert ev_fresh.freshness_status == FreshnessStatus.FRESH
    assert ev_stale.freshness_status == FreshnessStatus.STALE
    assert ev_expired.freshness_status == FreshnessStatus.EXPIRED
    assert ev_fresh.confidence > ev_stale.confidence > ev_expired.confidence

    # Expired claim cannot be promoted to verified_finding
    graph.transition_claim("clm_fresh", ClaimLifecycleStage.TESTED_HYPOTHESIS, as_of=t0)
    with pytest.raises(LifecycleTransitionError):
        graph.transition_claim(
            "clm_fresh",
            ClaimLifecycleStage.VERIFIED_FINDING,
            as_of=t0 + timedelta(days=65),
        )

    sweep = graph.sweep_freshness(as_of=t0 + timedelta(days=65))
    assert sweep.total_claims == 1
    assert sweep.expired_count == 1
    assert sweep.expired_claim_ids == ["clm_fresh"]


# ---------------------------------------------------------------------------
# 5. Traceable Research Dossier acceptance guarantees
# ---------------------------------------------------------------------------


def test_research_dossier_enforces_traceability_hypotheses_and_visible_conflicts() -> None:
    t0 = _base_time()
    graph = ClaimEvidenceGraph()

    graph.add_source(_make_source("sd1", "https://primary-a.org/report"), reference_date=t0)
    graph.add_source(_make_source("sd2", "https://primary-b.org/counter"), reference_date=t0)

    # Supported (with conflict) claim
    graph.add_claim(
        ClaimRecord(
            claim_id="clm_fact",
            statement="SQLite WAL mode sustains 10k concurrent reads/sec.",
            created_at=t0,
            updated_at=t0,
        )
    )
    graph.link_evidence(
        EvidenceEdge(
            edge_id="ev_d1",
            source_id="sd1",
            claim_id="clm_fact",
            relation=EvidenceRelation.SUPPORTS,
            excerpt="Primary A measured 11.2k concurrent reads/sec in WAL mode.",
            captured_at=t0,
        ),
        as_of=t0,
    )
    graph.link_evidence(
        EvidenceEdge(
            edge_id="ev_d2",
            source_id="sd2",
            claim_id="clm_fact",
            relation=EvidenceRelation.CHALLENGES,
            excerpt="Primary B saw read stalls under checkpoint starvation.",
            captured_at=t0,
        ),
        as_of=t0,
    )

    # Unsupported claim -> must become hypothesis in dossier
    graph.add_claim(
        ClaimRecord(
            claim_id="clm_hyp",
            statement="Switching to io_uring will double SQLite write throughput.",
            created_at=t0,
            updated_at=t0,
        )
    )

    dossier = graph.build_research_dossier(
        title="SQLite Concurrency Study",
        research_question="How does SQLite perform under concurrent read/write loads?",
        as_of=t0,
    )

    assert dossier.traceability_passed is True
    assert len(dossier.factual_conclusions) == 1
    assert dossier.factual_conclusions[0].claim_id == "clm_fact"
    assert dossier.factual_conclusions[0].conclusion_type == "factual"
    assert len(dossier.factual_conclusions[0].supporting_evidence_ids) == 1
    assert len(dossier.factual_conclusions[0].challenging_evidence_ids) == 1
    assert len(dossier.factual_conclusions[0].source_urls) == 2

    assert len(dossier.hypotheses) == 1
    assert dossier.hypotheses[0].claim_id == "clm_hyp"
    assert dossier.hypotheses[0].conclusion_type == "hypothesis"
    assert dossier.hypotheses[0].lifecycle_stage == ClaimLifecycleStage.HYPOTHESIS

    # Conflicting evidence is shown, never hidden
    assert len(dossier.contradictions) == 1
    assert dossier.contradictions[0].claim_ids == ["clm_fact"]


# ---------------------------------------------------------------------------
# 6. Control Plane API routes
# ---------------------------------------------------------------------------


def test_claim_graph_api_routes_end_to_end() -> None:
    from app.claim_graph_routes import reset_claim_graph

    from app.main import app

    reset_claim_graph()
    client = TestClient(app)

    # L3 capabilities endpoint
    l3_resp = client.get("/api/v1/discovery/claim-graph/capabilities/l3")
    assert l3_resp.status_code == 200
    assert set(l3_resp.json().keys()) == set(L3_VERIFIED_CAPABILITIES.keys())

    # Register two independent sources
    s1 = client.post(
        "/api/v1/discovery/claim-graph/sources",
        json={
            "source_id": "api_src_1",
            "url": "https://spec.example.org/rfc-1",
            "title": "Official Spec",
            "publisher": "Standards Body",
            "source_class": "standards_spec",
            "methodology_described": True,
            "methodology_notes": "Normative spec",
        },
    )
    assert s1.status_code == 201
    assert s1.json()["quality_summary"]["quality_weight"] > 0.7

    s2 = client.post(
        "/api/v1/discovery/claim-graph/sources",
        json={
            "source_id": "api_src_2",
            "url": "https://journal.example.edu/paper-1",
            "title": "Independent Study",
            "publisher": "University Press",
            "source_class": "peer_reviewed_research",
        },
    )
    assert s2.status_code == 201

    # Reject premature verified claim creation
    bad_claim = client.post(
        "/api/v1/discovery/claim-graph/claims",
        json={
            "claim_id": "api_clm_bad",
            "statement": "Unbacked verified claim",
            "lifecycle_stage": "verified_finding",
        },
    )
    assert bad_claim.status_code == 422

    # Create hypothesis claim & unsupported claim
    c1 = client.post(
        "/api/v1/discovery/claim-graph/claims",
        json={
            "claim_id": "api_clm_1",
            "statement": "TLS 1.3 reduces handshake RTT to 1-RTT.",
            "lifecycle_stage": "hypothesis",
        },
    )
    assert c1.status_code == 201
    assert c1.json()["is_hypothesis"] is True

    c2 = client.post(
        "/api/v1/discovery/claim-graph/claims",
        json={
            "claim_id": "api_clm_unsup",
            "statement": "Post-quantum KEM adds negligible CPU overhead on all IoT chips.",
            "lifecycle_stage": "hypothesis",
        },
    )
    assert c2.status_code == 201

    # Transition without evidence -> 409 Conflict
    fail_tr = client.post(
        "/api/v1/discovery/claim-graph/claims/api_clm_1/transition",
        json={"target_stage": "source_supported_fact"},
    )
    assert fail_tr.status_code == 409

    # Link two independent supporting edges
    for idx, sid in enumerate(["api_src_1", "api_src_2"], start=1):
        ev = client.post(
            "/api/v1/discovery/claim-graph/evidence",
            json={
                "edge_id": f"api_ev_{idx}",
                "source_id": sid,
                "claim_id": "api_clm_1",
                "relation": "supports",
                "excerpt": f"Source {idx} confirms TLS 1.3 completes standard handshake in 1-RTT.",
            },
        )
        assert ev.status_code == 201

    # Transition hypothesis -> tested_hypothesis -> verified_finding
    t1 = client.post(
        "/api/v1/discovery/claim-graph/claims/api_clm_1/transition",
        json={"target_stage": "tested_hypothesis", "reason": "Benchmarked against RFC 8446"},
    )
    assert t1.status_code == 200
    t2 = client.post(
        "/api/v1/discovery/claim-graph/claims/api_clm_1/transition",
        json={
            "target_stage": "verified_finding",
            "reason": "Corroborated by 2 independent sources",
        },
    )
    assert t2.status_code == 200
    assert t2.json()["lifecycle_stage"] == "verified_finding"

    # Evaluate claim
    eval_resp = client.get("/api/v1/discovery/claim-graph/claims/api_clm_1")
    assert eval_resp.status_code == 200
    assert eval_resp.json()["independent_supporting_count"] == 2
    assert eval_resp.json()["verification_status"] == "verified"

    # Freshness sweep & contradictions
    assert client.get("/api/v1/discovery/claim-graph/contradictions").status_code == 200
    sweep = client.post("/api/v1/discovery/claim-graph/freshness/sweep", json={})
    assert sweep.status_code == 200
    assert sweep.json()["total_claims"] == 2

    # Build traceable dossier
    dos = client.post(
        "/api/v1/discovery/claim-graph/dossiers",
        json={
            "title": "TLS 1.3 Research Dossier",
            "research_question": "What is the handshake latency of TLS 1.3?",
        },
    )
    assert dos.status_code == 201
    body = dos.json()
    assert body["traceability_passed"] is True
    assert len(body["factual_conclusions"]) == 1
    assert len(body["hypotheses"]) == 1
    assert body["hypotheses"][0]["claim_id"] == "api_clm_unsup"
