"""Thread-safe in-process event bus decoupling core/scheduler from UI."""

from __future__ import annotations

import threading
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable


EventHandler = Callable[["Event"], None]


@dataclass(frozen=True, slots=True)
class Event:
    """Immutable event emitted by services, scheduler, or adapter."""

    name: str
    payload: dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class EventBus:
    """Simple synchronous publish-subscribe bus safe for worker threads."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._subscribers: dict[str, list[EventHandler]] = defaultdict(list)

    def subscribe(self, event_name: str, handler: EventHandler) -> Callable[[], None]:
        """Register handler for event_name ('*' receives all events) and return unsubscribe fn."""
        with self._lock:
            handlers = self._subscribers[event_name]
            if handler not in handlers:
                handlers.append(handler)

        def unsubscribe() -> None:
            with self._lock:
                current = self._subscribers.get(event_name)
                if current and handler in current:
                    current.remove(handler)

        return unsubscribe

    def publish(self, event_name: str, payload: dict[str, Any] | None = None) -> Event:
        """Emit an event to exact subscribers and wildcard '*' subscribers."""
        event = Event(name=event_name, payload=dict(payload or {}))
        with self._lock:
            targets = list(self._subscribers.get(event_name, ()))
            if event_name != "*":
                targets.extend(self._subscribers.get("*", ()))

        for handler in targets:
            handler(event)
        return event
