"""PR-D1 Verification: Live source-backed Discovery research (zero example.org placeholders)."""

from __future__ import annotations

from packages.dscvrysrch.factory_research import run_deep_factory_research


def test_discovery_research_rejects_synthetic_example_org_placeholders():
    result = run_deep_factory_research(
        focus_area="durable workflow orchestration and observability",
        use_ollama=False,
    )
    assert result["suggested_slug"]
    assert result["draft_roadmap_md"]
    assert result["draft_prs_md"]

    # Ensure zero example.org synthetic placeholder URLs are emitted
    combined = (
        result["draft_roadmap_md"]
        + "\n"
        + result["draft_prs_md"]
        + "\n"
        + str(result.get("live_signals", []))
    ).lower()
    assert "example.org" not in combined
    assert "example.com" not in combined
    assert len(result.get("discovered_problems", [])) >= 1
