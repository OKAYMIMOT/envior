"""Unit tests for PR 1.13 — Event bus and reliable event delivery."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_BUS_PATH = (
    Path(__file__).resolve().parents[2] / "apps" / "control-plane" / "app" / "events" / "bus.py"
)
_SPEC = importlib.util.spec_from_file_location("event_bus_module", _BUS_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_MODULE = importlib.util.module_from_spec(_SPEC)
sys.modules["event_bus_module"] = _MODULE
_SPEC.loader.exec_module(_MODULE)

Event = _MODULE.Event
EventBus = _MODULE.EventBus
EventStatus = _MODULE.EventStatus


def test_publish_and_deliver_exact_and_wildcard_topics() -> None:
    bus = EventBus()
    received_exact: list[Event] = []
    received_all: list[Event] = []

    bus.subscribe("capability.registered", received_exact.append)
    bus.subscribe("*", received_all.append)

    event = bus.publish("capability.registered", {"capability_id": "cap-1"})
    assert event is not None
    assert event.status == EventStatus.PENDING

    summary = bus.deliver_pending()
    assert summary == {"delivered": 1, "retried": 0, "dead_lettered": 0}
    assert len(received_exact) == 1
    assert len(received_all) == 1
    assert event.status == EventStatus.DELIVERED
    assert bus.get_metrics()["delivered"] == 1


def test_idempotency_key_deduplicates_events() -> None:
    bus = EventBus()
    received: list[Event] = []
    bus.subscribe("build.completed", received.append)

    first = bus.publish("build.completed", {"id": 1}, idempotency_key="build-1")
    duplicate = bus.publish("build.completed", {"id": 1}, idempotency_key="build-1")

    assert first is not None
    assert duplicate is None

    bus.deliver_pending()
    assert len(received) == 1


def test_retry_then_succeed() -> None:
    bus = EventBus(default_max_attempts=3)
    attempts = {"count": 0}

    def flaky_handler(event: Event) -> None:
        attempts["count"] += 1
        if attempts["count"] < 2:
            raise RuntimeError("transient error")

    bus.subscribe("scan.requested", flaky_handler)
    event = bus.publish("scan.requested", {"repo": "envior"})
    assert event is not None

    first_pass = bus.deliver_pending()
    assert first_pass == {"delivered": 0, "retried": 1, "dead_lettered": 0}
    assert event.status == EventStatus.FAILED
    assert event.last_error == "transient error"

    second_pass = bus.deliver_pending()
    assert second_pass == {"delivered": 1, "retried": 0, "dead_lettered": 0}
    assert event.status == EventStatus.DELIVERED
    assert event.last_error is None


def test_dead_letter_and_replay() -> None:
    bus = EventBus(default_max_attempts=2)
    should_fail = {"value": True}
    delivered: list[str] = []

    def handler(event: Event) -> None:
        if should_fail["value"]:
            raise ValueError("permanent failure")
        delivered.append(event.event_id)

    bus.subscribe("deploy.triggered", handler)
    event = bus.publish("deploy.triggered", {"env": "staging"})
    assert event is not None

    bus.deliver_pending()
    assert bus.get_metrics()["pending"] == 1
    bus.deliver_pending()
    assert bus.get_metrics()["dead_letter"] == 1
    assert event.status == EventStatus.DEAD_LETTER

    should_fail["value"] = False
    replayed = bus.replay_dead_letters("deploy.triggered")
    assert replayed == 1
    assert bus.get_metrics()["dead_letter"] == 0

    bus.deliver_pending()
    assert delivered == [event.event_id]
    assert event.status == EventStatus.DELIVERED
