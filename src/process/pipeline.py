"""Raw feed items -> clean, deduped articles with keywords.

Shared by the Kafka consumer and by `news-ingest --direct`, so both paths store
exactly the same thing.
"""

from datetime import datetime

from ingest.fetch import RawArticle
from process.clean import Article, clean_article, dedupe_by_summary, dedupe_by_url
from process.keywords import extract_keywords


def to_article(raw: RawArticle, fetched_at: datetime) -> Article | None:
    """Clean one item and extract its keywords. None if it is not a news story."""
    article = clean_article(raw, fetched_at)
    if article is not None:
        article.keywords = extract_keywords(f"{article.title} {article.summary or ''}")
    return article


def dedupe(articles: list[Article]) -> list[Article]:
    return dedupe_by_summary(dedupe_by_url(articles))


def process_raw(items: list[tuple[RawArticle, datetime]]) -> list[Article]:
    return dedupe([a for raw, fetched_at in items if (a := to_article(raw, fetched_at))])
