"""Turn pasted text / .txt files into a deduplicated list of valid URLs."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlparse, urlunparse

from ..shared.urls import media_identity

_URL = re.compile(r"""(?:https?://|www\.)[^\s<>"'`]*""", re.IGNORECASE)
# bare "youtu.be/xyz", "instagram.com/p/..", "tiktok.com/@a/video/1"
_BARE = re.compile(r"""(?<![\w@./-])((?:[a-z0-9-]+\.)+[a-z]{2,24}/[^\s<>"'`]*)""", re.IGNORECASE)
_TRAILING = ".,;:!?)]}>'\"»”’…"
_PAIRS = {")": "(", "]": "[", "}": "{"}

MAX_LINE_ECHO = 200


@dataclass
class Rejected:
    line: str
    reason: str

    def to_public(self) -> dict[str, str]:
        return {"line": self.line, "reason": self.reason}


@dataclass
class ParseResult:
    urls: list[str] = field(default_factory=list)
    rejected: list[Rejected] = field(default_factory=list)


def _strip_trailing(url: str) -> str:
    while url and url[-1] in _TRAILING:
        ch = url[-1]
        opener = _PAIRS.get(ch)
        if opener and url.count(opener) >= url.count(ch):
            break  # balanced e.g. wikipedia_(disambiguation)
        url = url[:-1]
    return url


def _normalize(candidate: str) -> str | None:
    url = _strip_trailing(candidate.strip())
    if not url:
        return None
    if not re.match(r"^https?://", url, re.IGNORECASE):
        url = "https://" + url
    try:
        parts = urlparse(url)
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    if parts.scheme.lower() not in ("http", "https") or not host or "." not in host:
        return None
    if host in ("localhost",) or host.startswith("127.") or host.endswith(".local"):
        return None
    tld = host.rsplit(".", 1)[-1]
    if not (tld.isalpha() or tld.startswith("xn--")) or len(tld) < 2:
        return None
    netloc = parts.netloc
    if parts.port is None:
        netloc = netloc.split("@")[-1].lower()
    return urlunparse((parts.scheme.lower(), netloc, parts.path, parts.params, parts.query, parts.fragment))


def _dedupe_key(url: str) -> str:
    return media_identity(url)  # youtu.be/X == youtube.com/watch?v=X == /shorts/X


class LinkParser:
    """Extract URLs from messy text.

    * blank lines and lines starting with ``#`` are ignored;
    * any number of links per line, surrounded by arbitrary text, are found;
    * duplicates (scheme/www/trailing slash insensitive) are dropped and reported;
    * lines that contain no usable link are reported in ``rejected``.
    """

    def __init__(self, max_urls: int = 1000) -> None:
        self.max_urls = max_urls

    def parse(self, text: str) -> ParseResult:
        result = ParseResult()
        seen: set[str] = set()
        text = (text or "").replace("﻿", "").replace("\r\n", "\n").replace("\r", "\n")
        for raw_line in text.split("\n"):
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            candidates = [m.group(0) for m in _URL.finditer(line)]
            if not candidates:
                candidates = [m.group(1) for m in _BARE.finditer(line)]
            echo = line if len(line) <= MAX_LINE_ECHO else line[: MAX_LINE_ECHO - 1] + "…"
            if not candidates:
                result.rejected.append(Rejected(echo, "No link found"))
                continue
            valid_in_line = 0
            for cand in candidates:
                url = _normalize(cand)
                if url is None:
                    continue
                valid_in_line += 1
                key = _dedupe_key(url)
                if key in seen:
                    result.rejected.append(Rejected(url, "Duplicate link"))
                    continue
                if len(result.urls) >= self.max_urls:
                    result.rejected.append(Rejected(url, f"Too many links (max {self.max_urls})"))
                    continue
                seen.add(key)
                result.urls.append(url)
            if valid_in_line == 0:
                result.rejected.append(Rejected(echo, "Invalid link"))
        return result

    def parse_many(self, chunks: list[str]) -> ParseResult:
        return self.parse("\n".join(str(c) for c in chunks))
