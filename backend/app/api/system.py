"""/api/health and /api/settings."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..services import SettingsService, SystemInfoService
from .deps import get_settings_service, get_system_info

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health")
def health(info: SystemInfoService = Depends(get_system_info)) -> dict:
    return info.health()


class SettingsIn(BaseModel):
    download_dir: str | None = Field(None, min_length=1, max_length=400)
    concurrency: int | None = Field(None, ge=1, le=6)
    cookies_browser: Literal["", "chrome", "edge", "firefox", "brave"] | None = None
    cookies_file: str | None = Field(None, max_length=400)
    filename_template: str | None = Field(None, max_length=200)
    save_to_subfolders: bool | None = None
    data_saver: Literal["auto", "on", "off"] | None = None
    saver_quality: Literal["1080p", "720p", "480p", "audio"] | None = None
    confirm_above_mb: int | None = Field(None, ge=0, le=100_000)
    keep_after_delivery: bool | None = None


@router.get("/settings")
def get_settings(svc: SettingsService = Depends(get_settings_service)) -> dict:
    return svc.get().to_public()


@router.put("/settings")
def put_settings(body: SettingsIn, svc: SettingsService = Depends(get_settings_service)) -> dict:
    try:
        return svc.update(body.model_dump(exclude_none=True)).to_public()
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
