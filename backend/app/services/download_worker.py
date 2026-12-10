"""Bounded-concurrency job execution: asyncio schedules, threads do the blocking work."""
from __future__ import annotations

import asyncio
import logging
import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

log = logging.getLogger(__name__)

JobTask = Callable[[str, threading.Event], None]
"""task(job_id, cancel_event) - blocking; runs in a worker thread."""


class DownloadWorker:
    """FIFO queue of job ids, at most ``concurrency()`` running at once.

    ``concurrency`` is read every time a slot frees up, so changing it in Settings takes
    effect without restart. Cancelling a running job releases its slot immediately, even if
    the library call in the thread needs a moment to notice.
    """

    def __init__(self, task: JobTask, concurrency: Callable[[], int], max_threads: int = 24) -> None:
        self._task = task
        self._concurrency = concurrency
        self._pending: deque[str] = deque()
        self._running: dict[str, threading.Event] = {}
        self._tokens: dict[str, threading.Event] = {}
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._wakeup: asyncio.Event | None = None
        self._dispatcher: asyncio.Task | None = None
        self._executor = ThreadPoolExecutor(max_workers=max_threads, thread_name_prefix="dl")
        self._tasks: set[asyncio.Task] = set()

    # -------------------------------------------------------------- lifecycle
    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._wakeup = asyncio.Event()
        self._dispatcher = asyncio.create_task(self._dispatch_loop(), name="download-dispatcher")
        self._poke()

    async def stop(self) -> None:
        with self._lock:
            for ev in self._tokens.values():
                ev.set()
            self._pending.clear()
        if self._dispatcher:
            self._dispatcher.cancel()
            try:
                await self._dispatcher
            except asyncio.CancelledError:
                pass
        for t in list(self._tasks):
            t.cancel()
        self._executor.shutdown(wait=False, cancel_futures=True)

    # -------------------------------------------------------------- API (thread-safe)
    def submit(self, job_id: str) -> threading.Event:
        with self._lock:
            token = threading.Event()
            self._tokens[job_id] = token
            if job_id not in self._pending:
                self._pending.append(job_id)
        self._poke()
        return token

    def cancel(self, job_id: str) -> None:
        with self._lock:
            token = self._tokens.get(job_id)
            if token:
                token.set()
            try:
                self._pending.remove(job_id)
            except ValueError:
                pass
        self._poke()

    def token(self, job_id: str) -> threading.Event | None:
        with self._lock:
            return self._tokens.get(job_id)

    def is_active(self, job_id: str) -> bool:
        with self._lock:
            return job_id in self._pending or job_id in self._running

    @property
    def running_count(self) -> int:
        with self._lock:
            return len(self._running)

    # -------------------------------------------------------------- internals
    def _poke(self) -> None:
        loop, ev = self._loop, self._wakeup
        if loop is None or ev is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(ev.set)
        except RuntimeError:
            pass

    def _limit(self) -> int:
        try:
            return max(1, min(6, int(self._concurrency())))
        except Exception:
            return 1

    async def _dispatch_loop(self) -> None:
        assert self._wakeup is not None
        while True:
            await self._wakeup.wait()
            self._wakeup.clear()
            while True:
                with self._lock:
                    if not self._pending or len(self._running) >= self._limit():
                        break
                    job_id = self._pending.popleft()
                    token = self._tokens.setdefault(job_id, threading.Event())
                    if token.is_set():
                        continue
                    self._running[job_id] = token
                t = asyncio.create_task(self._run_one(job_id, token), name=f"job-{job_id}")
                self._tasks.add(t)
                t.add_done_callback(self._tasks.discard)

    async def _run_one(self, job_id: str, token: threading.Event) -> None:
        loop = asyncio.get_running_loop()
        fut = loop.run_in_executor(self._executor, self._safe_task, job_id, token)
        try:
            while not fut.done():
                if token.is_set():
                    break  # release the slot right away; the thread finishes on its own
                await asyncio.wait({fut}, timeout=0.25)
        finally:
            with self._lock:
                if self._running.get(job_id) is token:
                    del self._running[job_id]
                if fut.done() and self._tokens.get(job_id) is token:
                    del self._tokens[job_id]
            self._poke()

    def _safe_task(self, job_id: str, token: threading.Event) -> None:
        try:
            self._task(job_id, token)
        except Exception:
            log.exception("job task %s crashed", job_id)
