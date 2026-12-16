"""One ingestion run: fetch RSS -> clean -> dedupe -> extract nouns -> store.

Usage:  uv run news-ingest
"""

import logging
import sys
from datetime import UTC, datetime

from db.connection import apply_schema, connect
from db.repository import save_articles
from ingest.feeds import FEEDS
from ingest.fetch import fetch_all
from process.clean import clean_article, dedupe_by_summary, dedupe_by_url
from process.keywords import extract_keywords

log = logging.getLogger("ingest")


def run() -> dict:
    fetched_at = datetime.now(UTC)
    raw, errors = fetch_all(FEEDS)

    cleaned = [a for r in raw if (a := clean_article(r, fetched_at)) is not None]
    unique = dedupe_by_summary(dedupe_by_url(cleaned))
    for a in unique:
        a.keywords = extract_keywords(f"{a.title} {a.summary or ''}")

    with connect() as conn:
        apply_schema(conn)
        inserted = save_articles(conn, unique)

    stats = {
        "fetched": len(raw),
        "unique": len(unique),
        "inserted": inserted,
        "already_stored": len(unique) - inserted,
        "failed_feeds": len(errors),
    }
    log.info("done: %s", stats)
    return stats


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    stats = run()
    # Exit non-zero only if every feed failed
    sys.exit(1 if stats["failed_feeds"] == len(FEEDS) else 0)


if __name__ == "__main__":
    main()
