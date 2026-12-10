"""Extension: "YouTube popular videos" -> link list .txt (behaviour of the user's web_app.py)."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from ..domain import ExtensionField, ExtensionManifest, OperationCancelled
from ..domain.errors import DownloaderError
from ..ports import RunContext, SettingsStore
from . import youtube_popular as yp

MAX_VIDEO_COUNT = 5000

Fetcher = Callable[..., tuple[str, list[yp.VideoItem]]]


class ExtensionError(DownloaderError):
    pass


def _build_safe_txt_filename(raw_name: str, channel_title: str, found_count: int) -> str:
    """Same as ``web_app._build_safe_txt_filename``: only a file name, always ``.txt``."""
    cleaned_input = (raw_name or "").strip()
    if cleaned_input:
        base = Path(cleaned_input).name
        if base.lower().endswith(".txt"):
            base = base[:-4]
        safe = yp.sanitize_filename(base)
        return f"{safe}.txt"

    safe_channel = yp.sanitize_filename(channel_title)
    return f"{safe_channel}_en_populer_{found_count}.txt"


class PopularVideosExtension:
    _MANIFEST = ExtensionManifest(
        id="popular-videos",
        name="YouTube popular videos",
        description="Collect the most popular videos of a YouTube channel (YouTube's own \"Popular\" sort) "
                    "and save their links to a .txt file, one URL per line.",
        fields=(
            ExtensionField(name="channel_url", label="Channel URL", type="url", required=True,
                           help="Any channel link: https://www.youtube.com/@name, /channel/UC..., /c/name or just @name.",
                           placeholder="https://www.youtube.com/@channel"),
            ExtensionField(name="count", label="Number of videos", type="number", required=False, default=20,
                           min=1, max=MAX_VIDEO_COUNT, help="How many of the most popular videos to collect (1-5000)."),
            ExtensionField(name="filename", label="File name", type="text", required=False, default=None,
                           help="Optional .txt name. Default: <channel>_en_populer_<count>.txt",
                           placeholder="my-links.txt"),
        ),
    )

    def __init__(self, settings: SettingsStore, fetcher: Fetcher | None = None) -> None:
        self._settings = settings
        self._fetch = fetcher or yp.fetch_popular_videos

    @property
    def manifest(self) -> ExtensionManifest:
        return self._MANIFEST

    def run(self, params: dict[str, Any], ctx: RunContext) -> dict[str, Any]:
        channel_url = str(params.get("channel_url") or "").strip()
        try:
            count = int(params.get("count") or 20)
        except (TypeError, ValueError):
            raise ExtensionError("Video count must be a whole number.") from None
        if count < 1 or count > MAX_VIDEO_COUNT:
            raise ExtensionError(f"Video count must be between 1 and {MAX_VIDEO_COUNT}.")
        try:
            yp.normalize_channel_videos_url(channel_url)
        except ValueError as exc:
            raise ExtensionError(str(exc)) from None

        ctx.log(f"Scanning channel: {channel_url}")
        ctx.log(f"Target: top {count} popular videos")
        ctx.progress(2)

        def on_progress(done: int, total: int) -> None:
            ctx.progress(2 + 93 * (done / max(1, total)))
            ctx.log(f"Collected {done}/{total} videos")

        try:
            channel_title, videos = self._fetch(channel_url, count, on_progress=on_progress,
                                                cancelled=ctx.cancelled)
        except yp.FetchCancelled:
            raise OperationCancelled() from None
        except (ValueError, yp.YouTubeFetchError) as exc:
            raise ExtensionError(str(exc)) from None
        if ctx.cancelled():
            raise OperationCancelled()
        if not videos:
            raise ExtensionError(f"No public videos found on channel '{channel_title}'.")

        filename = _build_safe_txt_filename(str(params.get("filename") or ""), channel_title, len(videos))
        out_dir = Path(self._settings.get().download_dir).expanduser() / "linklists"
        saved = yp.save_links_to_txt(videos, out_dir / filename)
        ctx.add_artifact(saved)
        if len(videos) < count:
            ctx.log(f"Note: the channel has only {len(videos)} videos (requested {count}); saved all of them.")
        else:
            ctx.log(f"Collected {len(videos)} popular video links.")
        ctx.log(f"Saved: {saved}")
        ctx.progress(100)
        return {
            "channel_title": channel_title,
            "found_count": len(videos),
            "videos": [
                {
                    "index": idx,
                    "video_id": v.video_id,
                    "url": v.url,
                    "title": v.title,
                    "views_text": v.views_text,
                    "view_count": v.view_count,
                }
                for idx, v in enumerate(videos, start=1)
            ],
        }
