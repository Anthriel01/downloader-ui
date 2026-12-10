"""Ports: small typing.Protocol interfaces the services depend on (ISP / DIP).

Adapters implement them; services never import adapters.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Protocol, runtime_checkable

from ..domain import (
    DownloadOptions,
    DownloadResult,
    ExtensionManifest,
    Job,
    MediaItem,
    ResolvedSource,
    ResolveOptions,
    Run,
    Settings,
)


@runtime_checkable
class ProgressCallback(Protocol):
    """Handed to ``Extractor.download``. ``update`` raises ``OperationCancelled`` once the
    job is cancelled, so an extractor that reports progress stops automatically."""

    def update(self, downloaded: int | None, total: int | None,
               speed_bps: float | None = None, eta_s: float | None = None) -> None: ...

    def processing(self) -> None:
        """Download finished, post-processing (merge/convert) started."""

    def cancelled(self) -> bool: ...


@runtime_checkable
class Extractor(Protocol):
    name: str

    def supports(self, url: str) -> bool: ...

    def resolve(self, url: str, opts: ResolveOptions,
                cancelled: Callable[[], bool] = lambda: False) -> ResolvedSource: ...

    def download(self, item: MediaItem, dest: Path, progress_cb: ProgressCallback,
                 opts: DownloadOptions) -> DownloadResult: ...


class JobRepository(Protocol):
    def add(self, job: Job) -> None: ...
    def get(self, job_id: str) -> Job | None: ...
    def list(self) -> list[Job]: ...  # newest first
    def update(self, job: Job) -> None: ...
    def delete(self, job_id: str) -> None: ...


class RunRepository(Protocol):
    def add(self, run: Run) -> None: ...
    def get(self, run_id: str) -> Run | None: ...
    def list(self) -> list[Run]: ...  # newest first
    def update(self, run: Run) -> None: ...
    def delete(self, run_id: str) -> None: ...


class EventPublisher(Protocol):
    def publish(self, job: Job) -> None: ...


class RunEventPublisher(Protocol):
    def publish_run(self, run: Run) -> None: ...


class EventSubscription(Protocol):
    overflowed: bool

    async def next(self, timeout: float) -> tuple[str, str] | None:
        """``(event_name, json_payload)`` or None if nothing arrived within ``timeout``."""

    def close(self) -> None: ...


class EventSource(Protocol):
    def subscribe(self) -> EventSubscription:
        """Must be called from the event loop that will consume the subscription."""


class SettingsStore(Protocol):
    def get(self) -> Settings: ...
    def save(self, settings: Settings) -> None: ...


class FileOpener(Protocol):
    def reveal(self, path: Path) -> None:
        """Open the OS file browser at ``path`` (select it if it is a file)."""


class Clock(Protocol):
    def now_iso(self) -> str: ...


class ThumbnailFetcher(Protocol):
    def fetch(self, url: str, referer: str | None = None) -> tuple[bytes, str]:
        """Return ``(body, content_type)``; raise on failure."""


class RunContext(Protocol):
    def log(self, msg: str) -> None: ...
    def progress(self, pct: float) -> None: ...
    def add_artifact(self, path: Path | str) -> None: ...
    def cancelled(self) -> bool: ...


@runtime_checkable
class Extension(Protocol):
    @property
    def manifest(self) -> ExtensionManifest: ...

    def run(self, params: dict[str, Any], ctx: RunContext) -> dict[str, Any]: ...

    # Optional: ``conflict_key(params) -> str | None``. Active runs of the same extension with an
    # equal key are refused (HTTP 409), e.g. two speech-dataset runs into one output folder.


__all__ = [
    "Clock", "EventPublisher", "EventSource", "EventSubscription", "Extension", "Extractor", "FileOpener", "JobRepository", "ProgressCallback",
    "RunContext", "RunEventPublisher", "RunRepository", "SettingsStore", "ThumbnailFetcher",
]
