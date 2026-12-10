"""``MediaFileLookup`` over the job repository: finished job item -> file on disk."""
from __future__ import annotations

from pathlib import Path

from ..domain import ItemStatus, LocalMedia
from ..ports import JobRepository
from ..shared.filenames import is_within


class JobItemFileLookup:
    def __init__(self, repo: JobRepository) -> None:
        self._repo = repo

    def find(self, job_id: str, item_id: str) -> LocalMedia | None:
        job = self._repo.get(job_id)
        item = job.item(item_id) if job else None
        if job is None or item is None or item.status != ItemStatus.DONE or not item.file_path:
            return None
        path = Path(item.file_path)
        # same rule as the file endpoint: only files inside the job's own output folder
        if not job.output_dir or not is_within(path, Path(job.output_dir)) or not path.is_file():
            return None
        title = item.title or job.title
        if title and len(job.items) > 1 and item.title is None:
            title = f"{title} {item.index}"
        return LocalMedia(path=str(path.resolve()), kind=item.kind, title=title, duration_s=item.duration_s)
