"""Unit tests for PR 2.2 — Signal normalization and clustering."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from packages.discovery_contracts.signal_clustering import (
    SignalInput,
    cluster_signals,
    correct_cluster,
    normalize_signal,
    normalize_terminology,
    split_cluster,
)


def test_normalize_terminology_maps_synonyms_and_removes_stopwords() -> None:
    normalized_text, terms = normalize_terminology("The API had an outage and slow latency!")
    assert "downtime" in terms
    assert "slow_response" in terms
    assert "the" not in terms
    assert "and" not in terms
    assert "downtime" in normalized_text


def test_normalize_signal_preserves_geography_population_and_time() -> None:
    ts = datetime(2026, 5, 1, 12, 0, tzinfo=UTC)
    raw = SignalInput(
        signal_id="sig-1",
        text="Frequent crashes in checkout",
        geography="US-CA",
        population="small_business",
        observed_at=ts,
        source_id="src-1",
    )
    norm = normalize_signal(raw)
    assert norm.signal_id == "sig-1"
    assert "failure" in norm.canonical_terms
    assert norm.geography == "US-CA"
    assert norm.population == "small_business"
    assert norm.observed_at == ts
    assert norm.source_id == "src-1"


def test_cluster_signals_exposes_reason_and_preserves_differences() -> None:
    t1 = datetime(2026, 5, 1, 10, 0, tzinfo=UTC)
    t2 = datetime(2026, 5, 2, 14, 0, tzinfo=UTC)
    s1 = normalize_signal(
        SignalInput(
            signal_id="s1",
            text="Checkout outage during peak hours",
            geography="US-NY",
            population="retail",
            observed_at=t1,
        )
    )
    s2 = normalize_signal(
        SignalInput(
            signal_id="s2",
            text="Checkout unavailable for mobile users",
            geography="EU-DE",
            population="mobile_consumers",
            observed_at=t2,
        )
    )
    s3 = normalize_signal(
        SignalInput(
            signal_id="s3",
            text="Invoice PDF export missing tax field",
            geography="US-TX",
            population="enterprise",
            observed_at=t1,
        )
    )

    clusters = cluster_signals([s1, s2, s3], similarity_threshold=0.25)
    assert len(clusters) == 2

    checkout_cluster = next(c for c in clusters if "s1" in c.signal_ids)
    assert set(checkout_cluster.signal_ids) == {"s1", "s2"}
    assert "checkout" in checkout_cluster.reason.shared_terms
    assert "downtime" in checkout_cluster.reason.shared_terms
    assert checkout_cluster.reason.preserved_dimensions["geographies"] == ["EU-DE", "US-NY"]
    assert checkout_cluster.reason.preserved_dimensions["populations"] == [
        "mobile_consumers",
        "retail",
    ]
    assert len(checkout_cluster.reason.preserved_dimensions["observed_timestamps"]) == 2
    assert "Grouped 2 signal(s)" in checkout_cluster.reason.explanation


def test_split_cluster_creates_two_corrected_clusters() -> None:
    s1 = normalize_signal(SignalInput(signal_id="s1", text="Payment failure on card"))
    s2 = normalize_signal(SignalInput(signal_id="s2", text="Payment error on bank transfer"))
    clusters = cluster_signals([s1, s2], similarity_threshold=0.2)
    assert len(clusters) == 1

    kept, moved = split_cluster(
        clusters[0],
        split_signal_ids={"s2"},
        new_label="bank-transfer-errors",
        note="Separate bank transfer from card",
    )
    assert kept.signal_ids == ["s1"]
    assert moved.signal_ids == ["s2"]
    assert moved.label == "bank-transfer-errors"
    assert kept.corrected is True
    assert moved.corrected is True
    assert kept.correction_note == "Separate bank transfer from card"


def test_split_cluster_rejects_invalid_splits() -> None:
    s1 = normalize_signal(SignalInput(signal_id="s1", text="Payment failure"))
    cluster = cluster_signals([s1])[0]

    with pytest.raises(ValueError, match="must not be empty"):
        split_cluster(cluster, set())

    with pytest.raises(ValueError, match="non-empty"):
        split_cluster(cluster, {"s1"})


def test_correct_cluster_updates_label_and_membership() -> None:
    s1 = normalize_signal(SignalInput(signal_id="s1", text="Slow API response"))
    s2 = normalize_signal(SignalInput(signal_id="s2", text="API latency spike"))
    s3 = normalize_signal(SignalInput(signal_id="s3", text="API timeout in EU"))
    cluster = cluster_signals([s1, s2], similarity_threshold=0.2)[0]

    updated = correct_cluster(
        cluster,
        label="api-latency",
        remove_signal_ids={"s2"},
        add_signals=[s3],
        note="Replaced s2 with s3",
    )
    assert updated.label == "api-latency"
    assert updated.signal_ids == ["s1", "s3"]
    assert updated.corrected is True
    assert updated.correction_note == "Replaced s2 with s3"
    assert "slow_response" in updated.reason.shared_terms
