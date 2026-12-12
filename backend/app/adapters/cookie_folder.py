"""``cookies_file`` may name a folder: every ``*.txt`` in it (one export per site) is merged into one
Netscape cookie file for yt-dlp / gallery-dl, which accept a single file.

A ``SettingsStore`` decorator: downloaders read settings through it, the Settings screen reads the
plain store and keeps showing the folder. The merged file lives in the data folder (git-ignored)
and is rebuilt only when a source file changes. Cookie values are never logged.
"""
from __future__ import annotations

import os
import threading
from dataclasses import replace
from pathlib import Path

from ..domain import Settings
from ..ports import SettingsStore

HEADER = "# Netscape HTTP Cookie File\n"


def merge_cookie_files(sources: list[Path], target: Path) -> None:
    lines: list[str] = []
    seen: set[tuple[str, ...]] = set()
    for src in sources:
        for raw in src.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.rstrip("\r")
            if line.startswith("#HttpOnly_"):  # a real cookie line, marked HttpOnly
                pass
            elif not line.strip() or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) < 7:
                continue
            key = (parts[0], parts[2], parts[5])  # domain, path, name: the last export wins
            if key in seen:
                lines = [x for x in lines if tuple(x.split("\t")[i] for i in (0, 2, 5)) != key]
            seen.add(key)
            lines.append(line)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(HEADER + "\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, target)


class CookieFolderSettings:
    def __init__(self, inner: SettingsStore, merged_path: Path) -> None:
        self._inner = inner
        self._merged = merged_path
        self._lock = threading.Lock()
        self._stamp: tuple | None = None

    def get(self) -> Settings:
        s = self._inner.get()
        folder = Path(s.cookies_file).expanduser() if s.cookies_file.strip() else None
        if folder is None or not folder.is_dir():
            return s
        sources = sorted(p for p in folder.glob("*.txt") if p.is_file())
        if not sources:
            return replace(s, cookies_file="")
        stamp = tuple((str(p), p.stat().st_mtime_ns, p.stat().st_size) for p in sources)
        with self._lock:
            if stamp != self._stamp or not self._merged.is_file():
                merge_cookie_files(sources, self._merged)
                self._stamp = stamp
        return replace(s, cookies_file=str(self._merged))

    def save(self, settings: Settings) -> None:
        self._inner.save(settings)
