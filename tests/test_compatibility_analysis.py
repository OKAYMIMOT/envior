"""Unit tests for PR 11.5: Compatibility analysis."""

from __future__ import annotations

from workers.intelligence.compatibility_analysis import analyze_compatibility


def test_analyze_compatibility_strong_fit() -> None:
    target = {
        "language": "python",
        "runtime": "python3.11",
        "framework": "fastapi",
        "api_style": "rest",
        "database": "postgres",
        "dependencies": {"pydantic": "2.6"},
    }
    cap = {
        "languages": ["python"],
        "runtime": "python3.11",
        "framework": "fastapi",
        "api_style": "rest",
        "database": "postgres",
        "dependencies": {"pydantic": "2.6"},
        "license": "MIT",
        "maturity": "L3",
    }
    result = analyze_compatibility(target_stack=target, capability=cap)
    assert result["outcome"] == "compatible"
    assert result["integration_fit"] == "strong"
    assert result["evidence"]["framework"]["status"] == "compatible"
    assert result["evidence"]["language"]["status"] == "compatible"
    assert result["adaptations_required"] == []
    assert result["unresolved_risks"] == []


def test_analyze_compatibility_adaptation_required() -> None:
    target = {
        "language": "python",
        "runtime": "python3.11",
        "framework": "fastapi",
        "api_style": "rest",
        "database": "postgres",
    }
    cap = {
        "languages": ["python"],
        "runtime": "python3.11",
        "framework": "flask",
        "api_style": "graphql",
        "database": "sqlite",
        "license": "MIT",
    }
    result = analyze_compatibility(target_stack=target, capability=cap)
    assert result["outcome"] == "compatible_with_adaptation"
    assert result["integration_fit"] == "moderate"
    assert "framework-adapter:flask-to-fastapi" in result["adaptations_required"]
    assert "api-adapter:graphql-to-rest" in result["adaptations_required"]
    assert "db-adapter:sqlite-to-postgres" in result["adaptations_required"]
    assert any(r["category"] == "adaptation_required" for r in result["unresolved_risks"])


def test_analyze_compatibility_incompatible_and_risks() -> None:
    target = {
        "language": "python",
        "runtime": "python3.11",
        "framework": "fastapi",
        "dependencies": {"pydantic": "2.6"},
    }
    cap = {
        "languages": ["go"],
        "runtime": "go1.22",
        "framework": "gin",
        "dependencies": {"pydantic": "1.10"},
        "license": "MIT",
    }
    result = analyze_compatibility(target_stack=target, capability=cap)
    assert result["outcome"] == "incompatible"
    assert result["integration_fit"] == "poor"
    assert any(
        r["severity"] == "high" and r["category"] == "incompatibility"
        for r in result["unresolved_risks"]
    )


def test_analyze_compatibility_missing_metadata_unknown() -> None:
    result = analyze_compatibility(target_stack={}, capability={})
    assert result["outcome"] == "unknown"
    assert result["integration_fit"] == "unknown"
    assert any(r["category"] == "missing_evidence" for r in result["unresolved_risks"])
