"""/api/extensions and /api/runs."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..services import ExtensionRunService
from .deps import get_run_service

router = APIRouter(prefix="/api", tags=["extensions"])


class StartRunIn(BaseModel):
    params: dict[str, Any] = Field(default_factory=dict)


@router.get("/extensions")
def list_extensions(svc: ExtensionRunService = Depends(get_run_service)) -> list[dict]:
    return [m.to_public() for m in svc.manifests()]


@router.post("/extensions/{ext_id}/runs")
def start_run(ext_id: str, body: StartRunIn, svc: ExtensionRunService = Depends(get_run_service)) -> dict:
    try:
        run = svc.start(ext_id, body.params)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    return run.to_public()


@router.get("/runs")
def list_runs(svc: ExtensionRunService = Depends(get_run_service)) -> list[dict]:
    return [r.to_public() for r in svc.list()]


@router.get("/runs/{run_id}")
def get_run(run_id: str, svc: ExtensionRunService = Depends(get_run_service)) -> dict:
    return svc.get(run_id).to_public()


@router.post("/runs/{run_id}/cancel")
def cancel_run(run_id: str, svc: ExtensionRunService = Depends(get_run_service)) -> dict:
    return svc.cancel(run_id).to_public()


@router.delete("/runs/{run_id}", status_code=204)
def delete_run(run_id: str, svc: ExtensionRunService = Depends(get_run_service)) -> Response:
    svc.delete(run_id)
    return Response(status_code=204)


@router.get("/runs/{run_id}/artifacts/{index}")
def run_artifact(run_id: str, index: int, svc: ExtensionRunService = Depends(get_run_service)) -> FileResponse:
    path = svc.artifact(run_id, index)
    return FileResponse(path, filename=path.name, content_disposition_type="attachment")


@router.post("/runs/{run_id}/open-folder", status_code=204)
def open_run_folder(run_id: str, svc: ExtensionRunService = Depends(get_run_service)) -> Response:
    svc.open_folder(run_id)
    return Response(status_code=204)
