"""Use cases for jobs: create / cancel / retry / delete, plus executing a job."""
from __future__ import annotations

import logging
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from ..domain import Conflict, ItemStatus, Job, JobStatus, NotFound, Quality
from ..ports import EventPublisher, FileOpener, JobRepository
from .download_worker import DownloadWorker
from ..shared.filenames import is_within
from .job_runner import JobRunner
from .link_parser import LinkParser, Rejected

if TYPE_CHECKING:
    from .download_history import DownloadHistory

log = logging.getLogger(__name__)

INTERRUPTED = "Interrupted: the app was closed while this job was running. Retry to start again."


@dataclass
class CreateResult:
    batch_id: str
    jobs: list[Job]
    rejected: list[Rejected] = field(default_factory=list)
    reused: list[Job] = field(default_factory=list)  # finished earlier, files still on disk: not downloaded again


class JobService:
    def __init__(self, repo: JobRepository, publisher: EventPublisher, runner: JobRunner,
                 parser: LinkParser, opener: FileOpener) -> None:
        self._repo = repo
        self._publisher = publisher
        self._runner = runner
        self._parser = parser
        self._opener = opener
        self._lock = threading.RLock()  # serialises state commits vs cancel/retry/delete
        self.worker: DownloadWorker | None = None

    def attach_worker(self, worker: DownloadWorker) -> None:
        self.worker = worker

    # ------------------------------------------------------------------ queries
    def list(self) -> list[Job]:
        return self._repo.list()

    def get(self, job_id: str) -> Job:
        job = self._repo.get(job_id)
        if job is None:
            raise NotFound("Job not found")
        return job

    # ------------------------------------------------------------------ commands
    def create_from_text(self, chunks: list[str], quality: Quality, *, data_saver: bool = False,
                         history: "DownloadHistory | None" = None) -> CreateResult:
        """``history``: when given, links already downloaded in this quality are reused, not fetched again."""
        parsed = self._parser.parse_many(chunks)
        batch_id = uuid.uuid4().hex
        jobs: list[Job] = []
        reused: list[Job] = []
        for url in parsed.urls:
            earlier = history.find_done(url, quality) if history else None
            if earlier is not None:
                reused.append(earlier)
                continue
            job = Job(id=uuid.uuid4().hex, batch_id=batch_id, url=url, quality=quality,
                      platform=guess_platform(url), data_saver=data_saver)
            self._repo.add(job)
            jobs.append(job)
            self._publisher.publish(job)
        for job in jobs:
            self._enqueue(job.id)
        return CreateResult(batch_id=batch_id, jobs=jobs, rejected=parsed.rejected, reused=reused)

    def cancel(self, job_id: str) -> Job:
        with self._lock:
            job = self.get(job_id)
            if job.is_terminal:
                return job
            if self.worker:
                self.worker.cancel(job_id)
            for item in job.items:
                if item.status in (ItemStatus.PENDING, ItemStatus.DOWNLOADING):
                    item.status = ItemStatus.SKIPPED
                    item.error = "Cancelled"
            job.finish(JobStatus.CANCELLED)
            self._repo.update(job)
        self._publisher.publish(job)
        return job

    def retry(self, job_id: str) -> Job:
        with self._lock:
            job = self.get(job_id)
            if not job.is_terminal:
                raise Conflict("Job is still running")
            job.reset_for_retry()
            self._repo.update(job)
        self._publisher.publish(job)
        self._enqueue(job.id)
        return job

    def delete(self, job_id: str) -> None:
        with self._lock:
            job = self.get(job_id)
            if not job.is_terminal and self.worker:
                self.worker.cancel(job_id)
            self._repo.delete(job_id)
        self._publisher.publish_removed([job_id])

    def clear_finished(self) -> int:
        gone: list[str] = []
        with self._lock:
            for job in self._repo.list():
                if job.is_terminal:
                    self._repo.delete(job.id)
                    gone.append(job.id)
        self._publisher.publish_removed(gone)
        return len(gone)

    def recover_interrupted(self) -> int:
        """Called once at startup: jobs that were mid-flight cannot be resumed."""
        n = 0
        for job in self._repo.list():
            if not job.is_terminal:
                for item in job.items:
                    if item.status in (ItemStatus.PENDING, ItemStatus.DOWNLOADING):
                        item.status = ItemStatus.FAILED
                        item.error = "Interrupted"
                job.finish(JobStatus.FAILED, INTERRUPTED)
                self._repo.update(job)
                n += 1
        return n

    # ------------------------------------------------------------------ files
    def item_file(self, job_id: str, item_id: str) -> Path:
        job = self.get(job_id)
        item = job.item(item_id)
        if item is None:
            raise NotFound("Item not found")
        if item.status != ItemStatus.DONE or not item.file_path:
            raise NotFound("File not ready")
        path = Path(item.file_path)
        if not job.output_dir or not is_within(path, Path(job.output_dir)) or not path.is_file():
            raise NotFound("File not found")
        return path.resolve()

    def mark_delivered(self, job_id: str, item_id: str, *, remove_file: bool) -> Job:
        """A phone saved this item. With ``remove_file`` the PC copy is deleted (no second copy kept)."""
        with self._lock:
            job = self.get(job_id)
            item = job.item(item_id)
            if item is None:
                raise NotFound("Item not found")
            if not item.delivered:
                if remove_file:
                    path = self.item_file(job_id, item_id)  # raises NotFound if it is not a served file
                    try:
                        path.unlink()
                    except OSError as exc:
                        log.warning("could not remove delivered file %s: %s", path.name, exc)
                    else:
                        item.file_path = None
                item.delivered = True
                self._repo.update(job)
        self._publisher.publish(job)
        return job

    def job_files(self, job_id: str) -> list[Path]:
        job = self.get(job_id)
        files = []
        for item in job.items:
            try:
                files.append(self.item_file(job.id, item.id))
            except NotFound:
                continue
        return files

    def open_folder(self, job_id: str) -> None:
        job = self.get(job_id)
        files = self.job_files(job_id)
        if files:
            target = files[0] if len(files) == 1 else files[0].parent
        elif job.output_dir and Path(job.output_dir).is_dir():
            target = Path(job.output_dir)
        else:
            raise NotFound("Nothing downloaded yet")
        self._opener.reveal(target)

    # ------------------------------------------------------------------ execution
    def _enqueue(self, job_id: str) -> None:
        if self.worker is None:
            raise RuntimeError("worker not attached")
        self.worker.submit(job_id)

    def execute(self, job_id: str, cancel: threading.Event) -> None:
        """Worker entry point (blocking, worker thread)."""
        with self._lock:
            job = self._repo.get(job_id)
            if job is None or cancel.is_set() or job.status != JobStatus.QUEUED:
                return

        def commit(j: Job, force: bool) -> bool:
            with self._lock:
                if cancel.is_set():
                    return False
                if self._repo.get(j.id) is None:  # deleted meanwhile
                    cancel.set()
                    return False
                self._repo.update(j)
            self._publisher.publish(j)
            return True

        self._runner.run(job, cancel, commit)


_PLATFORMS = {
    "youtube.com": "youtube", "youtu.be": "youtube", "instagram.com": "instagram", "tiktok.com": "tiktok",
    "twitter.com": "twitter", "x.com": "twitter", "facebook.com": "facebook", "fb.watch": "facebook",
    "vimeo.com": "vimeo", "reddit.com": "reddit", "redd.it": "reddit", "twitch.tv": "twitch",
    "soundcloud.com": "soundcloud", "dailymotion.com": "dailymotion", "pinterest.com": "pinterest",
    "threads.net": "threads", "threads.com": "threads", "bsky.app": "bluesky", "imgur.com": "imgur",
}


def guess_platform(url: str) -> str | None:
    from urllib.parse import urlparse

    host = (urlparse(url).hostname or "").lower()
    for domain, name in _PLATFORMS.items():
        if host == domain or host.endswith("." + domain):
            return name
    return None
