"""PR 13: Persistent Engineering and Discovery Learning Flywheel tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from packages.discovery_memory.learning_flywheel import (
    CapabilityPromotionCandidate,
    DiscoveryLesson,
    EngineeringLesson,
    PersistentLearningFlywheel,
)


def test_flywheel_persists_lessons_across_restarts_and_gates_promotions(tmp_path: Path) -> None:
    db = tmp_path / "flywheel.db"
    fw1 = PersistentLearningFlywheel(db)

    fw1.record_discovery_lesson(
        DiscoveryLesson(
            lesson_id="dl-1",
            domain="resource-recovery",
            research_question="Why do regional hubs lose perishable stock?",
            rejected_hypotheses=["Driver shortage alone explains spoilage"],
            source_reliability_avg=0.88,
            opportunity_decision="accepted",
            evidence_refs=["ev-usda-2026"],
        )
    )
    fw1.record_engineering_lesson(
        EngineeringLesson(
            lesson_id="el-1",
            project_slug="coldchain-live",
            domain="resource-recovery",
            rejected_architectures=["Polling every 1s over cellular"],
            reused_components=["stripe-python-api-subsystem"],
            failed_builds_and_fixes=["Mapped host Python path to container python in Docker"],
            security_findings=["0 critical, 0 high"],
            measured_outcome="Alert latency 12s (target <60s)",
            user_feedback="Food hub operators confirmed daily usefulness",
        )
    )

    # Unverified capability MUST be rejected
    with pytest.raises(ValueError, match="Cannot promote unverified capability"):
        fw1.promote_capability(
            CapabilityPromotionCandidate(
                capability_name="untested-alert-module",
                source_project="coldchain-live",
                license_id="MIT",
                provenance_sha256="a" * 64,
                evidence_gate_passed=True,
                security_gate_passed=False,
            )
        )

    # Verified capability is promoted
    fw1.promote_capability(
        CapabilityPromotionCandidate(
            capability_name="coldchain-alert-adapter",
            source_project="coldchain-live",
            license_id="MIT",
            provenance_sha256="b" * 64,
            evidence_gate_passed=True,
            security_gate_passed=True,
        )
    )

    # Restart flywheel and retrieve lessons for a later project
    fw2 = PersistentLearningFlywheel(db)
    lessons = fw2.retrieve_lessons(domain="resource-recovery")
    assert len(lessons["discovery_lessons"]) == 1
    assert len(lessons["engineering_lessons"]) == 1
    assert len(lessons["promoted_capabilities"]) == 1
    assert lessons["promoted_capabilities"][0]["capability_name"] == "coldchain-alert-adapter"
