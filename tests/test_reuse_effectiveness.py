"""Unit tests for PR 11.8 — Reuse effectiveness measurement."""

import pytest

from workers.intelligence.reuse_effectiveness import (
    ReuseEffectivenessTracker,
    ReuseEvent,
    ReuseOutcome,
    compute_reuse_effectiveness,
)


def test_empty_events_returns_zeroed_report() -> None:
    report = compute_reuse_effectiveness([])
    assert report.total_attempts == 0
    assert report.verified_successes == 0
    assert report.verified_success_rate == 0.0
    assert report.avg_integration_effort_hours == 0.0
    assert report.total_defects == 0
    assert report.defect_rate_per_verified_reuse == 0.0
    assert report.total_maintenance_cost_hours == 0.0


def test_distinguishes_attempted_from_verified_success() -> None:
    events = [
        ReuseEvent(
            component_id="instructor-data-models",
            target_project="proj-a",
            outcome=ReuseOutcome.ATTEMPTED,
            integration_effort_hours=2.0,
        ),
        ReuseEvent(
            component_id="instructor-data-models",
            target_project="proj-b",
            outcome=ReuseOutcome.VERIFIED_SUCCESS,
            integration_effort_hours=4.0,
            defects_found=1,
            maintenance_cost_hours=1.5,
            verified_evidence_id="ev-101",
        ),
        ReuseEvent(
            component_id="stripe-python-api-subsystem",
            target_project="proj-c",
            outcome=ReuseOutcome.FAILED,
            integration_effort_hours=6.0,
            defects_found=2,
            maintenance_cost_hours=0.5,
        ),
        ReuseEvent(
            component_id="qdrant-client-data-models",
            target_project="proj-d",
            outcome=ReuseOutcome.REVERTED,
            integration_effort_hours=4.0,
            defects_found=1,
            maintenance_cost_hours=2.0,
        ),
    ]

    report = compute_reuse_effectiveness(events)
    assert report.total_attempts == 4
    assert report.verified_successes == 1
    assert report.failed_attempts == 1
    assert report.reverted_attempts == 1
    assert report.in_progress_attempts == 1
    assert report.verified_success_rate == pytest.approx(0.25)
    assert report.avg_integration_effort_hours == pytest.approx(4.0)
    assert report.total_defects == 4
    assert report.defect_rate_per_verified_reuse == pytest.approx(4.0)
    assert report.total_maintenance_cost_hours == pytest.approx(4.0)
    assert report.avg_maintenance_cost_hours == pytest.approx(1.0)


def test_verified_success_requires_evidence_id() -> None:
    with pytest.raises(ValueError, match="verified_evidence_id"):
        ReuseEvent(
            component_id="instructor-api-subsystem",
            target_project="proj-a",
            outcome=ReuseOutcome.VERIFIED_SUCCESS,
            integration_effort_hours=1.0,
        )


def test_negative_metrics_rejected() -> None:
    with pytest.raises(ValueError, match="integration_effort_hours"):
        ReuseEvent(
            component_id="comp-1",
            target_project="proj-a",
            outcome=ReuseOutcome.ATTEMPTED,
            integration_effort_hours=-1.0,
        )
    with pytest.raises(ValueError, match="defects_found"):
        ReuseEvent(
            component_id="comp-1",
            target_project="proj-a",
            outcome=ReuseOutcome.ATTEMPTED,
            integration_effort_hours=1.0,
            defects_found=-1,
        )
    with pytest.raises(ValueError, match="maintenance_cost_hours"):
        ReuseEvent(
            component_id="comp-1",
            target_project="proj-a",
            outcome=ReuseOutcome.ATTEMPTED,
            integration_effort_hours=1.0,
            maintenance_cost_hours=-0.5,
        )


def test_tracker_filtering_and_component_breakdown() -> None:
    tracker = ReuseEffectivenessTracker()
    tracker.record(
        ReuseEvent(
            component_id="instructor-data-models",
            target_project="alpha",
            outcome=ReuseOutcome.VERIFIED_SUCCESS,
            integration_effort_hours=3.0,
            defects_found=0,
            maintenance_cost_hours=0.5,
            verified_evidence_id="ev-1",
        )
    )
    tracker.record(
        ReuseEvent(
            component_id="instructor-data-models",
            target_project="beta",
            outcome=ReuseOutcome.ATTEMPTED,
            integration_effort_hours=1.0,
        )
    )
    tracker.record(
        ReuseEvent(
            component_id="resend-python-container-blueprint",
            target_project="alpha",
            outcome=ReuseOutcome.VERIFIED_SUCCESS,
            integration_effort_hours=2.0,
            defects_found=1,
            maintenance_cost_hours=1.0,
            verified_evidence_id="ev-2",
        )
    )

    alpha_report = tracker.measure(target_project="alpha")
    assert alpha_report.total_attempts == 2
    assert alpha_report.verified_successes == 2
    assert alpha_report.verified_success_rate == pytest.approx(1.0)

    breakdown = tracker.component_breakdown()
    assert list(breakdown.keys()) == [
        "instructor-data-models",
        "resend-python-container-blueprint",
    ]
    assert breakdown["instructor-data-models"].total_attempts == 2
    assert breakdown["instructor-data-models"].verified_successes == 1
    assert breakdown["resend-python-container-blueprint"].verified_successes == 1
