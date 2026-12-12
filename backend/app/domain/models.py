"""Pure domain model: jobs, media items, settings. No I/O here."""
from __future__ import annotations

from dataclasses import dataclass, field, fields
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class JobStatus(str, Enum):
    QUEUED = "queued"
    RESOLVING = "resolving"
    DOWNLOADING = "downloading"
    PROCESSING = "processing"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def is_terminal(self) -> bool:
        return self in (JobStatus.DONE, JobStatus.FAILED, JobStatus.CANCELLED)


TERMINAL_JOB_STATUSES = frozenset({JobStatus.DONE, JobStatus.FAILED, JobStatus.CANCELLED})


class ItemStatus(str, Enum):
    PENDING = "pending"
    DOWNLOADING = "downloading"
    DONE = "done"
    FAILED = "failed"
    SKIPPED = "skipped"


class MediaKind(str, Enum):
    VIDEO = "video"
    IMAGE = "image"
    AUDIO = "audio"


class Quality(str, Enum):
    BEST = "best"
    P1080 = "1080p"
    P720 = "720p"
    P480 = "480p"
    AUDIO = "audio"

    @property
    def max_height(self) -> int | None:
        return {"1080p": 1080, "720p": 720, "480p": 480}.get(self.value)


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


@dataclass
class MediaItem:
    id: str
    kind: MediaKind
    index: int
    title: str | None = None
    thumbnail: str | None = None
    filename: str | None = None
    size_bytes: int | None = None
    width: int | None = None
    height: int | None = None
    duration_s: float | None = None
    status: ItemStatus = ItemStatus.PENDING
    progress: float = 0.0
    error: str | None = None
    delivered: bool = False  # a phone received the file (the PC copy may be gone)
    # --- internal (never exposed through the API) ---
    file_path: str | None = None
    source: dict[str, Any] = field(default_factory=dict)  # opaque, owned by the extractor
    thumbnail_source: str | None = None  # original remote thumbnail URL

    def download_url(self, job_id: str) -> str | None:
        if self.status == ItemStatus.DONE and self.file_path:
            return f"/api/jobs/{job_id}/items/{self.id}/file"
        return None

    def to_public(self, job_id: str) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind.value,
            "index": self.index,
            "title": self.title,
            "thumbnail": self.thumbnail,
            "filename": self.filename,
            "size_bytes": self.size_bytes,
            "width": self.width,
            "height": self.height,
            "duration_s": self.duration_s,
            "status": self.status.value,
            "progress": round(float(self.progress), 1),
            "error": self.error,
            "delivered": self.delivered,
            "download_url": self.download_url(job_id),
        }

    def to_record(self) -> dict[str, Any]:
        data = {f.name: getattr(self, f.name) for f in fields(self)}
        data["kind"] = self.kind.value
        data["status"] = self.status.value
        return data

    @classmethod
    def from_record(cls, data: dict[str, Any]) -> "MediaItem":
        known = {f.name for f in fields(cls)}
        clean = {k: v for k, v in data.items() if k in known}
        clean["kind"] = MediaKind(clean["kind"])
        clean["status"] = ItemStatus(clean.get("status", "pending"))
        return cls(**clean)


@dataclass
class Job:
    id: str
    batch_id: str
    url: str
    quality: Quality = Quality.BEST
    platform: str | None = None
    status: JobStatus = JobStatus.QUEUED
    title: str | None = None
    uploader: str | None = None
    thumbnail: str | None = None
    progress: float = 0.0
    speed_bps: float | None = None
    eta_s: float | None = None
    items: list[MediaItem] = field(default_factory=list)
    error: str | None = None
    extractor: str | None = None
    created_at: str = field(default_factory=utcnow_iso)
    finished_at: str | None = None
    data_saver: bool = False  # downloaded with the data saver (smallest formats, capped quality)
    # --- internal ---
    output_dir: str | None = None
    thumbnail_source: str | None = None

    @property
    def is_terminal(self) -> bool:
        return self.status.is_terminal

    def item(self, item_id: str) -> MediaItem | None:
        return next((i for i in self.items if i.id == item_id), None)

    def recompute_progress(self) -> None:
        if not self.items:
            return
        self.progress = sum(min(100.0, max(0.0, i.progress)) for i in self.items) / len(self.items)

    def finish(self, status: JobStatus, error: str | None = None) -> None:
        self.status = status
        self.error = error
        self.speed_bps = None
        self.eta_s = None
        self.finished_at = utcnow_iso()

    def reset_for_retry(self) -> None:
        self.status = JobStatus.QUEUED
        # Done items are kept (the runner reuses them if their file still exists); the rest is redone.
        self.items = [i for i in self.items if i.status == ItemStatus.DONE]
        self.error = None
        self.progress = 0.0
        self.speed_bps = None
        self.eta_s = None
        self.finished_at = None
        self.extractor = None

    def to_public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "batch_id": self.batch_id,
            "url": self.url,
            "platform": self.platform,
            "status": self.status.value,
            "quality": self.quality.value,
            "title": self.title,
            "uploader": self.uploader,
            "thumbnail": self.thumbnail,
            "progress": round(float(self.progress), 1),
            "speed_bps": self.speed_bps,
            "eta_s": self.eta_s,
            "items": [i.to_public(self.id) for i in self.items],
            "error": self.error,
            "extractor": self.extractor,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
            "data_saver": self.data_saver,
        }

    def to_record(self) -> dict[str, Any]:
        data = {f.name: getattr(self, f.name) for f in fields(self) if f.name != "items"}
        data["quality"] = self.quality.value
        data["status"] = self.status.value
        data["items"] = [i.to_record() for i in self.items]
        return data

    @classmethod
    def from_record(cls, data: dict[str, Any]) -> "Job":
        known = {f.name for f in fields(cls)}
        clean = {k: v for k, v in data.items() if k in known}
        clean["quality"] = Quality(clean.get("quality", "best"))
        clean["status"] = JobStatus(clean.get("status", "queued"))
        clean["items"] = [MediaItem.from_record(i) for i in clean.get("items", [])]
        return cls(**clean)


COOKIE_BROWSERS = ("", "chrome", "edge", "firefox", "brave")
DATA_SAVER_MODES = ("auto", "on", "off")
SAVER_QUALITIES = ("1080p", "720p", "480p", "audio")
DEFAULT_FILENAME_TEMPLATE = "%(title).80B [%(id)s].%(ext)s"


@dataclass
class Settings:
    download_dir: str
    concurrency: int = 2
    cookies_browser: str = ""
    cookies_file: str = ""
    filename_template: str = DEFAULT_FILENAME_TEMPLATE
    save_to_subfolders: bool = True
    # --- data saving (see domain/network.py) ---
    data_saver: str = "auto"          # auto | on | off
    saver_quality: str = "720p"       # quality cap while the saver is on: 1080p | 720p | 480p | audio
    confirm_above_mb: int = 100       # ask before a transfer bigger than this while the saver is on; 0 = never
    keep_after_delivery: bool = False  # keep the PC copy after the phone received a file

    def validate(self) -> "Settings":
        if not isinstance(self.concurrency, int) or not 1 <= self.concurrency <= 6:
            raise ValueError("concurrency must be an integer between 1 and 6")
        if self.cookies_browser not in COOKIE_BROWSERS:
            raise ValueError("cookies_browser must be one of: " + ", ".join(repr(b) for b in COOKIE_BROWSERS))
        if not str(self.download_dir).strip():
            raise ValueError("download_dir must not be empty")
        if self.data_saver not in DATA_SAVER_MODES:
            raise ValueError("data_saver must be one of: auto, on, off")
        if self.saver_quality not in SAVER_QUALITIES:
            raise ValueError("saver_quality must be one of: " + ", ".join(SAVER_QUALITIES))
        if not isinstance(self.confirm_above_mb, int) or not 0 <= self.confirm_above_mb <= 100_000:
            raise ValueError("confirm_above_mb must be a whole number between 0 and 100000")
        tpl = (self.filename_template or "").strip()
        if not tpl:
            self.filename_template = DEFAULT_FILENAME_TEMPLATE
        else:
            if "/" in tpl or "\\" in tpl or tpl.strip(" .") == "":
                raise ValueError("filename_template must be a plain file name (no folders)")
            if ":" in tpl:
                raise ValueError("filename_template must not contain ':' (not allowed in Windows file names)")
            if "%(ext)s" not in tpl:
                raise ValueError("filename_template must contain %(ext)s")
        return self

    def to_public(self) -> dict[str, Any]:
        return {
            "download_dir": self.download_dir,
            "concurrency": self.concurrency,
            "cookies_browser": self.cookies_browser,
            "cookies_file": self.cookies_file,
            "filename_template": self.filename_template,
            "save_to_subfolders": self.save_to_subfolders,
            "data_saver": self.data_saver,
            "saver_quality": self.saver_quality,
            "confirm_above_mb": self.confirm_above_mb,
            "keep_after_delivery": self.keep_after_delivery,
        }

    def merged(self, changes: dict[str, Any]) -> "Settings":
        data = self.to_public()
        data.update({k: v for k, v in changes.items() if k in data and v is not None})
        return Settings(**data).validate()


# ---------------------------------------------------------------- resolution value objects


@dataclass
class ResolvedItem:
    kind: MediaKind
    index: int
    title: str | None = None
    thumbnail: str | None = None
    width: int | None = None
    height: int | None = None
    duration_s: float | None = None
    size_bytes: int | None = None
    source: dict[str, Any] = field(default_factory=dict)


@dataclass
class ResolvedSource:
    platform: str | None
    title: str | None
    uploader: str | None
    thumbnail: str | None
    items: list[ResolvedItem]


@dataclass
class ResolveOptions:
    quality: Quality = Quality.BEST
    cookies_browser: str = ""
    cookies_file: str = ""
    max_items: int = 1000


@dataclass
class DownloadOptions:
    quality: Quality
    filename_template: str
    cookies_browser: str = ""
    cookies_file: str = ""
    page_url: str = ""
    smallest_formats: bool = False  # data saver: among equal resolutions pick the smallest file


@dataclass
class DownloadResult:
    path: str
    size_bytes: int | None = None
    width: int | None = None
    height: int | None = None
    duration_s: float | None = None
