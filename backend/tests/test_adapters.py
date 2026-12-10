"""Adapter logic that can be tested without the network."""
from pathlib import Path

import pytest

from app.adapters import GalleryDlExtractor, JsonSettingsStore
from app.adapters.ytdlp_extractor import _kind, _platform
from app.domain import MediaKind, NoMediaFound, ResolveOptions, UnsupportedUrl, classify
from app.shared.filenames import fit_path, sanitize_component, unique_path


TIKTOK_PHOTO = [
    [2, {"category": "tiktok", "subcategory": "post", "id": "735", "desc": "my  slideshow",
         "author": {"uniqueId": "u", "nickname": "Nick"}}],
    [3, "https://p16-sign.tiktokcdn.com/a.jpeg?x=1", {"category": "tiktok", "subcategory": "post", "num": 1,
                                                     "extension": "jpeg", "width": 1080, "height": 1440,
                                                     "id": "735", "desc": "my  slideshow"}],
    [3, "https://p16-sign.tiktokcdn.com/b.jpeg?x=1", {"category": "tiktok", "subcategory": "post", "num": 2,
                                                     "extension": "jpeg", "id": "735"}],
    [3, "ytdl:https://www.tiktok.com/@u/video/735", {"category": "tiktok", "subcategory": "post", "num": 3,
                                                    "extension": "mp3", "id": "735"}],
]


def test_gallerydl_parse_messages():
    src = GalleryDlExtractor(runner=lambda *a: (0, "", "")).parse_messages("https://www.tiktok.com/@u/photo/735",
                                                                          TIKTOK_PHOTO)
    assert src.platform == "tiktok"
    assert src.title == "my slideshow"
    assert [i.kind for i in src.items] == [MediaKind.IMAGE, MediaKind.IMAGE, MediaKind.VIDEO]
    assert src.items[0].thumbnail.startswith("https://p16-sign")
    assert src.items[0].width == 1080 and src.items[0].source["range"] == 1
    assert src.items[2].source["file_url"].startswith("ytdl:")


def test_gallerydl_resolve_errors():
    def unsupported(args, cancelled, timeout):
        return 64, "", "[gallery-dl][error] Unsupported URL 'https://x.example/'\n"

    with pytest.raises(UnsupportedUrl):
        GalleryDlExtractor(runner=unsupported).resolve("https://x.example/", ResolveOptions())

    def login(args, cancelled, timeout):
        return 0, '[[-1, {"error": "AuthorizationError", "message": "Login required"}]]', ""

    with pytest.raises(Exception) as ei:
        GalleryDlExtractor(runner=login).resolve("https://instagram.com/p/x", ResolveOptions())
    assert ei.value.code == "login_required"

    def empty(args, cancelled, timeout):
        return 0, "[]", ""

    with pytest.raises(Exception):
        GalleryDlExtractor(runner=empty).resolve("https://x.example/a", ResolveOptions())


def test_gallerydl_passes_cookie_args(tmp):
    seen = {}
    cookie = tmp / "c.txt"
    cookie.write_text("# Netscape")

    def runner(args, cancelled, timeout):
        seen["args"] = args
        return 0, "[]", ""

    with pytest.raises(NoMediaFound):
        GalleryDlExtractor(runner=runner).resolve("https://a.example/x",
                                                  ResolveOptions(cookies_file=str(cookie)))
    assert "--cookies" in seen["args"] and seen["args"][-1] == "https://a.example/x"


def test_ytdlp_helpers():
    assert _kind({"formats": [{"vcodec": "none", "acodec": "mp4a"}]}) == MediaKind.AUDIO
    assert _kind({"formats": [{"vcodec": "avc1", "acodec": "none"}]}) == MediaKind.VIDEO
    assert _kind({"formats": [{"url": "x"}]}) == MediaKind.VIDEO
    assert _kind({"ext": "jpg", "url": "x"}) == MediaKind.IMAGE
    assert _kind({}) is None
    assert _platform({"extractor": "youtube:tab"}) == "youtube"
    assert _platform({"extractor": "Instagram"}) == "instagram"


@pytest.mark.parametrize("raw,code", [
    ("ERROR: [youtube] abc: Private video. Sign in if you've been granted access", "private"),
    ("ERROR: [instagram] x: Requested content is not available, rate-limit reached or login required", "rate_limited"),
    ("ERROR: [youtube] x: Sign in to confirm your age. This video may be inappropriate", "login_required"),
    ("ERROR: [youtube] x: Sign in to confirm you're not a bot", "rate_limited"),
    ("The uploader has not made this video available in your country", "geo_blocked"),
    ("ERROR: Unsupported URL: https://example.com/", "unsupported"),
    ("HTTP Error 429: Too Many Requests", "rate_limited"),
    ("ERROR: [youtube] x: Video unavailable", "not_found"),
    ("something odd happened", "error"),
])
def test_error_classification(raw, code):
    c, msg = classify(raw)
    assert c == code
    assert msg and "ERROR:" not in msg


def test_filenames_windows_safe(tmp):
    assert sanitize_component('a<b>c:"d/e\\f|g?h*i') == "a_b_c_d_e_f_g_h_i"
    assert sanitize_component("CON") == "_CON"
    assert sanitize_component("nul.txt") == "_nul.txt"
    assert sanitize_component("name. . ") == "name"
    assert sanitize_component("") == "untitled"
    long = sanitize_component("x" * 300 + ".mp4")
    assert len(long) <= 120 and long.endswith(".mp4")
    deep = tmp / ("d" * 150)
    p = fit_path(deep, "y" * 200 + ".jpg")
    assert len(str(p)) <= 240 or len(p.name) <= 20
    deep.mkdir()
    first = fit_path(deep, "a.jpg")
    first.write_text("1")
    assert unique_path(first).name == "a (2).jpg"


def test_json_settings_store(tmp):
    store = JsonSettingsStore(tmp / "s.json", default_download_dir=tmp / "dl")
    s = store.get()
    assert s.download_dir == str(tmp / "dl") and s.concurrency == 2 and s.save_to_subfolders is True
    store.save(s.merged({"concurrency": 5, "cookies_browser": "edge"}))
    again = JsonSettingsStore(tmp / "s.json", default_download_dir=Path("elsewhere")).get()
    assert again.concurrency == 5 and again.cookies_browser == "edge"
    (tmp / "s.json").write_text("{broken")
    assert JsonSettingsStore(tmp / "s.json", default_download_dir=tmp).get().concurrency == 2
