"""Download size per quality, estimated from a yt-dlp info dict (no download)."""
from __future__ import annotations

from typing import Any

_CAPS = {"best": None, "1080p": 1080, "720p": 720, "480p": 480}


def _size(f: dict[str, Any]) -> int | None:
    value = f.get("filesize") or f.get("filesize_approx")
    if value:
        return int(value)
    tbr, duration = f.get("tbr"), f.get("_duration")
    return int(tbr * 1000 / 8 * duration) if tbr and duration else None


def _is_video(f: dict[str, Any]) -> bool:
    return (f.get("vcodec") or "none") != "none" and bool(f.get("height"))


def _is_audio_only(f: dict[str, Any]) -> bool:
    return (f.get("acodec") or "none") != "none" and (f.get("vcodec") or "none") == "none"


def size_estimates(info: dict[str, Any], *, smallest: bool = False) -> dict[str, int]:
    """``{"best": bytes, "720p": bytes, "audio": bytes, ...}``; a quality is missing when unknown.

    ``smallest`` mirrors the data saver's format choice: the smallest file at the top resolution.
    """
    duration = info.get("duration")
    fmts = [dict(f, _duration=duration) for f in (info.get("formats") or []) if isinstance(f, dict)]
    if not fmts:
        single = _size(dict(info, _duration=duration))
        return {"best": single} if single else {}
    audio = [s for s in (_size(f) for f in fmts if _is_audio_only(f)) if s]
    best_audio = (min(audio) if smallest else max(audio)) if audio else 0
    out: dict[str, int] = {}
    if audio:
        out["audio"] = best_audio
    videos = [f for f in fmts if _is_video(f)]
    for name, cap in _CAPS.items():
        fitting = [f for f in videos if cap is None or f["height"] <= cap]
        if not fitting:
            continue
        top = max(f["height"] for f in fitting)
        sizes = [s for s in (_size(f) for f in fitting if f["height"] == top) if s]
        if not sizes:
            continue
        video = min(sizes) if smallest else max(sizes)
        muxed = all((f.get("acodec") or "none") != "none" for f in fitting if f["height"] == top)
        out[name] = video + (0 if muxed else best_audio)
    return out
