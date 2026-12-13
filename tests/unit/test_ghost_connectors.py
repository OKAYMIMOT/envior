"""Unit tests for PR 8.2: GHOST authorized data connectors."""

from datetime import datetime, timedelta, timezone

import pytest

from packages.ghost import (
    AuthorizationError,
    AuthorizedDataConnector,
    ConnectorAuthorization,
    ConnectorRegistry,
    ConnectorSourceType,
    RecordOrigin,
)


def _make_auth(**overrides) -> ConnectorAuthorization:
    defaults = {
        "connector_id": "jira-prod-01",
        "source_type": ConnectorSourceType.TICKET_SYSTEM,
        "scopes": ["read:workflow_events"],
        "authorized_by": "sec-admin-1",
    }
    defaults.update(overrides)
    return ConnectorAuthorization(**defaults)


def test_authorized_connector_ingests_valid_records() -> None:
    connector = AuthorizedDataConnector(_make_auth())
    now = datetime.now(timezone.utc)
    result = connector.ingest(
        [
            {
                "event_id": "evt-1",
                "process_instance_id": "case-100",
                "event_type": "ticket_opened",
                "actor_role": "support_engineer",
                "actor_pseudonym": "pseudo-user-1",
                "timestamp": now,
                "state_to": "open",
                "attributes": {"priority": "high"},
            },
            {
                "event_id": "evt-2",
                "process_instance_id": "case-100",
                "event_type": "ticket_triaged",
                "actor_role": "triage_lead",
                "actor_pseudonym": "pseudo-user-2",
                "timestamp": now + timedelta(minutes=5),
                "state_from": "open",
                "state_to": "triaged",
                "record_origin": "authorized_live",
            },
        ]
    )
    assert result.connector_id == "jira-prod-01"
    assert result.source_type == ConnectorSourceType.TICKET_SYSTEM
    assert len(result.events) == 2
    assert result.rejected_count == 0
    assert result.events[0].record_origin == RecordOrigin.AUTHORIZED_LIVE
    assert result.events[0].attributes["source_system"] == "ticket_system"


def test_connector_rejects_malformed_or_pii_records() -> None:
    connector = AuthorizedDataConnector(_make_auth())
    now = datetime.now(timezone.utc)
    result = connector.ingest(
        [
            {
                "event_id": "evt-valid",
                "process_instance_id": "case-1",
                "event_type": "build_started",
                "actor_role": "ci_bot",
                "timestamp": now,
                "state_to": "running",
            },
            {
                # Missing required fields
                "event_id": "evt-bad",
            },
            {
                # Privacy constraint: raw email in actor_pseudonym should be rejected by WorkflowEvent
                "event_id": "evt-pii",
                "process_instance_id": "case-1",
                "event_type": "email_sent",
                "actor_role": "notifier",
                "actor_pseudonym": "alice@example.com",
                "timestamp": now,
                "state_to": "sent",
            },
        ]
    )
    assert len(result.events) == 1
    assert result.events[0].event_id == "evt-valid"
    assert result.rejected_count == 2


def test_expired_or_revoked_authorization_raises() -> None:
    past = datetime.now(timezone.utc) - timedelta(hours=1)
    expired_connector = AuthorizedDataConnector(_make_auth(expires_at=past))
    with pytest.raises(AuthorizationError, match="inactive or expired"):
        expired_connector.ingest([])

    revoked_connector = AuthorizedDataConnector(_make_auth(revoked=True))
    with pytest.raises(AuthorizationError, match="inactive or expired"):
        revoked_connector.ingest([])


def test_missing_scope_raises() -> None:
    connector = AuthorizedDataConnector(_make_auth(scopes=["read:metrics"]))
    with pytest.raises(AuthorizationError, match="lacks required scope"):
        connector.ingest([])


def test_registry_register_revoke_and_ingest() -> None:
    registry = ConnectorRegistry()
    auth = _make_auth(connector_id="gh-actions-1", source_type=ConnectorSourceType.CI_CD)
    registry.register(auth)

    assert registry.list_active() == ["gh-actions-1"]

    now = datetime.now(timezone.utc)
    res = registry.ingest(
        "gh-actions-1",
        [
            {
                "event_id": "evt-ci-1",
                "process_instance_id": "pr-82",
                "event_type": "tests_passed",
                "actor_role": "ci_runner",
                "timestamp": now,
                "state_to": "passed",
            }
        ],
    )
    assert len(res.events) == 1

    registry.revoke("gh-actions-1")
    assert registry.list_active() == []
    with pytest.raises(AuthorizationError, match="inactive or expired"):
        registry.ingest("gh-actions-1", [])

    with pytest.raises(AuthorizationError, match="not registered"):
        registry.ingest("unknown-connector", [])
