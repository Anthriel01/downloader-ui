"""gallery-dl (subprocess, JSON output) - image posts, carousels, TikTok photo slideshows.

Resolve: ``python -m gallery_dl -J <url>`` (dump metadata, resolve child extractors).
Download: each file URL is streamed with ``requests`` (real progress + cancellation). If the
CDN refuses a direct request, or the entry is delegated to ytdl, gallery-dl itself downloads
that single file (``--range N``) in a killable subprocess.
"""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import requests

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
    UnsupportedUrl,
)
from ..domain.errors import classify
from ..ports import Extractor, ProgressCallback
from ..shared.filenames import fit_path, sanitize_component
from ..shared.locks import TARGET_LOCKS
from .system import BROWSER_UA

log = logging.getLogger(__name__)

MSG_DIRECTORY, MSG_URL, MSG_QUEUE = 2, 3, 6
VIDEO_EXT = {"mp4", "webm", "mov", "mkv", "m4v", "m3u8", "flv"}
AUDIO_EXT = {"mp3", "m4a", "aac", "ogg", "opus", "wav", "flac"}

Runner = Callable[[list[str], Callable[[], bool], float], tuple[int, str, str]]


def _run_subprocess(args: list[str], cancelled: Callable[[], bool], timeout: float) -> tuple[int, str, str]:
    """Run ``python -m gallery_dl *args``; kill it when ``cancelled()`` or on timeout."""
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    proc = subprocess.Popen([sys.executable, "-m", "gallery_dl", *args], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, env=env, creationflags=flags)
    out_chunks: list[bytes] = []
    err_chunks: list[bytes] = []

    def pump(stream, sink):
        for chunk in iter(lambda: stream.read(65536), b""):
            sink.append(chunk)

    threads = [threading.Thread(target=pump, args=(proc.stdout, out_chunks), daemon=True),
               threading.Thread(target=pump, args=(proc.stderr, err_chunks), daemon=True)]
    for t in threads:
        t.start()
    deadline = time.monotonic() + timeout
    try:
        while proc.poll() is None:
            if cancelled():
                proc.kill()
                proc.wait(5)
                raise OperationCancelled()
            if time.monotonic() > deadline:
                proc.kill()
                proc.wait(5)
                raise ExtractionError("gallery-dl timed out", code="network")
            time.sleep(0.1)
    finally:
        for t in threads:
            t.join(2)
    return (proc.returncode, b"".join(out_chunks).decode("utf-8", "replace"),
            b"".join(err_chunks).decode("utf-8", "replace"))


def _first_str(d: dict[str, Any], *keys: str) -> str | None:
    for k in keys:
        v = d.get(k)
        if isinstance(v, dict):
            v = v.get("name") or v.get("nick") or v.get("username")
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def _error_from_text(text: str) -> ExtractionError:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    errs = [ln for ln in lines if "[error]" in ln.lower()] or lines
    raw = errs[-1] if errs else "gallery-dl failed"
    if "unsupported url" in raw.lower():
        return UnsupportedUrl()
    for marker in ("][error] ", "[error] "):
        if marker in raw:
            raw = raw.split(marker, 1)[1]
            break
    code, human = classify(raw)
    return ExtractionError(human, code=code)


# Posts that may mix photos and videos (carousels, slideshows). yt-dlp only sees the videos
# there, so a gallery-dl instance limited to these URLs is registered *before* yt-dlp.
MIXED_POST_PATTERN = (
    r"^https?://(?:[\w-]+\.)?instagram\.com/(?:[\w.]+/)?(?:p|reel|reels|tv)/[\w-]+"
    r"|^https?://(?:[\w-]+\.)?instagram\.com/stories/"
    r"|^https?://(?:[\w-]+\.)?tiktok\.com/@[\w.-]+/photo/\d+"
)


class GalleryDlExtractor:
    """``url_pattern`` limits which links this instance claims (so one class can serve as both the
    high-priority "mixed posts" extractor and the generic fallback). ``video_delegate`` is another
    Extractor (normally yt-dlp) used for video entries that gallery-dl hands to ytdl, and for
    audio-only quality, so quality settings still apply."""

    def __init__(self, runner: Runner | None = None, session: requests.Session | None = None,
                 resolve_timeout: float = 300.0, *, name: str = "gallery-dl", url_pattern: str | None = None,
                 exclude_pattern: str | None = None, video_delegate: Extractor | None = None) -> None:
        self._exclude = re.compile(exclude_pattern, re.IGNORECASE) if exclude_pattern else None
        self.name = name
        self._run = runner or _run_subprocess
        self._session = session or requests.Session()
        self._timeout = resolve_timeout
        self._pattern = re.compile(url_pattern, re.IGNORECASE) if url_pattern else None
        self._video = video_delegate

    def supports(self, url: str) -> bool:
        if not url.lower().startswith(("http://", "https://")):
            return False
        if self._exclude and self._exclude.search(url):
            return False
        return bool(self._pattern.search(url)) if self._pattern else True

    @staticmethod
    def _cookie_args(cookies_browser: str, cookies_file: str) -> list[str]:
        if cookies_file and Path(cookies_file).is_file():
            return ["--cookies", cookies_file]
        if cookies_browser:
            return ["--cookies-from-browser", cookies_browser]
        return []

    # ------------------------------------------------------------------ resolve
    def resolve(self, url: str, opts: ResolveOptions,
                cancelled: Callable[[], bool] = lambda: False) -> ResolvedSource:
        args = ["-J", "--range", f"1-{opts.max_items}", *self._cookie_args(opts.cookies_browser, opts.cookies_file),
                "--", url]
        code, out, err = self._run(args, cancelled, self._timeout)
        try:
            messages = json.loads(out) if out.strip() else []
        except ValueError:
            messages = []
        if not messages:
            if err.strip():
                raise _error_from_text(err)
            raise NoMediaFound()
        return self.parse_messages(url, messages)

    def parse_messages(self, url: str, messages: list[Any]) -> ResolvedSource:
        post: dict[str, Any] = {}
        files: list[tuple[str, dict[str, Any]]] = []
        error: str | None = None
        for msg in messages:
            if not isinstance(msg, list) or not msg:
                continue
            kind = msg[0]
            if kind == -1 and len(msg) > 1 and isinstance(msg[1], dict):
                error = f"{msg[1].get('error', '')}: {msg[1].get('message', '')}"
            elif kind == MSG_DIRECTORY and len(msg) > 1 and not post:
                post = msg[1] if isinstance(msg[1], dict) else {}
            elif kind == MSG_URL and len(msg) > 2:
                files.append((str(msg[1]), msg[2] if isinstance(msg[2], dict) else {}))
        if not files:
            if error:
                raise _error_from_text("[error] " + error)
            raise NoMediaFound()
        first = files[0][1]
        cats = {(f.get("category"), f.get("subcategory")) for _, f in files}
        single_level = len(cats) == 1
        platform = (first.get("category") or post.get("category") or urlparse(url).hostname or "").lower() or None
        items: list[ResolvedItem] = []
        for n, (file_url, meta) in enumerate(files, start=1):
            ext = str(meta.get("extension") or "").lower()
            if file_url.startswith("ytdl:") or ext in VIDEO_EXT:
                kind = MediaKind.VIDEO
            elif ext in AUDIO_EXT:
                kind = MediaKind.AUDIO
            else:
                kind = MediaKind.IMAGE
            thumb = None
            if kind == MediaKind.IMAGE and file_url.startswith("http"):
                thumb = file_url
            else:
                thumb = _first_str(meta, "display_url", "thumbnail", "cover", "thumbnail_url")
            items.append(ResolvedItem(
                kind=kind, index=n,
                title=_title(meta) or _title(post),
                thumbnail=thumb,
                width=_int(meta.get("width")), height=_int(meta.get("height")),
                duration_s=_float(meta.get("duration")),
                source={
                    "file_url": file_url, "ext": ext or None, "page_url": url,
                    "range": n if single_level else None,
                    "post_id": str(meta.get("post_id") or meta.get("shortcode") or meta.get("id") or ""),
                    "user": _first_str(meta, "username", "author", "user", "owner", "uploader"),
                    "num": _int(meta.get("num")) or n,
                    "name": meta.get("filename"),
                },
            ))
        return ResolvedSource(
            platform=platform,
            title=_title(post) or _title(first),
            uploader=_first_str(post, "fullname", "username", "author", "user", "owner") or
            _first_str(first, "fullname", "username", "author", "user", "owner"),
            thumbnail=next((i.thumbnail for i in items if i.thumbnail), None),
            items=items,
        )

    # ------------------------------------------------------------------ download
    def _target(self, item: MediaItem, dest: Path, ext: str) -> Path:
        src = item.source
        base = src.get("user") or "post"
        pid = src.get("post_id") or src.get("name") or item.id
        name = f"{base} [{pid}] {int(src.get('num') or item.index):02d}.{ext}"
        # Deterministic name (user + post id + slide number): the same slide always maps to the same
        # file, so retries / repeated links reuse it instead of creating "name (2).jpg" copies.
        return fit_path(dest, sanitize_component(name))

    def download(self, item: MediaItem, dest: Path, progress_cb: ProgressCallback,
                 opts: DownloadOptions) -> DownloadResult:
        src = item.source or {}
        file_url = str(src.get("file_url") or "")
        dest.mkdir(parents=True, exist_ok=True)
        is_video = file_url.startswith("ytdl:") or str(src.get("ext") or "").lower() in VIDEO_EXT
        if is_video and self._video is not None and (
                file_url.startswith("ytdl:") or opts.quality == Quality.AUDIO):
            # ytdl-delegated entries (e.g. TikTok/IG videos) and audio-only quality go through yt-dlp,
            # so format selection / audio extraction work like for any other video.
            target = file_url[5:] if file_url.startswith("ytdl:") else file_url
            proxy = replace(item, source={"url": target})
            return self._video.download(proxy, dest, progress_cb, opts)
        if file_url.startswith(("http://", "https://")):
            try:
                return self._download_http(item, file_url, dest, progress_cb, opts)
            except OperationCancelled:
                raise
            except Exception as exc:
                log.info("direct download failed (%s), falling back to gallery-dl", exc)
                if not src.get("range"):
                    if isinstance(exc, ExtractionError):
                        raise
                    code, human = classify(str(exc))
                    raise ExtractionError(human, code=code) from None
        if not src.get("range"):
            raise ExtractionError("This file can only be fetched together with its post; retry the job.")
        return self._download_via_gallerydl(item, dest, progress_cb, opts)

    def _download_http(self, item: MediaItem, url: str, dest: Path, progress_cb: ProgressCallback,
                       opts: DownloadOptions) -> DownloadResult:
        page = opts.page_url or str(item.source.get("page_url") or "")
        headers = {"User-Agent": BROWSER_UA, "Accept": "*/*"}
        if page:
            p = urlparse(page)
            headers["Referer"] = f"{p.scheme}://{p.netloc}/"
        ext = str(item.source.get("ext") or Path(urlparse(url).path).suffix.lstrip(".") or "jpg")
        target = self._target(item, dest, ext)
        with TARGET_LOCKS.hold(f"file|{target}", progress_cb.cancelled, OperationCancelled):
            if target.is_file() and target.stat().st_size > 0:
                progress_cb.update(1, 1)
                return DownloadResult(path=str(target.resolve()), size_bytes=target.stat().st_size,
                                      width=item.width, height=item.height)
            return self._stream_to(url, headers, target, item, progress_cb)

    def _stream_to(self, url: str, headers: dict[str, str], target: Path, item: MediaItem,
                   progress_cb: ProgressCallback) -> DownloadResult:
        part = target.with_name(target.name + ".part")
        try:
            with self._session.get(url, headers=headers, stream=True, timeout=30) as r:
                r.raise_for_status()
                total = int(r.headers.get("Content-Length") or 0) or None
                done = 0
                started = time.monotonic()
                with open(part, "wb") as fh:
                    for chunk in r.iter_content(256 * 1024):
                        if not chunk:
                            continue
                        fh.write(chunk)
                        done += len(chunk)
                        elapsed = max(1e-3, time.monotonic() - started)
                        speed = done / elapsed
                        eta = (total - done) / speed if total and speed else None
                        progress_cb.update(done, total, speed, eta)
            os.replace(part, target)
        except BaseException:
            try:
                part.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        return DownloadResult(path=str(target.resolve()), size_bytes=target.stat().st_size,
                              width=item.width, height=item.height)

    def _download_via_gallerydl(self, item: MediaItem, dest: Path, progress_cb: ProgressCallback,
                                opts: DownloadOptions) -> DownloadResult:
        src = item.source
        stem = self._target(item, dest, "x").stem
        existing = [p for p in dest.iterdir() if p.is_file() and p.stem == stem
                    and not p.name.endswith(".part")] if dest.exists() else []
        if existing:  # same slide already downloaded (retry / repeated link)
            p = existing[0]
            return DownloadResult(path=str(p.resolve()), size_bytes=p.stat().st_size,
                                  width=item.width, height=item.height)
        before = {p.name for p in dest.iterdir()} if dest.exists() else set()
        args = ["-D", str(dest), "-f", stem.replace("{", "{{").replace("}", "}}") + ".{extension}",
                "--range", str(src["range"]), "--no-mtime",
                *self._cookie_args(opts.cookies_browser, opts.cookies_file), "--", str(src["page_url"])]
        progress_cb.update(None, None)

        def cancelled() -> bool:
            try:
                progress_cb.update(None, None)
            except OperationCancelled:
                return True
            return progress_cb.cancelled()

        code, out, err = self._run(args, cancelled, 3600)
        new = [p for p in dest.iterdir() if p.name not in before and p.is_file() and not p.name.endswith(".part")]
        new = [p for p in new if p.name.startswith(stem)] or new
        if code != 0 or not new:
            raise _error_from_text(err or "gallery-dl download failed")
        path = max(new, key=lambda p: p.stat().st_mtime)
        return DownloadResult(path=str(path.resolve()), size_bytes=path.stat().st_size,
                              width=item.width, height=item.height)


def _title(meta: dict[str, Any]) -> str | None:
    t = _first_str(meta, "title", "description", "content", "caption", "desc")
    if not t:
        return None
    t = " ".join(t.split())
    return t if len(t) <= 120 else t[:117] + "..."


def _int(v: Any) -> int | None:
    try:
        return int(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _float(v: Any) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None
