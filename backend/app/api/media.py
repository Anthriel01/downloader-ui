"""/api/probe - what is behind a link (title, duration, ...) without downloading."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ..domain import ExtractionError
from ..services import ProbeService
from .deps import get_probe_service

router = APIRouter(prefix="/api", tags=["media"])

# The link itself is the problem (422); anything else is the site / network failing (502).
_CLIENT_CODES = {"unsupported", "no_media", "playlist", "not_found"}


class ProbeIn(BaseModel):
    url: str = Field(..., max_length=4000)


@router.post("/probe", response_model=None)
def probe(body: ProbeIn, svc: ProbeService = Depends(get_probe_service)) -> dict | JSONResponse:
    try:
        return svc.probe(body.url).to_public()
    except ValueError as exc:
        return JSONResponse({"detail": str(exc), "code": "invalid_url"}, status_code=422)
    except ExtractionError as exc:
        status = 422 if exc.code in _CLIENT_CODES else 502
        return JSONResponse({"detail": str(exc), "code": exc.code}, status_code=status)
