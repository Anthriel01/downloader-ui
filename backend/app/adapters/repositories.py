"""Job / Run repositories: in-memory and SQLite.

Records are stored as JSON documents keyed by id (plus ``created_at`` for ordering). That
shape maps 1:1 onto a Supabase/Postgres table ``(id text pk, created_at timestamptz, data jsonb)``,
so a ``SupabaseJobRepository`` only has to implement the same five methods.
"""
from __future__ import annotations

import copy
import json
import sqlite3
import threading
from pathlib import Path
from typing import Callable, Generic, TypeVar

from ..domain import Job, Run

T = TypeVar("T", Job, Run)


class _InMemory(Generic[T]):
    def __init__(self) -> None:
        self._items: dict[str, T] = {}
        self._lock = threading.Lock()

    def add(self, obj: T) -> None:
        with self._lock:
            self._items[obj.id] = copy.deepcopy(obj)

    def get(self, obj_id: str) -> T | None:
        with self._lock:
            obj = self._items.get(obj_id)
            return copy.deepcopy(obj) if obj is not None else None

    def list(self) -> list[T]:
        with self._lock:
            items = [copy.deepcopy(o) for o in self._items.values()]
        # stable: newest first, insertion order breaks ties (later inserted first)
        indexed = list(enumerate(items))
        indexed.sort(key=lambda p: (p[1].created_at, p[0]), reverse=True)
        return [o for _, o in indexed]

    def update(self, obj: T) -> None:
        with self._lock:
            if obj.id in self._items:
                self._items[obj.id] = copy.deepcopy(obj)

    def delete(self, obj_id: str) -> None:
        with self._lock:
            self._items.pop(obj_id, None)


class InMemoryJobRepository(_InMemory[Job]):
    pass


class InMemoryRunRepository(_InMemory[Run]):
    pass


class _Sqlite(Generic[T]):
    table: str = ""

    def __init__(self, path: Path, from_record: Callable[[dict], T]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._from_record = from_record
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.execute(
            f"CREATE TABLE IF NOT EXISTS {self.table} ("
            " id TEXT PRIMARY KEY, created_at TEXT NOT NULL, seq INTEGER NOT NULL, data TEXT NOT NULL)"
        )
        self._conn.execute(f"CREATE INDEX IF NOT EXISTS ix_{self.table}_created ON {self.table}(created_at, seq)")

    def _dump(self, obj: T) -> str:
        return json.dumps(obj.to_record(), ensure_ascii=False)

    def add(self, obj: T) -> None:
        with self._lock:
            seq = self._conn.execute(f"SELECT COALESCE(MAX(seq), 0) + 1 FROM {self.table}").fetchone()[0]
            self._conn.execute(f"INSERT OR REPLACE INTO {self.table}(id, created_at, seq, data) VALUES (?,?,?,?)",
                               (obj.id, obj.created_at, seq, self._dump(obj)))

    def get(self, obj_id: str) -> T | None:
        with self._lock:
            row = self._conn.execute(f"SELECT data FROM {self.table} WHERE id=?", (obj_id,)).fetchone()
        return self._from_record(json.loads(row[0])) if row else None

    def list(self) -> list[T]:
        with self._lock:
            rows = self._conn.execute(f"SELECT data FROM {self.table} ORDER BY created_at DESC, seq DESC").fetchall()
        return [self._from_record(json.loads(r[0])) for r in rows]

    def update(self, obj: T) -> None:
        with self._lock:
            self._conn.execute(f"UPDATE {self.table} SET data=? WHERE id=?", (self._dump(obj), obj.id))

    def delete(self, obj_id: str) -> None:
        with self._lock:
            self._conn.execute(f"DELETE FROM {self.table} WHERE id=?", (obj_id,))

    def close(self) -> None:
        with self._lock:
            self._conn.close()


class SqliteJobRepository(_Sqlite[Job]):
    table = "jobs"

    def __init__(self, path: Path) -> None:
        super().__init__(path, Job.from_record)


class SqliteRunRepository(_Sqlite[Run]):
    table = "runs"

    def __init__(self, path: Path) -> None:
        super().__init__(path, Run.from_record)
