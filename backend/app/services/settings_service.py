"""Settings use cases (validation that needs the file system lives here, not in the domain)."""
from __future__ import annotations

import os
import shutil
import uuid
from pathlib import Path
from typing import Any

from ..domain import Settings
from ..ports import SettingsStore


class SettingsService:
    def __init__(self, store: SettingsStore) -> None:
        self._store = store

    def get(self) -> Settings:
        return self._store.get()

    def update(self, changes: dict[str, Any]) -> Settings:
        """Merge + validate + save. Raises ValueError with a readable message."""
        current = self._store.get()
        new = current.merged(changes)
        if "cookies_file" in changes and new.cookies_file.strip():
            target = Path(new.cookies_file).expanduser()
            if not (target.is_file() or (target.is_dir() and any(target.glob("*.txt")))):
                raise ValueError(f"cookies_file not found (a cookies.txt, or a folder of them): {new.cookies_file}")
        if "download_dir" in changes and new.download_dir != current.download_dir:
            self._check_writable(Path(new.download_dir).expanduser())
        self._store.save(new)
        return self._store.get()

    @staticmethod
    def _check_writable(folder: Path) -> None:
        try:
            folder.mkdir(parents=True, exist_ok=True)
            probe = folder / f".write-test-{uuid.uuid4().hex[:8]}"
            probe.write_bytes(b"")
            probe.unlink()
        except OSError:
            raise ValueError(f"download_dir is not writable: {folder}") from None


class SystemInfoService:
    """Tool versions / availability for /api/health."""

    def __init__(self, ffmpeg_location: str | None = None) -> None:
        self._ffmpeg = ffmpeg_location

    def health(self) -> dict[str, Any]:
        try:
            from yt_dlp.version import __version__ as ytdlp
        except Exception:  # pragma: no cover
            ytdlp = "unknown"
        try:
            from gallery_dl.version import __version__ as gdl
        except Exception:  # pragma: no cover
            gdl = None
        ffmpeg = bool(self._ffmpeg and os.path.exists(self._ffmpeg)) or shutil.which("ffmpeg") is not None
        return {"ok": True, "ytdlp": ytdlp, "gallerydl": gdl, "ffmpeg": ffmpeg}
