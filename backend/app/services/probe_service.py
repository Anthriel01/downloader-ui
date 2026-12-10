"""Use case: read what a link points at (title, duration, ...) without downloading."""
from __future__ import annotations

from ..domain import ProbeInfo
from ..ports import MediaProber, SettingsStore
from ..shared.urls import require_http_url


class ProbeService:
    def __init__(self, prober: MediaProber, settings: SettingsStore) -> None:
        self._prober = prober
        self._settings = settings

    def probe(self, url: str) -> ProbeInfo:
        """ValueError for a bad link (HTTP 422); ExtractionError with a readable message otherwise."""
        clean = require_http_url(url)
        s = self._settings.get()
        return self._prober.probe(clean, cookies_browser=s.cookies_browser, cookies_file=s.cookies_file)
