"""Phone mode: data policy, network probes, VPN access guard, deliveries. No network."""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.adapters.network import (
    FileAccessCodeStore,
    FixedNetworkCostProbe,
    TailscaleCli,
    WindowsNetworkCostProbe,
    is_tailnet_address,
    normalize_code,
    parse_windows_cost,
    peer_path_from_status,
)
from app.adapters.ytdlp_extractor import format_sort
from app.adapters.ytdlp_sizes import size_estimates
from app.domain import DataPolicy, LinkCost, NetworkSnapshot, PeerPath, Quality
from app.main import create_app
from app.services import DataPolicyService, NetworkService, parse_client_cost

from conftest import make_container, wait_sync

PHONE = ("100.101.10.20", 41000)
LAN = ("192.168.1.50", 41000)


# ---------------------------------------------------------------- policy

def _policy(saver: bool, cap: Quality | None) -> DataPolicy:
    return DataPolicy(saver=saver, reason="", quality_cap=cap, smallest_formats=saver, previews=not saver,
                      confirm_above_bytes=None)


@pytest.mark.parametrize("requested,cap,expected", [
    (Quality.BEST, Quality.P720, Quality.P720),
    (Quality.P1080, Quality.P720, Quality.P720),
    (Quality.P480, Quality.P720, Quality.P480),
    (Quality.AUDIO, Quality.P720, Quality.AUDIO),
    (Quality.BEST, Quality.AUDIO, Quality.AUDIO),
])
def test_cap_lowers_quality_only(requested, cap, expected):
    assert _policy(True, cap).cap(requested) == expected


def test_cap_is_a_no_op_without_saver():
    assert _policy(False, Quality.P480).cap(Quality.BEST) == Quality.BEST


class _Store:
    def __init__(self, **kw):
        from app.domain import Settings
        self.s = Settings(download_dir="x", **kw)

    def get(self):
        return self.s


@pytest.mark.parametrize("mode,pc,client,path,active", [
    ("auto", LinkCost.FREE, LinkCost.FREE, PeerPath.DIRECT, False),
    ("auto", LinkCost.METERED, LinkCost.FREE, PeerPath.DIRECT, True),     # PC on a hotspot or metered Wi-Fi
    ("auto", LinkCost.FREE, LinkCost.METERED, PeerPath.DIRECT, True),     # phone on mobile data
    ("auto", LinkCost.UNKNOWN, LinkCost.UNKNOWN, PeerPath.UNKNOWN, False),
    ("on", LinkCost.FREE, LinkCost.FREE, PeerPath.LOCAL, True),
    ("off", LinkCost.METERED, LinkCost.METERED, PeerPath.RELAY, False),
])
def test_policy_modes(mode, pc, client, path, active):
    p = DataPolicyService(_Store(data_saver=mode, saver_quality="480p", confirm_above_mb=50)).policy(
        NetworkSnapshot(pc=pc, client=client, path=path))
    assert p.saver is active
    assert p.quality_cap == (Quality.P480 if active else None)
    assert p.previews is (not active)
    assert p.confirm_above_bytes == (50 * 1024 * 1024 if active else None)


def test_confirm_zero_means_never_ask():
    p = DataPolicyService(_Store(data_saver="on", confirm_above_mb=0)).policy(
        NetworkSnapshot(LinkCost.FREE, LinkCost.FREE, PeerPath.LOCAL))
    assert p.saver and p.confirm_above_bytes is None


def test_client_header_parsing():
    assert parse_client_cost("cellular") == LinkCost.METERED
    assert parse_client_cost("WiFi") == LinkCost.FREE
    assert parse_client_cost(None) == LinkCost.UNKNOWN


class _Peers:
    def path_to(self, address):
        return PeerPath.RELAY, "fra"


def test_network_service_local_and_remote():
    svc = NetworkService(FixedNetworkCostProbe(LinkCost.METERED), _Peers())
    local = svc.snapshot("127.0.0.1", "cellular")
    assert local.path == PeerPath.LOCAL and local.client == LinkCost.METERED  # the PC's own link
    remote = svc.snapshot("100.101.10.20", "wifi")
    assert (remote.pc, remote.client, remote.path, remote.relay) == (LinkCost.METERED, LinkCost.FREE,
                                                                     PeerPath.RELAY, "fra")


# ---------------------------------------------------------------- adapters

@pytest.mark.parametrize("out,cost", [
    ("Unrestricted|False|False\n", LinkCost.FREE),
    ("Fixed|False|False", LinkCost.METERED),
    ("Variable|False|True", LinkCost.METERED),
    ("Unrestricted|True|False", LinkCost.METERED),  # roaming
    ("Unknown|False|False", LinkCost.UNKNOWN),
    ("", LinkCost.UNKNOWN),
])
def test_parse_windows_cost(out, cost):
    assert parse_windows_cost(out) == cost


def test_windows_probe_caches_and_survives_failure():
    calls = []

    def runner(cmd, timeout):
        calls.append(cmd)
        return 1, ""

    probe = WindowsNetworkCostProbe(ttl=60, runner=runner)
    assert probe.cost() == LinkCost.UNKNOWN and probe.cost() == LinkCost.UNKNOWN
    assert len(calls) == 1


def test_tailnet_ranges():
    assert is_tailnet_address("100.86.220.112")
    assert is_tailnet_address("fd7a:115c:a1e0::9335:dc71")
    assert is_tailnet_address("::ffff:100.64.0.1")
    assert not is_tailnet_address("192.168.1.5")
    assert not is_tailnet_address("100.128.0.1")
    assert not is_tailnet_address("nonsense")


STATUS = {
    "BackendState": "Running",
    "TailscaleIPs": ["100.86.220.112", "fd7a::1"],
    "Self": {"DNSName": "pc.tail.ts.net."},
    "Peer": {
        "a": {"TailscaleIPs": ["100.101.10.20"], "CurAddr": "192.168.43.1:41641", "Relay": "fra"},
        "b": {"TailscaleIPs": ["100.101.10.21"], "CurAddr": "", "Relay": "nue"},
        "c": {"TailscaleIPs": ["100.101.10.22"], "CurAddr": "", "Relay": ""},
    },
}


def test_peer_path_from_status():
    assert peer_path_from_status(STATUS, "100.101.10.20") == (PeerPath.DIRECT, None)
    assert peer_path_from_status(STATUS, "100.101.10.21") == (PeerPath.RELAY, "nue")
    assert peer_path_from_status(STATUS, "100.101.10.22") == (PeerPath.UNKNOWN, None)
    assert peer_path_from_status(STATUS, "100.101.10.99") == (PeerPath.UNKNOWN, None)


def test_tailscale_cli_with_fake_runner():
    seen = []

    def runner(cmd, timeout):
        seen.append(cmd[1:])
        return 0, json.dumps(STATUS)

    ts = TailscaleCli(exe="tailscale", runner=runner)
    assert ts.is_up()
    assert ts.addresses() == ["100.86.220.112", "fd7a::1"]
    assert ts.dns_name() == "pc.tail.ts.net"
    assert ts.path_to("100.101.10.20") == (PeerPath.DIRECT, None)
    assert ts.path_to("8.8.8.8") == (PeerPath.UNKNOWN, None)
    ts.down()
    assert ["down"] in seen


def test_tailscale_missing_is_harmless():
    ts = TailscaleCli(exe=None)
    ts.__dict__["_exe"] = None
    assert not ts.available and not ts.is_up() and ts.addresses() == []
    assert ts.path_to("100.101.10.20") == (PeerPath.UNKNOWN, None)


def test_access_code_store(tmp_path: Path):
    store = FileAccessCodeStore(tmp_path / "remote.json")
    code = store.get()
    assert len(code) == 12 and code == FileAccessCodeStore(tmp_path / "remote.json").get()
    assert store.rotate() != code
    assert normalize_code("abcd-efgh 2345") == "ABCDEFGH2345"


def test_format_sort_saver_prefers_small_files():
    assert format_sort(False) == ["res", "fps", "ext:mp4:m4a"]
    assert format_sort(True)[:4] == ["res", "fps:30", "+size", "+br"]


def test_size_estimates():
    info = {"duration": 100, "formats": [
        {"format_id": "a1", "vcodec": "none", "acodec": "opus", "filesize": 1_000},
        {"format_id": "a2", "vcodec": "none", "acodec": "aac", "filesize": 2_000},
        {"format_id": "v720a", "vcodec": "avc1", "acodec": "none", "height": 720, "filesize": 50_000},
        {"format_id": "v720b", "vcodec": "vp9", "acodec": "none", "height": 720, "filesize": 30_000},
        {"format_id": "v1080", "vcodec": "vp9", "acodec": "none", "height": 1080, "tbr": 8},  # 8 kbit/s * 100 s
    ]}
    est = size_estimates(info)
    assert est["audio"] == 2_000 and est["720p"] == 52_000 and est["best"] == 100_000 + 2_000
    assert "480p" not in est
    small = size_estimates(info, smallest=True)
    assert small["720p"] == 31_000 and small["audio"] == 1_000
    assert size_estimates({"filesize": 7}) == {"best": 7}


# ---------------------------------------------------------------- HTTP

def _remote_container(tmp_path: Path, remote: bool = True, **settings):
    c = make_container(tmp_path)
    c.config = dataclasses.replace(c.config, remote=remote)
    if settings:
        c.settings.save(c.settings.get().merged(settings))
    return c


def _code(c) -> str:
    return c.access_codes.get()


def test_lan_peer_is_refused(tmp_path):
    c = _remote_container(tmp_path)
    with TestClient(create_app(c, static_dir=None), client=LAN) as client:
        assert client.get("/api/health").status_code == 403


def test_vpn_peer_refused_outside_phone_mode(tmp_path):
    c = _remote_container(tmp_path, remote=False)
    with TestClient(create_app(c, static_dir=None), client=PHONE) as client:
        r = client.get("/api/health", headers={"Authorization": f"Bearer {_code(c)}"})
        assert r.status_code == 403


def test_vpn_peer_needs_the_code(tmp_path):
    c = _remote_container(tmp_path)
    with TestClient(create_app(c, static_dir=None), client=PHONE, base_url="http://100.86.220.112:8787") as client:
        assert client.get("/api/health").status_code == 401
        assert client.get("/api/health", headers={"Authorization": "Bearer WRONGCODE99"}).status_code == 401
        ok = client.get("/api/health", headers={"Authorization": f"Bearer {_code(c).lower()}"})
        assert ok.status_code == 200 and ok.json()["ok"] is True
        assert client.get(f"/api/health?key={_code(c)}").status_code == 200
        # The query key is for GET only (media URLs); state changes need the header.
        assert client.post(f"/api/jobs?key={_code(c)}", json={"urls": ["https://a.example/v"]}).status_code == 401
        r = client.post("/api/jobs", json={"urls": ["https://a.example/v"]},
                        headers={"Authorization": f"Bearer {_code(c)}", "Origin": "http://localhost"})
        assert r.status_code == 200 and r.headers["access-control-allow-origin"] == "http://localhost"


def test_cors_preflight_for_the_app_origin(tmp_path):
    c = _remote_container(tmp_path)
    with TestClient(create_app(c, static_dir=None), client=PHONE) as client:
        r = client.options("/api/jobs", headers={"Origin": "https://localhost",
                                                 "Access-Control-Request-Method": "POST"})
        assert r.status_code == 204
        assert r.headers["access-control-allow-origin"] == "https://localhost"
        assert "authorization" in r.headers["access-control-allow-headers"]
        other = client.options("/api/jobs", headers={"Origin": "https://evil.example"})
        assert "access-control-allow-origin" not in other.headers


def test_pairing_details_only_on_the_pc(tmp_path):
    c = _remote_container(tmp_path)
    with TestClient(create_app(c, static_dir=None)) as client:
        info = client.get("/api/remote").json()
        assert info["code"] == _code(c) and info["enabled"] is True and info["vpn"] == "missing"
        new = client.post("/api/remote/rotate").json()["code"]
        assert new == _code(c)
    with TestClient(create_app(c, static_dir=None), client=PHONE) as client:
        r = client.get("/api/remote", headers={"Authorization": f"Bearer {_code(c)}"})
        assert r.status_code == 403


def test_network_endpoint_reports_policy(tmp_path):
    c = _remote_container(tmp_path)
    with TestClient(create_app(c, static_dir=None), client=PHONE) as client:
        body = client.get("/api/network", headers={"Authorization": f"Bearer {_code(c)}",
                                                   "X-Client-Network": "cellular"}).json()
        assert body["client"] == "metered" and body["pc"] == "unknown"
        assert body["policy"]["saver"] is True and body["policy"]["quality_cap"] == "720p"


def test_saver_caps_quality_and_reuses_downloads(tmp_path):
    c = _remote_container(tmp_path, data_saver="on")
    with TestClient(create_app(c, static_dir=None)) as client:
        first = client.post("/api/jobs", json={"urls": ["https://a.example/v"], "quality": "best"}).json()
        job = first["jobs"][0]
        assert job["quality"] == "720p" and job["data_saver"] is True
        wait_sync(lambda: client.get(f"/api/jobs/{job['id']}").json()["status"] == "done")
        again = client.post("/api/jobs", json={"urls": ["https://a.example/v/"], "quality": "1080p"}).json()
        assert again["jobs"] == [] and [j["id"] for j in again["reused"]] == [job["id"]]


def test_no_reuse_when_saver_off(tmp_path):
    c = _remote_container(tmp_path, data_saver="off")
    with TestClient(create_app(c, static_dir=None)) as client:
        job = client.post("/api/jobs", json={"urls": ["https://a.example/v"]}).json()["jobs"][0]
        assert job["quality"] == "best" and job["data_saver"] is False
        wait_sync(lambda: client.get(f"/api/jobs/{job['id']}").json()["status"] == "done")
        again = client.post("/api/jobs", json={"urls": ["https://a.example/v"]}).json()
        assert len(again["jobs"]) == 1 and again["reused"] == []


@pytest.mark.parametrize("keep", [False, True])
def test_delivery_drops_the_pc_copy_unless_kept(tmp_path, keep):
    c = _remote_container(tmp_path, keep_after_delivery=keep, data_saver="off")
    with TestClient(create_app(c, static_dir=None)) as client:
        job = client.post("/api/jobs", json={"urls": ["https://a.example/v"]}).json()["jobs"][0]
        wait_sync(lambda: client.get(f"/api/jobs/{job['id']}").json()["status"] == "done")
        item = client.get(f"/api/jobs/{job['id']}").json()["items"][0]
        path = Path(c.jobs_repo.get(job["id"]).items[0].file_path)
        assert path.is_file()
        r = client.post(f"/api/jobs/{job['id']}/items/{item['id']}/delivered")
        assert r.status_code == 200
        after = r.json()["items"][0]
        assert after["delivered"] is True
        assert path.is_file() is keep
        assert (after["download_url"] is not None) is keep
        # Idempotent: a second report does not fail.
        assert client.post(f"/api/jobs/{job['id']}/items/{item['id']}/delivered").status_code == 200


# ---------------------------------------------------------------- cookie folder

def _cookie_line(domain, name, value):
    return "\t".join([domain, "TRUE", "/", "TRUE", "0", name, value])


def test_cookie_folder_is_merged_for_downloaders(tmp_path):
    from app.adapters import InMemorySettingsStore
    from app.adapters.cookie_folder import CookieFolderSettings
    from app.domain import Settings

    folder = tmp_path / "cookies"
    folder.mkdir()
    (folder / "a.txt").write_text("# Netscape HTTP Cookie File\n" + _cookie_line(".tiktok.com", "sid", "1") + "\n")
    (folder / "b.txt").write_text("#HttpOnly_" + _cookie_line(".instagram.com", "sessionid", "2") + "\n"
                                  + _cookie_line(".tiktok.com", "sid", "3") + "\n")
    inner = InMemorySettingsStore(Settings(download_dir=str(tmp_path), cookies_file=str(folder)))
    runtime = CookieFolderSettings(inner, tmp_path / "data" / "merged.txt")
    merged = Path(runtime.get().cookies_file)
    text = merged.read_text()
    assert text.startswith("# Netscape HTTP Cookie File")
    assert "#HttpOnly_.instagram.com" in text and text.count("\tsid\t") == 1 and "\tsid\t3" in text
    assert inner.get().cookies_file == str(folder)  # the Settings screen keeps the folder


def test_cookie_folder_accepted_by_settings(tmp_path):
    folder = tmp_path / "cookies"
    folder.mkdir()
    (folder / "x.txt").write_text("# Netscape HTTP Cookie File\n")
    c = make_container(tmp_path)
    with TestClient(create_app(c, static_dir=None)) as client:
        s = client.get("/api/settings").json()
        assert client.put("/api/settings", json={**s, "cookies_file": str(folder)}).status_code == 200
        empty = tmp_path / "empty"
        empty.mkdir()
        assert client.put("/api/settings", json={**s, "cookies_file": str(empty)}).status_code == 422
