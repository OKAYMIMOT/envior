"""PR-B1 Verification: ProjectAwareEnviorBuilder generates distinct domain apps & runs real pytest."""

from __future__ import annotations

import json
from pathlib import Path

from packages.envior_integration.handoff_contract import DiscoveryHandoffContract
from workers.foundry.project_aware_builder import ProjectAwareEnviorBuilder


def _make_handoff(inv_id: str, opp_id: str, reqs: list[str]) -> DiscoveryHandoffContract:
    return DiscoveryHandoffContract(
        investigation_id=inv_id,
        opportunity_id=opp_id,
        problem_statement=f"Solve {opp_id}",
        research_questions=[f"How to solve {opp_id}?"],
        evidence_refs=[
            {
                "evidence_id": "ev-1",
                "source_id": "src-1",
                "uri": "https://github.com/temporalio/temporal",
                "reliability_score": 0.92,
            }
        ],
        validation={
            "confidence_score": 0.9,
            "triangulated_sources": 2,
            "uncertainty_notes": ["verified"],
        },
        affected_users=["operations-engineers"],
        requirements=reqs,
        architecture_docs={"overview": "Modular FastAPI + SQLite"},
        acceptance_criteria=reqs,
        policies={"max_budget_usd": 5.0, "max_duration_minutes": 30},
    )


def test_builder_generates_distinct_domain_models_and_sqlite_persistence(tmp_path: Path):
    builder = ProjectAwareEnviorBuilder(workspaces_root=tmp_path)

    ev_a = builder.build_from_handoff(
        _make_handoff(
            "inv-a", "opp-inventory", ["Multi-warehouse inventory tracking with tenant isolation"]
        ),
        project_slug="warehouse-ops",
    )
    ev_b = builder.build_from_handoff(
        _make_handoff(
            "inv-b", "opp-research", ["AI research source ingestion and citation retrieval"]
        ),
        project_slug="research-citations",
    )

    assert ev_a.tests_passed is True
    assert ev_b.tests_passed is True

    main_a = (Path(ev_a.workspace_path) / "app" / "main.py").read_text(encoding="utf-8")
    main_b = (Path(ev_b.workspace_path) / "app" / "main.py").read_text(encoding="utf-8")
    store_a = (Path(ev_a.workspace_path) / "app" / "store.py").read_text(encoding="utf-8")
    store_b = (Path(ev_b.workspace_path) / "app" / "store.py").read_text(encoding="utf-8")

    # Zero _ITEMS template fallback
    assert "_ITEMS" not in main_a
    assert "_ITEMS" not in main_b
    # Distinct SQLite tables & API routes
    assert "inventory_records" in store_a and "/api/v1/inventory" in main_a
    assert "research_sources" in store_b and "/api/v1/sources" in main_b

    manifest_a = json.loads(
        (Path(ev_a.workspace_path) / "assembly.manifest.json").read_text(encoding="utf-8")
    )
    manifest_b = json.loads(
        (Path(ev_b.workspace_path) / "assembly.manifest.json").read_text(encoding="utf-8")
    )
    assert manifest_a["archetype"] == "business_operations"
    assert manifest_b["archetype"] == "ai_research"
