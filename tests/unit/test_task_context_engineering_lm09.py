"""Unit and API tests for LM-09 — Task-Specific Context Engineering."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from packages.common_models.task_context_engineering import (
    AuthorizedContextSource,
    CompressionStrategy,
    ContextOutcomeRequest,
    ContextSourceKind,
    ExclusionReason,
    TaskContextProfile,
    TaskContextRequest,
)
from workers.intelligence.task_context_engineering import (
    TaskContextEngineeringService,
    redact_secrets,
)


def _sample_sources() -> list[AuthorizedContextSource]:
    return [
        AuthorizedContextSource(
            source_id="src-obj",
            project_id="proj-alpha",
            kind=ContextSourceKind.USER_OBJECTIVE,
            title="Implement JWT refresh rotation",
            uri="envior://proj-alpha/objectives/obj-1",
            content="Implement secure JWT refresh token rotation in auth service.",
            authorized_scopes=["eng", "default"],
        ),
        AuthorizedContextSource(
            source_id="src-code",
            project_id="proj-alpha",
            kind=ContextSourceKind.CODE_SYMBOL,
            title="verify_refresh_token",
            uri="git://proj-alpha/auth/tokens.py#L10-L45",
            content="def verify_refresh_token(token: str):\n    # validates jwt refresh token\n    return True",
            authorized_scopes=["eng"],
        ),
        AuthorizedContextSource(
            source_id="src-test",
            project_id="proj-alpha",
            kind=ContextSourceKind.TEST_OUTPUT,
            title="pytest auth failures",
            uri="envior://proj-alpha/runs/run-99/pytest.log",
            content="FAILED test_refresh_token_rotation: AssertionError token expired",
            authorized_scopes=["eng"],
        ),
        AuthorizedContextSource(
            source_id="src-secret",
            project_id="proj-alpha",
            kind=ContextSourceKind.TOOL_OUTPUT,
            title="debug env dump",
            uri="envior://proj-alpha/tools/env-1",
            content=(
                "JWT refresh config:\n"
                "OPENAI_KEY=sk-1234567890abcdef1234567890\n"
                "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.secretpayload\n"
                "AWS_KEY=AKIAIOSFODNN7EXAMPLE\n"
                "password=supersecretpass123"
            ),
            authorized_scopes=["eng"],
        ),
        AuthorizedContextSource(
            source_id="src-restricted",
            project_id="proj-alpha",
            kind=ContextSourceKind.ENGINEERING_MEMORY,
            title="Restricted prod credentials",
            uri="envior://proj-alpha/vault/prod",
            content="Production master key for jwt signing.",
            authorized_scopes=["eng"],
            restricted=True,
        ),
        AuthorizedContextSource(
            source_id="src-other-proj",
            project_id="proj-beta",
            kind=ContextSourceKind.REPOSITORY_FILE,
            title="other project auth",
            uri="git://proj-beta/auth.py",
            content="JWT refresh token logic for beta.",
            authorized_scopes=["eng"],
        ),
    ]


def test_secret_redaction_preserves_authoritative_record() -> None:
    svc = TaskContextEngineeringService()
    svc.register_sources(_sample_sources())

    pkg = svc.assemble(
        TaskContextRequest(
            task_id="task-1",
            project_id="proj-alpha",
            query="jwt refresh token config",
            task_profile=TaskContextProfile.DEBUGGING,
            caller_scopes=["eng"],
            max_tokens=2048,
        )
    )

    secret_chunk = next(
        (c for c in pkg.included_sources if c.source_id == "src-secret"), None
    )
    assert secret_chunk is not None
    assert "sk-1234567890abcdef1234567890" not in secret_chunk.content
    assert "AKIAIOSFODNN7EXAMPLE" not in secret_chunk.content
    assert "supersecretpass123" not in secret_chunk.content
    assert "[REDACTED_SECRET]" in secret_chunk.content
    assert pkg.redacted_secret_count >= 4

    # Authoritative record must remain untouched
    original = svc.get_original_source("src-secret")
    assert original is not None
    assert "sk-1234567890abcdef1234567890" in original.content


def test_authorization_and_restricted_data_exclusion() -> None:
    svc = TaskContextEngineeringService()
    svc.register_sources(_sample_sources())

    pkg = svc.assemble(
        TaskContextRequest(
            task_id="task-2",
            project_id="proj-alpha",
            query="jwt refresh token",
            task_profile=TaskContextProfile.CODING,
            caller_scopes=["default"],  # lacks "eng" scope
            max_tokens=2048,
        )
    )

    included_ids = {c.source_id for c in pkg.included_sources}
    assert "src-obj" in included_ids
    assert "src-code" not in included_ids
    assert "src-restricted" not in included_ids
    assert "src-other-proj" not in included_ids

    reasons_by_id = {ex.source_id: ex.reason for ex in pkg.excluded_sections}
    assert reasons_by_id["src-restricted"] == ExclusionReason.RESTRICTED_DATA
    assert reasons_by_id["src-other-proj"] == ExclusionReason.UNAUTHORIZED_SCOPE
    assert reasons_by_id["src-code"] == ExclusionReason.UNAUTHORIZED_SCOPE


def test_repo_dump_guardrail_blocks_excess_repository_files() -> None:
    svc = TaskContextEngineeringService()
    for i in range(10):
        svc.register_source(
            AuthorizedContextSource(
                source_id=f"repo-file-{i}",
                project_id="proj-repo",
                kind=ContextSourceKind.REPOSITORY_FILE,
                title=f"module_{i}.py",
                uri=f"git://proj-repo/src/module_{i}.py",
                content=f"def handler_{i}():\n    return 'router auth token {i}'",
                authorized_scopes=["default"],
            )
        )

    pkg = svc.assemble(
        TaskContextRequest(
            task_id="task-repo",
            project_id="proj-repo",
            query="router auth token",
            task_profile=TaskContextProfile.CODING,
            caller_scopes=["default"],
            max_tokens=4096,
            max_repo_files=3,
        )
    )

    included_repo = [
        c for c in pkg.included_sources if c.kind == ContextSourceKind.REPOSITORY_FILE
    ]
    blocked_repo = [
        ex
        for ex in pkg.excluded_sections
        if ex.reason == ExclusionReason.REPO_DUMP_BLOCKED
    ]
    assert len(included_repo) == 3
    assert len(blocked_repo) == 7


def test_token_budget_compression_and_authoritative_links() -> None:
    svc = TaskContextEngineeringService()
    long_content = "\n".join(
        f"line {i}: jwt token validation detail and context padding" for i in range(120)
    )
    svc.register_source(
        AuthorizedContextSource(
            source_id="src-long",
            project_id="proj-budget",
            kind=ContextSourceKind.REPOSITORY_FILE,
            title="large_auth.py",
            uri="git://proj-budget/large_auth.py",
            content=long_content,
            authorized_scopes=["default"],
        )
    )

    pkg = svc.assemble(
        TaskContextRequest(
            task_id="task-budget",
            project_id="proj-budget",
            query="jwt token validation",
            task_profile=TaskContextProfile.CODING,
            max_tokens=128,
            compression_strategy=CompressionStrategy.HEAD_TAIL_V1,
        )
    )

    assert pkg.token_estimate <= 128
    assert pkg.authoritative_links_preserved is True
    assert len(pkg.included_sources) == 1
    assert pkg.included_sources[0].compressed is True
    assert pkg.included_sources[0].original_record_ref == "git://proj-budget/large_auth.py"
    assert any(ex.reason == ExclusionReason.TRUNCATED for ex in pkg.excluded_sections)
    # Original authoritative content is unchanged
    assert svc.get_original_source("src-long").content == long_content  # type: ignore[union-attr]


def test_evaluation_and_quality_metrics() -> None:
    svc = TaskContextEngineeringService()
    svc.register_sources(_sample_sources())

    pkg = svc.assemble(
        TaskContextRequest(
            task_id="task-eval",
            project_id="proj-alpha",
            query="jwt refresh token test failure",
            task_profile=TaskContextProfile.DEBUGGING,
            caller_scopes=["eng"],
            max_tokens=2048,
        )
    )

    eval_summary = svc.evaluate_package(
        pkg.package_id,
        ContextOutcomeRequest(
            expected_source_ids=["src-obj", "src-test", "src-missing"],
            context_induced_error=True,
            error_reason="Missing schema definition",
        ),
    )
    assert eval_summary.recall == pytest.approx(2 / 3, abs=1e-3)
    assert eval_summary.missing_expected_ids == ["src-missing"]
    assert eval_summary.context_induced_error is True

    metrics = svc.get_metrics()
    assert metrics.total_packages == 1
    assert metrics.total_evaluations == 1
    assert metrics.context_induced_error_rate == 1.0
    assert metrics.total_secrets_redacted >= 4


def test_redact_secrets_helper() -> None:
    text, count = redact_secrets("token=ghp_1234567890abcdefghij123456")
    assert count >= 1
    assert "ghp_1234567890abcdefghij123456" not in text


def test_live_control_plane_task_context_routes() -> None:
    cp_dir = Path(__file__).resolve().parents[2] / "apps" / "control-plane"
    if str(cp_dir) not in sys.path:
        sys.path.insert(0, str(cp_dir))

    # Verify live-wiring in apps/control-plane/app/main.py
    main_py = (cp_dir / "app" / "main.py").read_text(encoding="utf-8")
    assert "from app.task_context_engineering_routes import router as task_context_engineering_router" in main_py
    assert "app.include_router(task_context_engineering_router)" in main_py

    from app.task_context_engineering_routes import (
        router as task_context_engineering_router,
    )
    from app.task_context_engineering_routes import (
        set_task_context_service,
    )
    from fastapi import FastAPI

    test_app = FastAPI()
    test_app.include_router(task_context_engineering_router)
    set_task_context_service(TaskContextEngineeringService())
    client = TestClient(test_app)

    reg_resp = client.post(
        "/api/v1/task-context/sources",
        json=[s.model_dump(mode="json") for s in _sample_sources()],
    )
    assert reg_resp.status_code == 200
    assert len(reg_resp.json()) == 6

    asm_resp = client.post(
        "/api/v1/task-context/assemble",
        json={
            "task_id": "live-task-1",
            "project_id": "proj-alpha",
            "query": "jwt refresh token",
            "task_profile": "coding",
            "caller_scopes": ["eng"],
            "max_tokens": 1024,
        },
    )
    assert asm_resp.status_code == 200
    pkg_data = asm_resp.json()
    assert pkg_data["task_id"] == "live-task-1"
    assert pkg_data["authoritative_links_preserved"] is True

    pkg_id = pkg_data["package_id"]
    get_resp = client.get(f"/api/v1/task-context/packages/{pkg_id}")
    assert get_resp.status_code == 200

    eval_resp = client.post(
        f"/api/v1/task-context/packages/{pkg_id}/evaluate",
        json={"expected_source_ids": ["src-obj", "src-code"], "context_induced_error": False},
    )
    assert eval_resp.status_code == 200
    assert eval_resp.json()["recall"] == 1.0

    metrics_resp = client.get("/api/v1/task-context/metrics")
    assert metrics_resp.status_code == 200
    assert metrics_resp.json()["total_packages"] == 1
