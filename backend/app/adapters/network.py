"""Network adapters: Windows link cost, Tailscale (peer path + connect/disconnect), pairing code.

Every probe is defensive: a missing tool or an odd answer becomes ``UNKNOWN``, never an error,
so the app works the same on any network and without Tailscale.
"""
from __future__ import annotations

import ipaddress
import json
import logging
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

from ..domain import DownloaderError, LinkCost, PeerPath

log = logging.getLogger(__name__)

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
Runner = Callable[[list[str], float], tuple[int, str]]


def run_quiet(cmd: list[str], timeout: float) -> tuple[int, str]:
    """``(returncode, stdout)`` without a console window; (-1, "") if the tool is missing or hangs."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=_NO_WINDOW,
                           encoding="utf-8", errors="replace")
        return p.returncode, p.stdout or ""
    except (OSError, subprocess.SubprocessError):
        return -1, ""


class _Cached:
    """Value recomputed at most every ``ttl`` seconds; the slow call runs outside the lock."""

    def __init__(self, ttl: float, compute: Callable[[], Any], clock: Callable[[], float] = time.monotonic) -> None:
        self._ttl, self._compute, self._clock = ttl, compute, clock
        self._value: Any = None
        self._at = float("-inf")
        self._lock = threading.Lock()

    def get(self) -> Any:
        with self._lock:
            if self._clock() - self._at < self._ttl:
                return self._value
        value = self._compute()
        with self._lock:
            self._value, self._at = value, self._clock()
        return value


# ---------------------------------------------------------------- PC link cost

_WINRT_COST = (
    "$p=[Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,"
    "ContentType=WindowsRuntime]::GetInternetConnectionProfile();"
    "if($p){$c=$p.GetConnectionCost();\"$($c.NetworkCostType)|$($c.Roaming)|$($c.ApproachingDataLimit)\"}"
)


def parse_windows_cost(output: str) -> LinkCost:
    """``Unrestricted|False|False`` -> FREE; ``Fixed``/``Variable`` or roaming -> METERED."""
    parts = [p.strip().lower() for p in output.strip().split("|")]
    if not parts or not parts[0]:
        return LinkCost.UNKNOWN
    kind = parts[0]
    roaming = len(parts) > 1 and parts[1] == "true"
    if kind in ("fixed", "variable") or roaming:
        return LinkCost.METERED
    if kind == "unrestricted":
        return LinkCost.FREE
    return LinkCost.UNKNOWN


class WindowsNetworkCostProbe:
    """Asks Windows whether the current internet connection is metered.

    Windows marks mobile broadband and most phone hotspots as metered by itself; any Wi-Fi can be
    marked by hand (Settings > Network > Wi-Fi > the network > Metered connection).
    """

    def __init__(self, ttl: float = 60.0, runner: Runner = run_quiet) -> None:
        self._runner = runner
        self._cache = _Cached(ttl, self._read)

    def _read(self) -> LinkCost:
        if sys.platform != "win32" and self._runner is run_quiet:
            return LinkCost.UNKNOWN
        code, out = self._runner(["powershell", "-NoProfile", "-NonInteractive", "-Command", _WINRT_COST], 8.0)
        return parse_windows_cost(out) if code == 0 else LinkCost.UNKNOWN

    def cost(self) -> LinkCost:
        return self._cache.get()


class FixedNetworkCostProbe:
    def __init__(self, cost: LinkCost = LinkCost.UNKNOWN) -> None:
        self._cost = cost

    def cost(self) -> LinkCost:
        return self._cost


# ---------------------------------------------------------------- Tailscale

TAILNET_V4 = ipaddress.ip_network("100.64.0.0/10")
TAILNET_V6 = ipaddress.ip_network("fd7a:115c:a1e0::/48")


def is_tailnet_address(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address.split("%")[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip in (TAILNET_V4 if ip.version == 4 else TAILNET_V6)


def find_tailscale() -> str | None:
    found = shutil.which("tailscale")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if base and (Path(base) / "Tailscale" / "tailscale.exe").is_file():
            return str(Path(base) / "Tailscale" / "tailscale.exe")
    return None


def peer_path_from_status(status: dict[str, Any], address: str) -> tuple[PeerPath, str | None]:
    """Find the peer that owns ``address`` in ``tailscale status --json`` and read its route."""
    for peer in (status.get("Peer") or {}).values():
        if address not in (peer.get("TailscaleIPs") or []):
            continue
        if peer.get("CurAddr"):
            return PeerPath.DIRECT, None
        if peer.get("PeerRelay"):  # a peer relay is still another machine in between
            return PeerPath.RELAY, str(peer.get("PeerRelay"))
        if peer.get("Relay"):
            return PeerPath.RELAY, str(peer.get("Relay"))
        return PeerPath.UNKNOWN, None
    return PeerPath.UNKNOWN, None


class TailscaleCli:
    """``PeerPathProbe`` + ``VpnController`` over the ``tailscale`` command line."""

    def __init__(self, exe: str | None = None, runner: Runner = run_quiet, status_ttl: float = 5.0) -> None:
        self._exe = exe or find_tailscale()
        self._runner = runner
        self._status = _Cached(status_ttl, self._read_status)

    @property
    def available(self) -> bool:
        return self._exe is not None

    def _run(self, *args: str, timeout: float = 10.0) -> tuple[int, str]:
        if not self._exe:
            return -1, ""
        return self._runner([self._exe, *args], timeout)

    def _read_status(self) -> dict[str, Any]:
        code, out = self._run("status", "--json", timeout=6.0)
        if code not in (0, 1) or not out.strip():  # exit 1 while stopped, still prints JSON
            return {}
        try:
            data = json.loads(out)
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}

    # PeerPathProbe
    def path_to(self, address: str) -> tuple[PeerPath, str | None]:
        if not is_tailnet_address(address):
            return PeerPath.UNKNOWN, None
        return peer_path_from_status(self._status.get(), address)

    # VpnController
    def is_up(self) -> bool:
        return self._read_status().get("BackendState") == "Running"

    def up(self) -> None:
        if not self._exe:
            raise DownloaderError("Tailscale is not installed. Get it from tailscale.com/download.")
        code, _ = self._run("up", timeout=30.0)
        if code != 0 or not self.is_up():
            raise DownloaderError("Tailscale could not connect. Open the Tailscale app and sign in once.")

    def down(self) -> None:
        self._run("down", timeout=15.0)

    def addresses(self) -> list[str]:
        status = self._read_status()
        ips = list(status.get("TailscaleIPs") or (status.get("Self") or {}).get("TailscaleIPs") or [])
        return sorted(ips, key=lambda a: ":" in a)

    def dns_name(self) -> str | None:
        name = ((self._read_status().get("Self") or {}).get("DNSName") or "").rstrip(".")
        return name or None


class NoPeerPathProbe:
    def path_to(self, address: str) -> tuple[PeerPath, str | None]:
        return PeerPath.UNKNOWN, None


# ---------------------------------------------------------------- pairing code

_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I: easy to type on a phone


def new_code(length: int = 12) -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(length))


def normalize_code(value: str) -> str:
    return "".join(ch for ch in (value or "").upper() if ch.isalnum())


class FileAccessCodeStore:
    """Phone pairing code in ``data/remote.json`` (the data folder is git-ignored)."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._code: str | None = None

    def _write(self, code: str) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"code": code}), encoding="utf-8")
        os.replace(tmp, self._path)

    def get(self) -> str:
        with self._lock:
            if self._code:
                return self._code
            try:
                code = normalize_code(json.loads(self._path.read_text(encoding="utf-8")).get("code", ""))
            except (OSError, ValueError, AttributeError):
                code = ""
            if len(code) < 8:
                code = new_code()
                self._write(code)
            self._code = code
            return code

    def rotate(self) -> str:
        with self._lock:
            self._code = new_code()
            self._write(self._code)
            return self._code


class InMemoryAccessCodeStore:
    def __init__(self, code: str = "TESTCODE2345") -> None:
        self._code = code

    def get(self) -> str:
        return self._code

    def rotate(self) -> str:
        self._code = new_code()
        return self._code
