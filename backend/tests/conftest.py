"""Shared fakes. No test touches the network."""
from __future__ import annotations

import asyncio
import sys
import threading
import time
from pathlib import Path
from typing import Callable

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.adapters import InMemoryJobRepository, InMemoryRunRepository, InMemorySettingsStore, NullFileOpener  # noqa: E402
from app.config import Config  # noqa: E402
from app.container import Container, assemble  # noqa: E402
from app.domain import (  # noqa: E402
    DownloadOptions,
    DownloadResult,
    ExtractionError,
    MediaItem,
    MediaKind,
    OperationCancelled,
    ResolvedItem,
    ResolvedSource,
    ResolveOptions,
    Settings,
)
from app.services import ExtensionRegistry, ExtractorRegistry  # noqa: E402


class FakeExtractor:
    """Configurable in-process extractor.

    ``items``: list of kinds to resolve to; ``fail_resolve``: exception to raise;
    ``fail_items``: indexes whose download fails; ``slow``: seconds per item (cancellable).
    """

    def __init__(self, name: str = "fake", items: list[MediaKind] | None = None,
                 fail_resolve: Exception | None = None, fail_items: set[int] | None = None,
                 slow: float = 0.0, supports: Callable[[str], bool] | None = None,
                 platform: str = "fakesite") -> None:
        self.name = name
        self.items = items if items is not None else [MediaKind.VIDEO]
        self.fail_resolve = fail_resolve
        self.fail_items = fail_items or set()
        self.slow = slow
        self._supports = supports or (lambda u: True)
        self.platform = platform
        self.resolve_calls = 0
        self.download_calls = 0
        self.started = threading.Event()

    def supports(self, url: str) -> bool:
        return self._supports(url)

    def resolve(self, url: str, opts: ResolveOptions, cancelled=lambda: False) -> ResolvedSource:
        self.resolve_calls += 1
        if self.fail_resolve:
            raise self.fail_resolve
        return ResolvedSource(
            platform=self.platform, title=f"Title of {url}", uploader="someone",
            thumbnail="https://cdn.example/thumb.jpg",
            items=[ResolvedItem(kind=k, index=i + 1, title=f"item {i + 1}",
                                thumbnail=f"https://cdn.example/{i}.jpg", source={"n": i + 1})
                   for i, k in enumerate(self.items)],
        )

    def download(self, item: MediaItem, dest: Path, progress_cb, opts: DownloadOptions) -> DownloadResult:
        self.download_calls += 1
        self.started.set()
        n = item.source["n"]
        total = 1000
        steps = 10
        for s in range(1, steps + 1):
            progress_cb.update(s * total // steps, total, 5000.0, 1.0)
            if self.slow:
                end = time.monotonic() + self.slow / steps
                while time.monotonic() < end:
                    if progress_cb.cancelled():
                        raise OperationCancelled()
                    time.sleep(0.005)
        if n in self.fail_items:
            raise ExtractionError("Login required: this content needs a signed-in account.", code="login_required")
        ext = {"video": "mp4", "image": "jpg", "audio": "mp3"}[item.kind.value]
        dest.mkdir(parents=True, exist_ok=True)
        path = dest / f"file {n}.{ext}"
        path.write_bytes(b"x" * (100 + n))
        return DownloadResult(path=str(path), size_bytes=100 + n, width=640, height=360)


class FakeThumbFetcher:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def fetch(self, url: str, referer: str | None = None) -> tuple[bytes, str]:
        self.calls.append(url)
        return b"\xff\xd8\xff fake jpeg", "image/jpeg"


class FakeProber:
    """``MediaProber`` without network. ``error``: exception to raise; ``info``: ProbeInfo to return."""

    def __init__(self, info=None, error: Exception | None = None) -> None:
        from app.domain import ProbeInfo
        self.info = info or ProbeInfo(title="Clip source", uploader="someone", platform="youtube",
                                      duration_s=60.0, thumbnail="https://i.ytimg.com/vi/x/hq.jpg", has_video=True)
        self.error = error
        self.calls: list[tuple[str, str, str]] = []

    def probe(self, url: str, *, cookies_browser: str = "", cookies_file: str = ""):
        self.calls.append((url, cookies_browser, cookies_file))
        if self.error:
            raise self.error
        return self.info


def make_container(tmp_path: Path, extractors: list | None = None, extensions: list | None = None,
                   concurrency: int = 2, prober=None) -> Container:
    cfg = Config(data_dir=tmp_path / "data", download_dir=tmp_path / "downloads", repository="memory",
                 allowed_hosts=("127.0.0.1", "localhost", "testserver"))
    settings = InMemorySettingsStore(Settings(download_dir=str(tmp_path / "downloads"), concurrency=concurrency))
    reg = ExtractorRegistry(extractors if extractors is not None else [FakeExtractor()])
    ext_reg = ExtensionRegistry(extensions or [])
    c = assemble(cfg, settings=settings, jobs_repo=InMemoryJobRepository(), runs_repo=InMemoryRunRepository(),
                 extractors=reg, opener=NullFileOpener(), extensions=ext_reg,
                 thumbnail_fetcher=FakeThumbFetcher(), progress_interval=0.0, prober=prober or FakeProber())
    c.heartbeat_s = 0.05
    return c


async def wait_until(pred: Callable[[], bool], timeout: float = 5.0) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition not met in time")


def wait_sync(pred: Callable[[], bool], timeout: float = 5.0) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return
        time.sleep(0.01)
    raise AssertionError("condition not met in time")


@pytest.fixture
def tmp(tmp_path: Path) -> Path:
    return tmp_path
