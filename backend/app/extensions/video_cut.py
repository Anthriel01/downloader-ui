"""Extension: "Video cut" - cut a start..end clip out of a finished download or out of a link.

* Item source (``job_id`` + ``item_id``): ffmpeg on the local file. The original is never touched.
* Link source (``url``): only that section is downloaded (yt-dlp download ranges). If that fails,
  the whole media is downloaded to a temp folder and trimmed locally, then the temp folder is removed.

``precise`` re-encodes (H.264/AAC mp4, audio-only stays audio: AAC .m4a or .mp3) and cuts on the exact
frame. ``fast`` copies streams: no quality loss and much faster, but the clip starts at the keyframe at
or before ``start`` (often up to a few seconds early) and its length may differ slightly.

Output: ``<download_dir>/clips/<title> [mm.ss-mm.ss].<ext>`` (a free name: `` (2)`` etc. if taken).
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Any

from ..domain import (
    ExtensionField,
    ExtensionManifest,
    ExtractionError,
    MediaKind,
    OperationCancelled,
    check_clip_range,
    clip_tag,
    format_ts,
)
from ..domain.errors import DownloaderError
from ..ports import MediaCutter, MediaFileLookup, MediaProber, RunContext, SectionDownloader, SettingsStore
from ..shared.filenames import MAX_PATH, remove_path, sanitize_component, unique_path
from ..shared.urls import require_http_url

# A ranged download that failed for one of these reasons will not work as a full download either.
_NO_FALLBACK = {"login_required", "private", "geo_blocked", "unsupported", "not_found", "rate_limited",
                "cookies_unreadable", "no_media", "playlist", "disk_full", "permission", "path_too_long"}


class VideoCutExtension:
    _MANIFEST = ExtensionManifest(
        id="video-cut",
        name="Video cut",
        description="Cut a clip (start to end) out of a downloaded video/audio, or out of a link without "
                    "downloading the whole video. Saved to <download folder>/clips/.",
        fields=(
            ExtensionField(name="job_id", label="Job", type="text",
                           help="Downloaded item to cut: job id (together with item id). Leave empty when using a link."),
            ExtensionField(name="item_id", label="Item", type="text",
                           help="Downloaded item to cut: item id (together with job id)."),
            ExtensionField(name="url", label="Link", type="url",
                           help="Or a video link: only the chosen section is downloaded.",
                           placeholder="https://www.youtube.com/watch?v=..."),
            ExtensionField(name="start", label="Start", type="number", required=True, min=0, integer=False,
                           help="Seconds from the beginning, e.g. 75.5"),
            ExtensionField(name="end", label="End", type="number", required=True, min=0, integer=False,
                           help="Seconds from the beginning; must be after Start."),
            ExtensionField(name="mode", label="Mode", type="select", default="precise",
                           options=("precise", "fast"),
                           help="precise: exact frames, re-encoded to H.264/AAC MP4. fast: no re-encode, "
                                "starts at the nearest keyframe before Start (can be a few seconds early)."),
        ),
    )

    def __init__(self, settings: SettingsStore, lookup: MediaFileLookup, prober: MediaProber,
                 downloader: SectionDownloader, cutter: MediaCutter) -> None:
        self._settings = settings
        self._lookup = lookup
        self._prober = prober
        self._downloader = downloader
        self._cutter = cutter

    @property
    def manifest(self) -> ExtensionManifest:
        return self._MANIFEST

    # ------------------------------------------------------------------ validation (HTTP 422)
    def validate_params(self, params: dict[str, Any]) -> dict[str, Any]:
        job_id = (params.get("job_id") or "").strip() or None
        item_id = (params.get("item_id") or "").strip() or None
        url = (params.get("url") or "").strip() or None
        start, end = params.get("start"), params.get("end")
        if url and (job_id or item_id):
            raise ValueError("Choose one source: a downloaded item or a link, not both")
        if not url and not (job_id or item_id):
            raise ValueError("Choose a source: a downloaded item (job_id + item_id) or a link (url)")
        if not url and not (job_id and item_id):
            raise ValueError("job_id and item_id must be given together")
        end = check_clip_range(start, end, None)
        if url:
            url = require_http_url(url)
        else:
            media = self._lookup.find(job_id, item_id)
            if media is None:
                raise ValueError("This download was not found or its file is missing (deleted, moved, or not finished).")
            if media.kind == MediaKind.IMAGE:
                raise ValueError("Only video or audio can be cut, this item is an image.")
            duration = media.duration_s
            if duration is None:
                try:
                    duration = self._cutter.inspect(Path(media.path)).duration_s
                except DownloaderError:
                    duration = None
            end = check_clip_range(start, end, duration)
        return {"job_id": job_id, "item_id": item_id, "url": url, "start": float(start), "end": float(end),
                "mode": params.get("mode") or "precise"}

    # ------------------------------------------------------------------ run
    def run(self, params: dict[str, Any], ctx: RunContext) -> dict[str, Any]:
        settings = self._settings.get()
        clips = Path(settings.download_dir).expanduser() / "clips"
        clips.mkdir(parents=True, exist_ok=True)
        start, end = float(params["start"]), float(params["end"])
        precise = (params.get("mode") or "precise") == "precise"
        ctx.progress(1)
        if params.get("url"):
            final, title, end = self._from_url(params["url"], start, end, precise, clips, settings, ctx)
            source = "url"
        else:
            final, title, end = self._from_item(params["job_id"], params["item_id"], start, end, precise, clips, ctx)
            source = "item"
        try:
            duration = self._cutter.inspect(final).duration_s
        except DownloaderError:
            duration = None
        ctx.add_artifact(final)
        ctx.log(f"Saved {final.name}")
        ctx.progress(100)
        return {"filename": final.name, "title": title,
                "duration_s": round(duration if duration else end - start, 3),
                "size_bytes": final.stat().st_size, "start": start, "end": end,
                "mode": "precise" if precise else "fast", "source": source}

    def _from_item(self, job_id: str, item_id: str, start: float, end: float, precise: bool, clips: Path,
                   ctx: RunContext) -> tuple[Path, str, float]:
        media = self._lookup.find(job_id, item_id)
        if media is None:
            raise DownloaderError("This download was not found or its file is missing (deleted, moved, or not finished).")
        src = Path(media.path)
        info = self._cutter.inspect(src)
        if not info.has_video and not info.has_audio:
            raise DownloaderError("This file has no video or audio to cut.")
        end = check_clip_range(start, end, info.duration_s)
        audio_only = not info.has_video
        ext = _output_ext(src.suffix, precise=precise, audio_only=audio_only)
        title = media.title or src.stem
        tmp = clips / f".cut-{uuid.uuid4().hex[:12]}{ext}"
        ctx.log(f"Cutting {format_ts(start)} - {format_ts(end)} ({'precise' if precise else 'fast'}) from {src.name}")
        try:
            self._cutter.cut(src, tmp, start, end, precise=precise, audio_only=audio_only,
                             on_progress=lambda f: ctx.progress(2 + 95 * f), cancelled=ctx.cancelled)
            if ctx.cancelled():
                raise OperationCancelled()
            return _commit(tmp, _target(clips, title, start, end, ext)), title, end
        finally:
            remove_path(tmp)  # no-op once committed

    def _from_url(self, url: str, start: float, end: float, precise: bool, clips: Path, settings,
                  ctx: RunContext) -> tuple[Path, str, float]:
        cookies = {"cookies_browser": settings.cookies_browser, "cookies_file": settings.cookies_file}
        ctx.log(f"Reading {url}")
        info = self._prober.probe(url, **cookies)
        if info.is_live:
            raise DownloaderError("Live streams cannot be cut. Wait until the stream has ended.")
        end = check_clip_range(start, end, info.duration_s)
        title = info.title or "clip"
        if ctx.cancelled():
            raise OperationCancelled()
        ctx.progress(3)
        work = clips / f".cut-{uuid.uuid4().hex[:12]}"
        work.mkdir(parents=True, exist_ok=True)
        mode = "precise" if precise else "fast"
        try:
            ctx.log(f"Downloading only {format_ts(start)} - {format_ts(end)} ({mode})")
            try:
                produced = self._downloader.download_section(
                    url, start, end, work, precise=precise, has_video=info.has_video, **cookies,
                    on_progress=lambda f: ctx.progress(3 + 94 * f), cancelled=ctx.cancelled)
            except ExtractionError as exc:
                if exc.code in _NO_FALLBACK or ctx.cancelled():
                    raise
                ctx.log(f"Section download failed ({exc}). Downloading the whole media and cutting it locally.")
                remove_path(work)
                work.mkdir(parents=True, exist_ok=True)
                full = self._downloader.download_full(
                    url, work, has_video=info.has_video, **cookies,
                    on_progress=lambda f: ctx.progress(3 + 67 * f), cancelled=ctx.cancelled)
                if ctx.cancelled():
                    raise OperationCancelled() from None
                media = self._cutter.inspect(full)
                end = check_clip_range(start, end, media.duration_s)
                audio_only = not media.has_video
                produced = work / f"clip{_output_ext(full.suffix, precise=precise, audio_only=audio_only)}"
                self._cutter.cut(full, produced, start, end, precise=precise, audio_only=audio_only,
                                 on_progress=lambda f: ctx.progress(70 + 27 * f), cancelled=ctx.cancelled)
            if ctx.cancelled():
                raise OperationCancelled()
            ext = produced.suffix.lower() or ".mp4"
            return _commit(produced, _target(clips, title, start, end, ext)), title, end
        finally:
            remove_path(work)


def _output_ext(src_suffix: str, *, precise: bool, audio_only: bool) -> str:
    suffix = (src_suffix or "").lower()
    if not precise:
        return suffix or (".m4a" if audio_only else ".mp4")
    if audio_only:
        return ".mp3" if suffix == ".mp3" else ".m4a"
    return ".mp4"


def _target(clips: Path, title: str, start: float, end: float, ext: str) -> Path:
    tag = clip_tag(start, end)
    budget = MAX_PATH - len(str(clips)) - 1 - len(tag) - 1 - len(ext) - 5  # 5: room for " (NN)"
    name = sanitize_component(title, fallback="clip", max_len=max(16, min(100, budget)))
    return clips / f"{name} {tag}{ext}"


def _commit(tmp: Path, desired: Path) -> Path:
    """Move ``tmp`` to a free name based on ``desired``; never replaces an existing file."""
    for _ in range(100):
        target = unique_path(desired)
        try:
            os.link(tmp, target)  # fails if target exists (also on POSIX, unlike rename)
        except FileExistsError:
            continue
        except OSError:  # no hard links on this file system
            if target.exists():
                continue
            os.replace(tmp, target)
            return target
        remove_path(tmp)
        return target
    raise DownloaderError("Could not find a free file name in the clips folder")
