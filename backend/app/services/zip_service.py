"""Build zip archives of downloaded files."""
from __future__ import annotations

import tempfile
import zipfile
from pathlib import Path

from ..domain import NotFound
from ..shared.filenames import sanitize_component
from .job_service import JobService

# Media is already compressed; storing is much faster and loses nothing.
_STORE_EXT = {".mp4", ".mkv", ".webm", ".mov", ".m4a", ".mp3", ".opus", ".ogg", ".aac", ".flac",
              ".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".heic", ".zip"}


class ZipService:
    def __init__(self, jobs: JobService, temp_dir: Path | None = None) -> None:
        self._jobs = jobs
        self._temp_dir = temp_dir

    def _job_label(self, job_id: str) -> str:
        job = self._jobs.get(job_id)
        return sanitize_component(f"{job.title or job.platform or 'job'} [{job.id[:8]}]", max_len=80)

    def build(self, job_ids: list[str]) -> tuple[Path, str]:
        """Return ``(temp_zip_path, suggested_download_name)``. Caller deletes the temp file."""
        if not job_ids:
            raise NotFound("No jobs given")
        entries: list[tuple[Path, str]] = []
        multi = len(job_ids) > 1
        for job_id in job_ids:
            files = self._jobs.job_files(job_id)
            label = self._job_label(job_id)
            used: set[str] = set()
            for f in files:
                name = f.name
                n = 2
                while name.lower() in used:
                    name = f"{f.stem} ({n}){f.suffix}"
                    n += 1
                used.add(name.lower())
                entries.append((f, f"{label}/{name}" if multi else name))
        if not entries:
            raise NotFound("No downloaded files to zip")
        if self._temp_dir:
            self._temp_dir.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(suffix=".zip", dir=self._temp_dir)
        import os

        os.close(fd)
        with zipfile.ZipFile(tmp, "w", allowZip64=True) as zf:
            for path, arc in entries:
                method = zipfile.ZIP_STORED if path.suffix.lower() in _STORE_EXT else zipfile.ZIP_DEFLATED
                zf.write(path, arc, compress_type=method)
        name = (self._job_label(job_ids[0]) if not multi else f"downloads-{len(job_ids)}-jobs") + ".zip"
        return Path(tmp), name
