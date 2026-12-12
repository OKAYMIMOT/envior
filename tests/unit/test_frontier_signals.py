"""Unit tests for FRONTIER problem signal discovery (PR 2.3)."""

from packages.frontier import (
    ApprovedSourceRecord,
    FrontierService,
    ProblemSignalDiscoverer,
    SignalCategory,
)


def test_detects_all_signal_categories_and_preserves_evidence() -> None:
    sources = [
        ApprovedSourceRecord(
            source_id="src-1",
            content=(
                "Users report recurring complaint about clinic appointment portals. "
                "Rural clinics face a severe shortage of diagnostic equipment. "
                "Manual intake forms cause a major bottleneck in triage. "
                "The pediatric waitlist has unmet demand across three counties. "
                "Emergency readmissions showed a 35% spike above baseline."
            ),
            citation_locator="report-2026:p4",
            quality_score=0.85,
        )
    ]

    result = ProblemSignalDiscoverer().discover(sources)
    categories = {sig.category for sig in result.signals}

    assert categories == {
        SignalCategory.RECURRING_COMPLAINT,
        SignalCategory.RESOURCE_GAP,
        SignalCategory.PROCESS_FAILURE,
        SignalCategory.UNMET_DEMAND,
        SignalCategory.MEASURABLE_ANOMALY,
    }
    for sig in result.signals:
        assert sig.evidence.source_id == "src-1"
        assert sig.evidence.excerpt == sig.summary
        assert sig.evidence.citation_locator.startswith("report-2026:p4")
        assert sig.evidence.quality_score == 0.85


def test_rejects_unapproved_sources() -> None:
    sources = [
        ApprovedSourceRecord(
            source_id="src-unapproved",
            content="Recurring complaint about billing errors.",
            approved=False,
        ),
        ApprovedSourceRecord(
            source_id="src-approved",
            content="Clinic intake bottleneck delays patient discharge.",
            approved=True,
        ),
    ]

    result = ProblemSignalDiscoverer().discover(sources)
    assert result.rejected_unapproved_sources == ["src-unapproved"]
    assert len(result.signals) == 1
    assert result.signals[0].evidence.source_id == "src-approved"


def test_clusters_duplicate_and_related_signals() -> None:
    sources = [
        ApprovedSourceRecord(
            source_id="src-a",
            content="Manual intake forms cause a triage bottleneck in regional clinics.",
            citation_locator="doc-a:1",
        ),
        ApprovedSourceRecord(
            source_id="src-b",
            content="Triage bottleneck from manual intake forms delays regional clinics.",
            citation_locator="doc-b:2",
        ),
        ApprovedSourceRecord(
            source_id="src-c",
            content="There is a shortage of pediatricians in northern districts.",
            citation_locator="doc-c:5",
        ),
    ]

    service = FrontierService()
    result = service.discover_signals(sources)

    assert len(result.signals) == 3
    assert len(result.clusters) == 2

    bottleneck_cluster = next(
        c for c in result.clusters if c.category == SignalCategory.PROCESS_FAILURE
    )
    assert len(bottleneck_cluster.signals) == 2
    assert len(bottleneck_cluster.evidence_items) == 2
    assert set(bottleneck_cluster.source_ids) == {"src-a", "src-b"}
