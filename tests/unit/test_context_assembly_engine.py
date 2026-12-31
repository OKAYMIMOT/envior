"""Unit and API tests for PR IA-11 — Context Retrieval and Assembly Engine."""

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.common_models.context_assembly_engine import (
    ContextAssemblyRequest,
    ContextDomain,
    ContextSourceRecord,
    FreshnessStatus,
)
from packages.common_models.context_pack import ContextPriority
from workers.intelligence.context_assembly_engine import (
    ContextAssemblyEngine,
    check_freshness,
)


def _load_routes_module():
    route_path = (
        Path(__file__).resolve().parents[2]
        / "apps"
        / "control-plane"
        / "app"
        / "context_assembly_engine_routes.py"
    )
    spec = importlib.util.spec_from_file_location("context_assembly_engine_routes", route_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _make_record(
    record_id: str,
    domain: ContextDomain,
    title: str,
    content: str,
    *,
    project_id: str = "proj-alpha",
    task_id: str | None = None,
    source_ref: str | None = None,
    tags: list[str] | None = None,
    requirements: list[str] | None = None,
    constraints: list[str] | None = None,
    decisions: list[str] | None = None,
    unresolved_issues: list[str] | None = None,
    priority: ContextPriority = ContextPriority.NORMAL,
    verified: bool = True,
    updated_at: str | None = None,
    ttl_seconds: int | None = None,
) -> ContextSourceRecord:
    return ContextSourceRecord(
        record_id=record_id,
        domain=domain,
        title=title,
        content=content,
        project_id=project_id,
        task_id=task_id,
        source_ref=source_ref or f"docs/{record_id}.md",
        tags=tags or [],
        requirements=requirements or [],
        constraints=constraints or [],
        decisions=decisions or [],
        unresolved_issues=unresolved_issues or [],
        priority=priority,
        verified=verified,
        updated_at=updated_at or datetime.now(UTC).isoformat(),
        ttl_seconds=ttl_seconds,
    )


def test_multi_domain_retrieval_ranking_and_irrelevant_exclusion(tmp_path: Path) -> None:
    engine = ContextAssemblyEngine(storage_dir=tmp_path)
    sample_py = tmp_path / "billing_service.py"
    sample_py.write_text(
        "def compute_invoice_total(amount: float, tax_rate: float) -> float:\n"
        "    '''Compute invoice total with tax.'''\n"
        "    return amount * (1.0 + tax_rate)\n",
        encoding="utf-8",
    )

    engine.register_records(
        [
            _make_record(
                "task-1",
                ContextDomain.TASK,
                "Invoice tax calculation task",
                "Implement deterministic invoice tax calculation with rounding.",
                task_id="t-100",
                tags=["invoice", "tax"],
                priority=ContextPriority.CRITICAL,
            ),
            _make_record(
                "proj-1",
                ContextDomain.PROJECT,
                "Billing project constraints",
                "All invoice calculations must be deterministic and auditable.",
                tags=["invoice", "billing"],
            ),
            _make_record(
                "res-1",
                ContextDomain.RESEARCH_EVIDENCE,
                "Tax rounding standards",
                "Use banker's rounding for invoice tax line items.",
                tags=["tax", "invoice"],
            ),
            _make_record(
                "mem-1",
                ContextDomain.ENGINEERING_MEMORY,
                "Prior invoice bug fix",
                "Fixed float drift in invoice tax calculation by rounding to 2 decimals.",
                tags=["invoice", "tax"],
            ),
            _make_record(
                "irrelevant-1",
                ContextDomain.PROJECT,
                "Office cafeteria menu",
                "Tuesday lunch includes pasta, salad, and soup.",
                tags=["food", "lunch"],
            ),
        ]
    )

    pkg = engine.assemble(
        ContextAssemblyRequest(
            task_id="t-100",
            project_id="proj-alpha",
            query="invoice tax calculation rounding",
            repo_files=[str(sample_py)],
            max_tokens=2000,
            reserved_tokens=200,
            min_relevance=0.2,
        )
    )

    retrieved_ids = [r.record_id for r in pkg.retrieved_records]
    assert "task-1" in retrieved_ids
    assert "proj-1" in retrieved_ids
    assert "res-1" in retrieved_ids
    assert "mem-1" in retrieved_ids
    assert any(
        rid.startswith("repo:billing_service.py:compute_invoice_total") for rid in retrieved_ids
    )
    assert "irrelevant-1" not in retrieved_ids
    assert any(
        e.record_id == "irrelevant-1" and e.reason == "irrelevant" for e in pkg.excluded_records
    )
    assert len(pkg.source_references) == len(pkg.retrieved_records)
    assert pkg.persisted_path is not None and Path(pkg.persisted_path).exists()
    assert "instructor-data-models" in pkg.capabilities_reused
    assert "qdrant-client-data-models" in pkg.capabilities_reused


def test_duplicate_removal_exact_and_near_duplicate() -> None:
    engine = ContextAssemblyEngine()
    engine.register_records(
        [
            _make_record(
                "r-orig",
                ContextDomain.RESEARCH_EVIDENCE,
                "Rate limit spec",
                "API gateway enforces 100 requests per minute per tenant token.",
                tags=["rate", "limit"],
                priority=ContextPriority.HIGH,
            ),
            _make_record(
                "r-exact",
                ContextDomain.RESEARCH_EVIDENCE,
                "Rate limit spec copy",
                "API gateway enforces 100 requests per minute per tenant token.",
                tags=["rate", "limit"],
            ),
            _make_record(
                "r-near",
                ContextDomain.RESEARCH_EVIDENCE,
                "Rate limit spec minor edit",
                "API gateway enforces 100 requests per minute per tenant token!",
                tags=["rate", "limit"],
            ),
        ]
    )

    pkg = engine.assemble(
        ContextAssemblyRequest(
            task_id="t-dup",
            project_id="proj-alpha",
            query="API gateway rate limit requests per minute",
            deduplicate=True,
            persist=False,
        )
    )

    assert len(pkg.retrieved_records) == 1
    assert pkg.retrieved_records[0].record_id == "r-orig"
    assert pkg.duplicates_removed == 2


def test_freshness_check_and_stale_exclusion() -> None:
    now = datetime(2026, 12, 15, 12, 0, 0, tzinfo=UTC)
    fresh_rec = _make_record(
        "fresh-1",
        ContextDomain.PROJECT,
        "Current architecture",
        "Use Qwen local inference adapter for routing.",
        updated_at=(now - timedelta(minutes=10)).isoformat(),
        ttl_seconds=3600,
    )
    stale_rec = _make_record(
        "stale-1",
        ContextDomain.PROJECT,
        "Old architecture",
        "Legacy Qwen local inference adapter routing notes.",
        updated_at=(now - timedelta(hours=5)).isoformat(),
        ttl_seconds=3600,
    )

    status_fresh, _ = check_freshness(fresh_rec, now=now)
    status_stale, _ = check_freshness(stale_rec, now=now)
    assert status_fresh == FreshnessStatus.FRESH
    assert status_stale == FreshnessStatus.STALE

    engine = ContextAssemblyEngine()
    engine.register_records([fresh_rec, stale_rec])

    pkg = engine.assemble(
        ContextAssemblyRequest(
            task_id="t-fresh",
            project_id="proj-alpha",
            query="Qwen local inference adapter routing",
            exclude_stale=True,
            persist=False,
        ),
        now=now,
    )

    assert [r.record_id for r in pkg.retrieved_records] == ["fresh-1"]
    assert pkg.stale_excluded == 1
    assert any(e.record_id == "stale-1" and e.reason == "stale" for e in pkg.excluded_records)


def test_compression_preserves_key_facts_and_original_remains_accessible() -> None:
    engine = ContextAssemblyEngine()
    long_body = "\n".join(
        [
            f"Background context paragraph {i} about Qwen inference latency and caching."
            for i in range(40)
        ]
        + ["MUST keep p99 latency under 250ms for local Qwen routing."]
    )
    rec = _make_record(
        "long-1",
        ContextDomain.PROJECT,
        "Latency and caching design",
        long_body,
        source_ref="docs/architecture/latency.md#L10-L90",
        requirements=["p99 latency < 250ms"],
        constraints=["Single loaded Qwen model by default"],
        decisions=["Use deterministic token budgeting"],
        unresolved_issues=["Benchmark 14B quantization on 16GB RAM"],
        tags=["qwen", "latency", "caching"],
    )
    engine.register_record(rec)

    pkg = engine.assemble(
        ContextAssemblyRequest(
            task_id="t-comp",
            project_id="proj-alpha",
            query="Qwen inference latency caching",
            max_tokens=300,
            reserved_tokens=50,
            enable_compression=True,
            compression_threshold_tokens=90,
            persist=False,
        )
    )

    assert len(pkg.retrieved_records) == 1
    item = pkg.retrieved_records[0]
    assert item.is_compressed is True
    assert item.assembled_tokens < item.original_tokens
    assert pkg.tokens_saved_by_compression > 0
    assert pkg.total_tokens <= pkg.budget_tokens
    assert "docs/architecture/latency.md#L10-L90" in item.content
    assert item.preserved_requirements == ["p99 latency < 250ms"]
    assert item.preserved_constraints == ["Single loaded Qwen model by default"]
    assert item.preserved_decisions == ["Use deterministic token budgeting"]
    assert item.preserved_unresolved_issues == ["Benchmark 14B quantization on 16GB RAM"]

    # Original record remains accessible and unmutated
    original = engine.get_original_record(item.original_record_id)
    assert original is not None
    assert original.content == long_body


def test_token_budget_enforcement_and_independent_evaluation(tmp_path: Path) -> None:
    engine = ContextAssemblyEngine(storage_dir=tmp_path)
    engine.register_records(
        [
            _make_record(
                "r-1",
                ContextDomain.TASK,
                "Primary auth spec",
                "OAuth2 token verification must validate issuer, audience, and expiry.",
                tags=["oauth2", "token"],
                priority=ContextPriority.CRITICAL,
            ),
            _make_record(
                "r-2",
                ContextDomain.PROJECT,
                "Secondary auth notes",
                "Additional OAuth2 token rotation notes " + ("detail " * 80),
                tags=["oauth2", "token"],
                priority=ContextPriority.LOW,
            ),
            _make_record(
                "r-forbidden",
                ContextDomain.PROJECT,
                "Unrelated marketing copy",
                "Spring campaign newsletter banner colors.",
                tags=["marketing"],
            ),
        ]
    )

    pkg = engine.assemble(
        ContextAssemblyRequest(
            task_id="t-eval",
            project_id="proj-alpha",
            query="OAuth2 token verification issuer audience",
            max_tokens=60,
            reserved_tokens=10,
            enable_compression=False,
            persist=True,
        )
    )

    assert pkg.total_tokens <= 50
    assert [r.record_id for r in pkg.retrieved_records] == ["r-1"]
    assert any(e.record_id == "r-2" and e.reason == "budget_exceeded" for e in pkg.excluded_records)

    # Reload persisted package from a fresh engine instance
    reloaded = ContextAssemblyEngine(storage_dir=tmp_path).get_package(pkg.package_id)
    assert reloaded is not None
    assert reloaded.package_id == pkg.package_id

    # Independent evaluation
    report = engine.evaluate_package(
        pkg,
        expected_record_ids=["r-1"],
        forbidden_record_ids=["r-forbidden"],
    )
    assert report.passed is True
    assert report.budget_respected is True
    assert report.all_sources_attributed is True
    assert report.original_records_accessible is True
    assert report.forbidden_leak_count == 0
    assert report.precision == 1.0
    assert report.recall == 1.0


def test_context_engine_api_routes(tmp_path: Path) -> None:
    routes = _load_routes_module()
    engine = ContextAssemblyEngine(storage_dir=tmp_path)
    routes.set_context_assembly_engine(engine)

    app = FastAPI()
    app.include_router(routes.router)
    client = TestClient(app)

    rec = _make_record(
        "api-1",
        ContextDomain.TASK,
        "API route test record",
        "Verify FastAPI context assembly endpoint returns attributed records.",
        tags=["fastapi", "context"],
    )
    resp = client.post("/api/v1/context-engine/records", json=[rec.model_dump(mode="json")])
    assert resp.status_code == 200

    orig_resp = client.get("/api/v1/context-engine/records/api-1")
    assert orig_resp.status_code == 200
    assert orig_resp.json()["record_id"] == "api-1"

    asm_resp = client.post(
        "/api/v1/context-engine/assemble",
        json={
            "task_id": "t-api",
            "project_id": "proj-alpha",
            "query": "FastAPI context assembly endpoint",
        },
    )
    assert asm_resp.status_code == 200
    pkg_data = asm_resp.json()
    pkg_id = pkg_data["package_id"]
    assert len(pkg_data["retrieved_records"]) == 1

    get_resp = client.get(f"/api/v1/context-engine/packages/{pkg_id}")
    assert get_resp.status_code == 200

    eval_resp = client.post(
        f"/api/v1/context-engine/packages/{pkg_id}/evaluate",
        json={"expected_record_ids": ["api-1"], "forbidden_record_ids": ["nonexistent"]},
    )
    assert eval_resp.status_code == 200
    assert eval_resp.json()["passed"] is True
