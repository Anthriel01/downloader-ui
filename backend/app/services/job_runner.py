"""Processes ONE job synchronously (runs inside a worker thread).

queued -> resolving -> downloading (-> processing while merging) -> done | failed | cancelled
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from pathlib import Path
from typing import Callable

from ..domain import (
    DownloadOptions,
    ExtractionError,
    ItemStatus,
    Job,
    JobStatus,
    MediaItem,
    MediaKind,
    OperationCancelled,
    Quality,
    ResolveOptions,
    Settings,
)
from ..domain.errors import humanize
from ..ports import SettingsStore
from .extractor_registry import ExtractorRegistry
from ..shared.filenames import sanitize_component
from .thumbnails import item_thumbnail_url, job_thumbnail_url

log = logging.getLogger(__name__)

Commit = Callable[[Job, bool], bool]
"""commit(job, force) -> False once the job was cancelled (caller must stop)."""


class _ItemProgress:
    """ProgressCallback implementation bound to one item of one job."""

    def __init__(self, job: Job, item: MediaItem, commit: Commit, cancel: threading.Event,
                 min_interval: float = 0.3) -> None:
        self._job, self._item, self._commit, self._cancel = job, item, commit, cancel
        self._min_interval = min_interval
        self._last = 0.0

    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def update(self, downloaded: int | None, total: int | None,
               speed_bps: float | None = None, eta_s: float | None = None) -> None:
        if self._cancel.is_set():
            raise OperationCancelled()
        if total and downloaded is not None and total > 0:
            self._item.progress = min(99.0, downloaded * 100.0 / total)
            if not self._item.size_bytes or self._item.size_bytes < total:
                self._item.size_bytes = int(total)
        self._job.speed_bps = float(speed_bps) if speed_bps else None
        self._job.eta_s = float(eta_s) if eta_s is not None else None
        self._job.recompute_progress()
        now = time.monotonic()
        if now - self._last >= self._min_interval:
            self._last = now
            if not self._commit(self._job, False):
                raise OperationCancelled()

    def processing(self) -> None:
        if self._cancel.is_set():
            raise OperationCancelled()
        self._item.progress = max(self._item.progress, 99.0)
        self._job.status = JobStatus.PROCESSING
        self._job.speed_bps = None
        self._job.eta_s = None
        self._job.recompute_progress()
        if not self._commit(self._job, True):
            raise OperationCancelled()


class JobRunner:
    def __init__(self, registry: ExtractorRegistry, settings_store: SettingsStore,
                 progress_interval: float = 0.3) -> None:
        self._registry = registry
        self._settings = settings_store
        self._interval = progress_interval

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _output_dir(settings: Settings, job: Job) -> Path:
        root = Path(settings.download_dir).expanduser()
        if not settings.save_to_subfolders:
            return root
        folder = root / sanitize_component(job.platform or "other", max_len=40)
        if len(job.items) > 1:
            label = sanitize_component(job.title or "post", max_len=60)
            folder = folder / sanitize_component(f"{label} [{job.id[:8]}]", max_len=72)
        return folder

    # ------------------------------------------------------------------ main
    def run(self, job: Job, cancel: threading.Event, commit: Commit) -> None:
        try:
            self._run(job, cancel, commit)
        except OperationCancelled:
            return
        except Exception as exc:  # never let a bug kill the worker
            log.exception("job %s crashed", job.id)
            if not cancel.is_set():
                job.finish(JobStatus.FAILED, humanize(str(exc)))
                commit(job, True)

    def _run(self, job: Job, cancel: threading.Event, commit: Commit) -> None:
        settings = self._settings.get()
        job.status = JobStatus.RESOLVING
        job.error = None
        if not commit(job, True):
            return

        ropts = ResolveOptions(quality=job.quality, cookies_browser=settings.cookies_browser,
                               cookies_file=settings.cookies_file)
        try:
            extractor, source = self._registry.resolve(job.url, ropts, cancel.is_set)
        except ExtractionError as exc:
            if cancel.is_set():
                return
            job.finish(JobStatus.FAILED, str(exc))
            commit(job, True)
            return
        if cancel.is_set():
            return

        job.extractor = extractor.name
        job.platform = source.platform or job.platform
        job.title = source.title
        job.uploader = source.uploader
        job.thumbnail_source = source.thumbnail or next((i.thumbnail for i in source.items if i.thumbnail), None)
        job.thumbnail = job_thumbnail_url(job)
        # Retry: keep slides that are already downloaded (same index + kind, file still on disk).
        previous = {i.index: i for i in job.items
                    if i.status == ItemStatus.DONE and i.file_path and Path(i.file_path).is_file()}
        job.items = []
        for r in source.items:
            old = previous.get(r.index)
            if old is not None and old.kind in (r.kind, MediaKind.AUDIO):
                job.items.append(old)
                continue
            kind = MediaKind.AUDIO if (job.quality == Quality.AUDIO and r.kind == MediaKind.VIDEO) else r.kind
            item = MediaItem(id=uuid.uuid4().hex[:12], kind=kind, index=r.index, title=r.title,
                             width=r.width, height=r.height, duration_s=r.duration_s, size_bytes=r.size_bytes,
                             source=dict(r.source), thumbnail_source=r.thumbnail)
            item.thumbnail = item_thumbnail_url(job, item)
            job.items.append(item)

        out_dir = self._output_dir(settings, job)
        out_dir.mkdir(parents=True, exist_ok=True)
        job.output_dir = str(out_dir)
        job.status = JobStatus.DOWNLOADING
        if not commit(job, True):
            return

        dopts = DownloadOptions(quality=job.quality, filename_template=settings.filename_template,
                                cookies_browser=settings.cookies_browser, cookies_file=settings.cookies_file,
                                page_url=job.url, smallest_formats=job.data_saver)
        for item in job.items:
            if cancel.is_set():
                return
            if item.status == ItemStatus.DONE:  # kept from a previous attempt
                continue
            if job.quality == Quality.AUDIO and item.kind == MediaKind.IMAGE:
                item.status = ItemStatus.SKIPPED
                item.error = "Audio-only quality: image skipped"
                continue
            item.status = ItemStatus.DOWNLOADING
            job.status = JobStatus.DOWNLOADING
            if not commit(job, True):
                return
            progress = _ItemProgress(job, item, commit, cancel, self._interval)
            try:
                result = extractor.download(item, out_dir, progress, dopts)
            except OperationCancelled:
                return
            except Exception as exc:
                if cancel.is_set():
                    return
                item.status = ItemStatus.FAILED
                item.error = str(exc) if isinstance(exc, ExtractionError) else humanize(str(exc))
                job.recompute_progress()
                log.info("item %s of job %s failed: %s", item.index, job.id, exc)
                if not commit(job, True):
                    return
                continue
            if cancel.is_set():
                return
            path = Path(result.path)
            item.file_path = str(path)
            item.filename = path.name
            try:
                item.size_bytes = path.stat().st_size
            except OSError:
                item.size_bytes = result.size_bytes
            item.width = result.width or item.width
            item.height = result.height or item.height
            item.duration_s = result.duration_s or item.duration_s
            item.status = ItemStatus.DONE
            item.progress = 100.0
            item.error = None
            job.speed_bps = None
            job.eta_s = None
            job.recompute_progress()
            if not commit(job, True):
                return

        if cancel.is_set():
            return
        job.status = JobStatus.PROCESSING
        if not commit(job, True):
            return
        downloadable = [i for i in job.items if i.status != ItemStatus.SKIPPED]
        ok = [i for i in downloadable if i.status == ItemStatus.DONE]
        if downloadable and not ok:
            errors = {i.error for i in downloadable if i.error}
            msg = errors.pop() if len(errors) == 1 else (
                f"All {len(downloadable)} items failed" + (f": {sorted(errors)[0]}" if errors else ""))
            job.finish(JobStatus.FAILED, msg)
        elif not downloadable:
            job.finish(JobStatus.FAILED, "Nothing to download for the selected quality")
        else:
            job.progress = 100.0
            job.finish(JobStatus.DONE)
        commit(job, True)
