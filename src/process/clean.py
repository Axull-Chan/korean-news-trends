"""Text and URL cleaning, plus dedupe."""

import html
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from ingest.fetch import RawArticle

MAX_SUMMARY_CHARS = 1000

_TAG_RE = re.compile(r"<[^>]+>")
# HTML tags only, so "<Avatar>" or "< 5 그리고 7 >" in the text survive. A tag cut off by the
# summary length limit ("... <img src=...") counts too.
_REAL_TAG_RE = re.compile(
    r"</?(?:a|b|br|center|div|em|figcaption|figure|font|h\d|i|img|li|ol|p|picture|source|span"
    r"|strong|table|tbody|td|th|tr|u|ul|video)\b[^<>]*(?:>|$)",
    re.IGNORECASE,
)
_WS_RE = re.compile(r"\s+")
# Datelines/bylines at the start of a summary, e.g. "(서울=연합뉴스) 홍길동 기자 = ..."
# or "[OSEN=아산, 이대선 기자] ...". They are not about the topic, so drop them.
_DATELINE_RE = re.compile(r"^\s*[(\[][^)\]]{0,40}=[^)\]]{0,40}[)\]]\s*")
_BYLINE_RE = re.compile(r"^\s*(?:[가-힣]{2,4}\s+){1,4}(?:기자|특파원)\s*=\s*")
# Photo-only posts ("[사진] ...") reuse one caption across many items: not news stories
_PHOTO_TITLE_RE = re.compile(r"^\s*[\[【](사진|포토|화보)[\]】]")
# Only treat summaries this long as "the same text"; short ones repeat by chance
MIN_DEDUPE_SUMMARY_CHARS = 50
# Query parameters that only track clicks and do not identify the article
_TRACKING_PARAMS = re.compile(r"^(utm_\w+|fbclid|gclid|ref|from)$", re.IGNORECASE)


@dataclass
class Article:
    source: str
    title: str
    summary: str | None
    url: str
    published_at: datetime
    keywords: list[str] = field(default_factory=list)


def clean_text(text: str | None) -> str:
    """Strip HTML tags and entities, collapse whitespace."""
    if not text:
        return ""
    text = _TAG_RE.sub(" ", text)
    text = html.unescape(text)
    return strip_leftover_tags(text.replace("\xa0", " "))


def strip_leftover_tags(text: str) -> str:
    """Some feeds escape their markup (국민일보: "&lt;figure class=&quot;image&quot;&gt;"),
    which only becomes a tag after unescaping, and some escape entities twice ("&amp;nbsp;"):
    strip and decode them, or "CLASS", "FIGURE" and "NBSP" become keywords. Safe to run on
    stored, already cleaned text (unlike clean_text, it keeps "<파친코>")."""
    text = html.unescape(text).replace("\xa0", " ")
    return _WS_RE.sub(" ", _REAL_TAG_RE.sub(" ", text)).strip()


def strip_byline(text: str) -> str:
    text = _DATELINE_RE.sub("", text, count=1)
    return _BYLINE_RE.sub("", text, count=1)


def normalize_url(url: str) -> str:
    """Make one canonical form per article so the same story is not stored twice."""
    parts = urlsplit(url.strip())
    query = [(k, v) for k, v in parse_qsl(parts.query) if not _TRACKING_PARAMS.match(k)]
    path = parts.path.rstrip("/") or "/"
    return urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), path, urlencode(sorted(query)), "")
    )


def clean_title(title: str, source: str) -> str:
    title = clean_text(title)
    if source == "google_news" and " - " in title:
        title = title.rsplit(" - ", 1)[0]  # drop " - 언론사" suffix
    return title


FUTURE_SLACK = timedelta(minutes=15)


def _plausible(published: datetime | None, fetched_at: datetime) -> datetime:
    """A missing date, or one in the future, becomes the fetch time: within 10 minutes of
    publication once the source is fetched regularly. Future dates are real: 국민일보 dates
    next-day print articles with the paper's date. The UI hides articles dated after now."""
    if published is None or published > fetched_at + FUTURE_SLACK:
        return fetched_at
    return published


def clean_article(raw: RawArticle, fetched_at: datetime) -> Article | None:
    title = clean_title(raw.title, raw.source)
    if not title or _PHOTO_TITLE_RE.match(title):
        return None
    if urlsplit(raw.url.strip()).scheme.lower() not in ("http", "https"):
        return None  # the UI links to it: never store javascript:, data: or relative links
    summary = strip_byline(clean_text(raw.summary))[:MAX_SUMMARY_CHARS] or None
    return Article(
        source=raw.source,
        title=title,
        summary=summary,
        url=normalize_url(raw.url),
        published_at=_plausible(raw.published_at, fetched_at),
    )


def dedupe_by_url(articles: list[Article]) -> list[Article]:
    """Keep the first article for each URL (feeds overlap, e.g. Yonhap all + sections)."""
    seen: dict[str, Article] = {}
    for a in articles:
        seen.setdefault(a.url, a)
    return list(seen.values())


def dedupe_by_summary(articles: list[Article]) -> list[Article]:
    """Drop articles whose long summary is word-for-word one already kept from the same source.

    Catches the same story re-posted under a new URL, so it is not counted twice.
    """
    seen: set[tuple[str, str]] = set()
    out = []
    for a in articles:
        if a.summary and len(a.summary) >= MIN_DEDUPE_SUMMARY_CHARS:
            key = (a.source, a.summary)
            if key in seen:
                continue
            seen.add(key)
        out.append(a)
    return out
