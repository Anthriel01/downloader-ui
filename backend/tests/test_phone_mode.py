"""Phone mode orchestration with fakes (no Tailscale, no sockets, no tray)."""
from __future__ import annotations

from app.domain import DownloaderError
from app.phone_mode import PhoneMode, PhoneModeOptions


class FakeVpn:
    def __init__(self, fail: bool = False):
        self.fail, self.calls = fail, []

    def is_up(self):
        return "up" in self.calls

    def up(self):
        self.calls.append("up")
        if self.fail:
            raise DownloaderError("no login")

    def down(self):
        self.calls.append("down")

    def addresses(self):
        return ["fd7a::5", "100.90.1.2"]

    def dns_name(self):
        return "pc.ts.net"


class FakeNotifier:
    def __init__(self, answer=True):
        self.answer, self.messages = answer, []

    def info(self, title, text):
        self.messages.append(text)

    def ask(self, title, text):
        self.messages.append(text)
        return self.answer


class FakeServer:
    def __init__(self, hosts, busy=0):
        self.hosts, self.busy, self.state = hosts, busy, "new"

    def start(self):
        self.state = "started"

    def stop(self):
        self.state = "stopped"

    def busy_jobs(self):
        return self.busy


def _mode(vpn, notifier=None, keep=False, busy=0):
    servers = []

    def factory(hosts):
        servers.append(FakeServer(hosts, busy))
        return servers[-1]

    return PhoneMode(vpn, notifier or FakeNotifier(), PhoneModeOptions(8787, keep), factory), servers


def test_start_binds_loopback_and_vpn_ipv4_then_disconnects_on_stop():
    vpn = FakeVpn()
    mode, servers = _mode(vpn)
    mode.start()
    assert servers[0].hosts == ["127.0.0.1", "100.90.1.2"] and servers[0].state == "started"
    mode.stop()
    assert servers[0].state == "stopped" and vpn.calls == ["up", "down"]


def test_keep_vpn_leaves_it_connected():
    vpn = FakeVpn()
    mode, _ = _mode(vpn, keep=True)
    mode.start()
    mode.stop()
    assert vpn.calls == ["up"]


def test_vpn_failure_still_serves_this_pc():
    notifier = FakeNotifier()
    mode, servers = _mode(FakeVpn(fail=True), notifier)
    mode.start()
    assert servers[0].hosts == ["127.0.0.1"] and "no login" in notifier.messages[0]


def test_without_tailscale():
    mode, servers = _mode(None)
    mode.start()
    mode.stop()
    assert servers[0].hosts == ["127.0.0.1"]


def test_quit_asks_only_while_busy():
    mode, _ = _mode(FakeVpn(), FakeNotifier(answer=False), busy=2)
    mode.start()
    assert mode.may_quit() is False
    idle, _ = _mode(FakeVpn(), FakeNotifier(answer=False), busy=0)
    idle.start()
    assert idle.may_quit() is True
