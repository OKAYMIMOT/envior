"""Unit tests and ENVIOR benchmark for P2-02 — Hybrid retrieval and ranking."""

from __future__ import annotations

from workers.intelligence.hybrid_retrieval import (
    BenchmarkTask,
    HybridRetriever,
    RetrievalConstraints,
    compare_hybrid_vs_baseline,
    evaluate_retrieval_metrics,
)


def _sample_envior_catalog() -> list[dict]:
    """Realistic ENVIOR capability catalog with L3-verified assets and distractors."""
    return [
        {
            "id": "instructor-data-models",
            "name": "instructor-data-models",
            "summary": "Structured Pydantic data models and response schemas for LLM outputs",
            "languages": ["python"],
            "frameworks": ["pydantic", "fastapi"],
            "level": "data-models",
            "license": "MIT",
            "maturity": "L3",
            "verified": True,
            "age_days": 12,
            "symbols": ["InstructorResponseModel", "StructuredOutputSchema"],
            "interfaces": ["pydantic.BaseModel"],
            "dependency_closure": ["pydantic", "instructor-api-subsystem"],
            "source_paths": ["capabilities/instructor/models.py"],
            "provenance": {
                "commit_sha": "abc1111",
                "repo_url": "https://github.com/jxnl/instructor",
            },
        },
        {
            "id": "instructor-api-subsystem",
            "name": "instructor-api-subsystem",
            "summary": "API subsystem for structured extraction and typed LLM client calls",
            "languages": ["python"],
            "frameworks": ["fastapi", "pydantic"],
            "level": "api-subsystem",
            "license": "MIT",
            "maturity": "L3",
            "verified": True,
            "age_days": 10,
            "symbols": ["InstructorClient", "patch_openai"],
            "interfaces": ["POST /extract"],
            "depends_on": ["instructor-data-models"],
            "dependency_closure": ["fastapi", "pydantic"],
            "source_paths": ["capabilities/instructor/api.py"],
            "provenance": {
                "commit_sha": "abc1112",
                "repo_url": "https://github.com/jxnl/instructor",
            },
        },
        {
            "id": "instructor-container-blueprint",
            "name": "instructor-container-blueprint",
            "summary": "Container blueprint and Dockerfile for deploying instructor services",
            "languages": ["python"],
            "frameworks": ["docker", "fastapi"],
            "level": "container-blueprint",
            "license": "MIT",
            "maturity": "L3",
            "verified": True,
            "age_days": 15,
            "symbols": ["InstructorDockerfile", "build_container"],
            "depends_on": ["instructor-api-subsystem"],
            "source_paths": ["capabilities/instructor/Dockerfile"],
            "provenance": {"commit_sha": "abc1113"},
        },
        {
            "id": "qdrant-client-data-models",
            "name": "qdrant-client-data-models",
            "summary": "Vector search point payloads, collections, and Qdrant filter models",
            "languages": ["python"],
            "frameworks": ["pydantic", "qdrant"],
            "level": "data-models",
            "license": "Apache-2.0",
            "maturity": "L3",
            "verified": True,
            "age_days": 20,
            "symbols": ["PointStruct", "FilterModel", "VectorParams"],
            "interfaces": ["qdrant.models"],
            "source_paths": ["capabilities/qdrant/models.py"],
            "provenance": {"commit_sha": "def2221"},
        },
        {
            "id": "stripe-python-api-subsystem",
            "name": "stripe-python-api-subsystem",
            "summary": "Payment intents, checkout sessions, and Stripe webhook API subsystem",
            "languages": ["python"],
            "frameworks": ["fastapi", "stripe"],
            "level": "api-subsystem",
            "license": "MIT",
            "maturity": "L3",
            "verified": True,
            "age_days": 8,
            "symbols": ["StripeWebhookHandler", "create_checkout_session"],
            "interfaces": ["POST /webhooks/stripe"],
            "source_paths": ["capabilities/stripe/api.py"],
            "provenance": {"commit_sha": "ghi3331"},
        },
        {
            "id": "resend-python-container-blueprint",
            "name": "resend-python-container-blueprint",
            "summary": "Transactional email delivery container blueprint using Resend SDK",
            "languages": ["python"],
            "frameworks": ["docker", "resend"],
            "level": "container-blueprint",
            "license": "MIT",
            "maturity": "L3",
            "verified": True,
            "age_days": 14,
            "symbols": ["ResendEmailContainer", "send_transactional_email"],
            "source_paths": ["capabilities/resend/Dockerfile"],
            "provenance": {"commit_sha": "jkl4441"},
        },
        {
            "id": "openai-swarm-data-models",
            "name": "openai-swarm-data-models",
            "summary": "Multi-agent handoff and swarm orchestration data models",
            "languages": ["python"],
            "frameworks": ["pydantic"],
            "level": "data-models",
            "license": "MIT",
            "maturity": "L3",
            "verified": True,
            "age_days": 18,
            "symbols": ["SwarmAgent", "HandoffResult"],
            "source_paths": ["capabilities/swarm/models.py"],
            "provenance": {"commit_sha": "mno5551"},
        },
        {
            "id": "unleash-client-python-container-blueprint",
            "name": "unleash-client-python-container-blueprint",
            "summary": "Feature flag evaluation container blueprint with Unleash Python client",
            "languages": ["python"],
            "frameworks": ["docker", "unleash"],
            "level": "container-blueprint",
            "license": "Apache-2.0",
            "maturity": "L3",
            "verified": True,
            "age_days": 22,
            "symbols": ["UnleashFeatureFlagClient", "is_enabled"],
            "source_paths": ["capabilities/unleash/Dockerfile"],
            "provenance": {"commit_sha": "pqr6661"},
        },
        # Distractors: unlicensed, stale, unverified, incompatible, near-duplicate
        {
            "id": "unlicensed-stripe-clone",
            "name": "unlicensed-stripe-clone",
            "summary": "Payment intents, checkout sessions, and Stripe webhook API subsystem",
            "languages": ["python"],
            "frameworks": ["fastapi", "stripe"],
            "level": "api-subsystem",
            "license": "GPL-3.0",
            "maturity": "L1",
            "verified": False,
            "age_days": 5,
            "symbols": ["StripeWebhookHandler"],
            "source_paths": ["untrusted/stripe_clone.py"],
            "provenance": {"commit_sha": "bad0001"},
        },
        {
            "id": "stale-qdrant-models",
            "name": "stale-qdrant-models",
            "summary": "Vector search point payloads and Qdrant filter models (legacy v0)",
            "languages": ["python"],
            "frameworks": ["pydantic", "qdrant"],
            "level": "data-models",
            "license": "Apache-2.0",
            "maturity": "L1",
            "verified": False,
            "age_days": 420,
            "stale": True,
            "symbols": ["PointStruct"],
            "source_paths": ["legacy/qdrant_v0.py"],
            "provenance": {"commit_sha": "old0002"},
        },
        {
            "id": "instructor-data-models-dup",
            "name": "instructor-data-models-dup",
            "canonical_name": "instructor-data-models",
            "summary": "Structured Pydantic data models and response schemas for LLM outputs",
            "languages": ["python"],
            "frameworks": ["pydantic", "fastapi"],
            "level": "data-models",
            "license": "MIT",
            "maturity": "L2",
            "verified": False,
            "age_days": 12,
            "symbols": ["InstructorResponseModel", "StructuredOutputSchema"],
            "source_paths": ["capabilities/instructor/models_copy.py"],
            "provenance": {"commit_sha": "dup0003"},
        },
    ]


def test_exact_symbol_and_lexical_retrieval_with_citations() -> None:
    retriever = HybridRetriever(_sample_envior_catalog())
    resp = retriever.retrieve(
        "StripeWebhookHandler payment webhook",
        symbols=["StripeWebhookHandler"],
        constraints=RetrievalConstraints(language="python", strict_filter=True),
        top_k=3,
    )

    assert resp.results
    top = resp.results[0]
    assert top.asset_id == "stripe-python-api-subsystem"
    assert "stripewebhookhandler" in top.explanation.matched_symbols
    assert top.explanation.summary
    assert top.citations.commit_sha == "ghi3331"
    assert "capabilities/stripe/api.py" in top.citations.source_paths
    # Unlicensed GPL-3.0 clone must be filtered out under strict constraints
    filtered_ids = {f["asset_id"] for f in resp.filtered_out}
    assert "unlicensed-stripe-clone" in filtered_ids


def test_soft_constraints_visibly_downgrade_unverified_and_stale() -> None:
    retriever = HybridRetriever(_sample_envior_catalog())
    resp = retriever.retrieve(
        "qdrant vector search filter models",
        constraints=RetrievalConstraints(
            language="python",
            min_maturity="L3",
            require_verified=True,
            max_staleness_days=180,
            strict_filter=False,
        ),
        top_k=5,
        suppress_duplicates=False,
    )

    ids = [r.asset_id for r in resp.results]
    assert ids[0] == "qdrant-client-data-models"
    assert not resp.results[0].downgraded

    stale_matches = [r for r in resp.results if r.asset_id == "stale-qdrant-models"]
    assert stale_matches
    assert stale_matches[0].downgraded is True
    assert any("stale" in reason for reason in stale_matches[0].downgrade_reasons)
    assert any("unverified" in reason for reason in stale_matches[0].downgrade_reasons)
    assert resp.results[0].score > stale_matches[0].score


def test_graph_neighborhood_expansion_promotes_connected_assets() -> None:
    retriever = HybridRetriever(_sample_envior_catalog())
    # Query matches instructor-api-subsystem directly; graph expansion should boost its neighbors
    resp = retriever.retrieve(
        "patch_openai structured extraction",
        symbols=["patch_openai"],
        constraints=RetrievalConstraints(language="python", strict_filter=True),
        top_k=5,
        expand_graph=True,
    )

    by_id = {r.asset_id: r for r in resp.results}
    assert "instructor-api-subsystem" in by_id
    # instructor-container-blueprint depends on instructor-api-subsystem
    assert "instructor-container-blueprint" in by_id
    assert (
        "instructor-api-subsystem"
        in by_id["instructor-container-blueprint"].explanation.expanded_from
    )
    assert by_id["instructor-container-blueprint"].explanation.graph_boost > 0.0


def test_duplicate_and_near_duplicate_suppression() -> None:
    retriever = HybridRetriever(_sample_envior_catalog())
    resp = retriever.retrieve(
        "Structured Pydantic data models for LLM outputs",
        constraints=RetrievalConstraints(language="python", strict_filter=False),
        top_k=5,
        suppress_duplicates=True,
    )

    kept_ids = [r.asset_id for r in resp.results]
    assert "instructor-data-models" in kept_ids
    assert "instructor-data-models-dup" not in kept_ids
    assert any(
        s["asset_id"] == "instructor-data-models-dup"
        and s["suppressed_by"] == "instructor-data-models"
        for s in resp.suppressed_duplicates
    )


def test_metrics_computation_exact_values() -> None:
    metrics = evaluate_retrieval_metrics(
        ranked_ids=["a", "b", "c"],
        relevant_ids={"b", "d"},
        violating_ids={"a"},
        k=3,
    )
    assert metrics["precision_at_k"] == round(1 / 3, 4)
    assert metrics["recall_at_k"] == 0.5
    assert metrics["mrr"] == 0.5
    assert metrics["constraint_violation_rate"] == round(1 / 3, 4)
    assert 0.0 < metrics["ndcg_at_k"] < 1.0


def test_envior_benchmark_outperforms_baseline() -> None:
    catalog = _sample_envior_catalog()
    tasks = [
        BenchmarkTask(
            task_id="envior-stripe-webhooks",
            query="Stripe payment intents and webhook API subsystem",
            symbols=("StripeWebhookHandler",),
            relevant_ids=("stripe-python-api-subsystem",),
            constraints=RetrievalConstraints(language="python", strict_filter=True),
        ),
        BenchmarkTask(
            task_id="envior-qdrant-vectors",
            query="vector search point payloads and Qdrant filter models",
            symbols=("PointStruct", "FilterModel"),
            relevant_ids=("qdrant-client-data-models",),
            constraints=RetrievalConstraints(
                language="python", max_staleness_days=180, strict_filter=True
            ),
        ),
        BenchmarkTask(
            task_id="envior-instructor-stack",
            query="structured Pydantic LLM output models",
            symbols=("InstructorResponseModel",),
            relevant_ids=("instructor-data-models", "instructor-api-subsystem"),
            constraints=RetrievalConstraints(language="python", strict_filter=True),
        ),
        BenchmarkTask(
            task_id="envior-email-container",
            query="transactional email delivery container blueprint",
            relevant_ids=("resend-python-container-blueprint",),
            constraints=RetrievalConstraints(language="python", strict_filter=True),
        ),
        BenchmarkTask(
            task_id="envior-feature-flags",
            query="feature flag evaluation container blueprint",
            relevant_ids=("unleash-client-python-container-blueprint",),
            constraints=RetrievalConstraints(language="python", strict_filter=True),
        ),
    ]

    report = compare_hybrid_vs_baseline(catalog, tasks, k=3)
    assert report["task_count"] == 5
    hybrid = report["hybrid"]
    baseline = report["baseline"]

    # Hybrid must have zero constraint violations and strong ranking quality
    assert hybrid["constraint_violation_rate"] == 0.0
    assert hybrid["constraint_violation_rate"] <= baseline["constraint_violation_rate"]
    assert hybrid["mrr"] >= baseline["mrr"]
    assert hybrid["ndcg_at_k"] >= baseline["ndcg_at_k"]
    assert hybrid["mrr"] == 1.0
