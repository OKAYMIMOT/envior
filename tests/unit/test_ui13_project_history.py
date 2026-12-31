"""UI-13 — Project History unit, API, canonical bridge, truthfulness, and DESIGN.md tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from app.project_history_routes import reset_project_history_engine
from fastapi.testclient import TestClient

from app.main import app as control_plane_app
from packages.common_models.project_history import (
    HistoryActorKind,
    HistoryEventCategory,
    HistoryEvidenceRef,
    HistoryExperienceMode,
    HistoryFilterQuery,
    HistoryObjectLink,
    HistorySortOrder,
    HistoryVerificationStatus,
    RecordHistoryEventRequest,
)
from packages.common_models.project_state import (
    CanonicalProjectStateStore,
    EventSource,
    ProjectLifecycleState,
)
from packages.foundry_ui.evolution_timeline import (
    ProjectEvolutionTimelineService,
    TimelineEvent,
    TimelineEventKind,
)
from packages.foundry_ui.project_history import (
    L3_VERIFIED_CAPABILITIES,
    ProjectHistoryEngine,
    ProjectHistoryNotFoundError,
    ProjectHistoryValidationError,
    render_project_history_html,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _reset_engine() -> None:
    reset_project_history_engine()


def test_l3_capabilities_reused_complete() -> None:
    expected = {
        "instructor-container-blueprint",
        "instructor-data-models",
        "instructor-api-subsystem",
        "resend-python-container-blueprint",
        "openai-swarm-data-models",
        "qdrant-client-data-models",
        "unleash-client-python-container-blueprint",
        "stripe-python-api-subsystem",
    }
    assert expected.issubset(set(L3_VERIFIED_CAPABILITIES.keys()))
    for cap_id in expected:
        assert L3_VERIFIED_CAPABILITIES[cap_id]["maturity"] == "L3"


def test_records_all_nine_section_7_7_categories_with_provenance() -> None:
    engine = ProjectHistoryEngine()
    base_ts = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)

    for idx, category in enumerate(HistoryEventCategory, start=1):
        ev = engine.record_event(
            "proj-alpha",
            RecordHistoryEventRequest(
                event_id=f"ev-{idx}",
                category=category,
                title=f"Event for {category.value}",
                summary=f"Recorded {category.value} change at version {idx}.",
                actor=f"actor-{idx}",
                actor_kind=HistoryActorKind.HUMAN if idx % 2 else HistoryActorKind.AGENT,
                timestamp=base_ts + timedelta(minutes=idx),
                project_version=idx,
                object_link=HistoryObjectLink(
                    object_type=category.value,
                    object_id=f"obj-{idx}",
                    label=f"Object {idx}",
                    route_hash="#/overview",
                ),
                evidence=[
                    HistoryEvidenceRef(
                        source_kind="audit_log",
                        source_ref=f"ref://{category.value}/{idx}",
                        commit_sha="abc1234"
                        if category == HistoryEventCategory.CODE_COMMIT
                        else None,
                        verification_status=HistoryVerificationStatus.PASS
                        if category == HistoryEventCategory.VERIFICATION_TEST
                        else HistoryVerificationStatus.NOT_RUN,
                    )
                ],
                is_reversible=category
                in {
                    HistoryEventCategory.BLUEPRINT_REVISION,
                    HistoryEventCategory.DEPLOYMENT_ROLLBACK,
                },
                metadata={"step": str(idx)},
            ),
            project_name="Alpha Foundry",
        )
        assert ev.provenance_hash is not None
        assert ev.project_version == idx

    summary = engine.query_history("proj-alpha", mode=HistoryExperienceMode.EXPERT)
    assert summary.project_name == "Alpha Foundry"
    assert summary.total_events == 9
    assert summary.filtered_events == 9
    assert summary.latest_project_version == 9
    assert summary.hash_chain_verified is True
    assert all(summary.counts_by_category[cat.value] == 1 for cat in HistoryEventCategory)
    # Default sort is newest first
    assert summary.events[0].event_id == "ev-9"
    assert summary.events[-1].event_id == "ev-1"
    assert summary.events[0].prev_provenance_hash is not None


def test_multi_facet_filtering_and_mode_consistency() -> None:
    engine = ProjectHistoryEngine()
    t0 = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)

    engine.record_event(
        "proj-filter",
        RecordHistoryEventRequest(
            event_id="ev-brief",
            category=HistoryEventCategory.BRIEF_REQUIREMENT,
            title="Brief updated",
            summary="Added GDPR data residency constraint.",
            actor="alice",
            actor_kind=HistoryActorKind.HUMAN,
            timestamp=t0,
            project_version=1,
            object_link=HistoryObjectLink(
                object_type="brief",
                object_id="brief-1",
                label="Brief v1",
                route_hash="#/projects",
            ),
            metadata={"internal_hash": "deadbeef"},
        ),
    )
    engine.record_event(
        "proj-filter",
        RecordHistoryEventRequest(
            event_id="ev-deploy",
            category=HistoryEventCategory.DEPLOYMENT_ROLLBACK,
            title="Staging deploy",
            summary="Deployed build 42 to staging.",
            actor="deploy-agent",
            actor_kind=HistoryActorKind.AGENT,
            timestamp=t0 + timedelta(minutes=15),
            project_version=2,
            object_link=HistoryObjectLink(
                object_type="deployment",
                object_id="dep-42",
                label="Staging #42",
                route_hash="#/previews",
            ),
            is_reversible=True,
            metadata={"env": "staging"},
        ),
    )

    by_cat = engine.query_history(
        "proj-filter",
        filters=HistoryFilterQuery(categories=[HistoryEventCategory.DEPLOYMENT_ROLLBACK]),
    )
    assert by_cat.total_events == 2
    assert by_cat.filtered_events == 1
    assert by_cat.events[0].event_id == "ev-deploy"

    by_search = engine.query_history(
        "proj-filter",
        filters=HistoryFilterQuery(search="gdpr", order=HistorySortOrder.ASC),
    )
    assert by_search.filtered_events == 1
    assert by_search.events[0].event_id == "ev-brief"

    by_reversible = engine.query_history(
        "proj-filter",
        filters=HistoryFilterQuery(reversible_only=True),
    )
    assert [e.event_id for e in by_reversible.events] == ["ev-deploy"]

    # Guided vs Builder vs Expert share identical source-of-truth counts and events
    guided = engine.query_history("proj-filter", mode=HistoryExperienceMode.GUIDED)
    builder = engine.query_history("proj-filter", mode=HistoryExperienceMode.BUILDER)
    expert = engine.query_history("proj-filter", mode=HistoryExperienceMode.EXPERT)
    assert guided.total_events == builder.total_events == expert.total_events == 2
    assert guided.events[0].metadata == {}
    assert guided.events[0].prev_provenance_hash is None
    assert builder.events[0].metadata == {"env": "staging"}
    assert builder.events[0].prev_provenance_hash is None
    assert expert.events[0].prev_provenance_hash is not None


def test_bridges_canonical_project_state_and_evolution_timeline_idempotently() -> None:
    store = CanonicalProjectStateStore()
    store.create_project(
        project_id="proj-bridge",
        name="Bridge Project",
        actor="miles",
        source=EventSource.UI,
    )
    store.transition_state(
        project_id="proj-bridge",
        target_state=ProjectLifecycleState.DISCOVERY,
        expected_version=1,
        actor="discovery-agent",
        source=EventSource.AGENT,
    )

    timeline = ProjectEvolutionTimelineService()
    timeline.record_event(
        TimelineEvent(
            event_id="tl-commit-1",
            project_id="proj-bridge",
            kind=TimelineEventKind.COMMIT,
            title="Initial API scaffold",
            summary="Committed FastAPI route skeleton.",
            actor="builder-agent",
            occurred_at=datetime(2026, 12, 14, 11, 0, tzinfo=UTC),
            source_ref="a1b2c3d",
        )
    )

    engine = ProjectHistoryEngine()
    ingested_state = engine.ingest_canonical_project_events(store, "proj-bridge")
    assert len(ingested_state) == 2
    # Idempotent re-ingest produces zero duplicates
    assert engine.ingest_canonical_project_events(store, "proj-bridge") == []

    ingested_tl = engine.ingest_evolution_timeline(timeline, "proj-bridge")
    assert len(ingested_tl) == 1
    assert engine.ingest_evolution_timeline(timeline, "proj-bridge") == []

    summary = engine.query_history("proj-bridge")
    assert summary.total_events == 3
    assert summary.hash_chain_verified is True


def test_rollback_preview_is_truthful_and_non_destructive() -> None:
    engine = ProjectHistoryEngine()
    engine.record_event(
        "proj-rb",
        RecordHistoryEventRequest(
            event_id="v1-ev",
            category=HistoryEventCategory.BLUEPRINT_REVISION,
            title="Blueprint v1",
            summary="Initial reversible blueprint.",
            actor="architect",
            project_version=1,
            object_link=HistoryObjectLink(
                object_type="blueprint",
                object_id="bp-1",
                label="Blueprint v1",
            ),
            is_reversible=True,
        ),
    )
    engine.record_event(
        "proj-rb",
        RecordHistoryEventRequest(
            event_id="v2-ev",
            category=HistoryEventCategory.CODE_COMMIT,
            title="Feature commit",
            summary="Added history endpoint.",
            actor="builder-agent",
            project_version=2,
            object_link=HistoryObjectLink(
                object_type="commit",
                object_id="sha-2",
                label="Commit sha-2",
            ),
            is_reversible=False,
        ),
    )

    preview = engine.preview_rollback("proj-rb", target_version=1)
    assert preview.supported is True
    assert preview.requires_human_approval is True
    assert preview.current_version == 2
    assert preview.target_version == 1
    assert len(preview.events_after_target) == 1
    assert preview.target_checkpoint_event is not None
    assert preview.target_checkpoint_event.event_id == "v1-ev"

    with pytest.raises(ProjectHistoryValidationError):
        engine.preview_rollback("proj-rb", target_version=2)


def test_duplicate_event_id_and_missing_event_errors() -> None:
    engine = ProjectHistoryEngine()
    req = RecordHistoryEventRequest(
        event_id="dup-1",
        category=HistoryEventCategory.APPROVAL_DECISION,
        title="Approved PR",
        summary="Human reviewer approved deployment.",
        actor="reviewer",
        object_link=HistoryObjectLink(
            object_type="approval",
            object_id="apr-1",
            label="Approval #1",
        ),
    )
    engine.record_event("proj-err", req)
    with pytest.raises(ProjectHistoryValidationError):
        engine.record_event("proj-err", req)

    with pytest.raises(ProjectHistoryNotFoundError):
        engine.get_event("proj-err", "does-not-exist")


def test_fastapi_control_plane_routes_and_html_view() -> None:
    client = TestClient(control_plane_app)

    l3_resp = client.get("/api/v1/ux/history/capabilities/l3")
    assert l3_resp.status_code == 200
    assert "instructor-api-subsystem" in l3_resp.json()

    create_resp = client.post(
        "/api/v1/ux/history/projects/proj-api/events?project_name=API%20Demo",
        json={
            "event_id": "api-ev-1",
            "category": "verification_test",
            "title": "Pytest verification passed",
            "summary": "All 12 unit tests passed cleanly.",
            "actor": "ci-runner",
            "actor_kind": "system",
            "project_version": 1,
            "is_reversible": True,
            "object_link": {
                "object_type": "test_run",
                "object_id": "run-101",
                "label": "Test Run #101",
                "route_hash": "#/tests",
            },
            "evidence": [
                {
                    "source_kind": "pytest",
                    "source_ref": "tests/unit/test_ui13_project_history.py",
                    "verification_status": "PASS",
                }
            ],
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["event_id"] == "api-ev-1"
    assert created["provenance_hash"]

    # Record a second version so rollback preview works
    create_v2 = client.post(
        "/api/v1/ux/history/projects/proj-api/events",
        json={
            "event_id": "api-ev-2",
            "category": "approval_decision",
            "title": "Release approved",
            "summary": "Approved staging rollout.",
            "actor": "miles",
            "actor_kind": "human",
            "project_version": 2,
            "object_link": {
                "object_type": "approval",
                "object_id": "apr-202",
                "label": "Approval #202",
            },
        },
    )
    assert create_v2.status_code == 201

    list_resp = client.get(
        "/api/v1/ux/history/projects/proj-api?mode=expert&category=verification_test"
    )
    assert list_resp.status_code == 200
    body = list_resp.json()
    assert body["project_name"] == "API Demo"
    assert body["total_events"] == 2
    assert body["filtered_events"] == 1
    assert body["hash_chain_verified"] is True
    assert body["events"][0]["event_id"] == "api-ev-1"

    detail_resp = client.get("/api/v1/ux/history/projects/proj-api/events/api-ev-1")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["object_link"]["object_id"] == "run-101"

    missing_resp = client.get("/api/v1/ux/history/projects/proj-api/events/missing")
    assert missing_resp.status_code == 404

    rb_resp = client.get("/api/v1/ux/history/projects/proj-api/rollback-preview/1")
    assert rb_resp.status_code == 200
    rb_data = rb_resp.json()
    assert rb_data["supported"] is True
    assert rb_data["requires_human_approval"] is True

    ui_resp = client.get("/api/v1/ux/history/projects/proj-api/ui?mode=expert")
    assert ui_resp.status_code == 200
    assert "text/html" in ui_resp.headers["content-type"]
    assert "Project History" in ui_resp.text
    assert "Pytest verification passed" in ui_resp.text
    assert "Hash Chain Verified" in ui_resp.text


def test_render_html_empty_state_and_design_md_documented() -> None:
    engine = ProjectHistoryEngine()
    empty_summary = engine.query_history("proj-empty", project_name="Empty Project")
    html_out = render_project_history_html(empty_summary)
    assert "No project history events recorded" in html_out
    assert "#0b0c0e" in html_out

    design_md = (REPO_ROOT / "DESIGN.md").read_text(encoding="utf-8")
    assert "Project History (`UI-13`)" in design_md
    assert "/api/v1/ux/history/*" in design_md
    assert "ProjectHistoryView.tsx" in design_md
