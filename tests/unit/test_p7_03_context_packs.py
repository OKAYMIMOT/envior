"""Unit and Control Plane API tests for P7-03 — Context engineering and retrieval packs."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.common_models.context_pack import (
    L3_VERIFIED_CAPABILITIES,
    CandidateEvidenceInput,
    ContextBenchmarkRequest,
    ContextPackRequest,
    ContextPriority,
    ContextSectionType,
    PriorAttemptInput,
    TaskContractSpec,
)
from workers.intelligence.context_pack_builder import (
    ContextPackBuilder,
    evaluate_context_pack_vs_baseline,
    extract_python_symbols,
    retrieve_exact_symbols,
    summarize_prior_attempts,
)
from workers.intelligence.durable_memory import DurableEngineeringMemory

_CONTROL_PLANE_DIR = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
if _CONTROL_PLANE_DIR not in sys.path:
    sys.path.insert(0, _CONTROL_PLANE_DIR)

from app.context_pack_routes import (  # noqa: E402
    reset_context_pack_registry,
)
from app.context_pack_routes import (  # noqa: E402
    router as context_pack_router,
)

SAMPLE_AUTH_PY = '''"""Authentication utilities."""

def verify_jwt_token(token: str, secret: str) -> dict:
    """Validate a JWT bearer token and return claims."""
    if not token.startswith("Bearer "):
        raise ValueError("Invalid token header")
    return {"sub": "user-1", "secret_len": len(secret)}


class PermissionGuard:
    """Role-based access guard."""

    def check_permission(self, role: str, action: str) -> bool:
        return role == "admin" or action == "read"
'''

SAMPLE_IRRELEVANT_PY = '''"""Unrelated weather formatting helper."""

def format_celsius(temp: float) -> str:
    return f"{temp:.1f} C"


def convert_wind_knots(speed_kph: float) -> float:
    return speed_kph * 0.539957
'''


def _sample_contract() -> TaskContractSpec:
    return TaskContractSpec(
        objective="Fix JWT bearer token validation and RBAC permission checks",
        definition_of_done=[
            "verify_jwt_token rejects missing Bearer prefix",
            "PermissionGuard enforces admin or read access",
            "Unit tests pass with 100% pass rate",
        ],
        requirements=["Validate JWT token format", "Preserve RBAC role checks"],
        acceptance_criteria=["No regression in existing auth tests"],
        output_schema={
            "type": "object",
            "required": ["patched_files", "test_results"],
        },
        constraints=["Do not expose raw secrets in logs"],
        permissions=["repo:read", "repo:write"],
        budget_usd=0.25,
        deadline_iso="2026-12-31T23:59:59Z",
    )


def test_l3_verified_capabilities_reused() -> None:
    expected = {
        "instructor-container-blueprint",
        "instructor-data-models",
        "instructor-api-subsystem",
        "resend-python-container-blueprint",
        "openai-swarm-data-models",
        "qdrant-client-data-models",
        "unleash-client-python-container-blueprint",
        "stripe-python-api-subsystem",
    }
    assert expected.issubset(set(L3_VERIFIED_CAPABILITIES.keys()))
    for cap in expected:
        assert L3_VERIFIED_CAPABILITIES[cap]["maturity"] == "L3"


def test_extract_python_symbols_ast_exact_lines_and_fallback() -> None:
    symbols = extract_python_symbols("src/auth.py", SAMPLE_AUTH_PY, commit_sha="abc1234")
    by_name = {s.symbol_name: s for s in symbols}

    assert "verify_jwt_token" in by_name
    assert "PermissionGuard" in by_name
    assert "PermissionGuard.check_permission" in by_name

    fn = by_name["verify_jwt_token"]
    assert fn.symbol_kind == "function"
    assert fn.line_start == 3
    assert fn.line_end >= 7
    assert "def verify_jwt_token(token, secret) -> dict" in fn.signature
    assert fn.provenance.commit_sha == "abc1234"
    assert fn.provenance.location == f"src/auth.py:{fn.line_start}-{fn.line_end}"

    # Syntax error gracefully falls back to file excerpt
    broken = extract_python_symbols("src/broken.py", "def bad(:\n    pass\n")
    assert len(broken) == 1
    assert broken[0].symbol_kind == "file_excerpt"


def test_retrieve_exact_symbols_prioritizes_targets_and_filters_irrelevant() -> None:
    matches = retrieve_exact_symbols(
        query="verify jwt token bearer header",
        workspace_files={
            "src/auth.py": SAMPLE_AUTH_PY,
            "src/weather.py": SAMPLE_IRRELEVANT_PY,
        },
        target_symbols=["verify_jwt_token"],
        max_symbols=10,
    )
    assert matches[0].symbol_name == "verify_jwt_token"
    assert matches[0].relevance_score == 1.0
    # Weather helpers score lower than auth symbols
    weather_scores = [m.relevance_score for m in matches if m.file_path == "src/weather.py"]
    assert all(score < matches[0].relevance_score for score in weather_scores)


def test_summarize_prior_attempts_compresses_raw_logs_and_saves_tokens() -> None:
    noisy_log = "\n".join(
        [f"INFO step {i}: scanning directory /workspace/module_{i}" for i in range(60)]
        + [
            "Traceback (most recent call last):",
            '  File "src/auth.py", line 6, in verify_jwt_token',
            "ValueError: Invalid token header",
            "FAILED tests/test_auth.py::test_verify_jwt_token",
        ]
    )
    summaries = summarize_prior_attempts(
        [
            PriorAttemptInput(
                attempt_number=1,
                status="failed",
                approach="Stripped prefix unconditionally without checking Bearer header",
                raw_log=noisy_log,
                fixes_attempted=["Removed Bearer check"],
            )
        ]
    )
    assert len(summaries) == 1
    summary = summaries[0]
    assert summary.tokens_saved > 100
    assert summary.summary_tokens < summary.raw_tokens
    assert any("ValueError" in line or "FAILED" in line for line in summary.failure_evidence)
    assert "Removed Bearer check" in summary.avoid_repeating


def test_context_pack_builder_preserves_contracts_enforces_budget_and_is_inspectable() -> None:
    request = ContextPackRequest(
        task_id="task-auth-01",
        task_type="debugging",
        query="verify_jwt_token Bearer token RBAC PermissionGuard",
        contract=_sample_contract(),
        max_tokens=900,
        reserved_tokens=100,
        min_relevance=0.35,
        workspace_files={
            "src/auth.py": SAMPLE_AUTH_PY,
            "src/weather.py": SAMPLE_IRRELEVANT_PY,
        },
        target_symbols=["verify_jwt_token"],
        catalog_candidates=[
            CandidateEvidenceInput(
                item_id="cap-instructor-data-models",
                title="instructor-data-models (L3)",
                content="Reuse instructor-data-models for typed JWT claim validation.",
                source_type="capability_catalog",
                location="catalog/instructor-data-models",
                verified=True,
                confidence=0.95,
                priority=ContextPriority.HIGH,
                tags=["jwt", "validation", "pydantic"],
            ),
            CandidateEvidenceInput(
                item_id="cap-weather-widget",
                title="weather-widget",
                content="Displays sunny or rainy icons for outdoor forecasts.",
                source_type="capability_catalog",
                location="catalog/weather-widget",
                verified=False,
                confidence=0.3,
                priority=ContextPriority.LOW,
                tags=["weather"],
            ),
        ],
        architecture_decisions=[
            CandidateEvidenceInput(
                item_id="adr-004",
                title="ADR-004: Fail-closed JWT verification",
                content="All Control Plane routes must enforce fail-closed JWT Bearer validation.",
                location="docs/adr/004-jwt.md",
                verified=True,
                confidence=0.9,
                priority=ContextPriority.HIGH,
            )
        ],
        prior_attempts=[
            PriorAttemptInput(
                attempt_number=1,
                status="failed",
                approach="Accepted raw token without Bearer prefix",
                raw_log="INFO init\n" * 40 + "AssertionError: missing Bearer prefix",
                fixes_attempted=["Skipped Bearer validation"],
            )
        ],
    )

    builder = ContextPackBuilder()
    pack = builder.build(request)

    assert pack.total_tokens <= pack.budget_tokens
    assert pack.inspection.required_contracts_preserved is True
    assert pack.inspection.included_count == len(pack.items)
    assert pack.inspection.excluded_count == len(pack.excluded_items)

    # All required contract sections are present
    sections_included = {item.section for item in pack.items}
    assert ContextSectionType.OBJECTIVE_DOD in sections_included
    assert ContextSectionType.REQUIREMENTS in sections_included
    assert ContextSectionType.OUTPUT_SCHEMA in sections_included
    assert ContextSectionType.CONSTRAINTS_BUDGET in sections_included
    assert ContextSectionType.SOURCE_SYMBOL in sections_included
    assert ContextSectionType.PRIOR_ATTEMPT in sections_included

    # Irrelevant weather candidate is excluded with an explicit reason
    excluded_ids = {item.item_id: item.exclusion_reason for item in pack.excluded_items}
    assert "cap-weather-widget" in excluded_ids
    assert "below_min_relevance" in excluded_ids["cap-weather-widget"]

    # Provenance and rendered prompt are inspectable
    assert len(pack.inspection.provenance_entries) == len(pack.items)
    rendered = ContextPackBuilder.render_for_agent(pack)
    assert "verify_jwt_token" in rendered
    assert "Required Output Schema" in rendered
    assert "weather-widget" not in rendered


def test_context_pack_builder_integrates_durable_engineering_memory(tmp_path: Path) -> None:
    db_path = tmp_path / "memory.db"
    memory = DurableEngineeringMemory(db_path=db_path)
    memory.record_lesson(
        project_name="auth-service",
        requirement="JWT Bearer token validation with RBAC",
        architecture="FastAPI Control Plane",
        selected_capabilities=["instructor-data-models"],
        successful_fixes=["Require Bearer prefix before decoding JWT"],
        known_failure_conditions=["Accepting empty Authorization headers"],
        evidence_refs=["pytest:tests/test_auth.py#pass"],
        verified=True,
        confidence=0.92,
    )

    request = ContextPackRequest(
        task_id="task-mem-01",
        query="JWT Bearer token validation",
        contract=_sample_contract(),
        max_tokens=1200,
        reserved_tokens=100,
        min_relevance=0.25,
    )
    pack = ContextPackBuilder(memory=memory).build(request)

    mem_items = [i for i in pack.items if i.section == ContextSectionType.ENGINEERING_MEMORY]
    assert len(mem_items) == 1
    assert mem_items[0].provenance.verified is True
    assert mem_items[0].provenance.confidence == 0.92
    assert mem_items[0].provenance.timestamp != ""
    assert "Require Bearer prefix" in mem_items[0].content


def test_benchmark_compares_quality_and_token_use_against_baseline() -> None:
    large_irrelevant_file = "\n".join(
        [
            f"def unrelated_helper_{i}(x: int) -> int:\n    '''Noise helper {i}.'''\n    return x + {i}\n"
            for i in range(40)
        ]
    )
    noisy_log = "\n".join(
        [f"DEBUG trace line {i}: unrelated telemetry payload xyz_{i}" for i in range(80)]
        + ["ValueError: Invalid token header"]
    )
    pack_request = ContextPackRequest(
        task_id="bench-p7-03",
        task_type="debugging",
        query="verify_jwt_token Bearer token header",
        contract=_sample_contract(),
        max_tokens=900,
        reserved_tokens=100,
        min_relevance=0.35,
        workspace_files={
            "src/auth.py": SAMPLE_AUTH_PY,
            "src/unrelated_noise.py": large_irrelevant_file,
        },
        target_symbols=["verify_jwt_token"],
        prior_attempts=[
            PriorAttemptInput(
                attempt_number=1,
                status="failed",
                approach="Ignored Bearer header",
                raw_log=noisy_log,
            )
        ],
    )
    bench_req = ContextBenchmarkRequest(
        pack_request=pack_request,
        expected_signals=[
            "verify_jwt_token",
            "Bearer ",
            "Required Output Schema",
            "ValueError: Invalid token header",
        ],
        distractor_signals=[
            "unrelated_helper_0",
            "unrelated_helper_15",
            "unrelated telemetry payload",
        ],
    )

    pack, comparison = evaluate_context_pack_vs_baseline(bench_req)

    assert comparison.pack_id == pack.pack_id
    assert comparison.baseline_tokens > comparison.pack_tokens
    assert comparison.tokens_saved > 0
    assert comparison.token_reduction_pct >= 50.0
    assert comparison.pack_metrics.recall == 1.0
    assert comparison.pack_metrics.precision > comparison.baseline_metrics.precision
    assert comparison.pack_metrics.required_contract_coverage == 1.0
    assert comparison.quality_retained is True
    assert comparison.verdict == "improved"


def test_control_plane_context_pack_api_routes() -> None:
    reset_context_pack_registry()
    api = FastAPI()
    api.include_router(context_pack_router)
    client = TestClient(api)

    # 1. List L3 capabilities
    caps_resp = client.get("/api/v1/context-packs/capabilities/l3")
    assert caps_resp.status_code == 200
    assert "qdrant-client-data-models" in caps_resp.json()

    # 2. Build a context pack
    payload = ContextPackRequest(
        task_id="api-task-01",
        task_type="implementation",
        query="verify_jwt_token Bearer",
        contract=_sample_contract(),
        workspace_files={"src/auth.py": SAMPLE_AUTH_PY},
        target_symbols=["verify_jwt_token"],
    ).model_dump(mode="json")
    build_resp = client.post("/api/v1/context-packs/build", json=payload)
    assert build_resp.status_code == 201
    pack_data = build_resp.json()
    pack_id = pack_data["pack_id"]
    assert pack_data["inspection"]["required_contracts_preserved"] is True

    # 3. List & fetch pack
    list_resp = client.get("/api/v1/context-packs")
    assert list_resp.status_code == 200
    assert any(p["pack_id"] == pack_id for p in list_resp.json())

    get_resp = client.get(f"/api/v1/context-packs/{pack_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["task_id"] == "api-task-01"

    # 4. Inspect pack
    inspect_resp = client.get(f"/api/v1/context-packs/{pack_id}/inspect")
    assert inspect_resp.status_code == 200
    inspect_body = inspect_resp.json()
    assert inspect_body["inspection"]["pack_id"] == pack_id
    assert "verify_jwt_token" in inspect_body["rendered_prompt"]

    # 5. Benchmark endpoint
    bench_payload = {
        "pack_request": payload,
        "expected_signals": ["verify_jwt_token", "Required Output Schema"],
        "distractor_signals": ["format_celsius"],
    }
    bench_resp = client.post("/api/v1/context-packs/benchmark", json=bench_payload)
    assert bench_resp.status_code == 201
    bench_body = bench_resp.json()
    assert bench_body["quality_retained"] is True
    assert bench_body["pack_metrics"]["recall"] == 1.0

    # 6. Unknown pack returns 404
    missing = client.get("/api/v1/context-packs/cpack-does-not-exist")
    assert missing.status_code == 404
