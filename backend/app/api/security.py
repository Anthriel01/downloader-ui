"""Local-only hardening (pure ASGI middleware, does not buffer SSE).

* Host header must be a loopback name -> defeats DNS-rebinding.
* State-changing requests (POST/PUT/PATCH/DELETE) must come from this app's own origin or
  the Vite dev origin; ``Origin: null`` and ``Sec-Fetch-Site: cross-site/same-site`` are refused.
  Requests without Origin and without Sec-Fetch-Site (curl, scripts) are allowed - they cannot
  be forged by a web page.
"""
from __future__ import annotations

import json
from typing import Iterable

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _split_host(host: str) -> str:
    host = host.strip().lower()
    if host.startswith("["):
        return host[: host.find("]") + 1] if "]" in host else host
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


class LocalOnlyGuard:
    def __init__(self, app, allowed_origins: Iterable[str], allowed_hosts: Iterable[str]) -> None:
        self.app = app
        self.allowed_origins = {o.rstrip("/").lower() for o in allowed_origins}
        self.allowed_hosts = {h.lower() for h in allowed_hosts}

    async def _reject(self, send, status: int, detail: str) -> None:
        body = json.dumps({"detail": detail}).encode()
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []}
        host = headers.get("host", "")
        if _split_host(host) not in self.allowed_hosts:
            return await self._reject(send, 400, "Invalid Host header")
        method = scope.get("method", "GET").upper()
        if method not in SAFE_METHODS:
            origin = (headers.get("origin") or "").rstrip("/").lower()
            if origin:
                same = {f"http://{host.lower()}", f"https://{host.lower()}"}
                if origin == "null" or (origin not in self.allowed_origins and origin not in same):
                    return await self._reject(send, 403, "Cross-origin request refused")
            else:
                site = (headers.get("sec-fetch-site") or "").lower()
                if site in ("cross-site", "same-site"):
                    return await self._reject(send, 403, "Cross-site request refused")
        return await self.app(scope, receive, send)
