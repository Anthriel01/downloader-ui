"""Domain model for the extension (plugin) system. No I/O."""
from __future__ import annotations

from dataclasses import dataclass, field, fields
from enum import Enum
from typing import Any

from .models import utcnow_iso

LOG_LIMIT = 200


@dataclass(frozen=True)
class ExtensionField:
    name: str
    label: str
    type: str  # "text" | "url" | "number" | "textarea"
    required: bool = False
    default: str | int | float | None = None
    help: str | None = None
    min: float | None = None
    max: float | None = None
    placeholder: str | None = None

    def to_public(self) -> dict[str, Any]:
        return {f.name: getattr(self, f.name) for f in fields(self)}


@dataclass(frozen=True)
class ExtensionManifest:
    id: str
    name: str
    description: str
    fields: tuple[ExtensionField, ...] = ()

    def to_public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "fields": [f.to_public() for f in self.fields],
        }

    def validate_params(self, params: dict[str, Any]) -> dict[str, Any]:
        """Apply defaults, coerce types, enforce required/min/max. Raises ValueError."""
        params = dict(params or {})
        out: dict[str, Any] = {}
        for f in self.fields:
            value = params.get(f.name)
            if isinstance(value, str):
                value = value.strip() if f.type != "textarea" else value
            if value is None or value == "":
                if f.required:
                    raise ValueError(f"'{f.label}' is required")
                value = f.default
            if f.type == "number" and value is not None:
                if isinstance(value, bool):
                    raise ValueError(f"'{f.label}' must be a whole number")
                try:
                    num = float(value)
                except (TypeError, ValueError):
                    raise ValueError(f"'{f.label}' must be a whole number") from None
                if not num.is_integer():  # all number fields are counts
                    raise ValueError(f"'{f.label}' must be a whole number")
                if f.min is not None and num < f.min:
                    raise ValueError(f"'{f.label}' must be at least {f.min:g}")
                if f.max is not None and num > f.max:
                    raise ValueError(f"'{f.label}' must be at most {f.max:g}")
                value = int(num) if num.is_integer() else num
            elif value is not None:
                value = str(value)
                if f.type == "textarea" and f.required and not value.strip():
                    raise ValueError(f"'{f.label}' is required")
            out[f.name] = value
        return out


class RunStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def is_terminal(self) -> bool:
        return self in (RunStatus.DONE, RunStatus.FAILED, RunStatus.CANCELLED)


@dataclass
class Artifact:
    index: int
    name: str
    size_bytes: int
    path: str  # internal

    def to_public(self) -> dict[str, Any]:
        return {"index": self.index, "name": self.name, "size_bytes": self.size_bytes}


@dataclass
class Run:
    id: str
    ext_id: str
    params: dict[str, Any]
    status: RunStatus = RunStatus.QUEUED
    progress: float = 0.0
    message: str | None = None
    log: list[str] = field(default_factory=list)
    artifacts: list[Artifact] = field(default_factory=list)
    result: dict[str, Any] | None = None
    error: str | None = None
    created_at: str = field(default_factory=utcnow_iso)
    finished_at: str | None = None
    output_dir: str | None = None  # internal

    @property
    def is_terminal(self) -> bool:
        return self.status.is_terminal

    def append_log(self, line: str) -> None:
        self.log.append(line)
        if len(self.log) > LOG_LIMIT:
            del self.log[: len(self.log) - LOG_LIMIT]

    def finish(self, status: RunStatus, error: str | None = None) -> None:
        self.status = status
        self.error = error
        self.finished_at = utcnow_iso()

    def to_public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "ext_id": self.ext_id,
            "status": self.status.value,
            "params": self.params,
            "progress": round(float(self.progress), 1),
            "message": self.message,
            "log": list(self.log[-LOG_LIMIT:]),
            "artifacts": [a.to_public() for a in self.artifacts],
            "result": self.result,
            "error": self.error,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
        }

    def to_record(self) -> dict[str, Any]:
        data = {f.name: getattr(self, f.name) for f in fields(self) if f.name != "artifacts"}
        data["status"] = self.status.value
        data["artifacts"] = [{"index": a.index, "name": a.name, "size_bytes": a.size_bytes, "path": a.path}
                             for a in self.artifacts]
        return data

    @classmethod
    def from_record(cls, data: dict[str, Any]) -> "Run":
        known = {f.name for f in fields(cls)}
        clean = {k: v for k, v in data.items() if k in known}
        clean["status"] = RunStatus(clean.get("status", "queued"))
        clean["artifacts"] = [Artifact(**a) for a in clean.get("artifacts", [])]
        return cls(**clean)
