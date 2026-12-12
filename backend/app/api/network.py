"""/api/network (links + data policy), /api/remote (phone pairing, this PC only), deliveries."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from ..container import Container
from ..domain import DataPolicy, NetworkSnapshot
from .deps import get_container, get_data_policy, get_network_snapshot, is_local_request

router = APIRouter(prefix="/api", tags=["network"])


@router.get("/network")
def network(net: NetworkSnapshot = Depends(get_network_snapshot),
            policy: DataPolicy = Depends(get_data_policy)) -> dict:
    return {
        "pc": net.pc.value,
        "client": net.client.value,
        "path": net.path.value,
        "relay": net.relay,
        "policy": policy.to_public(),
    }


def _local_only(request: Request) -> Container:
    if not is_local_request(request):
        raise HTTPException(403, "Pairing details are only shown on the PC itself")
    return get_container(request)


@router.get("/remote")
def remote_info(c: Container = Depends(_local_only)) -> dict:
    vpn = c.vpn
    up = bool(vpn and vpn.is_up())
    return {
        "enabled": c.config.remote,
        "vpn": "missing" if vpn is None else ("up" if up else "down"),
        "addresses": vpn.addresses() if up else [],
        "dns_name": vpn.dns_name() if up else None,
        "port": c.config.port,
        "code": c.access_codes.get(),
    }


@router.post("/remote/rotate")
def rotate_code(c: Container = Depends(_local_only)) -> dict:
    return {"code": c.access_codes.rotate()}


@router.post("/jobs/{job_id}/items/{item_id}/delivered")
def item_delivered(job_id: str, item_id: str, c: Container = Depends(get_container)) -> dict:
    """The phone saved this file. The PC copy is deleted unless Settings keep it."""
    return c.delivery.delivered(job_id, item_id).to_public()
