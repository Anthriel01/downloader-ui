"""Runs extensions in background threads and tracks them as ``Run`` records."""
from __future__ import annotations

import logging
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from ..domain import Artifact, Conflict, NotFound, OperationCancelled, Run, RunStatus
from ..domain.errors import DownloaderError
from ..ports import FileOpener, RunEventPublisher, RunRepository, SettingsStore
from .extension_registry import ExtensionRegistry
from ..shared.filenames import is_within

log = logging.getLogger(__name__)

INTERRUPTED = "Interrupted: the app was closed while this run was in progress."


class _Context:
    """The ``ctx`` handed to ``Extension.run``."""

    def __init__(self, service: "ExtensionRunService", run: Run, cancel: threading.Event) -> None:
        self._svc, self._run, self._cancel = service, run, cancel
        self._last = 0.0

    def log(self, msg: str) -> None:
        line = str(msg)
        with self._svc._lock:
            self._run.append_log(line)
            self._run.message = line[:300]
        self._flush(force=False)

    def progress(self, pct: float) -> None:
        with self._svc._lock:
            self._run.progress = max(0.0, min(100.0, float(pct)))
        self._flush(force=False)

    def add_artifact(self, path: Path | str) -> None:
        p = Path(path).resolve()
        with self._svc._lock:
            for a in self._run.artifacts:
                if Path(a.path) == p:
                    a.size_bytes = p.stat().st_size if p.is_file() else 0
                    break
            else:
                self._run.artifacts.append(Artifact(index=len(self._run.artifacts), name=p.name,
                                                    size_bytes=p.stat().st_size if p.is_file() else 0,
                                                    path=str(p)))
        self._flush(force=True)

    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def _flush(self, force: bool) -> None:
        now = time.monotonic()
        if force or now - self._last >= 0.3:
            self._last = now
            self._svc._commit(self._run, self._cancel)


class ExtensionRunService:
    def __init__(self, registry: ExtensionRegistry, repo: RunRepository, publisher: RunEventPublisher,
                 settings: SettingsStore, opener: FileOpener) -> None:
        self._registry = registry
        self._repo = repo
        self._publisher = publisher
        self._settings = settings
        self._opener = opener
        self._lock = threading.RLock()
        self._tokens: dict[str, threading.Event] = {}
        self._threads: dict[str, threading.Thread] = {}

    # ------------------------------------------------------------------ queries
    def manifests(self):
        return self._registry.manifests()

    def list(self) -> list[Run]:
        return self._repo.list()

    def get(self, run_id: str) -> Run:
        run = self._repo.get(run_id)
        if run is None:
            raise NotFound("Run not found")
        return run

    # ------------------------------------------------------------------ commands
    def start(self, ext_id: str, params: dict[str, Any], *, background: bool = True) -> Run:
        ext = self._registry.get(ext_id)
        clean = ext.manifest.validate_params(params)  # ValueError -> 422
        check = getattr(ext, "validate_params", None)  # optional cross-field rules, also ValueError -> 422
        if callable(check):
            clean = check(clean)
        run = Run(id=uuid.uuid4().hex, ext_id=ext_id, params=clean,
                  output_dir=str(Path(self._settings.get().download_dir).expanduser()))
        # Optional extension hook: runs with the same key must not overlap (e.g. same output folder).
        key_fn = getattr(ext, "conflict_key", None)
        with self._lock:
            key = key_fn(clean) if callable(key_fn) else None
            if key is not None:
                for other in self._repo.list():
                    if other.ext_id == ext_id and not other.is_terminal and key_fn(other.params) == key:
                        raise Conflict("Another run is already using this output; wait for it or cancel it.")
            self._repo.add(run)
        self._publisher.publish_run(run)
        cancel = threading.Event()
        with self._lock:
            self._tokens[run.id] = cancel
        if background:
            t = threading.Thread(target=self._execute, args=(run.id, cancel), name=f"ext-{ext_id}", daemon=True)
            with self._lock:
                self._threads[run.id] = t
            t.start()
        else:
            self._execute(run.id, cancel)
        return self.get(run.id)

    def cancel(self, run_id: str) -> Run:
        with self._lock:
            run = self.get(run_id)
            if run.is_terminal:
                return run
            token = self._tokens.get(run_id)
            if token:
                token.set()
            run.append_log("Cancelled by user")
            run.finish(RunStatus.CANCELLED)
            self._repo.update(run)
        self._publisher.publish_run(run)
        return run

    def delete(self, run_id: str) -> None:
        with self._lock:
            run = self.get(run_id)
            if not run.is_terminal:
                token = self._tokens.get(run_id)
                if token:
                    token.set()
            self._repo.delete(run_id)
        self._publisher.publish_run_removed(run_id)

    def recover_interrupted(self) -> int:
        n = 0
        for run in self._repo.list():
            if not run.is_terminal:
                run.finish(RunStatus.FAILED, INTERRUPTED)
                self._repo.update(run)
                n += 1
        return n

    def wait(self, run_id: str, timeout: float | None = None) -> None:
        t = self._threads.get(run_id)
        if t:
            t.join(timeout)

    # ------------------------------------------------------------------ files
    def artifact(self, run_id: str, index: int) -> Path:
        run = self.get(run_id)
        art = next((a for a in run.artifacts if a.index == index), None)
        if art is None:
            raise NotFound("Artifact not found")
        p = Path(art.path)
        if not run.output_dir or not is_within(p, Path(run.output_dir)) or not p.is_file():
            raise NotFound("Artifact file not found")
        return p.resolve()

    def open_folder(self, run_id: str) -> None:
        run = self.get(run_id)
        if run.artifacts:
            try:
                target = self.artifact(run_id, run.artifacts[0].index).parent
            except NotFound:
                target = None
        else:
            target = None
        if target is None:
            out = (run.result or {}).get("output_dir") if isinstance(run.result, dict) else None
            cand = Path(out) if out else None
            if cand and run.output_dir and is_within(cand, Path(run.output_dir)) and cand.is_dir():
                target = cand
        if target is None:
            raise NotFound("Nothing to open yet")
        self._opener.reveal(target)

    # ------------------------------------------------------------------ execution
    def _commit(self, run: Run, cancel: threading.Event) -> bool:
        with self._lock:
            if cancel.is_set() or self._repo.get(run.id) is None:
                return False
            self._repo.update(run)
        self._publisher.publish_run(run)
        return True

    def _execute(self, run_id: str, cancel: threading.Event) -> None:
        try:
            run = self.get(run_id)
        except NotFound:
            return
        ext = self._registry.get(run.ext_id)
        ctx = _Context(self, run, cancel)
        with self._lock:
            run.status = RunStatus.RUNNING
        self._commit(run, cancel)
        try:
            result = ext.run(dict(run.params), ctx)
        except OperationCancelled:
            return
        except Exception as exc:
            if cancel.is_set():
                return
            msg = str(exc) if isinstance(exc, (DownloaderError, ValueError)) else f"Unexpected error: {exc}"
            if not isinstance(exc, (DownloaderError, ValueError)):
                log.exception("extension %s crashed", run.ext_id)
            with self._lock:
                run.append_log(f"Error: {msg}")
                run.message = msg[:300]
                run.finish(RunStatus.FAILED, msg)
            self._commit(run, cancel)
            return
        finally:
            with self._lock:
                self._tokens.pop(run_id, None)
        if cancel.is_set():
            return
        with self._lock:
            run.result = result if isinstance(result, dict) else {"value": result}
            run.progress = 100.0
            run.finish(RunStatus.DONE)
        self._commit(run, cancel)


__all__ = ["ExtensionRunService", "Conflict"]
