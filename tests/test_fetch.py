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
