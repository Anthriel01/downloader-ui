"""FastAPI dependency providers. They only read objects from the composition root."""
from __future__ import annotations

from fastapi import Request

from ..container import Container
from ..ports import SettingsStore
from ..services import (
    ExtensionRunService,
    JobService,
    ProbeService,
    SettingsService,
    SystemInfoService,
    ThumbnailService,
    ZipService,
)


def get_container(request: Request) -> Container:
    return request.app.state.container


def get_job_service(request: Request) -> JobService:
    return get_container(request).job_service


def get_zip_service(request: Request) -> ZipService:
    return get_container(request).zip_service


def get_thumbnails(request: Request) -> ThumbnailService:
    return get_container(request).thumbnails


def get_settings_store(request: Request) -> SettingsStore:
    return get_container(request).settings


def get_run_service(request: Request) -> ExtensionRunService:
    return get_container(request).run_service


def get_settings_service(request: Request) -> SettingsService:
    return get_container(request).settings_service


def get_probe_service(request: Request) -> ProbeService:
    return get_container(request).probe_service


def get_system_info(request: Request) -> SystemInfoService:
    return get_container(request).system_info
