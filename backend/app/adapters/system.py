"""Small OS adapters: file opener, clock, HTTP thumbnail fetcher."""
from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


class WindowsFileOpener:
    """Opens Explorer at a file (selected) or folder. Falls back to xdg-open / open elsewhere."""

    def reveal(self, path: Path) -> None:
        path = Path(path).resolve()
        if sys.platform == "win32":
            if path.is_file():
                subprocess.Popen(["explorer", f"/select,{path}"])  # noqa: S603,S607
            else:
                os.startfile(str(path))  # type: ignore[attr-defined]  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", *(["-R"] if path.is_file() else []), str(path)])  # noqa: S603,S607
        else:
            subprocess.Popen(["xdg-open", str(path if path.is_dir() else path.parent)])  # noqa: S603,S607


class NullFileOpener:
    def __init__(self) -> None:
        self.opened: list[Path] = []

    def reveal(self, path: Path) -> None:
        self.opened.append(Path(path))


class SystemClock:
    def now_iso(self) -> str:
        return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class RequestsThumbnailFetcher:
    MAX_BYTES = 8 * 1024 * 1024

    def __init__(self, timeout: float = 15.0) -> None:
        self._timeout = timeout

    def fetch(self, url: str, referer: str | None = None) -> tuple[bytes, str]:
        if not url.lower().startswith(("http://", "https://")):
            raise ValueError("unsupported thumbnail URL")
        headers = {"User-Agent": BROWSER_UA, "Accept": "image/avif,image/webp,image/*,*/*;q=0.8"}
        if referer:
            headers["Referer"] = referer
        with requests.get(url, headers=headers, timeout=self._timeout, stream=True) as r:
            r.raise_for_status()
            ctype = r.headers.get("Content-Type", "image/jpeg")
            if not ctype.startswith("image/"):
                raise ValueError(f"not an image: {ctype}")
            chunks, size = [], 0
            for chunk in r.iter_content(64 * 1024):
                size += len(chunk)
                if size > self.MAX_BYTES:
                    raise ValueError("thumbnail too large")
                chunks.append(chunk)
        return b"".join(chunks), ctype
