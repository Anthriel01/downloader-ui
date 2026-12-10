"""GET /api/events - Server-Sent Events (snapshot, then live changes, heartbeat)."""
from __future__ import annotations

import json
from typing import Any, AsyncIterator, Awaitable, Callable

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from ..container import Container
from ..ports import EventSource
from .deps import get_container

router = APIRouter(prefix="/api", tags=["events"])


def sse_frame(name: str, data: str) -> str:
    return f"event: {name}\ndata: {data}\n\n"


def _json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False)


async def sse_stream(c: Container, is_disconnected: Callable[[], Awaitable[bool]],
                     heartbeat_s: float | None = None) -> AsyncIterator[str]:
    hb = heartbeat_s or c.heartbeat_s
    source: EventSource = c.broker
    sub = source.subscribe()  # subscribe before the snapshot so nothing is missed
    try:
        yield "retry: 3000\n\n"
        for job in c.job_service.list():
            yield sse_frame("job", _json(job.to_public()))
        for run in c.run_service.list():
            yield sse_frame("run", _json(run.to_public()))
        while True:
            if await is_disconnected():
                break
            ev = await sub.next(hb)
            if ev is None:
                yield ": heartbeat\n\n"
                continue
            yield sse_frame(*ev)
            if sub.overflowed:
                break  # client too slow; it reconnects and gets a fresh snapshot
    finally:
        sub.close()


@router.get("/events")
async def events(request: Request, c: Container = Depends(get_container)) -> StreamingResponse:
    return StreamingResponse(
        sse_stream(c, request.is_disconnected),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )
