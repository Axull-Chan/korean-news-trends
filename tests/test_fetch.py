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
