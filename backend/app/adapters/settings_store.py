"""Settings persisted as a small JSON file."""
from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path

from ..domain import Settings

log = logging.getLogger(__name__)


class JsonSettingsStore:
    def __init__(self, path: Path, default_download_dir: Path) -> None:
        self._path = path
        self._default_dir = default_download_dir
        self._lock = threading.Lock()
        self._cache: Settings | None = None

    def _defaults(self) -> Settings:
        return Settings(download_dir=str(self._default_dir))

    def get(self) -> Settings:
        with self._lock:
            if self._cache is None:
                self._cache = self._load()
            return Settings(**self._cache.to_public())

    def _load(self) -> Settings:
        base = self._defaults()
        if not self._path.is_file():
            return base
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            return base.merged(data if isinstance(data, dict) else {})
        except (ValueError, TypeError, OSError) as exc:
            log.warning("settings file unreadable, using defaults: %s", exc)
            return base

    def save(self, settings: Settings) -> None:
        settings.validate()
        with self._lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(settings.to_public(), indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self._path)
            self._cache = Settings(**settings.to_public())


class InMemorySettingsStore:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def get(self) -> Settings:
        return Settings(**self._settings.to_public())

    def save(self, settings: Settings) -> None:
        self._settings = Settings(**settings.validate().to_public())
