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
    LinkCost,
    LocalMedia,
    MediaInfo,
    MediaItem,
    PeerPath,
    ProbeInfo,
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
    def publish_removed(self, job_ids: list[str]) -> None:
        """Tell every open client (PC browser, phone) that these jobs are gone."""


class RunEventPublisher(Protocol):
    def publish_run(self, run: Run) -> None: ...
    def publish_run_removed(self, run_id: str) -> None: ...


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


class MediaFileLookup(Protocol):
    def find(self, job_id: str, item_id: str) -> LocalMedia | None:
        """The finished file of a job item, or None (unknown, not done, or the file is gone)."""


class MediaProber(Protocol):
    def probe(self, url: str, *, cookies_browser: str = "", cookies_file: str = "") -> ProbeInfo:
        """Read title/duration/... of one media link without downloading. Raises ExtractionError."""


class MediaCutter(Protocol):
    def inspect(self, path: Path) -> MediaInfo: ...

    def cut(self, src: Path, dst: Path, start: float, end: float, *, precise: bool, audio_only: bool,
            on_progress: Callable[[float], None], cancelled: Callable[[], bool]) -> None:
        """Write ``src[start:end]`` to ``dst`` (format from its suffix). ``on_progress`` gets 0..1.
        Raises OperationCancelled (partial ``dst`` removed) or DownloaderError."""


class SectionDownloader(Protocol):
    def download_section(self, url: str, start: float, end: float, dest_dir: Path, *, precise: bool,
                         has_video: bool | None, cookies_browser: str, cookies_file: str,
                         on_progress: Callable[[float], None], cancelled: Callable[[], bool]) -> Path:
        """Download only ``start..end`` of ``url`` into ``dest_dir``; returns the file. Raises ExtractionError."""

    def download_full(self, url: str, dest_dir: Path, *, has_video: bool | None, cookies_browser: str,
                      cookies_file: str, on_progress: Callable[[float], None],
                      cancelled: Callable[[], bool]) -> Path:
        """Fallback: the whole media (best quality, mp4 preferred) into ``dest_dir``."""


class NetworkCostProbe(Protocol):
    def cost(self) -> LinkCost:
        """Cost of this PC's internet link right now (cached by the adapter; never raises)."""


class PeerPathProbe(Protocol):
    def path_to(self, address: str) -> tuple[PeerPath, str | None]:
        """How bytes travel to the VPN peer at ``address``: ``(path, relay_region)``. Never raises."""


class VpnController(Protocol):
    def is_up(self) -> bool: ...

    def up(self) -> None:
        """Connect; raises DownloaderError with a readable message on failure."""

    def down(self) -> None: ...

    def addresses(self) -> list[str]:
        """This device's VPN addresses (IPv4 first), empty while disconnected."""

    def dns_name(self) -> str | None: ...


class AccessCodeStore(Protocol):
    def get(self) -> str:
        """The phone pairing code, created on first use."""

    def rotate(self) -> str: ...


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
    # Optional: ``validate_params(params) -> params``. Called after the manifest checks for rules that
    # span fields; raising ValueError refuses the run (HTTP 422).


__all__ = [
    "AccessCodeStore", "Clock", "EventPublisher", "EventSource", "EventSubscription", "Extension", "Extractor", "FileOpener",
    "JobRepository", "MediaCutter", "MediaFileLookup", "MediaProber", "NetworkCostProbe", "PeerPathProbe", "ProgressCallback", "RunContext",
    "RunEventPublisher", "RunRepository", "SectionDownloader", "SettingsStore", "ThumbnailFetcher", "VpnController",
]
