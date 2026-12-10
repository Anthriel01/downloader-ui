from app.services import LinkParser


def test_extracts_dedupes_and_reports_junk():
    text = """
# my list
https://www.youtube.com/watch?v=abc123

check this out: https://www.instagram.com/p/XYZ/ (great post!)
https://youtube.com/watch?v=abc123
just some junk words
youtu.be/short1, and tiktok.com/@user/video/123.
http://
   # indented comment
"""
    r = LinkParser().parse(text)
    assert r.urls == [
        "https://www.youtube.com/watch?v=abc123",
        "https://www.instagram.com/p/XYZ/",
        "https://youtu.be/short1",
        "https://tiktok.com/@user/video/123",
    ]
    reasons = {x.line: x.reason for x in r.rejected}
    assert reasons["just some junk words"] == "No link found"
    assert reasons["https://youtube.com/watch?v=abc123"] == "Duplicate link"
    assert reasons["http://"] == "Invalid link"
    assert not any("my list" in x.line or "indented" in x.line for x in r.rejected)


def test_multiple_links_per_line_and_trailing_punctuation():
    r = LinkParser().parse("a https://a.com/x), b <https://b.org/y>. \"https://c.net/z?q=1&r=2\";")
    assert r.urls == ["https://a.com/x", "https://b.org/y", "https://c.net/z?q=1&r=2"]
    assert r.rejected == []


def test_balanced_parens_kept_and_bom_crlf():
    r = LinkParser().parse("\ufeffhttps://en.wikipedia.org/wiki/Foo_(bar)\r\nwww.example.com/page\r\n")
    assert r.urls == ["https://en.wikipedia.org/wiki/Foo_(bar)", "https://www.example.com/page"]


def test_rejects_local_and_non_http():
    r = LinkParser().parse("ftp://files.example.com/a\nhttp://localhost:8000/x\nhttp://127.0.0.1/a\nfile:///c:/x")
    assert r.urls == []
    assert len(r.rejected) == 4


def test_max_urls():
    text = "\n".join(f"https://example.com/{i}" for i in range(5))
    r = LinkParser(max_urls=3).parse(text)
    assert len(r.urls) == 3
    assert [x.reason for x in r.rejected] == ["Too many links (max 3)"] * 2


def test_parse_many_joins_chunks():
    r = LinkParser().parse_many(["https://a.com/1", "text https://b.com/2 text", "https://a.com/1/"])
    assert r.urls == ["https://a.com/1", "https://b.com/2"]
    assert r.rejected[0].reason == "Duplicate link"
