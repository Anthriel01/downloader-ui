"""Thumbnail policy + proxy.

Instagram / TikTok / Facebook / Threads CDNs send ``Cross-Origin-Resource-Policy: same-origin``
and short-lived signed URLs, so ``<img src=cdn-url>`` breaks in the browser. For those
platforms the public ``thumbnail`` field is rewritten to a backend URL
(``/api/jobs/{id}/thumbnail`` or ``/api/jobs/{id}/items/{item_id}/thumbnail``) and the
backend fetches + caches the image. Other platforms (YouTube, Vimeo, ...) keep the direct URL.
"""
from __future__ import annotations

import hashlib
import mimetypes
import threading
from pathlib import Path

from ..domain import ItemStatus, Job, MediaItem, MediaKind, NotFound
from ..ports import ThumbnailFetcher

PROXY_PLATFORMS = {"instagram", "tiktok", "facebook", "threads", "pinterest", "vk", "douyin"}
_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".bmp"}


def needs_proxy(platform: str | None) -> bool:
    p = (platform or "").lower()
    return any(p.startswith(x) for x in PROXY_PLATFORMS)


def job_thumbnail_url(job: Job) -> str | None:
    if not job.thumbnail_source:
        return None
    return f"/api/jobs/{job.id}/thumbnail" if needs_proxy(job.platform) else job.thumbnail_source


def item_thumbnail_url(job: Job, item: MediaItem) -> str | None:
    if not item.thumbnail_source:
        return None
    return f"/api/jobs/{job.id}/items/{item.id}/thumbnail" if needs_proxy(job.platform) else item.thumbnail_source


class ThumbnailService:
    def __init__(self, fetcher: ThumbnailFetcher, cache_dir: Path) -> None:
        self._fetcher = fetcher
        self._cache_dir = cache_dir
        self._lock = threading.Lock()

    def get(self, job: Job, item: MediaItem | None) -> tuple[Path, str]:
        """Return ``(path, media_type)`` of a local copy of the thumbnail."""
        # A downloaded image is its own best thumbnail.
        if item is not None and item.kind == MediaKind.IMAGE and item.status == ItemStatus.DONE and item.file_path:
            p = Path(item.file_path)
            if p.is_file() and p.suffix.lower() in _IMAGE_EXT:
                return p, mimetypes.guess_type(p.name)[0] or "image/jpeg"
        source = (item.thumbnail_source if item is not None else None) or job.thumbnail_source
        if not source:
            raise NotFound("No thumbnail")
        key = hashlib.sha1(source.encode("utf-8")).hexdigest()
        with self._lock:
            for cached in self._cache_dir.glob(key + ".*"):
                return cached, mimetypes.guess_type(cached.name)[0] or "image/jpeg"
        body, ctype = self._fetcher.fetch(source, referer=job.url)
        ext = mimetypes.guess_extension((ctype or "image/jpeg").split(";")[0].strip()) or ".jpg"
        if ext == ".jpe":
            ext = ".jpg"
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        path = self._cache_dir / f"{key}{ext}"
        with self._lock:
            path.write_bytes(body)
        return path, (ctype or "image/jpeg").split(";")[0]
