"""Adapters: concrete implementations of the ports."""
from .ffmpeg_cutter import FfmpegCutter
from .gallerydl_extractor import GalleryDlExtractor
from .repositories import (
    InMemoryJobRepository,
    InMemoryRunRepository,
    SqliteJobRepository,
    SqliteRunRepository,
)
from .settings_store import InMemorySettingsStore, JsonSettingsStore
from .sse_broker import SseEventBroker
from .system import NullFileOpener, RequestsThumbnailFetcher, SystemClock, WindowsFileOpener
from .ytdlp_clip import YtDlpProber, YtDlpSectionDownloader
from .ytdlp_extractor import YtDlpExtractor

__all__ = [
    "FfmpegCutter", "GalleryDlExtractor", "InMemoryJobRepository", "InMemoryRunRepository", "InMemorySettingsStore",
    "JsonSettingsStore", "NullFileOpener", "RequestsThumbnailFetcher", "SqliteJobRepository",
    "SqliteRunRepository", "SseEventBroker", "SystemClock", "WindowsFileOpener", "YtDlpExtractor", "YtDlpProber",
    "YtDlpSectionDownloader",
]
