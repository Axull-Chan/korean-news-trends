"""Download RSS feeds and turn entries into RawArticle objects."""

import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime

import feedparser
import httpx

from ingest.feeds import Feed

log = logging.getLogger(__name__)

USER_AGENT = "korean-news-trends/0.1 (RSS reader; headlines only)"
TIMEOUT_SECONDS = 15


@dataclass
class RawArticle:
    source: str
    title: str
    summary: str | None
    url: str
    published_at: datetime | None


def _entry_time(entry, dates_are_kst: bool = False) -> datetime | None:
    # feedparser gives time.struct_time already converted to UTC. dict.get: plain lookups,
    # without feedparser's deprecated updated -> published fallback (and its warning).
    t = dict.get(entry, "published_parsed") or dict.get(entry, "updated_parsed")
    if t:
        when = datetime(*t[:6], tzinfo=UTC)
    else:
        when = _lenient_date(dict.get(entry, "published") or dict.get(entry, "updated") or "")
    if when and dates_are_kst:
        when -= timedelta(hours=9)
    return when


def _lenient_date(text: str) -> datetime | None:
    """Dates feedparser rejects, like "Thu,17 Dec 2026 21:10:22 +0900" (세계일보: no space
    after the comma)."""
    try:
        when = parsedate_to_datetime(re.sub(r",(?=\S)", ", ", text.strip()))
    except (TypeError, ValueError, IndexError):
        return None
    return when.astimezone(UTC) if when.tzinfo else None


def parse_feed(feed: Feed, content: bytes) -> list[RawArticle]:
    parsed = feedparser.parse(content)
    out = []
    for e in parsed.entries:
        if not e.get("link") or not e.get("title"):
            continue
        out.append(
            RawArticle(
                source=feed.source,
                title=e.title,
                summary=e.get("summary") if feed.use_summary else None,
                url=e.link,
                published_at=_entry_time(e, feed.dates_are_kst),
            )
        )
    return out


def fetch_feed(feed: Feed, client: httpx.Client) -> list[RawArticle]:
    resp = client.get(feed.url)
    resp.raise_for_status()
    return parse_feed(feed, resp.content)


def make_client() -> httpx.Client:
    headers = {"User-Agent": USER_AGENT}
    return httpx.Client(timeout=TIMEOUT_SECONDS, follow_redirects=True, headers=headers)


def fetch_all(
    feeds: list[Feed], client: httpx.Client | None = None
) -> tuple[list[RawArticle], dict[str, str]]:
    """Fetch every feed. A failing feed is logged and skipped, never fatal."""
    articles: list[RawArticle] = []
    errors: dict[str, str] = {}
    with client or make_client() as client:
        for feed in feeds:
            try:
                items = fetch_feed(feed, client)
                log.info("%-12s %3d entries  %s", feed.source, len(items), feed.url)
                articles.extend(items)
            except Exception as exc:  # one bad feed must not stop the rest
                log.warning("feed failed: %s (%s: %s)", feed.url, type(exc).__name__, exc)
                errors[feed.url] = f"{type(exc).__name__}: {exc}"
    return articles, errors
