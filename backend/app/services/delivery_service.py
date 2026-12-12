"""A phone saved a file: mark it, and drop the PC copy unless the user keeps both."""
from __future__ import annotations

from ..domain import Job
from ..ports import SettingsStore
from .job_service import JobService


class DeliveryService:
    def __init__(self, jobs: JobService, settings: SettingsStore) -> None:
        self._jobs = jobs
        self._settings = settings

    def delivered(self, job_id: str, item_id: str) -> Job:
        keep = self._settings.get().keep_after_delivery
        return self._jobs.mark_delivered(job_id, item_id, remove_file=not keep)
