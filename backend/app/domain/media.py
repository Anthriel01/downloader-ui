"""Value objects and pure rules for probing links and cutting clips. No I/O."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from .models import MediaKind

# Metadata durations are often rounded to whole seconds: an end up to this far past the known
# duration is clamped to the duration instead of being rejected.
DURATION_TOLERANCE_S = 1.0
MIN_CLIP_S = 0.1


@dataclass(frozen=True)
class ProbeInfo:
    """What a link points at, read without downloading."""

    title: str | None
    uploader: str | None
    platform: str | None
    duration_s: float | None
    thumbnail: str | None
    size_estimates: dict[str, int] | None = None  # quality -> approximate bytes
    # --- internal ---
    has_video: bool | None = None  # None = unknown
    is_live: bool = False

    def to_public(self) -> dict[str, Any]:
        return {"title": self.title, "uploader": self.uploader, "platform": self.platform,
                "duration_s": self.duration_s, "thumbnail": self.thumbnail,
                "size_estimates": dict(self.size_estimates or {})}


@dataclass(frozen=True)
class LocalMedia:
    """A finished download on disk (a job item)."""

    path: str
    kind: MediaKind
    title: str | None = None
    duration_s: float | None = None


@dataclass(frozen=True)
class MediaInfo:
    """Stream facts of a local media file (from ffprobe)."""

    duration_s: float | None
    has_video: bool
    has_audio: bool


def format_ts(seconds: float) -> str:
    """``75.5`` -> ``"1:15.5"``; ``3725`` -> ``"1:02:05"`` (for messages)."""
    seconds = max(0.0, float(seconds))
    whole = int(seconds)
    frac = seconds - whole
    h, rem = divmod(whole, 3600)
    m, s = divmod(rem, 60)
    tail = f"{s:02d}" + (f"{frac:.1f}"[1:] if frac >= 0.05 else "")
    return f"{h}:{m:02d}:{tail}" if h else f"{m}:{tail}"


def clip_tag(start: float, end: float) -> str:
    """File name tag ``[mm.ss-mm.ss]`` (minutes are not capped at 59)."""
    def part(t: float) -> str:
        m, s = divmod(int(max(0.0, t)), 60)
        return f"{m:02d}.{s:02d}"
    return f"[{part(start)}-{part(end)}]"


def check_clip_range(start: float, end: float, duration_s: float | None) -> float:
    """Validate a cut range; returns the (possibly clamped) end. Raises ValueError with readable text."""
    for name, v in (("Start", start), ("End", end)):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError(f"'{name}' must be a number of seconds")
    if start < 0:
        raise ValueError("'Start' must be at least 0")
    if end <= start:
        raise ValueError("'End' must be after 'Start'")
    if end - start < MIN_CLIP_S:
        raise ValueError(f"The clip must be at least {MIN_CLIP_S:g} seconds long")
    if duration_s is not None and duration_s > 0:
        if start >= duration_s:
            raise ValueError(f"Start ({format_ts(start)}) is past the end of the media ({format_ts(duration_s)})")
        if end > duration_s + DURATION_TOLERANCE_S:
            raise ValueError(f"End ({format_ts(end)}) is beyond the media length ({format_ts(duration_s)})")
        end = min(end, duration_s)
        if end - start < MIN_CLIP_S:
            raise ValueError(f"The clip must be at least {MIN_CLIP_S:g} seconds long")
    return end
