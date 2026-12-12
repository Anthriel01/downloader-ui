"""HTTP layer: thin routers, no business logic."""
from fastapi import APIRouter

from . import events, extensions, jobs, media, network, system


def api_router() -> APIRouter:
    router = APIRouter()
    for module in (system, jobs, events, extensions, media, network):
        router.include_router(module.router)
    return router


__all__ = ["api_router"]
