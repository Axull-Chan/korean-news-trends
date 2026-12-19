from datetime import UTC, datetime
from pathlib import Path

from ingest.feeds import Feed
from ingest.fetch import parse_feed

FIXTURE = (Path(__file__).parent / "fixtures" / "sample_feed.xml").read_bytes()


def test_parse_feed_reads_entries_and_skips_ones_without_link():
    items = parse_feed(Feed("sample", "http://x"), FIXTURE)
    assert [i.title for i in items] == ["삼성전자, 반도체 투자 확대 발표(종합)", "날짜 없는 기사"]


def test_parse_feed_converts_date_to_utc_and_allows_missing_date():
    first, second = parse_feed(Feed("sample", "http://x"), FIXTURE)
    assert first.published_at == datetime(2026, 12, 16, 1, 0, tzinfo=UTC)
    assert second.published_at is None


def test_use_summary_false_drops_summary():
    items = parse_feed(Feed("sample", "http://x", use_summary=False), FIXTURE)
    assert all(i.summary is None for i in items)


def test_one_failing_feed_does_not_stop_the_others():
    import httpx

    from ingest.fetch import fetch_all

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "down.example":
            return httpx.Response(503)
        if request.url.host == "timeout.example":
            raise httpx.ConnectTimeout("simulated", request=request)
        return httpx.Response(200, content=FIXTURE)

    feeds = [
        Feed("a", "https://ok.example/rss"),
        Feed("b", "https://down.example/rss"),
        Feed("c", "https://timeout.example/rss"),
        Feed("d", "https://ok.example/rss2"),
    ]
    client = httpx.Client(transport=httpx.MockTransport(handler))
    articles, errors = fetch_all(feeds, client)

    assert {a.source for a in articles} == {"a", "d"}
    assert set(errors) == {"https://down.example/rss", "https://timeout.example/rss"}
    assert "503" in errors["https://down.example/rss"]


def _feed_with_date(tag: str) -> bytes:
    return f"""<?xml version="1.0"?><rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">
<channel><item><title>제목</title><link>https://e.kr/1</link>{tag}</item></channel></rss>""".encode()


def test_date_without_space_after_comma_is_still_read():
    (item,) = parse_feed(
        Feed("segye", "http://x"),
        _feed_with_date("<pubDate>Thu,17 Dec 2026 21:10:22 +0900</pubDate>"),
    )
    assert item.published_at == datetime(2026, 12, 17, 12, 10, 22, tzinfo=UTC)


def test_kst_labelled_as_gmt_is_corrected():
    content = _feed_with_date("<dc:date>Thu, 17 Dec 2026 19:47:31 GMT</dc:date>")
    (plain,) = parse_feed(Feed("x", "http://x"), content)
    (fixed,) = parse_feed(Feed("nocut", "http://x", dates_are_kst=True), content)
    assert plain.published_at == datetime(2026, 12, 17, 19, 47, 31, tzinfo=UTC)
    assert fixed.published_at == datetime(2026, 12, 17, 10, 47, 31, tzinfo=UTC)


def test_unreadable_date_is_none():
    (item,) = parse_feed(Feed("x", "http://x"), _feed_with_date("<pubDate>soon</pubDate>"))
    assert item.published_at is None


def test_every_feed_source_has_an_outlet_name_and_colour():
    from ingest.feeds import FEEDS
    from web.api import SOURCE_NAMES

    app_js = (Path(__file__).parents[1] / "src/web/static/app.js").read_text()
    for source in {f.source for f in FEEDS}:
        assert source in SOURCE_NAMES, source
        assert f"{source}:" in app_js, f"no colour for {source} in app.js"
