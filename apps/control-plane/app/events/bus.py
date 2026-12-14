"""In-process reliable event bus with idempotency, retries, and dead-letter queue."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4


class EventStatus(StrEnum):
    PENDING = "pending"
    DELIVERED = "delivered"
    FAILED = "failed"
    DEAD_LETTER = "dead_letter"


@dataclass
class Event:
    topic: str
    payload: dict[str, Any]
    event_id: str = field(default_factory=lambda: str(uuid4()))
    idempotency_key: str | None = None
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))
    attempts: int = 0
    max_attempts: int = 3
    status: EventStatus = EventStatus.PENDING
    last_error: str | None = None


EventHandler = Callable[[Event], None]


class EventBus:
    """Reliable in-process event bus with deduplication, retries, and DLQ."""

    def __init__(self, default_max_attempts: int = 3) -> None:
        if default_max_attempts < 1:
            raise ValueError("default_max_attempts must be >= 1")
        self._default_max_attempts = default_max_attempts
        self._subscribers: dict[str, list[EventHandler]] = {}
        self._pending: list[Event] = []
        self._delivered: list[Event] = []
        self._dead_letters: list[Event] = []
        self._seen_idempotency_keys: set[str] = set()

    def subscribe(self, topic: str, handler: EventHandler) -> None:
        """Register a handler for a topic (supports '*' wildcard)."""
        handlers = self._subscribers.setdefault(topic, [])
        if handler not in handlers:
            handlers.append(handler)

    def publish(
        self,
        topic: str,
        payload: dict[str, Any],
        *,
        idempotency_key: str | None = None,
        max_attempts: int | None = None,
    ) -> Event | None:
        """Enqueue an event, returning None if deduplicated by idempotency_key."""
        if idempotency_key is not None:
            if idempotency_key in self._seen_idempotency_keys:
                return None
            self._seen_idempotency_keys.add(idempotency_key)

        event = Event(
            topic=topic,
            payload=dict(payload),
            idempotency_key=idempotency_key,
            max_attempts=max_attempts or self._default_max_attempts,
        )
        self._pending.append(event)
        return event

    def _matching_handlers(self, topic: str) -> list[EventHandler]:
        handlers: list[EventHandler] = []
        handlers.extend(self._subscribers.get(topic, ()))
        if topic != "*":
            handlers.extend(self._subscribers.get("*", ()))
        return handlers

    def deliver_pending(self) -> dict[str, int]:
        """Attempt delivery of all pending events, moving exhausted ones to DLQ."""
        delivered_count = 0
        retried_count = 0
        dead_lettered_count = 0

        remaining: list[Event] = []
        for event in self._pending:
            handlers = self._matching_handlers(event.topic)
            event.attempts += 1
            try:
                for handler in handlers:
                    handler(event)
                event.status = EventStatus.DELIVERED
                event.last_error = None
                self._delivered.append(event)
                delivered_count += 1
            except Exception as exc:  # noqa: BLE001
                event.last_error = str(exc)
                if event.attempts >= event.max_attempts:
                    event.status = EventStatus.DEAD_LETTER
                    self._dead_letters.append(event)
                    dead_lettered_count += 1
                else:
                    event.status = EventStatus.FAILED
                    remaining.append(event)
                    retried_count += 1

        self._pending = remaining
        return {
            "delivered": delivered_count,
            "retried": retried_count,
            "dead_lettered": dead_lettered_count,
        }

    def replay_dead_letters(self, topic: str | None = None) -> int:
        """Move dead-lettered events back to pending for redelivery."""
        replayed = 0
        kept: list[Event] = []
        for event in self._dead_letters:
            if topic is None or event.topic == topic:
                event.status = EventStatus.PENDING
                event.attempts = 0
                event.last_error = None
                self._pending.append(event)
                replayed += 1
            else:
                kept.append(event)
        self._dead_letters = kept
        return replayed

    @property
    def pending_events(self) -> list[Event]:
        return list(self._pending)

    @property
    def delivered_events(self) -> list[Event]:
        return list(self._delivered)

    @property
    def dead_letters(self) -> list[Event]:
        return list(self._dead_letters)

    def get_metrics(self) -> dict[str, int]:
        return {
            "pending": len(self._pending),
            "delivered": len(self._delivered),
            "dead_letter": len(self._dead_letters),
            "topics": len(self._subscribers),
        }
