"""Unit tests for PR 11.1: Repository intelligence audit."""

from __future__ import annotations

from pathlib import Path

from workers.intelligence.intelligence_audit import (
    ANALYSIS_LIMITS,
    SUPPORTED_FRAMEWORKS,
    audit_repository_intelligence,
    get_supported_languages,
)


def test_supported_languages_are_explicit() -> None:
    specs = get_supported_languages()
    by_lang = {spec.language: spec for spec in specs}

    assert "Python" in by_lang
    assert by_lang["Python"].analysis_mode == "ast"
    assert by_lang["Python"].extracts_routes is True
    assert ".py" in by_lang["Python"].extensions

    for regex_lang in ("TypeScript/JavaScript", "SQL", "Go", "Rust"):
        assert regex_lang in by_lang
        assert by_lang[regex_lang].analysis_mode == "regex"


def test_supported_frameworks_and_limits_are_explicit() -> None:
    report = audit_repository_intelligence()
    assert report["analyzer_version"]
    assert len(report["supported_frameworks"]) == len(SUPPORTED_FRAMEWORKS)
    framework_names = {fw["name"] for fw in report["supported_frameworks"]}
    assert "FastAPI / Flask / HTTP Decorators" in framework_names
    assert "Express / Fastify / Router" in framework_names

    limits = report["analysis_limits"]
    assert limits == ANALYSIS_LIMITS
    assert limits["max_files"] == 2000
    assert limits["static_analysis_only"] is True
    assert ".git" in limits["skipped_directories"]
    assert ".env" in limits["excluded_secret_filenames"]


def test_audit_repository_intelligence_on_sample_repo(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text(
        "from fastapi import FastAPI\napp = FastAPI()\n"
        "@app.get('/health')\ndef health():\n    return {'ok': True}\n",
        encoding="utf-8",
    )
    (tmp_path / "server.ts").write_text(
        "export interface User { id: string; }\napp.get('/users', () => {});\n",
        encoding="utf-8",
    )
    (tmp_path / "schema.sql").write_text(
        "CREATE TABLE users (id INT PRIMARY KEY);\n",
        encoding="utf-8",
    )
    (tmp_path / "main.rs").write_text("fn main() {}\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("# Demo\n", encoding="utf-8")
    (tmp_path / "broken.py").write_text("def broken(:\n", encoding="utf-8")

    report = audit_repository_intelligence(tmp_path)
    repo_audit = report["repository_audit"]

    assert repo_audit["coverage_counts"]["full"] == 1
    assert repo_audit["coverage_counts"]["partial"] == 3
    assert repo_audit["coverage_counts"]["unsupported"] == 1
    assert repo_audit["coverage_counts"]["parse_error"] == 1
    assert "Python" in repo_audit["detected_languages"]
    assert "TypeScript" in repo_audit["detected_languages"]
    assert "Rust" in repo_audit["detected_languages"]
