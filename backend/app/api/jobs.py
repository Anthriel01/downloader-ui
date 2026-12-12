"""/api/jobs, /api/zip - thin HTTP layer over JobService / ZipService."""
from __future__ import annotations

import os
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from ..domain import DataPolicy, NotFound, Quality
from ..services import JobService, ThumbnailService, ZipService
from ..services.job_service import CreateResult
from .deps import get_container, get_data_policy, get_job_service, get_thumbnails, get_zip_service

router = APIRouter(prefix="/api", tags=["jobs"])

QualityLiteral = Literal["best", "1080p", "720p", "480p", "audio"]
MAX_UPLOAD_BYTES = 2 * 1024 * 1024


class CreateJobsIn(BaseModel):
    urls: list[str] = Field(default_factory=list, max_length=5000)
    quality: QualityLiteral = "best"


def _create_out(result: CreateResult) -> dict:
    return {
        "batch_id": result.batch_id,
        "jobs": [j.to_public() for j in result.jobs],
        "rejected": [r.to_public() for r in result.rejected],
        "reused": [j.to_public() for j in result.reused],
    }


def _create(request: Request, svc: JobService, policy: DataPolicy, chunks: list[str], quality: str) -> dict:
    """With the data saver on: quality is capped, the smallest formats are picked, and links that are
    already downloaded in that quality are reused instead of fetched again."""
    history = get_container(request).history if policy.saver else None
    return _create_out(svc.create_from_text(chunks, policy.cap(Quality(quality)), data_saver=policy.saver,
                                            history=history))


@router.post("/jobs")
def create_jobs(body: CreateJobsIn, request: Request, svc: JobService = Depends(get_job_service),
                policy: DataPolicy = Depends(get_data_policy)) -> dict:
    return _create(request, svc, policy, body.urls, body.quality)


def _decode(raw: bytes) -> str:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1254", errors="replace")  # legacy Windows (Turkish) notepad files


@router.post("/jobs/upload")
async def upload_jobs(request: Request, file: UploadFile = File(...), quality: str = Form("best"),
                      svc: JobService = Depends(get_job_service),
                      policy: DataPolicy = Depends(get_data_policy)) -> dict:
    if quality not in ("best", "1080p", "720p", "480p", "audio"):
        raise HTTPException(422, "quality must be one of best, 1080p, 720p, 480p, audio")
    name = (file.filename or "").lower()
    if name and not name.endswith(".txt"):
        raise HTTPException(415, "Only .txt files are accepted")
    raw = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File too large (max 2 MB)")
    if b"\x00" in raw[:4096] and not raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        raise HTTPException(415, "This does not look like a text file")
    return _create(request, svc, policy, [_decode(raw)], quality)


@router.get("/jobs")
def list_jobs(svc: JobService = Depends(get_job_service)) -> list[dict]:
    return [j.to_public() for j in svc.list()]


@router.delete("/jobs", status_code=204)
def clear_jobs(finished: bool = Query(False), svc: JobService = Depends(get_job_service)) -> Response:
    if not finished:
        raise HTTPException(400, "Use DELETE /api/jobs?finished=true to clear finished jobs")
    svc.clear_finished()
    return Response(status_code=204)


@router.get("/jobs/{job_id}")
def get_job(job_id: str, svc: JobService = Depends(get_job_service)) -> dict:
    return svc.get(job_id).to_public()


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str, svc: JobService = Depends(get_job_service)) -> dict:
    return svc.cancel(job_id).to_public()


@router.post("/jobs/{job_id}/retry")
def retry_job(job_id: str, svc: JobService = Depends(get_job_service)) -> dict:
    return svc.retry(job_id).to_public()


@router.delete("/jobs/{job_id}", status_code=204)
def delete_job(job_id: str, svc: JobService = Depends(get_job_service)) -> Response:
    svc.delete(job_id)
    return Response(status_code=204)


@router.get("/jobs/{job_id}/items/{item_id}/file")
def item_file(job_id: str, item_id: str, svc: JobService = Depends(get_job_service)) -> FileResponse:
    path = svc.item_file(job_id, item_id)
    return FileResponse(path, filename=path.name, content_disposition_type="attachment")


@router.get("/jobs/{job_id}/thumbnail")
def job_thumbnail(job_id: str, svc: JobService = Depends(get_job_service),
                  thumbs: ThumbnailService = Depends(get_thumbnails)) -> FileResponse:
    job = svc.get(job_id)
    first_image = next((i for i in job.items if i.kind.value == "image"), None)
    return _thumb_response(thumbs, job, first_image if not job.thumbnail_source else None)


@router.get("/jobs/{job_id}/items/{item_id}/thumbnail")
def item_thumbnail(job_id: str, item_id: str, svc: JobService = Depends(get_job_service),
                   thumbs: ThumbnailService = Depends(get_thumbnails)) -> FileResponse:
    job = svc.get(job_id)
    item = job.item(item_id)
    if item is None:
        raise HTTPException(404, "Item not found")
    return _thumb_response(thumbs, job, item)


def _thumb_response(thumbs: ThumbnailService, job, item) -> FileResponse:
    try:
        path, media_type = thumbs.get(job, item)
    except NotFound:
        raise
    except Exception:
        raise HTTPException(502, "Could not fetch thumbnail") from None
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "private, max-age=86400"})


def _zip_response(zips: ZipService, job_ids: list[str]) -> FileResponse:
    path, name = zips.build(job_ids)
    return FileResponse(path, filename=name, media_type="application/zip", content_disposition_type="attachment",
                        background=BackgroundTask(_silent_unlink, str(path)))


def _silent_unlink(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


@router.get("/jobs/{job_id}/zip")
def job_zip(job_id: str, zips: ZipService = Depends(get_zip_service)) -> FileResponse:
    return _zip_response(zips, [job_id])


@router.get("/zip")
def jobs_zip(job_ids: str = Query(..., description="comma separated job ids"),
             zips: ZipService = Depends(get_zip_service)) -> FileResponse:
    ids = list(dict.fromkeys(i.strip() for i in job_ids.split(",") if i.strip()))
    if not ids:
        raise HTTPException(400, "job_ids is empty")
    return _zip_response(zips, ids)


@router.post("/jobs/{job_id}/open-folder", status_code=204)
def open_folder(job_id: str, svc: JobService = Depends(get_job_service)) -> Response:
    svc.open_folder(job_id)
    return Response(status_code=204)
