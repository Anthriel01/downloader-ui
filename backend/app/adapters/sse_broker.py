"""Fan-out of job/run changes to Server-Sent-Event subscribers. Thread-safe publish."""
from __future__ import annotations

import asyncio
import json
import threading
from dataclasses import dataclass

from ..domain import Job, Run


@dataclass(frozen=True)
class Event:
    name: str  # "job" | "run"
    data: str  # JSON

    def encode(self) -> str:
        return f"event: {self.name}\ndata: {self.data}\n\n"


class Subscription:
    def __init__(self, broker: "SseEventBroker", loop: asyncio.AbstractEventLoop, maxsize: int) -> None:
        self._broker = broker
        self.loop = loop
        self.queue: asyncio.Queue[Event] = asyncio.Queue(maxsize=maxsize)
        self.overflowed = False

    def _put(self, ev: Event) -> None:
        try:
            self.queue.put_nowait(ev)
        except asyncio.QueueFull:
            self.overflowed = True  # slow client; it will be dropped and reconnect

    async def next(self, timeout: float) -> tuple[str, str] | None:
        try:
            ev = await asyncio.wait_for(self.queue.get(), timeout=timeout)
        except (asyncio.TimeoutError, TimeoutError):
            return None
        return ev.name, ev.data

    def close(self) -> None:
        self._broker.unsubscribe(self)


class SseEventBroker:
    """Implements ``EventPublisher`` and ``RunEventPublisher``."""

    def __init__(self, maxsize: int = 2000) -> None:
        self._subs: set[Subscription] = set()
        self._lock = threading.Lock()
        self._maxsize = maxsize

    def subscribe(self) -> Subscription:
        sub = Subscription(self, asyncio.get_running_loop(), self._maxsize)
        with self._lock:
            self._subs.add(sub)
        return sub

    def unsubscribe(self, sub: Subscription) -> None:
        with self._lock:
            self._subs.discard(sub)

    @property
    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subs)

    def _broadcast(self, ev: Event) -> None:
        with self._lock:
            subs = list(self._subs)
        for sub in subs:
            if sub.loop.is_closed():
                self.unsubscribe(sub)
                continue
            try:
                sub.loop.call_soon_threadsafe(sub._put, ev)
            except RuntimeError:
                self.unsubscribe(sub)

    def publish(self, job: Job) -> None:
        self._broadcast(Event("job", json.dumps(job.to_public(), ensure_ascii=False)))

    def publish_removed(self, job_ids: list[str]) -> None:
        if job_ids:
            self._broadcast(Event("removed", json.dumps({"kind": "job", "ids": job_ids})))

    def publish_run_removed(self, run_id: str) -> None:
        self._broadcast(Event("removed", json.dumps({"kind": "run", "ids": [run_id]})))

    def publish_run(self, run: Run) -> None:
        self._broadcast(Event("run", json.dumps(run.to_public(), ensure_ascii=False)))


def encode_snapshot(name: str, payload: dict) -> str:
    return Event(name, json.dumps(payload, ensure_ascii=False)).encode()
