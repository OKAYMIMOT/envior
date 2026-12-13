"""Unit tests for PR 2.3 — Candidate problem identification."""

from __future__ import annotations

import pytest

from packages.discovery_contracts.candidate_problems import (
    SignalCategory,
    assess_uncertainty,
    classify_signal_categories,
    identify_candidate_from_signals,
    identify_candidate_problems,
)
from packages.discovery_contracts.models import ProblemStatus
from packages.discovery_contracts.signal_clustering import (
    SignalInput,
    cluster_signals,
    normalize_signal,
)


def test_identify_candidate_problems_from_clusters_is_provisional_with_evidence() -> None:
    signals = [
        normalize_signal(
            SignalInput(
                signal_id="sig-1",
                text="Frequent API outage during checkout",
                source_id="src-1",
                geography="US-CA",
                population="small_business",
                metadata={"url": "https://example.com/report/1"},
            )
        ),
        normalize_signal(
            SignalInput(
                signal_id="sig-2",
                text="Checkout API outage and slow latency",
                source_id="src-2",
                geography="US-NY",
                population="small_business",
            )
        ),
    ]
    clusters = cluster_signals(signals)
    records = identify_candidate_problems(clusters, domain="payments")

    assert len(records) >= 1
    record = records[0]
    assert record.provisional is True
    assert record.candidate.status == ProblemStatus.CANDIDATE
    assert record.candidate.domain == "payments"
    assert "src-1" in record.evidence_links
    assert "https://example.com/report/1" in record.evidence_links
    assert record.uncertainty
    assert 0.0 < record.confidence <= 0.85
    assert SignalCategory.REPEATED_SIGNAL in record.signal_categories
    assert SignalCategory.OPERATIONAL_FAILURE in record.signal_categories


def test_classify_signal_categories_detects_friction_and_unmet_need() -> None:
    signals = [
        normalize_signal(
            SignalInput(
                signal_id="sig-3",
                text="Manual export is tedious and missing batch support",
                source_id="src-3",
            )
        )
    ]
    categories = classify_signal_categories(signals)
    assert SignalCategory.REPORTED_FRICTION in categories
    assert SignalCategory.UNMET_NEED in categories
    assert SignalCategory.REPEATED_SIGNAL not in categories


def test_assess_uncertainty_flags_single_signal_and_missing_scope() -> None:
    sig = normalize_signal(
        SignalInput(
            signal_id="sig-4",
            text="Dashboard slow",
            source_id="src-4",
        )
    )
    uncertainty, confidence = assess_uncertainty([sig], similarity_score=0.5)
    assert "single-signal observation" in uncertainty
    assert "missing geography scope" in uncertainty
    assert "missing affected-population scope" in uncertainty
    assert "moderate cluster cohesion" in uncertainty
    assert 0.1 <= confidence < 0.5


def test_identify_candidate_from_signals_rejects_empty_list() -> None:
    with pytest.raises(ValueError, match="At least one signal"):
        identify_candidate_from_signals([])


def test_identify_candidate_problems_respects_min_signals() -> None:
    sig = normalize_signal(
        SignalInput(
            signal_id="sig-5",
            text="Minor UI delay",
            source_id="src-5",
        )
    )
    clusters = cluster_signals([sig])
    assert identify_candidate_problems(clusters, min_signals=2) == []
