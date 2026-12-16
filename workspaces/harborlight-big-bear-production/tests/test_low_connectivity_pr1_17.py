"""Unit and API tests for PR 1.17 — 8.2 Low-connectivity behavior and safe retries."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.low_connectivity import low_connectivity_service
from app.main import create_app


@pytest.fixture(autouse=True)
def reset_connectivity_state() -> None:
    low_connectivity_service.reset()


@pytest.fixture()
def client() -> TestClient:
    return TestClient(create_app())


def test_connectivity_health_and_policy_guardrails(client: TestClient) -> None:
    health_resp = client.get("/api/v1/connectivity/health")
    assert health_resp.status_code == 200
    health = health_resp.json()
    assert health["status"] == "online"
    assert health["server_authoritative"] is True
    assert health["inventory_server_authoritative"] is True
    assert health["offline_mutation_queue_allowed"] is False

    policy_resp = client.get("/api/v1/connectivity/policy")
    assert policy_resp.status_code == 200
    policy = policy_resp.json()
    assert policy["inventory_server_authoritative"] is True
    assert policy["offline_mutation_queue_allowed"] is False
    assert "ssn" in policy["sensitive_fields_blocked"]
    assert "password" in policy["sensitive_fields_blocked"]


def test_safe_draft_preserves_safe_fields_and_strips_sensitive_fields(
    client: TestClient,
) -> None:
    resp = client.post(
        "/api/v1/connectivity/drafts",
        json={
            "form_type": "intake_request",
            "actor_id": "staff-maria",
            "fields": {
                "household_size": 4,
                "urgency": "normal",
                "preferred_window": "morning",
                "ssn": "123-45-6789",
                "street_address": "123 Pine Rd",
                "password": "secret",
            },
        },
    )
    assert resp.status_code == 201
    draft = resp.json()
    assert draft["safe_fields"] == {
        "household_size": 4,
        "urgency": "normal",
        "preferred_window": "morning",
    }
    assert sorted(draft["stripped_sensitive_fields"]) == [
        "password",
        "ssn",
        "street_address",
    ]

    get_resp = client.get(f"/api/v1/connectivity/drafts/{draft['draft_id']}")
    assert get_resp.status_code == 200
    assert get_resp.json()["safe_fields"]["household_size"] == 4

    del_resp = client.delete(f"/api/v1/connectivity/drafts/{draft['draft_id']}")
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted"] is True

    missing_resp = client.get(f"/api/v1/connectivity/drafts/{draft['draft_id']}")
    assert missing_resp.status_code == 404


def test_idempotent_submission_commits_once_and_replays_without_duplication(
    client: TestClient,
) -> None:
    payload = {
        "operation_type": "inventory_distribute",
        "actor_id": "staff-alex",
        "payload": {"sku": "RICE-5LB", "qty": 2, "household_id": "hh-101"},
    }
    headers = {"Idempotency-Key": "idem-dist-001"}

    first = client.post("/api/v1/connectivity/submissions", json=payload, headers=headers)
    assert first.status_code == 201
    first_body = first.json()
    assert first_body["replayed"] is False
    assert first_body["record"]["state"] == "saved"
    assert first_body["record"]["server_committed"] is True
    assert first_body["record"]["inventory_authoritative"] is True
    assert first_body["record"]["result"]["commit_seq"] == 1
    assert low_connectivity_service.commit_counter == 1

    # Replay with exact same key and payload must NOT duplicate commit
    replay = client.post("/api/v1/connectivity/submissions", json=payload, headers=headers)
    assert replay.status_code == 200
    replay_body = replay.json()
    assert replay_body["replayed"] is True
    assert replay_body["record"]["submission_id"] == first_body["record"]["submission_id"]
    assert replay_body["record"]["result"]["commit_seq"] == 1
    assert low_connectivity_service.commit_counter == 1


def test_timeout_failure_then_safe_retry_recovers_without_duplicate(
    client: TestClient,
) -> None:
    headers = {"Idempotency-Key": "idem-retry-002"}
    base_payload = {
        "operation_type": "intake_submit",
        "actor_id": "staff-alex",
        "payload": {"household_id": "hh-202", "category": "produce"},
    }

    # First attempt times out -> explicit FAILED state, NOT server_committed
    failed = client.post(
        "/api/v1/connectivity/submissions",
        json={**base_payload, "simulate_failure": "timeout"},
        headers=headers,
    )
    assert failed.status_code == 503
    failed_body = failed.json()
    assert failed_body["record"]["state"] == "failed"
    assert failed_body["record"]["server_committed"] is False
    assert failed_body["record"]["attempt_count"] == 1
    assert low_connectivity_service.commit_counter == 0

    # Retry with same Idempotency-Key succeeds and commits once
    retried = client.post(
        "/api/v1/connectivity/submissions",
        json=base_payload,
        headers=headers,
    )
    assert retried.status_code == 201
    retried_body = retried.json()
    assert retried_body["replayed"] is False
    assert retried_body["record"]["state"] == "saved"
    assert retried_body["record"]["server_committed"] is True
    assert retried_body["record"]["attempt_count"] == 2
    assert low_connectivity_service.commit_counter == 1


def test_idempotency_key_conflict_rejected_with_409(client: TestClient) -> None:
    headers = {"Idempotency-Key": "idem-conflict-003"}
    ok = client.post(
        "/api/v1/connectivity/submissions",
        json={
            "operation_type": "inventory_adjust",
            "actor_id": "staff-alex",
            "payload": {"sku": "BEANS-1LB", "delta": 5},
        },
        headers=headers,
    )
    assert ok.status_code == 201

    conflict = client.post(
        "/api/v1/connectivity/submissions",
        json={
            "operation_type": "inventory_adjust",
            "actor_id": "staff-alex",
            "payload": {"sku": "BEANS-1LB", "delta": 99},
        },
        headers=headers,
    )
    assert conflict.status_code == 409


def test_offline_mutation_queue_rejected_for_inventory_and_general_ops(
    client: TestClient,
) -> None:
    inv_resp = client.post(
        "/api/v1/connectivity/submissions",
        json={
            "idempotency_key": "idem-offline-inv",
            "operation_type": "inventory_distribute",
            "actor_id": "staff-alex",
            "payload": {"sku": "MILK-1G", "qty": 1},
            "offline_queued": True,
        },
    )
    assert inv_resp.status_code == 400
    assert "server-authoritative" in inv_resp.json()["detail"].lower()

    gen_resp = client.post(
        "/api/v1/connectivity/submissions",
        json={
            "idempotency_key": "idem-offline-gen",
            "operation_type": "intake_submit",
            "actor_id": "staff-alex",
            "payload": {"household_id": "hh-303"},
            "offline_queued": True,
        },
    )
    assert gen_resp.status_code == 400
    assert "offline mutation queues are disabled" in gen_resp.json()["detail"].lower()


def test_connectivity_ui_renders_guardrails_and_records(client: TestClient) -> None:
    client.post(
        "/api/v1/connectivity/submissions",
        json={
            "idempotency_key": "idem-ui-001",
            "operation_type": "inventory_receive",
            "actor_id": "staff-ui",
            "payload": {"sku": "OATS-2LB", "qty": 10},
        },
    )
    resp = client.get("/ui/connectivity")
    assert resp.status_code == 200
    assert "PR 1.17" in resp.text
    assert "Server-Authoritative Policy" in resp.text
    assert "idem-ui-001" in resp.text
    assert "SAVED" in resp.text
