"""Unit tests for PR 21.7 — Audit integrity."""

from datetime import datetime, timezone
import pytest

from workers.security.audit_integrity import (
    GENESIS_HASH,
    AuditIntegrityError,
    AuditLog,
    PolicyDecision,
)


def test_record_captures_all_fields_and_chains_hashes() -> None:
    log = AuditLog()
    ts = datetime(2026, 12, 13, 12, 0, 0, tzinfo=timezone.utc)

    r1 = log.record(
        actor="agent:builder",
        action="deploy_service",
        inputs={"service": "api", "env": "prod"},
        outputs={"status": "deployed", "version": "1.2.3"},
        policy_decision=PolicyDecision.ALLOW,
        timestamp=ts,
    )
    r2 = log.record(
        actor="user:alice",
        action="delete_dataset",
        inputs={"dataset_id": "ds-99"},
        outputs={"deleted": False},
        policy_decision="deny",
    )

    assert r1.actor == "agent:builder"
    assert r1.action == "deploy_service"
    assert r1.inputs == {"service": "api", "env": "prod"}
    assert r1.outputs == {"status": "deployed", "version": "1.2.3"}
    assert r1.policy_decision == PolicyDecision.ALLOW
    assert r1.timestamp == ts
    assert r1.previous_hash == GENESIS_HASH

    assert r2.previous_hash == r1.record_hash
    assert r2.policy_decision == PolicyDecision.DENY
    assert log.verify_integrity() is True


def test_tampering_with_record_raises_audit_integrity_error() -> None:
    log = AuditLog()
    log.record(
        actor="agent:planner",
        action="approve_budget",
        inputs={"amount_usd": 50},
        outputs={"approved": True},
        policy_decision=PolicyDecision.REQUIRE_APPROVAL,
    )
    log.record(
        actor="user:admin",
        action="execute_transfer",
        inputs={"amount_usd": 50},
        outputs={"tx_id": "tx-1"},
        policy_decision=PolicyDecision.ALLOW,
    )

    # Tamper with first record's outputs
    log._records[0].outputs["approved"] = False
    with pytest.raises(AuditIntegrityError, match="Tampered audit record"):
        log.verify_integrity()


def test_broken_chain_raises_audit_integrity_error() -> None:
    log = AuditLog()
    log.record("actor1", "act1", {}, {}, PolicyDecision.ALLOW)
    log.record("actor2", "act2", {}, {}, PolicyDecision.ALLOW)

    log._records[1].previous_hash = "f" * 64
    with pytest.raises(AuditIntegrityError, match="Broken audit chain"):
        log.verify_integrity()


def test_invalid_actor_or_action_rejected() -> None:
    log = AuditLog()
    with pytest.raises(AuditIntegrityError, match="actor"):
        log.record("", "act", {}, {}, PolicyDecision.ALLOW)
    with pytest.raises(AuditIntegrityError, match="action"):
        log.record("actor", "   ", {}, {}, PolicyDecision.ALLOW)


def test_query_and_defensive_copy() -> None:
    log = AuditLog()
    payload = {"key": "initial"}
    r1 = log.record("alice", "read", payload, None, PolicyDecision.ALLOW)
    payload["key"] = "mutated_by_caller"

    assert r1.inputs == {"key": "initial"}
    assert r1.outputs == {}

    log.record("bob", "write", {}, {}, PolicyDecision.DENY)
    assert len(log.query(actor="alice")) == 1
    assert len(log.query(policy_decision=PolicyDecision.DENY)) == 1
    assert len(log.query(action="write")) == 1
