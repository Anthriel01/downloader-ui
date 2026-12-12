"""yt-dlp (used as a library) - videos/audio on ~1800 sites, playlists, IG/TikTok video posts."""
from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Callable

import yt_dlp
from yt_dlp.utils import DownloadCancelled, DownloadError

from ..domain import (
    DownloadOptions,
    DownloadResult,
    ExtractionError,
    MediaItem,
    MediaKind,
    NoMediaFound,
    OperationCancelled,
    Quality,
    ResolvedItem,
    ResolvedSource,
    ResolveOptions,
)
from ..domain.errors import classify
from ..domain.models import DEFAULT_FILENAME_TEMPLATE
from ..ports import ProgressCallback
from ..shared.locks import TARGET_LOCKS
from ..shared.urls import has_single_video_param, media_identity

log = logging.getLogger(__name__)

IMAGE_EXT = {"jpg", "jpeg", "png", "webp", "gif", "avif", "heic", "bmp"}
# On these platforms an "audio only" result means a photo post (slideshow with music):
# let the next extractor (gallery-dl) fetch the pictures instead.
PHOTO_POST_PLATFORMS = {"tiktok", "instagram", "douyin"}
_NESTED_IE = re.compile(r"(tab|playlist|channel|user|album|series|season)", re.IGNORECASE)


class _Logger:
    """Silences yt-dlp's console output but keeps the last error for messages."""

    def __init__(self) -> None:
        self.last_error: str | None = None

    def debug(self, msg: str) -> None:
        log.debug("yt-dlp: %s", msg)

    info = debug

    def warning(self, msg: str) -> None:
        log.debug("yt-dlp warning: %s", msg)

    def error(self, msg: str) -> None:
        self.last_error = msg
        log.debug("yt-dlp error: %s", msg)


def _to_error(exc: BaseException, logger: _Logger | None = None) -> ExtractionError:
    raw = str(exc) or (logger.last_error if logger else "") or repr(exc)
    code, human = classify(raw)
    return ExtractionError(human, code=code)


def _format_for(quality: Quality) -> str:
    if quality == Quality.AUDIO:
        return "ba/b"
    h = quality.max_height
    if h:
        return f"bv*[height<={h}]+ba/b[height<={h}]/bv*+ba/b"
    return "bv*+ba/b"


def format_sort(smallest: bool) -> list[str]:
    """Normal: best resolution/fps. Data saver: same resolution cap, then 30 fps and the smallest file."""
    if smallest:
        return ["res", "fps:30", "+size", "+br", "ext:mp4:m4a"]
    return ["res", "fps", "ext:mp4:m4a"]


def _platform(info: dict[str, Any]) -> str | None:
    raw = info.get("extractor") or info.get("ie_key") or info.get("extractor_key") or ""
    raw = str(raw).split(":")[0].lower()
    for suffix in ("tab", "playlist", "user", "channel"):
        if raw.endswith(suffix) and len(raw) > len(suffix):
            raw = raw[: -len(suffix)]
    return raw or None


def _thumb(info: dict[str, Any]) -> str | None:
    if info.get("thumbnail"):
        return info["thumbnail"]
    thumbs = [t for t in (info.get("thumbnails") or []) if isinstance(t, dict) and t.get("url")]
    if not thumbs:
        if (info.get("ie_key") or "").lower() == "youtube" and info.get("id"):
            return f"https://i.ytimg.com/vi/{info['id']}/hqdefault.jpg"
        return None
    thumbs.sort(key=lambda t: (t.get("preference") or 0, t.get("width") or 0))
    return thumbs[-1]["url"]


def _kind(info: dict[str, Any]) -> MediaKind | None:
    """VIDEO/AUDIO/IMAGE for a fully extracted info dict; None if nothing usable."""
    if str(info.get("ext") or "").lower() in IMAGE_EXT and not info.get("formats"):
        return MediaKind.IMAGE
    fmts = info.get("formats") or ([info] if info.get("url") else [])
    if not fmts:
        return None
    if all(str(f.get("ext") or "").lower() in IMAGE_EXT for f in fmts):
        return MediaKind.IMAGE  # e.g. commons.wikimedia.org/wiki/File:Example.jpg
    if any((f.get("vcodec") or "unknown") != "none" for f in fmts):
        return MediaKind.VIDEO
    if any((f.get("acodec") or "unknown") != "none" for f in fmts):
        return MediaKind.AUDIO
    return MediaKind.VIDEO


def _num(v: Any) -> int | None:
    try:
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _float(v: Any) -> float | None:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def quality_template(template: str, quality: Quality, in_playlist: bool) -> str:
    """Put the resulting quality into the file name, so a "best" job never reuses an old 480p file
    (yt-dlp runs with overwrites=False and would otherwise return the existing file)."""
    if in_playlist and "%(id)s" not in template:
        template = template.replace(".%(ext)s", " %(id)s.%(ext)s")
    if "%(height" not in template and "[audio]" not in template:
        tag = " [audio]" if quality == Quality.AUDIO else " [%(height&{}p|src)s]"
        template = template.replace(".%(ext)s", tag + ".%(ext)s") if ".%(ext)s" in template else template + tag
    return template


def base_opts(cookies_browser: str, cookies_file: str, logger: _Logger,
              ffmpeg_location: str | None = None) -> dict[str, Any]:
    """Options shared by every in-process yt-dlp call (quiet, retries, cookies, ffmpeg)."""
    o: dict[str, Any] = {
        "quiet": True, "no_warnings": True, "noprogress": True, "logger": logger,
        "socket_timeout": 30, "retries": 5, "fragment_retries": 5, "extractor_retries": 2,
        "windowsfilenames": True, "noplaylist": False, "color": {"stdout": "never", "stderr": "never"},
    }
    if cookies_file and Path(cookies_file).is_file():
        o["cookiefile"] = cookies_file
    elif cookies_browser:
        o["cookiesfrombrowser"] = (cookies_browser, None, None, None)
    if ffmpeg_location:
        o["ffmpeg_location"] = ffmpeg_location
    return o


class YtDlpExtractor:
    name = "yt-dlp"

    def __init__(self, ffmpeg_location: str | None = None) -> None:
        self._ffmpeg = ffmpeg_location

    # ------------------------------------------------------------------ helpers
    def _base_opts(self, cookies_browser: str, cookies_file: str, logger: _Logger) -> dict[str, Any]:
        return base_opts(cookies_browser, cookies_file, logger, self._ffmpeg)

    def supports(self, url: str) -> bool:
        return url.lower().startswith(("http://", "https://"))

    # ------------------------------------------------------------------ resolve
    def resolve(self, url: str, opts: ResolveOptions,
                cancelled: Callable[[], bool] = lambda: False) -> ResolvedSource:
        logger = _Logger()
        ydl_opts = self._base_opts(opts.cookies_browser, opts.cookies_file, logger)
        ydl_opts.update({"skip_download": True, "extract_flat": "in_playlist", "playlistend": opts.max_items,
                         # watch?v=X&list=Y means "this video": only pure playlist/channel URLs expand
                         "noplaylist": has_single_video_param(url)})
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=False)
                if cancelled():
                    raise OperationCancelled()
                if not info:
                    raise NoMediaFound()
                items = self._collect(ydl, info, url, opts, cancelled, depth=0)
        except (DownloadError, yt_dlp.utils.ExtractorError) as exc:
            raise _to_error(exc, logger) from None
        platform = _platform(info)
        if not items:
            raise NoMediaFound()
        if (opts.quality != Quality.AUDIO and platform in PHOTO_POST_PLATFORMS
                and all(i.kind == MediaKind.AUDIO for i in items)):
            raise NoMediaFound("Only audio found (photo post?)")
        for n, it in enumerate(items, start=1):
            it.index = n
        return ResolvedSource(
            platform=platform,
            title=info.get("title") or info.get("playlist_title") or (items[0].title if items else None),
            uploader=info.get("uploader") or info.get("channel") or info.get("uploader_id"),
            thumbnail=_thumb(info) or next((i.thumbnail for i in items if i.thumbnail), None),
            items=items,
        )

    def _collect(self, ydl: Any, info: dict[str, Any], url: str, opts: ResolveOptions,
                 cancelled: Callable[[], bool], depth: int) -> list[ResolvedItem]:
        if info.get("_type") not in ("playlist", "multi_video"):
            kind = _kind(info)
            if kind is None:
                return []
            return [self._item(info, kind, {"url": info.get("webpage_url") or url})]
        parent_url = info.get("webpage_url") or url
        out: list[ResolvedItem] = []
        for pos, entry in enumerate(info.get("entries") or [], start=1):
            if cancelled():
                raise OperationCancelled()
            if len(out) >= opts.max_items:
                break
            if not entry:
                continue
            etype = entry.get("_type")
            if etype in ("url", "url_transparent") and entry.get("url"):
                if depth < 2 and _NESTED_IE.search(str(entry.get("ie_key") or "")):
                    try:
                        sub = ydl.extract_info(entry["url"], download=False)
                    except (DownloadError, yt_dlp.utils.ExtractorError):
                        continue
                    if sub:
                        out.extend(self._collect(ydl, sub, entry["url"], opts, cancelled, depth + 1))
                    continue
                kind = MediaKind.AUDIO if opts.quality == Quality.AUDIO else MediaKind.VIDEO
                out.append(self._item(entry, kind, {"url": entry["url"], "ie_key": entry.get("ie_key")}))
                continue
            if etype in ("playlist", "multi_video"):
                if depth < 2:
                    out.extend(self._collect(ydl, entry, parent_url, opts, cancelled, depth + 1))
                continue
            kind = _kind(entry)
            if kind is None:
                continue
            src: dict[str, Any] = {"url": parent_url, "playlist_index": pos}
            if entry.get("webpage_url") and entry.get("webpage_url") != parent_url:
                src = {"url": entry["webpage_url"]}
            out.append(self._item(entry, kind, src))
        return out[: opts.max_items]

    @staticmethod
    def _item(info: dict[str, Any], kind: MediaKind, source: dict[str, Any]) -> ResolvedItem:
        return ResolvedItem(
            kind=kind, index=0, title=info.get("title"), thumbnail=_thumb(info),
            width=_num(info.get("width")), height=_num(info.get("height")),
            duration_s=_float(info.get("duration")),
            size_bytes=_num(info.get("filesize") or info.get("filesize_approx")),
            source=source,
        )

    # ------------------------------------------------------------------ download
    def download(self, item: MediaItem, dest: Path, progress_cb: ProgressCallback,
                 opts: DownloadOptions) -> DownloadResult:
        src = item.source or {}
        url = src.get("url")
        if not url:
            raise ExtractionError("Missing source URL for this item")
        logger = _Logger()
        temp_files: set[str] = set()
        final_paths: list[str] = []
        state = {"cancelled": False}

        parts: dict[str, tuple[int, int]] = {}  # format -> (done, total); video+audio are separate downloads

        def hook(d: dict[str, Any]) -> None:
            try:
                if d.get("tmpfilename"):
                    temp_files.add(d["tmpfilename"])
                status = d.get("status")
                if status in ("downloading", "finished"):
                    info_d = d.get("info_dict") or {}
                    key = str(info_d.get("format_id") or d.get("filename") or "0")
                    done = _num(d.get("downloaded_bytes")) or 0
                    total = _num(d.get("total_bytes") or d.get("total_bytes_estimate")) or 0
                    if status == "finished":
                        total = total or done
                        done = total
                    parts[key] = (done, total)
                    rf = info_d.get("requested_formats") or []
                    sizes = [_num(f.get("filesize") or f.get("filesize_approx")) for f in rf]
                    if rf and all(sizes):
                        grand = sum(s for s in sizes if s)
                    else:
                        missing = max(0, len(rf) - len(parts))
                        grand = sum(t for _, t in parts.values()) + missing * total
                    sum_done = sum(dn for dn, _ in parts.values())
                    if status == "downloading":
                        progress_cb.update(sum_done, max(grand, sum_done) or None,
                                           _float(d.get("speed")), _float(d.get("eta")))
                if progress_cb.cancelled():
                    raise OperationCancelled()
            except OperationCancelled:
                state["cancelled"] = True
                raise DownloadCancelled("Cancelled") from None

        def pp_hook(d: dict[str, Any]) -> None:
            try:
                if d.get("status") == "started":
                    progress_cb.processing()
            except OperationCancelled:
                state["cancelled"] = True
                raise DownloadCancelled("Cancelled") from None

        template = (opts.filename_template or DEFAULT_FILENAME_TEMPLATE).strip()
        if "%(" not in template:
            template = DEFAULT_FILENAME_TEMPLATE
        template = quality_template(template, opts.quality, "playlist_index" in src)
        trim = max(40, min(150, 235 - len(str(dest))))
        o = self._base_opts(opts.cookies_browser, opts.cookies_file, logger)
        o.update({
            "format": _format_for(opts.quality),
            "format_sort": format_sort(opts.smallest_formats),
            "outtmpl": {"default": str(dest / template)},
            "trim_file_name": trim,
            "progress_hooks": [hook],
            "postprocessor_hooks": [pp_hook],
            "post_hooks": [final_paths.append],
            "noplaylist": "playlist_index" not in src,
            "overwrites": False, "continuedl": True,
            "concurrent_fragment_downloads": 4,
        })
        if "playlist_index" in src:
            o["playlist_items"] = str(src["playlist_index"])
        if opts.quality == Quality.AUDIO:
            o["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}]
        else:
            o["merge_output_format"] = "mp4"
        # Two jobs for the same video+quality+folder (youtu.be/X and watch?v=X, or the same link twice)
        # must not share one .part file: the second waits, then finds the finished file.
        lock_key = f"ytdlp|{media_identity(url)}|{src.get('playlist_index', '')}|{opts.quality.value}|{dest}"
        try:
            with TARGET_LOCKS.hold(lock_key, progress_cb.cancelled, OperationCancelled), \
                    yt_dlp.YoutubeDL(o) as ydl:
                info = ydl.extract_info(url, download=True)
        except DownloadCancelled:
            self._cleanup(temp_files)
            raise OperationCancelled() from None
        except (DownloadError, yt_dlp.utils.ExtractorError) as exc:
            if state["cancelled"] or progress_cb.cancelled():
                self._cleanup(temp_files)
                raise OperationCancelled() from None
            raise _to_error(exc, logger) from None
        if state["cancelled"] or progress_cb.cancelled():
            raise OperationCancelled()
        info = info or {}
        if info.get("_type") in ("playlist", "multi_video"):
            info = next((e for e in (info.get("entries") or []) if e), {})
        path = final_paths[-1] if final_paths else None
        if not path:
            reqs = info.get("requested_downloads") or []
            path = (reqs[0].get("filepath") if reqs else None) or info.get("filepath") or info.get("_filename")
        if not path or not Path(path).is_file():
            raise ExtractionError("Download finished but the output file was not found")
        return DownloadResult(path=str(Path(path).resolve()), size_bytes=Path(path).stat().st_size,
                              width=_num(info.get("width")), height=_num(info.get("height")),
                              duration_s=_float(info.get("duration")))

    @staticmethod
    def _cleanup(files: set[str]) -> None:
        for f in files:
            for p in (Path(f), Path(f + ".ytdl")):
                try:
                    if p.exists() and (p.suffix in (".part", ".ytdl") or ".part" in p.name):
                        p.unlink()
                except OSError:
                    pass
