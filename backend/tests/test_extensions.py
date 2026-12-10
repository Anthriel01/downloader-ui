import json
import math
import struct
import time
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.adapters import InMemoryRunRepository, InMemorySettingsStore, NullFileOpener, SseEventBroker
from app.domain import ExtensionField, ExtensionManifest, RunStatus, Settings
from app.extensions import PopularVideosExtension, SpeechDatasetExtension
from app.extensions import speech_collect as sc
from app.extensions import youtube_popular as yp
from app.main import create_app
from app.services import ExtensionRegistry, ExtensionRunService
from conftest import make_container, wait_sync


# ------------------------------------------------------------------ service with a fake extension
class SlowExtension:
    manifest = ExtensionManifest(
        id="slow", name="Slow", description="test",
        fields=(ExtensionField(name="n", label="N", type="number", required=True, min=1, max=10),
                ExtensionField(name="tag", label="Tag", type="text", default="x")),
    )

    def __init__(self, out: Path, delay: float = 0.0) -> None:
        self.out, self.delay = out, delay

    def run(self, params, ctx):
        for i in range(params["n"]):
            if ctx.cancelled():
                from app.domain import OperationCancelled
                raise OperationCancelled()
            ctx.log(f"step {i}")
            ctx.progress((i + 1) * 100 / params["n"])
            time.sleep(self.delay)
        self.out.mkdir(parents=True, exist_ok=True)
        p = self.out / "result.txt"
        p.write_text("hello")
        ctx.add_artifact(p)
        return {"steps": params["n"], "tag": params["tag"]}


class FailingExtension(SlowExtension):
    manifest = ExtensionManifest(id="fail", name="Fail", description="t", fields=())

    def run(self, params, ctx):
        raise ValueError("bad input")


def _svc(tmp: Path, *exts):
    settings = InMemorySettingsStore(Settings(download_dir=str(tmp)))
    broker = SseEventBroker()
    reg = ExtensionRegistry(list(exts))
    return ExtensionRunService(reg, InMemoryRunRepository(), broker, settings, NullFileOpener())


def test_run_service_success(tmp):
    svc = _svc(tmp, SlowExtension(tmp / "out"))
    run = svc.start("slow", {"n": "3"}, background=False)
    assert run.status == RunStatus.DONE and run.progress == 100
    assert run.params == {"n": 3, "tag": "x"}
    assert run.result == {"steps": 3, "tag": "x"}
    assert run.log == ["step 0", "step 1", "step 2"]
    assert run.artifacts[0].name == "result.txt" and run.artifacts[0].size_bytes == 5
    assert svc.artifact(run.id, 0).read_text() == "hello"
    pub = run.to_public()
    assert set(pub) == {"id", "ext_id", "status", "params", "progress", "message", "log", "artifacts", "result",
                        "error", "created_at", "finished_at"}
    assert pub["artifacts"] == [{"index": 0, "name": "result.txt", "size_bytes": 5}]


def test_run_service_validation_and_failure(tmp):
    svc = _svc(tmp, SlowExtension(tmp), FailingExtension(tmp))
    with pytest.raises(ValueError):
        svc.start("slow", {})
    with pytest.raises(ValueError):
        svc.start("slow", {"n": 50})
    run = svc.start("fail", {}, background=False)
    assert run.status == RunStatus.FAILED and run.error == "bad input"


def test_run_service_cancel(tmp):
    svc = _svc(tmp, SlowExtension(tmp, delay=0.2))
    run = svc.start("slow", {"n": 10})
    wait_sync(lambda: svc.get(run.id).status == RunStatus.RUNNING)
    svc.cancel(run.id)
    svc.wait(run.id, 3)
    final = svc.get(run.id)
    assert final.status == RunStatus.CANCELLED
    assert len([l for l in final.log if l.startswith("step")]) < 10


def test_run_log_capped(tmp):
    class Chatty(SlowExtension):
        manifest = ExtensionManifest(id="chatty", name="c", description="", fields=())

        def run(self, params, ctx):
            for i in range(500):
                ctx.log(f"line {i}")
            return {}

    svc = _svc(tmp, Chatty(tmp))
    run = svc.start("chatty", {}, background=False)
    assert len(run.log) == 200 and run.log[-1] == "line 499"


def test_recover_interrupted_runs(tmp):
    svc = _svc(tmp, SlowExtension(tmp))
    from app.domain import Run

    svc._repo.add(Run(id="r", ext_id="slow", params={}, status=RunStatus.RUNNING))
    assert svc.recover_interrupted() == 1
    assert svc.get("r").status == RunStatus.FAILED


# ------------------------------------------------------------------ popular-videos
def _fake_fetcher(calls):
    def fetch(channel_url, count, *, on_progress=None, cancelled=None):
        calls.append((channel_url, count))
        vids = [yp.VideoItem(video_id=f"vid{i:08d}", title=f"Video {i}", views_text=f"{(10 - i)},000 views",
                             view_count=(10 - i) * 1000) for i in range(min(count, 4))]
        if on_progress:
            on_progress(len(vids), count)
        return "Some Channel: Ünï/cöde", vids
    return fetch


def test_popular_videos_with_fake_fetcher(tmp):
    calls = []
    settings = InMemorySettingsStore(Settings(download_dir=str(tmp)))
    ext = PopularVideosExtension(settings, fetcher=_fake_fetcher(calls))
    svc = ExtensionRunService(ExtensionRegistry([ext]), InMemoryRunRepository(), SseEventBroker(), settings,
                              NullFileOpener())
    run = svc.start("popular-videos", {"channel_url": "https://www.youtube.com/@somechannel", "count": 10},
                    background=False)
    assert run.status == RunStatus.DONE, run.error
    assert calls == [("https://www.youtube.com/@somechannel", 10)]
    res = run.result
    assert res["channel_title"] == "Some Channel: Ünï/cöde" and res["found_count"] == 4
    assert res["videos"][0] == {"index": 1, "video_id": "vid00000000", "url": "https://www.youtube.com/watch?v=vid00000000",
                                "title": "Video 0", "views_text": "10,000 views", "view_count": 10000}
    # same naming as the original _build_safe_txt_filename
    out = tmp / "linklists" / "Some_Channel_Ünï_cöde_en_populer_4.txt"
    assert out.is_file()
    assert out.read_text(encoding="utf-8").splitlines() == [v["url"] for v in res["videos"]]
    assert run.artifacts[0].name == out.name


def test_popular_videos_custom_filename_and_bad_url(tmp):
    settings = InMemorySettingsStore(Settings(download_dir=str(tmp)))
    ext = PopularVideosExtension(settings, fetcher=_fake_fetcher([]))
    svc = ExtensionRunService(ExtensionRegistry([ext]), InMemoryRunRepository(), SseEventBroker(), settings,
                              NullFileOpener())
    run = svc.start("popular-videos", {"channel_url": "@chan", "filename": "..\\..\\evil name.TXT"},
                    background=False)
    assert run.status == RunStatus.DONE
    assert (tmp / "linklists" / "evil_name.txt").is_file()
    bad = svc.start("popular-videos", {"channel_url": "https://www.youtube.com/watch?v=abc"}, background=False)
    assert bad.status == RunStatus.FAILED and "CHANNEL" in bad.error


def test_youtube_popular_parsing_helpers_unchanged():
    assert yp.normalize_channel_videos_url("@Foo") == "https://www.youtube.com/@Foo/videos"
    assert yp.normalize_channel_videos_url("youtube.com/c/Bar/shorts") == "https://www.youtube.com/c/Bar/videos"
    assert yp.parse_view_count("1,234,567 views") == 1234567
    assert yp.parse_view_count("3.9M views") == 3_900_000
    assert yp.parse_view_count("12 B görüntüleme") == 12_000
    assert yp.parse_view_count("No views") == 0
    data = {"onResponseReceivedActions": [{"appendContinuationItemsAction": {"continuationItems": [
        {"richItemRenderer": {"content": {"lockupViewModel": {
            "contentId": "abc", "contentType": "LOCKUP_CONTENT_TYPE_VIDEO",
            "metadata": {"lockupMetadataViewModel": {"title": {"content": "T"}, "metadata": {
                "contentMetadataViewModel": {"metadataRows": [{"metadataParts": [
                    {"text": {"content": "1.5K views"}}]}]}}}}}}}},
        {"continuationItemRenderer": {"continuationEndpoint": {"continuationCommand": {"token": "NEXT"}}}},
    ]}}]}
    videos, token = yp._extract_from_browse_response(data)
    assert token == "NEXT" and videos[0].video_id == "abc" and videos[0].view_count == 1500


def test_fetch_popular_videos_with_fake_session_and_cancel():
    """Runs the real fetch loop against a fake HTTP session (no network)."""
    page = ('<script>var ytInitialData = ' + json.dumps({
        "metadata": {"channelMetadataRenderer": {"title": "Chan"}},
        "contents": {"twoColumnBrowseResultsRenderer": {"tabs": [{"tabRenderer": {"selected": True, "content": {
            "richGridRenderer": {"header": {"chipBarViewModel": {"chips": [
                {"chipViewModel": {"text": "Latest", "selected": True}},
                {"chipViewModel": {"text": "Popular", "tapCommand": {"continuationCommand": {"token": "POP"}}}},
            ]}}, "contents": []}}}}]}},
    }) + ';</script><script>ytcfg.set({"INNERTUBE_API_KEY": "k", "INNERTUBE_CLIENT_VERSION": "2.0"});</script>')

    def browse(n):
        items = [{"richItemRenderer": {"content": {"videoRenderer": {
            "videoId": f"v{n}{i}", "title": {"runs": [{"text": f"t{n}{i}"}]},
            "viewCountText": {"simpleText": f"{100 - i} views"}}}}} for i in range(3)]
        items.append({"continuationItemRenderer": {"continuationEndpoint": {"continuationCommand": {"token": f"P{n + 1}"}}}})
        return {"onResponseReceivedActions": [{"reloadContinuationItemsCommand": {"continuationItems": items}}]}

    class Resp:
        def __init__(self, text=None, js=None):
            self.status_code, self.text, self._js = 200, text, js

        def raise_for_status(self):
            pass

        def json(self):
            return self._js

    class Session:
        def __init__(self):
            import requests
            self.headers, self.cookies, self.posts = {}, requests.cookies.RequestsCookieJar(), 0

        def get(self, url, timeout):
            assert url == "https://www.youtube.com/@chan/videos"
            return Resp(text=page)

        def post(self, url, params, json, headers, timeout):
            self.posts += 1
            return Resp(js=browse(self.posts))

    progress = []
    title, vids = yp.fetch_popular_videos("@chan", 5, session=Session(), on_progress=lambda d, t: progress.append(d))
    assert title == "Chan" and len(vids) == 5 and vids[0].video_id == "v10"
    assert progress[-1] == 5
    with pytest.raises(yp.FetchCancelled):
        yp.fetch_popular_videos("@chan", 50, session=Session(), cancelled=lambda: True)


# ------------------------------------------------------------------ speech-dataset
VTT_MANUAL = """WEBVTT
Kind: captions
Language: tr

00:00:00.500 --> 00:00:02.000 align:start position:0%
Merhaba <c>dünya</c>

00:00:02.200 --> 00:00:04.000
ikinci satır
devamı

00:00:06.000 --> 00:00:06.020
çok kısa

00:00:07.000 --> 00:00:09.500
üçüncü
"""

VTT_AUTO = """WEBVTT

00:00:01.000 --> 00:00:02.000
bir

00:00:02.000 --> 00:00:03.000
bir
iki

00:00:03.000 --> 00:00:04.000
bir
iki
"""


def _make_wav(path: Path, seconds: float = 12.0, rate: int = 16000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / rate)))
                          for i in range(int(seconds * rate)))
        w.writeframes(frames)


def test_vtt_parse_merge_cut(tmp):
    cues = sc.parse_vtt(VTT_MANUAL, auto=False)
    assert cues == [(0.5, 2.0, "Merhaba dünya"), (2.2, 4.0, "ikinci satır devamı"), (7.0, 9.5, "üçüncü")]
    auto = sc.parse_vtt(VTT_AUTO, auto=True)
    assert [c[2] for c in auto] == ["bir", "iki"]  # rolling duplicate collapsed
    merged = sc.merge(cues)
    assert merged == [(0.5, 4.0, "Merhaba dünya ikinci satır devamı"), (7.0, 9.5, "üçüncü")]
    assert sc.merge([(0, 10, "a"), (10.1, 16, "b")]) == [(0, 10, "a"), (10.1, 16, "b")]  # > max_len
    assert sc.ts("01:02.5") == 62.5 and sc.ts("1:00:00,250") == 3600.25
    wav = tmp / "audio.wav"
    _make_wav(wav)
    sc.cut(wav, merged, tmp / "clips")
    with wave.open(str(tmp / "clips" / "0000.wav")) as w:
        assert w.getframerate() == 16000 and abs(w.getnframes() - int(3.5 * 16000)) <= 1
    with wave.open(str(tmp / "clips" / "0001.wav")) as w:
        assert abs(w.getnframes() - int(2.5 * 16000)) <= 1


def test_read_links_text():
    links = list(sc.read_links_text("﻿# c\nhttps://y/1\n\nhttps://y/2 izinli\n"))
    assert links == [("https://y/1", False), ("https://y/2", True)]


class FakeYDL:
    """Pretends to be yt_dlp.YoutubeDL: writes the files yt-dlp would write."""

    def __init__(self, opts):
        self.opts = opts
        self.out = Path(opts["download_archive"]).parent

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, url):
        if "skip" in url:
            return None
        vid = url.rsplit("/", 1)[-1]
        src = self.out / "videos" / f"youtube_{vid}" / "source"
        _make_wav(src / "audio.wav")
        has_subs = "nosubs" not in url
        if has_subs:
            (src / "altyazi.tr.vtt").write_text(VTT_MANUAL, encoding="utf-8")
        with open(self.out / "done.txt", "a") as f:
            f.write(f"youtube {vid}\n")
        return {"extractor": "youtube", "extractor_key": "Youtube", "id": vid, "webpage_url": url,
                "title": f"Title {vid}", "channel": "Chan", "subtitles": {"tr": []} if has_subs else {},
                "duration": 12, "license": None}


def test_speech_dataset_extension_end_to_end(tmp):
    settings = InMemorySettingsStore(Settings(download_dir=str(tmp)))
    ext = SpeechDatasetExtension(settings, ydl_factory=FakeYDL, ffmpeg_location="ffmpeg")
    svc = ExtensionRunService(ExtensionRegistry([ext]), InMemoryRunRepository(), SseEventBroker(), settings,
                              NullFileOpener())
    links = "# comment\nhttps://yt.example/v1 izinli\nnot a link at all\nhttps://yt.example/nosubs2\nhttps://yt.example/skip3\n"
    run = svc.start("speech-dataset", {"links": links, "output_name": "set/1"}, background=False)
    assert run.status == RunStatus.DONE, run.error
    out = tmp / "datasets" / "set_1"
    res = run.result
    assert res["output_dir"] == str(out.resolve())
    assert res["total_clips"] == 2
    assert [v["status"] for v in res["videos"]] == ["ok", "no_transcript", "skipped"]  # junk line not a video
    assert res["invalid_lines"] == ["not a link at all"]
    assert res["videos"][0]["transcript_type"] == "manual" and res["videos"][0]["clip_count"] == 2
    rows = [json.loads(l) for l in (out / "manifest.jsonl").read_text(encoding="utf-8").splitlines()]
    assert rows[0]["audio"] == "videos/youtube_v1/clips/0000.wav" and rows[0]["izinli"] is True
    assert rows[0]["text"] == "Merhaba dünya ikinci satır devamı"
    vdir = out / "videos" / "youtube_v1"
    assert (vdir / "clips" / "0001.wav").is_file() and (vdir / "transcripts" / "0000.txt").is_file()
    assert json.loads((vdir / "info.json").read_text(encoding="utf-8"))["clip_count"] == 2
    assert (out / "no_transcript.txt").read_text(encoding="utf-8").startswith(
        "https://yt.example/nosubs2\tyoutube_nosubs2")
    assert {a.name for a in run.artifacts} == {"manifest.jsonl", "done.txt", "no_transcript.txt"}


class PlaylistYDL(FakeYDL):
    """A channel link with 4 entries; reports per-entry progress through the hooks like yt-dlp."""

    def extract_info(self, url):
        entries = []
        for i in range(1, 5):
            for hook in self.opts["progress_hooks"]:
                hook({"status": "downloading", "info_dict": {"playlist_index": i, "n_entries": 4,
                                                             "title": f"E{i}"}})
            entries.append(FakeYDL.extract_info(self, f"https://yt.example/pl{i}"))
        return {"_type": "playlist", "entries": entries}


def test_speech_dataset_playlist_progress_and_conflict(tmp):
    settings = InMemorySettingsStore(Settings(download_dir=str(tmp)))
    seen = []

    class Ctx:
        def log(self, m): seen.append(m)
        def progress(self, p): seen.append(p)
        def add_artifact(self, p): pass
        def cancelled(self): return False

    ext = SpeechDatasetExtension(settings, ydl_factory=PlaylistYDL, ffmpeg_location="ffmpeg")
    res = ext.run({"links": "https://www.youtube.com/@chan", "output_name": "d"}, Ctx())
    assert len(res["videos"]) == 4 and res["total_clips"] == 8
    pcts = [p for p in seen if isinstance(p, float)]
    assert any(20 < p < 80 for p in pcts) and pcts == sorted(pcts)  # moves inside the single link
    assert "  entry 3/4: E3" in seen

    # an active run on the same output folder -> Conflict (HTTP 409)
    from app.domain import Conflict, Run
    svc = ExtensionRunService(ExtensionRegistry([ext]), InMemoryRunRepository(), SseEventBroker(), settings,
                              NullFileOpener())
    svc._repo.add(Run(id="busy", ext_id="speech-dataset", params={"links": "x", "output_name": "Data"},
                      status=RunStatus.RUNNING))
    with pytest.raises(Conflict):
        svc.start("speech-dataset", {"links": "https://a.example/v", "output_name": "data"})
    other = svc.start("speech-dataset", {"links": "https://yt.example/v9", "output_name": "other"},
                      background=False)
    assert other.status == RunStatus.DONE


def test_number_fields_must_be_integers():
    m = PopularVideosExtension(InMemorySettingsStore(Settings(download_dir="."))).manifest
    with pytest.raises(ValueError, match="whole number"):
        m.validate_params({"channel_url": "@x", "count": 2.5})
    with pytest.raises(ValueError, match="whole number"):
        m.validate_params({"channel_url": "@x", "count": "2.5"})
    assert m.validate_params({"channel_url": "@x", "count": "7"})["count"] == 7
    assert m.validate_params({"channel_url": "@x", "count": 3.0})["count"] == 3


# ------------------------------------------------------------------ API
def test_extensions_api(tmp):
    settings_dir = tmp / "dl"
    c = make_container(tmp, extensions=[SlowExtension(settings_dir / "out")])
    c.settings.save(c.settings.get().merged({"download_dir": str(settings_dir)}))
    with TestClient(create_app(c, static_dir=None)) as client:
        mans = client.get("/api/extensions").json()
        assert mans[0]["id"] == "slow"
        assert set(mans[0]["fields"][0]) == {"name", "label", "type", "required", "default", "help", "min", "max",
                                             "placeholder", "integer", "options"}
        assert client.post("/api/extensions/slow/runs", json={"params": {}}).status_code == 422
        assert client.post("/api/extensions/nope/runs", json={"params": {}}).status_code == 404
        run = client.post("/api/extensions/slow/runs", json={"params": {"n": 2}}).json()
        wait_sync(lambda: client.get(f"/api/runs/{run['id']}").json()["status"] == "done")
        assert [r["id"] for r in client.get("/api/runs").json()] == [run["id"]]
        art = client.get(f"/api/runs/{run['id']}/artifacts/0")
        assert art.status_code == 200 and art.content == b"hello"
        assert client.get(f"/api/runs/{run['id']}/artifacts/5").status_code == 404
        assert client.post(f"/api/runs/{run['id']}/open-folder").status_code == 204
        assert client.post(f"/api/runs/{run['id']}/cancel").json()["status"] == "done"
        assert client.delete(f"/api/runs/{run['id']}").status_code == 204
        assert client.get(f"/api/runs/{run['id']}").status_code == 404


def test_builtin_manifests():
    s = InMemorySettingsStore(Settings(download_dir="."))
    pv = PopularVideosExtension(s).manifest.to_public()
    assert pv["id"] == "popular-videos" and [f["name"] for f in pv["fields"]] == ["channel_url", "count", "filename"]
    count = pv["fields"][1]
    assert (count["min"], count["max"], count["default"]) == (1, 5000, 20)
    sd = SpeechDatasetExtension(s).manifest.to_public()
    assert sd["id"] == "speech-dataset" and [f["name"] for f in sd["fields"]] == ["links", "output_name"]
    assert sd["fields"][1]["default"] == "data"
