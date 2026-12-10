"""Regression tests for the QA review findings."""
import asyncio
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.adapters.gallerydl_extractor import GalleryDlExtractor
from app.adapters.ytdlp_extractor import _kind, quality_template
from app.domain import (DownloadOptions, ItemStatus, JobStatus, MediaItem, MediaKind, Quality, classify)
from app.domain.models import DEFAULT_FILENAME_TEMPLATE, Settings
from app.main import create_app
from app.services import LinkParser
from app.shared.locks import KeyedLocks
from app.shared.urls import has_single_video_param, media_identity, youtube_video_id
from conftest import FakeExtractor, make_container, wait_until


# 1) same video, different URL forms -----------------------------------------------------------
def test_youtube_forms_dedupe():
    r = LinkParser().parse("https://www.youtube.com/watch?v=dQw4w9WgXcQ\nhttps://youtu.be/dQw4w9WgXcQ?t=3\n"
                           "https://m.youtube.com/shorts/dQw4w9WgXcQ\nhttps://www.youtube.com/watch?v=aaaaaaaaaaa")
    assert r.urls == ["https://www.youtube.com/watch?v=dQw4w9WgXcQ", "https://www.youtube.com/watch?v=aaaaaaaaaaa"]
    assert [x.reason for x in r.rejected] == ["Duplicate link", "Duplicate link"]
    assert youtube_video_id("https://youtu.be/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert media_identity("https://youtu.be/dQw4w9WgXcQ") == media_identity("https://youtube.com/embed/dQw4w9WgXcQ")
    assert youtube_video_id("https://www.youtube.com/playlist?list=PL123") is None


class SlowResp:
    def __init__(self):
        self.headers = {"Content-Length": "40"}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def raise_for_status(self):
        pass

    def iter_content(self, n):
        for _ in range(4):
            time.sleep(0.05)
            yield b"x" * 10


class CountingSession:
    def __init__(self):
        self.calls = 0

    def get(self, url, **kw):
        self.calls += 1
        return SlowResp()


class P:
    def update(self, *a, **k):
        pass

    def processing(self):
        pass

    def cancelled(self):
        return False


def test_concurrent_jobs_same_target_do_not_collide(tmp):
    session = CountingSession()
    ex = GalleryDlExtractor(runner=lambda *a: (0, "", ""), session=session)
    item = MediaItem(id="a", kind=MediaKind.IMAGE, index=1,
                     source={"file_url": "https://cdn.example/1.jpg", "ext": "jpg", "post_id": "P1",
                             "user": "u", "num": 1, "page_url": "https://site.example/p/P1"})
    opts = DownloadOptions(quality=Quality.BEST, filename_template="")
    results, errors = [], []

    def worker():
        try:
            results.append(ex.download(item, tmp, P(), opts).path)
        except Exception as e:  # pragma: no cover - this is the bug we guard against
            errors.append(e)

    ts = [threading.Thread(target=worker) for _ in range(3)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert not errors and len(set(results)) == 1
    assert session.calls == 1                       # the others found the finished file
    assert sorted(p.name for p in tmp.iterdir()) == ["u [P1] 01.jpg"]  # no "(2)" copies, no .part left


def test_keyed_lock_wait_is_cancellable():
    locks = KeyedLocks()
    with locks.hold("k"):
        with pytest.raises(RuntimeError):
            with locks.hold("K", cancelled=lambda: True):
                pass


def test_same_video_twice_in_one_batch_is_deduped_and_two_batches_both_finish(tmp):
    ex = FakeExtractor(slow=0.2)
    c = make_container(tmp, [ex], concurrency=3)

    async def scenario():
        await c.start()
        r1 = c.job_service.create_from_text(["https://youtu.be/dQw4w9WgXcQ\nhttps://youtube.com/watch?v=dQw4w9WgXcQ"],
                                            Quality.BEST)
        assert len(r1.jobs) == 1
        r2 = c.job_service.create_from_text(["https://youtu.be/dQw4w9WgXcQ"], Quality.BEST)
        ids = [r1.jobs[0].id, r2.jobs[0].id]
        await wait_until(lambda: all(c.job_service.get(i).is_terminal for i in ids))
        await c.stop()
        return [c.job_service.get(i).status for i in ids]

    assert asyncio.run(scenario()) == [JobStatus.DONE, JobStatus.DONE]


# 3) retry keeps done slides; quality in yt-dlp names -----------------------------------------
def test_retry_only_redoes_failed_items(tmp):
    ex = FakeExtractor(items=[MediaKind.IMAGE] * 3, fail_items={2})
    c = make_container(tmp, [ex])

    async def scenario():
        await c.start()
        jid = c.job_service.create_from_text(["https://a.example/post"], Quality.BEST).jobs[0].id
        await wait_until(lambda: c.job_service.get(jid).is_terminal)
        first = c.job_service.get(jid)
        assert [i.status for i in first.items] == [ItemStatus.DONE, ItemStatus.FAILED, ItemStatus.DONE]
        calls = ex.download_calls
        ex.fail_items = set()
        c.job_service.retry(jid)
        await wait_until(lambda: c.job_service.get(jid).is_terminal)
        await c.stop()
        return first, c.job_service.get(jid), ex.download_calls - calls

    first, job, redone = asyncio.run(scenario())
    assert redone == 1
    assert job.status == JobStatus.DONE and all(i.status == ItemStatus.DONE for i in job.items)
    assert job.items[0].id == first.items[0].id and job.items[2].id == first.items[2].id
    assert len(list(Path(job.output_dir).iterdir())) == 3


def test_quality_in_ytdlp_filename():
    t = quality_template(DEFAULT_FILENAME_TEMPLATE, Quality.BEST, False)
    assert t == "%(title).80B [%(id)s] [%(height&{}p|src)s].%(ext)s"
    assert quality_template(DEFAULT_FILENAME_TEMPLATE, Quality.AUDIO, False).endswith(" [audio].%(ext)s")
    assert quality_template("%(title)s %(height)sp.%(ext)s", Quality.P720, False) == "%(title)s %(height)sp.%(ext)s"
    import yt_dlp
    with yt_dlp.YoutubeDL({"quiet": True}) as y:
        name = y.prepare_filename({"title": "T", "id": "abc", "ext": "mp4", "height": 480},
                                  outtmpl=quality_template(DEFAULT_FILENAME_TEMPLATE, Quality.P480, False))
    assert name == "T [abc] [480p].mp4"


# 4) watch?v=..&list=.. is one video ----------------------------------------------------------
def test_single_video_param():
    assert has_single_video_param("https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PL1&index=2")
    assert has_single_video_param("https://youtu.be/dQw4w9WgXcQ?list=PL1")
    assert not has_single_video_param("https://www.youtube.com/playlist?list=PL1")
    assert not has_single_video_param("https://www.youtube.com/@chan/videos")


# 6, 8) error texts ---------------------------------------------------------------------------
@pytest.mark.parametrize("raw,code", [
    ("ERROR: Could not copy Chrome cookie database. See https://github.com/yt-dlp/yt-dlp/issues/7271", "cookies_unreadable"),
    ("ERROR: Failed to decrypt with DPAPI", "cookies_unreadable"),
    ("ERROR: unable to download video data: [WinError 32] ��lem dosyaya eri�emiyor", "file_in_use"),
    ("[WinError 1450] bozuk metin", "os_error"),
    ("ERROR: [instagram] x: login required; use --cookies", "login_required"),
])
def test_error_rules(raw, code):
    c, msg = classify(raw)
    assert c == code
    assert "�" not in msg
    if code == "cookies_unreadable":
        assert "Close the browser" in msg and "Firefox" in msg


# 7) images are images -------------------------------------------------------------------------
def test_plain_image_is_image():
    info = {"formats": [{"url": "https://upload.wikimedia.org/a.jpg", "ext": "jpg"}], "ext": "jpg"}
    assert _kind(info) == MediaKind.IMAGE
    assert _kind({"url": "https://x/y.png", "ext": "png"}) == MediaKind.IMAGE


# 9, 13) settings validation + readable 422 ------------------------------------------------------
def test_template_rules():
    base = Settings(download_dir="x")
    assert base.merged({"filename_template": "%(title)s... [%(id)s].%(ext)s"}).filename_template.endswith(".%(ext)s")
    for bad in ("%(title)s: %(id)s.%(ext)s", "%(title)s", "../%(title)s.%(ext)s", "..", "a\\b.%(ext)s"):
        with pytest.raises(ValueError):
            base.merged({"filename_template": bad})


def test_settings_api_path_checks_and_readable_422(tmp):
    c = make_container(tmp)
    with TestClient(create_app(c, static_dir=None)) as client:
        r = client.put("/api/settings", json={"cookies_file": str(tmp / "missing.txt")})
        assert r.status_code == 422 and "cookies_file not found" in r.json()["detail"]
        afile = tmp / "afile"
        afile.write_text("x")
        r = client.put("/api/settings", json={"download_dir": str(afile / "sub")})
        assert r.status_code == 422 and "not writable" in r.json()["detail"]
        r = client.put("/api/settings", json={"filename_template": "%(title)s"})
        assert r.status_code == 422 and "%(ext)s" in r.json()["detail"]
        r = client.put("/api/settings", json={"concurrency": 9})
        assert r.status_code == 422 and isinstance(r.json()["detail"], str) and "concurrency" in r.json()["detail"]
        r = client.post("/api/jobs", json={"urls": ["https://a.example/1"], "quality": "4k"})
        assert r.status_code == 422 and r.json()["detail"].startswith("quality:")
        ok_file = tmp / "cookies.txt"
        ok_file.write_text("# Netscape HTTP Cookie File")
        newdir = tmp / "new downloads"
        r = client.put("/api/settings", json={"cookies_file": str(ok_file), "download_dir": str(newdir)})
        assert r.status_code == 200 and newdir.is_dir()
        assert client.get("/api/health").json()["ok"] is True
