"""PR-A1 Verification: 3-Project ENVIOR Autonomous Foundry Benchmark.

Builds 3 unrelated, substantially different systems through ProjectAwareEnviorBuilder
and verifies EVERY project independently passes all 14 gates of IndependentProductVerifier:
  - Project A: Business Operations Platform (inventory, warehouse, tenant auth)
  - Project B: AI Research Application (source ingestion, citations, retrieval)
  - Project C: Workflow Automation System (event-driven triggers, persistent retries)
"""

from __future__ import annotations

import json
from pathlib import Path

from packages.envior_integration.handoff_contract import DiscoveryHandoffContract
from workers.foundry.project_aware_builder import ProjectAwareEnviorBuilder
from workers.testing.independent_product_verifier import IndependentProductVerifier

BENCHMARK_PROJECTS = [
    (
        "biz-ops-inventory",
        "inv-bench-a",
        "opp-business-operations",
        ["Multi-tenant inventory management with warehouse persistence"],
    ),
    (
        "ai-research-workbench",
        "inv-bench-b",
        "opp-ai-research",
        ["AI research source ingestion with citation tracking and retrieval"],
    ),
    (
        "event-workflow-engine",
        "inv-bench-c",
        "opp-workflow-automation",
        ["Event-driven workflow automation with persistent retry state"],
    ),
]


def test_three_distinct_projects_pass_all_14_independent_gates(tmp_path: Path):
    builder = ProjectAwareEnviorBuilder(workspaces_root=tmp_path)
    verifier = IndependentProductVerifier()

    archetypes: set[str] = set()
    tables: set[str] = set()
    resources: set[str] = set()

    for slug, inv_id, opp_id, reqs in BENCHMARK_PROJECTS:
        handoff = DiscoveryHandoffContract(
            investigation_id=inv_id,
            opportunity_id=opp_id,
            problem_statement=f"Benchmark: {opp_id}",
            research_questions=[f"How to architect {opp_id}?"],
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
            affected_users=["engineering-teams"],
            requirements=reqs,
            architecture_docs={"overview": f"Architecture for {opp_id}"},
            acceptance_criteria=reqs,
            policies={"max_budget_usd": 5.0, "max_duration_minutes": 30},
        )
        evidence = builder.build_from_handoff(handoff, project_slug=slug)
        assert evidence.tests_passed is True, f"Builder pytest failed for {slug}"

        ws = Path(evidence.workspace_path)
        manifest = json.loads((ws / "assembly.manifest.json").read_text(encoding="utf-8"))
        archetypes.add(manifest["archetype"])
        tables.add(manifest["table"])
        resources.add(manifest["resource"])

        report = verifier.verify_workspace(
            project_slug=slug,
            workspace_dir=ws,
            acceptance_criteria=reqs,
        )
        assert report.approved is True, (
            f"{slug} failed independent verification: failed={report.failed_gates}, "
            f"unmet={report.unmet_acceptance_criteria}"
        )
        assert len(report.passed_gates) == 14

    # Prove all 3 projects are genuinely distinct architectures
    assert len(archetypes) == 3
    assert len(tables) == 3
    assert len(resources) == 3
