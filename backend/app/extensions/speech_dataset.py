"""Extension: "Speech dataset builder" (behaviour of the user's collect.py)."""
from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any, Callable

import yt_dlp
from yt_dlp.utils import DownloadCancelled

from ..domain import ExtensionField, ExtensionManifest, OperationCancelled
from ..domain.errors import DownloaderError
from ..ports import RunContext, SettingsStore
from ..shared.filenames import sanitize_component
from . import speech_collect as sc

YdlFactory = Callable[[dict[str, Any]], Any]


class SpeechDatasetExtension:
    _MANIFEST = ExtensionManifest(
        id="speech-dataset",
        name="Speech dataset builder",
        description="Download audio + Turkish subtitles for each link, cut 1-30 s clips at subtitle timings "
                    "(16 kHz mono WAV) and write manifest.jsonl files for speech training.",
        fields=(
            ExtensionField(name="links", label="Links", type="textarea", required=True,
                           help="One per line: URL or 'URL izinli' (marks the video as permitted). "
                                "Lines starting with # are comments. Playlist/channel links expand to all videos.",
                           placeholder="https://www.youtube.com/watch?v=...\nhttps://www.youtube.com/watch?v=... izinli"),
            ExtensionField(name="output_name", label="Output folder name", type="text", required=False,
                           default="data", help="Created under <download folder>/datasets/. Re-running with the "
                                                "same name skips videos already in done.txt.",
                           placeholder="data"),
        ),
    )

    def __init__(self, settings: SettingsStore, ydl_factory: YdlFactory | None = None,
                 ffmpeg_location: str | None = None) -> None:
        self._settings = settings
        self._ydl_factory = ydl_factory or (lambda opts: yt_dlp.YoutubeDL(opts))
        self._ffmpeg = ffmpeg_location

    @property
    def manifest(self) -> ExtensionManifest:
        return self._MANIFEST

    def run(self, params: dict[str, Any], ctx: RunContext) -> dict[str, Any]:
        all_lines = list(sc.read_links_text(str(params.get("links") or "")))
        links = [(u, p) for u, p in all_lines if _URLISH.match(u)]
        invalid = [u for u, _ in all_lines if not _URLISH.match(u)]
        for line in invalid:
            ctx.log(f"invalid line ignored: {line[:200]}")
        if not links:
            raise DownloaderError("No valid links given.")
        name = self._output_name(params)
        settings = self._settings.get()
        out = Path(settings.download_dir).expanduser() / "datasets" / name
        (out / "videos").mkdir(parents=True, exist_ok=True)
        ffmpeg = self._ffmpeg
        if not ffmpeg and not shutil.which("ffmpeg"):  # winget installs land on PATH only in new shells
            ffmpeg = str(next(Path.home().glob("AppData/Local/Microsoft/WinGet/Packages/Gyan.FFmpeg*/*/bin"), "")) or None
        opts = sc.ydl_options(out, settings.cookies_file, settings.cookies_browser, ffmpeg)

        total = len(links)
        current = {"n": 0, "entry": None}

        def hook(d: dict[str, Any]) -> None:
            if ctx.cancelled():
                raise DownloadCancelled("Cancelled")
            info = d.get("info_dict") or {}
            idx, count = info.get("playlist_index"), info.get("n_entries") or info.get("playlist_count")
            if isinstance(idx, int) and isinstance(count, int) and count > 0:
                # per-entry progress inside a playlist / channel link
                if current["entry"] != (current["n"], idx):
                    current["entry"] = (current["n"], idx)
                    ctx.log(f"  entry {idx}/{count}: {info.get('title') or info.get('id') or ''}")
                ctx.progress(1 + 98 * (current["n"] + min(1.0, (idx - 1) / count)) / total)

        opts["progress_hooks"] = [hook]
        opts["postprocessor_hooks"] = [hook]
        opts["logger"] = _CtxLogger(ctx)

        results: list[dict[str, Any]] = []
        ctx.log(f"Output: {out}")
        ctx.progress(1)
        try:
            with self._ydl_factory(opts) as ydl, \
                    open(out / "manifest.jsonl", "a", encoding="utf-8") as man, \
                    open(out / "no_transcript.txt", "a", encoding="utf-8") as missing:
                for n, (url, permitted) in enumerate(links):
                    if ctx.cancelled():
                        raise OperationCancelled()
                    current["n"] = n
                    ctx.log(f"[{n + 1}/{total}] {url}")
                    top = ydl.extract_info(url)
                    if not top:  # error, or already in done.txt
                        ctx.log(f"skipped: {url}")
                        results.append({"url": url, "title": None, "clip_count": 0,
                                        "transcript_type": None, "status": "skipped"})
                    else:
                        for info in top.get("entries") or [top]:  # playlist/channel link -> many videos
                            if info:
                                results.append(sc.process(out, info, url, permitted, man, missing, ctx.log))
                    man.flush()
                    missing.flush()
                    ctx.progress(1 + 98 * (n + 1) / total)
        except DownloadCancelled:
            raise OperationCancelled() from None
        if ctx.cancelled():
            raise OperationCancelled()
        for fname in ("manifest.jsonl", "done.txt", "no_transcript.txt"):
            if (out / fname).is_file():
                ctx.add_artifact(out / fname)
        total_clips = sum(int(r.get("clip_count") or 0) for r in results)
        ctx.log(f"Done: {total_clips} clips from {len(results)} videos")
        ctx.progress(100)
        return {"videos": results, "total_clips": total_clips, "output_dir": str(out.resolve()),
                "invalid_lines": invalid}

    @staticmethod
    def _output_name(params: dict[str, Any]) -> str:
        return sanitize_component(str(params.get("output_name") or "data").strip(), fallback="data", max_len=60)

    def conflict_key(self, params: dict[str, Any]) -> str | None:
        """Two active runs writing the same dataset folder would corrupt its manifests."""
        return self._output_name(params).lower()


_URLISH = re.compile(r"^(https?://)?[\w-]+(\.[\w-]+)+(/\S*)?$", re.IGNORECASE)


class _CtxLogger:
    def __init__(self, ctx: RunContext) -> None:
        self._ctx = ctx

    def debug(self, msg: str) -> None:
        pass

    def info(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        pass

    def error(self, msg: str) -> None:
        self._ctx.log(str(msg).replace("ERROR: ", "error: ", 1)[:500])
