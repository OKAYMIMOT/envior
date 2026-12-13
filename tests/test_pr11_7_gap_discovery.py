"""Unit tests for PR 11.7 — Gap-driven repository discovery."""

from workers.intelligence.gap_discovery import discover_for_gaps, evaluate_candidate_checks


def _compatible_stack() -> dict:
    return {
        "language": "python",
        "runtime": "3.12",
        "framework": "fastapi",
        "api": "rest",
        "data": "postgres",
    }


def _healthy_candidate() -> dict:
    return {
        "name": "instructor-api-subsystem",
        "capabilities": ["structured-llm-output"],
        "tags": ["llm", "pydantic"],
        "licence": "MIT",
        "last_commit_days": 14,
        "archived": False,
        "known_vulnerabilities": 0,
        "source_url": "https://github.com/jxnl/instructor",
        "commit_sha": "abc1234",
        "language": "python",
        "runtime": "3.12",
        "framework": "fastapi",
        "api": "rest",
        "data": "postgres",
    }


def test_evaluate_candidate_checks_all_pass():
    result = evaluate_candidate_checks(
        _healthy_candidate(),
        target_stack=_compatible_stack(),
    )
    assert result["all_checks_passed"] is True
    assert result["passed_count"] == 5
    for key in ("licence", "maintenance", "security", "compatibility", "provenance"):
        assert result["checks"][key]["passed"] is True


def test_evaluate_candidate_checks_failures():
    bad_cand = {
        "name": "risky-repo",
        "licence": "GPL-3.0",
        "archived": True,
        "known_vulnerabilities": 3,
        "language": "rust",
        "runtime": "1.75",
        "framework": "actix",
        "api": "grpc",
        "data": "redis",
    }
    result = evaluate_candidate_checks(bad_cand, target_stack=_compatible_stack())
    assert result["all_checks_passed"] is False
    assert result["checks"]["licence"]["passed"] is False
    assert result["checks"]["maintenance"]["passed"] is False
    assert result["checks"]["security"]["passed"] is False
    assert result["checks"]["provenance"]["passed"] is False


def test_discover_for_gaps_ranks_passing_first_and_tracks_unfilled():
    gaps = [
        {"id": "gap-1", "capability": "structured-llm-output"},
        {"id": "gap-2", "capability": "quantum-routing"},
    ]
    weak_candidate = {
        "name": "stale-llm-wrapper",
        "capabilities": ["structured-llm-output"],
        "licence": "MIT",
        "last_commit_days": 900,
        "known_vulnerabilities": 1,
    }
    report = discover_for_gaps(
        gaps=gaps,
        candidates=[weak_candidate, _healthy_candidate()],
        target_stack=_compatible_stack(),
    )
    assert report["gaps_evaluated"] == 2
    assert report["unfilled_gaps"] == ["gap-2"]
    gap1_recs = report["results"][0]["recommendations"]
    assert len(gap1_recs) == 2
    assert gap1_recs[0]["name"] == "instructor-api-subsystem"
    assert gap1_recs[0]["all_checks_passed"] is True
    assert gap1_recs[1]["name"] == "stale-llm-wrapper"
    assert gap1_recs[1]["all_checks_passed"] is False
