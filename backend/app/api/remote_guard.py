"""Who may talk to the server (pure ASGI, does not buffer SSE).

* This PC (loopback peer)  -> ``LocalOnlyGuard`` rules, unchanged.
* A VPN peer (Tailscale)   -> only in phone mode, and only with the pairing code
  (``Authorization: Bearer <code>``, or ``?key=<code>`` on GET for <img>/<video>/downloads).
  The code is not a cookie, so a web page cannot make the browser send it: no CSRF, and the
  Host header is irrelevant (DNS rebinding cannot add the code either).
* Anyone else              -> 403. The server never listens on the LAN, this is a second wall.
"""
from __future__ import annotations

import hmac
import json
from typing import Callable
from urllib.parse import parse_qs

from ..adapters.network import is_tailnet_address, normalize_code
from .security import LocalOnlyGuard

_LOOPBACK = {"127.0.0.1", "::1", "localhost", "testclient"}
# Origins the phone app's WebView uses (Capacitor), allowed to read responses cross-origin.
APP_ORIGINS = ("http://localhost", "https://localhost", "capacitor://localhost")
_CORS_HEADERS = "authorization, content-type, x-client-network"


def _peer(scope) -> str:
    client = scope.get("client") or ("", 0)
    return str(client[0] or "")


class AccessGuard:
    def __init__(self, app, *, allowed_origins, allowed_hosts, remote_enabled: Callable[[], bool],
                 access_code: Callable[[], str], app_origins=APP_ORIGINS) -> None:
        self.app = app
        self.local = LocalOnlyGuard(app, allowed_origins, allowed_hosts)
        self.remote_enabled = remote_enabled
        self.access_code = access_code
        self.app_origins = {o.lower() for o in app_origins}

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        peer = _peer(scope)
        if peer in _LOOPBACK:
            return await self.local(scope, receive, send)
        if not (is_tailnet_address(peer) and self.remote_enabled()):
            return await _reply(send, 403, "Not allowed from this network")
        return await self._remote(scope, receive, send)

    async def _remote(self, scope, receive, send):
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []}
        origin = (headers.get("origin") or "").rstrip("/").lower()
        cors = self._cors(origin)
        method = scope.get("method", "GET").upper()
        if method == "OPTIONS":  # CORS preflight carries no credentials
            return await _reply(send, 204, None, cors + [
                (b"access-control-allow-methods", b"GET, POST, PUT, DELETE, OPTIONS"),
                (b"access-control-allow-headers", _CORS_HEADERS.encode()),
                (b"access-control-max-age", b"600"),
            ])
        if not self._authorized(scope, headers, method):
            return await _reply(send, 401, "Pairing code missing or wrong. Pair the phone again in Settings.", cors)

        async def send_with_cors(message):
            if message["type"] == "http.response.start" and cors:
                message = dict(message, headers=list(message.get("headers") or []) + cors)
            await send(message)

        return await self.app(scope, receive, send_with_cors)

    def _cors(self, origin: str) -> list[tuple[bytes, bytes]]:
        if origin not in self.app_origins:
            return []
        return [(b"access-control-allow-origin", origin.encode()), (b"vary", b"Origin"),
                (b"access-control-expose-headers", b"content-disposition, content-length, content-range")]

    def _authorized(self, scope, headers: dict[str, str], method: str) -> bool:
        given = ""
        auth = headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            given = auth[7:]
        elif method in ("GET", "HEAD"):
            query = parse_qs((scope.get("query_string") or b"").decode("latin-1"))
            given = (query.get("key") or [""])[0]
        given = normalize_code(given)
        expected = normalize_code(self.access_code())
        return bool(given) and hmac.compare_digest(given.encode(), expected.encode())


async def _reply(send, status: int, detail: str | None, extra: list[tuple[bytes, bytes]] | None = None) -> None:
    body = b"" if detail is None else json.dumps({"detail": detail}).encode()
    headers = [(b"content-length", str(len(body)).encode())] + (extra or [])
    if body:
        headers.append((b"content-type", b"application/json"))
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})
