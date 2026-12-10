"""Domain exceptions and the human-readable error vocabulary."""
from __future__ import annotations

import re


class DownloaderError(Exception):
    """Base error. ``str(err)`` is always safe to show to the user."""


class ExtractionError(DownloaderError):
    """An extractor could not resolve or download a link."""

    def __init__(self, message: str, *, code: str = "error") -> None:
        super().__init__(message)
        self.code = code


class UnsupportedUrl(ExtractionError):
    def __init__(self, message: str = "Unsupported link: no downloader recognises this URL.") -> None:
        super().__init__(message, code="unsupported")


class NoMediaFound(ExtractionError):
    def __init__(self, message: str = "No downloadable media was found at this link.") -> None:
        super().__init__(message, code="no_media")


class OperationCancelled(DownloaderError):
    def __init__(self) -> None:
        super().__init__("Cancelled")


class NotFound(DownloaderError):
    pass


class Conflict(DownloaderError):
    pass


# (pattern, code, message) - first match wins. Patterns are matched case-insensitively
# against the raw error text coming from yt-dlp / gallery-dl / the network stack.
_RULES: list[tuple[str, str, str]] = [
    # Must precede the generic "cookies" -> login rule: reading the browser's cookie DB failed.
    (r"could not (copy|find|open|read|decrypt)[^\n]*cookie|cookie[^\n]*(database|db)[^\n]*(lock|copy|decrypt|permission)"
     r"|failed to decrypt|unable to (get|obtain) key|dpapi|app.bound encryption",
     "cookies_unreadable",
     "Could not read the browser's cookies. Close the browser, or use Firefox or a cookies.txt file (cookies_file in Settings)."),
    (r"winerror 32\b|being used by another process",
     "file_in_use", "File is in use by another program or download. Close it (or wait) and retry."),
    (r"winerror (206|3)\b|path too long|filename too long|errno 36",
     "path_too_long", "The file path is too long. Choose a shorter download folder or file name template."),
    (r"winerror 112\b",
     "disk_full", "Disk is full: free some space or change the download folder."),
    (r"winerror 5\b",
     "permission", "Cannot write to the download folder (permission denied)."),
    (r"confirm you.?re not a bot",
     "rate_limited",
     "The site is asking to confirm you are not a bot. Wait a while or set cookies_browser / cookies_file in Settings, then retry."),
    (r"\b429\b|too many requests|rate.?limit|throttl",
     "rate_limited", "Rate limited by the site. Wait a few minutes, then retry."),
    (r"private (video|account|post|profile)|this (account|video|post) is private|is private",
     "private", "This content is private. Only its owner or approved followers can see it."),
    (r"login required|log in|sign in|requires? (a )?login|authenticat|cookies|members.only|age.restricted|confirm your age|inappropriate for some users",
     "login_required",
     "Login required: this content needs a signed-in account. Set cookies_browser or cookies_file in Settings and retry."),
    (r"available in your (country|region)|geo.?restrict|geo.?block|blocked in your|from your location",
     "geo_blocked", "Geo-blocked: this content is not available in your region."),
    (r"unsupported url|no suitable extractor|not supported|unsupported",
     "unsupported", "Unsupported link: no downloader recognises this URL."),
    (r"video unavailable|has been removed|no longer available|does not exist|not found|\b404\b|deleted",
     "not_found", "Not found: the content was removed or the link is wrong."),
    (r"no video formats|no media|nothing to download|no downloadable",
     "no_media", "No downloadable media was found at this link."),
    (r"ffmpeg|ffprobe",
     "ffmpeg", "Post-processing failed (ffmpeg). Check that ffmpeg is installed and on PATH."),
    (r"timed out|timeout|connection (reset|refused|aborted)|getaddrinfo|name resolution|network is unreachable|temporary failure",
     "network", "Network error: could not reach the site. Check your connection and retry."),
    (r"\b403\b|forbidden",
     "forbidden", "Access denied by the site (HTTP 403). Cookies may be required, or retry later."),
    (r"no space left|disk full|errno 28",
     "disk_full", "Disk is full: free some space or change the download folder."),
    (r"permission denied|access is denied|errno 13",
     "permission", "Cannot write to the download folder (permission denied)."),
]

_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def clean_raw(message: str) -> str:
    text = _ANSI.sub("", str(message or "")).strip()
    text = re.sub(r"^(ERROR|WARNING):\s*", "", text)
    return text


def classify(message: str) -> tuple[str, str]:
    """Return ``(code, human_message)`` for a raw library error string."""
    raw = clean_raw(message)
    low = raw.lower()
    for pattern, code, human in _RULES:
        if re.search(pattern, low):
            return code, human
    win = re.search(r"winerror (\d+)", low)
    if win:  # OS text is localised (and often mis-decoded); the number is what matters
        return "os_error", f"Windows file error {win.group(1)}. Check the download folder and retry."
    short = raw.splitlines()[0] if raw else "Unknown error"
    if len(short) > 300:
        short = short[:297] + "..."
    return "error", f"Download failed: {short}"


def humanize(message: str) -> str:
    return classify(message)[1]
