"""Process configuration from ``MG_*`` environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = BACKEND_DIR.parent
STATIC_DIR = Path(__file__).resolve().parent / "static"

DEV_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")


def _csv(value: str | None) -> tuple[str, ...]:
    return tuple(v.strip().rstrip("/") for v in (value or "").split(",") if v.strip())


@dataclass(frozen=True)
class Config:
    data_dir: Path = BACKEND_DIR / "data"
    download_dir: Path = REPO_DIR / "downloads"
    repository: str = "sqlite"  # "sqlite" | "memory"
    host: str = "127.0.0.1"
    port: int = 8787
    ffmpeg_location: str | None = None
    allowed_origins: tuple[str, ...] = DEV_ORIGINS
    allowed_hosts: tuple[str, ...] = ("127.0.0.1", "localhost", "::1", "[::1]")
    log_level: str = "INFO"
    remote: bool = False  # phone mode: accept paired VPN peers (see api/remote_guard.py)
    extra: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "Config":
        e = dict(os.environ if env is None else env)
        base = cls()
        return cls(
            data_dir=Path(e.get("MG_DATA_DIR") or base.data_dir).expanduser().resolve(),
            download_dir=Path(e.get("MG_DOWNLOAD_DIR") or base.download_dir).expanduser().resolve(),
            repository=(e.get("MG_REPOSITORY") or base.repository).lower(),
            port=int(e.get("MG_PORT") or base.port),
            ffmpeg_location=e.get("MG_FFMPEG") or None,
            allowed_origins=DEV_ORIGINS + _csv(e.get("MG_ALLOWED_ORIGINS")),
            allowed_hosts=base.allowed_hosts + _csv(e.get("MG_ALLOWED_HOSTS")),
            log_level=(e.get("MG_LOG_LEVEL") or base.log_level).upper(),
            remote=(e.get("MG_REMOTE") or "").strip().lower() in ("1", "true", "yes", "on"),
        )
