"""yt-dlp adapters for clips: ``MediaProber`` (in-process, metadata only) and ``SectionDownloader``.

Section downloads run yt-dlp in a child process (``python -m yt_dlp``): yt-dlp hands a section to
ffmpeg and blocks on it without progress hooks, so in-process it could neither report progress nor
be cancelled. As a child process the whole tree is killed on cancel, and ffmpeg's ``-progress``
output arrives on the pipe.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Callable

import yt_dlp

from ..domain import ExtractionError, MediaKind, NoMediaFound, ProbeInfo
from ..domain.errors import classify, clean_raw
from .ffmpeg_cutter import find_ffmpeg, is_progress_line, parse_progress_seconds
from .process import run_streaming
from .ytdlp_sizes import size_estimates
from .ytdlp_extractor import _float, _kind, _Logger, _platform, _thumb, _to_error, base_opts

# H.264/AAC up to 1080p first: plays in every browser, stream-copies into mp4 ("fast") and keeps a
# "precise" re-encode quick (4K60 AV1 -> x264 would be far slower than real time).
VIDEO_FORMAT = ("bv*[vcodec^=avc1][height<=1080]+ba[ext=m4a]/b[vcodec^=avc1][height<=1080]"
                "/bv*[height<=1080]+ba/b[height<=1080]/bv*+ba/b")
AUDIO_FORMAT = "ba[ext=m4a]/ba/b"
_JUNK_SUFFIXES = {".part", ".ytdl", ".temp", ".tmp", ".json", ".txt"}


class YtDlpProber:
    def __init__(self, ffmpeg_location: str | None = None,
                 ydl_factory: Callable[[dict[str, Any]], Any] | None = None) -> None:
        self._ffmpeg = ffmpeg_location
        self._ydl_factory = ydl_factory or (lambda opts: yt_dlp.YoutubeDL(opts))

    def probe(self, url: str, *, cookies_browser: str = "", cookies_file: str = "") -> ProbeInfo:
        logger = _Logger()
        opts = base_opts(cookies_browser, cookies_file, logger, self._ffmpeg)
        opts.update({"skip_download": True, "noplaylist": True, "extract_flat": "in_playlist", "playlistend": 1})
        try:
            with self._ydl_factory(opts) as ydl:
                info = ydl.extract_info(url, download=False)
        except (yt_dlp.utils.DownloadError, yt_dlp.utils.ExtractorError) as exc:
            raise _to_error(exc, logger) from None
        if not info:
            raise NoMediaFound()
        if info.get("_type") in ("playlist", "multi_video", "url", "url_transparent"):
            raise ExtractionError("This link is a playlist or channel. Open a single video and copy its link.",
                                  code="playlist")
        kind = _kind(info)
        if kind is None or kind == MediaKind.IMAGE:
            raise NoMediaFound("This link has no video or audio that can be cut.")
        fmts = info.get("formats") or []
        has_video: bool | None
        if fmts:
            has_video = any((f.get("vcodec") or "unknown") != "none" and f.get("ext") not in ("mhtml",)
                            for f in fmts)
        else:
            has_video = kind == MediaKind.VIDEO if info.get("vcodec") else None
        live = bool(info.get("is_live")) or info.get("live_status") in ("is_live", "is_upcoming")
        return ProbeInfo(
            title=info.get("title"),
            uploader=info.get("uploader") or info.get("channel") or info.get("uploader_id"),
            platform=_platform(info),
            duration_s=None if live else _float(info.get("duration")),
            thumbnail=_thumb(info),
            size_estimates=None if live else size_estimates(info),
            has_video=has_video,
            is_live=live,
        )


class YtDlpSectionDownloader:
    def __init__(self, ffmpeg_location: str | None = None, python: str | None = None) -> None:
        self._ffmpeg = ffmpeg_location
        self._python = python or sys.executable

    # ------------------------------------------------------------------ commands
    def _base_cmd(self, cookies_browser: str, cookies_file: str, has_video: bool | None) -> list[str]:
        cmd = [self._python, "-m", "yt_dlp", "--ignore-config", "--no-playlist", "--quiet", "--no-warnings",
               "--progress", "--newline",
               "--progress-template",
               "download:[dl] %(progress.downloaded_bytes)s %(progress.total_bytes,progress.total_bytes_estimate)s",
               "--socket-timeout", "30", "--retries", "5", "--fragment-retries", "5", "--no-mtime"]
        ffmpeg = self._ffmpeg or find_ffmpeg(None)[0]
        if ffmpeg:
            cmd += ["--ffmpeg-location", ffmpeg]
        if cookies_file and Path(cookies_file).is_file():
            cmd += ["--cookies", cookies_file]
        elif cookies_browser:
            cmd += ["--cookies-from-browser", cookies_browser]
        if has_video is False:
            cmd += ["-f", AUDIO_FORMAT]
        else:
            cmd += ["-f", VIDEO_FORMAT, "--merge-output-format", "mp4"]
        return cmd

    def section_cmd(self, url: str, start: float, end: float, dest_dir: Path, *, precise: bool,
                    has_video: bool | None, cookies_browser: str, cookies_file: str) -> list[str]:
        cmd = self._base_cmd(cookies_browser, cookies_file, has_video)
        out_args = ["-loglevel", "error", "-nostats", "-progress", "pipe:1"]
        if precise and has_video:
            out_args += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                         "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:a", "aac", "-b:a", "192k"]
        if has_video is not False:
            out_args += ["-movflags", "+faststart"]
        cmd += ["--download-sections", f"*{start:.3f}-{end:.3f}"]
        if precise:
            cmd += ["--force-keyframes-at-cuts"]
        cmd += ["--downloader-args", "ffmpeg_o:" + " ".join(out_args),
                "-o", str(dest_dir / "section.%(ext)s"), "--", url]
        return cmd

    def full_cmd(self, url: str, dest_dir: Path, *, has_video: bool | None, cookies_browser: str,
                 cookies_file: str) -> list[str]:
        return self._base_cmd(cookies_browser, cookies_file, has_video) + [
            "-o", str(dest_dir / "full.%(ext)s"), "--", url]

    # ------------------------------------------------------------------ downloads
    def download_section(self, url: str, start: float, end: float, dest_dir: Path, *, precise: bool,
                         has_video: bool | None, cookies_browser: str, cookies_file: str,
                         on_progress: Callable[[float], None], cancelled: Callable[[], bool]) -> Path:
        length = max(0.001, end - start)

        def on_line(line: str) -> bool:
            sec = parse_progress_seconds(line)
            if sec is not None:
                on_progress(min(1.0, sec / length))
            return line.startswith("[dl] ") or is_progress_line(line)

        cmd = self.section_cmd(url, start, end, dest_dir, precise=precise, has_video=has_video,
                               cookies_browser=cookies_browser, cookies_file=cookies_file)
        self._run(cmd, on_line, cancelled)
        return self._result(dest_dir, "section")

    def download_full(self, url: str, dest_dir: Path, *, has_video: bool | None, cookies_browser: str,
                      cookies_file: str, on_progress: Callable[[float], None],
                      cancelled: Callable[[], bool]) -> Path:
        parts = 1 if has_video is False else 2  # video + audio are two downloads
        state = {"done_parts": 0, "last_total": None, "last_frac": 0.0}

        def on_line(line: str) -> bool:
            if not line.startswith("[dl] "):
                return is_progress_line(line)
            bits = line.split()
            done = _float(bits[1]) if len(bits) > 1 else None
            total = _float(bits[2]) if len(bits) > 2 else None
            if done is not None and total:
                if state["last_total"] is not None and abs(total - state["last_total"]) > 0.2 * state["last_total"] \
                        and state["last_frac"] > 0.9:
                    state["done_parts"] = min(parts - 1, state["done_parts"] + 1)
                state["last_total"], state["last_frac"] = total, min(1.0, done / total)
                on_progress(min(1.0, (state["done_parts"] + state["last_frac"]) / parts))
            return True

        cmd = self.full_cmd(url, dest_dir, has_video=has_video, cookies_browser=cookies_browser,
                            cookies_file=cookies_file)
        self._run(cmd, on_line, cancelled)
        return self._result(dest_dir, "full")

    # ------------------------------------------------------------------ helpers
    def _run(self, cmd: list[str], on_line: Callable[[str], bool], cancelled: Callable[[], bool]) -> None:
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        try:
            rc, tail = run_streaming(cmd, on_line=on_line, cancelled=cancelled, env=env, kill_tree=True)
        except FileNotFoundError:
            raise ExtractionError("Could not start yt-dlp.", code="error") from None
        if rc != 0:
            errors = [l for l in tail if l.startswith("ERROR:")]
            raw = clean_raw((errors or tail or [f"yt-dlp exited with code {rc}"])[-1])
            code, human = classify(raw)
            if code == "ffmpeg":  # the generic text hides what went wrong; keep the first line of it
                human = f"{human} ({raw.splitlines()[0][:200]})"
            raise ExtractionError(human, code=code)

    @staticmethod
    def _result(dest_dir: Path, stem: str) -> Path:
        files = [p for p in dest_dir.glob(f"{stem}.*")
                 if p.is_file() and p.suffix.lower() not in _JUNK_SUFFIXES and ".part" not in p.name
                 and p.stat().st_size > 0]
        if not files:
            raise ExtractionError("Download finished but the output file was not found", code="error")
        return max(files, key=lambda p: p.stat().st_size)


__all__ = ["YtDlpProber", "YtDlpSectionDownloader"]
