"""Finds a finished download of the same media, so it is not fetched (and paid for) twice."""
from __future__ import annotations

from pathlib import Path

from ..domain import ItemStatus, Job, JobStatus, Quality
from ..ports import JobRepository
from ..shared.urls import media_identity


class DownloadHistory:
    def __init__(self, repo: JobRepository) -> None:
        self._repo = repo

    def find_done(self, url: str, quality: Quality) -> Job | None:
        key = media_identity(url)
        for job in self._repo.list():  # newest first
            if job.status != JobStatus.DONE or job.quality != quality or media_identity(job.url) != key:
                continue
            done = [i for i in job.items if i.status == ItemStatus.DONE]
            if done and all(i.file_path and Path(i.file_path).is_file() for i in done):
                return job
        return None
