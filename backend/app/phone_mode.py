"""Phone mode: ``pythonw -m app.phone_mode`` (``phone-mode.bat`` at the repo root).

Starts in a second or two, without a browser window:
1. connects Tailscale (``VpnController``),
2. serves the app on 127.0.0.1 and on this PC's Tailscale address only, never on the LAN
   (paired phones need the code, see ``api/remote_guard.py``),
3. shows a tray icon: open on this PC, show the pairing code, quit.
Quit stops the server and disconnects Tailscale again (``--keep-vpn`` leaves it connected).
"""
from __future__ import annotations

import argparse
import ctypes
import logging
import os
import socket
import sys
import threading
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol

from .config import BACKEND_DIR, REPO_DIR, Config
from .domain import DownloaderError
from .ports import VpnController

log = logging.getLogger("phone_mode")
ICON = REPO_DIR / "assets" / "logo.jpg"


# ---------------------------------------------------------------- small ports of this module

class Notifier(Protocol):
    def info(self, title: str, text: str) -> None: ...
    def ask(self, title: str, text: str) -> bool: ...


class ServerHandle(Protocol):
    def start(self) -> None: ...
    def stop(self) -> None: ...
    def busy_jobs(self) -> int: ...


# ---------------------------------------------------------------- adapters

class WindowsNotifier:
    _MB_OK, _MB_YESNO, _MB_ICONINFO, _MB_ICONWARN, _IDYES = 0x0, 0x4, 0x40, 0x30, 6

    def info(self, title: str, text: str) -> None:
        if sys.platform == "win32":
            ctypes.windll.user32.MessageBoxW(None, text, title, self._MB_OK | self._MB_ICONINFO)
        else:
            log.info("%s: %s", title, text)

    def ask(self, title: str, text: str) -> bool:
        if sys.platform != "win32":
            return True
        return ctypes.windll.user32.MessageBoxW(None, text, title, self._MB_YESNO | self._MB_ICONWARN) == self._IDYES


def bind_sockets(hosts: list[str], port: int) -> list[socket.socket]:
    socks = []
    for host in hosts:
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        s = socket.socket(family, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE if hasattr(socket, "SO_EXCLUSIVEADDRUSE")
                     else socket.SO_REUSEADDR, 1)
        s.bind((host, port))
        s.listen(128)
        s.set_inheritable(True)
        socks.append(s)
    return socks


class UvicornServer:
    """The FastAPI app on already bound sockets, in a background thread."""

    def __init__(self, sockets: list[socket.socket], log_level: str) -> None:
        import uvicorn

        from .main import create_app

        self._app = create_app()
        self._sockets = sockets
        self._server = uvicorn.Server(uvicorn.Config(self._app, log_level=log_level.lower(),
                                                     timeout_graceful_shutdown=2, access_log=False))
        self._thread = threading.Thread(target=self._server.run, kwargs={"sockets": sockets},
                                        name="server", daemon=True)

    def start(self) -> None:
        self._thread.start()
        deadline = time.monotonic() + 30
        while not self._server.started and self._thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.05)
        if not self._server.started:
            raise DownloaderError("The server did not start. See backend/data/phone-mode.log.")

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(timeout=8)
        for s in self._sockets:
            try:
                s.close()
            except OSError:
                pass

    def busy_jobs(self) -> int:
        c = getattr(self._app.state, "container", None)
        return sum(1 for j in c.job_service.list() if not j.is_terminal) if c else 0


# ---------------------------------------------------------------- use case

@dataclass
class PhoneModeOptions:
    port: int
    keep_vpn: bool = False


class PhoneMode:
    def __init__(self, vpn: VpnController | None, notifier: Notifier, opts: PhoneModeOptions,
                 server_factory: Callable[[list[str]], ServerHandle]) -> None:
        self._vpn = vpn
        self._notify = notifier
        self._opts = opts
        self._server_factory = server_factory
        self._server: ServerHandle | None = None
        self.vpn_address: str | None = None

    def start(self) -> None:
        hosts = ["127.0.0.1"]
        if self._vpn is None:
            self._notify.info("Downloader", "Tailscale is not installed, so only this PC can use the app.")
        else:
            try:
                self._vpn.up()
                v4 = [a for a in self._vpn.addresses() if ":" not in a]
                self.vpn_address = v4[0] if v4 else None
            except DownloaderError as exc:
                self._notify.info("Downloader", f"{exc}\n\nThe app still runs on this PC.")
        if self.vpn_address:
            hosts.append(self.vpn_address)
        self._server = self._server_factory(hosts)
        self._server.start()
        log.info("phone mode on %s, port %d", ", ".join(hosts), self._opts.port)

    def may_quit(self) -> bool:
        busy = self._server.busy_jobs() if self._server else 0
        if not busy:
            return True
        return self._notify.ask("Downloader", f"{busy} download(s) are still running. Quit and cancel them?")

    def stop(self) -> None:
        if self._server:
            self._server.stop()
            self._server = None
        if self._vpn is not None and not self._opts.keep_vpn:
            self._vpn.down()

    def local_url(self, fragment: str = "") -> str:
        return f"http://127.0.0.1:{self._opts.port}/{fragment}"


# ---------------------------------------------------------------- tray (outermost layer)

def run_tray(mode: PhoneMode) -> None:
    import pystray
    from PIL import Image

    image = Image.open(ICON) if ICON.is_file() else Image.new("RGB", (64, 64), "black")
    done = threading.Event()

    def open_app(icon, _item):
        webbrowser.open(mode.local_url())

    def pair(icon, _item):
        webbrowser.open(mode.local_url("#pair"))

    def quit_app(icon, _item):
        if mode.may_quit():
            icon.visible = False
            icon.stop()
            done.set()

    title = "Downloader: phone mode" + (f" ({mode.vpn_address})" if mode.vpn_address else " (this PC only)")
    menu = pystray.Menu(
        pystray.MenuItem("Open on this PC", open_app, default=True),
        pystray.MenuItem("Pair a phone", pair),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit phone mode", quit_app),
    )
    pystray.Icon("downloader", image, title, menu).run()


def _port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _log_to_file() -> None:
    path = BACKEND_DIR / "data" / "phone-mode.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = open(path, "a", encoding="utf-8", buffering=1)
    if sys.stdout is None:  # pythonw: no console, uvicorn would crash writing to None
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream
    logging.basicConfig(level=logging.INFO, stream=stream, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--keep-vpn", action="store_true", help="leave Tailscale connected on quit")
    args = parser.parse_args(argv)

    os.environ["MG_REMOTE"] = "1"  # read by Config.from_env in create_app
    cfg = Config.from_env()
    _log_to_file()
    notifier = WindowsNotifier()
    if _port_in_use(cfg.port):  # already running (phone mode or start.bat): just show it
        webbrowser.open(f"http://127.0.0.1:{cfg.port}/")
        return 0

    from .adapters.network import TailscaleCli

    ts = TailscaleCli()
    mode = PhoneMode(ts if ts.available else None, notifier, PhoneModeOptions(cfg.port, args.keep_vpn),
                     lambda hosts: UvicornServer(bind_sockets(hosts, cfg.port), cfg.log_level))
    try:
        mode.start()
    except (DownloaderError, OSError) as exc:
        log.exception("phone mode failed to start")
        notifier.info("Downloader", f"Phone mode could not start: {exc}")
        mode.stop()
        return 1
    try:
        run_tray(mode)
    finally:
        mode.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
