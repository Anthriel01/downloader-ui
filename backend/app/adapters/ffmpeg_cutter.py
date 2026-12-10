"""``MediaCutter`` with the ffmpeg / ffprobe executables."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

from ..domain import MediaInfo, OperationCancelled
from ..domain.errors import DownloaderError
from .process import run_streaming

_EXE = ".exe" if sys.platform == "win32" else ""
_MP4_LIKE = {".mp4", ".m4a", ".m4v", ".mov"}


def find_ffmpeg(location: str | None = None) -> tuple[str | None, str | None]:
    """``(ffmpeg, ffprobe)`` paths. ``location`` may be the ffmpeg file or its folder (like MG_FFMPEG)."""
    candidates: list[Path] = []
    if location:
        loc = Path(location).expanduser()
        candidates.append(loc.parent if loc.is_file() else loc)
    found = shutil.which("ffmpeg")
    if found:
        candidates.append(Path(found).parent)
    # winget installs land on PATH only in new shells
    candidates.extend(Path.home().glob("AppData/Local/Microsoft/WinGet/Packages/Gyan.FFmpeg*/*/bin"))
    for d in candidates:
        ff, fp = d / f"ffmpeg{_EXE}", d / f"ffprobe{_EXE}"
        if ff.is_file():
            return str(ff), (str(fp) if fp.is_file() else shutil.which("ffprobe"))
    return None, shutil.which("ffprobe")


def parse_progress_seconds(line: str) -> float | None:
    """Seconds of output written, from an ``ffmpeg -progress`` line (``out_time_us=...``)."""
    key, sep, value = line.partition("=")
    if not sep or key not in ("out_time_us", "out_time_ms"):  # out_time_ms is microseconds too
        return None
    try:
        return max(0.0, int(value) / 1_000_000)
    except ValueError:
        return None


def is_progress_line(line: str) -> bool:
    key, sep, _ = line.partition("=")
    return bool(sep) and key.isidentifier()  # e.g. "bitrate=   2.8kbits/s", "out_time_us=1500000"


class FfmpegCutter:
    def __init__(self, ffmpeg_location: str | None = None) -> None:
        self._location = ffmpeg_location
        self._paths: tuple[str | None, str | None] | None = None

    def _tools(self) -> tuple[str, str]:
        if self._paths is None or not self._paths[0]:
            self._paths = find_ffmpeg(self._location)
        ff, fp = self._paths
        if not ff or not fp:
            raise DownloaderError("ffmpeg/ffprobe was not found. Install ffmpeg or set MG_FFMPEG.")
        return ff, fp

    # ------------------------------------------------------------------ inspect
    def inspect(self, path: Path) -> MediaInfo:
        _, ffprobe = self._tools()
        try:
            proc = subprocess.run(
                [ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                capture_output=True, timeout=60,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0)
            data = json.loads(proc.stdout.decode("utf-8", errors="replace") or "{}")
        except (OSError, subprocess.SubprocessError, ValueError):
            data = {}
        streams = data.get("streams") or []
        if not streams:
            raise DownloaderError("Could not read this media file (it may be damaged or not a video/audio file).")
        has_video = any(s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")
                        for s in streams)
        has_audio = any(s.get("codec_type") == "audio" for s in streams)
        duration = _float((data.get("format") or {}).get("duration"))
        if duration is None:
            durations = [d for d in (_float(s.get("duration")) for s in streams) if d]
            duration = max(durations) if durations else None
        return MediaInfo(duration_s=duration, has_video=has_video, has_audio=has_audio)

    # ------------------------------------------------------------------ cut
    def cut(self, src: Path, dst: Path, start: float, end: float, *, precise: bool, audio_only: bool,
            on_progress: Callable[[float], None], cancelled: Callable[[], bool]) -> None:
        ffmpeg, _ = self._tools()
        src, dst = Path(src), Path(dst)
        if src.resolve() == dst.resolve():
            raise DownloaderError("Refusing to overwrite the original file")
        length = end - start
        cmd = [ffmpeg, "-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-nostats",
               "-progress", "pipe:1",
               # input seeking: fast, and frame-accurate when re-encoding
               "-ss", f"{start:.3f}", "-i", str(src), "-t", f"{length:.3f}"]
        cmd += self.codec_args(dst.suffix.lower(), precise=precise, audio_only=audio_only)
        cmd.append(str(dst))

        def on_line(line: str) -> bool:
            sec = parse_progress_seconds(line)
            if sec is not None and length > 0:
                on_progress(min(1.0, sec / length))
            return is_progress_line(line)

        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            rc, tail = run_streaming(cmd, on_line=on_line, cancelled=cancelled)
        except OperationCancelled:
            _unlink(dst)
            raise
        except FileNotFoundError:
            raise DownloaderError("ffmpeg was not found. Install ffmpeg or set MG_FFMPEG.") from None
        except BaseException:
            _unlink(dst)
            raise
        if rc != 0 or not dst.is_file() or dst.stat().st_size == 0:
            _unlink(dst)
            detail = tail[-1] if tail else f"exit code {rc}"
            raise DownloaderError(f"Cutting failed (ffmpeg): {detail[:300]}")
        on_progress(1.0)

    @staticmethod
    def codec_args(suffix: str, *, precise: bool, audio_only: bool) -> list[str]:
        if audio_only:
            args = ["-map", "0:a:0", "-vn", "-sn", "-dn"]
            if not precise:
                args += ["-c", "copy"]
            elif suffix == ".mp3":
                args += ["-c:a", "libmp3lame", "-q:a", "2"]
            else:
                args += ["-c:a", "aac", "-b:a", "192k"]
        elif precise:
            # H.264 + AAC in mp4: plays in every browser. Even dimensions + yuv420p for compatibility.
            args = ["-map", "0:v:0", "-map", "0:a:0?", "-sn", "-dn",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                    "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
                    "-c:a", "aac", "-b:a", "192k"]
        else:
            # stream copy: starts at the keyframe at/before ``start`` (may be up to a few seconds early)
            args = ["-map", "0:v:0", "-map", "0:a:0?", "-sn", "-dn", "-c", "copy",
                    "-avoid_negative_ts", "make_zero"]
        if suffix in _MP4_LIKE:
            args += ["-movflags", "+faststart"]
        return args


def _float(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f > 0 else None


def _unlink(p: Path) -> None:
    for _ in range(20):
        try:
            p.unlink(missing_ok=True)
            return
        except PermissionError:  # Windows: the killed process may still hold the handle briefly
            time.sleep(0.1)
        except OSError:
            return
