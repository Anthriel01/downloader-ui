"""video-cut extension, /api/probe, Range support. Fakes everywhere, plus real ffmpeg on a tiny clip."""
import json
import math
import subprocess
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.adapters import FfmpegCutter, InMemoryJobRepository, InMemoryRunRepository, InMemorySettingsStore, \
    NullFileOpener, SseEventBroker, YtDlpProber, YtDlpSectionDownloader
from app.adapters.ffmpeg_cutter import find_ffmpeg, parse_progress_seconds
from app.domain import (
    ExtensionField,
    ExtensionManifest,
    ExtractionError,
    ItemStatus,
    Job,
    JobStatus,
    LocalMedia,
    MediaInfo,
    MediaItem,
    MediaKind,
    OperationCancelled,
    ProbeInfo,
    RunStatus,
    Settings,
    check_clip_range,
    clip_tag,
    format_ts,
)
from app.extensions import VideoCutExtension
from app.main import create_app
from app.services import ExtensionRegistry, ExtensionRunService, JobItemFileLookup
from conftest import FakeProber, make_container, wait_sync

FFMPEG, FFPROBE = find_ffmpeg(None)
needs_ffmpeg = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="ffmpeg/ffprobe not installed")


# ------------------------------------------------------------------ fakes
class FakeLookup:
    def __init__(self, media: dict | None = None) -> None:
        self.media = media or {}

    def find(self, job_id, item_id):
        return self.media.get((job_id, item_id))


class FakeCutter:
    """Writes ``CLIP`` bytes; ``block`` waits for cancel; records calls."""

    def __init__(self, info: MediaInfo | None = None, block: bool = False, fail: bool = False) -> None:
        self.info = info or MediaInfo(duration_s=30.0, has_video=True, has_audio=True)
        self.block, self.fail = block, fail
        self.calls = []
        self.started = threading.Event()

    def inspect(self, path):
        if "clips" in Path(path).parts:  # the finished clip
            return MediaInfo(duration_s=4.5, has_video=self.info.has_video, has_audio=True)
        return self.info

    def cut(self, src, dst, start, end, *, precise, audio_only, on_progress, cancelled):
        self.calls.append({"src": Path(src), "dst": Path(dst), "start": start, "end": end, "precise": precise,
                           "audio_only": audio_only})
        Path(dst).write_bytes(b"partial")
        self.started.set()
        if self.block:
            while not cancelled():
                threading.Event().wait(0.01)
            Path(dst).unlink()
            raise OperationCancelled()
        if self.fail:
            Path(dst).unlink()
            from app.domain.errors import DownloaderError
            raise DownloaderError("Cutting failed (ffmpeg): boom")
        on_progress(0.5)
        Path(dst).write_bytes(b"CLIP")
        on_progress(1.0)


class FakeDownloader:
    def __init__(self, section_error: Exception | None = None) -> None:
        self.section_error = section_error
        self.calls = []

    def download_section(self, url, start, end, dest_dir, *, precise, has_video, cookies_browser, cookies_file,
                         on_progress, cancelled):
        self.calls.append(("section", url, start, end, precise, has_video, cookies_browser, cookies_file))
        if self.section_error:
            raise self.section_error
        on_progress(0.5)
        p = Path(dest_dir) / "section.mp4"
        p.write_bytes(b"SECTION")
        return p

    def download_full(self, url, dest_dir, *, has_video, cookies_browser, cookies_file, on_progress, cancelled):
        self.calls.append(("full", url))
        p = Path(dest_dir) / "full.webm"
        p.write_bytes(b"FULL")
        return p


def _ext(tmp, lookup=None, prober=None, downloader=None, cutter=None, settings=None):
    settings = settings or InMemorySettingsStore(Settings(download_dir=str(tmp / "dl"), cookies_browser="firefox"))
    ext = VideoCutExtension(settings, lookup or FakeLookup(), prober or FakeProber(), downloader or FakeDownloader(),
                            cutter or FakeCutter())
    svc = ExtensionRunService(ExtensionRegistry([ext]), InMemoryRunRepository(), SseEventBroker(), settings,
                              NullFileOpener())
    return ext, svc


def _source(tmp, name="orig.mp4", kind=MediaKind.VIDEO, duration=30.0, title="My Video: part/1"):
    p = tmp / "jobs" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"ORIGINAL")
    return FakeLookup({("j1", "i1"): LocalMedia(path=str(p), kind=kind, title=title, duration_s=duration)}), p


# ------------------------------------------------------------------ pure rules
def test_clip_range_rules():
    assert check_clip_range(1.5, 4.0, None) == 4.0
    assert check_clip_range(0, 10.4, 10.0) == 10.0  # within tolerance -> clamped
    for start, end, dur, msg in [
        (5, 5, None, "after 'Start'"), (5, 4, None, "after 'Start'"), (-1, 4, None, "at least 0"),
        (1, 1.05, None, "at least 0.1"), (0, 12, 10.0, "beyond the media length"),
        (10, 12, 10.0, "past the end"), (float("nan"), 4, None, "number of seconds"),
        (0, float("inf"), None, "number of seconds"),
    ]:
        with pytest.raises(ValueError, match=msg):
            check_clip_range(start, end, dur)
    assert clip_tag(65.9, 128) == "[01.05-02.08]" and clip_tag(0, 3725) == "[00.00-62.05]"
    assert format_ts(75.5) == "1:15.5" and format_ts(3725) == "1:02:05"


def test_manifest_float_select_and_non_finite():
    m = ExtensionManifest(id="m", name="m", description="", fields=(
        ExtensionField(name="t", label="T", type="number", integer=False, min=0, required=True),
        ExtensionField(name="mode", label="Mode", type="select", options=("a", "b"), default="a"),
    ))
    assert m.validate_params({"t": "1.25"}) == {"t": 1.25, "mode": "a"}
    for bad in ("nan", "inf", float("nan"), float("-inf"), True, "x"):
        with pytest.raises(ValueError, match="must be a number"):
            m.validate_params({"t": bad})
    with pytest.raises(ValueError, match="one of: a, b"):
        m.validate_params({"t": 1, "mode": "c"})
    pub = m.to_public()["fields"]
    assert pub[0]["integer"] is False and pub[1]["options"] == ["a", "b"] and pub[0]["options"] is None


# ------------------------------------------------------------------ validation (422)
def test_validation_errors(tmp):
    lookup, _ = _source(tmp)
    _, svc = _ext(tmp, lookup=lookup)
    cases = [
        ({"start": 1, "end": 2}, "Choose a source"),
        ({"job_id": "j1", "item_id": "i1", "url": "https://a.b/v", "start": 1, "end": 2}, "not both"),
        ({"job_id": "j1", "start": 1, "end": 2}, "together"),
        ({"url": "ftp://a.b/v", "start": 1, "end": 2}, "http"),
        ({"url": "javascript:alert(1)", "start": 1, "end": 2}, "http"),
        ({"url": "https://", "start": 1, "end": 2}, "not a valid link"),
        ({"url": "https://a.b/v", "start": 3, "end": 2}, "after 'Start'"),
        ({"url": "https://a.b/v", "start": "NaN", "end": 2}, "must be a number"),
        ({"url": "https://a.b/v", "start": 1, "end": "Infinity"}, "must be a number"),
        ({"url": "https://a.b/v", "start": 1}, "'End' is required"),
        ({"url": "https://a.b/v", "start": 1, "end": 2, "mode": "slow"}, "one of: precise, fast"),
        ({"job_id": "j1", "item_id": "nope", "start": 1, "end": 2}, "not found"),
        ({"job_id": "j1", "item_id": "i1", "start": 1, "end": 45}, "beyond the media length"),
        ({"job_id": "j1", "item_id": "i1", "start": 31, "end": 45}, "past the end"),
    ]
    for params, msg in cases:
        with pytest.raises(ValueError, match=msg):
            svc.start("video-cut", params)
    assert svc.list() == []
    img, _ = _source(tmp, "pic.jpg", kind=MediaKind.IMAGE)
    _, svc2 = _ext(tmp, lookup=img)
    with pytest.raises(ValueError, match="image"):
        svc2.start("video-cut", {"job_id": "j1", "item_id": "i1", "start": 0, "end": 1})


def test_unknown_duration_is_read_with_ffprobe_port(tmp):
    lookup, _ = _source(tmp, duration=None)
    _, svc = _ext(tmp, lookup=lookup, cutter=FakeCutter(MediaInfo(duration_s=8.0, has_video=True, has_audio=True)))
    with pytest.raises(ValueError, match="beyond the media length"):
        svc.start("video-cut", {"job_id": "j1", "item_id": "i1", "start": 1, "end": 20})


# ------------------------------------------------------------------ item source
def test_cut_item_precise(tmp):
    lookup, orig = _source(tmp, duration=120.0)
    cutter = FakeCutter(MediaInfo(duration_s=120.0, has_video=True, has_audio=True))
    _, svc = _ext(tmp, lookup=lookup, cutter=cutter)
    run = svc.start("video-cut", {"job_id": "j1", "item_id": "i1", "start": "65.5", "end": 70}, background=False)
    assert run.status == RunStatus.DONE, run.error
    assert run.params == {"job_id": "j1", "item_id": "i1", "url": None, "start": 65.5, "end": 70.0,
                          "mode": "precise"}
    name = "My Video_ part_1 [01.05-01.10].mp4"
    assert run.result == {"filename": name, "title": "My Video: part/1", "duration_s": 4.5, "size_bytes": 4,
                          "start": 65.5, "end": 70.0, "mode": "precise", "source": "item"}
    clip = tmp / "dl" / "clips" / name
    assert clip.read_bytes() == b"CLIP" and orig.read_bytes() == b"ORIGINAL"
    assert run.artifacts[0].index == 0 and run.artifacts[0].name == name
    assert svc.artifact(run.id, 0) == clip.resolve()
    assert cutter.calls[0]["precise"] is True and cutter.calls[0]["audio_only"] is False
    assert [p.name for p in (tmp / "dl" / "clips").iterdir()] == [name]  # temp file gone
    # same cut again -> unique name, first clip untouched
    again = svc.start("video-cut", {"job_id": "j1", "item_id": "i1", "start": 65.5, "end": 70}, background=False)
    assert again.result["filename"] == "My Video_ part_1 [01.05-01.10] (2).mp4"
    assert clip.read_bytes() == b"CLIP"


def test_cut_item_fast_and_audio(tmp):
    lookup, _ = _source(tmp, name="song.mp3", kind=MediaKind.AUDIO, title="Song")
    cutter = FakeCutter(MediaInfo(duration_s=30.0, has_video=False, has_audio=True))
    _, svc = _ext(tmp, lookup=lookup, cutter=cutter)
    run = svc.start("video-cut", {"job_id": "j1", "item_id": "i1", "start": 1, "end": 3}, background=False)
    assert run.result["filename"] == "Song [00.01-00.03].mp3" and cutter.calls[-1]["audio_only"] is True
    lookup2, _ = _source(tmp, name="v.webm", title="V")
    cutter2 = FakeCutter()
    _, svc2 = _ext(tmp, lookup=lookup2, cutter=cutter2)
    fast = svc2.start("video-cut", {"job_id": "j1", "item_id": "i1", "start": 1, "end": 3, "mode": "fast"},
                      background=False)
    assert fast.result["filename"] == "V [00.01-00.03].webm" and cutter2.calls[-1]["precise"] is False


def test_cut_item_failure_and_cancel_remove_partials(tmp):
    lookup, _ = _source(tmp)
    _, svc = _ext(tmp, lookup=lookup, cutter=FakeCutter(fail=True))
    run = svc.start("video-cut", {"job_id": "j1", "item_id": "i1", "start": 1, "end": 3}, background=False)
    assert run.status == RunStatus.FAILED and run.error == "Cutting failed (ffmpeg): boom"
    assert list((tmp / "dl" / "clips").iterdir()) == []

    cutter = FakeCutter(block=True)
    _, svc = _ext(tmp, lookup=lookup, cutter=cutter)
    run = svc.start("video-cut", {"job_id": "j1", "item_id": "i1", "start": 1, "end": 3})
    assert cutter.started.wait(3)
    svc.cancel(run.id)
    svc.wait(run.id, 3)
    assert svc.get(run.id).status == RunStatus.CANCELLED
    assert list((tmp / "dl" / "clips").iterdir()) == []


# ------------------------------------------------------------------ url source
def test_cut_url_section(tmp):
    prober, dl = FakeProber(), FakeDownloader()
    _, svc = _ext(tmp, prober=prober, downloader=dl)
    run = svc.start("video-cut", {"url": " https://www.youtube.com/watch?v=abc ", "start": 10, "end": 13},
                    background=False)
    assert run.status == RunStatus.DONE, run.error
    assert prober.calls == [("https://www.youtube.com/watch?v=abc", "firefox", "")]
    assert dl.calls == [("section", "https://www.youtube.com/watch?v=abc", 10.0, 13.0, True, True, "firefox", "")]
    assert run.result["filename"] == "Clip source [00.10-00.13].mp4" and run.result["source"] == "url"
    clips = tmp / "dl" / "clips"
    assert [p.name for p in clips.iterdir()] == ["Clip source [00.10-00.13].mp4"]  # temp folder removed


def test_cut_url_fallback_and_fatal_errors(tmp):
    dl = FakeDownloader(section_error=ExtractionError("Download failed: ffmpeg exited", code="ffmpeg"))
    cutter = FakeCutter()
    _, svc = _ext(tmp, downloader=dl, cutter=cutter)
    run = svc.start("video-cut", {"url": "https://a.example/v", "start": 1, "end": 4}, background=False)
    assert run.status == RunStatus.DONE, run.error
    assert [c[0] for c in dl.calls] == ["section", "full"]
    assert cutter.calls[0]["src"].name == "full.webm" and run.result["filename"].endswith(".mp4")
    assert any("whole media" in l for l in run.log)
    assert [p.name for p in (tmp / "dl" / "clips").iterdir()] == [run.result["filename"]]

    login = FakeDownloader(section_error=ExtractionError("Login required: ...", code="login_required"))
    _, svc = _ext(tmp, downloader=login)
    run = svc.start("video-cut", {"url": "https://a.example/v", "start": 1, "end": 4}, background=False)
    assert run.status == RunStatus.FAILED and run.error == "Login required: ..."
    assert [c[0] for c in login.calls] == ["section"]

    _, svc = _ext(tmp, prober=FakeProber(error=ExtractionError("Not found: the content was removed.", code="not_found")))
    run = svc.start("video-cut", {"url": "https://a.example/v", "start": 1, "end": 4}, background=False)
    assert run.status == RunStatus.FAILED and run.error.startswith("Not found")

    short = FakeProber(ProbeInfo(title="t", uploader=None, platform=None, duration_s=20.0, thumbnail=None))
    _, svc = _ext(tmp, prober=short)
    run = svc.start("video-cut", {"url": "https://a.example/v", "start": 10, "end": 40}, background=False)
    assert run.status == RunStatus.FAILED and "beyond the media length (0:20)" in run.error

    live = FakeProber(ProbeInfo(title="t", uploader=None, platform=None, duration_s=None, thumbnail=None, is_live=True))
    _, svc = _ext(tmp, prober=live)
    run = svc.start("video-cut", {"url": "https://a.example/v", "start": 1, "end": 4}, background=False)
    assert run.status == RunStatus.FAILED and "Live streams" in run.error


# ------------------------------------------------------------------ adapters (no network)
def test_section_command(tmp):
    d = YtDlpSectionDownloader(ffmpeg_location="C:/ff/bin", python="py")
    cookie = tmp / "c.txt"
    cookie.write_text("# Netscape")
    cmd = d.section_cmd("https://y/v", 1.5, 4, tmp, precise=True, has_video=True, cookies_browser="chrome",
                        cookies_file=str(cookie))
    assert cmd[:3] == ["py", "-m", "yt_dlp"] and cmd[-2:] == ["--", "https://y/v"]
    assert cmd[cmd.index("--download-sections") + 1] == "*1.500-4.000"
    assert "--force-keyframes-at-cuts" in cmd and cmd[cmd.index("--cookies") + 1] == str(cookie)
    assert "--cookies-from-browser" not in cmd and cmd[cmd.index("--ffmpeg-location") + 1] == "C:/ff/bin"
    dargs = cmd[cmd.index("--downloader-args") + 1]
    assert dargs.startswith("ffmpeg_o:") and "-progress pipe:1" in dargs and "libx264" in dargs
    fast = d.section_cmd("https://y/v", 1.5, 4, tmp, precise=False, has_video=False, cookies_browser="chrome",
                         cookies_file="")
    assert "--force-keyframes-at-cuts" not in fast and "libx264" not in fast[fast.index("--downloader-args") + 1]
    assert fast[fast.index("--cookies-from-browser") + 1] == "chrome" and fast[fast.index("-f") + 1].startswith("ba")
    assert parse_progress_seconds("out_time_us=2500000") == 2.5 and parse_progress_seconds("frame=3") is None
    from app.adapters.ffmpeg_cutter import is_progress_line
    assert is_progress_line("bitrate=   2.8kbits/s") and is_progress_line("progress=end")
    assert not is_progress_line("ERROR: unable to x=y") and not is_progress_line("[mp4 @ 0x1] error")
    assert "avc1" in cmd[cmd.index("-f") + 1] and cmd[cmd.index("--merge-output-format") + 1] == "mp4"


class _FakeYDL:
    def __init__(self, info):
        self.info = info

    def __call__(self, opts):
        self.opts = opts
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, url, download=False):
        return self.info


def test_ytdlp_prober_with_fake_ydl():
    info = {"extractor": "youtube", "title": "T", "uploader": "U", "duration": 212, "thumbnail": "https://t/x.jpg",
            "formats": [{"vcodec": "avc1", "acodec": "none", "ext": "mp4"}, {"vcodec": "none", "acodec": "opus"}]}
    fake = _FakeYDL(info)
    p = YtDlpProber(ydl_factory=fake).probe("https://y/v", cookies_browser="firefox")
    assert p.to_public() == {"title": "T", "uploader": "U", "platform": "youtube", "duration_s": 212.0,
                             "thumbnail": "https://t/x.jpg", "size_estimates": {}}
    assert p.has_video is True and fake.opts["noplaylist"] is True and fake.opts["cookiesfrombrowser"][0] == "firefox"
    with pytest.raises(ExtractionError, match="playlist"):
        YtDlpProber(ydl_factory=_FakeYDL({"_type": "playlist", "entries": []})).probe("https://y/p")
    audio = YtDlpProber(ydl_factory=_FakeYDL({"title": "A", "formats": [{"vcodec": "none", "acodec": "mp3"}]}))
    assert audio.probe("https://s/a").has_video is False


def test_job_item_lookup(tmp):
    repo = InMemoryJobRepository()
    out = tmp / "out"
    out.mkdir()
    f = out / "v.mp4"
    f.write_bytes(b"x")
    outside = tmp / "elsewhere.mp4"
    outside.write_bytes(b"x")
    items = [MediaItem(id="ok", kind=MediaKind.VIDEO, index=1, title=None, status=ItemStatus.DONE, file_path=str(f),
                       duration_s=12.0),
             MediaItem(id="pending", kind=MediaKind.VIDEO, index=2, status=ItemStatus.PENDING, file_path=str(f)),
             MediaItem(id="out", kind=MediaKind.VIDEO, index=3, status=ItemStatus.DONE, file_path=str(outside))]
    repo.add(Job(id="j", batch_id="b", url="https://x", title="Job title", status=JobStatus.DONE,
                 output_dir=str(out), items=items))
    lookup = JobItemFileLookup(repo)
    got = lookup.find("j", "ok")
    assert got.path == str(f.resolve()) and got.title == "Job title 1" and got.duration_s == 12.0
    assert lookup.find("j", "pending") is None and lookup.find("j", "out") is None
    assert lookup.find("nope", "ok") is None


# ------------------------------------------------------------------ /api/probe
def test_probe_api(tmp):
    prober = FakeProber()
    c = make_container(tmp, prober=prober)
    with TestClient(create_app(c, static_dir=None)) as client:
        r = client.post("/api/probe", json={"url": "https://www.youtube.com/watch?v=abc"})
        assert r.status_code == 200 and r.json() == {"title": "Clip source", "uploader": "someone",
                                                     "platform": "youtube", "duration_s": 60.0,
                                                     "thumbnail": "https://i.ytimg.com/vi/x/hq.jpg",
                                                     "size_estimates": {}}
        bad = client.post("/api/probe", json={"url": "file:///C:/Windows/win.ini"})
        assert bad.status_code == 422 and bad.json() == {"detail": "Only http:// and https:// links are supported",
                                                         "code": "invalid_url"}
        assert client.post("/api/probe", json={}).json()["detail"] == "url: Field required"
        r = client.post("/api/probe", json={"url": "https://a.b/v"}, headers={"Origin": "https://evil.example"})
        assert r.status_code == 403
        assert len(prober.calls) == 1
        prober.error = ExtractionError("Login required: sign in.", code="login_required")
        r = client.post("/api/probe", json={"url": "https://a.b/v"})
        assert r.status_code == 502 and r.json() == {"detail": "Login required: sign in.", "code": "login_required"}
        prober.error = ExtractionError("This link is a playlist.", code="playlist")
        assert client.post("/api/probe", json={"url": "https://a.b/v"}).status_code == 422


# ------------------------------------------------------------------ real ffmpeg
def _make_clip(path: Path, seconds: int = 6, audio_only: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if audio_only:
        cmd = [FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
               "-c:a", "libmp3lame", str(path)]
    else:
        cmd = [FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=size=320x240:rate=25:duration={seconds}",
               "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", "-c:v", "libx264", "-g", "50",
               "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)]
    subprocess.run(cmd, check=True, capture_output=True, timeout=60)


def _streams(path: Path) -> dict:
    out = subprocess.run([FFPROBE, "-v", "error", "-print_format", "json", "-show_format", "-show_streams",
                          str(path)], capture_output=True, timeout=30).stdout
    return json.loads(out)


@needs_ffmpeg
def test_ffmpeg_cutter_real(tmp):
    src = tmp / "src.mp4"
    _make_clip(src)
    cutter = FfmpegCutter()
    info = cutter.inspect(src)
    assert info.has_video and info.has_audio and math.isclose(info.duration_s, 6.0, abs_tol=0.2)

    progress = []
    dst = tmp / "precise.mp4"
    cutter.cut(src, dst, 1.5, 4.0, precise=True, audio_only=False, on_progress=progress.append,
               cancelled=lambda: False)
    meta = _streams(dst)
    assert {s["codec_name"] for s in meta["streams"]} == {"h264", "aac"}
    assert math.isclose(float(meta["format"]["duration"]), 2.5, abs_tol=0.15)
    assert progress[-1] == 1.0 and all(0 <= p <= 1 for p in progress)
    assert math.isclose(cutter.inspect(src).duration_s, 6.0, abs_tol=0.2)  # original untouched

    fast = tmp / "fast.mp4"
    cutter.cut(src, fast, 3.0, 5.0, precise=False, audio_only=False, on_progress=lambda f: None,
               cancelled=lambda: False)
    assert 1.5 <= float(_streams(fast)["format"]["duration"]) <= 4.5  # keyframe-aligned start

    mp3 = tmp / "song.mp3"
    _make_clip(mp3, audio_only=True)
    a_info = cutter.inspect(mp3)
    assert not a_info.has_video and a_info.has_audio
    out = tmp / "song cut.mp3"
    cutter.cut(mp3, out, 1, 3, precise=True, audio_only=True, on_progress=lambda f: None, cancelled=lambda: False)
    meta = _streams(out)
    assert [s["codec_type"] for s in meta["streams"]] == ["audio"]
    assert math.isclose(float(meta["format"]["duration"]), 2.0, abs_tol=0.15)

    with pytest.raises(OperationCancelled):
        cutter.cut(src, tmp / "cancelled.mp4", 0, 6, precise=True, audio_only=False, on_progress=lambda f: None,
                   cancelled=lambda: True)
    assert not (tmp / "cancelled.mp4").exists()

    from app.domain.errors import DownloaderError
    with pytest.raises(DownloaderError, match="Could not read"):
        bogus = tmp / "bogus.mp4"
        bogus.write_bytes(b"not media")
        cutter.inspect(bogus)


@needs_ffmpeg
def test_video_cut_end_to_end_api_with_range(tmp):
    c = make_container(tmp)
    dl = Path(c.settings.get().download_dir)
    src = dl / "Some Job" / "My clip [abc].mp4"
    _make_clip(src)
    c.jobs_repo.add(Job(id="j1", batch_id="b", url="https://x.example/v", title="My clip", status=JobStatus.DONE,
                        output_dir=str(dl / "Some Job"),
                        items=[MediaItem(id="i1", kind=MediaKind.VIDEO, index=1, title="My clip",
                                         status=ItemStatus.DONE, file_path=str(src), duration_s=6.0)]))
    c.extensions.register(VideoCutExtension(c.settings, JobItemFileLookup(c.jobs_repo), FakeProber(),
                                            FakeDownloader(), FfmpegCutter()))
    with TestClient(create_app(c, static_dir=None)) as client:
        man = next(m for m in client.get("/api/extensions").json() if m["id"] == "video-cut")
        assert [f["name"] for f in man["fields"]] == ["job_id", "item_id", "url", "start", "end", "mode"]
        r = client.post("/api/extensions/video-cut/runs",
                        json={"params": {"job_id": "j1", "item_id": "i1", "start": 1, "end": 9}})
        assert r.status_code == 422 and "beyond the media length" in r.json()["detail"]
        run = client.post("/api/extensions/video-cut/runs",
                          json={"params": {"job_id": "j1", "item_id": "i1", "start": 1.25, "end": 3.75}}).json()
        wait_sync(lambda: client.get(f"/api/runs/{run['id']}").json()["status"] in ("done", "failed"), timeout=60)
        done = client.get(f"/api/runs/{run['id']}").json()
        assert done["status"] == "done", done["error"]
        res = done["result"]
        assert res["filename"] == "My clip [00.01-00.03].mp4" and math.isclose(res["duration_s"], 2.5, abs_tol=0.15)
        assert done["artifacts"][0] == {"index": 0, "name": res["filename"], "size_bytes": res["size_bytes"]}
        assert (dl / "clips" / res["filename"]).is_file() and src.is_file()

        # HTTP Range (a <video> element seeks with it) on the artifact and on the item file
        for url, size in ((f"/api/runs/{run['id']}/artifacts/0", res["size_bytes"]),
                          ("/api/jobs/j1/items/i1/file", src.stat().st_size)):
            full = client.get(url)
            assert full.status_code == 200 and full.headers["accept-ranges"] == "bytes"
            assert full.headers["content-type"] == "video/mp4"
            part = client.get(url, headers={"Range": "bytes=100-199"})
            assert part.status_code == 206 and part.content == full.content[100:200]
            assert part.headers["content-range"] == f"bytes 100-199/{size}"
            tail = client.get(url, headers={"Range": f"bytes={size}-"})
            assert tail.status_code == 416
        assert client.post(f"/api/runs/{run['id']}/open-folder").status_code == 204
