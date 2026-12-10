"""Mixed carousels (photos + videos): every slide must become its own MediaItem."""
import asyncio
import json
from pathlib import Path

from app.adapters.gallerydl_extractor import MIXED_POST_PATTERN, GalleryDlExtractor
from app.domain import (DownloadOptions, DownloadResult, ExtractionError, ItemStatus, JobStatus, MediaItem,
                        MediaKind, Quality, ResolveOptions)
from app.services import ExtractorRegistry
from conftest import FakeExtractor, make_container, wait_until

IG_POST = "https://www.instagram.com/p/ABC123/"

IG_MESSAGES = [
    [2, {"category": "instagram", "subcategory": "post", "post_shortcode": "ABC123", "username": "someone",
         "description": "mixed carousel"}],
    [3, "https://scontent.cdninstagram.com/1.jpg", {"category": "instagram", "subcategory": "post", "num": 1,
                                                    "extension": "jpg", "shortcode": "ABC123", "username": "someone"}],
    [3, "https://scontent.cdninstagram.com/2.mp4", {"category": "instagram", "subcategory": "post", "num": 2,
                                                    "extension": "mp4", "shortcode": "ABC123", "username": "someone",
                                                    "display_url": "https://scontent.cdninstagram.com/2.jpg"}],
    [3, "https://scontent.cdninstagram.com/3.jpg", {"category": "instagram", "subcategory": "post", "num": 3,
                                                    "extension": "jpg", "shortcode": "ABC123", "username": "someone"}],
    [3, "ytdl:https://www.instagram.com/p/ABC123/?img_index=4", {"category": "instagram", "subcategory": "post",
                                                                  "num": 4, "extension": "mp4",
                                                                  "shortcode": "ABC123", "username": "someone"}],
]


def runner_ok(args, cancelled, timeout):
    return 0, json.dumps(IG_MESSAGES), ""


def runner_login(args, cancelled, timeout):
    return 0, '[[-1, {"error": "AuthorizationError", "message": "Login required"}]]', ""


class FakeResp:
    def __init__(self, body: bytes):
        self.body = body
        self.headers = {"Content-Length": str(len(body))}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def raise_for_status(self):
        pass

    def iter_content(self, n):
        yield self.body


class FakeSession:
    def __init__(self):
        self.urls = []

    def get(self, url, headers=None, stream=False, timeout=None):
        self.urls.append(url)
        return FakeResp(b"V" * 50 if url.endswith(".mp4") else b"I" * 20)


class FakeVideoDelegate:
    """Stands in for yt-dlp in the delegate role; records what it was asked to fetch."""
    name = "yt-dlp"

    def __init__(self):
        self.calls = []

    def download(self, item, dest, progress_cb, opts):
        self.calls.append((item.source["url"], opts.quality))
        progress_cb.update(10, 10)
        ext = "mp3" if opts.quality == Quality.AUDIO else "mp4"
        p = dest / f"delegated {len(self.calls)}.{ext}"
        p.write_bytes(b"D" * 30)
        return DownloadResult(path=str(p), size_bytes=30)


def posts_extractor(runner=runner_ok, session=None, delegate=None):
    return GalleryDlExtractor(runner=runner, session=session or FakeSession(), name="gallery-dl-posts",
                              url_pattern=MIXED_POST_PATTERN, video_delegate=delegate)


def test_mixed_post_pattern_routing():
    posts = posts_extractor()
    for url in (IG_POST, "https://instagram.com/reel/XyZ_1/", "https://www.instagram.com/someone/p/ABC/",
                "https://www.instagram.com/tv/AAA/", "https://www.instagram.com/stories/someone/123/",
                "https://www.tiktok.com/@user.name/photo/7350000000000000000"):
        assert posts.supports(url), url
    for url in ("https://www.youtube.com/watch?v=x", "https://www.tiktok.com/@user/video/1",
                "https://www.instagram.com/someone/"):
        assert not posts.supports(url), url
    generic = GalleryDlExtractor(runner=runner_ok, exclude_pattern=MIXED_POST_PATTERN)
    assert not generic.supports(IG_POST) and generic.supports("https://imgur.com/a/xyz")


def test_registry_keeps_photos_and_videos_of_a_carousel():
    ytdlp = FakeExtractor("yt-dlp", items=[MediaKind.VIDEO])  # would only see the video
    reg = ExtractorRegistry([posts_extractor(), ytdlp])
    ex, src = reg.resolve(IG_POST, ResolveOptions())
    assert ex.name == "gallery-dl-posts" and ytdlp.resolve_calls == 0
    assert [i.kind for i in src.items] == [MediaKind.IMAGE, MediaKind.VIDEO, MediaKind.IMAGE, MediaKind.VIDEO]
    assert [i.index for i in src.items] == [1, 2, 3, 4]
    assert src.items[1].thumbnail == "https://scontent.cdninstagram.com/2.jpg"


def test_falls_back_to_ytdlp_when_gallerydl_fails():
    ytdlp = FakeExtractor("yt-dlp", items=[MediaKind.VIDEO])
    ex, src = ExtractorRegistry([posts_extractor(runner_login), ytdlp]).resolve(
        "https://www.instagram.com/reel/R1/", ResolveOptions())
    assert ex.name == "yt-dlp" and len(src.items) == 1


def test_both_fail_reports_specific_error():
    ytdlp = FakeExtractor("yt-dlp", fail_resolve=ExtractionError("x", code="error"))
    try:
        ExtractorRegistry([posts_extractor(runner_login), ytdlp]).resolve(IG_POST, ResolveOptions())
    except ExtractionError as e:
        assert e.code == "login_required"
    else:
        raise AssertionError("expected failure")


class _Progress:
    def update(self, *a, **k):
        pass

    def processing(self):
        pass

    def cancelled(self):
        return False


def _items(ex):
    src = ex.resolve(IG_POST, ResolveOptions())
    return [MediaItem(id=f"i{r.index}", kind=r.kind, index=r.index, source=r.source) for r in src.items]


def test_video_slides_download_and_respect_quality(tmp):
    session, delegate = FakeSession(), FakeVideoDelegate()
    ex = posts_extractor(session=session, delegate=delegate)
    items = _items(ex)
    best = DownloadOptions(quality=Quality.BEST, filename_template="", page_url=IG_POST)
    paths = [Path(ex.download(i, tmp, _Progress(), best).path) for i in items]
    assert [p.suffix for p in paths] == [".jpg", ".mp4", ".jpg", ".mp4"]
    assert paths[1].read_bytes() == b"V" * 50                       # direct CDN mp4 via HTTP
    assert delegate.calls == [("https://www.instagram.com/p/ABC123/?img_index=4", Quality.BEST)]  # ytdl: entry
    assert len({p.name for p in paths}) == 4
    # audio-only quality: video slides go through yt-dlp (audio extraction), photos still plain HTTP
    delegate.calls.clear()
    audio = DownloadOptions(quality=Quality.AUDIO, filename_template="", page_url=IG_POST)
    r = ex.download(items[1], tmp, _Progress(), audio)
    assert r.path.endswith(".mp3") and delegate.calls == [("https://scontent.cdninstagram.com/2.mp4", Quality.AUDIO)]


def test_job_with_mixed_carousel_end_to_end(tmp):
    ex = posts_extractor(session=FakeSession(), delegate=FakeVideoDelegate())
    c = make_container(tmp, [ex, FakeExtractor("yt-dlp")])

    async def scenario():
        await c.start()
        jid = c.job_service.create_from_text([IG_POST], Quality.BEST).jobs[0].id
        await wait_until(lambda: c.job_service.get(jid).is_terminal)
        await c.stop()
        return c.job_service.get(jid)

    job = asyncio.run(scenario())
    assert job.status == JobStatus.DONE and job.extractor == "gallery-dl-posts" and job.platform == "instagram"
    assert [i.kind for i in job.items] == [MediaKind.IMAGE, MediaKind.VIDEO, MediaKind.IMAGE, MediaKind.VIDEO]
    assert all(i.status == ItemStatus.DONE and Path(i.file_path).is_file() for i in job.items)
    # instagram thumbnails go through the backend proxy
    assert all(i.thumbnail.startswith(f"/api/jobs/{job.id}/items/") for i in job.items if i.thumbnail)
