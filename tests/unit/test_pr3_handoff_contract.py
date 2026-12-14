"""PR 3: Formal Discovery-to-ENVIOR Integration Handoff Contract tests."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from packages.envior_integration.handoff_contract import (
    HANDOFF_CONTRACT_VERSION,
    DiscoveryEnviorHandoffBroker,
    DiscoveryHandoffContract,
    GovernancePolicies,
    HandoffStatus,
    SourceEvidenceRef,
    ValidationAssessment,
)


def _sample_handoff(investigation_id: str = "inv-2026-001") -> DiscoveryHandoffContract:
    return DiscoveryHandoffContract(
        investigation_id=investigation_id,
        opportunity_id="opp-coldchain-01",
        research_questions=["Why do regional food hubs lose 18% of cold-chain inventory?"],
        evidence_refs=[
            SourceEvidenceRef(
                source_id="src-usda-2026",
                evidence_id="ev-001",
                uri="https://example.org/usda-coldchain",
                reliability_score=0.92,
            )
        ],
        validation=ValidationAssessment(
            confidence_score=0.86,
            triangulated_sources=3,
            uncertainty_notes=["Rural transit variance requires field pilot calibration."],
        ),
        problem_statement="Regional food hubs lack low-cost transit temperature alerting.",
        affected_users=["regional food banks", "smallholder farms"],
        requirements=["Ingest sensor telemetry", "Alert on threshold breach"],
        acceptance_criteria=["Alerts fire within 60s of excursion"],
        architecture_docs={"ARCHITECTURE.md": "# Architecture\nEvent-driven telemetry pipeline."},
        pr_dependencies={"PR 2": ["PR 1"]},
        execution_constraints=["Isolated Docker sandbox", "Zero secret leakage"],
        policies=GovernancePolicies(max_budget_usd=25.0, max_duration_minutes=30),
    )


def test_handoff_rejects_placeholder_ids() -> None:
    with pytest.raises(ValidationError, match="placeholder"):
        _sample_handoff(investigation_id="placeholder-inv-1")


def test_handoff_receipt_progress_and_correlated_result() -> None:
    broker = DiscoveryEnviorHandoffBroker()
    handoff = _sample_handoff()

    receipt = broker.submit(handoff)
    assert receipt.schema_version == HANDOFF_CONTRACT_VERSION
    assert receipt.investigation_id == handoff.investigation_id
    assert receipt.opportunity_id == handoff.opportunity_id
    assert receipt.envior_project_id.startswith("proj-")
    assert receipt.envior_job_id.startswith("job-")

    # Idempotent re-submission returns identical project/job IDs
    receipt2 = broker.submit(handoff)
    assert receipt2.envior_job_id == receipt.envior_job_id

    final = broker.record_progress(
        receipt.envior_job_id,
        status=HandoffStatus.COMPLETED,
        progress_pct=100,
        summary="Prototype built, tested, and verified in isolated sandbox.",
        artifacts=["workspaces/coldchain/app/main.py"],
    )
    assert final.investigation_id == handoff.investigation_id
    assert final.opportunity_id == handoff.opportunity_id
    assert final.status == HandoffStatus.COMPLETED
    assert final.progress_pct == 100
