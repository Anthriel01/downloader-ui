"""URL identity helpers (pure)."""
from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse

_YT_HOSTS = ("youtube.com", "youtube-nocookie.com", "youtu.be")
_YT_ID = re.compile(r"^[\w-]{11}$")


def youtube_video_id(url: str) -> str | None:
    """Video id for youtu.be/X, youtube.com/watch?v=X, /shorts/X, /embed/X, /live/X, /v/X; else None."""
    try:
        p = urlparse(url)
    except ValueError:
        return None
    host = (p.hostname or "").lower()
    if not any(host == h or host.endswith("." + h) for h in _YT_HOSTS):
        return None
    parts = [s for s in p.path.split("/") if s]
    if host.endswith("youtu.be"):
        cand = parts[0] if parts else None
    elif parts and parts[0] in ("shorts", "embed", "live", "v", "e") and len(parts) > 1:
        cand = parts[1]
    else:
        cand = (parse_qs(p.query).get("v") or [None])[0]
    return cand if cand and _YT_ID.match(cand) else None


def media_identity(url: str) -> str:
    """Stable key for "the same media": scheme/www/m./trailing-slash/youtube-form insensitive."""
    vid = youtube_video_id(url)
    if vid:
        return f"youtube:{vid}"
    p = urlparse(url)
    host = (p.hostname or "").lower()
    for prefix in ("www.", "m."):
        if host.startswith(prefix):
            host = host[len(prefix):]
    path = p.path.rstrip("/") or "/"
    return f"{host}{path}?{p.query}"


def has_single_video_param(url: str) -> bool:
    """True if the URL points at one video even though it may also carry a playlist (watch?v=..&list=..)."""
    try:
        q = parse_qs(urlparse(url).query)
    except ValueError:
        return False
    return bool(q.get("v")) or youtube_video_id(url) is not None
