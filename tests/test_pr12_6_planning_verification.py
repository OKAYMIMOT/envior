"""Unit tests for PR 12.6: Planning verification."""

from __future__ import annotations

from workers.foundry.planning_verification import verify_plan


def _valid_plan() -> dict:
    return {
        "title": "Build API & Vector Search Service",
        "goal": "Deliver a verified API service backed by Qdrant and Instructor.",
        "scope": "Backend API, data models, and vector search integration.",
        "out_of_scope": ["mobile app"],
        "steps": [
            {
                "id": "step-1",
                "title": "Define data models",
                "capabilities": ["instructor-data-models", "qdrant-client-data-models"],
                "acceptance_criteria": "Models validate payloads.",
                "estimated_hours": 2,
            },
            {
                "id": "step-2",
                "title": "Implement API subsystem",
                "depends_on": ["step-1"],
                "capabilities": ["instructor-api-subsystem"],
                "tests": ["tests/test_api.py"],
                "estimated_hours": 4,
            },
        ],
    }


def test_valid_plan_is_approved():
    report = verify_plan(_valid_plan())
    assert report["approved"] is True
    assert report["status"] == "approved"
    assert all(report["checks"].values())
    assert report["issues"] == []
    assert report["execution_order"] == ["step-1", "step-2"]


def test_circular_plan_is_rejected():
    plan = _valid_plan()
    plan["steps"][0]["depends_on"] = ["step-2"]
    report = verify_plan(plan)
    assert report["approved"] is False
    assert report["status"] == "rejected"
    assert report["checks"]["sequencing"] is False
    assert report["execution_order"] == []
    assert any("Circular dependency" in i["message"] for i in report["issues"])


def test_infeasible_unknown_capability_is_rejected():
    plan = _valid_plan()
    plan["steps"][0]["capabilities"] = ["nonexistent-capability"]
    report = verify_plan(plan)
    assert report["approved"] is False
    assert report["checks"]["feasibility"] is False
    assert any("nonexistent-capability" in i["message"] for i in report["issues"])


def test_incomplete_and_untestable_plan_is_rejected():
    plan = {
        "steps": [
            {"id": "s1", "title": "Do something"},
        ]
    }
    report = verify_plan(plan)
    assert report["approved"] is False
    assert report["checks"]["completeness"] is False
    assert report["checks"]["scope"] is False
    assert report["checks"]["testability"] is False


def test_out_of_scope_step_is_rejected():
    plan = _valid_plan()
    plan["steps"].append(
        {
            "id": "step-3",
            "title": "Build mobile app client",
            "acceptance_criteria": "App runs.",
        }
    )
    report = verify_plan(plan)
    assert report["approved"] is False
    assert report["checks"]["scope"] is False
