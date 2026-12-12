"""Composition root: the ONLY place that knows concrete adapters.

To swap storage (e.g. Supabase), add an adapter implementing ``JobRepository`` /
``RunRepository`` and choose it in ``_job_repository`` / ``_run_repository`` below.
To add a site, ``registry.register(MyExtractor())``. To add an extension,
``extensions.register(MyExtension(...))``.
"""
from __future__ import annotations

import logging
import shutil
from dataclasses import dataclass, field
from typing import Any

from .adapters import (
    FfmpegCutter,
    GalleryDlExtractor,
    InMemoryJobRepository,
    InMemoryRunRepository,
    JsonSettingsStore,
    RequestsThumbnailFetcher,
    SqliteJobRepository,
    SqliteRunRepository,
    SseEventBroker,
    SystemClock,
    WindowsFileOpener,
    YtDlpExtractor,
    YtDlpProber,
    YtDlpSectionDownloader,
)
from .adapters.cookie_folder import CookieFolderSettings
from .adapters.gallerydl_extractor import MIXED_POST_PATTERN
from .adapters.network import (
    FileAccessCodeStore,
    FixedNetworkCostProbe,
    InMemoryAccessCodeStore,
    NoPeerPathProbe,
    TailscaleCli,
    WindowsNetworkCostProbe,
)
from .config import Config
from .extensions import PopularVideosExtension, SpeechDatasetExtension, VideoCutExtension
from .ports import (
    AccessCodeStore,
    Clock,
    FileOpener,
    JobRepository,
    MediaProber,
    NetworkCostProbe,
    PeerPathProbe,
    RunRepository,
    SettingsStore,
)
from .services import (
    DataPolicyService,
    DeliveryService,
    DownloadHistory,
    DownloadWorker,
    ExtensionRegistry,
    ExtensionRunService,
    ExtractorRegistry,
    JobItemFileLookup,
    JobRunner,
    JobService,
    LinkParser,
    NetworkService,
    ProbeService,
    SettingsService,
    SystemInfoService,
    ThumbnailService,
    ZipService,
)

log = logging.getLogger(__name__)


@dataclass
class Container:
    config: Config
    settings: SettingsStore
    jobs_repo: JobRepository
    runs_repo: RunRepository
    broker: SseEventBroker
    opener: FileOpener
    clock: Clock
    extractors: ExtractorRegistry
    link_parser: LinkParser
    job_service: JobService
    worker: DownloadWorker
    zip_service: ZipService
    thumbnails: ThumbnailService
    extensions: ExtensionRegistry
    run_service: ExtensionRunService
    settings_service: SettingsService
    system_info: SystemInfoService
    probe_service: ProbeService
    network: NetworkService
    data_policy: DataPolicyService
    history: DownloadHistory
    delivery: DeliveryService
    access_codes: AccessCodeStore
    vpn: TailscaleCli | None = None
    heartbeat_s: float = 15.0
    extra: dict[str, Any] = field(default_factory=dict)

    async def start(self) -> None:
        n = self.job_service.recover_interrupted()
        m = self.run_service.recover_interrupted()
        if n or m:
            log.info("marked %d job(s) and %d run(s) as interrupted", n, m)
        await self.worker.start()

    async def stop(self) -> None:
        await self.worker.stop()
        for repo in (self.jobs_repo, self.runs_repo):
            close = getattr(repo, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass


def _job_repository(cfg: Config) -> JobRepository:
    if cfg.repository == "memory":
        return InMemoryJobRepository()
    return SqliteJobRepository(cfg.data_dir / "downloader.db")


def _run_repository(cfg: Config) -> RunRepository:
    if cfg.repository == "memory":
        return InMemoryRunRepository()
    return SqliteRunRepository(cfg.data_dir / "downloader.db")


def assemble(cfg: Config, *, settings: SettingsStore, jobs_repo: JobRepository, runs_repo: RunRepository,
             extractors: ExtractorRegistry, opener: FileOpener, extensions: ExtensionRegistry | None = None,
             thumbnail_fetcher=None, broker: SseEventBroker | None = None,
             progress_interval: float = 0.3, prober: MediaProber | None = None,
             pc_cost: NetworkCostProbe | None = None, peers: PeerPathProbe | None = None,
             access_codes: AccessCodeStore | None = None, vpn: TailscaleCli | None = None) -> Container:
    """Wire services from given ports. Used by ``build_container`` and by tests (with fakes)."""
    broker = broker or SseEventBroker()
    parser = LinkParser()
    # Downloaders see a cookie folder as one merged file; the Settings screen sees the folder.
    runtime = CookieFolderSettings(settings, cfg.data_dir / "cookies.merged.txt")
    runner = JobRunner(extractors, runtime, progress_interval=progress_interval)
    job_service = JobService(jobs_repo, broker, runner, parser, opener)
    worker = DownloadWorker(job_service.execute, lambda: settings.get().concurrency)
    job_service.attach_worker(worker)
    extensions = extensions or ExtensionRegistry()
    return Container(
        config=cfg, settings=settings, jobs_repo=jobs_repo, runs_repo=runs_repo, broker=broker, opener=opener,
        clock=SystemClock(), extractors=extractors, link_parser=parser, job_service=job_service, worker=worker,
        zip_service=ZipService(job_service, cfg.data_dir / "tmp"),
        thumbnails=ThumbnailService(thumbnail_fetcher or RequestsThumbnailFetcher(), cfg.data_dir / "thumbs"),
        extensions=extensions,
        run_service=ExtensionRunService(extensions, runs_repo, broker, runtime, opener),
        settings_service=SettingsService(settings),
        system_info=SystemInfoService(cfg.ffmpeg_location),
        probe_service=ProbeService(prober or YtDlpProber(cfg.ffmpeg_location), runtime),
        network=NetworkService(pc_cost or FixedNetworkCostProbe(), peers or NoPeerPathProbe()),
        data_policy=DataPolicyService(settings),
        history=DownloadHistory(jobs_repo),
        delivery=DeliveryService(job_service, settings),
        access_codes=access_codes or InMemoryAccessCodeStore(),
        vpn=vpn,
    )


def build_container(cfg: Config | None = None) -> Container:
    cfg = cfg or Config.from_env()
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    settings = JsonSettingsStore(cfg.data_dir / "settings.json", default_download_dir=cfg.download_dir)

    ytdlp = YtDlpExtractor(ffmpeg_location=cfg.ffmpeg_location)
    extractors = ExtractorRegistry()
    # 1st: posts that can mix photos + videos (IG /p/ /reel/ /tv/ stories, TikTok /photo/): gallery-dl sees
    #      every slide; its video slides are downloaded through yt-dlp when needed. Falls through on failure.
    extractors.register(GalleryDlExtractor(name="gallery-dl-posts", url_pattern=MIXED_POST_PATTERN,
                                           video_delegate=ytdlp))
    extractors.register(ytdlp)  # 2nd: videos, most sites
    extractors.register(GalleryDlExtractor(exclude_pattern=MIXED_POST_PATTERN,  # 3rd: other image galleries
                                           video_delegate=ytdlp))                # (mixed posts already tried)

    jobs_repo = _job_repository(cfg)
    prober = YtDlpProber(cfg.ffmpeg_location)
    extensions = ExtensionRegistry()
    runtime = CookieFolderSettings(settings, cfg.data_dir / "cookies.merged.txt")  # cookie folder -> one file
    extensions.register(PopularVideosExtension(runtime))
    extensions.register(SpeechDatasetExtension(runtime, ffmpeg_location=cfg.ffmpeg_location))
    extensions.register(VideoCutExtension(runtime, lookup=JobItemFileLookup(jobs_repo), prober=prober,
                                          downloader=YtDlpSectionDownloader(cfg.ffmpeg_location),
                                          cutter=FfmpegCutter(cfg.ffmpeg_location)))

    if not (cfg.ffmpeg_location or shutil.which("ffmpeg")):
        log.warning("ffmpeg not found on PATH: merging formats / audio extraction will fail")

    tailscale = TailscaleCli()
    return assemble(cfg, settings=settings, jobs_repo=jobs_repo, runs_repo=_run_repository(cfg),
                    extractors=extractors, opener=WindowsFileOpener(), extensions=extensions, prober=prober,
                    pc_cost=WindowsNetworkCostProbe(), peers=tailscale if tailscale.available else NoPeerPathProbe(),
                    access_codes=FileAccessCodeStore(cfg.data_dir / "remote.json"),
                    vpn=tailscale if tailscale.available else None)
