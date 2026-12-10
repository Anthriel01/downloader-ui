"""Process-wide keyed locks: two jobs that target the same output never write it at the same time."""
from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Callable, Iterator


class KeyedLocks:
    def __init__(self) -> None:
        self._guard = threading.Lock()
        self._locks: dict[str, list] = {}  # key -> [lock, users]

    @contextmanager
    def hold(self, key: str, cancelled: Callable[[], bool] = lambda: False,
             on_cancel: Callable[[], BaseException] | None = None) -> Iterator[None]:
        """Acquire ``key``; while waiting, poll ``cancelled`` and raise ``on_cancel()`` if set."""
        key = key.lower()
        with self._guard:
            entry = self._locks.setdefault(key, [threading.Lock(), 0])
            entry[1] += 1
        lock: threading.Lock = entry[0]
        try:
            while not lock.acquire(timeout=0.2):
                if cancelled():
                    raise (on_cancel() if on_cancel else RuntimeError("cancelled"))
            try:
                yield
            finally:
                lock.release()
        finally:
            with self._guard:
                entry[1] -= 1
                if entry[1] == 0:
                    self._locks.pop(key, None)


TARGET_LOCKS = KeyedLocks()
