import pytest

from app.domain import ExtractionError, MediaKind, NoMediaFound, ResolveOptions, UnsupportedUrl
from app.services import ExtractorRegistry
from conftest import FakeExtractor


def test_first_supporting_extractor_wins():
    a, b = FakeExtractor("a"), FakeExtractor("b")
    ex, src = ExtractorRegistry([a, b]).resolve("https://x.com/1", ResolveOptions())
    assert ex.name == "a" and len(src.items) == 1
    assert b.resolve_calls == 0


def test_falls_back_when_first_finds_no_video():
    ytdlp = FakeExtractor("yt-dlp", fail_resolve=NoMediaFound())
    gdl = FakeExtractor("gallery-dl", items=[MediaKind.IMAGE] * 3)
    ex, src = ExtractorRegistry([ytdlp, gdl]).resolve("https://www.tiktok.com/@a/photo/1", ResolveOptions())
    assert ex.name == "gallery-dl"
    assert [i.kind for i in src.items] == [MediaKind.IMAGE] * 3


def test_falls_back_on_empty_result_and_on_crash():
    empty = FakeExtractor("empty", items=[])
    crash = FakeExtractor("crash", fail_resolve=RuntimeError("boom"))
    good = FakeExtractor("good")
    ex, _ = ExtractorRegistry([empty, crash, good]).resolve("https://x.com", ResolveOptions())
    assert ex.name == "good"


def test_skips_extractors_that_do_not_support():
    only_ig = FakeExtractor("ig", supports=lambda u: "instagram" in u)
    other = FakeExtractor("other")
    ex, _ = ExtractorRegistry([only_ig, other]).resolve("https://vimeo.com/1", ResolveOptions())
    assert ex.name == "other" and only_ig.resolve_calls == 0


def test_unsupported_when_nobody_supports():
    reg = ExtractorRegistry([FakeExtractor("a", supports=lambda u: False)])
    with pytest.raises(UnsupportedUrl):
        reg.resolve("https://x.com", ResolveOptions())


def test_specific_error_preferred_over_soft_errors():
    a = FakeExtractor("a", fail_resolve=ExtractionError("Login required: ...", code="login_required"))
    b = FakeExtractor("b", fail_resolve=UnsupportedUrl())
    with pytest.raises(ExtractionError) as ei:
        ExtractorRegistry([a, b]).resolve("https://x.com", ResolveOptions())
    assert ei.value.code == "login_required"


def test_register_is_ordered_and_unique():
    reg = ExtractorRegistry([FakeExtractor("a")])
    reg.register(FakeExtractor("z"), first=True)
    assert reg.names == ["z", "a"]
    with pytest.raises(ValueError):
        reg.register(FakeExtractor("a"))
    assert reg.get("a").name == "a"
